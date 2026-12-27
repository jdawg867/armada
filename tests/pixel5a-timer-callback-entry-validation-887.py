#!/usr/bin/env python3
"""Step 887: static timer-create layout, object-field provenance and entry split.

Pinned public ELF inspection only. Host C ABI assertions are a Linux LP64
comparator, not proof of the target's Bionic ABI. Register/CFG analysis is
bounded and cannot establish live timer invocation, object identity, device
pathname, modem startup or phone readiness.
"""
import json
import runpy
import subprocess
import tempfile
from collections import deque
from pathlib import Path

P = runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-service-connect-timer-notification-886.py")))
FETCH, extend, plt_map = P["FETCH"], P["extend"], P["plt_map"]
graph, reaching = P["reachable_graph"], P["reaching"]
CREATE, CREATOR, CALLBACK, STUB = 0x71c4, 0x6ca8, 0xb360, 0xa5bc
ACK, OPEN, OPEN_SITE = 0x6b88, 0xa5c8, 0xab1c
COND = {"B.cond", "CBZ_CBNZ", "TBZ_TBNZ"}

def host_abi():
    # Compile only; no platform or vendor executable is produced or invoked.
    c = r"""
#define _GNU_SOURCE
#include <stddef.h>
#include <signal.h>
#include <time.h>
_Static_assert(sizeof(void *) == 8, "LP64 pointer");
_Static_assert(sizeof(timer_t) == 8, "LP64 timer_t");
_Static_assert(SIGEV_THREAD == 2, "notify enumeration");
_Static_assert(offsetof(struct sigevent, sigev_value) == 0, "value");
_Static_assert(offsetof(struct sigevent, sigev_signo) == 8, "signo");
_Static_assert(offsetof(struct sigevent, sigev_notify) == 12, "notify");
_Static_assert(offsetof(struct sigevent, sigev_notify_function) == 16, "function");
_Static_assert(offsetof(struct sigevent, sigev_notify_attributes) == 24, "attributes");
_Static_assert(sizeof(struct sigevent) == 64, "size");
"""
    subprocess.run(["cc", "-std=c11", "-x", "c", "-fsyntax-only", "-"],
                   input=c, text=True, check=True)
    return dict(comparator="CI host Linux libc LP64 (compile-only)",
                pointer_bytes=8,timer_t_bytes=8,sigevent_bytes=64,
                sigev_thread=2,offsets=dict(value=0,signo=8,notify=12,function=16,attributes=24),
                target_bionic_abi_proven=False)

def row(r):
    # Publish decoded fields, not raw vendor instruction words.
    return {k:v for k,v in r.items() if k != "word"}

def expect(rows, pc, op, **kwargs):
    r = rows[pc]
    assert r["op"] == op, (hex(pc), r)
    assert all(r.get(k) == v for k,v in kwargs.items()), (hex(pc), kwargs, r)
    return row(r)

def trace(elf,rows,plt,fdes,lo,pc,reg,depth=1):
    rr,seen,preds,_ = graph(rows,lo,fdes[lo])
    assert pc in seen, (hex(lo),hex(pc))
    def rec(use,r,d,visited):
        key=(use,r)
        if key in visited:return dict(register=r,use=hex(use),cycle=True)
        a=reaching(r,use,lo,rr,seen,preds,elf,plt)
        out=dict(register=r,use=hex(use),writers=[row(x) for x in a["recognized_writers"]],
                 entry_candidate=a["entry_candidate"],
                 unclassified_count=len(a["unclassified_words"]),
                 call_clobber_sites=[x["instruction"]["pc"] for x in a["call_clobber_boundaries"]],
                 assumed_callee_saved_calls=[x["instruction"]["pc"] for x in a["assumed_callee_saved_calls"]],
                 exhaustive_dataflow_proven=False)
        if d:
            parents=[]
            for x in a["recognized_writers"]:
                deps=P["dependencies"](x)
                # A pre-index store updates its base from the previous base.
                if x["op"]=="STR_INDEXED" and x.get("mode")=="pre-index" and x.get("base")==r:
                    deps=[r]
                if deps:
                    parents.append(dict(writer=x["pc"],sources=[
                        rec(int(x["pc"],16),dep,d-1,visited|{key})
                        for dep in sorted(set(deps)) if dep!=31]))
            out["upstream_candidates"]=parents
        return out
    return rec(pc,reg,depth,set())

def path_to(rows,lo,hi,start,finish):
    rr,seen,preds,unresolved=graph(rows,lo,hi)
    assert start in seen and finish in seen
    succ={x:[] for x in seen}
    for q,pp in preds.items():
        for p in pp:succ[p].append(q)
    todo=deque([start]); prev={start:None}
    while todo:
        p=todo.popleft()
        if p==finish:break
        for q in sorted(succ[p]):
            if q not in prev:
                prev[q]=p;todo.append(q)
    if finish not in prev:return dict(reachable=False)
    path=[];p=finish
    while p is not None:path.append(p);p=prev[p]
    path.reverse()
    guards=[dict(site=hex(p),next=hex(q),target_taken=q==int(rr[p]["target"],16),kind=rr[p]["op"])
            for p,q in zip(path,path[1:]) if rr[p]["op"] in COND]
    return dict(reachable=True,start=hex(start),finish=hex(finish),instruction_count=len(path),
                conditional_edges=guards,
                direct_calls=[dict(site=hex(p),target=rr[p]["target"]) for p in path if rr[p]["op"]=="BL"],
                unresolved_indirect_branch_count=len(unresolved),runtime_feasibility_proven=False)

def main():
    prior=json.loads((Path(__file__).resolve().parents[1]/"validation"/
        "pixel5a-service-connect-timer-notification-886.json").read_text())
    assert prior["step"]==886 and prior["checkpoint_ci_status"]=="PASS"
    assert prior["verified"]["first_modem_start_proven"] is False
    abi=host_abi()
    with tempfile.TemporaryDirectory(prefix="armada-887-") as td:
        elf,source=FETCH("pm_service",td)
        assert source==prior["source"]["pm_service"]
        rows={pc:extend(r) for pc,r in elf.rows.items()}
        plt=plt_map(elf)
        fdes={lo:hi for lo,hi in elf.fdes if lo in rows and hi-4 in rows}
        for lo,hi in ((CREATOR,0x7474),(CALLBACK,0xb364),(STUB,OPEN),(OPEN,0xaba8),(ACK,0x6c18)):
            assert fdes[lo]==hi
        def imp(pc,name):
            assert rows[pc]["op"]=="BL" and P["imported"](rows[pc],plt)==name
            return dict(site=hex(pc),symbol=name)
        create=imp(CREATE,"timer_create")
        anchors=[
            expect(rows,0x7190,"ADRP",dest=9,page="0xb000"),
            expect(rows,0x7198,"MOVE_WIDE",dest=8,imm=2,opc=2,shift=0),
            expect(rows,0x719c,"ADD_IMM",base=9,dest=9,imm=0x360),
            expect(rows,0x71a0,"ADD_IMM",base=31,dest=1,imm=48),
            expect(rows,0x71a4,"MOV_X",dest=2,source=28),
            expect(rows,0x71b8,"STR",base=31,offset=60,register=8,width=4),
            expect(rows,0x71bc,"STR",base=31,offset=64,register=9,width=8),
            expect(rows,0x71c0,"STR",base=31,offset=48,register=20,width=8),
            expect(rows,0x6fa4,"STR_INDEXED",base=28,offset=176,mode="pre-index",register=31,width=8)]
        args={str(r):trace(elf,rows,plt,fdes,CREATOR,CREATE,r,2) for r in (0,1,2)}
        trace28=trace(elf,rows,plt,fdes,CREATOR,0x71a4,28,2)
        base28=trace(elf,rows,plt,fdes,CREATOR,0x6fa4,28,2)
        value20=trace(elf,rows,plt,fdes,CREATOR,0x71c0,20,2)
        assert any(x["pc"]=="0x6fa4" for x in trace28["writers"])
        # Record the nearest stack and vector instructions without interpreting
        # any unclassified SIMD write as a known zero-fill.
        stack_window=[row(rows[p]) for p in range(0x7190,CREATE,4)
                      if rows[p].get("base")==31 or rows[p]["op"]=="other"]
        timers=[]
        for owner,site,load in ((0x6808,0x69f4,0x69e4),
                               (OPEN,0xa70c,0xa6fc),
                               (0xaba8,0xabf4,0xabe4)):
            rr=rows[load]
            assert rr["op"]=="LDR" and rr["offset"]==176 and rr["width"]==8 and rr["register"]==0
            timers.append(dict(call=imp(site,"timer_settime"),load=row(rr),
                  base_trace=trace(elf,rows,plt,fdes,owner,load,rr["base"],2)))
        callback=[expect(rows,CALLBACK,"B",target=hex(STUB)),
                  expect(rows,STUB,"MOVE_WIDE",dest=2,imm=0,opc=0,shift=0),
                  expect(rows,0xa5c0,"MOV_X",dest=1,source=31),
                  expect(rows,0xa5c4,"B",target=hex(OPEN))]
        ack=[expect(rows,0x6b98,"MOV_X",dest=3,source=1),
             expect(rows,0x6c04,"MOV_X",dest=1,source=3),
             expect(rows,0x6c08,"BL",target=hex(OPEN))]
        ack_args={str(i):trace(elf,rows,plt,fdes,ACK,0x6c08,i,2) for i in (0,1,2)}
        entry=[expect(rows,0xa5f0,"MOV_X",dest=20,source=0),
               expect(rows,0xa5f8,"MOV_W",dest=22,source=2),
               expect(rows,0xa5fc,"MOV_X",dest=21,source=1),
               expect(rows,0xa608,"CBZ_CBNZ",target="0xa638"),
               expect(rows,0xa66c,"ADD_IMM",base=22,dest=31,imm=1,setflags=True,width=32),
               expect(rows,0xa670,"B.cond",target="0xa680",cond=0)]
        # Decoder does not expose CBZ register/type; inspect the local fields.
        w=int(rows[0xa608]["word"],16)
        assert (w&31)==21 and ((w>>24)&1)==0 and ((w>>31)&1)==1
        open_anchor=[expect(rows,0xab14,"LDR",base=20,offset=16,register=0,width=8),
                     expect(rows,0xab18,"MOV_W",dest=1,source=31)]
        open_call=imp(OPEN_SITE,"__open_2")
        paths=dict(callback_null_entry=path_to(rows,OPEN,fdes[OPEN],0xa638,OPEN_SITE),
                   ack_nonnull_entry_candidate=path_to(rows,OPEN,fdes[OPEN],0xa60c,OPEN_SITE))
        result=dict(step=887,blob_verified=True,source=source,host_abi=abi,
            timer_create=create,create_layout_anchors=anchors,
            candidate_structure_fields=dict(base_stack_offset=48,value_stack_offset=48,
              notify_stack_offset=60,function_stack_offset=64,notify_value=2,
              function_address=hex(CALLBACK),timer_output_register=28),
            create_arg_traces=args,output_pointer_base_update=trace28,
            before_output_pointer_update=base28,callback_value_origin=value20,
            stack_materialization_window=stack_window,
            timer_use_field_candidates=timers,callback_stub_edges=callback,
            callback_static_arguments=dict(x1=0,w2=4294967295,x0="preserved by stub"),
            acknowledgement_edges=ack,ack_argument_traces=ack_args,shared_entry_checks=entry,
            first_split=dict(site="0xa608",register="x21",condition="zero",taken_target="0xa638",
                             fallthrough="0xa60c"),
            conditional_open_site=open_call,open_argument_anchors=open_anchor,
            conditional_cfg_witnesses=paths,
            target_bionic_abi_proven=False,object_alias_proven=False,
            actual_timer_firing_proven=False,actual_acknowledgement_proven=False,
            open_success_proven=False,pathname_proven=False,first_modem_start_proven=False,
            smem_item134_order_proven=False,vendor_execution=False,phone_operations=0)
        print("STEP887_PINNED_ELF=PASS")
        print("STEP887_HOST_LP64_LAYOUT=PASS")
        print("STEP887_CALLBACK_ENTRY_SPLIT=PASS")
        print("STEP887_RESULT_JSON="+json.dumps(result,sort_keys=True))
        print("STEP887_MODEM_FIRST_START_PROVEN=false")
        print("STEP887_PHONE_OPERATIONS=0")

if __name__=="__main__":
    main()
