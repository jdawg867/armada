#!/usr/bin/env python3
"""Step 868 — pinned ARM64 format literal, x0 buffer and helper-call context.

Read-only ELF static inspection: verifies exact Git blob, resolves ADRP+ADD
literal addresses and prints bounded instruction windows for four paths.
A nearby formatter/open call is not proof of same-buffer dataflow, nor an
executed open or first modem startup.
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
VENDOR="proprietary/vendor/lib64/libmdmdetect.so"
SHA="177f26d5f27dfdc214056e9b26809657dbef7286"
SIZE=19456
SITES=[
    {"name":"peripheral_state_1","start":0x3120,"stop":0x3170,"format_call":0x3158,"open_helper_call":0x316c},
    {"name":"peripheral_state_2","start":0x3180,"stop":0x31bc,"format_call":0x31a4,"open_helper_call":0x31b8},
    {"name":"esoc_details_subsys_literal","start":0x2a20,"stop":0x2a50,"format_call":0x2a48,"open_helper_call":None},
    {"name":"subsystem_info_subsys_literal","start":0x2c28,"stop":0x2c54,"format_call":0x2c4c,"open_helper_call":None},
]
CALLS={"formatter":0x2108,"open_helper":0x21b0}
LITERAL=b"/dev/subsys_%s"

def sh(*args):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=30).stdout

def elf_sections(file):
    out={}
    rx=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in sh("readelf","-W","-S",str(file)).splitlines():
        m=rx.match(line)
        if m:
            name,kind,address,offset,size=m.groups()
            out[name]={"type":kind,"address":int(address,16),"offset":int(offset,16),"size":int(size,16)}
    return out

def sx(n,bits):
    return n-(1<<bits) if n & (1<<(bits-1)) else n

def decode(word,pc):
    if (word & 0xfc000000)==0x94000000:
        return {"kind":"BL","target":hex(pc+(sx(word&0x3ffffff,26)<<2))}
    if (word & 0x9f000000)==0x90000000:
        hi=(word>>5)&0x7ffff
        lo=(word>>29)&3
        dest=(pc&~4095)+(sx((hi<<2)|lo,21)<<12)
        return {"kind":"ADRP","reg":word&31,"page":hex(dest)}
    if (word & 0xff000000)==0x91000000 and ((word>>22)&3)<=1:
        return {"kind":"ADD","dest":word&31,"base":(word>>5)&31,
                "imm":((word>>10)&4095)<<(12 if ((word>>22)&3) else 0)}
    if (word & 0xffe0ffe0)==0xaa0003e0:
        return {"kind":"MOV_X","dest":word&31,"src":(word>>16)&31}
    if (word & 0xffe0ffe0)==0x2a0003e0:
        return {"kind":"MOV_W","dest":word&31,"src":(word>>16)&31}
    if (word & 0x7f800000)==0x52800000:
        return {"kind":"MOVZ_W","dest":word&31,"imm":(word>>5)&65535,
                "shift":((word>>21)&3)*16}
    return {"kind":"other"}

def main():
    url=f"https://raw.githubusercontent.com/{REPO}/{PIN}/{VENDOR}"
    with urlopen(Request(url,headers={"User-Agent":"Armada-OS-static-Step868"}),timeout=60) as r:
        body=r.read(1_000_000)
    oid=hashlib.sha1(b"blob "+str(len(body)).encode()+b"\0"+body).hexdigest()
    assert len(body)==SIZE and oid==SHA,"Pinned Git blob mismatch"
    assert body[:6]==b"\x7fELF\x02\x01","Unexpected ELF identity"
    with tempfile.TemporaryDirectory(prefix="armada-step868-") as td:
        file=Path(td)/"libmdmdetect.so"
        file.write_bytes(body)
        assert re.search(r"Machine:\s+AArch64\b",sh("readelf","-h",str(file)))
        sections=elf_sections(file)
        text=sections[".text"]
        rodata=sections[".rodata"]
        lit_off=body.find(LITERAL,rodata["offset"],rodata["offset"]+rodata["size"])
        assert lit_off>=0
        literal_va=rodata["address"]+lit_off-rodata["offset"]
        assert literal_va==0xfcf,"Earlier literal VA changed"
        def instruction(pc):
            assert text["address"]<=pc<text["address"]+text["size"] and pc%4==0
            return struct.unpack_from("<I",body,text["offset"]+pc-text["address"])[0]
        report=[]
        for site in SITES:
            rows=[]
            for pc in range(site["start"],site["stop"],4):
                word=instruction(pc)
                rows.append({"pc":hex(pc),"word":hex(word),**decode(word,pc)})
            # This is a backwards adjacent ADRP+ADD identification, not general dataflow.
            literals=[]
            for prev,nxt in zip(rows,rows[1:]):
                if prev["kind"]=="ADRP" and nxt["kind"]=="ADD" and prev["reg"]==nxt["base"]:
                    va=int(prev["page"],16)+nxt["imm"]
                    if prev["reg"]==nxt["dest"]:
                        token=None
                        for name,s in sections.items():
                            if s["address"]<=va<s["address"]+s["size"] and s["type"]=="PROGBITS":
                                offset=s["offset"]+va-s["address"]
                                raw=body[offset:offset+120].split(b"\0",1)[0]
                                if raw and all(32<=b<127 for b in raw):
                                    token=raw.decode("ascii")
                                break
                        literals.append({"adrp":prev["pc"],"add":nxt["pc"],
                                         "register":"x"+str(prev["reg"]),
                                         "literal_va":hex(va),"literal_string":token})
            for key,target in [("format_call",CALLS["formatter"]),("open_helper_call",CALLS["open_helper"])]:
                if site[key] is not None:
                    found=[r for r in rows if int(r["pc"],16)==site[key]]
                    assert len(found)==1 and found[0]["kind"]=="BL" and int(found[0]["target"],16)==target, (site["name"],key)
            item={"name":site["name"],"instructions":rows,"adjacent_literal_references":literals,
                  "format_call":hex(site["format_call"]),
                  "open_helper_call":hex(site["open_helper_call"]) if site["open_helper_call"] is not None else None,
                  "same_buffer_flow_proven":False}
            report.append(item)
            print("STEP868_REGION="+json.dumps(item,sort_keys=True))
        for label in ("esoc_details_subsys_literal","subsystem_info_subsys_literal"):
            row=next(x for x in report if x["name"]==label)
            assert any(v["literal_va"]==hex(literal_va) for v in row["adjacent_literal_references"]),label
        print("STEP868_GIT_BLOB=PASS")
        print("STEP868_LITERAL_VA="+hex(literal_va))
        print("STEP868_SUBSYS_LITERAL_CALLS_PROVEN=true")
        print("STEP868_FORMATTED_BUFFER_REACHES_OPEN_PROVEN=false")
        print("STEP868_MODEM_FIRST_START_PROVEN=false")
        print("STEP868_PHONE_OPERATIONS=0")
        print("STEP868_RESULT_JSON="+json.dumps({"step":868,"pinned_blob_verified":True,
            "literal_va":hex(literal_va),"regions":report,
            "only_adjacent_adrp_add_resolved":True,
            "interprocedural_buffer_flow_proven":False,
            "actual_device_open_proven":False,"device_operations":0,
            "vendor_executable_code_run":False},sort_keys=True))

if __name__=="__main__":
    main()
