#!/usr/bin/env python3
"""Step 879: bounded, static ARM64 x8 provenance and x0 argument audit.

Use the verified public pm-service ELF as bytes only. Extend Step 878's
decoder for common integer register definitions and pair/memory loads.
Reverse-walk recognized direct branch edges in the caller window, stopping
at recognized writes or call boundaries. This is a candidate inventory,
not a complete CFG, alias analysis, or proof of a runtime modem open.
"""
import hashlib
import json
import re
import runpy
import struct
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path
from urllib.request import Request, urlopen

PREVIOUS = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-pm-service-open-caller-x0-878.py")))
REPO, REV, SRC, SHA, SIZE = (PREVIOUS[k] for k in
    ("REPO", "REV", "SRC", "SHA", "SIZE"))
base_decode, sign = PREVIOUS["decode"], PREVIOUS["sign"]
START, END = 0x6a40, 0x6c18  # half-open, includes ret at 0x6c14
LOAD, CALL, CALLEE = 0x6bd4, 0x6c08, 0xa5c8
CONDITIONAL = {"B.cond", "CBZ_CBNZ", "TBZ_TBNZ"}
CALLS = {"BL", "BLR"}
DEFINITIONS = {"MOV_X", "MOV_W", "ADD", "SUB", "ADR", "ADRP"}


def decode(w, pc):
    d = base_decode(w, pc)
    op = d["op"]
    writes = []
    # MOV aliases, ADD/SUB immediate, ADR/ADRP, unsigned-immediate LDR.
    if op in DEFINITIONS:
        writes = [d["dest"]]
    elif op == "LDR":
        writes = [d["register"]]
    elif op == "other":
        rt, rn, rm = w & 31, (w >> 5) & 31, (w >> 16) & 31
        # Integer load/store pair, including pre/post-index writeback.
        if (w & 0x3e000000) == 0x28000000 and (w >> 30) != 3:
            mode, load = (w >> 23) & 3, bool(w & (1 << 22))
            width = 8 if (w >> 30) == 2 else 4
            rt2 = (w >> 10) & 31
            d = {"op": "LDP" if load else "STP", "registers": [rt, rt2],
                 "base": rn, "offset": sign((w >> 15) & 127, 7) * width,
                 "width": width, "mode": ("non-temporal", "post-index",
                     "offset", "pre-index")[mode]}
            if load:
                writes.extend([rt, rt2])
            if mode in (1, 3):
                writes.append(rn)
        # Integer literal load (exclude PRFM, SIMD).
        elif (w & 0x3f000000) == 0x18000000 and (w >> 30) != 3:
            d = {"op": "LDR_LITERAL", "register": rt,
                 "address": hex(pc + (sign((w >> 5) & 0x7ffff, 19) << 2))}
            writes = [rt]
        # Integer unscaled, pre/post-index and unprivileged loads/stores.
        elif (w & 0x3f200000) == 0x38000000:
            opc, size, mode = (w >> 22) & 3, (w >> 30) & 3, (w >> 10) & 3
            if not (size == 3 and opc >= 2):
                d = {"op": "LDR_INDEXED" if opc else "STR_INDEXED",
                     "register": rt, "base": rn,
                     "offset": sign((w >> 12) & 511, 9), "width": 1 << size,
                     "mode": ("unscaled", "post-index", "unprivileged",
                              "pre-index")[mode], "opc": opc}
                if opc:
                    writes.append(rt)
                if mode in (1, 3):
                    writes.append(rn)
        # Integer register-offset memory operand.
        elif (w & 0x3f200c00) == 0x38200800:
            opc, size = (w >> 22) & 3, (w >> 30) & 3
            if not (size == 3 and opc >= 2):
                d = {"op": "LDR_REG_OFFSET" if opc else "STR_REG_OFFSET",
                     "register": rt, "base": rn, "index": rm,
                     "option": (w >> 13) & 7, "scaled": bool(w & (1 << 12)),
                     "width": 1 << size, "opc": opc}
                if opc:
                    writes = [rt]
        # Byte/halfword and sign-extending unsigned-immediate integer memory.
        elif (w & 0x3f000000) == 0x39000000:
            opc, size = (w >> 22) & 3, (w >> 30) & 3
            if not (size == 3 and opc >= 2):
                d = {"op": "LDR_UNSIGNED_VARIANT" if opc else "STR_UNSIGNED_VARIANT",
                     "register": rt, "base": rn, "width": 1 << size,
                     "offset": ((w >> 10) & 4095) << size, "opc": opc}
                if opc:
                    writes = [rt]
        elif (w & 0x1f800000) == 0x12800000 and ((w >> 29) & 3) != 1:
            d = {"op": "MOVE_WIDE", "dest": rt, "opc": (w >> 29) & 3,
                 "imm": (w >> 5) & 0xffff, "shift": ((w >> 21) & 3) * 16}
            writes = [rt]
        elif (w & 0x1f200000) == 0x0b000000:
            d = {"op": "ADD_SUB_REG", "dest": rt, "base": rn, "source": rm}
            writes = [rt]
        elif (w & 0x1f000000) == 0x0a000000:
            d = {"op": "LOGICAL_REG", "dest": rt, "base": rn, "source": rm}
            writes = [rt]
        elif (w & 0x1fe00000) == 0x1a800000:
            d = {"op": "CONDITIONAL_SELECT", "dest": rt, "base": rn, "source": rm}
            writes = [rt]
        elif (w & 0xfffffc1f) == 0xd61f0000:
            d = {"op": "BR", "reg": rn}
        elif (w & 0xfffffc1f) == 0xd65f0000:
            d = {"op": "RET", "reg": rn}
    # Register 31 is zero register or SP, not an x0/x8 definition.
    return {**d, "writes": sorted(set(r for r in writes if r != 31))}


def instruction(word, pc):
    return {"pc": hex(pc), "word": f"0x{word:08x}", **decode(word, pc)}


def backward_candidates(reg, site, rows, predecessors, entries):
    """Reach recognized writes on possible direct edges, not verified paths.

    A call clobbers caller-saved x0/x8; do not walk through it as if the
    register were preserved. Unrecognized instructions are retained as
    unresolved evidence and indirect incoming edges are not enumerated.
    """
    pending = [site]
    visited, candidates, barriers, unknown, boundary = set(), [], [], [], []
    while pending:
        pc = pending.pop()
        if pc in visited:
            continue
        visited.add(pc)
        if pc == START or pc in entries:
            boundary.append(hex(pc))
        if pc != site:
            row = rows[pc]
            if reg in row["writes"]:
                candidates.append(row)
                continue
            if row["op"] in CALLS:
                barriers.append(row)
                continue
            if row["op"] == "other":
                unknown.append({"pc": row["pc"], "word": row["word"]})
        pending.extend(predecessors.get(pc, ()))
    return {"register": reg, "use": hex(site),
            "recognized_candidate_writes": sorted(candidates, key=lambda r: int(r["pc"], 16)),
            "call_clobber_boundaries": sorted(barriers, key=lambda r: int(r["pc"], 16)),
            "unrecognized_instructions_crossed": sorted(unknown, key=lambda r: int(r["pc"], 16)),
            "possible_external_entries": sorted(set(boundary), key=lambda x: int(x, 16)),
            "visited_count": len(visited), "complete_reaching_definitions_proven": False}


def self_test():
    assert decode(0xf9400900, LOAD)["writes"] == [0]
    assert decode(0xa94127e8, START)["writes"] == [8, 9]
    assert decode(0xaa0003f4, CALLEE)["writes"] == [20]
    assert decode(0x94000e70, CALL)["target"] == "0xa5c8"
    assert decode(0xd65f03c0, 0x6c14)["op"] == "RET"


def main():
    self_test()
    url = f"https://raw.githubusercontent.com/{REPO}/{REV}/{SRC}"
    with urlopen(Request(url, headers={"User-Agent": "Armada-OS-879-static"}),
                 timeout=60) as response:
        raw = response.read(1000000)
    digest = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    assert digest == SHA and len(raw) == SIZE
    assert raw[:6] == b"\x7fELF\x02\x01"
    with tempfile.TemporaryDirectory(prefix="armada-879-") as td:
        path = Path(td) / "pm-service"
        path.write_bytes(raw)
        def command(*args):
            return subprocess.run(args, text=True, check=True, capture_output=True,
                                  timeout=30).stdout
        assert re.search(r"Machine:\s+AArch64\b", command("readelf", "-h", str(path)))
        pattern = re.compile(r"^\s*\[\s*\d+\]\s+\.text\s+PROGBITS\s+"
                             r"([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
        matches = [pattern.match(line) for line in command("readelf", "-W", "-S", str(path)).splitlines()]
        matches = [m for m in matches if m]
        assert len(matches) == 1
        addr, offset, size = (int(x, 16) for x in matches[0].groups())
        assert addr % 4 == 0 and offset + size <= len(raw)
        def word(pc):
            assert pc % 4 == 0 and addr <= pc and pc + 4 <= addr + size
            return struct.unpack_from("<I", raw, offset + pc - addr)[0]
        # Previously validated instruction anchors. Do not invent new anchors.
        expected = {LOAD: 0xf9400900, 0x6bd8: 0xf940240a, CALL: 0x94000e70,
                    0xa5f0: 0xaa0003f4, 0xab14: 0xf9400a80, 0xab1c: 0x94000369}
        for pc, known_word in expected.items():
            assert word(pc) == known_word, (hex(pc), hex(word(pc)), hex(known_word))
        assert decode(word(0x6c04), 0x6c04) == {"op": "MOV_X", "dest": 1, "source": 3, "writes": [1]}
        rows = {pc: instruction(word(pc), pc) for pc in range(START, END, 4)}
        predecessors = defaultdict(set)
        entries = defaultdict(list)
        branch_rows = []
        for pc in range(addr, addr + size - 3, 4):
            i = base_decode(word(pc), pc)
            if i.get("target") is None:
                continue
            target = int(i["target"], 16)
            if START <= target < END and (pc not in rows or i["op"] == "BL"):
                entries[target].append({"pc": hex(pc), **i})
        for pc, row in rows.items():
            op = row["op"]
            successors = []
            if op == "B" or op in CONDITIONAL:
                successors.append(int(row["target"], 16))
            if op not in {"B", "RET", "BR"}:
                successors.append(pc + 4)
            for successor in successors:
                if successor in rows:
                    predecessors[successor].add(pc)
            if op in CONDITIONAL | CALLS | {"B", "RET", "BR"}:
                branch_rows.append(row)
        result = {
            "step": 879, "blob_sha1": digest, "blob_verified": True,
            "bytes": len(raw), "window_half_open": [hex(START), hex(END)],
            "anchors": [instruction(word(pc), pc) for pc in expected],
            "x8_window_writes": [r for r in rows.values() if 8 in r["writes"] and int(r["pc"], 16) < LOAD],
            "x8_at_object_load": backward_candidates(8, LOAD, rows, predecessors, entries),
            "x0_at_opening_routine_call": backward_candidates(0, CALL, rows, predecessors, entries),
            "direct_incoming_entries": {hex(pc): edges for pc, edges in sorted(entries.items())},
            "local_branch_inventory": branch_rows,
            "complete_cfg_proven": False, "x8_object_identity_proven": False,
            "path_field_initialization_proven": False, "dev_subsys_modem_pathname_proven": False,
            "first_modem_start_proven": False, "smem_item134_order_proven": False,
            "vendor_execution": False, "phone_operations": 0,
        }
        print("STEP879_GIT_BLOB=PASS")
        # One raw+decoded instruction per line, including unknown words.
        for row in rows.values():
            print("STEP879_INSN=" + json.dumps(row, sort_keys=True))
        print("STEP879_X8_WINDOW_WRITES=" + json.dumps(result["x8_window_writes"], sort_keys=True))
        print("STEP879_X8_CANDIDATES=" + json.dumps(result["x8_at_object_load"], sort_keys=True))
        print("STEP879_X0_CANDIDATES=" + json.dumps(result["x0_at_opening_routine_call"], sort_keys=True))
        print("STEP879_RESULT_JSON=" + json.dumps(result, sort_keys=True))
        print("STEP879_COMPLETE_CFG_PROVEN=false")
        print("STEP879_MODEM_FIRST_START_PROVEN=false")
        print("STEP879_PHONE_OPERATIONS=0")


if __name__ == "__main__":
    main()
