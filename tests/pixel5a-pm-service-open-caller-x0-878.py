#!/usr/bin/env python3
"""Step 878 — pinned pm-service callsite x0 argument provenance inventory.

Read only. Enumerate the ARM64 caller window around 0x6c08, locally
recognizable register definitions, direct branches, and all other direct BL
references to the same callee 0xa5c8. Does not establish aliasing,
interprocedural or dynamic execution and never accesses the phone.
"""
import hashlib,json,re,struct,subprocess,tempfile
from pathlib import Path
from urllib.request import Request,urlopen

REPO="TheMuppets/proprietary_vendor_google_barbet"
REV="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
SRC="proprietary/vendor/bin/pm-service"
SHA="2bef07a3ab80a58b55156c9d6b419f62a92defc8"
SIZE=58560
SITE=0x6c08
CALLEE=0xa5c8
WIN_START=0x6b00
WIN_END=0x6c60

def command(*cmd):
 return subprocess.run(cmd,check=True,text=True,capture_output=True,timeout=30).stdout

def sign(x,n):
 return x-(1<<n) if x&(1<<(n-1)) else x

def decode(w,pc):
 if (w&0xfc000000)==0x94000000:return {"op":"BL","target":hex(pc+(sign(w&0x3ffffff,26)<<2))}
 if (w&0x7c000000)==0x14000000:return {"op":"B","target":hex(pc+(sign(w&0x3ffffff,26)<<2))}
 if (w&0xff000010)==0x54000000:return {"op":"B.cond","target":hex(pc+(sign((w>>5)&0x7ffff,19)<<2))}
 if (w&0x7e000000)==0x34000000:return {"op":"CBZ_CBNZ","target":hex(pc+(sign((w>>5)&0x7ffff,19)<<2))}
 if (w&0x7e000000)==0x36000000:return {"op":"TBZ_TBNZ","target":hex(pc+(sign((w>>5)&0x3fff,14)<<2))}
 if (w&0xffe0ffe0)==0xaa0003e0:return {"op":"MOV_X","dest":w&31,"source":(w>>16)&31}
 if (w&0xffe0ffe0)==0x2a0003e0:return {"op":"MOV_W","dest":w&31,"source":(w>>16)&31}
 if (w&0xff000000) in (0x91000000,0xd1000000) and ((w>>22)&3)<=1:
  return {"op":"ADD" if (w&0xff000000)==0x91000000 else "SUB",
   "dest":w&31,"base":(w>>5)&31,"imm":((w>>10)&4095)<<(12 if (w>>22)&3 else 0)}
 if (w&0x9f000000)==0x90000000:
  imm=(((w>>5)&0x7ffff)<<2)|((w>>29)&3)
  return {"op":"ADRP","dest":w&31,"page":hex((pc&~4095)+(sign(imm,21)<<12))}
 if (w&0x9f000000)==0x10000000:
  imm=(((w>>5)&0x7ffff)<<2)|((w>>29)&3)
  return {"op":"ADR","dest":w&31,"address":hex(pc+sign(imm,21))}
 t=w&0xffc00000
 if t in (0xf9400000,0xf9000000,0xb9400000,0xb9000000):
  width=8 if t in (0xf9400000,0xf9000000) else 4
  return {"op":"LDR" if t in (0xf9400000,0xb9400000) else "STR",
   "width":width,"register":w&31,"base":(w>>5)&31,"offset":((w>>10)&4095)*width}
 if (w&0xfffffc1f)==0xd63f0000:return {"op":"BLR","reg":(w>>5)&31}
 if w==0xd65f03c0:return {"op":"RET"}
 return {"op":"other"}

def main():
 url=f"https://raw.githubusercontent.com/{REPO}/{REV}/{SRC}"
 with urlopen(Request(url,headers={"User-Agent":"Armada-OS-878-static"}),timeout=60) as r:raw=r.read(1000000)
 sha=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
 assert sha==SHA and len(raw)==SIZE and raw[:6]==b"\x7fELF\x02\x01"
 with tempfile.TemporaryDirectory(prefix="armada-878-") as td:
  f=Path(td)/"pm-service";f.write_bytes(raw)
  assert re.search(r"Machine:\s+AArch64\b",command("readelf","-h",str(f)))
  sections={}
  rx=re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
  for line in command("readelf","-W","-S",str(f)).splitlines():
   m=rx.match(line)
   if m:
    name,typ,addr,off,size=m.groups()
    sections[name]={"type":typ,"addr":int(addr,16),"off":int(off,16),"size":int(size,16)}
  txt=sections[".text"]
  def word(pc):
   assert pc%4==0 and txt["addr"]<=pc<txt["addr"]+txt["size"]
   return struct.unpack_from("<I",raw,txt["off"]+pc-txt["addr"])[0]
  assert decode(word(SITE),SITE)=={"op":"BL","target":hex(CALLEE)}
  rows=[]
  for pc in range(WIN_START,WIN_END,4):
   rows.append({"pc":hex(pc),"word":hex(word(pc)),**decode(word(pc),pc)})
  preceding=[r for r in rows if int(r["pc"],16)<SITE]
  x0_writers=[r for r in preceding if
   (r["op"] in ("MOV_X","MOV_W","ADD","SUB","ADR","ADRP") and r.get("dest")==0) or
   (r["op"]=="LDR" and r.get("register")==0)]
  callers=[];branchers=[]
  for pc in range(txt["addr"],txt["addr"]+txt["size"]-3,4):
   i=decode(word(pc),pc)
   if i.get("target")==hex(CALLEE) and i["op"] in ("BL","B"):
    callers.append({"pc":hex(pc),"op":i["op"]})
   if WIN_START<=pc<WIN_END and i["op"] in ("B","B.cond","CBZ_CBNZ","TBZ_TBNZ","BL"):
    branchers.append({"pc":hex(pc),**i})
  # Nearby literal pairs are candidates only.
  adj=[]
  for a,b in zip(rows,rows[1:]):
   if a["op"]=="ADRP" and b["op"]=="ADD" and a["dest"]==b["base"]==b["dest"]:
    va=int(a["page"],16)+b["imm"]
    literal=None
    for section in sections.values():
     if section["type"]=="PROGBITS" and section["addr"]<=va<section["addr"]+section["size"]:
      start=section["off"]+va-section["addr"]
      bs=raw[start:start+100].split(b"\x00")[0]
      if bs and all(32<=c<127 for c in bs):
       literal=bs.decode("ascii")
      break
    adj.append({"adrp":a["pc"],"add":b["pc"],"address":hex(va),"printable_literal":literal})
  print("STEP878_GIT_BLOB=PASS")
  print("STEP878_DIRECT_CALLERS="+json.dumps(callers,sort_keys=True))
  print("STEP878_X0_LOCAL_WRITERS="+json.dumps(x0_writers,sort_keys=True))
  print("STEP878_NEAR_CALL="+json.dumps([r for r in rows if 0x6bd0<=int(r["pc"],16)<=0x6c20],sort_keys=True))
  print("STEP878_WINDOW_BRANCHES="+json.dumps(branchers,sort_keys=True))
  print("STEP878_ADJACENT_LITERALS="+json.dumps(adj,sort_keys=True))
  print("STEP878_ENTRY_ARGUMENT_PROVENANCE_COMPLETE=false")
  print("STEP878_PATHNAME_FROM_SYSINFO_PROVEN=false")
  print("STEP878_MODEM_FIRST_START_PROVEN=false")
  print("STEP878_PHONE_OPERATIONS=0")
  print("STEP878_RESULT_JSON="+json.dumps({"step":878,"blob_verified":True,
    "call_site":hex(SITE),"target":hex(CALLEE),"direct_callers":callers,
    "window":[hex(WIN_START),hex(WIN_END)],"x0_local_writers":x0_writers,
    "near_call":[r for r in rows if 0x6bd0<=int(r["pc"],16)<=0x6c20],
    "window_branches":branchers,"adjacent_literal_pairs":adj,
    "exhaustive_control_flow":False,"x0_dataflow_proven":False,
    "path_object_type_proven":False,"first_modem_open_proven":False,
    "smem_item134_ready_proven":False,"vendor_execution":False,
    "phone_operations":0},sort_keys=True))
if __name__=="__main__":
 main()
