#!/usr/bin/env python3
"""Step 877: pinned ARM64 entry 0xa5c8 direct and candidate indirect references.
Offline/static only. No vendor code execution, phone access or first-start claim.
"""
import hashlib,json,re,struct,subprocess,tempfile
from pathlib import Path
from urllib.request import Request,urlopen
REV="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
SRC="proprietary/vendor/bin/pm-service"
SHA="2bef07a3ab80a58b55156c9d6b419f62a92defc8"
ENTRY=0xa5c8
PREV=0xa5c4
ASSIGN=0xa5f0
LOAD=0xab14
OPEN=0xab1c
def sh(*args):
 return subprocess.run(args,check=True,timeout=30,capture_output=True,text=True).stdout
def sx(v,b):
 return v-(1<<b) if v&(1<<(b-1)) else v
def decode(w,pc):
 if (w&0xfc000000)==0x94000000:return {"op":"BL","target":pc+(sx(w&0x3ffffff,26)<<2)}
 if (w&0x7c000000)==0x14000000:return {"op":"B","target":pc+(sx(w&0x3ffffff,26)<<2)}
 if (w&0xff000010)==0x54000000:return {"op":"B.cond","target":pc+(sx((w>>5)&0x7ffff,19)<<2)}
 if (w&0x7e000000)==0x34000000:return {"op":"CBZ_CBNZ","target":pc+(sx((w>>5)&0x7ffff,19)<<2)}
 if (w&0x7e000000)==0x36000000:return {"op":"TBZ_TBNZ","target":pc+(sx((w>>5)&0x3fff,14)<<2)}
 if (w&0x9f000000)==0x90000000:
  imm=(((w>>5)&0x7ffff)<<2)|((w>>29)&3)
  return {"op":"ADRP","reg":w&31,"page":(pc&~4095)+(sx(imm,21)<<12)}
 if (w&0xff000000)==0x91000000 and ((w>>22)&3)<=1:
  return {"op":"ADD","dst":w&31,"base":(w>>5)&31,"imm":((w>>10)&4095)<<(12 if ((w>>22)&3) else 0)}
 if (w&0xffe0ffe0)==0xaa0003e0:return {"op":"MOV_X","dst":w&31,"src":(w>>16)&31}
 if (w&0xffc00000)==0xf9400000:return {"op":"LDR_X","dst":w&31,"base":(w>>5)&31,"offset":((w>>10)&4095)*8}
 if (w&0xfffffc1f)==0xd63f0000:return {"op":"BLR","reg":(w>>5)&31}
 if (w&0xfffffc1f)==0xd61f0000:return {"op":"BR","reg":(w>>5)&31}
 return {"op":"other"}
def main():
 url=f"https://raw.githubusercontent.com/TheMuppets/proprietary_vendor_google_barbet/{REV}/{SRC}"
 with urlopen(Request(url,headers={"User-Agent":"Armada-OS-Step877-static"}),timeout=60) as r:blob=r.read(1000000)
 oid=hashlib.sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()
 assert oid==SHA and len(blob)==58560 and blob[:6]==b"\x7fELF\x02\x01"
 with tempfile.TemporaryDirectory() as td:
  f=Path(td)/"pm-service";f.write_bytes(blob)
  assert re.search(r"Machine:\s+AArch64\b",sh("readelf","-h",str(f)))
  sections={}
  rx=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
  for line in sh("readelf","-W","-S",str(f)).splitlines():
   m=rx.match(line)
   if m:
    name,kind,addr,off,size=m.groups()
    sections[name]={"kind":kind,"addr":int(addr,16),"off":int(off,16),"size":int(size,16)}
  t=sections[".text"]
  def w(pc):
   assert pc%4==0 and t["addr"]<=pc<t["addr"]+t["size"]
   return struct.unpack_from("<I",blob,t["off"]+pc-t["addr"])[0]
  assert decode(w(PREV),PREV)=={"op":"B","target":ENTRY}
  assert decode(w(ASSIGN),ASSIGN)=={"op":"MOV_X","dst":20,"src":0}
  assert decode(w(LOAD),LOAD)=={"op":"LDR_X","dst":0,"base":20,"offset":16}
  assert decode(w(OPEN),OPEN)=={"op":"BL","target":0xb8c0}
  direct=[];adjacent=[];indirect=[];entrywindow=[]
  for pc in range(t["addr"],t["addr"]+t["size"]-3,4):
   d=decode(w(pc),pc)
   if d.get("target")==ENTRY:direct.append({"pc":hex(pc),"op":d["op"]})
   if d["op"] in ("BLR","BR"):indirect.append({"pc":hex(pc),**d})
   if d["op"]=="ADRP" and pc+4<t["addr"]+t["size"]:
    n=decode(w(pc+4),pc+4)
    if n["op"]=="ADD" and n["dst"]==n["base"]==d["reg"] and d["page"]+n["imm"]==ENTRY:
     adjacent.append({"pc":hex(pc),"add":hex(pc+4),"address":hex(ENTRY)})
   if 0xa5bc<=pc<0xa62c:
    entrywindow.append({"pc":hex(pc),"word":hex(w(pc)),**{k:hex(v) if k in ("target","page") else v for k,v in d.items()}})
  pointer_literals=[]
  for name,section in sections.items():
   if section["kind"]=="PROGBITS" and name!=".text":
    buf=blob[section["off"]:section["off"]+section["size"]]
    for size in (4,8):
     match=buf.find(ENTRY.to_bytes(size,"little"))
     if match>=0:pointer_literals.append({"section":name,"width":size,"offset":hex(section["off"]+match)})
  assert {"pc":hex(PREV),"op":"B"} in direct
  print("STEP877_GIT_BLOB=PASS")
  print("STEP877_DIRECT_EDGES="+json.dumps(direct,sort_keys=True))
  print("STEP877_ADRP_ADD_ENTRY_REFERENCES="+json.dumps(adjacent,sort_keys=True))
  print("STEP877_POSSIBLE_ENTRY_POINTER_LITERALS="+json.dumps(pointer_literals,sort_keys=True))
  print("STEP877_INDIRECT_BRANCHES_COUNT="+str(len(indirect)))
  print("STEP877_ENTRY_WINDOW="+json.dumps(entrywindow,sort_keys=True))
  print("STEP877_INDIRECT_CALLER_PROVEN=false")
  print("STEP877_PATHNAME_ORIGIN_PROVEN=false")
  print("STEP877_PHONE_OPERATIONS=0")
  print("STEP877_RESULT_JSON="+json.dumps({"entry":hex(ENTRY),"direct_edges":direct,"adrp_add_refs":adjacent,
   "pointer_literals":pointer_literals,"indirect_branches":indirect,"entry_window":entrywindow,
   "direct_instruction_inventory_only":True,"control_flow_reachability_proven":False,
   "indirect_caller_resolved":False,"modem_first_open_proven":False,
   "smem_order_proven":False,"vendor_executed":False,"phone_operations":0},sort_keys=True))
if __name__=="__main__":main()
