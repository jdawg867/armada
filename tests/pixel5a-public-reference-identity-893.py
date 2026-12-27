#!/usr/bin/env python3
"""Step 893: derive public reference ELF identities in source-only CI.

Only the three fixed, revision-pinned public URLs are read. Keep downloaded
bytes in a private temporary directory, perform static host-tool inspection,
and emit metadata only. Never load or execute a vendor binary or access a
phone. Actual installed firmware identity and runtime readiness stay unproven.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REPO = "TheMuppets/proprietary_vendor_google_barbet"
REVISION = "908d0c8a70a2e882ad8d30156daf5a633f32ac60"
REFERENCE_PATH = "validation/pixel5a-offline-artifact-reference-892.json"
REFERENCE_BLOB = "c6af0592de5c823d94664ed4af26951cac16d25a"
AUDIT_PATH = "validation/pixel5a-offline-artifact-identity-892-ci.json"
AUDIT_BLOB = "32277c7e5c4b622ec45ba2f633fa1dc4b6b37b99"
VERIFIER_PATH = "tools/pixel5a-offline-artifact-identity-892.py"
VERIFIER_BLOB = "cdd1c2b4497e34a61da3e49012143a79b7b75a2d"
PINS = {
    "pm_service": ("vendor/bin/pm-service", 58560, "2bef07a3ab80a58b55156c9d6b419f62a92defc8"),
    "mdmdetect": ("vendor/lib64/libmdmdetect.so", 19456, "177f26d5f27dfdc214056e9b26809657dbef7286"),
    "peripheral_client": ("vendor/lib64/libperipheral_client.so", 81320, "f7f89cfca6fc660150ff403bde3531885635b2d4"),
}

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def blob_sha(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()

def pinned_file(path, pin):
    raw = (ROOT / path).read_bytes()
    require(blob_sha(raw) == pin, "repository evidence changed: " + path)
    return raw

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("unexpected redirect for pinned public source")

def fetch(item):
    path, size, pin = PINS[item]
    url = f"https://raw.githubusercontent.com/{REPO}/{REVISION}/proprietary/{path}"
    request = urllib.request.Request(url, headers={
        "User-Agent": "Armada-OS-public-reference-identity-audit",
        "Accept-Encoding": "identity",
    })
    opener = urllib.request.build_opener(NoRedirect)
    with opener.open(request, timeout=60) as response:
        require(response.status == 200 and response.geturl() == url, "unexpected source response")
        raw = response.read(size + 1)
    require(len(raw) == size, item + ": pinned byte count mismatch")
    require(blob_sha(raw) == pin, item + ": pinned Git blob mismatch")
    return raw

def command(*args):
    proc = subprocess.run(args, capture_output=True, text=True, check=False,
                          timeout=30, env={**os.environ, "LC_ALL": "C"})
    require(proc.returncode == 0, args[0] + ": static host tool failed")
    require(not proc.stderr.strip(), args[0] + ": unexpected host-tool diagnostics")
    return proc.stdout

def independent_metadata(path, raw, pin, parser):
    elf = parser(raw)
    require(elf["elf_class"] == 64 and elf["endianness"] == "little"
            and elf["machine"] == 183 and elf["elf_type"] in (2, 3),
            "unexpected ELF target")
    python_sha = hashlib.sha256(raw).hexdigest()
    host_sha = command("sha256sum", "--", str(path)).split()[0]
    require(python_sha == host_sha, "SHA-256 tools disagree")
    git_sha = command("git", "hash-object", "--no-filters", "--", str(path)).strip()
    require(git_sha == pin, "git hash-object disagrees with pinned identity")
    header = command("readelf", "-W", "-h", str(path))
    require(re.search(r"Class:\s+ELF64\b", header)
            and re.search(r"Data:\s+2's complement, little endian", header)
            and re.search(r"Machine:\s+AArch64\b", header)
            and re.search(r"Type:\s+" + ("EXEC" if elf["elf_type"] == 2 else "DYN") + r"\b", header),
            "readelf header disagrees with offline parser")
    notes = command("readelf", "-W", "-n", str(path))
    ids = {x.lower() for x in re.findall(r"\bBuild ID:\s+([0-9a-fA-F]+)\b", notes)}
    build_id = elf["gnu_build_id"]
    require(elf["gnu_build_id_status"] == "present" and isinstance(build_id, str)
            and bool(re.fullmatch(r"(?:[0-9a-f]{2}){1,128}", build_id))
            and ids == {build_id}, "GNU build IDs missing or disagree")
    return dict(sha256=python_sha, gnu_build_id=build_id,
                elf_class=elf["elf_class"], endianness=elf["endianness"],
                elf_machine=elf["machine"], elf_type=elf["elf_type"],
                sha256_crosscheck=True, git_blob_crosscheck=True, elf_crosscheck=True,
                gnu_build_id_crosscheck=True)

def main():
    reference = json.loads(pinned_file(REFERENCE_PATH, REFERENCE_BLOB))
    audit = json.loads(pinned_file(AUDIT_PATH, AUDIT_BLOB))
    pinned_file(VERIFIER_PATH, VERIFIER_BLOB)
    require(reference["step"] == 892 and reference["source"]["repository"] == REPO
            and reference["source"]["revision"] == REVISION, "reference source mismatch")
    require(audit["step"] == 892 and audit["checkpoint_ci_status"] == "PASS"
            and audit["verified"]["synthetic_fixtures_only"] is True
            and audit["verified"]["tests_passed"] == 25
            and audit["verified"]["phone_operations"] == 0, "Step 892 prerequisite not met")
    verifier = runpy.run_path(str(ROOT / VERIFIER_PATH))
    enriched = copy.deepcopy(reference)
    artifacts = verifier["validate_reference"](enriched)
    rows = {a["id"]: a for a in artifacts}
    require(set(rows) == set(PINS), "unexpected allowlist")
    for ident, (path, size, pin) in PINS.items():
        row = rows[ident]
        require(row["local_path"] == path and row["public_source_path"] == "proprietary/" + path
                and row["expected_bytes"] == size and row["expected_git_blob_sha1"] == pin
                and row["expected_sha256"] is None and row["expected_gnu_build_id"] is None,
                ident + ": reference metadata changed")
    result = []
    with tempfile.TemporaryDirectory(prefix="armada-step893-public-reference-") as tmp:
        root = Path(tmp)
        for ident, (path, size, pin) in PINS.items():
            raw = fetch(ident)
            filename = root / path
            filename.parent.mkdir(parents=True, exist_ok=True)
            filename.write_bytes(raw)
            filename.chmod(0o400)
            data = independent_metadata(filename, raw, pin, verifier["parse_elf"])
            rows[ident]["expected_sha256"] = data["sha256"]
            rows[ident]["expected_gnu_build_id"] = data["gnu_build_id"]
            result.append(dict(id=ident, local_path=path, public_source_path="proprietary/" + path,
                               bytes=size, git_blob_sha1=pin, **data))
            print("STEP893_" + ident.upper() + "_IDENTITY=PASS")
        comparison = verifier["compare"](root, enriched)
        require(comparison["comparison_status"] == "ALL_PINNED_REFERENCE_VALUES_MATCH"
                and comparison["checkpoint_status"] == "REVIEW_REQUIRED"
                and len(comparison["artifacts"]) == len(PINS)
                and {a["id"] for a in comparison["artifacts"]} == set(PINS)
                and all(set(a["checks"]) == {"size", "git_blob_sha1", "sha256", "gnu_build_id", "elf_target"}
                        and all(v is True for v in a["checks"].values())
                        for a in comparison["artifacts"]), "offline verifier real-reference comparison failed")
        for gate in ("installed_vendor_equivalence_proven", "first_modem_start_proven", "phone_ready",
                     "vendor_execution", "upload_performed"):
            require(comparison[gate] is False, "unexpected offline gate: " + gate)
        require(comparison["phone_operations"] == 0 and comparison["network_requests"] == 0,
                "offline safety counters changed")
    print("STEP893_REFERENCE_METADATA=PASS")
    print("STEP893_REAL_PUBLIC_REFERENCE_COMPARISON=PASS")
    print("STEP893_RESULT_JSON=" + json.dumps(dict(
        schema_version=1, step=893, checkpoint_ci_status="PASS",
        status="REVIEW_REQUIRED", source_repository=REPO, source_revision=REVISION,
        reference_manifest_blob=REFERENCE_BLOB, artifacts=result,
        reference_artifacts_verified=len(result), reference_comparison_checks=5 * len(result),
        offline_comparison_status=comparison["comparison_status"],
        public_downloads=len(result), private_artifacts_read=0,
        temporary_reference_bytes_removed=True, vendor_execution=False, phone_operations=0,
        private_artifact_upload=False, installed_vendor_equivalence_proven=False,
        first_modem_start_proven=False, phone_ready=False), sort_keys=True))

if __name__ == "__main__":
    main()
