#!/usr/bin/env python3
"""Step 869: inspect bounded consumers after /dev/subsys_%s construction.

Pin and verify public AArch64 libmdmdetect.so Git blob. Enumerate immediate
branch destinations, register moves, x20+68 address creations and stores in
the remainder of get_esoc_details and get_subsystem_info. This is a bounded
static instruction inventory, NOT exhaustive interprocedural dataflow.
Never execute vendor ELF or touch an Android device.
"""
import hashlib
import json
import re
import struct
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

REPO = "TheMuppets/proprietary_vendor_google_barbet"
REV = "908d0c8a70a2e882ad8d30156daf5a633f32ac60"
FILE = "proprietary/vendor/lib64/libmdmdetect.so"
SHA = "177f26d5f27dfdc214056e9b26809657dbef7286"
SIZE = 19456
FUNCTIONS = {
    "get_esoc_details": {"start":0x28e0,"end":0x2a80,"format_site":0x2a48},
    "get_subsystem_info": {"start":0x2a80,"end":0x2c68,"format_site":0x2c4c},
}
HELPER = 0x21b0

def command(*args):
    return subprocess.run(args, text=True, capture_output=True,
                          check=True, timeout=30).stdout

def sections(file):
    out={}
    pattern=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in command("readelf","-W","-S",str(file)).splitlines():
        match=pattern.match(line)
        if match:
            name,kind,addr,off,size=match.groups()
            out[name]={"kind":kind,"addr":int(addr,16),
                       "off":int(off,16),"size":int(size,16)}
    return out

def symbols(file):
    out=[]
    for line in command("readelf","-W","-s",str(file)).splitlines():
        parts=line.split()
        if len(parts)<8 or parts[3]!="FUNC" or parts[6]=="UND":
            continue
        try:
            address=int(parts[1],16); size=int(parts[2])
        except ValueError:
            continue
        if size:
            row={"start":address,"end":address+size,"name":parts[7]}
            if row not in out:
                out.append(row)
    return out

def imports(file,plt):
    names=[]
    active=False
    for line in command("readelf","-W","-r",str(file)).splitlines():
        match=re.match(r"Relocation section '([^']+)'",line)
        if match:
            active=match.group(1)==".rela.plt"
        if active and "R_AARCH64_JUMP_SLOT" in line:
            parts=line.split()
            i=parts.index("R_AARCH64_JUMP_SLOT")
            names.append(parts[i+2])
    assert plt["size"]==32+16*len(names)
    return {plt["addr"]+32+16*i:name for i,name in enumerate(names)}

def extend(n,width):
    return n-(1<<width) if n & (1<<(width-1)) else n

def decode(word,pc):
    if (word&0xfc000000)==0x94000000:
        return {"kind":"BL","target":pc+(extend(word&0x3ffffff,26)<<2)}
    if (word&0x7c000000)==0x14000000:
        return {"kind":"B","target":pc+(extend(word&0x3ffffff,26)<<2)}
    if (word&0xff000010)==0x54000000:
        return {"kind":"B.cond","target":pc+(extend((word>>5)&0x7ffff,19)<<2)}
    if (word&0xff000000)==0x91000000 and ((word>>22)&3)<=1:
        return {"kind":"ADD","dest":word&31,"base":(word>>5)&31,
                "imm":((word>>10)&4095)<<(12 if (word>>22)&3 else 0)}
    if (word&0xffe0ffe0)==0xaa0003e0:
        return {"kind":"MOV_X","dest":word&31,"source":(word>>16)&31}
    if (word&0xffe0ffe0)==0x2a0003e0:
        return {"kind":"MOV_W","dest":word&31,"source":(word>>16)&31}
    return {"kind":"other"}

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{REV}/{FILE}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-read-only-869"}),timeout=60) as response:
        binary=response.read(1000000)
    git_id=hashlib.sha1(b"blob "+str(len(binary)).encode()+b"\0"+binary).hexdigest()
    assert len(binary)==SIZE and git_id==SHA, "Pinned vendor binary mismatch"
    assert binary[:6]==b"\x7fELF\x02\x01", "Unexpected ELF"
    with tempfile.TemporaryDirectory(prefix="armada-869-") as folder:
        local=Path(folder)/"libmdmdetect.so"
        local.write_bytes(binary)
        assert re.search(r"Machine:\s+AArch64\b",command("readelf","-h",str(local)))
        sec=sections(local)
        funcs=symbols(local)
        names=imports(local,sec[".plt"])
        text=sec[".text"]
        def read_word(pc):
            assert text["addr"]<=pc<text["addr"]+text["size"] and pc%4==0
            return struct.unpack_from("<I",binary,text["off"]+pc-text["addr"])[0]
        report={}
        for name,bounds in FUNCTIONS.items():
            exact=[s for s in funcs if s["name"]==name]
            assert any(s["start"]==bounds["start"] and s["end"]==bounds["end"] for s in exact), f"{name} symbol range changed"
            fmt=bounds["format_site"]
            ins=read_word(fmt)
            assert (ins&0xfc000000)==0x94000000 and fmt+(extend(ins&0x3ffffff,26)<<2)==0x2108
            calls=[]
            buffer_address_setups=[]
            branch_events=[]
            following=[]
            for pc in range(bounds["start"],bounds["end"],4):
                word=read_word(pc)
                d=decode(word,pc)
                if d["kind"]=="ADD" and d.get("base")==20 and d.get("imm")==68:
                    buffer_address_setups.append({"pc":hex(pc),"destination":"x"+str(d["dest"])})
                if d["kind"]=="BL":
                    dest=d["target"]
                    event={"pc":hex(pc),"target":hex(dest),
                           "import":names.get(dest),"calls_open_helper":dest==HELPER}
                    calls.append(event)
                elif d["kind"] in ("B","B.cond"):
                    branch_events.append({"pc":hex(pc),"kind":d["kind"],
                                          "target":hex(d["target"])})
                if pc>fmt:
                    following.append({"pc":hex(pc),"word":hex(word),
                        **{k:(hex(v) if k=="target" else v) for k,v in d.items()}})
            row={
                "function":name,
                "range":[hex(bounds["start"]),hex(bounds["end"])],
                "formatter_call":hex(fmt),
                "x20_plus_68_address_setups":buffer_address_setups,
                "direct_calls_in_function":calls,
                "branch_events":branch_events,
                "post_formatter_instructions":following,
                "open_helper_direct_calls":sum(c["calls_open_helper"] for c in calls),
                "post_formatter_static_open_call":any(
                    c["pc"]>hex(fmt) and (c["calls_open_helper"] or c["import"] in
                    ("__open_2@LIBC","open@LIBC","openat@LIBC")) for c in calls),
                "indirect_calls_checked":False,
                "interprocedural_buffer_flow_proven":False,
            }
            report[name]=row
            print("STEP869_FUNCTION="+json.dumps(row,sort_keys=True))
        print("STEP869_GIT_BLOB=PASS")
        print("STEP869_DIRECT_OPEN_HELPER_CALLS="+json.dumps(
            {n:v["open_helper_direct_calls"] for n,v in report.items()},sort_keys=True))
        print("STEP869_NO_DEVICE_OPERATIONS=true")
        print("STEP869_RUNTIME_MODEM_OPEN_PROVEN=false")
        print("STEP869_RESULT_JSON="+json.dumps({"functions":report,"static_only":True,
             "direct_BL_only":True,"first_modem_open_proven":False,
             "SMEM_item134_ready_proven":False,"proprietary_execution":False,
             "device_operations":0},sort_keys=True))

if __name__=="__main__":
    main()
