#!/usr/bin/env python3
"""Step 888: object construction, field initialization and list registration.

Only inspect verified public ELF bytes. Candidate aliases are bounded register
provenance, not whole-program alias analysis. Decoded fields only (no raw
vendor words in the evidence). No vendor execution or phone operations.
"""
import json
import runpy
import tempfile
from functools import lru_cache
from pathlib import Path

Q=runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-timer-callback-entry-validation-887.py")))
P=Q["P"]
FETCH,extend,plt_map=Q["FETCH"],Q["extend"],Q["plt_map"]
graph,reaching=Q["graph"],Q["reaching"]
row,expect,trace=Q["row"],Q["expect"],Q["trace"]
CREATOR,ALLOC,OBJECT=0x6ca8,0x6e18,0x6e28
CONNECT,ACK,OPEN=0x6808,0x6b88,0xa5c8
FIELDS=(16,176)

def sx(n,bits):
    return n-(1<<bits) if n&(1<<(bits-1)) else n

def vector_store(r):
    # Narrow SIMD&FP immediate-store decoder; no data-value inference.
    w=int(r["word"],16)
    if not ((w>>26)&1):return None
    opc=(w>>30)&3
    if (w&0x3a000000)==0x28000000 and not ((w>>22)&1) and opc<3:
        width=4<<opc
        return dict(op="SIMD_STP",pc=r["pc"],base=(w>>5)&31,
                    offset=sx((w>>15)&127,7)*width,width=width,
                    registers=[w&31,(w>>10)&31],
                    mode=("non-temporal","post-index","offset","pre-index")[(w>>23)&3])
    sub=(w>>22)&3
    if sub not in (0,2) or (sub==2 and opc!=0):return None
    width=16 if sub==2 else 1<<opc
    if (w&0x3b000000)==0x39000000:
        return dict(op="SIMD_STR",pc=r["pc"],base=(w>>5)&31,
                    register=w&31,width=width,offset=((w>>10)&4095)*width,mode="offset")
    if (w&0x3b200000)==0x38000000 and ((w>>10)&3)!=2:
        return dict(op="SIMD_STR",pc=r["pc"],base=(w>>5)&31,
                    register=w&31,width=width,offset=sx((w>>12)&511,9),
                    mode=("unscaled","post-index","unsupported","pre-index")[(w>>10)&3])
    return None

def is_store(r):
    return (r["op"].startswith("STR") or r["op"]=="STP") and "offset" in r and "width" in r

def compact_event(r):
    return row(r)

def alias_engine(elf,rr,reached,preds,plt):
    @lru_cache(maxsize=None)
    def base(reg,use,depth):
        if reg==31 or depth<0 or use not in reached:return ()
        rrdefs=reaching(reg,use,CREATOR,rr,reached,preds,elf,plt)
        out=set()
        for d in rrdefs["recognized_writers"]:
            pc=int(d["pc"],16)
            if pc==OBJECT and reg==20:
                out.add(0);continue
            op=d["op"]
            if op=="MOV_X" and d.get("dest")==reg:
                out.update(base(d["source"],pc,depth-1))
            if op in ("ADD_IMM","SUB_IMM") and d.get("dest")==reg and not d.get("setflags"):
                delta=d["imm"] * (-1 if op=="SUB_IMM" else 1)
                out.update(x+delta for x in base(d["base"],pc,depth-1))
            if op in ("STR_INDEXED","LDR_INDEXED","STP","LDP") and d.get("base")==reg and d.get("mode") in ("pre-index","post-index"):
                # Avoid ambiguous writeback when the base register is also loaded.
                if op.startswith("LD") and (d.get("register")==reg or reg in d.get("registers",[])):continue
                out.update(x+d["offset"] for x in base(reg,pc,depth-1))
        return tuple(sorted(out))
    return base

def candidate_interval(r,baseoffs):
    offset=0 if r.get("mode")=="post-index" else r["offset"]
    width=r["width"]*(2 if r["op"] in ("STP","SIMD_STP") else 1)
    return [[b+offset,b+offset+width] for b in baseoffs]

def overlaps(interval,offset,width=8):
    return interval[0]<offset+width and offset<interval[1]

def main():
    prior=json.loads((Path(__file__).resolve().parents[1]/"validation"/
        "pixel5a-timer-callback-entry-validation-887.json").read_text())
    assert prior["step"]==887 and prior["checkpoint_ci_status"]=="PASS"
    assert prior["verified"]["first_modem_start_proven"] is False
    with tempfile.TemporaryDirectory(prefix="armada-888-") as td:
        elf,source=FETCH("pm_service",td)
        assert source==prior["source"]["pm_service"]
        rows={pc:extend(r) for pc,r in elf.rows.items()}
        plt=plt_map(elf)
        fdes={lo:hi for lo,hi in elf.fdes if lo in rows and hi-4 in rows}
        for lo,hi in ((CREATOR,0x7474),(CONNECT,0x6aa4),(ACK,0x6c18),(OPEN,0xaba8)):
            assert fdes[lo]==hi
        rr,reached,preds,unresolved=graph(rows,CREATOR,fdes[CREATOR])
        base=alias_engine(elf,rr,reached,preds,plt)
        alloc=expect(rows,ALLOC,"BL")
        alloc["import_symbol"]=P["imported"](rows[ALLOC],plt)
        alloc["argument0_trace"]=trace(elf,rows,plt,fdes,CREATOR,ALLOC,0,2)
        object_move=expect(rows,OBJECT,"MOV_X",dest=20,source=0)
        alloc_to_object=dict(anchors=[row(rows[p]) for p in range(ALLOC+4,OBJECT+4,4)],
                             local_return_value_trace=trace(elf,rows,plt,fdes,CREATOR,OBJECT,0,2))
        assert base(20,0x6fa0,5)==(0,)
        assert 176 in base(28,0x71a4,5)
        object_stores=[];unmapped_stores=[];object_calls=[]
        for pc in sorted(reached):
            r=rr[pc]
            if is_store(r): sr=row(r)
            else: sr=vector_store(r) if r["op"]=="other" else None
            if sr is not None:
                bs=base(sr["base"],pc,6)
                if bs:
                    iv=candidate_interval(sr,bs)
                    object_stores.append(dict(instruction=sr,base_offset_candidates=list(bs),
                        byte_intervals=iv,overlap_fields=[f for f in FIELDS if any(overlaps(i,f) for i in iv)],
                        alias_exhaustive=False))
                elif sr["base"] not in (29,31) and (sr["offset"] in FIELDS or
                        sr.get("mode") in ("pre-index","post-index")):
                    unmapped_stores.append(sr)
            if r["op"]=="BL":
                args={str(reg):list(base(reg,pc,6)) for reg in range(4) if base(reg,pc,6)}
                if args:
                    object_calls.append(dict(site=hex(pc),target=r["target"],import_symbol=P["imported"](r,plt),
                                             object_relative_argument_candidates=args))
        field_coverage={str(f):[x for x in object_stores if f in x["overlap_fields"]] for f in FIELDS}
        assert any(x["instruction"]["pc"]=="0x6fa4" for x in field_coverage["176"])
        # The actual field is read during access/open; a match in the
        # constructor or a passed address is not proof of its contents.
        pathname_loads=[expect(rows,p,"LDR",base=20,offset=16,width=8)
                         for p in (0x7058,0xa7e8,0xaad0,0xab14)]
        path_use_calls=[]
        for p in (0x7058,0xa7e8,0xaad0,0xab14):
            lo=CREATOR if p<fdes[CREATOR] else OPEN
            for q in range(p+4,min(p+48,fdes[lo]),4):
                r=rows[q]
                if r["op"]=="BL":
                    path_use_calls.append(dict(load=hex(p),next_call=hex(q),symbol=P["imported"](r,plt),
                        call_arg_traces={str(i):trace(elf,rows,plt,fdes,lo,q,i,1) for i in (0,1,2)}))
                    break
                if r["op"] in ("B","BR","RET"):break
        # List node candidate: paired +8,+16 stores followed by neighboring
        # links and service-relative updates. Do not assume container type.
        insertion=[
            expect(rows,0x741c,"STP",base=8,offset=8,registers=[19,20],width=8),
            expect(rows,0x7428,"STR",base=8,offset=0,register=9,width=8),
            expect(rows,0x742c,"STR",base=9,offset=8,register=8,width=8),
            expect(rows,0x7434,"STR",base=22,offset=32,register=8,width=8),
            expect(rows,0x743c,"STR",base=22,offset=48,register=8,width=8)]
        insertion_traces={hex(pc):{str(r):trace(elf,rows,plt,fdes,CREATOR,pc,r,3) for r in regs}
                         for pc,regs in ((0x741c,(8,19,20)),(0x7428,(8,9)),
                                         (0x7434,(8,22)),(0x743c,(8,22)))}
        insertion_payload_alias=base(20,0x741c,6)
        assert 0 in insertion_payload_alias
        lookup=[]
        for lo,head,sentinel,advance,payload,inner_head,inner_sentinel,inner_payload in (
                (CONNECT,0x6834,0x6828,0x6864,0x6870,0x6874,0x6878,0x6884),
                (ACK,0x6b90,0x6b94,0x6bc8,0x6bd4,0x6bd8,0x6bdc,0x6be8)):
            h=expect(rows,head,"LDR",base=0,offset=40,width=8)
            s=expect(rows,sentinel,"ADD_IMM",base=0,imm=32)
            n=expect(rows,advance,"LDR",base=8,offset=8,width=8)
            v=expect(rows,payload,"LDR",base=8,offset=16,width=8)
            ih=expect(rows,inner_head,"LDR",base=v["register"],offset=72,width=8)
            ins=expect(rows,inner_sentinel,"ADD_IMM",base=v["register"],imm=64)
            ip=expect(rows,inner_payload,"LDR",base=10,offset=16,width=8)
            lookup.append(dict(entry=hex(lo),outer_head=h,outer_sentinel=s,outer_advance=n,outer_payload=v,
                inner_head=ih,inner_sentinel=ins,inner_payload=ip,
                outer_node_trace=trace(elf,rows,plt,fdes,lo,payload,8,2)))
        # Only direct references with exact enclosing FDEs; no live caller claim.
        callers=[]
        for pc,r in rows.items():
            if r["op"] not in ("BL","B") or r["target"]!=hex(CREATOR):continue
            owners=[lo for lo,hi in fdes.items() if lo<=pc<hi]
            rec=dict(site=hex(pc),kind=r["op"],owner_fdes=[hex(x) for x in owners])
            for lo in owners:
                try:
                    rec["argument_traces"]={str(i):trace(elf,rows,plt,fdes,lo,pc,i,2) for i in (0,1,2)}
                except AssertionError:
                    rec["modeled_call_reachable"]=False
            callers.append(rec)
        result=dict(step=888,blob_verified=True,source=source,allocation_candidate=alloc,
            object_base_assignment=object_move,allocation_to_object=alloc_to_object,
            object_store_candidates=object_stores,field_store_coverage=field_coverage,
            unresolved_store_candidates=unmapped_stores,object_relative_call_candidates=object_calls,
            pathname_loads=pathname_loads,pathname_next_call_candidates=path_use_calls,
            registration_insertion_candidates=insertion,registration_argument_traces=insertion_traces,
            registration_payload_base_offsets=list(insertion_payload_alias),
            connect_ack_lookup_candidates=lookup,creator_direct_callers=callers,
            unresolved_indirect_branches=[row(x) for x in unresolved],
            object_alias_proven=False,pathname_proven=False,live_registration_proven=False,
            first_modem_start_proven=False,smem_item134_order_proven=False,
            vendor_execution=False,phone_operations=0)
        summary=dict(allocation_symbol=alloc["import_symbol"],object_store_count=len(object_stores),
                     field_16_store_sites=[x["instruction"]["pc"] for x in field_coverage["16"]],
                     field_176_store_sites=[x["instruction"]["pc"] for x in field_coverage["176"]],
                     object_relative_calls=len(object_calls),registration_payload_offset=16,
                     lookup_payload_offsets=[x["outer_payload"]["offset"] for x in lookup],
                     creator_reference_count=len(callers))
        print("STEP888_PINNED_ELF=PASS")
        print("STEP888_REGISTRATION_LOOKUP_LAYOUT=PASS")
        print("STEP888_SUMMARY="+json.dumps(summary,sort_keys=True))
        print("STEP888_RESULT_JSON="+json.dumps(result,sort_keys=True))
        print("STEP888_MODEM_FIRST_START_PROVEN=false")
        print("STEP888_PHONE_OPERATIONS=0")

if __name__=="__main__":
    main()
