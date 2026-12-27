#!/usr/bin/env python3
"""Step 874: static pm-service object-field alias and construction candidates.

Inspect only pinned public AArch64 ELF instructions. Locate all immediate
LDR/STR +16 pointer fields, candidate assignments to x20, and pointer-sized
stores which could initialize the open-path field. No claim that a matching
store aliases the object later held in x20; no vendor code execution, no
Android device, no SMEM operations.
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
PIN="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
SOURCE="proprietary/vendor/bin/pm-service"
SHA="2bef07a3ab80a58b55156c9d6b419f62a92defc8"
SIZE=58560
PATH_LOAD=0xab14
OPEN=0xab1c
PREVIOUS_DIRECT_READS=(0x7058,0xa7e8,0xaad0,0xab14)

def sh(*args):
    return subprocess.run(args,check=True,text=True,capture_output=True,timeout=30).stdout

def elf_text(path):
    pat=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in sh("readelf","-W","-S",str(path)).splitlines():
        m=pat.match(line)
        if m and m.group(1)==".text":
            return {"va":int(m.group(3),16),"off":int(m.group(4),16),"size":int(m.group(5),16)}
    raise AssertionError("missing .text")

def decode(word):
    # Unsigned immediate LDR/STR W/X (not all memory instruction encodings).
    top=word&0xffc00000
    t={"f940":0xf9400000,"f900":0xf9000000,"b940":0xb9400000,"b900":0xb9000000}
    if top in t.values():
        x=top in (t["f940"],t["f900"])
        return {"kind":"LDR" if top in (t["f940"],t["b940"]) else "STR",
                "width":8 if x else 4,"reg":word&31,"base":(word>>5)&31,
                "offset":((word>>10)&4095)*(8 if x else 4)}
    if (word&0xffe0ffe0)==0xaa0003e0:
        return {"kind":"MOV_X","dest":word&31,"source":(word>>16)&31}
    if (word&0xff000000)==0x91000000 and ((word>>22)&3)<=1:
        return {"kind":"ADD","dest":word&31,"base":(word>>5)&31,
                "offset":((word>>10)&4095)<<(12 if (word>>22)&3 else 0)}
    if (word&0xff000000)==0xd1000000 and ((word>>22)&3)<=1:
        return {"kind":"SUB","dest":word&31,"base":(word>>5)&31,
                "offset":((word>>10)&4095)<<(12 if (word>>22)&3 else 0)}
    if (word&0x9f000000)==0x90000000:
        return {"kind":"ADRP","dest":word&31}
    if (word&0xfc000000)==0x94000000:
        return {"kind":"BL"}
    if (word&0x7c000000)==0x14000000:
        return {"kind":"B"}
    return {"kind":"other"}

def main():
    req=Request(f"https://raw.githubusercontent.com/{REPO}/{PIN}/{SOURCE}",
                headers={"User-Agent":"Armada-OS-874-static-only"})
    with urlopen(req,timeout=60) as r:
        payload=r.read(1_000_000)
    oid=hashlib.sha1(b"blob "+str(len(payload)).encode()+b"\0"+payload).hexdigest()
    assert len(payload)==SIZE and oid==SHA,"Unexpected pinned Git blob"
    assert payload[:6]==b"\x7fELF\x02\x01"
    with tempfile.TemporaryDirectory(prefix="armada-step874-") as td:
        file=Path(td)/"pm-service"
        file.write_bytes(payload)
        assert re.search(r"Machine:\s+AArch64\b",sh("readelf","-h",str(file)))
        sec=elf_text(file)
        def read(pc):
            assert pc%4==0 and sec["va"]<=pc<sec["va"]+sec["size"]
            return struct.unpack_from("<I",payload,sec["off"]+pc-sec["va"])[0]
        assert read(PATH_LOAD)==0xf9400a80
        assert (read(OPEN)&0xfc000000)==0x94000000
        all_pointer_field_reads=[]
        all_pointer_field_writes=[]
        x20_assignment_candidates=[]
        x20_plus16_reads=[]
        near_open=[]
        for pc in range(sec["va"],sec["va"]+sec["size"]-3,4):
            word=read(pc); d=decode(word)
            event={"pc":hex(pc),"word":hex(word),**d}
            if d["kind"] in ("LDR","STR") and d["width"]==8 and d["offset"]==16:
                if d["kind"]=="LDR":all_pointer_field_reads.append(event)
                else:all_pointer_field_writes.append(event)
                if d["kind"]=="LDR" and d["base"]==20:x20_plus16_reads.append(pc)
            if d["kind"] in ("MOV_X","ADD","SUB","ADRP","LDR") and d.get("dest",d.get("reg"))==20:
                x20_assignment_candidates.append(event)
            if 0xaae0<=pc<=0xab30:
                near_open.append(event)
        assert tuple(x20_plus16_reads)==PREVIOUS_DIRECT_READS, "Prior x20+16 read inventory changed"
        assert not any(x["base"]==20 for x in all_pointer_field_writes), "New direct store through x20 requires review"
        print("STEP874_GIT_BLOB=PASS")
        print("STEP874_X20_PLUS16_READS="+json.dumps([hex(x) for x in x20_plus16_reads]))
        print("STEP874_ALL_POINTER_PLUS16_STORES="+json.dumps(all_pointer_field_writes,sort_keys=True))
        print("STEP874_X20_ASSIGNMENT_CANDIDATES="+json.dumps(x20_assignment_candidates,sort_keys=True))
        print("STEP874_OPEN_NEIGHBORHOOD="+json.dumps(near_open,sort_keys=True))
        print("STEP874_POINTER_PLUS16_STORE_COUNT="+str(len(all_pointer_field_writes)))
        print("STEP874_X20_SETTER_CANDIDATE_COUNT="+str(len(x20_assignment_candidates)))
        print("STEP874_ALIAS_RESOLUTION_PROVEN=false")
        print("STEP874_MODEM_PATH_PROVEN=false")
        print("STEP874_DEVICE_OPERATIONS=0")
        print("STEP874_RESULT_JSON="+json.dumps({"blob":oid,
            "all_pointer_field_reads":all_pointer_field_reads,
            "candidate_pointer_field_stores":all_pointer_field_writes,
            "candidate_x20_assignments":x20_assignment_candidates,
            "open_neighborhood":near_open,"direct_x20_plus16_reads":[hex(x) for x in x20_plus16_reads],
            "complete_instruction_decoder":False,"alias_proven":False,
            "pm_service_first_modem_open_proven":False,"smem_item134_readiness_proven":False,
            "vendor_code_executed":False,"phone_operations":0},sort_keys=True))
if __name__=="__main__":
    main()
