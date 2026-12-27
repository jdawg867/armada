#!/usr/bin/env python3
"""Step 889: static pathname input and discovery-record correspondence.

Inspect pinned pm-service and libmdmdetect ELF bytes without executing them.
Bounded register-origin alternatives and record offsets are not exhaustive
dataflow, memory contents, runtime aliasing, or modem-start proof.
"""
import hashlib
import json
import runpy
import tempfile
from functools import lru_cache
from pathlib import Path
from urllib.request import Request,urlopen

R=runpy.run_path(str(Path(__file__).with_name(
    "pixel5a-peripheral-object-registration-888.py")))
Q,P=R["Q"],R["P"]
FETCH,extend,plt_map=R["FETCH"],R["extend"],R["plt_map"]
graph,reaching=R["graph"],R["reaching"]
row,expect,trace=R["row"],R["expect"],R["trace"]
CREATOR,MAIN=0x6ca8,0x7dbc
DISCOVERY,SET_NAME,SET_PATH=0x7f44,0x6f84,0x6f90
CALLERS=(0x8280,0x84c0)
MDM_REPO="TheMuppets/proprietary_vendor_google_barbet"
MDM_REV="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
MDM_PATH="proprietary/vendor/lib64/libmdmdetect.so"
MDM_SHA="177f26d5f27dfdc214056e9b26809657dbef7286"

def fetch_mdm(td):
    url=f"https://raw.githubusercontent.com/{MDM_REPO}/{MDM_REV}/{MDM_PATH}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-889-static"}),timeout=60) as r:
        raw=r.read(1000000)
    sha=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    assert sha==MDM_SHA and len(raw)==19456
    path=Path(td)/"mdmdetect"
    path.write_bytes(raw)
    return FETCH.__globals__["Elf"](raw,path),dict(path=MDM_PATH,blob_sha1=sha,bytes=len(raw))

def context(rows,lo,hi,pc,before=32,after=8):
    return [row(rows[q]) for q in range(max(lo,pc-before),min(hi,pc+after),4)]

def sp_changes(rows,lo,hi):
    return [row(rows[p]) for p in range(lo,hi,4) if
            ((rows[p]["op"] in ("ADD_IMM","SUB_IMM") and rows[p].get("dest")==31
             and rows[p].get("base")==31 and not rows[p].get("setflags")) or
            (rows[p].get("base")==31 and rows[p].get("mode") in ("pre-index","post-index")))]

def origin_engine(elf,rows,plt,lo,hi):
    rr,seen,preds,unknown=graph(rows,lo,hi)
    # Terms consist of a root description and a signed displacement.
    # Loop recurrences are deliberately retained as unresolved roots.
    @lru_cache(maxsize=None)
    def roots(reg,use,depth):
        if depth<0 or use not in seen:return ()
        t=reaching(reg,use,lo,rr,seen,preds,elf,plt)
        found=set()
        if t["entry_candidate"]:found.add((f"entry_x{reg}",0))
        for c in t["call_clobber_boundaries"]:
            found.add(("call_boundary_"+c["instruction"]["pc"]+"_x"+str(reg),0))
        for d in t["recognized_writers"]:
            pc=int(d["pc"],16);op=d["op"]
            if op=="MOV_X" and d.get("dest")==reg:
                if d["source"]==31:found.add(("zero",0))
                else:found.update(roots(d["source"],pc,depth-1))
            elif op in ("ADD_IMM","SUB_IMM") and d.get("dest")==reg and d.get("width")==64 and not d.get("setflags"):
                delta=d["imm"] * (-1 if op=="SUB_IMM" else 1)
                if d["base"]==31:
                    found.add(("sp_at_"+d["pc"],delta))
                else:
                    found.update((a,b+delta) for a,b in roots(d["base"],pc,depth-1))
                    if d["base"]==reg:
                        found.add(("self_recurrence_"+d["pc"],delta))
            elif op=="MOVE_WIDE" and d.get("opc")==2:
                found.add(("constant",d["imm"]<<d["shift"]))
            elif op.startswith("LDR"):
                found.add(("memory_load_"+d["pc"],0))
            else:
                found.add(("unresolved_writer_"+d["pc"],0))
        # Keep the sample bounded; this is not a proof of completeness.
        return tuple(sorted(found)[:100])
    def describe(reg,pc):
        return [dict(root=a,offset=b) for a,b in roots(reg,pc,7)]
    return rr,seen,preds,describe

def call_info(elf,rows,plt,fdes,owner,site,regs,depth=3):
    r=rows[site];assert r["op"]=="BL"
    rr,seen,preds,origin=origin_engine(elf,rows,plt,owner,fdes[owner])
    assert site in seen
    return dict(site=hex(site),target=r["target"],import_symbol=P["imported"](r,plt),
                argument_traces={str(i):trace(elf,rows,plt,fdes,owner,site,i,depth) for i in regs},
                affine_origin_candidates={str(i):origin(i,site) for i in regs},
                nearby_decoded=context(rows,owner,fdes[owner],site),
                register_model_exhaustive=False)

def strip_refs(refs):
    return [dict(address=r["address"],section=r["section"],destination_reg=r["destination_reg"],
                 string=r["string"],materialization_sites=[x["pc"] for x in r["words"]],
                 unknown_between=r["unknown_between"]) for r in refs if r["string"] is not None]

def main():
    prior=json.loads((Path(__file__).resolve().parents[1]/"validation"/
        "pixel5a-peripheral-object-registration-888.json").read_text())
    assert prior["step"]==888 and prior["checkpoint_ci_status"]=="PASS"
    assert prior["verified"]["first_modem_start_proven"] is False
    with tempfile.TemporaryDirectory(prefix="armada-889-") as td:
        pm,pm_pin=FETCH("pm_service",td)
        assert pm_pin==prior["source"]["pm_service"]
        rows={pc:extend(r) for pc,r in pm.rows.items()};plt=plt_map(pm)
        fdes={lo:hi for lo,hi in pm.fdes if lo in rows and hi-4 in rows}
        assert fdes[CREATOR]==0x7474 and fdes[MAIN]==0x8ca8
        for s,n in ((DISCOVERY,"get_system_info"),(SET_NAME,"_ZN7android7String85setToEPKc"),
                    (SET_PATH,"_ZN7android7String85setToEPKc"),(0xab1c,"__open_2")):
            assert P["imported"](rows[s],plt)==n
        for s in CALLERS:expect(rows,s,"BL",target=hex(CREATOR))
        rr,seen,preds,_=graph(rows,CREATOR,fdes[CREATOR])
        obj=R["alias_engine"](pm,rr,seen,preds,plt)
        assert 0 in obj(0,SET_NAME,6) and 16 in obj(0,SET_PATH,6)
        set_calls=[]
        for s,off in ((SET_NAME,0),(SET_PATH,16)):
            c=call_info(pm,rows,plt,fdes,CREATOR,s,(0,1),5)
            c["destination_object_offset_candidates"]=list(obj(0,s,6))
            c["expected_destination_offset"]=off
            set_calls.append(c)
        discovery=call_info(pm,rows,plt,fdes,MAIN,DISCOVERY,(0,1,2),3)
        calls=[call_info(pm,rows,plt,fdes,MAIN,s,(0,1,2,3),4) for s in CALLERS]
        # Address anchors and increments on the actual creator-argument
        # recurrence; keep all alternatives rather than choosing an index.
        record_setup={}
        for c in calls:
            terms=c["affine_origin_candidates"]["1"]
            record_setup[c["site"]]=dict(
                stack_roots=[t for t in terms if t["root"].startswith("sp_at_")],
                recurrence_roots=[t for t in terms if t["root"].startswith("self_recurrence_")],
                unresolved_roots=[t for t in terms if not t["root"].startswith(("sp_at_","self_recurrence_"))])
        # Verify the formerly known record increments; data/control
        # feasibility and record count remain unknown.
        stride=[expect(rows,pc,"ADD_IMM",base=23,dest=23,imm=900)
                for pc in (0x80e0,0x8314)]
        stack_inventory=sp_changes(rows,DISCOVERY,min(fdes[MAIN],CALLERS[-1]+4))
        open_edge=call_info(pm,rows,plt,fdes,0xa5c8,0xab1c,(0,1),2)
        expect(rows,0xab14,"LDR",base=20,offset=16,register=0,width=8)

        mdm,mdm_pin=fetch_mdm(td)
        mr={pc:extend(r) for pc,r in mdm.rows.items()};mp=plt_map(mdm)
        af={lo:hi for lo,hi in mdm.fdes if lo in mr and hi-4 in mr}
        bounds={"get_system_info":(0x2c68,0x2fa4),
                "get_esoc_details":(0x28e0,0x2a80),
                "get_subsystem_info":(0x2a80,0x2c68)}
        for name,(lo,hi) in bounds.items():
            assert any(s["name"]==name and s["shndx"] and s["value"]==lo and s["size"]==hi-lo
                       for s in mdm.symbols),name
            # Exact export range supports the bounded direct CFG even if FDE
            # is absent in the provider.
            af[lo]=hi
        provider_calls=[]
        lo,hi=bounds["get_system_info"]
        rr,seen,preds,_=graph(mr,lo,hi)
        relevant_names={"get_esoc_details","get_subsystem_info"}
        relevant_targets={bounds[n][0] for n in relevant_names}
        direct=[]
        for pc in sorted(seen):
            r=rr[pc]
            if r["op"]!="BL":continue
            name=P["imported"](r,mp);dst=int(r["target"],16)
            direct.append(dict(site=hex(pc),target=r["target"],import_symbol=name,
                local_symbols=mdm.names_at(dst)))
            if (name or "").split("@")[0] in relevant_names or dst in relevant_targets:
                provider_calls.append(call_info(mdm,mr,mp,af,lo,pc,(0,1,2,3),4))
        formatters=[]
        for name,site in (("get_esoc_details",0x2a48),("get_subsystem_info",0x2c4c)):
            lo,hi=bounds[name];expect(mr,site,"BL",target="0x2108")
            c=call_info(mdm,mr,mp,af,lo,site,(0,1,2,3),4)
            fr,_,_,_=graph(mr,lo,hi)
            c["string_materializations"]=strip_refs(P["address_refs"](mdm,fr,lo,hi))
            c["function"]=name
            c["plus68_address_setups"]=[row(mr[pc]) for pc in range(lo,hi,4)
                 if mr[pc]["op"]=="ADD_IMM" and mr[pc].get("base")==20 and mr[pc].get("imm")==68]
            assert c["plus68_address_setups"]
            formatters.append(c)
        result=dict(step=889,blob_verified=True,source=dict(pm_service=pm_pin,mdmdetect=mdm_pin),
            string8_setto_candidates=set_calls,service_discovery_call=discovery,
            creator_callers=calls,record_setup_candidates=record_setup,record_stride_anchors=stride,
            recognized_sp_changes_between_discovery_and_creators=stack_inventory,
            conditional_open_call=open_edge,provider_export_ranges={k:[hex(v[0]),hex(v[1])] for k,v in bounds.items()},
            provider_discovery_direct_calls=direct,provider_discovery_helper_candidates=provider_calls,
            provider_formatter_candidates=formatters,
            actual_record_contents_proven=False,target_string8_abi_proven=False,
            object_alias_proven=False,pathname_proven=False,actual_callback_proven=False,
            first_modem_start_proven=False,smem_item134_order_proven=False,
            vendor_execution=False,phone_operations=0)
        summary=dict(setto_origins=[dict(site=c["site"],destination=c["destination_object_offset_candidates"],
                                        input=c["affine_origin_candidates"]["1"]) for c in set_calls],
            discovery_output=discovery["affine_origin_candidates"]["0"],
            creator_record_setup=record_setup,
            provider_helper_sites=[dict(site=x["site"],symbol=x["import_symbol"],target=x["target"])
                                   for x in provider_calls],
            formatter_output_candidates=[dict(function=x["function"],site=x["site"],
                    arg0=x["affine_origin_candidates"]["0"]) for x in formatters])
        print("STEP889_PINNED_ELFS=PASS")
        print("STEP889_STRING8_DESTINATION_FIELDS=PASS")
        print("STEP889_RECORD_STRIDE_ANCHORS=PASS")
        print("STEP889_SUMMARY="+json.dumps(summary,sort_keys=True))
        print("STEP889_RESULT_JSON="+json.dumps(result,sort_keys=True))
        print("STEP889_MODEM_FIRST_START_PROVEN=false")
        print("STEP889_PHONE_OPERATIONS=0")

if __name__=="__main__":
    main()
