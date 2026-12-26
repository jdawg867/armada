#!/usr/bin/env python3
"""Step 860: read-only AArch64 ADRP/ADD cross-reference scan.

Read pinned public vendor ELF bytes, verify Git blob identity and inspect
literal references. This script does NOT load or execute proprietary code.
Candidate cross-references are static hints, not a call-graph or runtime proof.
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
COMMIT = "908d0c8a70a2e882ad8d30156daf5a633f32ac60"
BLOBS = {
    "mdmdetect": ("proprietary/vendor/lib64/libmdmdetect.so",
                  "177f26d5f27dfdc214056e9b26809657dbef7286", 19456),
    "peripheral_client": ("proprietary/vendor/lib64/libperipheral_client.so",
                          "f7f89cfca6fc660150ff403bde3531885635b2d4", 81320),
}
TARGET = b"/dev/subsys_%s"
LOOKAHEAD = 12

def sections(path):
    p = subprocess.run(["readelf", "-W", "-S", str(path)], text=True,
                       capture_output=True, timeout=25, check=True)
    sections_out = {}
    pattern = re.compile(
        r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+"
        r"([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in p.stdout.splitlines():
        match = pattern.match(line)
        if match:
            name, kind, addr, off, size = match.groups()
            sections_out[name] = {"type":kind,"addr":int(addr,16),
                                   "offset":int(off,16),"size":int(size,16)}
    return sections_out

def sign_extend(value,bits):
    return value - (1 << bits) if value & (1 << (bits-1)) else value

def adrp(inst, pc):
    if (inst & 0x9f000000) != 0x90000000:
        return None
    hi = (inst >> 5) & 0x7ffff
    lo = (inst >> 29) & 3
    distance = sign_extend((hi << 2) | lo,21) << 12
    return (inst & 31, (pc & ~4095) + distance)

def add_64(inst):
    # ADD Xd, Xn, #imm12 (LSL #0 / #12)
    if (inst & 0xff000000) != 0x91000000:
        return None
    shift = ((inst >> 22) & 3)
    if shift > 1:
        return None
    imm = ((inst >> 10) & 4095) << (12 if shift else 0)
    return (inst & 31, (inst >> 5) & 31, imm)

def scan(data, tables, target):
    text = tables.get(".text")
    if not text:
        raise AssertionError("missing .text")
    segment = data[text["offset"]:text["offset"]+text["size"]]
    words = [(text["addr"] + i, struct.unpack_from("<I",segment,i)[0])
             for i in range(0,len(segment)-3,4)]
    candidates = []
    for index,(pc, inst) in enumerate(words):
        page = adrp(inst,pc)
        if page is None:
            continue
        reg,base = page
        for offset in range(1,LOOKAHEAD+1):
            if index+offset >= len(words):
                break
            add_pc, nxt = words[index+offset]
            addition = add_64(nxt)
            if addition:
                dest,source,imm = addition
                va = base+imm
                if source == reg and va == target:
                    candidates.append({
                        "adrp_pc":hex(pc),"add_pc":hex(add_pc),
                        "target_va":hex(va),"register":"x"+str(reg),
                        "adrp_word":hex(inst),"add_word":hex(nxt),
                        "instruction_distance":offset
                    })
                    break
            # Intervening instruction with same destination is not always an
            # overwrite (e.g. load), so this scan yields candidates only.
    return candidates

def main():
    with tempfile.TemporaryDirectory(prefix="armada-860-") as temp:
        results = {}
        for label, (path, expected_sha, expected_size) in BLOBS.items():
            req = Request(f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{path}",
                          headers={"User-Agent":"Armada-OS-static-xref-only"})
            with urlopen(req,timeout=50) as response:
                data = response.read(1_000_000)
            if len(data) != expected_size:
                raise AssertionError(f"{label} unexpected ELF size")
            blob = hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
            if blob != expected_sha:
                raise AssertionError(f"{label} unexpected Git blob SHA")
            if data[:5] != b"\x7fELF\x02" or data[5] != 1:
                raise AssertionError(f"{label} not little-endian ELF64")
            path_on_disk = Path(temp) / label
            path_on_disk.write_bytes(data)
            tables = sections(path_on_disk)
            if ".text" not in tables:
                raise AssertionError(f"{label} missing .text section")
            occurrences = []
            for name, sec in tables.items():
                if sec["type"] not in ("PROGBITS",):
                    continue
                buf = data[sec["offset"]:sec["offset"]+sec["size"]]
                offset=0
                while (match:=buf.find(TARGET,offset)) >= 0:
                    occurrences.append({"section":name,"file_offset":hex(sec["offset"]+match),
                                        "virtual_address":hex(sec["addr"]+match)})
                    offset = match+1
            candidates = []
            for o in occurrences:
                c = scan(data,tables,int(o["virtual_address"],16))
                for candidate in c:
                    candidates.append(candidate)
            result = {
                "git_blob_verified":True,
                "bytes":len(data),
                "literal":TARGET.decode(),
                "literal_occurrences":occurrences,
                "adrp_add_candidate_references":candidates[:40],
                "candidate_count":len(candidates),
                "scan_limit_instructions":LOOKAHEAD,
                "candidate_is_runtime_proof":False,
                "requires_disassembly_and_callgraph_review":True
            }
            results[label]=result
            print(f"STEP860_{label.upper()}_GIT_BLOB=PASS")
            print(f"STEP860_{label.upper()}_LITERAL_OCCURRENCES={occurrences}")
            print(f"STEP860_{label.upper()}_ADRP_ADD_CANDIDATES={candidates[:20]}")
        print("STEP860_NO_PROPRIETARY_BINARY_EXECUTION=true")
        print("STEP860_NO_PHONE_OPERATIONS=true")
        print("STEP860_MODEM_FIRST_OPEN_PROVEN=false")
        print("STEP860_RESULT_JSON="+json.dumps(results,sort_keys=True))

if __name__ == "__main__":
    main()
