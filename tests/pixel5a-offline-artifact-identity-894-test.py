#!/usr/bin/env python3
"""Step 894: fail-closed CLI and pinned public-reference regression.

The verifier itself is offline. Only this CI test harness may download three
fixed public references; no private files, phone, vendor execution or upload.
"""
import copy
import importlib.util
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "tools/pixel5a-offline-artifact-identity-894.py"
spec = importlib.util.spec_from_file_location("step894", CLI)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
FIXTURE_PATH = "tests/pixel5a-offline-artifact-identity-892-test.py"
M.pinned_bytes(FIXTURE_PATH, "94b1b88faffc597ef7bc0be18373907fbcd9854f")
F = runpy.run_path(str(ROOT / FIXTURE_PATH))
RAW = F["fixture"](F["note"]())
FETCH_PATH = "tests/pixel5a-public-reference-identity-893.py"
M.pinned_bytes(FETCH_PATH, "59a09d51a4f8235d74d40183dfbb2e494bf32961")
FETCH = runpy.run_path(str(ROOT / FETCH_PATH))["fetch"]

def safety(test, result):
    test.assertEqual(result["step"], 894)
    test.assertEqual(result["checkpoint_status"], "REVIEW_REQUIRED")
    test.assertEqual(result["phone_operations"], 0)
    test.assertEqual(result["network_requests"], 0)
    for k in M.RESULT_GATES:
        test.assertIs(result[k], False)

class StrictFixtures(unittest.TestCase):
    def setUp(self):
        self.engine, self.reference = M.load_reference()
        self.baseline = json.loads(M.pinned_bytes(M.BASELINE_PATH, M.BASELINE_BLOB))
        self.temp = tempfile.TemporaryDirectory(prefix="armada-894-fixtures-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.synthetic = F["synthetic_reference"](RAW)
        for ident, path in self.engine["PATHS"].items():
            p = self.root / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(RAW)

    def compare(self):
        return M.strict_compare(self.root, self.synthetic, self.engine)

    def test_exact_pinned_manifest_and_engine(self):
        self.assertEqual(self.reference["step"], 893)
        self.assertEqual(len(self.reference["artifacts"]), 3)
        self.assertTrue(all(a["expected_sha256"] and a["expected_gnu_build_id"]
                            for a in self.reference["artifacts"]))
        self.assertTrue(all(a["expected_sha256"] is None and a["expected_gnu_build_id"] is None
                            for a in self.baseline["artifacts"]))

    def test_synthetic_full_identity(self):
        r = self.compare()
        self.assertEqual(r["comparison_status"], "ALL_PINNED_REFERENCE_VALUES_MATCH")
        self.assertEqual(r["strict_checks_passed"], 15)
        safety(self, r)

    def test_synthetic_wrong_sha256(self):
        self.synthetic["artifacts"][0]["expected_sha256"] = "0" * 64
        r = self.compare()
        self.assertEqual(r["comparison_status"], "REVIEW_REQUIRED")
        self.assertEqual(r["strict_checks_passed"], 14)

    def test_synthetic_wrong_build_id(self):
        self.synthetic["artifacts"][0]["expected_gnu_build_id"] = "ff" * 20
        r = self.compare()
        self.assertEqual(r["comparison_status"], "REVIEW_REQUIRED")
        self.assertEqual(r["strict_checks_passed"], 14)

    def test_missing_hash_fails_before_compare(self):
        for field in ("expected_sha256", "expected_gnu_build_id"):
            ref = copy.deepcopy(self.synthetic)
            ref["artifacts"][0][field] = None
            with patch.dict(self.engine, {"compare": lambda *_: self.fail("root read attempted")}):
                with self.assertRaises(M.ReferenceError):
                    M.strict_compare(self.root, ref, self.engine)

    def test_changed_metadata_bytes_rejected(self):
        path = self.root / M.REFERENCE_PATH
        path.parent.mkdir(parents=True)
        path.write_bytes(M.pinned_bytes(M.REFERENCE_PATH, M.REFERENCE_BLOB) + b" ")
        with patch.object(M, "ROOT", self.root):
            with self.assertRaises(M.ReferenceError):
                M.pinned_bytes(M.REFERENCE_PATH, M.REFERENCE_BLOB)

    def test_missing_pinned_file_rejected(self):
        with patch.object(M, "ROOT", self.root):
            with self.assertRaises(FileNotFoundError):
                M.pinned_bytes(M.REFERENCE_PATH, M.REFERENCE_BLOB)

    def test_semantic_mismatch_rejected(self):
        for field, value in (("expected_sha256", "0" * 64), ("expected_gnu_build_id", "ff" * 20),
                             ("expected_bytes", 99999), ("public_source_path", "different")):
            ref = copy.deepcopy(self.reference)
            ref["artifacts"][0][field] = value
            with self.assertRaises(M.ReferenceError):
                M.validate_enrichment(self.baseline, ref, self.engine)

    def test_unverified_ci_rejected(self):
        for key, value in (("conclusion", "failure"), ("job_id", 0), ("passed_steps", 111)):
            ref = copy.deepcopy(self.reference)
            ref["ci"][key] = value
            with self.assertRaises(M.ReferenceError):
                M.validate_enrichment(self.baseline, ref, self.engine)

    def test_promoted_runtime_gate_rejected(self):
        for key in ("installed_vendor_equivalence_proven", "first_modem_start_proven", "phone_ready"):
            ref = copy.deepcopy(self.reference)
            ref["verified"][key] = True
            with self.assertRaises(M.ReferenceError):
                M.validate_enrichment(self.baseline, ref, self.engine)

    def test_reference_failure_before_root(self):
        with patch.object(M, "load_reference", side_effect=M.ReferenceError), \
             patch.object(M, "strict_compare", side_effect=AssertionError("root access attempted")) as spy, \
             redirect_stdout(io.StringIO()) as out:
            rc = M.main(["--root", "/dev", "--confirm-offline-files"])
        spy.assert_not_called()
        self.assertEqual(rc, 2)
        result = json.loads(out.getvalue())
        self.assertFalse(result["reference_manifest_verified"])
        self.assertEqual(result["root_status"], "NOT_CHECKED_INVALID_OR_UNAVAILABLE_PINNED_REFERENCE")
        safety(self, result)

    def test_ambiguous_partial_check_cannot_pass(self):
        r = self.engine["compare"](self.root, self.synthetic)
        r["artifacts"][0]["checks"]["sha256"] = None
        with patch.dict(self.engine, {"compare": lambda *_: r}):
            x = self.compare()
        self.assertEqual(x["comparison_status"], "REVIEW_REQUIRED")
        self.assertEqual(x["strict_checks_passed"], 14)

    def test_symlink_rejected(self):
        path = self.root / self.engine["PATHS"]["pm_service"]
        path.unlink()
        path.symlink_to(self.root / self.engine["PATHS"]["mdmdetect"])
        r = self.compare()
        self.assertEqual(r["comparison_status"], "REVIEW_REQUIRED")
        self.assertEqual(r["artifacts"][0]["status"], "UNSAFE_NONREGULAR_OR_SYMLINK")

    def test_cli_confirmation_required(self):
        p = subprocess.run([sys.executable, str(CLI), "--root", str(self.root)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn("reference_manifest_verified", p.stdout)

class PublicReferenceCLI(unittest.TestCase):
    def run_cli(self, root, code):
        p = subprocess.run([sys.executable, str(CLI), "--root", str(root), "--confirm-offline-files"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, code, p.stderr[:500])
        self.assertNotIn(str(root), p.stdout)
        r = json.loads(p.stdout)
        self.assertIs(r["reference_manifest_verified"], True)
        self.assertEqual(r["reference_manifest_git_blob_sha1"], M.REFERENCE_BLOB)
        self.assertEqual(r["reference_step"], 893)
        safety(self, r)
        return r

    def test_real_public_reference_cli_positive_and_negative(self):
        _, reference = M.load_reference()
        with tempfile.TemporaryDirectory(prefix="armada-894-public-reference-") as tmp:
            root = Path(tmp)
            for a in reference["artifacts"]:
                raw = FETCH(a["id"])
                p = root / a["local_path"]
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(raw)
            r = self.run_cli(root, 0)
            self.assertEqual(r["comparison_status"], "ALL_PINNED_REFERENCE_VALUES_MATCH")
            self.assertEqual(r["strict_checks_passed"], 15)
            self.assertTrue(all(a["reference_sha256_status"] == "pinned_comparison"
                                and a["reference_build_id_status"] == "pinned_comparison"
                                and all(v is True for v in a["checks"].values())
                                for a in r["artifacts"]))
            p = root / "vendor/bin/pm-service"
            raw = p.read_bytes()
            p.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            r = self.run_cli(root, 2)
            self.assertEqual(r["comparison_status"], "REVIEW_REQUIRED")
            a = next(a for a in r["artifacts"] if a["id"] == "pm_service")
            self.assertIs(a["checks"]["size"], True)
            self.assertIs(a["checks"]["sha256"], False)
            self.assertIs(a["checks"]["git_blob_sha1"], False)
            p.unlink()
            r = self.run_cli(root, 2)
            self.assertEqual(r["comparison_status"], "REVIEW_REQUIRED")
            self.assertEqual(next(a for a in r["artifacts"] if a["id"] == "pm_service")["status"], "MISSING")
        print("STEP894_PUBLIC_REFERENCE_CLI_POSITIVE_AND_NEGATIVE=PASS")

if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(StrictFixtures)
    synthetic_count = suite.countTestCases()
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(PublicReferenceCLI))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    print("STEP894_STRICT_OFFLINE_CLI=PASS")
    print("STEP894_RESULT_JSON=" + json.dumps(dict(
        step=894, tests_run=result.testsRun, tests_passed=result.testsRun,
        synthetic_and_contract_tests=synthetic_count,
        actual_public_cli_cases=3, public_artifacts_fetched=3,
        required_identity_checks=15, reference_step=893, reference_manifest_blob=M.REFERENCE_BLOB,
        reference_manifest_verified=True, checkpoint_status="REVIEW_REQUIRED",
        private_artifacts_read=0, phone_operations=0, network_requests_by_verifier=0,
        vendor_execution=False, upload_performed=False, installed_vendor_equivalence_proven=False,
        first_modem_start_proven=False, phone_ready=False), sort_keys=True))
