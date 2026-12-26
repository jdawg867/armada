#!/usr/bin/env python3
"""Step 875: bounded pm-service AArch64 x20 provenance/function-boundary audit.

Verify exact pinned public Git blob and gather register assignments, likely
function prologues, returns, call and memory-access instructions surrounding
the __open_2 site. Any inferred function boundaries are CANDIDATES: an
instruction inventory is not a control-flow graph or pointer-alias proof.
Does not execute vendor binaries or access devices.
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
SRC="proprietary/vendor/bin/pm-service"
EXPECTED_SHA="2bef07a3ab80a58b55156c9d6b419f62a92defc8"
EXPECTED_SIZE=58560
SCAN_START=0xa400
OPEN_LOAD=0xab14
OPEN_CALL=0xab1c
SCAN_END=0xac20
OLD_X20_SET=0xa5f0

def shell(*args):
    return subprocess.run(args,text=True,capture_output=True,check=True,timeout=30).stdout

def section(path):
    p=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in shell("readelf","-W","-S",str(path)).splitlines():
        m=p.match(line)
        if m and m.group(1)==".text":
            return {"addr":int(m.group(3),16),"offset":int(m.group(4),16),"size":int(m.group(5),16)}
    raise AssertionError("text section absent")

def function_symbols(path):
    out=[]
    for line in shell("readelf","-W","-s",str(path)).splitlines():
        c=line.split()
        if len(c)<8 or c[3]!="FUNC" or c[6]=="UND": continue
        try: start=int(c[1],16); size=int(c[2])
        except ValueError: continue
        if size: out.append({"name":c[7],"start":hex(start),"end":hex(start+size)})
    return [x for x in out if int(x["start"],16)<=OPEN_CALL<int(x["end"],16)]

def sx(v,bits):
    return v-(1<<bits) if v&(1<<(bits-1)) else v

def dec(word,pc):
    if (word&0xfc000000)==0x94000000:
        return {"op":"BL","target":hex(pc+(sx(word&0x3ffffff,26)<<2))}
    if (word&0x7c000000)==0x14000000:
        return {"op":"B","target":hex(pc+(sx(word&0x3ffffff,26)<<2))}
    if (word&0xff000010)==0x54000000:
        return {"op":"B.cond","target":hex(pc+(sx((word>>5)&0x7ffff,19)<<2))}
    if word==0xd65f03c0:
        return {"op":"RET"}
    if (word&0xffe0ffe0)==0xaa0003e0:
        return {"op":"MOV_X","dest":word&31,"src":(word>>16)&31}
    if (word&0xffe0ffe0)==0x2a0003e0:
        return {"op":"MOV_W","dest":word&31,"src":(word>>16)&31}
    if (word&0xff000000) in (0x91000000,0xd1000000) and ((word>>22)&3)<=1:
        return {"op":"ADD" if (word&0xff000000)==0x91000000 else "SUB",
                "dest":word&31,"base":(word>>5)&31,
                "imm":((word>>10)&4095)<<(12 if ((word>>22)&3) else 0)}
    top=word&0xffc00000
    if top in (0xf9400000,0xf9000000,0xb9400000,0xb9000000):
        width=8 if top in (0xf9400000,0xf9000000) else 4
        return {"op":"LDR" if top in (0xf9400000,0xb9400000) else "STR",
                "reg":word&31,"base":(word>>5)&31,
                "width":width,"imm":((word>>10)&4095)*width}
    if (word&0x9f000000)==0x90000000:
        return {"op":"ADRP","dest":word&31}
    # Recognize only exact pair STP x29,x30 pre-indexed with SP; no
    # function-boundary assertion is made from this opcode alone.
    if (word&0xffc07fff)==0xa9807bfd:
        return {"op":"STP_FP_LR_SP_PREINDEX_CANDIDATE"}
    return {"op":"other"}

def main():
    req=Request(f"https://raw.githubusercontent.com/{REPO}/{REV}/{SRC}",
                headers={"User-Agent":"Armada-OS-875-static"})
    with urlopen(req,timeout=60) as resp:
        data=resp.read(1000000)
    sha=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    assert len(data)==EXPECTED_SIZE and sha==EXPECTED_SHA, "Pinned Git blob differs"
    assert data[:6]==b"\x7fELF\x02\x01"
    with tempfile.TemporaryDirectory(prefix="armada-875-") as td:
        f=Path(td)/"pm-service";f.write_bytes(data)
        assert re.search(r"Machine:\s+AArch64\b",shell("readelf","-h",str(f)))
        text=section(f)
        assert text["addr"]<=SCAN_START<OPEN_CALL<SCAN_END<=text["addr"]+text["size"]
        def get(pc):
            assert pc%4==0 and text["addr"]<=pc<text["addr"]+text["size"]
            return struct.unpack_from("<I",data,text["offset"]+pc-text["addr"])[0]
        assert get(OPEN_LOAD)==0xf9400a80
        assert dec(get(OPEN_CALL),OPEN_CALL)=={"op":"BL","target":"0xb8c0"}
        assert dec(get(OLD_X20_SET),OLD_X20_SET)=={"op":"MOV_X","dest":20,"src":0}
        setters=[];field_accesses=[];boundaries=[];near=[]
        for pc in range(SCAN_START,SCAN_END,4):
            w=get(pc);d=dec(w,pc);row={"pc":hex(pc),"word":hex(w),**d}
            is_setter=(d["op"] in ("MOV_X","MOV_W","ADD","SUB","ADRP") and d.get("dest")==20
                       or d["op"]=="LDR" and d.get("reg")==20)
            if is_setter:setters.append(row)
            if d["op"] in ("LDR","STR") and d.get("base")==20 and d.get("imm") in (0,8,16,24,144,328,352):
                field_accesses.append(row)
            if d["op"] in ("STP_FP_LR_SP_PREINDEX_CANDIDATE","RET"):
                boundaries.append(row)
            if 0xaae0<=pc<=0xab38:near.append(row)
        before_open=[x for x in setters if int(x["pc"],16)<OPEN_CALL]
        if not before_open:raise AssertionError("No x20 setter observed in bounded region")
        last=before_open[-1]
        print("STEP875_GIT_BLOB=PASS")
        print("STEP875_OPEN_FUNC_NAMED_SYMBOLS="+json.dumps(function_symbols(f),sort_keys=True))
        print("STEP875_POTENTIAL_PROLOGUE_RET="+json.dumps(boundaries,sort_keys=True))
        print("STEP875_X20_SETTERS="+json.dumps(setters,sort_keys=True))
        print("STEP875_LAST_LEXICAL_X20_SETTER="+json.dumps(last,sort_keys=True))
        print("STEP875_X20_FIELD_ACCESSES="+json.dumps(field_accesses,sort_keys=True))
        print("STEP875_OPEN_NEARBY="+json.dumps(near,sort_keys=True))
        print("STEP875_CFG_PROVEN=false")
        print("STEP875_POINTER_ALIAS_PROVEN=false")
        print("STEP875_MODEM_DEVICE_PATH_PROVEN=false")
        print("STEP875_PHONE_OPERATIONS=0")
        print("STEP875_RESULT_JSON="+json.dumps({"step":875,"sha":sha,
            "scan_window":[hex(SCAN_START),hex(SCAN_END)],"x20_setters":setters,
            "lexical_last_x20_setter":last,"possible_prologue_ret":boundaries,
            "x20_field_accesses":field_accesses,"open_nearby":near,
            "verified_ldr_x0_from_x20_plus16":True,"named_owner":function_symbols(f),
            "function_boundary_proven":False,"control_flow_path_proven":False,
            "alias_to_get_system_info_proven":False,"modem_open_proven":False,
            "SMEM_ready_proven":False,"vendor_executed":False,
            "phone_operations":0},sort_keys=True))
if __name__=="__main__":
    main()
