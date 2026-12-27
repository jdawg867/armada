#!/usr/bin/env python3
"""Step 861 — bounded, source-only AArch64 call-site investigation.

Verify the exact public libmdmdetect.so Git blob. Interpret AArch64
immediate branches around the two previously observed ADRP/ADD references,
and compare against ELF function symbols. No vendor code is executed.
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
SOURCE = "proprietary/vendor/lib64/libmdmdetect.so"
SHA = "177f26d5f27dfdc214056e9b26809657dbef7286"
BYTES = 19456
CANDIDATES = (0x2a38, 0x2c3c)
LITERAL_VA = 0xfcf

def sh(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True).stdout

def sign_extend(n, bits):
    return n - (1 << bits) if n & (1 << (bits-1)) else n

def parse_sections(data, filename):
    result = {}
    pattern = re.compile(r"^\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+")
    for line in sh(["readelf", "-W", "-S", str(filename)]).splitlines():
        m = pattern.match(line)
        if m:
            name, kind, addr, offset, size = m.groups()
            result[name] = {"type":kind, "addr":int(addr,16), "off":int(offset,16), "size":int(size,16)}
    return result

def functions(filename):
    result = []
    for line in sh(["readelf", "-W", "-s", str(filename)]).splitlines():
        cols = line.split()
        if len(cols) < 8 or cols[3] != "FUNC" or cols[6] == "UND":
            continue
        try:
            address = int(cols[1], 16)
            size = int(cols[2])
        except ValueError:
            continue
        if size:
            result.append({"name":cols[7], "start":address, "end":address+size})
    return result

def decoded_branch(inst, pc):
    # AArch64 B / BL immediate (signed imm26, scaled by 4).
    if (inst & 0x7c000000) != 0x14000000:
        return None
    offset = sign_extend(inst & 0x3ffffff, 26) << 2
    return {"op":"BL" if inst & 0x80000000 else "B",
            "pc":hex(pc),"target":hex(pc+offset)}

def local_window(data, text, center, radius=0x90):
    lo = max(text["addr"], center-radius)
    hi = min(text["addr"]+text["size"], center+radius)
    lo -= lo % 4
    branches = []
    for pc in range(lo, hi, 4):
        off = text["off"]+pc-text["addr"]
        inst = struct.unpack_from("<I", data, off)[0]
        info = decoded_branch(inst,pc)
        if info:
            branches.append(info)
    return branches

def main():
    request = Request(f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{SOURCE}",
                      headers={"User-Agent":"Armada-OS-read-only-ARM64-function-audit"})
    with urlopen(request, timeout=60) as response:
        data = response.read(1_000_000)
    blob = hashlib.sha1(b"blob " + str(len(data)).encode()+b"\0"+data).hexdigest()
    assert len(data) == BYTES and blob == SHA, "Pinned Git blob differs"
    assert data[:6] == b"\x7fELF\x02\x01", "Expected little-endian ELF64"
    with tempfile.TemporaryDirectory(prefix="armada-step861-") as td:
        filename = Path(td)/"libmdmdetect.so"
        filename.write_bytes(data)
        secs = parse_sections(data,filename)
        funcs = functions(filename)
        assert ".text" in secs
        report = []
        for center in CANDIDATES:
            if not secs[".text"]["addr"] <= center < secs[".text"]["addr"]+secs[".text"]["size"]:
                raise AssertionError("Candidate address outside .text")
            covering = [f for f in funcs if f["start"] <= center < f["end"]]
            nearby = sorted(funcs, key=lambda f: abs(f["start"]-center))[:6]
            row = {
                "adrp_reference":hex(center),
                "literal_va":hex(LITERAL_VA),
                "covering_elf_function_symbols":covering,
                "nearest_function_symbols":nearby,
                "bounded_immediate_branches":local_window(data,secs[".text"],center),
                "function_boundary_established":bool(covering),
                "runtime_open_established":False,
            }
            report.append(row)
            print("STEP861_CANDIDATE="+json.dumps(row,sort_keys=True))
        print("STEP861_GIT_BLOB=PASS")
        print("STEP861_ELF_FUNCTION_SYMBOL_COUNT="+str(len(funcs)))
        print("STEP861_ANALYSIS="+json.dumps({"rows":report,"readonly":True,
             "device_access":False,"vendor_binary_execution":False,
             "first_modem_start_proven":False},sort_keys=True))
        print("STEP861_PHONE_OPERATIONS=0")

if __name__ == "__main__":
    main()
