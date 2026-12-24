#!/usr/bin/env python3
"""Step 857: read-only pinned public barbet vendor ELF inspection, CI runner only.

Downloads *public* ELF bytes into a temporary directory, validates Git blob
SHA-1, inspects with readelf and strings, then discards them. Never executes
a vendor binary, accesses a phone, starts firmware, or performs ADB operations.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "validation/pixel5a-pm-service-public-vendor-blob-provenance-856.json"
RULES = ("subsys", "modem", "ssr", "periph", "firmware", "qmi", "openat",
         "/dev/", "property_get", "dlopen", "rproc")
BASE = "https://raw.githubusercontent.com"

def run_command(argv):
    result = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        raise RuntimeError(f"{argv[0]} returned {result.returncode}: {result.stderr[:1000]}")
    return result.stdout

def main():
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    source = audit["public_vendor_source"]
    assert source["repository"] == "TheMuppets/proprietary_vendor_google_barbet"
    assert source["commit"] == "908d0c8a70a2e882ad8d30156daf5a633f32ac60"
    output = {"step": 857, "source": source["repository"], "commit": source["commit"],
              "execution": "offline_analysis_only_no_vendor_binary_execution",
              "binaries": {}}
    with tempfile.TemporaryDirectory(prefix="armada-step857-") as tmp:
        for key in ("pm_service", "pm_proxy"):
            meta = source[key]
            path = meta["path"]
            url = f"{BASE}/{source['repository']}/{source['commit']}/{path}"
            with urllib.request.urlopen(urllib.request.Request(url, headers={
                    "User-Agent": "Armada-OS-source-only-ELF-inspection"}), timeout=40) as response:
                body = response.read(1_000_000)
            if len(body) != meta["size_bytes"]:
                raise AssertionError(f"{key}: unexpected size {len(body)}")
            oid = hashlib.sha1(b"blob " + str(len(body)).encode() + b"\\0" + body).hexdigest()
            if oid != meta["git_blob"]:
                raise AssertionError(f"{key}: Git blob mismatch {oid}")
            if not body.startswith(b"\\x7fELF"):
                raise AssertionError(f"{key}: not an ELF binary")
            file = Path(tmp) / key
            file.write_bytes(body)
            header = run_command(["readelf", "-h", str(file)])
            dyn = run_command(["readelf", "-d", str(file)])
            symbols = run_command(["readelf", "-Ws", str(file)])
            strings = run_command(["strings", "-a", str(file)])
            header_lines = [x.strip() for x in header.splitlines() if
                            any(tag in x for tag in ("Class:", "Data:", "Machine:", "Type:"))]
            needed = sorted(set(re.findall(r"Shared library: \\[(.*?)\\]", dyn)))
            symbols_of_interest = sorted(set(
                x.strip().split()[-1] for x in symbols.splitlines()
                if re.search(r"\\bUND\\b", x) and
                any(term in x.lower() for term in
                    ("open", "read", "write", "ioctl", "property", "socket", "connect", "dlopen"))))
            hits = sorted(set(x.strip() for x in strings.splitlines()
                              if 4 <= len(x.strip()) <= 220 and
                              any(token in x.lower() for token in RULES)))
            info = {"git_blob_verified": True, "bytes": len(body),
                    "elf_header": header_lines, "needed_libraries": needed,
                    "relevant_undefined_symbols": symbols_of_interest[:80],
                    "interesting_strings": hits[:120],
                    "interesting_strings_total": len(hits),
                    "exact_subsys_modem_string": "/dev/subsys_modem" in strings.splitlines(),
                    "static_only": True, "runtime_open_proven": False,
                    "matching_android12l_vendor_build_proven": False}
            output["binaries"][key] = info
            print(f"STEP857_{key.upper()}_GIT_BLOB=PASS")
            print(f"STEP857_{key.upper()}_ELF={header_lines}")
            print(f"STEP857_{key.upper()}_NEEDED={needed}")
            print(f"STEP857_{key.upper()}_SUBSYS_MODEM_STRING={info['exact_subsys_modem_string']}")
            print(f"STEP857_{key.upper()}_SYMBOLS={symbols_of_interest[:40]}")
            print(f"STEP857_{key.upper()}_STRINGS={hits[:80]}")
    print("STEP857_VENDOR_BINARY_EXECUTED=false")
    print("STEP857_DEVICE_OPERATIONS=0")
    print("STEP857_RUNTIME_FIRST_START_PROVEN=false")
    print("STEP857_JSON=" + json.dumps(output, sort_keys=True))
    return 0

if __name__ == "__main__":
    sys.exit(main())
