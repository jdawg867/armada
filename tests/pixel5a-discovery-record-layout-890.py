#!/usr/bin/env python3
"""Step 890: verify discovery-record index arithmetic and stack-frame candidates.

Static read-only inspection of pinned public pm-service and libmdmdetect.
No vendor executable, device, or modem operations. Bounded control-flow
and register-origin checks do not establish live memory identity or path
feasibility.
"""
import json
import runpy
import tempfile
from collections import deque
from pathlib import Path

S=runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-discovery-pathname-input-889.py")))
R,Q,P=S["R"],S["Q"],S["P"]
FETCH,fetch_mdm=S["FETCH"],S["fetch_mdm"]
extend,plt_map,graph,reaching=S["extend"],S["plt_map"],S["graph"],S["reaching"]
row,expect,trace=S["row"],S["expect"],S["trace"]
MAIN,DISCOVERY=0x7dbc,0x7f44
CREATOR=0x6ca8
PROVIDER=0x2c68
STRIDE=900
GROUPS=(dict(site=0x2d50,index=0x2d38,cmp=0x2d3c,guard=0x2d40,
             multiply=0x2d44,add=0x2d4c,displacement=8,capacity=4,count_base=19),
        dict(site=0x2e48,index=0x2e30,cmp=0x2e34,guard=0x2e38,
             multiply=0x2e3c,add=0x2e44,displacement=3608,capacity=8,count_base=24),
        dict(site=0x2e7c,index=0x2e64,cmp=0x2e68,guard=0x2e6c,
             multiply=0x2e70,add=0x2e78,displacement=8,capacity=4,count_base=19))

def decode_mul(r):
    """Recognize MADD/MSUB and signed/unsigned long variants."""
    d=dict(r);w=int(r["word"],16)
    form=w&0x7fe00000;sf=(w>>31)&1
    if form==0x1b000000:op="MSUB" if w&(1<<15) else "MADD"
    elif sf and form==0x1b200000:op="SMSUBL" if w&(1<<15) else "SMADDL"
    elif sf and form==0x1ba00000:op="UMSUBL" if w&(1<<15) else "UMADDL"
    else:return d
    dest=w&31
    d.update(op=op,dest=dest,rn=(w>>5)&31,rm=(w>>16)&31,ra=(w>>10)&31,
             width=64 if sf else 32,writes=[] if dest==31 else [dest])
    return d

def cfg(elf,rows,lo,hi):
    rr,seen,preds,unresolved=graph(rows,lo,hi)
    succ={p:set() for p in seen}
    for q,ps in preds.items():
        for p in ps:succ[p].add(q)
    return rr,seen,preds,succ,unresolved

def closure(edges,start,stop=None):
    q=deque([start]);seen=set()
    while q:
        p=q.popleft()
        if p==stop or p in seen:continue
        seen.add(p);q.extend(edges.get(p,()))
    return seen

def sp_effect(r):
    """Recognized or potential instructions changing SP; no exhaustive ISA claim."""
    op=r["op"];w=int(r["word"],16)
    if op in ("ADD_IMM","SUB_IMM","ADD_SUB_REG") and r.get("dest")==31 and not r.get("setflags"):
        if op in ("ADD_IMM","SUB_IMM") and r.get("base")==31:
            return dict(instruction=row(r),delta=r["imm"]*(-1 if op=="SUB_IMM" else 1),kind="arithmetic")
        return dict(instruction=row(r),delta=None,kind="computed_stack_pointer")
    if r.get("base")==31 and r.get("mode") in ("post-index","pre-index"):
        return dict(instruction=row(r),delta=r.get("offset"),kind="memory_writeback")
    # For unclassified load/store pairs or single immediate memory forms,
    # explicitly flag any potential SP writeback instead of assuming no change.
    if op=="other" and ((w>>5)&31)==31:
        if (w&0x3a000000)==0x28000000 and ((w>>23)&3) in (1,3):
            return dict(site=r["pc"],delta=None,kind="unclassified_pair_stack_writeback")
        if (w&0x3b200000)==0x38000000 and ((w>>10)&3) in (1,3):
            return dict(site=r["pc"],delta=None,kind="unclassified_single_stack_writeback")
    return None

def frame_slice(rr,preds,succ,entry,source,target):
    # All syntactic instructions reachable from the discovery call AND able
    # to reach the target; exclude epilogue-only instructions from linear scan.
    forward=closure(succ,source);back=closure(preds,target)
    relevant=forward&back
    changes=[sp_effect(rr[p]) for p in sorted(relevant-{target})]
    changes=[x for x in changes if x is not None]
    bypass=target in closure(succ,entry,stop=source)
    return dict(source=hex(source),target=hex(target),reachable=target in forward,
                modeled_discovery_dominates_target=not bypass,
                path_slice_instruction_count=len(relevant),
                stack_pointer_changes_on_slice=changes,
                recognized_fixed_frame_candidate=target in forward and not bypass and not changes,
                unclassified_instruction_count=sum(rr[p]["op"]=="other" for p in relevant),
                returning_calls_assumed_preserve_sp=True,exhaustive_stack_effects_proven=False)

def compact_trace(elf,rows,plt,fdes,lo,site,reg,depth=2):
    if reg==31:return dict(register=31,use=hex(site),architectural_zero_candidate=True)
    return trace(elf,rows,plt,fdes,lo,site,reg,depth)

def writer_sites(t):
    return {int(w["pc"],16) for w in t.get("writers",[])}

def constant_candidates(elf,rows,plt,fdes,lo,site,reg):
    _,_,_,origin=S["origin_engine"](elf,rows,plt,lo,fdes[lo])
    return sorted({x["offset"] for x in origin(reg,site) if x["root"]=="constant"})

def branch_fields(r):
    d=row(r);w=int(r["word"],16)
    if r["op"]=="CBZ_CBNZ":
        d.update(test_register=w&31,nonzero=bool(w&(1<<24)),width=64 if w&(1<<31) else 32)
    elif r["op"]=="TBZ_TBNZ":
        d.update(test_register=w&31,nonzero=bool(w&(1<<24)),
                 bit=((w>>31)<<5)|((w>>19)&31))
    return d

def relevant_loop_window(rows,start,end):
    return [branch_fields(rows[p]) for p in range(start,end,4) if
            rows[p]["op"] in ("B","B.cond","CBZ_CBNZ","TBZ_TBNZ","ADD_IMM","SUB_IMM",
                               "LDR","LDR_UNSIGNED_VARIANT","LDP","MOV_W","MOV_X","MOVE_WIDE",
                               "ADD_SUB_REG")]

def main():
    prior=json.loads((Path(__file__).resolve().parents[1]/"validation"/
        "pixel5a-discovery-pathname-input-889.json").read_text())
    assert prior["step"]==889 and prior["checkpoint_ci_status"]=="PASS"
    assert prior["verified"]["pathname_proven"] is False
    with tempfile.TemporaryDirectory(prefix="armada-890-") as td:
        pm,pm_pin=FETCH("pm_service",td);mdm,mdm_pin=fetch_mdm(td)
        assert pm_pin==prior["source"]["pm_service"] and mdm_pin==prior["source"]["mdmdetect"]
        pr={pc:decode_mul(extend(r)) for pc,r in pm.rows.items()}
        mr={pc:decode_mul(extend(r)) for pc,r in mdm.rows.items()}
        pp,mp=plt_map(pm),plt_map(mdm)
        pf={lo:hi for lo,hi in pm.fdes if lo in pr and hi-4 in pr}
        mf={lo:hi for lo,hi in mdm.fdes if lo in mr and hi-4 in mr}
        assert pf[MAIN]==0x8ca8
        assert any(s["name"]=="get_system_info" and s["shndx"] and s["value"]==PROVIDER
                   and s["size"]==0x2fa4-PROVIDER for s in mdm.symbols)
        mf[PROVIDER]=0x2fa4
        assert P["imported"](pr[DISCOVERY],pp)=="get_system_info"
        # Caller-side zero-initialized scratch buffer, two record group starts.
        scratch=[expect(pr,0x7f24,"ADD_IMM",base=31,dest=0,imm=160),
                 expect(pr,0x7f28,"MOVE_WIDE",dest=2,imm=10808,opc=2,shift=0),
                 expect(pr,0x7f2c,"MOV_W",dest=1,source=31),
                 expect(pr,0x7f40,"ADD_IMM",base=31,dest=0,imm=160)]
        init_symbol=P["imported"](pr[0x7f3c],pp)
        setup=[expect(pr,0x80b0,"ADD_IMM",base=31,dest=8,imm=160),
               expect(pr,0x80c4,"ADD_IMM",base=8,dest=23,imm=8),
               expect(pr,0x80e0,"ADD_IMM",base=23,dest=23,imm=900),
               expect(pr,0x82e8,"ADD_IMM",base=31,dest=8,imm=160),
               expect(pr,0x8300,"ADD_IMM",base=8,dest=23,imm=3608),
               expect(pr,0x8314,"ADD_IMM",base=23,dest=23,imm=900)]
        for s in (0x8280,0x84c0):
            expect(pr,s,"BL",target=hex(CREATOR))
        rr,seen,preds,succ,unresolved=cfg(pm,pr,MAIN,pf[MAIN])
        frames=[frame_slice(rr,preds,succ,MAIN,DISCOVERY,s)
                for s in (0x80b0,0x8280,0x82e8,0x84c0)]
        # Compare the buffer to the arithmetic pattern, not to live memory.
        layout=dict(total_buffer_bytes=10808,header_bytes=8,record_stride_bytes=STRIDE,
                    group0=dict(offset=8,capacity=4),group1=dict(offset=3608,capacity=8),
                    path_field_offset=68,name_field_offset=4)
        assert layout["group0"]["offset"]+4*STRIDE==layout["group1"]["offset"]
        assert layout["group1"]["offset"]+8*STRIDE==layout["total_buffer_bytes"]

        # Verify provider multiply-add arithmetic with each operand's actual
        # reaching writers. Count loads and guards alone are insufficient.
        mrr,mseen,mpreds,msucc,munresolved=cfg(mdm,mr,PROVIDER,mf[PROVIDER])
        _,_,_,morigin=S["origin_engine"](mdm,mr,mp,PROVIDER,mf[PROVIDER])
        provider=[]
        for g in GROUPS:
            i=expect(mr,g["index"],"LDR_UNSIGNED_VARIANT",base=g["count_base"],offset=0,register=8,width=4,opc=2)
            c=expect(mr,g["cmp"],"SUB_IMM",base=8,dest=31,imm=g["capacity"],setflags=True,width=32)
            b=expect(mr,g["guard"],"B.cond",cond=10)
            mul=mr[g["multiply"]]
            assert mul["op"] in ("MADD","SMADDL","UMADDL") and mul["dest"]==8 and mul["width"]==64,mul
            add=expect(mr,g["add"],"ADD_IMM",base=8,dest=0,imm=g["displacement"])
            assert mr[g["site"]]["op"]=="BL"
            operands={k:compact_trace(mdm,mr,mp,mf,PROVIDER,g["multiply"],mul[k],3)
                      for k in ("rn","rm","ra")}
            constants={k:constant_candidates(mdm,mr,mp,mf,PROVIDER,g["multiply"],mul[k])
                       for k in ("rn","rm")}
            index_operands=[k for k in ("rn","rm") if g["index"] in writer_sites(operands[k])]
            stride_operands=[k for k,v in constants.items() if STRIDE in v]
            assert len(index_operands)==1 and len(stride_operands)==1 and index_operands!=stride_operands,(g,mul,constants)
            roots=morigin(mul["ra"],g["multiply"])
            assert any(t["root"]=="entry_x0" and t["offset"]==0 for t in roots),(g,mul,roots)
            provider.append(dict(call_site=hex(g["site"]),call_symbol=P["imported"](mr[g["site"]],mp),
                    count_load=i,count_compare=c,count_limit_branch=b,multiply_add=row(mul),
                    final_record_offset_add=add,operands=operands,constant_candidates=constants,
                    index_operand=index_operands[0],stride_operand=stride_operands[0],
                    accumulator_origins=roots,record_base_offset=g["displacement"],count_guard_limit=g["capacity"],
                    formula="entry_x0 + signed_count * 900 + "+str(g["displacement"]),
                    conditional_guard_is_signed_ge=True,nonnegative_count_proven=False))
        # Header provenance: two counters start in shared buffer, including
        # the pointer writeback candidate. Document count stores separately.
        header=expect(mr,0x2cb4,"STR_INDEXED",base=24,offset=4,mode="post-index",register=31,width=8)
        count_base_before=compact_trace(mdm,mr,mp,mf,PROVIDER,0x2cb4,24,3)
        count_updates=[]
        for p in sorted(mseen):
            r=mr[p]
            if r["op"].startswith("STR") and r.get("base") in (19,24) and r.get("offset")==0:
                record=dict(instruction=row(r))
                if r.get("register") not in (None,31):
                    record["value_trace"]=compact_trace(mdm,mr,mp,mf,PROVIDER,p,r["register"],2)
                count_updates.append(record)

        result=dict(step=890,blob_verified=True,source=dict(pm_service=pm_pin,mdmdetect=mdm_pin),
            service_scratch_buffer=dict(anchors=scratch,initialization_call_site="0x7f3c",
                initialization_import_symbol=init_symbol,
                candidate_call_arguments={str(i):compact_trace(pm,pr,pp,pf,MAIN,0x7f3c,i,2) for i in (0,1,2)}),
            buffer_layout=layout,service_record_setup=setup,service_cfg_frame_slices=frames,
            recognized_stack_changes_linear_range=S["sp_changes"](pr,DISCOVERY,0x84c4),
            service_loop_setup_windows=[relevant_loop_window(pr,0x8088,0x80f4),
                                        relevant_loop_window(pr,0x82c8,0x8328)],
            provider_record_arithmetic=provider,provider_header_zero_store_candidate=header,
            provider_header_base_before_writeback=count_base_before,
            provider_count_store_candidates=count_updates,
            provider_unresolved_indirect_branches=[row(x) for x in munresolved],
            service_unresolved_indirect_branches=[row(x) for x in unresolved],
            static_record_arithmetic_verified=True,actual_record_contents_proven=False,
            runtime_identity_proven=False,pathname_proven=False,first_modem_start_proven=False,
            smem_item134_order_proven=False,vendor_execution=False,phone_operations=0)
        print("STEP890_PINNED_ELFS=PASS")
        print("STEP890_RECORD_ARITHMETIC=PASS")
        print("STEP890_FRAME_SUMMARY="+json.dumps(frames,sort_keys=True))
        print("STEP890_LAYOUT_SUMMARY="+json.dumps(dict(layout=layout,initialization=init_symbol,
                 provider=[dict(site=x["call_site"],formula=x["formula"],
                      guard=x["count_guard_limit"],operands=x["multiply_add"]) for x in provider]),sort_keys=True))
        print("STEP890_RESULT_JSON="+json.dumps(result,sort_keys=True))
        print("STEP890_MODEM_FIRST_START_PROVEN=false")
        print("STEP890_PHONE_OPERATIONS=0")

if __name__=="__main__":
    main()
