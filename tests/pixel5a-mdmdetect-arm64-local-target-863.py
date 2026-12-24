#!/usr/bin/env python3
"""Step 863: source-only investigation of mdmdetect AArch64 0x2108 target.

Verifies pinned public Git blob; maps target to ELF sections/functions, decodes
immediate branches, prints a short hex instruction window and optional
llvm-objdump disassembly. Does not load or execute proprietary vendor code.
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

REPO = "TheMuppets/proprietary_vendor_google_barbet"
COMMIT = "908d0c8a70a2e882ad8d30156daf5a633f32ac60"
SOURCE = "proprietary/vendor/lib64/libmdmdetect.so"
BLOB_SHA = "177f26d5f27dfdc214056e9b26809657dbef7286"
SIZE = 19456
TARGET = 0x2108
PREVIOUS_CALL_SITES = (0x2a48, 0x2bac, 0x2be8, 0x2c4c)

def cmd(*argv):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=True)
    return p.stdout

def sections(path):
    pat = re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    result = {}
    for line in cmd("readelf", "-W", "-S", str(path)).splitlines():
        m = pat.match(line)
        if m:
            name, kind, addr, off, size = m.groups()
            result[name] = {"type":kind, "address":int(addr,16),
                            "file_offset":int(off,16), "size":int(size,16)}
    return result

def funcs(path):
    entries=[]
    for line in cmd("readelf","-W","-s",str(path)).splitlines():
        cols=line.split()
        if len(cols)<8 or cols[3]!="FUNC" or cols[6]=="UND":
            continue
        try:
            va=int(cols[1],16)
            size=int(cols[2])
        except ValueError:
            continue
        if size:
            entries.append({"symbol":cols[7], "start":va,"end":va+size})
    return entries

def sign_extend(v,bits):
    return v-(1<<bits) if (v & (1<<(bits-1))) else v

def branch(inst,pc):
    if (inst & 0x7c000000)==0x14000000:
        return {"kind":"BL" if inst & 0x80000000 else "B",
                "destination":hex(pc+(sign_extend(inst & 0x3ffffff,26)<<2))}
    if (inst & 0xff000010)==0x54000000:
        imm=(inst>>5)&0x7ffff
        return {"kind":"B.cond","destination":hex(pc+(sign_extend(imm,19)<<2))}
    return None

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{SOURCE}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-static-Step863"}),timeout=60) as r:
        payload=r.read(1_000_000)
    oid=hashlib.sha1(b"blob "+str(len(payload)).encode()+b"\0"+payload).hexdigest()
    assert oid==BLOB_SHA and len(payload)==SIZE,"Unexpected Git blob"
    assert payload[:6]==b"\x7fELF\x02\x01","Unexpected ELF format"
    with tempfile.TemporaryDirectory(prefix="armada-863-") as tmp:
        f=Path(tmp)/"libmdmdetect.so"
        f.write_bytes(payload)
        sec=sections(f)
        symbols=funcs(f)
        owners=[{"section":name,**record} for name,record in sec.items()
                if record["address"]<=TARGET<record["address"]+record["size"]]
        containing=[{"symbol":entry["symbol"],"start":hex(entry["start"]),
                     "end":hex(entry["end"])}
                    for entry in symbols if entry["start"]<=TARGET<entry["end"]]
        nearest=sorted(symbols,key=lambda e:abs(e["start"]-TARGET))[:8]
        assert owners,"Target outside ELF sections"
        text=sec.get(".text")
        assert text and text["address"]<=TARGET<text["address"]+text["size"],"Target not in .text"
        assert TARGET%4==0
        start=max(text["address"],TARGET-0x20)
        end=min(text["address"]+text["size"],TARGET+0x90)
        window=[]
        for pc in range(start,end,4):
            pos=text["file_offset"]+pc-text["address"]
            ins=struct.unpack_from("<I",payload,pos)[0]
            item={"pc":hex(pc),"word":hex(ins)}
            b=branch(ins,pc)
            if b:
                item.update(b)
            window.append(item)
        verified_calls=[]
        for caller in PREVIOUS_CALL_SITES:
            assert text["address"]<=caller<text["address"]+text["size"]
            pos=text["file_offset"]+caller-text["address"]
            ins=struct.unpack_from("<I",payload,pos)[0]
            decoded=branch(ins,caller)
            assert decoded and decoded["kind"]=="BL" and int(decoded["destination"],16)==TARGET, f"Callsite {hex(caller)} changed"
            verified_calls.append(hex(caller))
        tool=shutil.which("llvm-objdump")
        disassembly=[]
        if tool:
            p=subprocess.run([tool,"-d","--start-address="+hex(start),
                             "--stop-address="+hex(end),str(f)],
                             capture_output=True,text=True,timeout=30)
            if p.returncode==0:
                disassembly=p.stdout.splitlines()[:100]
        print("STEP863_GIT_BLOB=PASS")
        print("STEP863_TARGET_SECTIONS="+json.dumps(owners,sort_keys=True))
        print("STEP863_TARGET_FUNCTIONS="+json.dumps(containing,sort_keys=True))
        print("STEP863_NEAREST_FUNCTIONS="+json.dumps(nearest,sort_keys=True))
        print("STEP863_VERIFIED_BL_CALLERS="+json.dumps(verified_calls))
        print("STEP863_WORD_WINDOW="+json.dumps(window,sort_keys=True))
        print("STEP863_OPTIONAL_LLVM_DISASSEMBLY="+json.dumps(disassembly))
        print("STEP863_STATIC_ONLY=true")
        print("STEP863_ACTUAL_DEVICE_OPEN_PROVEN=false")
        print("STEP863_PHONE_OPERATIONS=0")
        print("STEP863_RESULT_JSON="+json.dumps({
            "target":hex(TARGET),"sections":owners,"containing_functions":containing,
            "verified_bl_callers":verified_calls,"nearest_functions":nearest,
            "instruction_window":window,"llvm_objdump_available":bool(tool),
            "vendor_code_executed":False,"runtime_open_proven":False,
            "smem_item134_before_start_proven":False},sort_keys=True))

if __name__=="__main__":
    main()
