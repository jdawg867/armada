#!/usr/bin/env python3
"""Step 886: pinned pm-service connection, timer and notification candidates.

Read verified ELF bytes only. Bounded static direct-edge graphs, register
definitions, string references and memory-access inventories. Timer and
callback references are not evidence that a timer fired, a notification was
sent, an acknowledgement arrived or a modem actually started.
"""
import json
import runpy
import tempfile
from collections import deque
from pathlib import Path

PREV = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-peripheral-client-api-transaction-map-885.py")))
FETCH, extend, plt_map = PREV["FETCH"], PREV["extend"], PREV["plt_map"]
reachable_graph, reaching = PREV["reachable_graph"], PREV["reaching"]
CONTROL = {"B", "BL", "BR", "BLR", "RET", "B.cond", "CBZ_CBNZ", "TBZ_TBNZ"}
CONNECT, TIMER, NOTIFY_CALL, HELPER = 0x6808, 0x69f4, 0x6a58, 0xaba8
ACK, OPENING, OPEN_CALL = 0x6b88, 0xa5c8, 0xab1c
KNOWN = (CONNECT, HELPER, ACK, OPENING)


def imported(row, plt):
    if row["op"] in ("BL","B"):
        return plt.get(int(row["target"],16))
    return None


def access(row):
    op = row["op"]
    if op in ("LDR","STR","LDR_INDEXED","STR_INDEXED","LDR_UNSIGNED_VARIANT",
              "STR_UNSIGNED_VARIANT","LDR_REG_OFFSET","STR_REG_OFFSET","LDP","STP"):
        return True
    return False


def context(rows, lo, hi, pc, before=48, after=12):
    return [rows[q] for q in range(max(lo,pc-before),min(hi,pc+after),4) if q in rows]


def dependencies(row):
    op=row["op"]
    if op in ("MOV_X","MOV_W"):return [row["source"]]
    if op in ("LDR","LDR_INDEXED","LDR_UNSIGNED_VARIANT","LDR_REG_OFFSET","LDP"):
        return [row["base"]] + ([row["index"]] if "index" in row else [])
    if op in ("ADD_IMM","SUB_IMM","ADD_SUB_REG","LOGICAL_REG","LOGICAL_IMM",
              "BITFIELD","CONDITIONAL_SELECT","DATA_REG2"):
        return [row["base"]] + ([row["source"]] if "source" in row else [])
    return []


def trace(reg, use, lo, rr, reached, preds, elf, plt, depth=2, seen=None):
    key=(reg,use)
    if seen is None:seen=set()
    if key in seen:return dict(register=reg,use=hex(use),cycle=True)
    if use not in reached:return dict(register=reg,use=hex(use),reachable=False)
    t=reaching(reg,use,lo,rr,reached,preds,elf,plt)
    out=dict(register=reg,use=hex(use),recognized_writers=t["recognized_writers"],
             entry_candidate=t["entry_candidate"],
             clobber_boundaries=t["call_clobber_boundaries"],
             assumed_callee_saved_calls=t["assumed_callee_saved_calls"],
             unclassified_count=len(t["unclassified_words"]),
             unclassified_words=t["unclassified_words"][:24],
             visited_count=t["visited_count"],exhaustive_dataflow_proven=False)
    if depth:
        parents=[]
        for r in t["recognized_writers"]:
            deps=sorted(set(x for x in dependencies(r) if x!=31))
            if deps:
                parents.append(dict(definition=r,dependencies=[
                    trace(x,int(r["pc"],16),lo,rr,reached,preds,elf,plt,depth-1,seen|{key})
                    for x in deps]))
        out["upstream_candidates"]=parents
    return out


def string_at(elf,va):
    sec=elf.location(va)
    if sec is None or sec["name"]!=".rodata":return None
    size=min(240,sec["va"]+sec["size"]-va)
    off=sec["off"]+va-sec["va"]
    raw=elf.raw[off:off+size].split(b"\0",1)[0]
    if len(raw)<3 or not all(32<=x<127 or x in (9,10,13) for x in raw):return None
    return raw.decode("ascii")


def address_refs(elf, rr, lo, hi):
    found=[]
    def addref(va,words,reg,unknown,cell=None):
        sec=elf.location(va)
        if sec is None:return
        if sec["name"] not in (".rodata",".text",".data.rel.ro",".data",".got"):return
        if sec["name"]==".rodata" and string_at(elf,va) is None:return
        pc=int(words[-1]["pc"],16)
        stores=[];store_unknown=[]
        for q in range(pc+4,min(hi,pc+44),4):
            r=rr[q]
            if r["op"] in CONTROL:break
            if r["op"].startswith("STR") and r.get("register")==reg:
                stores.append(dict(instruction=r,unknown_between=store_unknown.copy()))
            if r["op"]=="STP" and reg in r.get("registers",[]):
                stores.append(dict(instruction=r,unknown_between=store_unknown.copy()))
            if reg in r["writes"]:break
            if r["op"]=="other":store_unknown.append(r["pc"])
        found.append(dict(address=hex(va),section=sec["name"],destination_reg=reg,
                          words=words,via_relocated_cell=hex(cell) if cell is not None else None,
                          unknown_between=unknown,string=string_at(elf,va),
                          exact_fde=[dict(start=hex(a),end=hex(b)) for a,b in elf.fdes if a==va],
                          nearby_address_stores=stores))
    for pc in range(lo,hi,4):
        row=rr[pc]
        if row["op"]=="ADR":
            addref(int(row["address"],16),[row],row["dest"],[])
        if row["op"]!="ADRP":continue
        page,reg=int(row["page"],16),row["dest"]
        unknown=[]
        for q in range(pc+4,min(hi,pc+40),4):
            nxt=rr[q]
            if nxt["op"] in CONTROL:break
            if nxt["op"]=="ADD_IMM" and nxt.get("base")==reg:
                addref(page+nxt["imm"],[row,nxt],nxt["dest"],unknown.copy())
            if nxt["op"]=="LDR" and nxt.get("base")==reg and nxt.get("width")==8:
                slot=page+nxt["offset"]
                for r in elf.by_slot.get(slot,[]):
                    if r["target"] is not None:
                        addref(r["target"],[row,nxt],nxt["register"],unknown.copy(),slot)
            if reg in nxt["writes"]:break
            if nxt["op"]=="other":unknown.append(nxt["pc"])
    return found


def function_data(elf, rows, plt, fdes, lo, hi, selected):
    rr,reached,preds,unknown_branches=reachable_graph(rows,lo,hi)
    calls=[];indirect=[];traces=[]
    refs=address_refs(elf,rr,lo,hi)
    for pc in sorted(reached):
        r=rr[pc]
        if r["op"] in ("BL","B"):
            dst=int(r["target"],16)
            if r["op"]=="B" and lo<=dst<hi:continue
            imp=imported(r,plt)
            edge=dict(instruction=r,import_symbol=imp,exact_local_fde=(
                [hex(dst),hex(fdes[dst])] if dst in fdes else None))
            calls.append(edge)
            if pc in selected or (imp and any(k in imp for k in ("timer_","pthread_create","sigaction"))):
                traces.append(dict(edge=edge,arguments=[
                    trace(reg,pc,lo,rr,reached,preds,elf,plt) for reg in (0,1,2,3)],
                    window=context(rr,lo,hi,pc,80,16),
                    preceding_stack_accesses=[rr[q] for q in range(max(lo,pc-112),pc,4)
                                               if access(rr[q]) and rr[q].get("base") in (29,31)]))
        if r["op"] in ("BLR","BR"):
            indirect.append(dict(instruction=r,target=trace(r["reg"],pc,lo,rr,reached,preds,elf,plt),
                                 arguments=[trace(reg,pc,lo,rr,reached,preds,elf,plt,1) for reg in (0,1,2)],
                                 window=context(rr,lo,hi,pc)))
    return dict(start=hex(lo),end=hex(hi),reachable_instruction_count=len(reached),
                direct_call_and_external_tail_edges=calls,indirect_edges=indirect,
                selected_argument_traces=traces,
                address_and_string_candidates=refs,
                memory_access_inventory=[rr[pc] for pc in sorted(reached) if access(rr[pc])],
                local_branch_inventory=[rr[pc] for pc in sorted(reached) if rr[pc]["op"] in CONTROL],
                raw_instruction_window=[rr[pc] for pc in sorted(rr)],
                unresolved_indirect_branches=unknown_branches)


def owner(elf,pc):
    return [[hex(lo),hex(hi)] for lo,hi in sorted(set(elf.fdes)) if lo<=pc<hi]


def timer_inventory(elf,rows,plt,fdes):
    interests={"timer_create","timer_settime","timer_gettime","timer_delete",
               "pthread_create","sigaction","signal","sigwait","sigwaitinfo","sigtimedwait"}
    edges=[]
    by_function={}
    for pc,r in rows.items():
        imp=imported(r,plt)
        if imp is None or imp.split("@")[0] not in interests:continue
        f=next(((lo,hi) for lo,hi in fdes.items() if lo<=pc<hi),None)
        rec=dict(site=r,import_symbol=imp,owner_fdes=owner(elf,pc))
        if f:
            lo,hi=f
            rr,reached,preds,_=reachable_graph(rows,lo,hi)
            rec["window"]=context(rr,lo,hi,pc,96,16)
            rec["arguments"]=[trace(reg,pc,lo,rr,reached,preds,elf,plt,1) for reg in (0,1,2,3)]
            if lo not in by_function:
                refs=address_refs(elf,rr,lo,hi)
                by_function[lo]=dict(start=hex(lo),end=hex(hi),
                                     strings=[x for x in refs if x["string"] is not None],
                                     code_address_candidates=[x for x in refs if x["section"]==".text"],
                                     candidate_stack_or_object_stores=[
                                         rr[q] for q in sorted(reached) if access(rr[q]) and
                                         (rr[q]["op"].startswith("STR") or rr[q]["op"]=="STP")])
        edges.append(rec)
    return dict(imports_present=sorted({name for name in plt.values() if name and name.split("@")[0] in interests}),
                calls=edges,owner_function_materializations=list(by_function.values()))


def callers(elf,rows,targets):
    return [dict(edge=r,owner_fdes=owner(elf,pc),
                 context=context(rows,min(rows),max(rows)+4,pc,24,8))
            for pc,r in rows.items() if r["op"] in ("BL","B") and int(r["target"],16) in targets]


def descendants(elf,rows,plt,fdes,roots):
    todo=deque((lo,0,[]) for lo in roots)
    seen=set();out=[];truncated=False
    while todo:
        lo,depth,path=todo.popleft()
        if lo in seen or lo not in fdes:continue
        if len(seen)>=24:truncated=True;break
        seen.add(lo);hi=fdes[lo]
        rr,reached,_,_=reachable_graph(rows,lo,hi)
        edges=[];interest=[]
        for pc in sorted(reached):
            r=rr[pc]
            if r["op"] not in ("BL","B"):continue
            dst=int(r["target"],16)
            if r["op"]=="B" and lo<=dst<hi:continue
            imp=imported(r,plt)
            d=dict(instruction=r,import_symbol=imp,target_exact_fde=(dst in fdes))
            edges.append(d)
            if dst in (ACK,OPENING,0xb8c0,HELPER) or (imp and
                any(s in imp for s in ("timer_","open","get_system_info","pthread_create"))):
                interest.append(d)
            if depth<2 and dst in fdes and not lo<=dst<hi:
                todo.append((dst,depth+1,path+[r]))
        out.append(dict(start=hex(lo),end=hex(hi),depth=depth,path=path,
                        direct_edges=edges,interesting_edges=interest,
                        indirect_sites=[rr[pc] for pc in sorted(reached) if rr[pc]["op"] in ("BLR","BR")]))
    return dict(roots=[hex(r) for r in roots],functions=out,search_truncated=truncated)


def main():
    with tempfile.TemporaryDirectory(prefix="armada-886-") as td:
        pm,pin=FETCH("pm_service",td)
        rows={pc:extend(r) for pc,r in pm.rows.items()}
        plt=plt_map(pm);assert plt
        fdes={lo:hi for lo,hi in pm.fdes if lo in rows and hi-4 in rows}
        for lo,hi in ((CONNECT,0x6aa4),(HELPER,0xad1c),(ACK,0x6c18),(OPENING,0xaba8)):
            assert fdes[lo]==hi
        assert any(r["type"]==1027 and r["target"]==CONNECT for r in pm.by_slot[0xc298])
        assert any(r["type"]==1027 and r["target"]==ACK for r in pm.by_slot[0xc2a8])
        assert rows[TIMER]["op"]=="BL" and imported(rows[TIMER],plt)=="timer_settime"
        assert rows[NOTIFY_CALL]["op"]=="BL" and int(rows[NOTIFY_CALL]["target"],16)==HELPER
        assert rows[0x6c08]["op"]=="BL" and int(rows[0x6c08]["target"],16)==OPENING
        assert rows[OPEN_CALL]["op"]=="BL" and "__open_2" in (imported(rows[OPEN_CALL],plt) or "")
        funcs=[function_data(pm,rows,plt,fdes,lo,fdes[lo],
                            {TIMER,NOTIFY_CALL,0x6c08,OPEN_CALL}) for lo in KNOWN]
        timers=timer_inventory(pm,rows,plt,fdes)
        roots=[CONNECT,HELPER]
        # Include only code-address materializations in functions owning a
        # timer_create call, not assuming any of them are actual callbacks.
        creators={int(a,16) for e in timers["calls"] if e["import_symbol"].split("@")[0]=="timer_create"
                  for a,b in e["owner_fdes"]}
        cb=[]
        for f in timers["owner_function_materializations"]:
            if int(f["start"],16) not in creators:continue
            for r in f["code_address_candidates"]:
                if r["exact_fde"]:
                    cb.append(dict(timer_create_owner=f["start"],candidate=r))
                    roots.append(int(r["address"],16))
        tree=descendants(pm,rows,plt,fdes,sorted(set(roots)))
        result=dict(step=886,blob_verified=True,source=pin,connect_entry=hex(CONNECT),
                    timer_settime_site=hex(TIMER),helper_site=hex(NOTIFY_CALL),helper_entry=hex(HELPER),
                    acknowledgement_entry=hex(ACK),opening_entry=hex(OPENING),
                    function_evidence=funcs,timer_and_thread_api_inventory=timers,
                    timer_create_code_address_candidates=cb,
                    helper_ack_opening_direct_references=callers(pm,rows,{HELPER,ACK,OPENING}),
                    bounded_connect_helper_candidate_callback_graph=tree,
                    timer_callback_identity_proven=False,object_alias_proven=False,
                    actual_timer_firing_proven=False,actual_notification_proven=False,
                    acknowledgement_order_proven=False,pathname_proven=False,
                    first_modem_start_proven=False,smem_item134_order_proven=False,
                    vendor_execution=False,phone_operations=0)
        compact=[dict(start=f["start"],end=f["end"],
                      strings=[dict(address=r["address"],string=r["string"],pc=r["words"][-1]["pc"])
                               for r in f["address_and_string_candidates"] if r["string"] is not None],
                      direct=[dict(pc=c["instruction"]["pc"],target=c["instruction"]["target"],
                                   import_symbol=c["import_symbol"]) for c in f["direct_call_and_external_tail_edges"]],
                      indirect_sites=[i["instruction"]["pc"] for i in f["indirect_edges"]]) for f in funcs]
        print("STEP886_PINNED_ELF=PASS")
        print("STEP886_FUNCTION_SUMMARY="+json.dumps(compact,sort_keys=True))
        print("STEP886_TIMER_API_CALLS="+json.dumps([dict(site=e["site"]["pc"],import_symbol=e["import_symbol"],
             owner_fdes=e["owner_fdes"]) for e in timers["calls"]],sort_keys=True))
        print("STEP886_RESULT_JSON="+json.dumps(result,sort_keys=True))
        print("STEP886_MODEM_FIRST_START_PROVEN=false")
        print("STEP886_PHONE_OPERATIONS=0")


if __name__=="__main__":
    main()
