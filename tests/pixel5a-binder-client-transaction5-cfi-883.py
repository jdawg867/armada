#!/usr/bin/env python3
"""Step 883: client-side Binder transaction 5, server w2 and CFI evidence.

Read and verify the same pinned public ELF bytes. No vendor execution or
device access. Candidate proxy methods/virtual tables and CFI comparisons
are static evidence only; unknown control flow, aliases and runtime object
identity remain unresolved.
"""
import json
import runpy
import tempfile
from pathlib import Path

PREV = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-binder-transaction-register-provenance-882.py")))
FETCH, extend, plt_map = PREV["FETCH"], PREV["extend"], PREV["plt_map"]
START, END, CALL = PREV["START"], PREV["END"], PREV["TARGET_CALL"]
CONTROL = {"B", "BL", "BR", "BLR", "RET", "B.cond", "CBZ_CBNZ", "TBZ_TBNZ"}
TYPE_ID = 0xc0c046b2cfa81838
SERVICE_AP = 0xc268


def rows_for(elf):
    return {pc: extend(row) for pc, row in elf.rows.items()}


def preceding_write(rows, low, before, reg, count=24):
    unknown = []
    for pc in range(before - 4, max(low - 4, before - 4 * (count + 1)), -4):
        row = rows.get(pc)
        if row is None or row["op"] in CONTROL:
            return None, unknown, row
        if reg in row["writes"]:
            return row, unknown, None
        if row["op"] == "other":
            unknown.append(row)
    return None, unknown, None


def direct_calls(elf, rows, plt):
    out = {}
    for pc, row in rows.items():
        if row["op"] == "BL":
            addr = int(row["target"], 16)
            out[pc] = dict(instruction=row, plt_import=plt.get(addr), local_symbols=elf.names_at(addr))
    return out


def call_context(rows, start, end, pc, before=36, after=8):
    return [rows[q] for q in range(max(start, pc - before), min(end, pc + after), 4) if q in rows]


def call_candidate(rows, start, end, pc, direct, elf):
    row = rows[pc]
    w1, unknown, barrier = preceding_write(rows, start, pc, 1)
    target = base = None
    target_unknown = base_unknown = []
    if row["op"] in ("BLR", "BR"):
        target, target_unknown, _ = preceding_write(rows, start, pc, row["reg"])
        if target and target["op"] == "LDR" and target.get("width") == 8:
            base, base_unknown, _ = preceding_write(rows, start, int(target["pc"], 16), target["base"])
    code = None
    if w1 and w1["op"] == "MOVE_WIDE" and w1.get("opc") == 2:
        code = (w1["imm"] << w1["shift"]) & ((1 << (64 if int(w1["word"], 16) >> 31 else 32)) - 1)
    return dict(call=row, direct_import=direct.get(pc, {}).get("plt_import"),
                code_register_writer=w1, recognized_immediate_code=code,
                code_search_unknowns=unknown, code_search_barrier=barrier,
                indirect_target_writer=target, upstream_target_base_writer=base,
                target_search_unknowns=target_unknown, base_search_unknowns=base_unknown,
                context=call_context(rows, start, end, pc))


def function_slot(elf, va):
    rels = elf.by_slot.get(va, [])
    return len(rels) == 1 and (rels[0]["target_section"] in (".text", ".plt") or rels[0]["symbol_type"] == 2)


def pointer_tables(elf, entry):
    """Find relocation-backed entry slots and candidate contiguous APs."""
    matches = []
    for rel in elf.relocations:
        if rel["target"] != entry:
            continue
        slot = rel["slot"]
        location = elf.location(slot)
        if location is None or location["name"] != ".data.rel.ro":
            continue
        candidates = []
        for ap in range(max(location["va"] + 16, slot - 0x100), slot + 1, 8):
            raw = elf.read_va(ap - 16)
            if raw is None or ap - 16 in elf.by_slot:
                continue
            top = raw - (1 << 64) if raw & (1 << 63) else raw
            if not -4096 <= top <= 0 or top % 8:
                continue
            ti = elf.by_slot.get(ap - 8, [])
            if not ((not ti and elf.read_va(ap - 8) == 0) or
                    (len(ti) == 1 and (ti[0]["symbol"] or "").startswith("_ZTI"))):
                continue
            if not all(function_slot(elf, a) for a in range(ap, slot + 1, 8)):
                continue
            candidates.append(dict(address_point=hex(ap), header=hex(ap - 16),
                                   offset_to_top=top, slot_byte_offset=slot - ap,
                                   slot_index=(slot - ap) // 8))
        low, high = max(location["va"], slot - 64), min(location["va"] + location["size"], slot + 72)
        matches.append(dict(slot=hex(slot), relocation=elf.describe(slot),
                            candidate_address_points=candidates,
                            nearby_table_rows=[elf.describe(a) for a in range(low, high - 7, 8)]))
    return matches


def proxy_candidates(elf, rows, plt):
    direct = direct_calls(elf, rows, plt)
    functions = []
    for start, end in sorted(set(elf.fdes)):
        if start not in rows or end - 4 not in rows or end <= start:
            continue
        calls = [v for pc, v in direct.items() if start <= pc < end]
        writes64 = [c for c in calls if "writeInt64" in (c["plt_import"] or "")]
        writes32 = [c for c in calls if "writeInt32" in (c["plt_import"] or "")]
        if not writes64 and not writes32:
            continue
        dispatches = []
        for pc in range(start, end, 4):
            row = rows[pc]
            if row["op"] in ("BLR", "BR") or (row["op"] == "BL" and "transact" in (direct.get(pc, {}).get("plt_import") or "").lower()):
                dispatches.append(call_candidate(rows, start, end, pc, direct, elf))
        code5 = [d for d in dispatches if d["recognized_immediate_code"] == 5]
        both_before = [d for d in code5 if any(int(c["instruction"]["pc"], 16) < int(d["call"]["pc"], 16) for c in writes64)
                       and any(int(c["instruction"]["pc"], 16) < int(d["call"]["pc"], 16) for c in writes32)]
        # Keep compact serialization inventory for every relevant FDE, with
        # richer direct-call and relocation details for matching candidates.
        record = dict(start=hex(start), end=hex(end), symbols=elf.names_at(start),
                      write_int64_calls=writes64, write_int32_calls=writes32,
                      indirect_or_transact_calls=dispatches,
                      code5_and_both_serializers_lexically_preceding=both_before)
        if both_before:
            record["direct_calls"] = calls
            record["serializer_contexts"] = [
                dict(call=c, context=call_context(rows, start, end, int(c["instruction"]["pc"], 16)))
                for c in writes64 + writes32]
            record["entry_pointer_tables"] = pointer_tables(elf, start)
        functions.append(record)
    return functions, direct


def wrapper_candidates(elf, rows, direct, proxy):
    offsets = {64}
    proxy_starts = set()
    for f in proxy:
        if not f["code5_and_both_serializers_lexically_preceding"]:
            continue
        proxy_starts.add(int(f["start"], 16))
        for table in f.get("entry_pointer_tables", []):
            offsets.update(a["slot_byte_offset"] for a in table["candidate_address_points"])
    unique = {}
    for sym in elf.symbols:
        name = sym["name"]
        if sym["shndx"] and sym["type"] == 2 and sym["size"] and (
                name.startswith("pm_client_") or name.startswith("pm_") or
                "PeripheralManager" in name):
            unique[(name, sym["value"], sym["size"])] = sym
    functions = []
    for (name, start, size) in sorted(unique):
        end = start + size
        if start not in rows or end - 4 not in rows or size % 4:
            continue
        matches, direct_hits = [], []
        for pc in range(start, end, 4):
            row = rows[pc]
            if row["op"] in ("BLR", "BR"):
                c = call_candidate(rows, start, end, pc, direct, elf)
                target = c["indirect_target_writer"]
                if target and target["op"] == "LDR" and target.get("width") == 8 and target.get("offset") in offsets:
                    matches.append(c)
            if row["op"] == "BL" and int(row["target"], 16) in proxy_starts:
                direct_hits.append(direct[pc])
        functions.append(dict(symbol=name, start=hex(start), end=hex(end),
                              matching_virtual_dispatch_offsets=matches,
                              direct_calls_to_proxy_candidates=direct_hits))
    return functions


def wide_value(row, previous):
    if row["op"] != "MOVE_WIDE":
        return None
    bits = 64 if int(row["word"], 16) & (1 << 31) else 32
    mask = (1 << bits) - 1
    imm, shift, opc = row["imm"], row["shift"], row["opc"]
    if opc == 2:
        return (imm << shift) & mask
    if opc == 0:
        return ~(imm << shift) & mask
    if opc == 3 and previous is not None:
        return ((previous & ~(0xffff << shift)) | (imm << shift)) & mask
    return None


def cfi_evidence(elf, rows, plt):
    defs = {}
    for sym in elf.symbols:
        if sym["name"] == "__cfi_check" and sym["shndx"] and sym["size"]:
            defs[(sym["value"], sym["size"])] = sym
    records = []
    for (start, size), sym in sorted(defs.items()):
        end = start + size
        rec = dict(symbol=sym["name"], start=hex(start), end=hex(end), size=size)
        if size % 4 or start not in rows or end - 4 not in rows:
            rec["in_text"] = False
            records.append(rec)
            continue
        constants, chains, hits = {}, {}, []
        addresses = []
        for pc in range(start, end, 4):
            row = rows[pc]
            if row["op"] in CONTROL:
                constants.clear()
                chains.clear()
                continue
            if row["op"] == "MOVE_WIDE":
                reg = row["dest"]
                value = wide_value(row, constants.get(reg))
                chain = chains.get(reg, []) + [row] if row["opc"] == 3 else [row]
                if value is not None:
                    constants[reg], chains[reg] = value, chain
                    if value == TYPE_ID:
                        hits.append(dict(register=reg, type_id=hex(value), materialization=chain,
                                         following_context=call_context(rows, start, end, pc, 8, 64)))
                else:
                    constants.pop(reg, None)
                    chains.pop(reg, None)
            else:
                for reg in row["writes"]:
                    constants.pop(reg, None)
                    chains.pop(reg, None)
                if row["op"] == "other":
                    # Unknown words cannot be assumed transparent.
                    constants.clear()
                    chains.clear()
            if row["op"] == "ADRP":
                reg, page = row["dest"], int(row["page"], 16)
                for q in range(pc + 4, min(end, pc + 28), 4):
                    d = rows[q]
                    if d["op"] in CONTROL:
                        break
                    if d["op"] == "ADD_IMM" and d["base"] == reg:
                        va = page + d["imm"]
                        if abs(va - SERVICE_AP) <= 0x200:
                            addresses.append(dict(address=hex(va), relative_to_candidate_ap=va - SERVICE_AP,
                                                  materialization=[row, d]))
                    if reg in d["writes"] or d["op"] == "other":
                        break
        rec.update(in_text=True, exact_type_id_materializations=hits,
                   near_service_candidate_ap_materializations=addresses,
                   all_words=[rows[pc] for pc in range(start, end, 4)] if size <= 8192 else [])
        records.append(rec)
    return records


def server_w2(elf, rows, plt):
    case_rows = {pc: rows[pc] for pc in range(START, END, 4)}
    for pc, word in {0xe7f0: 0x940002c4, 0xe800: 0x2a0003e2, 0xeaa8: 0xb9000fe2,
                     0xeaac: 0x94000169, 0xeab0: 0xb9400fe2, 0xeab4: 0x17ffff60}.items():
        assert elf.read_va(pc, 4) == word
    reached, preds, unresolved = PREV["graph"](case_rows, 0xe7d0)
    trace = PREV["trace"]
    main = trace(2, CALL, case_rows, preds, reached, elf, plt)
    save = trace(2, 0xeaa8, case_rows, preds, reached, elf, plt)
    type_value = None
    materialization = [case_rows[pc] for pc in (0xea94, 0xea98, 0xea9c, 0xeaa0)]
    for row in materialization:
        assert row["dest"] == 0
        type_value = wide_value(row, type_value)
    assert type_value == TYPE_ID
    return dict(transaction_code=5, w2_at_call=main, w2_at_slowpath_save=save,
                stack_save=case_rows[0xeaa8], stack_restore=case_rows[0xeab0],
                slowpath_call=PREV["branch_info"](case_rows[0xeaac], elf, plt),
                cfi_type_id=hex(type_value), type_id_materialization=materialization,
                cfi_vptr_arg=case_rows[0xeaa4], return_branch=case_rows[0xeab4],
                stack_alias_and_call_preservation_proven=False)


def main():
    with tempfile.TemporaryDirectory(prefix="armada-883-") as td:
        lib, lib_id = FETCH("peripheral_client", td)
        pm, pm_id = FETCH("pm_service", td)
        lr, pr = rows_for(lib), rows_for(pm)
        lplt, pplt = plt_map(lib), plt_map(pm)
        assert lplt and pplt
        assert any(r["target"] == 0x6b88 and r["type"] == 1027 for r in pm.by_slot[0xc2a8])
        proxy, direct = proxy_candidates(lib, lr, lplt)
        wrappers = wrapper_candidates(lib, lr, direct, proxy)
        w2 = server_w2(lib, lr, lplt)
        cfi = {"pm_service": cfi_evidence(pm, pr, pplt),
               "peripheral_client": cfi_evidence(lib, lr, lplt)}
        result = dict(step=883, blob_verified=True, sources={"pm_service": pm_id,
                      "peripheral_client": lib_id},
                      server_argument_and_cfi=w2, serialization_function_inventory=proxy,
                      client_export_wrapper_inventory=wrappers, cfi_check_definitions=cfi,
                      client_method_identity_proven=False, actual_transact_execution_proven=False,
                      stack_alias_proven=False, cfi_acceptance_proven=False,
                      runtime_vptr_address_proven=False, actual_virtual_dispatch_proven=False,
                      pathname_proven=False, first_modem_start_proven=False,
                      smem_item134_order_proven=False, vendor_execution=False, phone_operations=0)
        print("STEP883_PINNED_ELFS=PASS")
        print("STEP883_PROXY_MATCHES=" + json.dumps([
            f for f in proxy if f["code5_and_both_serializers_lexically_preceding"]], sort_keys=True))
        print("STEP883_WRAPPER_MATCHES=" + json.dumps([
            f for f in wrappers if f["matching_virtual_dispatch_offsets"] or
            f["direct_calls_to_proxy_candidates"]], sort_keys=True))
        print("STEP883_CFI_SUMMARY=" + json.dumps({key: [
            {k: v for k,v in f.items() if k != "all_words"} for f in fs]
            for key,fs in cfi.items()}, sort_keys=True))
        print("STEP883_RESULT_JSON=" + json.dumps(result, sort_keys=True))
        print("STEP883_MODEM_FIRST_START_PROVEN=false")
        print("STEP883_PHONE_OPERATIONS=0")


if __name__ == "__main__":
    main()
