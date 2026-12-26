#!/usr/bin/env python3
"""Step 870: pinned public vendor ELF provider/consumer boundary audit.

Read only: verifies Git-blob identity of libmdmdetect, libperipheral_client,
and pm-service; records exported/undefined ELF dynamic function symbols and
relocation references for mdmdetect APIs. Does not load or execute vendor code.
A linked/imported function is not evidence of an executed modem device open.
"""
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

REPO="TheMuppets/proprietary_vendor_google_barbet"
REV="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
SOURCES={
    "mdmdetect":("proprietary/vendor/lib64/libmdmdetect.so",
                 "177f26d5f27dfdc214056e9b26809657dbef7286",19456),
    "peripheral_client":("proprietary/vendor/lib64/libperipheral_client.so",
                          "f7f89cfca6fc660150ff403bde3531885635b2d4",81320),
    "pm_service":("proprietary/vendor/bin/pm-service",
                  "2bef07a3ab80a58b55156c9d6b419f62a92defc8",58560),
}
INTEREST=("get_esoc_details","get_subsystem_info","get_peripheral_state",
          "get_system_info","get_soc_name","get_soc_port","get_soc_link",
          "get_soc_ramdump_path","__open_2")

def readelf(path,*args):
    return subprocess.run(["readelf","-W",*args,str(path)],text=True,
                          capture_output=True,check=True,timeout=30).stdout

def dynamic_symbols(path):
    # Read .dynsym explicitly; .symtab may be stripped.
    rows=[]
    text=readelf(path,"--dyn-syms")
    for line in text.splitlines():
        m=re.match(r"^\s*\d+:\s+([0-9a-fA-F]+)\s+(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(.+?)\s*$",line)
        if m:
            value,size,kind,bind,visibility,ndx,name=m.groups()
            name=name.split()[0]
            if kind in ("FUNC","NOTYPE"):
                rows.append({"symbol":name,"type":kind,"defined":ndx!="UND",
                             "binding":bind,"address":hex(int(value,16)),
                             "size":int(size)})
    return rows

def relocations(path):
    rows=[]
    for line in readelf(path,"-r").splitlines():
        cols=line.split()
        for idx,field in enumerate(cols):
            if field.startswith("R_AARCH64_") and idx+2<len(cols):
                rows.append({"offset":cols[0],"type":field,
                             "symbol":cols[idx+2]})
                break
    return rows

def needed(path):
    result=[]
    for line in readelf(path,"-d").splitlines():
        m=re.search(r"\(NEEDED\)\s+Shared library:\s+\[([^\]]+)\]",line)
        if m:
            result.append(m.group(1))
    return result

def match_interest(name):
    raw=name.split("@")[0]
    return raw in INTEREST

def main():
    summary={}
    with tempfile.TemporaryDirectory(prefix="armada-870-") as td:
        for label,(path,expected_sha,size) in SOURCES.items():
            req=Request(f"https://raw.githubusercontent.com/{REPO}/{REV}/{path}",
                        headers={"User-Agent":"Armada-OS-static-vendor-consumer-870"})
            with urlopen(req,timeout=60) as resp:
                binary=resp.read(1_000_000)
            oid=hashlib.sha1(b"blob "+str(len(binary)).encode()+b"\0"+binary).hexdigest()
            assert len(binary)==size and oid==expected_sha, f"{label}: pinned blob mismatch"
            assert binary[:6]==b"\x7fELF\x02\x01", f"{label}: unexpected ELF64 format"
            file=Path(td)/label
            file.write_bytes(binary)
            assert re.search(r"Machine:\s+AArch64\b",readelf(file,"-h"))
            symbols=dynamic_symbols(file)
            relocs=relocations(file)
            interesting_symbols=[s for s in symbols if match_interest(s["symbol"])]
            interesting_relocs=[r for r in relocs if match_interest(r["symbol"])]
            libs=needed(file)
            item={"path":path,"blob":oid,"bytes":len(binary),
                  "needed_libraries":libs,
                  "interesting_dynamic_symbols":interesting_symbols,
                  "interesting_relocations":interesting_relocs,
                  "dynsym_count":len(symbols),"relocation_count":len(relocs)}
            summary[label]=item
            print(f"STEP870_{label.upper()}_BLOB=PASS")
            print("STEP870_BINARY="+json.dumps({"label":label,**item},sort_keys=True))
        defs={s["symbol"].split("@")[0] for s in summary["mdmdetect"]["interesting_dynamic_symbols"]
              if s["defined"]}
        assert "get_esoc_details" in defs and "get_subsystem_info" in defs, "Expected provider exports absent"
        print("STEP870_PROVIDER_EXPORTS=PASS")
        print("STEP870_NO_VENDOR_EXECUTION=true")
        print("STEP870_NO_PHONE_OPERATIONS=true")
        print("STEP870_EXTERNAL_CALL_RUNTIME_PROVEN=false")
        print("STEP870_FIRST_MODEM_OPEN_PROVEN=false")
        print("STEP870_RESULT_JSON="+json.dumps({"binaries":summary,
            "static_linkage_only":True,"device_operations":0,
            "vendor_code_execution":False,"formatted_subsys_path_open_proven":False,
            "first_modem_start_proven":False,"SMEM_item134_ready_proven":False},sort_keys=True))

if __name__=="__main__":
    main()
