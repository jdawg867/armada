#!/usr/bin/env python3
"""Step 865: source-only path-formatting and open-import callsite inventory.

Read the pinned public barbet AArch64 libmdmdetect ELF, verify its exact Git
blob identity, resolve *direct BL* calls to PLT entries, and enumerate sites
inside the anonymous routine beginning at 0x2108. Matching import names or
nearby code are NOT proof of argument dataflow or runtime device open.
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
REVISION="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
PATH="proprietary/vendor/lib64/libmdmdetect.so"
BLOB="177f26d5f27dfdc214056e9b26809657dbef7286"
SIZE=19456
LOCAL_START=0x2108
LITERAL_REFERENCES=(0x2a38,0x2c3c)

def run(*args):
    p=subprocess.run(args,capture_output=True,text=True,timeout=30,check=True)
    return p.stdout

def sections(path):
    result={}
    pattern=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in run("readelf","-W","-S",str(path)).splitlines():
        match=pattern.match(line)
        if match:
            name,kind,addr,offset,size=match.groups()
            result[name]={"type":kind,"addr":int(addr,16),"off":int(offset,16),"size":int(size,16)}
    return result

def jump_slots(path):
    names=[]
    active=False
    for line in run("readelf","-W","-r",str(path)).splitlines():
        m=re.match(r"Relocation section '([^']+)'",line)
        if m:
            active=m.group(1)==".rela.plt"
        if active and "R_AARCH64_JUMP_SLOT" in line:
            cols=line.split()
            idx=cols.index("R_AARCH64_JUMP_SLOT")
            if idx+2>=len(cols):
                raise AssertionError("Malformed JUMP_SLOT relocation")
            names.append(cols[idx+2])
    return names

def defined_functions(path):
    rows=[]
    for line in run("readelf","-W","-s",str(path)).splitlines():
        cols=line.split()
        if len(cols)<8 or cols[3]!="FUNC" or cols[6]=="UND":
            continue
        try:
            addr=int(cols[1],16)
            size=int(cols[2])
        except ValueError:
            continue
        if size:
            rows.append({"name":cols[7],"start":addr,"end":addr+size})
    return rows

def sext(v,n):
    return v-(1<<n) if v & (1<<(n-1)) else v

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{REVISION}/{PATH}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-865-read-only"}),timeout=60) as response:
        data=response.read(1_000_000)
    oid=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    assert len(data)==SIZE and oid==BLOB,"Unexpected Git blob"
    assert data[:6]==b"\x7fELF\x02\x01","Unexpected ELF class/endian"
    with tempfile.TemporaryDirectory(prefix="armada-step865-") as td:
        filename=Path(td)/"libmdmdetect.so"
        filename.write_bytes(data)
        header=run("readelf","-h",str(filename))
        assert re.search(r"Machine:\s+AArch64\b",header),"Not ARM64"
        sec=sections(filename)
        text=sec[".text"]
        plt=sec[".plt"]
        relocs=jump_slots(filename)
        assert plt["size"]==32+16*len(relocs),"Unexpected PLT arrangement"
        functions=defined_functions(filename)
        first_plt=plt["addr"]+32
        by_address={first_plt+16*i:name for i,name in enumerate(relocs)}
        named_after=sorted(f["start"] for f in functions if f["start"]>LOCAL_START)
        local_end=named_after[0] if named_after else text["addr"]+text["size"]
        assert LOCAL_START<local_end and text["addr"]<=LOCAL_START<text["addr"]+text["size"]
        direct_calls=[]
        for pc in range(text["addr"],text["addr"]+text["size"]-3,4):
            off=text["off"]+pc-text["addr"]
            word=struct.unpack_from("<I",data,off)[0]
            if (word & 0xfc000000)!=0x94000000:
                continue
            target=pc+(sext(word & 0x3ffffff,26)<<2)
            dest={"site":hex(pc),"target":hex(target),
                  "import":by_address.get(target),
                  "inside_anonymous_0x2108_window":LOCAL_START<=pc<local_end}
            direct_calls.append(dest)
        local_calls=[x for x in direct_calls if x["inside_anonymous_0x2108_window"]]
        open_imports=[{"entry":hex(address),"name":name} for address,name in by_address.items()
                      if re.search(r"(^|_|@)(open|openat|fopen|creat|ioctl)\b",name,re.I)
                      or "open" in name.lower() or "ioctl" in name.lower()]
        open_calls=[x for x in direct_calls if x["import"] and
                    any(x["target"]==item["entry"] for item in open_imports)]
        formatted=[x for x in direct_calls if x["import"] and
                   "snprintf" in x["import"]]
        print("STEP865_GIT_BLOB=PASS")
        print("STEP865_ANONYMOUS_WINDOW="+json.dumps({
            "start":hex(LOCAL_START),"end":hex(local_end),
            "end_basis":"next_named_ELF_function_not_proven_boundary"},sort_keys=True))
        print("STEP865_OPEN_LIKE_IMPORTS="+json.dumps(open_imports,sort_keys=True))
        print("STEP865_OPEN_LIKE_DIRECT_CALLS="+json.dumps(open_calls,sort_keys=True))
        print("STEP865_ANONYMOUS_WINDOW_CALLS="+json.dumps(local_calls,sort_keys=True))
        print("STEP865_SNPRINTF_DIRECT_CALLS="+json.dumps(formatted,sort_keys=True))
        print("STEP865_TOTAL_DIRECT_BL="+str(len(direct_calls)))
        assert any(x["site"]=="0x2188" and x["import"]=="__vsnprintf_chk@LIBC" for x in local_calls), "Step 864 resolved import absent"
        print("STEP865_PHONE_OPERATIONS=0")
        print("STEP865_PROPRIETARY_CODE_EXECUTED=false")
        print("STEP865_DEVICE_PATH_ARGUMENT_DATAFLOW_PROVEN=false")
        print("STEP865_RUNTIME_FIRST_MODEM_OPEN_PROVEN=false")
        print("STEP865_RESULT_JSON="+json.dumps({
            "step":865,"pinned_blob":oid,"anonymous_start":hex(LOCAL_START),
            "anonymous_window_end":hex(local_end),
            "direct_bl_count":len(direct_calls),
            "local_calls":local_calls,
            "open_like_imports":open_imports,
            "open_like_direct_calls":open_calls,
            "formatter_call_sites":formatted,
            "string_xrefs_from_step860":[hex(v) for v in LITERAL_REFERENCES],
            "true_function_boundary_proven":False,
            "device_path_argument_dataflow_proven":False,
            "runtime_device_open_proven":False,
            "SMEM_item134_publication_before_start_proven":False,
            "device_operations":0},sort_keys=True))
if __name__=="__main__":
    main()
