#!/usr/bin/env python3
"""Step 880: identify static entry references and candidate incoming parameters.

Pinned AArch64 ELF bytes only. Scan direct branches, candidate address
materialization, symbol/FDE metadata and standard/Android packed relocations.
Inventory possible x0 container initialization; no indirect call resolution,
type inference, vendor execution or phone access.
"""
import hashlib
import json
import re
import runpy
import struct
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

PREV = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-pm-service-caller-x8-provenance-879.py")))
REPO, REV, SRC, SHA, SIZE = (PREV[k] for k in ("REPO", "REV", "SRC", "SHA", "SIZE"))
decode, instruction = PREV["decode"], PREV["instruction"]
ENTRY, END = 0x6b88, 0x6c18
CONTROL = {"B", "BL", "BR", "BLR", "RET", "B.cond", "CBZ_CBNZ", "TBZ_TBNZ"}


def sleb(buf, pos):
    value, shift = 0, 0
    while True:
        assert pos < len(buf) and shift < 70, ("invalid SLEB128", pos)
        byte = buf[pos]
        pos += 1
        value |= (byte & 127) << shift
        shift += 7
        if not byte & 128:
            return value - (1 << shift) if byte & 64 else value, pos


def packed_relocations(buf, rela):
    # Android APS2 grouped SLEB128 relocation stream.
    assert buf[:4] == b"APS2"
    pos = 4
    def read():
        nonlocal pos
        value, pos = sleb(buf, pos)
        return value
    count, off = read(), read()
    assert 0 <= count <= 1000000
    addend, result = 0, []
    while len(result) < count:
        length, flags = read(), read()
        assert 0 < length <= count - len(result) and 0 <= flags <= 15
        assert rela or not flags & 8
        delta = read() if flags & 2 else None
        info = read() if flags & 1 else None
        add_delta = read() if flags & 8 and flags & 4 else None
        if not flags & 8:
            addend = 0
        for _ in range(length):
            off += delta if delta is not None else read()
            ri = info if info is not None else read()
            if flags & 8:
                addend += add_delta if add_delta is not None else read()
            result.append((off, ri, addend if rela else None))
    return result


def relr_offsets(buf):
    assert len(buf) % 8 == 0
    base = None
    for (entry,) in struct.iter_unpack("<Q", buf):
        if not entry & 1:
            yield entry
            base = entry + 8
        else:
            assert base is not None
            for bit in range(1, 64):
                if entry & (1 << bit):
                    yield base + (bit - 1) * 8
            base += 63 * 8


def self_test():
    assert sleb(bytes([0x7f]), 0) == (-1, 1)
    assert sleb(bytes([0x81, 0x01]), 0) == (129, 2)
    # Two packed RELA entries: offset delta +8, grouped info=5,
    # addend deltas +4 and +4 (grouped flags=15).
    assert packed_relocations(b"APS2" + bytes([2, 0, 2, 15, 8, 5, 4]), True) == [
        (8, 5, 4), (16, 5, 8)]
    assert list(relr_offsets(struct.pack("<QQ", 0x1000, 0b1011))) == [
        0x1000, 0x1008, 0x1018]


def main():
    self_test()
    url = f"https://raw.githubusercontent.com/{REPO}/{REV}/{SRC}"
    with urlopen(Request(url, headers={"User-Agent": "Armada-OS-880-static"}), timeout=60) as response:
        raw = response.read(1000000)
    digest = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    assert digest == SHA and len(raw) == SIZE and raw[:6] == b"\x7fELF\x02\x01"
    assert struct.unpack_from("<H", raw, 18)[0] == 183  # EM_AARCH64
    shoff = struct.unpack_from("<Q", raw, 40)[0]
    entsize, count, stridx = struct.unpack_from("<HHH", raw, 58)
    assert entsize == 64 and 0 < stridx < count and shoff + count * entsize <= len(raw)
    headers = [struct.unpack_from("<IIQQQQIIQQ", raw, shoff + i * entsize) for i in range(count)]
    strings = raw[headers[stridx][4]:headers[stridx][4] + headers[stridx][5]]
    def cstring(buf, off):
        assert 0 <= off < len(buf)
        return buf[off:].split(b"\0", 1)[0].decode("utf-8", errors="replace")
    sections = []
    for i, (name, typ, flags, addr, off, size, link, info, align, es) in enumerate(headers):
        assert typ == 8 or off + size <= len(raw)  # SHT_NOBITS has no file bytes
        sections.append(dict(index=i, name=cstring(strings, name), type=typ,
                             flags=flags, addr=addr, off=off, size=size, link=link, ent=es))
    def data(s):
        assert s["type"] != 8
        return raw[s["off"]:s["off"] + s["size"]]
    def location(va, size=1):
        for s in sections:
            if s["flags"] & 2 and s["type"] != 8 and s["addr"] <= va and va + size <= s["addr"] + s["size"]:
                return s
        return None
    def read_va(va, size=8):
        s = location(va, size)
        if s is None:
            return None
        pos = s["off"] + va - s["addr"]
        return int.from_bytes(raw[pos:pos + size], "little")
    t = next(s for s in sections if s["name"] == ".text")
    assert t["addr"] % 4 == 0 and t["size"] % 4 == 0
    def word(pc):
        assert t["addr"] <= pc and pc + 4 <= t["addr"] + t["size"] and pc % 4 == 0
        return struct.unpack_from("<I", raw, t["off"] + pc - t["addr"])[0]
    anchors = {0x6b84: 0x14001186, ENTRY: 0xa9bf7bfd, 0x6b8c: 0x910003fd,
               0x6b90: 0xf9401408, 0x6b94: 0x91008009, 0x6b98: 0xaa0103e3,
               0x6bc8: 0xf9400508, 0x6bd4: 0xf9400900, 0x6c08: 0x94000e70,
               0x6c14: 0xd65f03c0}
    for pc, expected in anchors.items():
        assert word(pc) == expected, (hex(pc), hex(word(pc)), hex(expected))
    rows = {pc: instruction(word(pc), pc) for pc in range(t["addr"], t["addr"] + t["size"], 4)}
    def context(pc, before=40, after=4):
        return [rows[p] for p in range(pc - before, pc + after, 4) if p in rows]
    symbols = {}
    for s in sections:
        if s["type"] not in (2, 11):
            continue
        assert s["ent"] == 24 and s["size"] % 24 == 0
        names = data(sections[s["link"]])
        symbols[s["index"]] = [
            dict(name=cstring(names, name), info=info, shndx=shndx, value=value, size=size)
            for name, info, other, shndx, value, size in struct.iter_unpack("<IBBHQQ", data(s))]
    def symbols_at(va):
        return sorted({x["name"] for table in symbols.values() for x in table if x["shndx"]
                       and x["name"] and (x["value"] == va or x["value"] <= va < x["value"] + x["size"])})
    relocations, section_counts = [], {}
    for s in sections:
        typ = s["type"]
        if typ in (4, 9):
            fmt = "<QQq" if typ == 4 else "<QQ"
            assert s["size"] % struct.calcsize(fmt) == 0
            rels = [(r[0], r[1], r[2] if typ == 4 else None)
                    for r in struct.iter_unpack(fmt, data(s))]
        elif typ in (0x60000001, 0x60000002):
            rels = packed_relocations(data(s), typ == 0x60000002)
        elif typ in (19, 0x6fffff00):
            rels = [(off, 1027, None) for off in relr_offsets(data(s))]
        else:
            continue
        section_counts[s["name"]] = len(rels)
        for off, ri, add in rels:
            code, symidx = ri & 0xffffffff, ri >> 32
            file_value = read_va(off)
            if add is None:
                add = file_value
            symtab = symbols.get(s["link"], [])
            sym = symtab[symidx] if 0 < symidx < len(symtab) else None
            target = None
            if code == 1027 and symidx == 0:  # R_AARCH64_RELATIVE image-relative target
                target = add
            elif code == 257 and sym and sym["shndx"] and add is not None:  # ABS64
                target = sym["value"] + add
            loc = location(off)
            relocations.append(dict(section=s["name"], slot=hex(off), type=code,
                                    symbol=sym["name"] if sym else None, addend=add,
                                    image_target=hex(target) if target is not None else None,
                                    slot_section=loc["name"] if loc else None))
    matched_relocs = [r for r in relocations if r["image_target"] == hex(ENTRY) or r["addend"] == ENTRY]
    slots = {int(r["slot"], 16) for r in matched_relocs}
    for r in matched_relocs:
        r["slot_symbols"] = symbols_at(int(r["slot"], 16))
    neighbors = [r for r in relocations if any(abs(int(r["slot"], 16) - slot) <= 48 for slot in slots)]
    # Raw aligned pointers are candidates even without relocation evidence.
    literals = []
    for s in sections:
        if s["type"] != 1 or s["name"] == ".text" or not s["flags"] & 2:
            continue
        for width in (4, 8):
            for delta in range((-s["addr"]) % width, s["size"] - width + 1, width):
                if int.from_bytes(raw[s["off"] + delta:s["off"] + delta + width], "little") == ENTRY:
                    literals.append(dict(section=s["name"], width=width,
                                         va=hex(s["addr"] + delta), file_offset=hex(s["off"] + delta)))
    direct_exact, direct_interior, indirect = [], [], []
    for pc, row in rows.items():
        if row["op"] in CONTROL and "target" in row:
            target = int(row["target"], 16)
            if target == ENTRY:
                direct_exact.append(dict(edge=row, caller_window=context(pc)))
            elif ENTRY < target < END and not ENTRY <= pc < END:
                direct_interior.append(dict(edge=row, caller_window=context(pc)))
        if row["op"] in {"BR", "BLR"}:
            preceding = context(pc, 48, 0)
            indirect.append(dict(edge=row, caller_window=preceding,
                                 x0_x1_lexical_writes=[r for r in preceding if set(r["writes"]) & {0, 1}]))
    address_refs = []
    def match_address(va):
        if va == ENTRY:
            return "entry"
        if va in slots:
            return "candidate_relocation_slot"
        if any(0 < slot - va <= 48 and (slot - va) % 8 == 0 for slot in slots):
            return "aligned_before_candidate_slot"
        return None
    for pc, row in rows.items():
        if row["op"] == "ADR":
            va = int(row["address"], 16)
            kind = match_address(va)
            if kind:
                address_refs.append(dict(kind=kind, address=hex(va), materialization=[row]))
        if row["op"] != "ADRP":
            continue
        reg, page = row["dest"], int(row["page"], 16)
        unknown = []
        for q in range(pc + 4, pc + 28, 4):
            nxt = rows.get(q)
            if nxt is None or nxt["op"] in CONTROL:
                break
            if nxt["op"] == "ADD" and nxt.get("base") == reg:
                va = page + nxt["imm"]
                kind = match_address(va)
                if kind:
                    address_refs.append(dict(kind=kind, address=hex(va), materialization=[row, nxt],
                                             unknown_between=unknown.copy()))
            if nxt["op"] == "LDR" and nxt.get("base") == reg:
                va = page + nxt["offset"]
                kind = match_address(va)
                if kind:
                    address_refs.append(dict(kind=kind + "_memory_operand", address=hex(va),
                                             materialization=[row, nxt], unknown_between=unknown.copy()))
            if reg in nxt["writes"]:
                break
            if nxt["op"] == "other":
                unknown.append(nxt["pc"])
    def stores(row):
        if row["op"] == "STR" and row.get("width") == 8 and row.get("base") == 0:
            return [(row["offset"], row["register"])]
        if row["op"] == "STP" and row.get("width") == 8 and row.get("base") == 0 and row["mode"] in ("offset", "non-temporal"):
            return [(row["offset"] + i * 8, reg) for i, reg in enumerate(row["registers"])]
        return []
    field_stores = [{"instruction": r, "fields": [[off, reg] for off, reg in stores(r) if off in (32, 40)]}
                    for r in rows.values() if any(off in (32, 40) for off, reg in stores(r))]
    sentinel_candidates = []
    for pc, row in rows.items():
        if row["op"] != "ADD" or row.get("base") != 0 or row.get("imm") != 32 or row["dest"] in (0, 31):
            continue
        reg = row["dest"]
        unknown = []
        for q in range(pc + 4, pc + 36, 4):
            nxt = rows.get(q)
            if nxt is None or nxt["op"] in CONTROL:
                break
            hits = [[off, r] for off, r in stores(nxt) if off in (32, 40) and r == reg]
            if hits:
                sentinel_candidates.append(dict(address_setup=row, store=nxt, fields=hits,
                                                unknown_between=unknown.copy()))
            if set(nxt["writes"]) & {0, reg}:
                break
            if nxt["op"] == "other":
                unknown.append(nxt["pc"])
    fdes = []
    with tempfile.TemporaryDirectory(prefix="armada-880-") as td:
        f = Path(td) / "pm-service"
        f.write_bytes(raw)
        result = subprocess.run(["readelf", "-W", "-wf", str(f)], check=True, text=True,
                                capture_output=True, timeout=30)
        for line in result.stdout.splitlines():
            m = re.search(r"FDE\b.*\bpc=([0-9a-fA-F]+)\.\.([0-9a-fA-F]+)", line)
            if m:
                lo, hi = (int(v, 16) for v in m.groups())
                if lo <= ENTRY < hi:
                    fdes.append(dict(start=hex(lo), end=hex(hi), exact_start=lo == ENTRY))
    evidence = dict(step=880, blob_verified=True, blob_sha1=digest, bytes=len(raw),
                    entry=hex(ENTRY), entry_window=[rows[pc] for pc in range(ENTRY, END, 4)],
                    entry_symbols=symbols_at(ENTRY), covering_fdes=fdes,
                    direct_exact_edges=direct_exact, direct_interior_edges=direct_interior,
                    relocation_section_counts=section_counts, matching_relocations=matched_relocs,
                    nearby_relocations=neighbors, aligned_entry_literals=literals,
                    address_materialization_candidates=address_refs, indirect_branch_candidates=indirect,
                    x0_field_store_candidates=field_stores, possible_self_pointer_stores=sentinel_candidates,
                    actual_indirect_caller_proven=False, x0_x1_parameter_origin_proven=False,
                    container_type_proven=False, path_field_initialization_proven=False,
                    dev_subsys_modem_pathname_proven=False, first_modem_start_proven=False,
                    smem_item134_order_proven=False, vendor_execution=False, phone_operations=0)
    print("STEP880_GIT_BLOB=PASS")
    for key in ("covering_fdes", "entry_symbols", "direct_exact_edges", "direct_interior_edges",
                "relocation_section_counts", "matching_relocations", "nearby_relocations",
                "aligned_entry_literals", "address_materialization_candidates",
                "possible_self_pointer_stores"):
        print("STEP880_" + key.upper() + "=" + json.dumps(evidence[key], sort_keys=True))
    print("STEP880_INDIRECT_BRANCH_COUNT=" + str(len(indirect)))
    print("STEP880_X0_FIELD_STORE_COUNT=" + str(len(field_stores)))
    print("STEP880_RESULT_JSON=" + json.dumps(evidence, sort_keys=True))
    print("STEP880_FIRST_MODEM_START_PROVEN=false")
    print("STEP880_PHONE_OPERATIONS=0")


if __name__ == "__main__":
    main()
