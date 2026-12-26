#!/usr/bin/env python3
"""Step 862 — source-only ELF PLT relocation resolution for libmdmdetect.

Verify the pinned Git blob; match Step 861 branch destinations to exact
ELF symbols or PLT stubs and JUMP_SLOT relocations. A resolved imported
function indicates a static call edge, not an observed device open.
"""
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request,urlopen

REPO="TheMuppets/proprietary_vendor_google_barbet"
PIN="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
PATH="proprietary/vendor/lib64/libmdmdetect.so"
SHA="177f26d5f27dfdc214056e9b26809657dbef7286"
SIZE=19456
TARGETS=sorted({0x2108,0x3390,0x3400,0x3410,0x34d0,0x34f0,0x3520})

def command(*args):
    return subprocess.run(args,capture_output=True,text=True,check=True,timeout=30).stdout

def section_table(path):
    output={}
    pattern=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in command("readelf","-W","-S",str(path)).splitlines():
        m=pattern.match(line)
        if m:
            name,kind,addr,offset,size=m.groups()
            output[name]={"type":kind,"addr":int(addr,16),"size":int(size,16)}
    return output

def relocation_symbols(path):
    names=[]
    in_plt=False
    for line in command("readelf","-W","-r",str(path)).splitlines():
        match=re.match(r"Relocation section '([^']+)'",line)
        if match:
            in_plt=match.group(1)==".rela.plt"
            continue
        if not in_plt or "R_AARCH64_JUMP_SLOT" not in line:
            continue
        cols=line.split()
        idx=cols.index("R_AARCH64_JUMP_SLOT")
        if idx+2 >= len(cols):
            raise AssertionError("Unable to parse JUMP_SLOT name")
        names.append(cols[idx+2])
    return names

def defined_functions(path):
    found=[]
    for line in command("readelf","-W","-s",str(path)).splitlines():
        cols=line.split()
        if len(cols)<8 or cols[3]!="FUNC" or cols[6]=="UND":
            continue
        try:
            address=int(cols[1],16); size=int(cols[2])
        except ValueError:
            continue
        if size:
            found.append((address,address+size,cols[7]))
    return found

def main():
    req=Request(f"https://raw.githubusercontent.com/{REPO}/{PIN}/{PATH}",
                headers={"User-Agent":"Armada-OS-Step862-static-only"})
    with urlopen(req,timeout=60) as response:
        data=response.read(1_000_000)
    actual=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    assert len(data)==SIZE and actual==SHA,"Pinned Git object mismatch"
    assert data[:6]==b"\x7fELF\x02\x01","Not 64-bit little-endian ELF"
    with tempfile.TemporaryDirectory(prefix="armada-862-") as tmp:
        local=Path(tmp)/"libmdmdetect.so"
        local.write_bytes(data)
        sections=section_table(local)
        plt=sections.get(".plt")
        if not plt:
            raise AssertionError("AArch64 .plt section unavailable")
        relocs=relocation_symbols(local)
        if not relocs:
            raise AssertionError("AArch64 JUMP_SLOT list unavailable")
        # AArch64 ELF PLT0 is 32 bytes and each ordinary PLT slot is 16.
        # Validate layout using actual section bounds and relocation count.
        if plt["size"] != 32+16*len(relocs):
            raise AssertionError(f"Unexpected .plt layout: {plt['size']}, {len(relocs)} relocations")
        names=defined_functions(local)
        rows=[]
        for addr in TARGETS:
            entry={"branch_target":hex(addr),"kind":"unresolved",
                   "symbol":None,"runtime_execution_proven":False}
            begin=plt["addr"]+32
            end=begin+16*len(relocs)
            if begin<=addr<end:
                index=(addr-begin)//16
                entry.update({"kind":"plt_jump_slot",
                              "symbol":relocs[index],
                              "plt_entry":hex(begin+16*index),
                              "entry_offset":(addr-begin)%16})
            elif plt["addr"]<=addr<begin:
                entry.update({"kind":"plt_resolver_header",
                              "plt_entry":hex(plt["addr"])})
            else:
                owned=[(start,stop,name) for start,stop,name in names
                       if start<=addr<stop]
                if owned:
                    start,stop,name=sorted(owned,key=lambda x:x[1]-x[0])[0]
                    entry.update({"kind":"local_elf_function",
                                  "symbol":name,"function_start":hex(start),
                                  "function_end":hex(stop)})
            rows.append(entry)
            print("STEP862_TARGET="+json.dumps(entry,sort_keys=True))
        print("STEP862_GIT_BLOB=PASS")
        print("STEP862_RELOCATION_COUNT="+str(len(relocs)))
        print("STEP862_PLT="+json.dumps(plt,sort_keys=True))
        print("STEP862_RESULT_JSON="+json.dumps({
            "step":862,"branch_targets":rows,"pinned_blob_verified":True,
            "static_only":True,"proprietary_code_executed":False,
            "device_operations":0,"actual_first_modem_open_proven":False,
            "smem_item134_ready_proven":False},sort_keys=True))

if __name__=="__main__":
    main()
