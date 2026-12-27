#!/usr/bin/env python3
"""Step 871: pinned public vendor ELF direct-call edges and argument windows.

Static only: enumerate AArch64 BL instructions targeting ELF PLT slots
get_system_info/__open_2 in pm-service and libperipheral_client, plus
get_system_info function calls inside libmdmdetect. No proprietary execution,
no device access. Static proximity does not prove dataflow or modem startup.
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
SOURCES={
 "mdmdetect":("proprietary/vendor/lib64/libmdmdetect.so","177f26d5f27dfdc214056e9b26809657dbef7286",19456),
 "peripheral_client":("proprietary/vendor/lib64/libperipheral_client.so","f7f89cfca6fc660150ff403bde3531885635b2d4",81320),
 "pm_service":("proprietary/vendor/bin/pm-service","2bef07a3ab80a58b55156c9d6b419f62a92defc8",58560),
}
TARGETS={"get_system_info","__open_2"}
PROVIDER_START=0x2c68
PROVIDER_END=0x2fa4

def cmd(*args):
 return subprocess.run(args,capture_output=True,text=True,timeout=30,check=True).stdout

def sections(path):
 out={}
 pat=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
 for line in cmd("readelf","-W","-S",str(path)).splitlines():
  m=pat.match(line)
  if m:
   name,kind,addr,off,size=m.groups()
   out[name]={"addr":int(addr,16),"off":int(off,16),"size":int(size,16),"kind":kind}
 return out

def symbols(path):
 result=[]
 for line in cmd("readelf","-W","-s",str(path)).splitlines():
  fields=line.split()
  if len(fields)<8 or fields[3]!="FUNC" or fields[6]=="UND": continue
  try:
   addr=int(fields[1],16); size=int(fields[2])
  except ValueError: continue
  if size:
   row={"name":fields[7],"start":addr,"end":addr+size}
   if row not in result: result.append(row)
 return result

def plt_symbols(path,plt):
 names=[]; inside=False
 for line in cmd("readelf","-W","-r",str(path)).splitlines():
  m=re.match(r"Relocation section '([^']+)'",line)
  if m:
   inside=m.group(1)==".rela.plt"
   continue
  if inside and "R_AARCH64_JUMP_SLOT" in line:
   p=line.split(); pos=p.index("R_AARCH64_JUMP_SLOT")
   if pos+2>=len(p): raise AssertionError("bad relocation row")
   names.append(p[pos+2])
 assert plt["size"]==32+16*len(names),"Unexpected AArch64 PLT layout"
 return {plt["addr"]+32+16*i:n for i,n in enumerate(names)}

def sext(v,bits):
 return v-(1<<bits) if v&(1<<(bits-1)) else v

def decode(ins,pc):
 if (ins&0xfc000000)==0x94000000:
  return {"kind":"BL","target":hex(pc+(sext(ins&0x3ffffff,26)<<2))}
 if (ins&0x7c000000)==0x14000000:
  return {"kind":"B","target":hex(pc+(sext(ins&0x3ffffff,26)<<2))}
 if (ins&0xffe0ffe0)==0xaa0003e0:
  return {"kind":"MOV_X","dest":ins&31,"src":(ins>>16)&31}
 if (ins&0xff000000)==0x91000000 and ((ins>>22)&3)<=1:
  return {"kind":"ADD","dest":ins&31,"base":(ins>>5)&31,
          "imm":((ins>>10)&4095)<<(12 if (ins>>22)&3 else 0)}
 if (ins&0x9f000000)==0x90000000:
  return {"kind":"ADRP","dest":ins&31}
 return {"kind":"unclassified"}

def main():
 report={}
 with tempfile.TemporaryDirectory(prefix="armada-871-") as td:
  for label,(source,oid_expected,size_expected) in SOURCES.items():
   req=Request(f"https://raw.githubusercontent.com/{REPO}/{REV}/{source}",
               headers={"User-Agent":"Armada-OS-offline-871"})
   with urlopen(req,timeout=60) as resp: data=resp.read(1_000_000)
   oid=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
   assert len(data)==size_expected and oid==oid_expected,f"{label} pinned blob differs"
   assert data[:6]==b"\x7fELF\x02\x01",f"{label} not ELF64 little-endian"
   path=Path(td)/label; path.write_bytes(data)
   assert re.search(r"Machine:\s+AArch64\b",cmd("readelf","-h",str(path)))
   sec=sections(path); text=sec[".text"]; plt=plt_symbols(path,sec[".plt"]); funcs=symbols(path)
   if label=="mdmdetect":
    assert any(x["name"]=="get_system_info" and
               x["start"]==PROVIDER_START and x["end"]==PROVIDER_END for x in funcs)
   def word(pc):
    assert pc%4==0 and text["addr"]<=pc<text["addr"]+text["size"]
    return struct.unpack_from("<I",data,text["off"]+pc-text["addr"])[0]
   edges=[]; provider=[]
   for pc in range(text["addr"],text["addr"]+text["size"]-3,4):
    ins=word(pc)
    if (ins&0xfc000000)!=0x94000000: continue
    target=pc+(sext(ins&0x3ffffff,26)<<2)
    imp=plt.get(target)
    relevant=imp is not None and imp.split("@")[0] in TARGETS
    inside_provider=label=="mdmdetect" and PROVIDER_START<=pc<PROVIDER_END
    if not relevant and not inside_provider: continue
    near=[]
    for loc in range(max(pc-24,text["addr"]),min(pc+12,text["addr"]+text["size"]),4):
     near.append({"pc":hex(loc),"word":hex(word(loc)),**decode(word(loc),loc)})
    owners=[x["name"] for x in funcs if x["start"]<=pc<x["end"]]
    row={"site":hex(pc),"target":hex(target),"plt_import":imp,
         "owner_function_symbols":owners,"nearby_instructions":near}
    if relevant: edges.append(row)
    if inside_provider: provider.append(row)
   report[label]={"git_blob_verified":True,"target_import_calls":edges,
                  "provider_get_system_info_calls":provider,
                  "direct_bl_scanned_only":True}
   print("STEP871_"+label.upper()+"_BLOB=PASS")
   print("STEP871_"+label.upper()+"_IMPORT_CALLS="+json.dumps(edges,sort_keys=True))
   if label=="mdmdetect":
    print("STEP871_MDMDETECT_GET_SYSTEM_INFO_CALLS="+json.dumps(provider,sort_keys=True))
  assert report["pm_service"]["target_import_calls"] or report["peripheral_client"]["target_import_calls"],"No observed consumer callsites"
  print("STEP871_NO_VENDOR_EXECUTION=true")
  print("STEP871_NO_DEVICE_OPERATIONS=true")
  print("STEP871_GET_SYSTEM_INFO_RESULT_TO_OPEN_PROVEN=false")
  print("STEP871_FIRST_MODEM_START_PROVEN=false")
  print("STEP871_RESULT_JSON="+json.dumps(report,sort_keys=True))
if __name__=="__main__":
 main()
