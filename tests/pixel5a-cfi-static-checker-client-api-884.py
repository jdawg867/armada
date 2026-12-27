#!/usr/bin/env python3
"""Step 884: static CFI decision-path checks and client API veneer audit.

Only read pinned ELF bytes. Evaluate a narrowly supported algebraic subset of
the checker on synthetic image-relative inputs; unsupported instructions are
not acceptance. Follow direct export veneers, FDE bodies and bounded direct
helper edges; matching virtual offsets remain static candidates.
No vendor binary execution, live Binder calls or device operations.
"""
import json
import runpy
import tempfile
from collections import defaultdict, deque
from pathlib import Path

PREV = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-binder-client-transaction5-cfi-883.py")))
FETCH, extend, plt_map = PREV["FETCH"], PREV["extend"], PREV["plt_map"]
TYPE_ID, AP = PREV["TYPE_ID"], PREV["SERVICE_AP"]
CHECK_START, CHECK_END, FAIL_ENTRY = 0xa000, 0xa3a8, 0xa394
PROXY = 0xdfb0
CONTROL = PREV["CONTROL"]
COND = {"B.cond", "CBZ_CBNZ", "TBZ_TBNZ"}
CALLS = {"BL", "BLR"}


def hexrow(row):
    return row if row else None


def check_rows(elf):
    assert any(s["name"] == "__cfi_check" and s["shndx"] and
               s["value"] == CHECK_START and s["size"] == CHECK_END - CHECK_START
               for s in elf.symbols)
    rows = {pc: extend(elf.rows[pc]) for pc in range(CHECK_START, CHECK_END, 4)}
    anchors = {0xa10c: 0xd2830708, 0xa110: 0xf2b9f508, 0xa114: 0xf2c8d648,
               0xa118: 0xf2f81808, 0xa11c: 0xeb08001f, 0xa120: 0x54000e60,
               0xa2ec: 0xd0000008, 0xa2f0: 0x91094108, 0xa2f4: 0xcb080028,
               0xa2f8: 0xd1006108, 0xa2fc: 0x93c81d08, 0xa300: 0xf100111f,
               0xa304: 0x540000c3, 0xa308: 0x14000023, 0xa31c: 0xd65f03c0,
               FAIL_ENTRY: 0xf81f0ffe, 0xa398: 0xaa0203e0, 0xa39c: 0x97ffef2b}
    for pc, w in anchors.items():
        assert elf.read_va(pc, 4) == w
    return rows


def subtract(a, b, bits):
    mask, sign = (1 << bits) - 1, 1 << (bits - 1)
    a, b = a & mask, b & mask
    result = (a - b) & mask
    return result, (bool(result & sign), result == 0, a >= b,
                    bool((a ^ b) & (a ^ result) & sign))


def condition(code, flags):
    n, z, c, v = flags
    decisions = (z, not z, c, not c, n, not n, v, not v, c and not z,
                 not c or z, n == v, n != v, not z and n == v,
                 z or n != v, True, True)
    return decisions[code]


def algebraic_checker(rows, type_id, pointer, bias):
    """Static arithmetic over decoded words, not executing the vendor ELF."""
    assert bias % 4096 == 0
    regs = {0: type_id, 1: pointer, 31: 0}
    flags, pc, visited, branches = None, CHECK_START, [], []
    for _ in range(128):
        if pc == FAIL_ENTRY:
            return dict(outcome="FAILURE_HANDLER_PATH", stop=hex(pc),
                        instruction_count=len(visited), branches=branches,
                        visited=[hex(x) for x in visited])
        if pc not in rows or pc in visited:
            break
        r = rows[pc]
        visited.append(pc)
        op, w = r["op"], int(r["word"], 16)
        nxt = pc + 4
        if op == "MOVE_WIDE":
            val = PREV["wide_value"](r, regs.get(r["dest"]))
            if val is None:
                break
            regs[r["dest"]] = val
        elif op == "ADRP":
            regs[r["dest"]] = (int(r["page"], 16) + bias) & ((1 << 64) - 1)
        elif op == "ADR":
            regs[r["dest"]] = (int(r["address"], 16) + bias) & ((1 << 64) - 1)
        elif op in ("ADD_IMM", "SUB_IMM", "ADD_SUB_REG"):
            if r["base"] not in regs:
                break
            a = regs[r["base"]]
            if op == "ADD_SUB_REG":
                if r["source"] not in regs or r["shift_kind"] != 0:
                    break
                b = regs[r["source"]] << r["shift"]
                sub = r["subtract"]
            else:
                b, sub = r["imm"], op == "SUB_IMM"
            bits = r["width"]
            if sub:
                val, sf = subtract(a, b, bits)
                if r["setflags"]:
                    flags = sf
            else:
                if r["setflags"]:
                    break  # not required for these bounded paths
                val = (a + b) & ((1 << bits) - 1)
            if r["dest"] != 31:
                regs[r["dest"]] = val
        elif (w & 0xffe00000) == 0x93c00000:  # EXTR Xd,Xn,Xm,#lsb
            rd, rn, rm, shift = w & 31, (w >> 5) & 31, (w >> 16) & 31, (w >> 10) & 63
            if rn != rm or rn not in regs:  # only same-register ROR alias
                break
            x = regs[rn] & ((1 << 64) - 1)
            regs[rd] = ((x >> shift) | (x << (64 - shift))) & ((1 << 64) - 1)
        elif op == "B.cond":
            if flags is None:
                break
            taken = condition(r["cond"], flags)
            nxt = int(r["target"], 16) if taken else nxt
            branches.append(dict(site=hex(pc), condition=r["cond"], taken=taken,
                                 next=hex(nxt)))
        elif op == "B":
            nxt = int(r["target"], 16)
            branches.append(dict(site=hex(pc), unconditional=True, next=hex(nxt)))
        elif op == "RET":
            return dict(outcome="STATIC_RETURN_PATH", stop=hex(pc),
                        instruction_count=len(visited), branches=branches,
                        visited=[hex(x) for x in visited])
        else:
            break
        pc = nxt
    return dict(outcome="UNRESOLVED", stop=hex(pc), branches=branches,
                instruction_count=len(visited), visited=[hex(x) for x in visited])


def cfi_tests(pm):
    rows = check_rows(pm)
    # Verify actual slot metadata independently of the arithmetic.
    assert pm.read_va(AP - 16) == 0 and pm.read_va(AP - 8) == 0
    assert AP - 16 not in pm.by_slot and AP - 8 not in pm.by_slot
    assert any(r["type"] == 1027 and r["target"] == 0x6b88 for r in pm.by_slot[AP + 64])
    # Validate signed and unsigned condition logic on synthetic arithmetic.
    assert condition(12, subtract(2, 1, 64)[1])
    assert not condition(12, subtract((1 << 64) - 1, 1, 64)[1])
    assert condition(3, subtract(0, 4, 64)[1])
    assert not condition(3, subtract(4, 4, 64)[1])
    checks = []
    cases = [("candidate_address_point", TYPE_ID, AP, "STATIC_RETURN_PATH"),
             ("unaligned_interior_plus8", TYPE_ID, AP + 8, "FAILURE_HANDLER_PATH"),
             ("before_address_point", TYPE_ID, AP - 8, "FAILURE_HANDLER_PATH"),
             ("past_range_plus512", TYPE_ID, AP + 512, "FAILURE_HANDLER_PATH"),
             ("different_type_id", TYPE_ID + 1, AP, "FAILURE_HANDLER_PATH")]
    for bias in (0, 0x100000000):
        for label, tid, ptr, expectation in cases:
            result = algebraic_checker(rows, tid, bias + ptr, bias)
            assert result["outcome"] == expectation, (label, result)
            if expectation == "STATIC_RETURN_PATH":
                assert result["stop"] == "0xa31c"
                assert any(b["site"] == "0xa120" and b.get("taken") for b in result["branches"])
                assert any(b["site"] == "0xa304" and b.get("taken") for b in result["branches"])
            checks.append(dict(label=label,type_id=hex(tid),image_bias=hex(bias),
                               image_relative_pointer=hex(ptr),expected=expectation,**result))
    return dict(check_range=[hex(CHECK_START),hex(CHECK_END)], type_id=hex(TYPE_ID),
                candidate_address_point=hex(AP), matching_virtual_slot=hex(AP + 64),
                slot_target="0x6b88", test_cases=checks,
                failure_handler_entry=hex(FAIL_ENTRY),
                failure_handler_context=[rows[x] for x in range(FAIL_ENTRY, CHECK_END, 4)],
                handler_final_behavior_not_evaluated=True,
                actual_process_cfi_success_proven=False)


def resolve_veneer(elf, rows, start):
    seen, edges = set(), []
    pc = start
    for _ in range(12):
        if pc in seen or pc not in rows or rows[pc]["op"] != "B":
            break
        seen.add(pc)
        edges.append(rows[pc])
        pc = int(rows[pc]["target"], 16)
    fdes = sorted(set((lo, hi) for lo, hi in elf.fdes if lo <= pc < hi and
                      lo in rows and hi - 4 in rows))
    return dict(export_entry=hex(start), direct_branch_veneer_edges=edges,
                resolved_target=hex(pc), containing_fdes=[
                    dict(start=hex(lo),end=hex(hi),exact_start=lo == pc) for lo,hi in fdes],
                target_in_text=pc in rows,
                stopped_on_branch=pc in rows and rows[pc]["op"] == "B")


def reachable_graph(rows, start, end):
    rr = {pc: rows[pc] for pc in range(start, end, 4)}
    succ, unresolved = {}, []
    for pc, r in rr.items():
        if r["op"] == "B":
            dest = [int(r["target"], 16)]
        elif r["op"] in COND:
            dest = [int(r["target"], 16), pc + 4]
        elif r["op"] in ("BR", "RET"):
            if r["op"] == "BR":
                unresolved.append(r)
            dest = []
        else:
            dest = [pc + 4]
        succ[pc] = set(x for x in dest if x in rr)
    reached, todo = set(), deque([start])
    while todo:
        pc = todo.popleft()
        if pc in reached:
            continue
        reached.add(pc)
        todo.extend(succ[pc] - reached)
    preds = defaultdict(set)
    for pc in reached:
        for q in succ[pc]:
            if q in reached:
                preds[q].add(pc)
    return rr, reached, preds, [r for r in unresolved if int(r["pc"],16) in reached]


def reaching(reg, use, start, rr, reached, preds, elf, plt):
    pending, seen, defs, unknown, clobbers, calls = list(preds.get(use, ())), set(), [], [], [], []
    entry = use == start
    while pending:
        pc = pending.pop()
        if pc in seen:
            continue
        seen.add(pc)
        row = rr[pc]
        if reg in row["writes"]:
            defs.append(row)
            continue
        if row["op"] in CALLS:
            ci = dict(instruction=row, plt_import=plt.get(int(row["target"],16)) if row["op"] == "BL" else None)
            if reg <= 18 or reg == 30:
                clobbers.append(ci)
                continue
            calls.append(ci)
        if row["op"] == "other":
            unknown.append(row)
        if pc == start:
            entry = True
        pending.extend(preds.get(pc, ()))
    key = lambda r: int(r.get("pc",r.get("instruction",{}).get("pc","0")),16)
    return dict(register=reg,use=hex(use),recognized_writers=sorted(defs,key=key),
                unclassified_words=sorted(unknown,key=key),call_clobber_boundaries=sorted(clobbers,key=key),
                assumed_callee_saved_calls=sorted(calls,key=key),entry_candidate=entry,
                visited_count=len(seen),exhaustive_dataflow_proven=False)


def matching_constants(rr, start, end):
    hits, vals, chains = [], {}, {}
    for pc in range(start,end,4):
        row = rr[pc]
        if row["op"] in CONTROL or row["op"] == "other":
            vals.clear()
            chains.clear()
        elif row["op"] == "MOVE_WIDE":
            reg = row["dest"]
            value = PREV["wide_value"](row,vals.get(reg))
            seq = chains.get(reg,[]) + [row] if row["opc"] == 3 else [row]
            if value is None:
                vals.pop(reg,None)
                chains.pop(reg,None)
            else:
                vals[reg],chains[reg] = value,seq
                if value == TYPE_ID:
                    hits.append(dict(register=reg,type_id=hex(value),words=seq,
                                     near_context=[rr[q] for q in range(pc,min(end,pc+28),4)]))
        else:
            for reg in row["writes"]:
                vals.pop(reg,None)
                chains.pop(reg,None)
    return hits


def body_evidence(elf, rows, plt, start, end):
    rr, reached, preds, unresolved = reachable_graph(rows,start,end)
    matches, direct, helper_edges = [], [], []
    fdes = {lo:hi for lo,hi in elf.fdes if lo in rows and hi-4 in rows}
    for pc in sorted(reached):
        r = rr[pc]
        if r["op"] in ("BL", "B"):
            target = int(r["target"],16)
            if target == PROXY:
                direct.append(r)
            if not start <= target < end and target in fdes:
                helper_edges.append(dict(edge=r,target_fde=[hex(target),hex(fdes[target])]))
        if r["op"] not in ("BLR","BR"):
            continue
        target = reaching(r["reg"],pc,start,rr,reached,preds,elf,plt)
        offset_writes = [x for x in target["recognized_writers"] if x["op"] == "LDR" and
                         x.get("width") == 8 and x.get("offset") == 64]
        if not offset_writes:
            continue
        bases = [dict(target_load=x,base_trace=reaching(x["base"],int(x["pc"],16),start,rr,reached,preds,elf,plt))
                 for x in offset_writes]
        matches.append(dict(call=r,target_register_trace=target,matching_slot64_target_loads=offset_writes,
                            base_traces=bases,argument_traces=[reaching(reg,pc,start,rr,reached,preds,elf,plt)
                                                              for reg in (0,1,2)],
                            local_window=[rr[q] for q in range(max(start,pc-40),min(end,pc+8),4)]))
    return dict(start=hex(start),end=hex(end),named_symbols=elf.names_at(start),
                reachable_instruction_count=len(reached),virtual_slot64_matches=matches,
                direct_proxy_edges=direct,local_helper_edges=helper_edges,
                matching_cfi_type_id_materializations=matching_constants(rr,start,end),
                unresolved_indirect_branches=unresolved)


def apis(elf):
    rows = {pc:extend(r) for pc,r in elf.rows.items()}
    plt = plt_map(elf)
    names = {"pm_client_register","pm_client_unregister","pm_client_connect",
             "pm_client_disconnect","pm_client_event_acknowledge","pm_service_shutdown","pm_show_peripherals"}
    records, seen = [], set()
    fdes = {lo:hi for lo,hi in elf.fdes if lo in rows and hi-4 in rows}
    cache = {}
    for sym in elf.symbols:
        name,start = sym["name"],sym["value"]
        if name not in names or not sym["shndx"] or (name,start) in seen:
            continue
        seen.add((name,start))
        veneer = resolve_veneer(elf,rows,start)
        entry = int(veneer["resolved_target"],16)
        bodies = []
        truncated = False
        if entry in fdes:
            pending = deque([(entry,0,[])])
            visited = set()
            while pending:
                lo,depth,path = pending.popleft()
                if lo in visited:
                    continue
                if len(visited) >= 32:
                    truncated = True
                    break
                visited.add(lo)
                if lo not in cache:
                    cache[lo] = body_evidence(elf,rows,plt,lo,fdes[lo])
                b = cache[lo]
                bodies.append(dict(depth=depth,static_direct_edges_from_export_body=path,**b))
                if depth < 2:
                    for e in b["local_helper_edges"]:
                        to = int(e["target_fde"][0],16)
                        pending.append((to,depth+1,path+[e["edge"]]))
        records.append(dict(symbol=name,symbol_size=sym["size"],veneer=veneer,
                            exact_target_fde=entry in fdes,
                            bounded_helper_search_truncated=truncated,bodies=bodies))
    return records


def main():
    with tempfile.TemporaryDirectory(prefix="armada-884-") as td:
        pm,pm_id = FETCH("pm_service",td)
        lib,lib_id = FETCH("peripheral_client",td)
        cfi = cfi_tests(pm)
        assert any(r["type"] == 1027 and r["target"] == PROXY for r in lib.by_slot[0x114e8])
        wrappers = apis(lib)
        concise = [dict(symbol=x["symbol"],veneer=x["veneer"],exact_target_fde=x["exact_target_fde"],
                        matching_bodies=[dict(start=b["start"],end=b["end"],depth=b["depth"],
                        slots=[m["call"]["pc"] for m in b["virtual_slot64_matches"]],
                        direct_proxy_sites=[r["pc"] for r in b["direct_proxy_edges"]],
                        cfi_type_id_match_count=len(b["matching_cfi_type_id_materializations"]))
                        for b in x["bodies"] if b["virtual_slot64_matches"] or b["direct_proxy_edges"]])
                   for x in wrappers]
        result = dict(step=884,blob_verified=True,sources={"pm_service":pm_id,"peripheral_client":lib_id},
                      static_cfi_checks=cfi,export_api_summary=concise,export_api_evidence=wrappers,
                      runtime_vptr_address_proven=False,actual_process_cfi_success_proven=False,
                      actual_transact_execution_proven=False,actual_virtual_dispatch_proven=False,
                      pathname_proven=False,first_modem_start_proven=False,smem_item134_order_proven=False,
                      vendor_execution=False,phone_operations=0)
        print("STEP884_PINNED_ELFS=PASS")
        print("STEP884_STATIC_CFI_CASES="+json.dumps(cfi["test_cases"],sort_keys=True))
        print("STEP884_EXPORT_API_SUMMARY="+json.dumps(concise,sort_keys=True))
        print("STEP884_RESULT_JSON="+json.dumps(result,sort_keys=True))
        print("STEP884_MODEM_FIRST_START_PROVEN=false")
        print("STEP884_PHONE_OPERATIONS=0")


if __name__ == "__main__":
    main()
