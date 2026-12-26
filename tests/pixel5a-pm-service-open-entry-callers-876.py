#!/usr/bin/env python3
"""Step 876: pinned pm-service potential function-entry and callback audit.

Static-only ARM64 evidence. Enumerates direct BL/B edges into two prologue
candidates, immediate branch targets within the candidate opening routine,
and the bounded setup of its x0->x20 object pointer. Also inventories
ADRP+ADD addresses referencing the candidate entry and code pointers
when present. Does not prove indirect or runtime callsites.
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
SHA="2bef07a3ab80a58b55156c9d6b419f62a92defc8"
SIZE=58560
CANDIDATES=(0xa550,0xa58c)
OPEN=0xab1c
LOAD=0xab14
ASSIGN=0xa5f0
WINDOW=(0xa550,0xaba0)

def sh(*args):
    return subprocess.run(args,text=True,capture_output=True,check=True,timeout=30).stdout

def secinfo(f):
    result={}
    rx=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in sh("readelf","-W","-S",str(f)).splitlines():
        m=rx.match(line)
        if m:
            name,typ,addr,off,size=m.groups()
            result[name]={"type":typ,"addr":int(addr,16),"off":int(off,16),"size":int(size,16)}
    return result

def sx(v,bits):
    return v-(1<<bits) if v&(1<<(bits-1)) else v

def decode(ins,pc):
    if (ins&0xfc000000)==0x94000000:
        return {"op":"BL","target":pc+(sx(ins&0x3ffffff,26)<<2)}
    if (ins&0x7c000000)==0x14000000:
        return {"op":"B","target":pc+(sx(ins&0x3ffffff,26)<<2)}
    if (ins&0xff000010)==0x54000000:
        return {"op":"B.cond","target":pc+(sx((ins>>5)&0x7ffff,19)<<2)}
    if (ins&0x7e000000)==0x34000000:
        return {"op":"CBZ_CBNZ","target":pc+(sx((ins>>5)&0x7ffff,19)<<2)}
    if (ins&0x7e000000)==0x36000000:
        return {"op":"TBZ_TBNZ","target":pc+(sx((ins>>5)&0x3fff,14)<<2)}
    if ins==0xd65f03c0:
        return {"op":"RET"}
    if (ins&0xffe0ffe0)==0xaa0003e0:
        return {"op":"MOV_X","dest":ins&31,"src":(ins>>16)&31}
    if (ins&0xff000000)==0x91000000 and ((ins>>22)&3)<=1:
        return {"op":"ADD","dest":ins&31,"base":(ins>>5)&31,
                "imm":((ins>>10)&4095)<<(12 if (ins>>22)&3 else 0)}
    if (ins&0x9f000000)==0x90000000:
        raw=(((ins>>5)&0x7ffff)<<2)|((ins>>29)&3)
        return {"op":"ADRP","dest":ins&31,"page":(pc&~4095)+(sx(raw,21)<<12)}
    top=ins&0xffc00000
    if top in (0xf9400000,0xf9000000):
        return {"op":"LDR_X" if top==0xf9400000 else "STR_X",
                "reg":ins&31,"base":(ins>>5)&31,"offset":((ins>>10)&4095)*8}
    return {"op":"other"}

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{REV}/{SRC}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-876-static-audit"}),timeout=60) as res:
        raw=res.read(1_000_000)
    oid=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    assert oid==SHA and len(raw)==SIZE,"Pinned blob mismatch"
    assert raw[:6]==b"\x7fELF\x02\x01","Expected ELF64 LE"
    with tempfile.TemporaryDirectory(prefix="armada-876-") as tmp:
        f=Path(tmp)/"pm-service";f.write_bytes(raw)
        assert re.search(r"Machine:\s+AArch64\b",sh("readelf","-h",str(f)))
        secs=secinfo(f); t=secs[".text"]
        def word(pc):
            assert pc%4==0 and t["addr"]<=pc<t["addr"]+t["size"]
            return struct.unpack_from("<I",raw,t["off"]+pc-t["addr"])[0]
        assert word(0xa58c)==0xa9be7bfd
        assert decode(word(ASSIGN),ASSIGN)=={"op":"MOV_X","dest":20,"src":0}
        assert decode(word(LOAD),LOAD)=={"op":"LDR_X","reg":0,"base":20,"offset":16}
        assert decode(word(OPEN),OPEN)=={"op":"BL","target":0xb8c0}
        direct={hex(c):[] for c in CANDIDATES}
        all_branch_targets=[]
        pc_pairs=[]
        for pc in range(t["addr"],t["addr"]+t["size"]-3,4):
            info=decode(word(pc),pc)
            if info["op"] in ("BL","B") and info.get("target") in CANDIDATES:
                direct[hex(info["target"])].append({"pc":hex(pc),"type":info["op"]})
            if WINDOW[0]<=pc<WINDOW[1] and "target" in info:
                all_branch_targets.append({"pc":hex(pc),"kind":info["op"],
                                          "target":hex(info["target"]),
                                          "inside_window":WINDOW[0]<=info["target"]<WINDOW[1]})
            if info["op"]=="ADRP" and pc+4<t["addr"]+t["size"]:
                next_i=decode(word(pc+4),pc+4)
                if next_i["op"]=="ADD" and next_i["dest"]==next_i["base"]==info["dest"]:
                    target=info["page"]+next_i["imm"]
                    if target in CANDIDATES:
                        pc_pairs.append({"adrp":hex(pc),"add":hex(pc+4),"target":hex(target)})
        near=[]
        for pc in range(0xa58c,0xa620,4):
            info=decode(word(pc),pc)
            near.append({"pc":hex(pc),"word":hex(word(pc)),
                **{k:(hex(v) if k in ("target","page") else v) for k,v in info.items()}})
        addresses=[]
        for sec_name,section in secs.items():
            if section["type"]!="PROGBITS" or sec_name==".text":continue
            data=raw[section["off"]:section["off"]+section["size"]]
            for candidate in CANDIDATES:
                encoded=struct.pack("<Q",candidate)
                loc=data.find(encoded)
                if loc>=0:
                    addresses.append({"section":sec_name,"target":hex(candidate),
                                      "file_offset":hex(section["off"]+loc)})
        print("STEP876_GIT_BLOB=PASS")
        print("STEP876_DIRECT_BRANCH_CALLERS="+json.dumps(direct,sort_keys=True))
        print("STEP876_ENTRY_POINTER_ADRP_ADD="+json.dumps(pc_pairs,sort_keys=True))
        print("STEP876_ENTRY_POINTER_LITERALS="+json.dumps(addresses,sort_keys=True))
        print("STEP876_NEAR_ENTRY="+json.dumps(near,sort_keys=True))
        print("STEP876_BOUNDED_BRANCH_TARGETS="+json.dumps(all_branch_targets,sort_keys=True))
        print("STEP876_CALLERS_COMPLETE=false")
        print("STEP876_RUNTIME_MODEM_OPEN_PROVEN=false")
        print("STEP876_PHONE_OPERATIONS=0")
        print("STEP876_RESULT_JSON="+json.dumps({"step":876,"blob":oid,
            "candidate_entries":[hex(x) for x in CANDIDATES],
            "direct_edges":direct,"entry_address_pairs":pc_pairs,
            "possible_literal_code_pointers":addresses,"bounded_branches":all_branch_targets,
            "near_entry":near,"control_flow_proven":False,"indirect_callers_proven":False,
            "field_16_initialized_proven":False,"dev_subsys_modem_path_proven":False,
            "vendor_executed":False,"device_operations":0},sort_keys=True))
if __name__=="__main__":
    main()
