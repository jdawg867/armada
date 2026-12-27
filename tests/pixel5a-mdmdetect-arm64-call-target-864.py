#!/usr/bin/env python3
"""Step 864: verify static BL 0x2188 -> 0x3490 and resolve ELF JUMP_SLOT.

Pinned public AArch64 vendor ELF bytes only. This script neither loads nor
executes proprietary code, and makes no phone/SMEM/firmware operations.
"""
import hashlib
import json
import re
import struct
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request,urlopen

REPO="TheMuppets/proprietary_vendor_google_barbet"
COMMIT="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
SOURCE="proprietary/vendor/lib64/libmdmdetect.so"
BLOB="177f26d5f27dfdc214056e9b26809657dbef7286"
SIZE=19456
CALL_PC=0x2188
CALL_TARGET=0x3490

def readelf(path,*args):
    return subprocess.run(["readelf","-W",*args,str(path)],text=True,
                          capture_output=True,check=True,timeout=30).stdout

def elf_sections(path):
    regex=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    out={}
    for line in readelf(path,"-S").splitlines():
        m=regex.match(line)
        if m:
            name,kind,address,offset,size=m.groups()
            out[name]={"kind":kind,"address":int(address,16),
                       "offset":int(offset,16),"size":int(size,16)}
    return out

def jump_slots(path):
    relocs=[]
    within=False
    for line in readelf(path,"-r").splitlines():
        m=re.match(r"Relocation section '([^']+)'",line)
        if m:
            within=m.group(1)==".rela.plt"
            continue
        if within and "R_AARCH64_JUMP_SLOT" in line:
            fields=line.split()
            idx=fields.index("R_AARCH64_JUMP_SLOT")
            if idx+2>=len(fields):
                raise AssertionError("JUMP_SLOT parse failed")
            relocs.append(fields[idx+2])
    return relocs

def sext(n,bits):
    return n-(1<<bits) if n & (1<<(bits-1)) else n

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{SOURCE}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-static-Step864"}),timeout=60) as r:
        data=r.read(1_000_000)
    oid=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    assert len(data)==SIZE and oid==BLOB, "Pinned blob mismatch"
    assert data[:6]==b"\x7fELF\x02\x01", "Not AArch64-compatible ELF64"
    with tempfile.TemporaryDirectory(prefix="armada-864-") as tmp:
        path=Path(tmp)/"libmdmdetect.so"
        path.write_bytes(data)
        hdr=readelf(path,"-h")
        assert re.search(r"Machine:\s+AArch64\b",hdr), "Unexpected machine"
        sec=elf_sections(path)
        text=sec[".text"]
        plt=sec[".plt"]
        assert text["address"]<=CALL_PC<text["address"]+text["size"]
        byte_offset=text["offset"]+CALL_PC-text["address"]
        instruction=struct.unpack_from("<I",data,byte_offset)[0]
        assert (instruction & 0xfc000000)==0x94000000, "BL opcode missing"
        decoded=CALL_PC+(sext(instruction & 0x3ffffff,26)<<2)
        assert decoded==CALL_TARGET, "Actual BL destination mismatched"
        imports=jump_slots(path)
        assert len(imports)>0 and plt["size"]==32+16*len(imports), "Unexpected AArch64 PLT layout"
        first=plt["address"]+32
        assert first<=CALL_TARGET<first+16*len(imports), "0x3490 not an ordinary PLT entry"
        assert (CALL_TARGET-first)%16==0, "0x3490 not aligned to PLT entry"
        slot=(CALL_TARGET-first)//16
        name=imports[slot]
        print("STEP864_GIT_BLOB=PASS")
        print("STEP864_CALL_OPCODE="+hex(instruction))
        print("STEP864_BL_FROM="+hex(CALL_PC))
        print("STEP864_BL_TO="+hex(decoded))
        print("STEP864_RESOLVED_IMPORT="+name)
        print("STEP864_JUMP_SLOT_INDEX="+str(slot))
        print("STEP864_RUNTIME_OPEN_PROVEN=false")
        print("STEP864_PHONE_OPERATIONS=0")
        print("STEP864_RESULT_JSON="+json.dumps({
            "source":SOURCE,"git_blob":oid,"call_pc":hex(CALL_PC),
            "instruction":hex(instruction),"branch_target":hex(decoded),
            "target_kind":"plt_jump_slot","import":name,"slot_index":slot,
            "proprietary_executed":False,"runtime_open_proven":False,
            "first_modem_start_proven":False,"smem_item134_ready_proven":False,
            "phone_operations":0},sort_keys=True))
if __name__=="__main__":
    main()
