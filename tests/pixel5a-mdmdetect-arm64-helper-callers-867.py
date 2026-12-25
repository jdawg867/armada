#!/usr/bin/env python3
"""Step 867 — pinned public ARM64 helper-caller and x0 argument inventory.

Find direct BL calls to the helper-like entry 0x21b0 (which contains
__open_2 at 0x21e0) and to formatter-like entry 0x2108.
For each direct caller, record bounded preceding instructions and the
containing ELF symbol, if known. Branches through registers, indirect
dispatch, pointer aliases, stack memory and control flow are NOT fully
resolved. Nothing on an Android device is accessed or executed.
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
FILE="proprietary/vendor/lib64/libmdmdetect.so"
SHA="177f26d5f27dfdc214056e9b26809657dbef7286"
SIZE=19456
TARGETS=(0x2108,0x21b0)
EXPECTED_FORMATTER_CALLS=(0x2a48,0x2bac,0x2be8,0x2c4c)

def shell(*args):
    return subprocess.run(args,text=True,capture_output=True,check=True,timeout=30).stdout

def parse_sections(f):
    pat=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    result={}
    for line in shell("readelf","-W","-S",str(f)).splitlines():
        m=pat.match(line)
        if m:
            name,kind,addr,offset,size=m.groups()
            result[name]={"kind":kind,"address":int(addr,16),"offset":int(offset,16),"size":int(size,16)}
    return result

def parse_functions(f):
    result=[]
    for line in shell("readelf","-W","-s",str(f)).splitlines():
        cols=line.split()
        if len(cols)<8 or cols[3]!="FUNC" or cols[6]=="UND":
            continue
        try:
            start=int(cols[1],16)
            size=int(cols[2])
        except ValueError:
            continue
        if size:
            obj={"name":cols[7],"start":start,"end":start+size}
            if obj not in result:
                result.append(obj)
    return result

def sx(n,bits):
    return n-(1<<bits) if n & (1<<(bits-1)) else n

def describe(inst,pc):
    if (inst&0xfc000000)==0x94000000:
        return {"opcode":"BL","target":hex(pc+(sx(inst&0x3ffffff,26)<<2))}
    if (inst&0x7c000000)==0x14000000:
        return {"opcode":"B","target":hex(pc+(sx(inst&0x3ffffff,26)<<2))}
    if (inst&0xff000010)==0x54000000:
        return {"opcode":"B.cond","target":hex(pc+(sx((inst>>5)&0x7ffff,19)<<2))}
    if (inst&0xffe0ffe0)==0xaa0003e0:
        return {"opcode":"MOV","destination":"x"+str(inst&31),"source":"x"+str((inst>>16)&31)}
    if (inst&0xffe0ffe0)==0x2a0003e0:
        return {"opcode":"MOV","destination":"w"+str(inst&31),"source":"w"+str((inst>>16)&31)}
    if (inst&0xff000000)==0x91000000 and ((inst>>22)&3)<=1:
        sh=((inst>>22)&3)*12
        return {"opcode":"ADD","destination":"x"+str(inst&31),
                "source":"sp" if ((inst>>5)&31)==31 else "x"+str((inst>>5)&31),
                "immediate":((inst>>10)&4095)<<sh}
    if (inst&0x9f000000)==0x90000000:
        return {"opcode":"ADRP","destination":"x"+str(inst&31)}
    return {"opcode":"not_decoded"}

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{PIN}/{FILE}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-Step867-source-only"}),timeout=60) as response:
        blob=response.read(1_000_000)
    sha=hashlib.sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()
    assert len(blob)==SIZE and sha==SHA, "Pinned vendor blob mismatch"
    assert blob[:6]==b"\x7fELF\x02\x01", "Expected ELF64 little-endian"
    with tempfile.TemporaryDirectory(prefix="armada-867-") as tmp:
        f=Path(tmp)/"libmdmdetect.so"
        f.write_bytes(blob)
        assert re.search(r"Machine:\s+AArch64\b",shell("readelf","-h",str(f)))
        sections=parse_sections(f)
        text=sections[".text"]
        funcs=parse_functions(f)
        def inst(pc):
            assert pc%4==0 and text["address"]<=pc<text["address"]+text["size"]
            return struct.unpack_from("<I",blob,text["offset"]+pc-text["address"])[0]
        matches={hex(t):[] for t in TARGETS}
        for pc in range(text["address"],text["address"]+text["size"]-3,4):
            ins=inst(pc)
            if (ins&0xfc000000)!=0x94000000:
                continue
            dest=pc+(sx(ins&0x3ffffff,26)<<2)
            if dest not in TARGETS:
                continue
            containing=[{"name":z["name"],"start":hex(z["start"]),"end":hex(z["end"])}
                        for z in funcs if z["start"]<=pc<z["end"]]
            near=[]
            for address in range(max(text["address"],pc-0x30),pc+4,4):
                word=inst(address)
                near.append({"pc":hex(address),"word":hex(word),**describe(word,address)})
            matches[hex(dest)].append({"call_site":hex(pc),"containing_named_functions":containing,
                                        "preceding_instruction_window":near})
        got=tuple(sorted(int(x["call_site"],16) for x in matches["0x2108"]))
        missing=sorted(set(EXPECTED_FORMATTER_CALLS)-set(got))
        assert not missing, f"Previously verified caller(s) missing: {missing}"
        assert len(got)>=len(EXPECTED_FORMATTER_CALLS), "Unexpected decrease in caller evidence"
        print("STEP867_0X2108_DIRECT_CALL_SITES="+json.dumps([hex(v) for v in got]))
        assert (inst(0x21e0)&0xfc000000)==0x94000000, "Previously established open site changed"
        print("STEP867_GIT_BLOB=PASS")
        print("STEP867_DIRECT_CALLER_COUNTS="+json.dumps({k:len(v) for k,v in matches.items()},sort_keys=True))
        for target, entries in matches.items():
            for entry in entries:
                print("STEP867_CALLER="+json.dumps({"target":target,**entry},sort_keys=True))
        print("STEP867_DIRECT_CALLER_SCAN_COMPLETE=true")
        print("STEP867_X0_INTERPROCEDURAL_DATAFLOW_PROVEN=false")
        print("STEP867_SUBSYS_MODEM_PATH_TO_OPEN_PROVEN=false")
        print("STEP867_PHONE_OPERATIONS=0")
        print("STEP867_RESULT_JSON="+json.dumps({"step":867,"sha":sha,"matches":matches,
            "scanned_direct_BL_only":True,"indirect_calls_resolved":False,
            "full_x0_dataflow_proven":False,"modem_first_start_proven":False,
            "smem_item134_readiness_proven":False,"proprietary_executed":False},sort_keys=True))
if __name__=="__main__":
    main()
