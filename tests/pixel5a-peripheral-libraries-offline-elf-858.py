#!/usr/bin/env python3
"""Step 858: inspect pinned ARM64 peripheral client/MDM detect shared libraries.

Read-only GitHub runner workflow. Downloads public vendor blobs to a temporary
directory; validates Git SHA-1 and ELF metadata; never loads/executes libraries.
A string reference indicates static evidence, not a runtime device open.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request

PIN = "908d0c8a70a2e882ad8d30156daf5a633f32ac60"
REPO = "TheMuppets/proprietary_vendor_google_barbet"
FILES = {
    "peripheral_client_arm64": {
        "path": "proprietary/vendor/lib64/libperipheral_client.so",
        "sha": "f7f89cfca6fc660150ff403bde3531885635b2d4", "size": 81320
    },
    "mdmdetect_arm64": {
        "path": "proprietary/vendor/lib64/libmdmdetect.so",
        "sha": "177f26d5f27dfdc214056e9b26809657dbef7286", "size": 19456
    },
}
TOKENS = ("subsys", "modem", "/dev/", "ssr", "periph", "firmware",
          "qmi", "open", "ioctl", "mdm", "pil")

def command(*argv):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise RuntimeError(f"{argv[0]} failed: {p.stderr[:500]}")
    return p.stdout

def inspect():
    result = {}
    with tempfile.TemporaryDirectory(prefix="armada-step858-") as tmp:
        for name, item in FILES.items():
            url = f"https://raw.githubusercontent.com/{REPO}/{PIN}/{item['path']}"
            req = urllib.request.Request(url, headers={"User-Agent": "Armada-OS-source-only-ELF-audit"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read(1_000_000)
            actual = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
            if len(data) != item["size"] or actual != item["sha"]:
                raise AssertionError(f"{name} pinned blob mismatch")
            if not data.startswith(bytes.fromhex("7f454c46")) or data[4] != 2:
                raise AssertionError(f"{name} is not ELF64")
            p = Path(tmp) / name
            p.write_bytes(data)
            head = command("readelf", "-h", str(p))
            if not re.search(r"Machine:\s+AArch64\b", head):
                raise AssertionError(f"{name} not AArch64")
            dyn = command("readelf", "-d", str(p))
            sym = command("readelf", "-Ws", str(p))
            raw_strings = command("strings", "-a", str(p)).splitlines()
            needles = sorted(set(x.strip() for x in raw_strings
                                 if 4 <= len(x.strip()) <= 200
                                 and any(t in x.lower() for t in TOKENS)))
            symbol_lines = sorted(set(
                line.split()[-1] for line in sym.splitlines()
                if len(line.split()) >= 8 and
                any(t in line.lower() for t in ("open", "ioctl", "subsys", "periph",
                                                "mdm", "modem", "socket", "qmi"))
            ))
            direct = "/dev/subsys_modem" in raw_strings
            item_report = {
                "git_blob_verified": True,
                "elf_architecture": "AArch64",
                "needed_libraries": sorted(set(re.findall(r"Shared library: \[(.*?)\]", dyn))),
                "exact_subsys_modem_string": direct,
                "selected_strings": needles[:120],
                "interesting_strings_total": len(needles),
                "selected_symbols": symbol_lines[:100],
                "static_only": True,
                "actual_device_open_proven": False,
            }
            result[name] = item_report
            print(f"STEP858_{name.upper()}_BLOB=PASS")
            print(f"STEP858_{name.upper()}_SUBSYS_MODEM_STRING={direct}")
            print(f"STEP858_{name.upper()}_NEEDED={item_report['needed_libraries']}")
            print(f"STEP858_{name.upper()}_STRINGS={item_report['selected_strings']}")
            print(f"STEP858_{name.upper()}_SYMBOLS={item_report['selected_symbols']}")
    print("STEP858_BINARY_EXECUTION=false")
    print("STEP858_PHONE_ACCESS=false")
    print("STEP858_RUNTIME_MODEM_START_PROVEN=false")
    print("STEP858_RESULT_JSON=" + json.dumps(result, sort_keys=True))

if __name__ == "__main__":
    inspect()
