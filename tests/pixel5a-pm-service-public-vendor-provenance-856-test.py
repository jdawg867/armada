#!/usr/bin/env python3
"""Step 856: public vendor blob metadata is NOT proof of a modem call path.

Offline JSON-only regression: no binary download, execution, ADB or device work.
"""
import copy
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "validation"
AUDIT = ROOT / "pixel5a-pm-service-public-vendor-blob-provenance-856.json"

def inspect(audit):
    errors = []
    v = audit.get("public_vendor_source", {})
    if (v.get("repository"), v.get("branch"), v.get("commit")) != (
        "TheMuppets/proprietary_vendor_google_barbet",
        "lineage-24.0",
        "908d0c8a70a2e882ad8d30156daf5a633f32ac60"):
        errors.append("vendor_pin_changed")
    for name, path, blob, size in (
        ("pm_service", "proprietary/vendor/bin/pm-service",
         "2bef07a3ab80a58b55156c9d6b419f62a92defc8", 58560),
        ("pm_proxy", "proprietary/vendor/bin/pm-proxy",
         "54a8e57f12d4f901d306126e4f17bf3d1d438829", 15848),
    ):
        entry = v.get(name, {})
        if (entry.get("path"), entry.get("git_blob"),
            entry.get("size_bytes"), entry.get("mode")) != (
                path, blob, size, "100755"):
            errors.append(name + "_git_metadata_drift")
        if not re.fullmatch(r"[a-f0-9]{40}", str(entry.get("git_blob"))):
            errors.append(name + "_invalid_blob")
    source = audit.get("existing_pinned_android", {})
    if (source.get("commit"), source.get("pm_service"), source.get("pm_proxy")) != (
        "9fdf5ccfc9dd1ca22ca4ea657e414cb35e95b770",
        "/vendor/bin/pm-service", "/vendor/bin/pm-proxy"):
        errors.append("pinned_android_drift")
    prior = json.loads((ROOT / "pixel5a-per-mgr-subsys-open-conditional-chain-854.json").read_text())
    if (prior.get("conditional_path", {}).get("proprietary_binary_open_proven") is not False
        or prior.get("conditional_path", {}).get("real_modem_started") is not False):
        errors.append("previous_runtime_claim")
    findings = audit.get("findings", {})
    for key in ("public_barbet_pm_service_blob_located", "public_barbet_pm_proxy_blob_located"):
        if findings.get(key) is not True:
            errors.append("missing_public_blob:" + key)
    for key in ("matching_vendor_build_proven",
                "pm_service_machine_code_inspected", "pm_service_opens_subsys_modem_proven",
                "pm_proxy_call_path_inspected", "first_modem_start_requester_identified",
                "SMEM_134_publication_before_first_start_proven", "phone_telephony_verified"):
        if findings.get(key) is not False:
            errors.append("unproven_runtime_or_build_claim:" + key)
    if audit.get("status") != "REVIEW_REQUIRED" or audit.get("hardware_tested") is not False:
        errors.append("review_or_hardware_claim")
    for key in ("adb", "phone_access", "device_open", "modem_start",
                "smem_read", "smem_write", "flash", "merge"):
        if audit.get("safety", {}).get(key) is not False:
            errors.append("unsafe:" + key)
    return errors

class PublicBlobBoundary(unittest.TestCase):
    def setUp(self):
        self.a = json.loads(AUDIT.read_text())
    def test_pinned_public_blob_metadata(self):
        self.assertEqual(inspect(self.a), [])
    def test_reject_matching_build_assumption(self):
        b = copy.deepcopy(self.a)
        b["findings"]["matching_vendor_build_proven"] = True
        self.assertIn("unproven_runtime_or_build_claim:matching_vendor_build_proven", inspect(b))
    def test_reject_proprietary_open_assumption(self):
        b = copy.deepcopy(self.a)
        b["findings"]["pm_service_opens_subsys_modem_proven"] = True
        self.assertIn("unproven_runtime_or_build_claim:pm_service_opens_subsys_modem_proven", inspect(b))
    def test_reject_binary_sha_drift(self):
        b = copy.deepcopy(self.a)
        b["public_vendor_source"]["pm_service"]["git_blob"] = "0" * 40
        self.assertIn("pm_service_git_metadata_drift", inspect(b))
    def test_reject_runtime_start_claim(self):
        b = copy.deepcopy(self.a)
        b["findings"]["first_modem_start_requester_identified"] = True
        self.assertIn("unproven_runtime_or_build_claim:first_modem_start_requester_identified", inspect(b))
    def test_reject_phone_access(self):
        b = copy.deepcopy(self.a)
        b["safety"]["phone_access"] = True
        self.assertIn("unsafe:phone_access", inspect(b))

if __name__ == "__main__":
    unittest.main()
