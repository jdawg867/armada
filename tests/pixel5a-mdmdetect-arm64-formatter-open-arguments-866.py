#!/usr/bin/env python3
"""Step 866: read-only pinned AArch64 formatter-to-open argument audit.

Verify the exact public ELF Git blob, the two known BL call sites, and
decode local AArch64 argument setup without executing vendor code.
This is a bounded instruction audit, not a full control-flow proof.
"""
import hashlib
import json
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

REPO="TheMuppets/proprietary_vendor_google_barbet"
COMMIT="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
SOURCE="proprietary/vendor/lib64/libmdmdetect.so"
SHA="177f26d5f27dfdc214056e9b26809657dbef7286"
SIZE=19456
CASES=[("formatter",0x2188,0x3490),("open",0x21e0,0x34b0)]
REGIONS=[("formatter_setup",0x2140,0x2190),("open_setup",0x21a8,0x21e8),("post_open",0x21e0,0x2250)]

def run(*argv):
    return subprocess.run(argv,capture_output=True,text=True,timeout=30,check=True).stdout

def section(path):
    pattern=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in run("readelf","-W","-S",str(path)).splitlines():
        m=pattern.match(line)
        if m and m.group(1)==".text":
            return {"address":int(m.group(3),16),"offset":int(m.group(4),16),"size":int(m.group(5),16)}
    raise AssertionError("Missing .text")

def signextend(n,width):
    return n-(1<<width) if n & (1<<(width-1)) else n

def decode(ins,pc):
    # Important subset only. Unknown instructions are emitted as raw words.
    if (ins & 0xfc000000)==0x94000000:
        return f"bl {hex(pc+(signextend(ins&0x3ffffff,26)<<2))}"
    if (ins & 0xff000000)==0x91000000:
        shift=(ins>>22)&3
        if shift<=1:
            rd=ins&31; rn=(ins>>5)&31
            imm=((ins>>10)&4095) << (12 if shift else 0)
            return f"add {'sp' if rd==31 else 'x'+str(rd)}, {'sp' if rn==31 else 'x'+str(rn)}, #{imm}"
    if (ins & 0xff000000)==0xd1000000:
        shift=(ins>>22)&3
        if shift<=1:
            rd=ins&31; rn=(ins>>5)&31
            imm=((ins>>10)&4095) << (12 if shift else 0)
            return f"sub {'sp' if rd==31 else 'x'+str(rd)}, {'sp' if rn==31 else 'x'+str(rn)}, #{imm}"
    if (ins & 0xffe0ffe0)==0xaa0003e0:
        return f"mov x{ins&31}, x{(ins>>16)&31}"
    if (ins & 0xffe0ffe0)==0x2a0003e0:
        return f"mov w{ins&31}, w{(ins>>16)&31}"
    if (ins & 0x7f800000)==0x52800000:
        return f"movz w{ins&31}, #{(ins>>5)&65535} (shift={((ins>>21)&3)*16})"
    if (ins & 0xff800000)==0xd2800000:
        return f"movz x{ins&31}, #{(ins>>5)&65535} (shift={((ins>>21)&3)*16})"
    if (ins & 0x9f000000)==0x90000000:
        return f"adrp x{ins&31}, page_imm"
    return None

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{SOURCE}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-866-static-only"}),timeout=60) as resp:
        payload=resp.read(1_000_000)
    oid=hashlib.sha1(b"blob "+str(len(payload)).encode()+b"\0"+payload).hexdigest()
    assert len(payload)==SIZE and oid==SHA,"Pinned public binary changed"
    assert payload[:6]==b"\x7fELF\x02\x01","Unexpected ELF class/endian"
    with tempfile.TemporaryDirectory(prefix="armada-866-") as tmp:
        filename=Path(tmp)/"libmdmdetect.so"
        filename.write_bytes(payload)
        assert re.search(r"Machine:\s+AArch64\b",run("readelf","-h",str(filename)))
        txt=section(filename)
        def word(pc):
            assert pc%4==0 and txt["address"]<=pc<txt["address"]+txt["size"]
            return struct.unpack_from("<I",payload,txt["offset"]+pc-txt["address"])[0]
        calls=[]
        for name,site,target in CASES:
            ins=word(site)
            assert (ins&0xfc000000)==0x94000000
            destination=site+(signextend(ins&0x3ffffff,26)<<2)
            assert destination==target,f"{name} branch target changed"
            calls.append({"kind":name,"pc":hex(site),"target":hex(target),"word":hex(ins)})
        regions=[]
        for name,start,stop in REGIONS:
            items=[]
            for pc in range(start,stop,4):
                ins=word(pc)
                items.append({"pc":hex(pc),"word":hex(ins),"subset_decode":decode(ins,pc)})
            regions.append({"name":name,"instructions":items})
            print("STEP866_REGION_"+name.upper()+"="+json.dumps(items,sort_keys=True))
        print("STEP866_GIT_BLOB=PASS")
        print("STEP866_VERIFIED_CALLS="+json.dumps(calls,sort_keys=True))
        print("STEP866_ABI_ARGUMENTS=__vsnprintf_chk uses x0 destination and x4 format; __open_2 uses x0 pathname")
        print("STEP866_EXACT_PATH_TO_OPEN_DATAFLOW_PROVEN=false")
        print("STEP866_RUNTIME_OPEN_PROVEN=false")
        print("STEP866_PHONE_OPERATIONS=0")
        print("STEP866_RESULT_JSON="+json.dumps({"step":866,"verified_blob":oid,"verified_calls":calls,
             "regions":regions,"subset_decoder_only":True,
             "full_register_dataflow_proven":False,"exact_path_to_open_proven":False,
             "vendor_binary_executed":False,"phone_operations":0},sort_keys=True))

if __name__=="__main__":
    main()
