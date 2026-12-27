#!/usr/bin/env python3
"""Step 885: correlate public connection API slots, proxy transaction codes,
server onTransact slot selection, and service image-relative function pointers.

Read only the verified public ELFs. Model finite direct/conditional edges;
returning calls and callee-saved registers are ABI assumptions. Matching table
offsets do not establish runtime object identity, live dispatch, pathname,
or modem startup.
"""
import json
import runpy
import tempfile
from collections import deque
from pathlib import Path

PREV = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-cfi-static-checker-client-api-884.py")))
BINDER = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-binder-transaction-register-provenance-882.py")))
FETCH, extend, plt_map = PREV["FETCH"], PREV["extend"], PREV["plt_map"]
resolve_veneer = PREV["resolve_veneer"]
reachable_graph, reaching = PREV["reachable_graph"], PREV["reaching"]
matching_constants = PREV["matching_constants"]
PROXY_AP, SERVICE_AP = 0x114a8, 0xc268
SLOTS = (32,40,48,56,64,72)
START, END = BINDER["START"], BINDER["END"]
APIS = {"pm_client_register","pm_client_unregister","pm_client_connect",
        "pm_client_disconnect","pm_client_event_acknowledge","pm_service_shutdown",
        "pm_show_peripherals"}
ACK_SLOT = 64


def fde_map(elf, rows):
    return {lo: hi for lo, hi in elf.fdes if lo in rows and hi-4 in rows and hi>lo}


def direct_edge(r, elf, plt):
    if r["op"] not in ("BL","B"):
        return None
    to = int(r["target"],16)
    return dict(instruction=r,plt_import=plt.get(to),target_symbols=elf.names_at(to))


def table(elf, ap):
    assert ap-16 not in elf.by_slot and ap-8 not in elf.by_slot
    assert elf.read_va(ap-16)==0 and elf.read_va(ap-8)==0
    result=[]
    for offset in SLOTS:
        va=ap+offset
        r=elf.describe(va)
        rel=r.get("relocation",{})
        target=rel.get("target")
        result.append(dict(byte_offset=offset,slot_index=offset//8,slot=hex(va),
                           target=target,relocation=r,exact_fde=r.get("target_exact_fde",[])))
    return result


def slot_matches(elf,rr,lo,reached,preds,plt,pc,offsets):
    row=rr[pc]
    if row["op"] not in ("BLR","BR"):
        return None
    target=reaching(row["reg"],pc,lo,rr,reached,preds,elf,plt)
    hits=[x for x in target["recognized_writers"] if x["op"]=="LDR" and
          x.get("width")==8 and x.get("offset") in offsets]
    if not hits:
        return None
    base=[]
    for h in hits:
        base.append(dict(target_load=h,
                         provenance=reaching(h["base"],int(h["pc"],16),lo,rr,reached,preds,elf,plt)))
    return dict(call=row,offsets=sorted({x["offset"] for x in hits}),
                recognized_target_writers=target["recognized_writers"],
                target_call_barriers=target["call_clobber_boundaries"],
                target_unknowns=target["unclassified_words"],
                base_provenance=base,
                arguments=[reaching(reg,pc,lo,rr,reached,preds,elf,plt) for reg in (0,1,2)])


def code_constant(row):
    if row["op"]=="MOVE_WIDE" and row.get("opc")==2:
        return row["imm"] << row["shift"]
    return None


def proxy_methods(elf,rows,plt,tables):
    out=[]
    for tab in tables:
        if not tab["target"] or not tab["exact_fde"]:
            continue
        lo=int(tab["target"],16)
        hi=int(tab["exact_fde"][0]["end"],16)
        assert tab["exact_fde"][0]["start"]==tab["target"]
        rr,reached,preds,unresolved=reachable_graph(rows,lo,hi)
        calls=[]
        for pc in sorted(reached):
            r=rr[pc]
            imp=plt.get(int(r["target"],16)) if r["op"]=="BL" else None
            possible_transact=r["op"] in ("BLR","BR") or (imp and "transact" in imp.lower())
            if not possible_transact: continue
            if r["op"] in ("BLR","BR"):
                t=reaching(r["reg"],pc,lo,rr,reached,preds,elf,plt)
                ptrs=[x for x in t["recognized_writers"] if x["op"]=="LDR" and
                      x.get("width")==8 and x.get("offset")==40]
                if not ptrs: continue  # candidate IBinder transact virtual offset
            else:
                t=None;ptrs=[]
            arg=reaching(1,pc,lo,rr,reached,preds,elf,plt)
            codes=sorted({code_constant(x) for x in arg["recognized_writers"]
                          if code_constant(x) in range(1,7)})
            if not codes: continue
            calls.append(dict(site=r,plt_import=imp,transaction_codes=codes,
                              transaction_register_trace=arg,target_register_trace=t,
                              transact_offset40_candidates=ptrs,
                              context=[rr[q] for q in range(max(lo,pc-36),min(hi,pc+8),4)]))
        serial=[]
        for pc in sorted(reached):
            r=rr[pc]
            if r["op"]=="BL":
                imp=plt.get(int(r["target"],16))
                if imp and ("Parcel" in imp or "transact" in imp.lower()):
                    serial.append(dict(site=r["pc"],symbol=imp,target=r["target"]))
        out.append(dict(offset=tab["byte_offset"],target=tab["target"],fde=[hex(lo),hex(hi)],
                        transaction_candidates=calls,parcel_call_inventory=serial,
                        modeled_reachable_instruction_count=len(reached),
                        unresolved_indirect_branches=unresolved))
    return out


def server_cases(elf,rows,plt):
    assert any(s["name"]==BINDER["ONTRANSACT"] and s["shndx"] and s["value"]==START
               and s["size"]==END-START for s in elf.symbols)
    # Step 882 verified switch bytes and scale. Recheck all key anchors;
    # table entries come from immutable .rodata bytes, not hardcoded targets.
    anchors={0xe5b4:0x51000428,0xe5c4:0x7100151f,0xe5cc:0x54001d48,
             0xe5d0:0xd0ffffa9,0xe5d4:0x913bc129,0xe5d8:0x1000008a,
             0xe5dc:0x3868692b,0xe5e0:0x8b0b094a,0xe5e4:0xd61f0140}
    for pc,w in anchors.items(): assert elf.read_va(pc,4)==w
    assert elf.location(0x4ef0,6)["name"]==".rodata"
    rr={pc:rows[pc] for pc in range(START,END,4)}
    cases=[]
    for tx in range(1,7):
        byte=elf.read_va(0x4ef0+tx-1,1)
        entry=0xe5e8+4*byte
        assert entry in rr
        reached,preds,unresolved=BINDER["graph"](rr,entry)
        hits=[]
        for pc in sorted(reached):
            hit=slot_matches(elf,rr,START,reached,preds,plt,pc,SLOTS)
            if hit: hits.append(hit)
        calls=[]
        for pc in sorted(reached):
            r=rr[pc]
            if r["op"]=="BL":
                imp=plt.get(int(r["target"],16))
                if imp and ("Parcel" in imp or "cfi" in imp):
                    calls.append(dict(site=r["pc"],symbol=imp))
        cases.append(dict(transaction_code=tx,table_index=tx-1,table_byte=byte,
                          switch_entry=hex(entry),candidate_virtual_dispatches=hits,
                          slot_offsets=sorted({o for h in hits for o in h["offsets"]}),
                          parcel_and_cfi_calls=calls,unresolved_indirect_branches=unresolved))
    return cases


def body_scan(elf,rows,plt,lo,hi,fdes):
    rr,reached,preds,unresolved=reachable_graph(rows,lo,hi)
    matches=[];edges=[];imports=[]
    for pc in sorted(reached):
        r=rr[pc]
        h=slot_matches(elf,rr,lo,reached,preds,plt,pc,SLOTS)
        if h: matches.append(h)
        if r["op"] not in ("BL","B"): continue
        to=int(r["target"],16)
        sym=plt.get(to)
        if sym:
            imports.append(dict(site=r["pc"],name=sym,target=r["target"]))
            # A PLT reference to a defined library-specific helper can be
            # associated with its in-image definition, but interposition
            # and reachability are not proven.
            if "pm_" in sym or "PeripheralManager" in sym:
                for ss in elf.symbols:
                    if ss["name"]!=sym or not ss["shndx"] or ss["type"]!=2: continue
                    resolved=resolve_veneer(elf,rows,ss["value"])
                    dest=int(resolved["resolved_target"],16)
                    if dest in fdes and not lo<=dest<hi:
                        edges.append(dict(edge=r,kind="defined_symbol_plt_candidate",
                                          import_symbol=sym,following_veneer=resolved,target=hex(dest)))
        elif to in fdes and not lo<=to<hi:
            edges.append(dict(edge=r,kind="direct_local_fde_edge",target=hex(to)))
    return dict(start=hex(lo),end=hex(hi),virtual_dispatches=matches,
                slot_offsets=sorted({o for m in matches for o in m["offsets"]}),
                cfi_type_id_materializations=matching_constants(rr,lo,hi),
                named_plt_calls=imports,helper_edges=edges,
                unresolved_indirect_branches=unresolved)


def api_methods(elf,rows,plt):
    fdes=fde_map(elf,rows)
    records=[];seen=set();cache={}
    for sym in elf.symbols:
        name,addr=sym["name"],sym["value"]
        if name not in APIS or not sym["shndx"] or (name,addr) in seen:continue
        seen.add((name,addr))
        v=resolve_veneer(elf,rows,addr)
        start=int(v["resolved_target"],16)
        bodies=[];visited=set();truncated=False
        if start in fdes:
            pending=deque([(start,0,[])])
            while pending:
                lo,depth,path=pending.popleft()
                if lo in visited:continue
                if len(visited)>=24:
                    truncated=True;break
                visited.add(lo)
                if lo not in cache:
                    cache[lo]=body_scan(elf,rows,plt,lo,fdes[lo],fdes)
                b=cache[lo]
                bodies.append(dict(depth=depth,entry_path=path,**b))
                if depth<2:
                    for e in b["helper_edges"]:
                        pending.append((int(e["target"],16),depth+1,path+[e]))
        records.append(dict(symbol=name,veneer=v,exact_entry_fde=start in fdes,body_search_truncated=truncated,bodies=bodies))
    return records


def service_entry_inventory(elf,rows,plt,tables):
    fs=fde_map(elf,rows)
    out=[]
    for tab in tables:
        if not tab["target"]:continue
        addr=int(tab["target"],16)
        if addr not in fs:continue
        hi=fs[addr]
        rr,reached,preds,unresolved=reachable_graph(rows,addr,hi)
        direct=[]
        for pc in sorted(reached):
            r=rr[pc]
            if r["op"] not in ("BL","B"):continue
            dst=int(r["target"],16)
            if r["op"]=="B" and addr<=dst<hi:continue
            e=direct_edge(r,elf,plt)
            e["exact_local_fde"]=([hex(dst),hex(fs[dst])] if dst in fs else None)
            direct.append(e)
        out.append(dict(slot_offset=tab["byte_offset"],entry=hex(addr),end=hex(hi),
                        direct_call_and_external_tail_edges=direct,
                        known_open_routine_direct_edges=[d for d in direct if
                            int(d["instruction"]["target"],16) in (0xa5c8,0x6b88,0xb8c0)],
                        indirect_calls=[rr[p] for p in sorted(reached) if rr[p]["op"] in ("BLR","BR")]))
    return out


def main():
    with tempfile.TemporaryDirectory(prefix="armada-885-") as td:
        lib,lib_id=FETCH("peripheral_client",td)
        pm,pm_id=FETCH("pm_service",td)
        lr,pr=({pc:extend(r) for pc,r in elf.rows.items()} for elf in (lib,pm))
        lplt,pplt=plt_map(lib),plt_map(pm)
        assert lplt and pplt
        pt,st=table(lib,PROXY_AP),table(pm,SERVICE_AP)
        assert next(x for x in pt if x["byte_offset"]==ACK_SLOT)["target"]=="0xdfb0"
        assert next(x for x in st if x["byte_offset"]==ACK_SLOT)["target"]=="0x6b88"
        proxy=proxy_methods(lib,lr,lplt,pt)
        server=server_cases(lib,lr,lplt)
        apis=api_methods(lib,lr,lplt)
        service=service_entry_inventory(pm,pr,pplt,st)
        mapping=[]
        for o in SLOTS:
            p=next((m for m in proxy if m["offset"]==o),None)
            txs=sorted({t for c in p["transaction_candidates"] for t in c["transaction_codes"]}) if p else []
            matching_cases=[dict(transaction_code=c["transaction_code"],switch_entry=c["switch_entry"],
                                 offsets=c["slot_offsets"],call_sites=[h["call"]["pc"] for h in c["candidate_virtual_dispatches"] if o in h["offsets"]])
                            for c in server if c["transaction_code"] in txs and o in c["slot_offsets"]]
            methods=[]
            for a in apis:
                for b in a["bodies"]:
                    sites=[m["call"]["pc"] for m in b["virtual_dispatches"] if o in m["offsets"]]
                    if sites:
                        methods.append(dict(symbol=a["symbol"],body=b["start"],depth=b["depth"],
                                            sites=sites,cfi_type_id_materializations=len(b["cfi_type_id_materializations"]),
                                            path_edge_kinds=[e["kind"] for e in b["entry_path"]]))
            mapping.append(dict(offset=o,proxy_target=next(x["target"] for x in pt if x["byte_offset"]==o),
                                service_target=next(x["target"] for x in st if x["byte_offset"]==o),
                                candidate_transaction_codes=txs,matching_server_cases=matching_cases,
                                named_api_candidate_bodies=methods))
        ack=next(m for m in mapping if m["offset"]==64)
        assert 5 in ack["candidate_transaction_codes"]
        assert any(c["transaction_code"]==5 for c in ack["matching_server_cases"])
        assert any(m["symbol"]=="pm_client_event_acknowledge" for m in ack["named_api_candidate_bodies"])
        result=dict(step=885,blob_verified=True,sources={"peripheral_client":lib_id,"pm_service":pm_id},
                    proxy_address_point=hex(PROXY_AP),service_address_point=hex(SERVICE_AP),
                    proxy_table=pt,service_table=st,slot_mapping=mapping,
                    proxy_method_evidence=proxy,server_case_evidence=server,api_evidence=apis,
                    service_entry_direct_inventory=service,
                    runtime_object_identity_proven=False,actual_virtual_dispatch_proven=False,
                    pathname_proven=False,first_modem_start_proven=False,smem_item134_order_proven=False,
                    vendor_execution=False,phone_operations=0)
        print("STEP885_PINNED_ELFS=PASS")
        print("STEP885_SLOT_MAPPING="+json.dumps(mapping,sort_keys=True))
        print("STEP885_RESULT_JSON="+json.dumps(result,sort_keys=True))
        print("STEP885_MODEM_FIRST_START_PROVEN=false")
        print("STEP885_PHONE_OPERATIONS=0")


if __name__=="__main__":
    main()
