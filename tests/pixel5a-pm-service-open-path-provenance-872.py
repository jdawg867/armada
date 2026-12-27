#!/usr/bin/env python3
"""Step 872: pinned pm-service ARM64 pathname provenance audit.

Verifies public pm-service Git blob and imported call targets; inventories
instructions, direct branches, and adjacent PC-relative string references
around get_system_info (0x7f44) and __open_2 (0xab1c). Read-only static
evidence only. No complete register/dataflow proof and no phone operations.
"""
import hashlib
import json
import re
import struct
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

REPO="TheMuppets/proprietary_vendor_google_barbet"
COMMIT="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
SOURCE="proprietary/vendor/bin/pm-service"
BLOB="2bef07a3ab80a58b55156c9d6b419f62a92defc8"
SIZE=58560
CALLS={"get_system_info":{"pc":0x7f44,"plt":0xb700},
       "__open_2":{"pc":0xab1c,"plt":0xb8c0}}
REGIONS={"get_system_info_window":(0x7ec0,0x7fa0),
         "open_path_window":(0xaa70,0xab78)}

def run(*argv):
    return subprocess.run(argv,check=True,capture_output=True,text=True,timeout=30).stdout

def section_data(filename):
    result={}
    pat=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in run("readelf","-W","-S",str(filename)).splitlines():
        m=pat.match(line)
        if m:
            name,kind,va,offset,size=m.groups()
            result[name]={"type":kind,"va":int(va,16),"offset":int(offset,16),"size":int(size,16)}
    return result

def function_symbols(filename):
    out=[]
    for line in run("readelf","-W","-s",str(filename)).splitlines():
        cols=line.split()
        if len(cols)<8 or cols[3]!="FUNC" or cols[6]=="UND":
            continue
        try:
            va=int(cols[1],16)
            length=int(cols[2])
        except ValueError:continue
        if length:
            item={"name":cols[7],"start":va,"end":va+length}
            if item not in out:out.append(item)
    return out

def plt_relocations(filename,plt):
    names=[]; active=False
    for line in run("readelf","-W","-r",str(filename)).splitlines():
        m=re.match(r"Relocation section '([^']+)'",line)
        if m:
            active=m.group(1)==".rela.plt"
            continue
        if active and "R_AARCH64_JUMP_SLOT" in line:
            fields=line.split()
            idx=fields.index("R_AARCH64_JUMP_SLOT")
            assert len(fields)>idx+2
            names.append(fields[idx+2])
    assert plt["size"]==32+16*len(names), "Unexpected PLT stub layout"
    return {plt["va"]+32+i*16:name for i,name in enumerate(names)}

def sext(n,bits):
    return n-(1<<bits) if n&(1<<(bits-1)) else n

def decode(ins,pc):
    if (ins&0xfc000000)==0x94000000:
        return {"kind":"BL","target":hex(pc+(sext(ins&0x3ffffff,26)<<2))}
    if (ins&0x7c000000)==0x14000000:
        return {"kind":"B","target":hex(pc+(sext(ins&0x3ffffff,26)<<2))}
    if (ins&0xff000010)==0x54000000:
        return {"kind":"B.cond","target":hex(pc+(sext((ins>>5)&0x7ffff,19)<<2))}
    if (ins&0x9f000000)==0x90000000:
        imm=((ins>>5)&0x7ffff)<<2 | ((ins>>29)&3)
        page=(pc&~4095)+(sext(imm,21)<<12)
        return {"kind":"ADRP","dest":ins&31,"page":hex(page)}
    if (ins&0xff000000)==0x91000000 and ((ins>>22)&3)<=1:
        return {"kind":"ADD","dest":ins&31,"base":(ins>>5)&31,
                "imm":((ins>>10)&4095)<<(12 if (ins>>22)&3 else 0)}
    if (ins&0xffe0ffe0)==0xaa0003e0:
        return {"kind":"MOV_X","dest":ins&31,"src":(ins>>16)&31}
    if (ins&0xffe0ffe0)==0x2a0003e0:
        return {"kind":"MOV_W","dest":ins&31,"src":(ins>>16)&31}
    if (ins&0xff800000)==0xd2800000:
        return {"kind":"MOVZ_X","dest":ins&31,"imm":(ins>>5)&65535,
                "shift":((ins>>21)&3)*16}
    if (ins&0x7f800000)==0x52800000:
        return {"kind":"MOVZ_W","dest":ins&31,"imm":(ins>>5)&65535,
                "shift":((ins>>21)&3)*16}
    return {"kind":"unclassified"}

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{SOURCE}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-static-Step872"}),timeout=60) as resp:
        payload=resp.read(1_000_000)
    blob=hashlib.sha1(b"blob "+str(len(payload)).encode()+b"\0"+payload).hexdigest()
    assert blob==BLOB and len(payload)==SIZE,"Git object mismatch"
    assert payload[:6]==b"\x7fELF\x02\x01","Unexpected ELF format"
    with tempfile.TemporaryDirectory(prefix="armada-872-") as td:
        local=Path(td)/"pm-service"
        local.write_bytes(payload)
        assert re.search(r"Machine:\s+AArch64\b",run("readelf","-h",str(local)))
        secs=section_data(local)
        functions=function_symbols(local)
        plt=plt_relocations(local,secs[".plt"])
        txt=secs[".text"]
        def get(pc):
            assert pc%4==0 and txt["va"]<=pc<txt["va"]+txt["size"]
            return struct.unpack_from("<I",payload,txt["offset"]+pc-txt["va"])[0]
        for name,record in CALLS.items():
            ins=get(record["pc"])
            assert (ins&0xfc000000)==0x94000000
            target=record["pc"]+(sext(ins&0x3ffffff,26)<<2)
            assert target==record["plt"], f"{name} target changed"
            assert plt[target].split("@")[0]==name, f"{name} PLT name changed"
        outputs={}
        for label,(start,end) in REGIONS.items():
            rows=[]
            for pc in range(start,end,4):
                ins=get(pc)
                item={"pc":hex(pc),"word":hex(ins),**decode(ins,pc)}
                if item["kind"]=="BL":
                    item["plt_import"]=plt.get(int(item["target"],16))
                rows.append(item)
            adjacent=[]
            for a,b in zip(rows,rows[1:]):
                if a["kind"]=="ADRP" and b["kind"]=="ADD" and a["dest"]==b["base"]==b["dest"]:
                    va=int(a["page"],16)+b["imm"]
                    string=None
                    for s in secs.values():
                        if s["va"]<=va<s["va"]+s["size"] and s["type"]=="PROGBITS":
                            index=s["offset"]+va-s["va"]
                            raw=payload[index:index+100].split(b"\0")[0]
                            if raw and all(32<=v<127 for v in raw):
                                string=raw.decode("ascii")
                            break
                    adjacent.append({"adrp":a["pc"],"add":b["pc"],"register":a["dest"],
                                     "address":hex(va),"printable_literal":string})
            pc=CALLS["get_system_info" if "get_system_info" in label else "__open_2"]["pc"]
            owner=[{"name":f["name"],"start":hex(f["start"]),"end":hex(f["end"])}
                   for f in functions if f["start"]<=pc<f["end"]]
            outputs[label]={"region":[hex(start),hex(end)],"call_site":hex(pc),
                            "named_owners":owner,"adjacent_pcrel_literals":adjacent,
                            "instructions":rows}
            print("STEP872_REGION="+json.dumps({"name":label,**outputs[label]},sort_keys=True))
        print("STEP872_GIT_BLOB=PASS")
        print("STEP872_VERIFIED_IMPORTS="+json.dumps({
            k:{"call":hex(v["pc"]),"plt_target":hex(v["plt"]),"symbol":plt[v["plt"]]}
            for k,v in CALLS.items()},sort_keys=True))
        print("STEP872_PATH_TO_OPEN_PROVEN=false")
        print("STEP872_RUNTIME_MODEM_START_PROVEN=false")
        print("STEP872_PHONE_OPERATIONS=0")
        print("STEP872_RESULT_JSON="+json.dumps({"script_step":872,
              "pinned_blob_verified":True,"call_target_verification":True,
              "windows":outputs,"complete_register_dataflow_proven":False,
              "get_system_info_to_open_path_proven":False,
              "phone_operations":0,"vendor_code_executed":False},sort_keys=True))
if __name__=="__main__":
    main()
