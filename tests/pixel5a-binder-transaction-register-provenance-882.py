#!/usr/bin/env python3
"""Step 882: bounded Binder transaction switch and register provenance.

Only statically read the pinned libperipheral_client ELF. Verify the previously
observed instruction anchors, decode the six-entry transaction jump table, and
trace candidate reaching definitions on direct/conditional edges and the
verified table targets. Calls are not executed; register preservation is an
AAPCS64 assumption, unknown instructions/edges remain limitations.
"""
import json
import runpy
import tempfile
from collections import defaultdict, deque
from pathlib import Path

PREV = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-pm-service-binder-vtable-dispatch-881.py")))
FETCH = PREV["fetch"]
ONTRANSACT = PREV["ONTRANSACT"]
START, END = 0xe594, 0xeb74
GUARD, SWITCH = 0xe5cc, 0xe5e4
TARGET_LOAD, ARG0, ARG1, TARGET_CALL = 0xe834, 0xe838, 0xe83c, 0xe840
CONDITIONAL = {"B.cond", "CBZ_CBNZ", "TBZ_TBNZ"}
CALLS = {"BL", "BLR"}
TARGETS = (0xe748, TARGET_CALL, 0xe96c, 0xea14)


def extend(row):
    """Extend the bounded Step 879 decoder for W-register arithmetic etc."""
    row = dict(row)
    w = int(row["word"], 16)
    rt, rn, rm = w & 31, (w >> 5) & 31, (w >> 16) & 31
    if (w & 0x1f800000) == 0x11000000:  # ADD/SUB (immediate), including flags/W
        sub, flags = bool(w & (1 << 30)), bool(w & (1 << 29))
        row.update(op="SUB_IMM" if sub else "ADD_IMM", dest=rt, base=rn,
                   imm=((w >> 10) & 4095) << (12 if w & (1 << 22) else 0),
                   width=64 if w & (1 << 31) else 32, setflags=flags,
                   writes=[] if rt == 31 else [rt])
    elif row["op"] == "ADD_SUB_REG":
        row.update(subtract=bool(w & (1 << 30)), setflags=bool(w & (1 << 29)),
                   shift_kind=(w >> 22) & 3, shift=(w >> 10) & 63,
                   width=64 if w & (1 << 31) else 32)
    elif (w & 0x1f800000) == 0x12000000:  # logical immediate
        row.update(op="LOGICAL_IMM", dest=rt, base=rn, opc=(w >> 29) & 3,
                   width=64 if w & (1 << 31) else 32,
                   writes=[] if rt == 31 else [rt])
    elif (w & 0x1f800000) == 0x13000000:  # bitfield
        row.update(op="BITFIELD", dest=rt, base=rn, opc=(w >> 29) & 3,
                   immr=(w >> 16) & 63, imms=(w >> 10) & 63,
                   width=64 if w & (1 << 31) else 32,
                   writes=[] if rt == 31 else [rt])
    elif (w & 0x1fe00000) == 0x1ac00000:  # data-processing two-source
        row.update(op="DATA_REG2", dest=rt, base=rn, source=rm,
                   opcode=(w >> 10) & 63, writes=[] if rt == 31 else [rt])
    elif row["op"] == "B.cond":
        row["cond"] = w & 15
    return row


def plt_map(elf):
    sec = elf.named.get(".plt")
    if sec is None:
        return {}
    rr = [r for r in elf.relocations if r["section"] == ".rela.plt" and r["type"] == 1026]
    if sec["size"] != 32 + 16 * len(rr):
        return {}
    return {sec["va"] + 32 + 16 * i: r["symbol"] for i, r in enumerate(rr)}


def branch_info(row, elf, plt):
    if row["op"] == "BL":
        dest = int(row["target"], 16)
        return dict(instruction=row, plt_import=plt.get(dest), local_symbols=elf.names_at(dest))
    return dict(instruction=row, plt_import=None, local_symbols=[])


def graph(rows, entry):
    """Conservative intra-function graph for one switch case or default.

    The verified unsigned B.HI guard selects the out-of-range branch for
    default and the table only for a known in-range case. Other conditionals
    are both possible. BL/BLR return/fall through by assumption, not proof.
    """
    successors = {}
    unresolved = []
    for pc, row in rows.items():
        op = row["op"]
        if pc == GUARD:
            dests = [int(row["target"], 16)] if entry is None else [pc + 4]
        elif pc == SWITCH:
            dests = [] if entry is None else [entry]
        elif op == "B" or op in CONDITIONAL:
            dests = [int(row["target"], 16)]
            if op in CONDITIONAL:
                dests.append(pc + 4)
        elif op == "BR":
            unresolved.append(row)
            dests = []
        elif op == "RET":
            dests = []
        else:
            dests = [pc + 4]
        successors[pc] = set(d for d in dests if d in rows)
    reached = set()
    todo = deque([START])
    while todo:
        pc = todo.popleft()
        if pc in reached:
            continue
        reached.add(pc)
        todo.extend(successors[pc] - reached)
    preds = defaultdict(set)
    for pc in reached:
        for target in successors[pc]:
            if target in reached:
                preds[target].add(pc)
    return reached, preds, [r for r in unresolved if int(r["pc"], 16) in reached]


def backward(reg, before, rows, preds, reached, elf, plt):
    """All recognized candidate writers backwards on the bounded graph.

    x19–x29 assumed callee-saved under AAPCS64. For x0–x18 and x30,
    stop at calls rather than claiming preservation. Unknown words do not
    establish transparent data flow; report all encountered uncertainties.
    """
    if before not in reached:
        return dict(register=reg, before=hex(before), reached=False)
    todo = list(preds.get(before, ()))
    visited, defs, barriers, calls, unknown = set(), [], [], [], []
    entry = before == START
    while todo:
        pc = todo.pop()
        if pc in visited:
            continue
        visited.add(pc)
        row = rows[pc]
        if reg in row["writes"]:
            defs.append(row)
            continue
        if row["op"] in CALLS:
            info = branch_info(row, elf, plt)
            if reg <= 18 or reg == 30:
                barriers.append(info)
                continue
            calls.append(info)
        if row["op"] == "other":
            unknown.append(dict(pc=row["pc"], word=row["word"],
                                low_five_bits_equal_register=(int(row["word"], 16) & 31) == reg))
        if pc == START:
            entry = True
        todo.extend(preds.get(pc, ()))
    def sortrows(rr):
        return sorted(rr, key=lambda r: int(r.get("pc", r.get("instruction", {}).get("pc", "0")), 16))
    return dict(register=reg, before=hex(before), reached=True, recognized_definitions=sortrows(defs),
                caller_saved_call_barriers=sortrows(barriers),
                assumed_callee_saved_calls_crossed=sortrows(calls),
                unclassified_words_crossed=sortrows(unknown),
                entry_register_candidate=entry, visited_count=len(visited),
                exhaustive_reaching_definitions_proven=False)


def dependencies(row):
    op = row["op"]
    if op in ("MOV_X", "MOV_W"):
        return [row["source"]]
    if op in ("LDR", "LDR_INDEXED", "LDR_UNSIGNED_VARIANT", "LDR_REG_OFFSET"):
        return [row["base"]] + ([row["index"]] if op == "LDR_REG_OFFSET" else [])
    if op in ("ADD_IMM", "SUB_IMM", "ADD_SUB_REG", "LOGICAL_REG", "BITFIELD",
              "LOGICAL_IMM", "CONDITIONAL_SELECT", "DATA_REG2"):
        return [row["base"]] + ([row["source"]] if "source" in row else [])
    return []


def trace(reg, before, rows, preds, reached, elf, plt, depth=3, seen=None):
    if seen is None:
        seen = set()
    key = (reg, before)
    if key in seen:
        return dict(register=reg, before=hex(before), repeated_on_path=True)
    result = backward(reg, before, rows, preds, reached, elf, plt)
    if depth:
        origins = []
        for row in result.get("recognized_definitions", []):
            pc = int(row["pc"], 16)
            upstream = [trace(r, pc, rows, preds, reached, elf, plt, depth - 1, seen | {key})
                        for r in sorted(set(dependencies(row))) if r != 31]
            if upstream:
                origins.append(dict(definition=row, upstream=upstream))
        result["upstream_candidates"] = origins
    return result


def main():
    with tempfile.TemporaryDirectory(prefix="armada-882-") as td:
        elf, identity = FETCH("peripheral_client", td)
        assert any(s["name"] == ONTRANSACT and s["shndx"] and s["value"] == START
                   and s["size"] == END - START for s in elf.symbols)
        rows = {pc: extend(elf.rows[pc]) for pc in range(START, END, 4)}
        anchors = {
            0xe5b4: 0x51000428, 0xe5b8: 0xaa0303f3, 0xe5bc: 0xaa0203f5,
            0xe5c0: 0xaa0003f4, 0xe5c4: 0x7100151f, GUARD: 0x54001d48,
            0xe5d0: 0xd0ffffa9, 0xe5d4: 0x913bc129, 0xe5d8: 0x1000008a,
            0xe5dc: 0x3868692b, 0xe5e0: 0x8b0b094a, SWITCH: 0xd61f0140,
            TARGET_LOAD: 0xf94022a8, ARG0: 0xaa1403e0,
            ARG1: 0xaa1603e1, TARGET_CALL: 0xd63f0100,
        }
        for pc, word in anchors.items():
            assert elf.read_va(pc, 4) == word, (hex(pc), hex(elf.read_va(pc, 4)), hex(word))
        # Verified switch shape: SUB w8,w1,#1 ; CMP w8,#5 ; B.HI default ;
        # ADRP/ADD table; ADR code anchor; LDRB w11,[x9,x8];
        # ADD x10,x10,x11,LSL #2 ; BR x10.
        sub, compare, guard = (rows[x] for x in (0xe5b4, 0xe5c4, GUARD))
        adrp, add, adr, load, targetadd = (rows[x] for x in (0xe5d0, 0xe5d4, 0xe5d8, 0xe5dc, 0xe5e0))
        assert sub["op"] == "SUB_IMM" and sub["width"] == 32 and (sub["dest"], sub["base"], sub["imm"]) == (8, 1, 1)
        assert compare["op"] == "SUB_IMM" and compare["setflags"] and compare["width"] == 32 and (compare["dest"], compare["base"], compare["imm"]) == (31, 8, 5)
        assert guard["cond"] == 8  # unsigned HI
        assert (adrp["dest"], add["base"], add["dest"], adr["dest"]) == (9, 9, 9, 10)
        assert (load["base"], load["index"], load["register"], load["width"], load["opc"], load["option"], load["scaled"]) == (9, 8, 11, 1, 1, 3, False)
        assert (targetadd["dest"], targetadd["base"], targetadd["source"], targetadd["shift_kind"], targetadd["shift"], targetadd["subtract"]) == (10, 10, 11, 0, 2, False)
        assert rows[SWITCH]["reg"] == 10
        table_va = int(adrp["page"], 16) + add["imm"]
        base = int(adr["address"], 16)
        count = compare["imm"] + 1
        table_sec = elf.location(table_va, count)
        assert table_sec is not None and table_sec["name"] == ".rodata"
        table = []
        for i in range(count):
            byte = elf.read_va(table_va + i, 1)
            destination = base + (byte << targetadd["shift"])
            assert destination in rows
            table.append(dict(transaction_code=i + sub["imm"], index=i, byte=byte,
                              table_entry=hex(table_va + i), target=hex(destination)))
        plt = plt_map(elf)
        cases = []
        matching_traces = []
        for item in table + [dict(transaction_code="outside_1_to_6", target=None)]:
            tx = item["transaction_code"]
            destination = int(item["target"], 16) if item["target"] is not None else None
            reached, preds, unresolved = graph(rows, destination)
            hits = [hex(pc) for pc in TARGETS if pc in reached]
            cases.append(dict(transaction_code=tx, switch_target=item["target"],
                              possible_indirect_dispatch_sites=hits,
                              reaches_target_call=TARGET_CALL in reached,
                              reachable_instruction_count=len(reached),
                              unresolved_indirect_branches=unresolved))
            if TARGET_CALL not in reached:
                continue
            # Separate traces at the exact operand uses. Capture candidates for
            # x21 vptr-base and x20/x22 outgoing x0/x1 parameter setups.
            traces = [trace(reg, pc, rows, preds, reached, elf, plt)
                      for reg, pc in ((21, TARGET_LOAD), (20, ARG0), (22, ARG1))]
            matching_traces.append(dict(transaction_code=tx, traces=traces,
                                        reachable_direct_calls=[branch_info(rows[pc], elf, plt)
                                            for pc in sorted(reached) if rows[pc]["op"] == "BL"]))
        exports = sorted({s["name"] for s in elf.symbols if s["shndx"] and
                          "BpPeripheralManager" in s["name"] and s["type"] == 2})
        result = dict(step=882, source=identity, blob_verified=True,
                      symbol=ONTRANSACT, function_range=[hex(START),hex(END)],
                      table_va=hex(table_va), table_section=table_sec["name"],
                      table_code_base=hex(base), transaction_table=table,
                      invalid_range_target=guard["target"], verified_anchor_rows=[rows[pc] for pc in anchors],
                      transaction_case_cfg=cases, target_register_traces=matching_traces,
                      plt_mapping_count=len(plt), proxy_export_candidates=exports,
                      function_raw_words=[rows[pc] for pc in sorted(rows)],
                      conditional_path_feasibility_proven=False, complete_cfg_proven=False,
                      runtime_vptr_address_proven=False, pm_service_object_identity_proven=False,
                      actual_virtual_dispatch_proven=False, pathname_proven=False,
                      first_modem_start_proven=False, smem_item134_order_proven=False,
                      vendor_execution=False, phone_operations=0)
        print("STEP882_PINNED_ELF=PASS")
        print("STEP882_TRANSACTION_JUMP_TABLE=" + json.dumps(table, sort_keys=True))
        print("STEP882_CASE_CFG=" + json.dumps(cases, sort_keys=True))
        # Separately emit compact per-register summaries, and full JSON evidence.
        for item in matching_traces:
            for t in item["traces"]:
                print("STEP882_TRACE=" + json.dumps(dict(transaction_code=item["transaction_code"], **t), sort_keys=True))
        print("STEP882_RESULT_JSON=" + json.dumps(result, sort_keys=True))
        print("STEP882_MODEM_FIRST_START_PROVEN=false")
        print("STEP882_PHONE_OPERATIONS=0")


if __name__ == "__main__":
    main()
