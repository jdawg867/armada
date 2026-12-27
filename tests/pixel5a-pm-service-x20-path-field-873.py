#!/usr/bin/env python3
"""Step 873 — pinned pm-service x20 +16 pointer provenance inventory.

Read-only AArch64 instruction inventory of registers and object fields near
pm-service's static __open_2 call. Pinned blob identity, machine, PLT branch,
and exact LDR x0,[x20,#16] are mandatory invariants. Candidate x20 setters
and stores are inventoried, NOT assumed control-flow predecessors. No vendor
ELF execution or Android hardware access.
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
REV="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
FILE="proprietary/vendor/bin/pm-service"
BLOB="2bef07a3ab80a58b55156c9d6b419f62a92defc8"
SIZE=58560
OPEN_SITE=0xab1c
PATH_LOAD=0xab14
SYSINFO_SITE=0x7f44
LOWER=0xa700
UPPER=0xab34

def run(*argv):
    return subprocess.run(argv,capture_output=True,text=True,
                          check=True,timeout=30).stdout

def text_section(file):
    rx=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in run("readelf","-W","-S",str(file)).splitlines():
        m=rx.match(line)
        if m and m.group(1)==".text":
            return {"va":int(m.group(3),16),"file_offset":int(m.group(4),16),"size":int(m.group(5),16)}
    raise AssertionError("No .text section")

def sx(n,bits):
    return n-(1<<bits) if n & (1<<(bits-1)) else n

def decode(word,pc):
    if (word&0xfc000000)==0x94000000:
        return {"op":"BL","target":hex(pc+(sx(word&0x3ffffff,26)<<2))}
    if (word&0x7c000000)==0x14000000:
        return {"op":"B","target":hex(pc+(sx(word&0x3ffffff,26)<<2))}
    if (word&0xff000010)==0x54000000:
        return {"op":"B.cond","target":hex(pc+(sx((word>>5)&0x7ffff,19)<<2))}
    if (word&0xff000000)==0x91000000 and ((word>>22)&3)<=1:
        return {"op":"ADD","dest":word&31,"base":(word>>5)&31,
                "imm":((word>>10)&4095) << (12 if (word>>22)&3 else 0)}
    if (word&0xffe0ffe0)==0xaa0003e0:
        return {"op":"MOV_X","dest":word&31,"src":(word>>16)&31}
    if (word&0xffe0ffe0)==0x2a0003e0:
        return {"op":"MOV_W","dest":word&31,"src":(word>>16)&31}
    if (word&0xffc00000) in (0xf9400000,0xf9000000,0xb9400000,0xb9000000):
        top=word&0xffc00000
        size=8 if top in (0xf9400000,0xf9000000) else 4
        return {"op":"LDR" if top in (0xf9400000,0xb9400000) else "STR",
                "width":size,"register":word&31,
                "base":(word>>5)&31,"offset":((word>>10)&4095)*size}
    if (word&0x9f000000)==0x90000000:
        return {"op":"ADRP","dest":word&31}
    return {"op":"other"}

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{REV}/{FILE}"
    req=Request(url,headers={"User-Agent":"Armada-OS-873-static-only"})
    with urlopen(req,timeout=60) as response: raw=response.read(1_000_000)
    blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    assert len(raw)==SIZE and blob==BLOB,"Pinned pm-service blob mismatch"
    assert raw[:6]==b"\x7fELF\x02\x01","Unexpected ELF format"
    with tempfile.TemporaryDirectory(prefix="armada-873-") as td:
        path=Path(td)/"pm-service"
        path.write_bytes(raw)
        assert re.search(r"Machine:\s+AArch64\b",run("readelf","-h",str(path)))
        sec=text_section(path)
        assert sec["va"]<=LOWER<UPPER<=sec["va"]+sec["size"]
        def word(pc):
            assert pc%4==0 and sec["va"]<=pc<sec["va"]+sec["size"]
            return struct.unpack_from("<I",raw,sec["file_offset"]+pc-sec["va"])[0]
        assert word(PATH_LOAD)==0xf9400a80
        assert decode(word(PATH_LOAD),PATH_LOAD)=={
            "op":"LDR","width":8,"register":0,"base":20,"offset":16}
        assert decode(word(OPEN_SITE),OPEN_SITE)=={"op":"BL","target":"0xb8c0"}
        assert decode(word(SYSINFO_SITE),SYSINFO_SITE)=={"op":"BL","target":"0xb700"}
        local=[]
        candidates=[]
        for pc in range(LOWER,UPPER,4):
            ins=word(pc); info=decode(ins,pc)
            item={"pc":hex(pc),"word":hex(ins),**info}
            local.append(item)
            if pc<OPEN_SITE and (
               info["op"] in ("MOV_X","ADD","LDR") and info.get("dest",info.get("register"))==20
               or info["op"] in ("LDR","STR") and info.get("base")==20
               or info["op"] in ("B","B.cond","BL") and pc>=OPEN_SITE-0xb0):
                candidates.append(item)
        global_field_access=[]
        for pc in range(sec["va"],sec["va"]+sec["size"]-3,4):
            info=decode(word(pc),pc)
            if info["op"] in ("LDR","STR") and info.get("base")==20 and info.get("offset")==16:
                global_field_access.append({"pc":hex(pc),**info})
        around_open=[x for x in local if 0xaaf0<=int(x["pc"],16)<=0xab2c]
        print("STEP873_GIT_BLOB=PASS")
        print("STEP873_OPEN_PATH_LOAD="+json.dumps({"site":hex(PATH_LOAD),
            "operation":"ldr x0,[x20,#16]","instruction":hex(word(PATH_LOAD))},sort_keys=True))
        print("STEP873_OPEN_NEIGHBORHOOD="+json.dumps(around_open,sort_keys=True))
        print("STEP873_X20_AND_BRANCH_CANDIDATES="+json.dumps(candidates,sort_keys=True))
        print("STEP873_ALL_X20_PLUS16_DIRECT_ACCESS="+json.dumps(global_field_access,sort_keys=True))
        print("STEP873_SYSINFO_CALL="+hex(SYSINFO_SITE))
        print("STEP873_OPEN_CALL="+hex(OPEN_SITE))
        print("STEP873_PATH_ORIGIN_PROVEN=false")
        print("STEP873_RUNTIME_FIRST_MODEM_START_PROVEN=false")
        print("STEP873_PHONE_OPERATIONS=0")
        print("STEP873_RESULT_JSON="+json.dumps({"blob":blob,"window":[hex(LOWER),hex(UPPER)],
             "path_load":{"site":hex(PATH_LOAD),"base_register":"x20",
                          "field_offset_bytes":16,"output_register":"x0"},
             "open_site":hex(OPEN_SITE),"get_system_info_site":hex(SYSINFO_SITE),
             "candidate_instruction_count":len(candidates),
             "candidate_instructions":candidates,
             "direct_x20_plus16_accesses":global_field_access,
             "control_flow_exhaustive":False,"indirect_calls_traced":False,
             "get_system_info_result_to_open_path_proven":False,
             "modem_path_open_proven":False,"vendor_executed":False,"device_ops":0},
             sort_keys=True))

if __name__=="__main__":
    main()
