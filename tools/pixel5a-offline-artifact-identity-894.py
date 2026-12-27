#!/usr/bin/env python3
"""Strict offline identity comparison against the CI-verified Step 893 reference.

Linux only. Supply an authorized, already-extracted offline local directory
containing vendor/. Do not point this tool at an actual device, device mount,
or untrusted filesystem. Only three fixed regular-file paths may be read.
No network acquisition, upload, vendor execution, or phone operations.
A matching result does not establish installed phone or runtime equivalence.
"""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE_PATH = "tools/pixel5a-offline-artifact-identity-892.py"
ENGINE_BLOB = "cdd1c2b4497e34a61da3e49012143a79b7b75a2d"
BASELINE_PATH = "validation/pixel5a-offline-artifact-reference-892.json"
BASELINE_BLOB = "c6af0592de5c823d94664ed4af26951cac16d25a"
REFERENCE_PATH = "validation/pixel5a-public-artifact-reference-893.json"
REFERENCE_BLOB = "51f185424fe1baef5f86de585b6f4a605d705c25"
CI_COMMIT = "70ef5255e660f78d8fc4e74bc7445283f767b04a"
CI_RUN = 52129957238
CI_JOB = 161194222761
CHECKS = {"size", "git_blob_sha1", "sha256", "gnu_build_id", "elf_target"}
IDENTS = {"pm_service", "mdmdetect", "peripheral_client"}
RESULT_GATES = ("installed_vendor_equivalence_proven", "first_modem_start_proven",
                "phone_ready", "vendor_execution", "upload_performed")

class ReferenceError(Exception):
    pass

def require(condition):
    if not condition:
        raise ReferenceError("INVALID_OR_UNAVAILABLE_PINNED_REFERENCE")

def blob_sha(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()

def pinned_bytes(path, pin):
    # These are trusted repository metadata/code paths, never caller paths.
    raw = (ROOT / path).read_bytes()
    require(blob_sha(raw) == pin)
    return raw

def validate_enrichment(baseline, reference, engine):
    """Check semantic agreement as well as the independent exact file pins."""
    require(baseline["step"] == 892 and reference["step"] == 893
            and reference["schema_version"] == 1
            and reference["scope"] == "ci_verified_pinned_public_research_artifact_reference_metadata"
            and reference["checkpoint_ci_status"] == "PASS"
            and reference["status"] == "REVIEW_REQUIRED")
    for key in ("target", "source", "authorization", "comparison_scope"):
        require(reference[key] == baseline[key])
    require(reference["target"]["codename"] == "barbet"
            and reference["target"]["soc"] == "SM7250"
            and reference["authorization"]
            and all(v is False for v in reference["authorization"].values()))
    ci = reference["ci"]
    require(ci["workflow_commit"] == CI_COMMIT and ci["run_id"] == CI_RUN
            and ci["job_id"] == CI_JOB and ci["conclusion"] == "success"
            and ci["passed_steps"] == ci["total_steps"] == 112)
    pins = {p["path"]: p["git_blob_sha1"] for p in ci["verified_repository_files"]}
    require(pins.get(BASELINE_PATH) == BASELINE_BLOB and pins.get(ENGINE_PATH) == ENGINE_BLOB)
    v = reference["verified"]
    require(v["step"] == 893 and v["status"] == "REVIEW_REQUIRED"
            and v["checkpoint_ci_status"] == "PASS"
            and v["reference_manifest_blob"] == BASELINE_BLOB
            and v["source_repository"] == reference["source"]["repository"]
            and v["source_revision"] == reference["source"]["revision"]
            and v["offline_comparison_status"] == "ALL_PINNED_REFERENCE_VALUES_MATCH"
            and v["reference_artifacts_verified"] == 3
            and v["reference_comparison_checks"] == 15
            and v["public_downloads"] == 3 and v["private_artifacts_read"] == 0
            and v["phone_operations"] == 0 and v["temporary_reference_bytes_removed"] is True
            and all(v[k] is False for k in ("vendor_execution", "private_artifact_upload",
                "installed_vendor_equivalence_proven", "first_modem_start_proven", "phone_ready")))
    before = {a["id"]: a for a in engine["validate_reference"](baseline)}
    after = {a["id"]: a for a in engine["validate_reference"](reference)}
    evidence = {a["id"]: a for a in v["artifacts"]}
    require(set(before) == set(after) == set(evidence) == IDENTS and len(v["artifacts"]) == 3)
    for ident, row in after.items():
        old, observed = before[ident], evidence[ident]
        require(old["expected_sha256"] is None and old["expected_gnu_build_id"] is None)
        require(set(old) == set(row)
                and all(row[k] == old[k] for k in old if k not in
                        ("expected_sha256", "expected_gnu_build_id")))
        require(engine["hex_value"](row["expected_sha256"], 64)
                and engine["hex_value"](row["expected_gnu_build_id"]))
        for a, b in (("local_path", "local_path"), ("public_source_path", "public_source_path"),
                     ("expected_bytes", "bytes"), ("expected_git_blob_sha1", "git_blob_sha1"),
                     ("expected_sha256", "sha256"), ("expected_gnu_build_id", "gnu_build_id")):
            require(row[a] == observed[b])
        require(observed["elf_class"] == 64 and observed["elf_machine"] == 183
                and observed["elf_type"] in (2, 3) and observed["endianness"] == "little"
                and all(observed[k] is True for k in ("sha256_crosscheck", "git_blob_crosscheck",
                                                   "elf_crosscheck", "gnu_build_id_crosscheck")))
    return reference

def load_reference():
    # Verify and execute exactly the same bytes, not a second file lookup.
    code = pinned_bytes(ENGINE_PATH, ENGINE_BLOB)
    baseline = json.loads(pinned_bytes(BASELINE_PATH, BASELINE_BLOB))
    reference = json.loads(pinned_bytes(REFERENCE_PATH, REFERENCE_BLOB))
    engine = {"__name__": "armada_step892_pinned_engine", "__file__": str(ROOT / ENGINE_PATH)}
    exec(compile(code, str(ROOT / ENGINE_PATH), "exec"), engine)
    return engine, validate_enrichment(baseline, reference, engine)

def strict_compare(root, reference, engine):
    # This helper is tested with synthetic manifests; the production CLI
    # always loads the fixed Step 893 manifest and pinned Step 892 engine.
    entries = engine["validate_reference"](reference)
    require(all(engine["hex_value"](a["expected_sha256"], 64)
                and engine["hex_value"](a["expected_gnu_build_id"]) for a in entries))
    report = engine["compare"](root, reference)
    artifacts = report["artifacts"]
    require(report["checkpoint_status"] == "REVIEW_REQUIRED"
            and report["phone_operations"] == report["network_requests"] == 0
            and all(report[k] is False for k in RESULT_GATES))
    all_match = (len(artifacts) == 3 and {a["id"] for a in artifacts} == IDENTS
                 and report["comparison_status"] == "ALL_PINNED_REFERENCE_VALUES_MATCH"
                 and all(a["status"] == "MATCH_PINNED_REFERENCE_VALUES"
                         and set(a.get("checks", {})) == CHECKS
                         and all(v is True for v in a["checks"].values())
                         for a in artifacts))
    report["step"] = 894
    report["comparison_status"] = ("ALL_PINNED_REFERENCE_VALUES_MATCH" if all_match else "REVIEW_REQUIRED")
    report["strict_checks_passed"] = sum(v is True for a in artifacts for v in a.get("checks", {}).values())
    report["strict_checks_required"] = 15
    return report

def failure(reference_verified=False):
    return dict(schema_version=1, step=894, scope="offline_local_files_only",
                checkpoint_status="REVIEW_REQUIRED", comparison_status="REVIEW_REQUIRED",
                root_status=("COMPARISON_ERROR" if reference_verified else
                             "NOT_CHECKED_INVALID_OR_UNAVAILABLE_PINNED_REFERENCE"), artifacts=[],
                strict_checks_passed=0, strict_checks_required=15, reference_step=893,
                reference_manifest_git_blob_sha1=REFERENCE_BLOB, reference_manifest_verified=reference_verified,
                installed_vendor_equivalence_proven=False, first_modem_start_proven=False,
                phone_ready=False, phone_operations=0, network_requests=0,
                vendor_execution=False, upload_performed=False)

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", required=True, help="Absolute already-extracted local directory containing vendor/")
    ap.add_argument("--confirm-offline-files", action="store_true", required=True,
                    help="Confirm authorized offline files, not device/control interfaces")
    args = ap.parse_args(argv)
    # A reference failure must stop before the supplied root is opened.
    try:
        engine, reference = load_reference()
    except Exception:
        # No caller path, manifest contents, or arbitrary exception text emitted.
        report = failure()
    else:
        try:
            report = strict_compare(args.root, reference, engine)
            report.update(reference_step=893, reference_manifest_git_blob_sha1=REFERENCE_BLOB,
                          reference_manifest_verified=True)
        except Exception:
            report = failure(reference_verified=True)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["comparison_status"] == "ALL_PINNED_REFERENCE_VALUES_MATCH" else 2

if __name__ == "__main__":
    raise SystemExit(main())
