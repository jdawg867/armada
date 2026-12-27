#!/usr/bin/env python3
"""Step 881: static pm-service function table and Binder dispatch candidates.

Verify both pinned public vendor ELFs before reading data. Reconstruct the
relocation-backed table near 0xc2a8, look for candidate Itanium ABI address
points and vptr stores, and compare with indirect calls in the exact
BnPeripheralManager::onTransact export, if defined in the pinned library.
No runtime dispatch, object identity, pathname, modem start or device claim.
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
    "pixel5a-pm-service-entry-parameter-provenance-880.py")))
decode, instruction = PREV["decode"], PREV["instruction"]
REPO, REV = PREV["REPO"], PREV["REV"]
SOURCES = {
    "pm_service": (PREV["SRC"], PREV["SHA"], PREV["SIZE"]),
    "peripheral_client": ("proprietary/vendor/lib64/libperipheral_client.so",
                          "f7f89cfca6fc660150ff403bde3531885635b2d4", 81320),
}
ENTRY, SLOT, BINDER_SLOT = 0x6b88, 0xc2a8, 0xc2c0
ONTRANSACT = "_ZN7android19BnPeripheralManager10onTransactEjRKNS_6ParcelEPS1_j"
CONTROL = PREV["CONTROL"]


def command(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True, timeout=30).stdout


class Elf:
    def __init__(self, raw, path):
        self.raw, self.path = raw, path
        assert raw[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<H", raw, 18)[0] == 183
        shoff = struct.unpack_from("<Q", raw, 40)[0]
        es, count, stridx = struct.unpack_from("<HHH", raw, 58)
        assert es == 64 and 0 < stridx < count and shoff + count * es <= len(raw)
        headers = [struct.unpack_from("<IIQQQQIIQQ", raw, shoff + i * es) for i in range(count)]
        strings = raw[headers[stridx][4]:headers[stridx][4] + headers[stridx][5]]
        self.sections = []
        for i, (name, typ, flags, va, off, size, link, info, align, ent) in enumerate(headers):
            assert typ == 8 or off + size <= len(raw)
            self.sections.append(dict(index=i, name=self.cstring(strings, name), type=typ, flags=flags,
                                      va=va, off=off, size=size, link=link, ent=ent))
        self.named = {s["name"]: s for s in self.sections}
        self.symtabs = {}
        for s in self.sections:
            if s["type"] not in (2, 11):
                continue
            assert s["ent"] == 24 and s["size"] % 24 == 0
            names = self.data(self.sections[s["link"]])
            self.symtabs[s["index"]] = [
                dict(name=self.cstring(names, name), type=info & 15, bind=info >> 4,
                     shndx=shndx, value=value, size=size)
                for name, info, other, shndx, value, size
                in struct.iter_unpack("<IBBHQQ", self.data(s))]
        self.symbols = [x for table in self.symtabs.values() for x in table if x["name"]]
        self.relocations = []
        self.relocation_counts = {}
        for s in self.sections:
            typ = s["type"]
            if typ in (4, 9):
                fmt = "<QQq" if typ == 4 else "<QQ"
                assert s["size"] % struct.calcsize(fmt) == 0
                rr = [(r[0], r[1], r[2] if typ == 4 else None)
                      for r in struct.iter_unpack(fmt, self.data(s))]
            elif typ in (0x60000001, 0x60000002):
                rr = PREV["packed_relocations"](self.data(s), typ == 0x60000002)
            elif typ in (19, 0x6fffff00):
                rr = [(off, 1027, None) for off in PREV["relr_offsets"](self.data(s))]
            else:
                continue
            self.relocation_counts[s["name"]] = len(rr)
            table = self.symtabs.get(s["link"], [])
            for off, info, add in rr:
                code, idx = info & 0xffffffff, info >> 32
                if add is None:
                    add = self.read_va(off)
                sym = table[idx] if 0 < idx < len(table) else None
                target = None
                if code == 1027 and idx == 0:
                    target = add
                elif code == 257 and sym and sym["shndx"] and add is not None:
                    target = sym["value"] + add
                dest = self.location(target) if target is not None else None
                self.relocations.append(dict(section=s["name"], slot=off, type=code, addend=add,
                                             symbol=sym["name"] if sym else None,
                                             symbol_type=sym["type"] if sym else None,
                                             target=target,
                                             target_section=dest["name"] if dest else None))
        self.by_slot = {}
        for r in self.relocations:
            self.by_slot.setdefault(r["slot"], []).append(r)
        self.fdes = []
        for line in command("readelf", "-W", "-wf", str(path)).splitlines():
            m = re.search(r"FDE\b.*\bpc=([0-9a-fA-F]+)\.\.([0-9a-fA-F]+)", line)
            if m:
                self.fdes.append(tuple(int(v, 16) for v in m.groups()))
        t = self.named[".text"]
        assert t["va"] % 4 == 0 and t["size"] % 4 == 0
        self.rows = {pc: instruction(self.read_va(pc, 4), pc)
                     for pc in range(t["va"], t["va"] + t["size"], 4)}

    @staticmethod
    def cstring(data, start):
        assert 0 <= start < len(data)
        return data[start:].split(b"\0", 1)[0].decode("utf-8", errors="replace")

    def data(self, section):
        assert section["type"] != 8
        return self.raw[section["off"]:section["off"] + section["size"]]

    def location(self, va, size=1):
        return next((s for s in self.sections if s["flags"] & 2 and s["type"] != 8
                     and s["va"] <= va and va + size <= s["va"] + s["size"]), None)

    def read_va(self, va, size=8):
        sec = self.location(va, size)
        if sec is None:
            return None
        off = sec["off"] + va - sec["va"]
        return int.from_bytes(self.raw[off:off + size], "little")

    def names_at(self, va):
        return sorted({s["name"] for s in self.symbols if s["shndx"] and
                       (s["value"] == va or s["value"] <= va < s["value"] + s["size"])})

    def describe(self, va):
        r = self.by_slot.get(va, [])
        assert len(r) <= 1, ("multiple relocs in qword", hex(va))
        value = self.read_va(va)
        row = dict(slot=hex(va), raw=hex(value) if value is not None else None,
                   raw_signed=(value - (1 << 64) if value & (1 << 63) else value)
                   if value is not None else None)
        if r:
            rel = r[0]
            target = rel["target"]
            row["relocation"] = {**rel, "slot": hex(va),
                                 "target": hex(target) if target is not None else None}
            if target is not None:
                row["target_symbols"] = self.names_at(target)
                row["target_exact_fde"] = [dict(start=hex(lo), end=hex(hi)) for lo, hi in self.fdes if lo == target]
        return row


def fetch(label, td):
    source, expected, size = SOURCES[label]
    req = Request(f"https://raw.githubusercontent.com/{REPO}/{REV}/{source}",
                  headers={"User-Agent": "Armada-OS-881-static"})
    with urlopen(req, timeout=60) as response:
        raw = response.read(1000000)
    digest = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    assert digest == expected and len(raw) == size, label
    path = Path(td) / label
    path.write_bytes(raw)
    return Elf(raw, path), dict(path=source, blob_sha1=digest, bytes=len(raw))


def function_slot(elf, va):
    rr = elf.by_slot.get(va, [])
    return len(rr) == 1 and (rr[0]["target_section"] in (".text", ".plt")
                             or rr[0]["symbol_type"] == 2)


def candidates(elf):
    # A candidate address point is preceded by a plausible nonrelocated
    # signed offset-to-top and null or typeinfo relocation, followed by
    # UNBROKEN function-pointer slots through the target entry.
    out = []
    for ap in range(SLOT - 0x100, SLOT + 1, 8):
        header = ap - 16
        raw = elf.read_va(header)
        if raw is None or header in elf.by_slot:
            continue
        top = raw - (1 << 64) if raw & (1 << 63) else raw
        if top > 0 or top < -4096 or top % 8:
            continue
        ti = elf.by_slot.get(ap - 8, [])
        null_ti = not ti and elf.read_va(ap - 8) == 0
        named_ti = len(ti) == 1 and (ti[0]["symbol"] or "").startswith("_ZTI")
        if not (null_ti or named_ti):
            continue
        slots = list(range(ap, SLOT + 1, 8))
        if not all(function_slot(elf, x) for x in slots):
            continue
        following = []
        for x in range(ap, SLOT + 0x88, 8):
            if not function_slot(elf, x):
                break
            following.append(hex(x))
        out.append(dict(address_point=hex(ap), header=hex(header), offset_to_top=top,
                        typeinfo_kind="null" if null_ti else "named_relocation",
                        slot_byte_offset=SLOT - ap, slot_index=(SLOT - ap) // 8,
                        consecutive_function_slots=following, header_rows=[elf.describe(header), elf.describe(ap - 8)]))
    return out


def address_refs(elf, aps):
    targets = {}
    for a in aps:
        for key in ("header", "address_point"):
            targets.setdefault(int(a[key], 16), []).append(key)
    # A relocation-backed GOT/data cell may hold a pointer to an AP/header.
    cells = {r["slot"]: r["target"] for r in elf.relocations if r["target"] in targets}
    refs = []
    def follow_store(pc, reg):
        found, unknown = [], []
        for q in range(pc + 4, pc + 52, 4):
            row = elf.rows.get(q)
            if row is None or row["op"] in CONTROL:
                break
            if row["op"] in ("STR", "STR_INDEXED") and row.get("width") == 8 and row.get("register") == reg:
                found.append(dict(instruction=row, unknown_between=unknown.copy()))
            if row["op"] == "STP" and row.get("width") == 8 and reg in row.get("registers", []):
                found.append(dict(instruction=row, unknown_between=unknown.copy()))
            if reg in row["writes"]:
                break
            if row["op"] == "other":
                unknown.append(row["pc"])
        return found
    def addref(row, other, addr, dest, unknown, mode, cell=None):
        refs.append(dict(address=hex(addr), kinds=targets[addr], mode=mode,
                         via_relocated_cell=hex(cell) if cell is not None else None,
                         materialization=[row] if other is None else [row, other],
                         unknown_between=unknown.copy(),
                         possible_vptr_stores=follow_store(int((other or row)["pc"], 16), dest)))
    for pc, row in elf.rows.items():
        if row["op"] == "ADR":
            va = int(row["address"], 16)
            if va in targets:
                addref(row, None, va, row["dest"], [], "ADR")
        if row["op"] != "ADRP":
            continue
        reg, page = row["dest"], int(row["page"], 16)
        unknown = []
        for q in range(pc + 4, pc + 52, 4):
            n = elf.rows.get(q)
            if n is None or n["op"] in CONTROL:
                break
            if n["op"] == "ADD" and n.get("base") == reg:
                va = page + n["imm"]
                if va in targets:
                    addref(row, n, va, n["dest"], unknown, "ADRP_ADD")
            if n["op"] == "LDR" and n.get("width") == 8 and n.get("base") == reg:
                cell = page + n["offset"]
                if cell in cells:
                    addref(row, n, cells[cell], n["register"], unknown, "ADRP_LDR", cell)
            if reg in n["writes"]:
                break
            if n["op"] == "other":
                unknown.append(n["pc"])
    return refs


def binder_dispatch(elf, aps):
    defs = {}
    for s in elf.symbols:
        if s["name"] == ONTRANSACT and s["shndx"] and s["type"] == 2 and s["size"]:
            defs[(s["value"], s["size"])] = s
    functions = []
    for (start, size), sym in defs.items():
        assert size % 4 == 0 and start in elf.rows and start + size - 4 in elf.rows
        calls = []
        for pc in range(start, start + size, 4):
            row = elf.rows[pc]
            if row["op"] not in ("BLR", "BR"):
                continue
            # Bounded lexical backwards scan. Stop at control transfer;
            # unknown words are explicitly reported, no CFG/alias proof.
            def previous_write(reg, before, limit=12):
                unknown = []
                for q in range(before - 4, max(start - 4, before - 4 * (limit + 1)), -4):
                    r = elf.rows[q]
                    if r["op"] in CONTROL:
                        return None, unknown, r
                    if reg in r["writes"]:
                        return r, unknown, None
                    if r["op"] == "other":
                        unknown.append(r["pc"])
                return None, unknown, None
            target_load, unknown, barrier = previous_write(row["reg"], pc)
            vptr_load = None
            upstream_unknown = []
            upstream_barrier = None
            matches = []
            if target_load and target_load["op"] == "LDR" and target_load.get("width") == 8:
                vptr_load, upstream_unknown, upstream_barrier = previous_write(
                    target_load["base"], int(target_load["pc"], 16))
                for a in aps:
                    if target_load["offset"] == a["slot_byte_offset"]:
                        matches.append(dict(address_point=a["address_point"],
                                            slot_offset=target_load["offset"],
                                            slot_index=a["slot_index"]))
            calls.append(dict(call=row, target_writer=target_load, upstream_base_writer=vptr_load,
                              unknown_before_target=unknown, upstream_unknown=upstream_unknown,
                              call_search_barrier=barrier, base_search_barrier=upstream_barrier,
                              matching_candidate_slot_offsets=matches,
                              context=[elf.rows[q] for q in range(max(start, pc - 48), pc + 4, 4)]))
        functions.append(dict(symbol=sym["name"], start=hex(start), end=hex(start + size), size=size,
                              indirect_calls=calls,
                              function_exact_fde=[dict(start=hex(lo),end=hex(hi)) for lo, hi in elf.fdes if lo == start]))
    return functions


def main():
    with tempfile.TemporaryDirectory(prefix="armada-881-") as td:
        pm, pm_id = fetch("pm_service", td)
        lib, lib_id = fetch("peripheral_client", td)
        # Verify Step 880 relocation and candidate function boundary.
        assert any(r["type"] == 1027 and r["target"] == ENTRY for r in pm.by_slot[SLOT])
        assert any(r["type"] == 257 and r["symbol"] == ONTRANSACT for r in pm.by_slot[BINDER_SLOT])
        assert (ENTRY, 0x6c18) in pm.fdes
        sec = pm.named[".data.rel.ro"]
        assert sec["va"] <= SLOT < sec["va"] + sec["size"]
        low = max(sec["va"], SLOT - 0x100)
        high = min(sec["va"] + sec["size"], SLOT + 0x100)
        table = [pm.describe(va) for va in range(low, high - 7, 8)]
        aps = candidates(pm)
        refs = address_refs(pm, aps)
        dispatch = binder_dispatch(lib, aps)
        evidence = dict(step=881, blob_verified=True, sources={"pm_service": pm_id,
                        "peripheral_client": lib_id},
                        table_section={"name": sec["name"], "start": hex(sec["va"]),
                                       "size": sec["size"]},
                        table_window=[hex(low),hex(high)], target_entry=hex(ENTRY),
                        target_slot=hex(SLOT), table_rows=table,
                        candidate_address_points=aps, materialization_candidates=refs,
                        pm_service_vtable_symbols=[s for s in pm.symbols if s["name"].startswith(("_ZTV", "_ZTI"))],
                        libperipheral_client_ontransact_definitions=dispatch,
                        pm_service_relocation_counts=pm.relocation_counts,
                        peripheral_client_relocation_counts=lib.relocation_counts,
                        table_owner_proven=False, actual_virtual_dispatch_proven=False,
                        x0_x1_parameter_origin_proven=False,
                        path_field_initialization_proven=False, dev_subsys_modem_pathname_proven=False,
                        first_modem_start_proven=False, smem_item134_order_proven=False,
                        vendor_execution=False, phone_operations=0)
        print("STEP881_PINNED_ELFS=PASS")
        for key in ("candidate_address_points","materialization_candidates",
                    "libperipheral_client_ontransact_definitions"):
            print("STEP881_" + key.upper() + "=" + json.dumps(evidence[key], sort_keys=True))
        print("STEP881_RESULT_JSON=" + json.dumps(evidence, sort_keys=True))
        print("STEP881_MODEM_FIRST_START_PROVEN=false")
        print("STEP881_PHONE_OPERATIONS=0")


if __name__ == "__main__":
    main()
