#!/usr/bin/env python3
"""Step 859: pinned static ELF evidence cannot be promoted to device behavior."""
import copy
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "validation"
PATH = ROOT / "pixel5a-mdmdetect-subsys-path-static-evidence-859.json"

def verify(doc):
    errors = []
    v = doc.get("vendor", {})
    if (v.get("repository"), v.get("commit")) != (
        "TheMuppets/proprietary_vendor_google_barbet",
        "908d0c8a70a2e882ad8d30156daf5a633f32ac60"):
        errors.append("vendor_pin")
    lib = v.get("mdmdetect", {})
    if (lib.get("blob"), lib.get("bytes"), lib.get("subsys_format_string")) != (
        "177f26d5f27dfdc214056e9b26809657dbef7286", 19456,
        "/dev/subsys_%s"):
        errors.append("mdmdetect_blob_or_format")
    client = v.get("peripheral_client", {})
    if (client.get("blob"), client.get("bytes"), client.get("depends_on_libmdmdetect")) != (
        "f7f89cfca6fc660150ff403bde3531885635b2d4", 81320, True):
        errors.append("client_blob_or_dependency")
    evidence = doc.get("conclusions", {})
    for name in ("public_elf_hashes_verified", "mdmdetect_contains_subsystem_device_format",
                 "format_can_represent_subsys_modem"):
        if evidence.get(name) is not True:
            errors.append("missing_static_evidence:" + name)
    for name in ("format_used_for_actual_open_proven", "pm_service_first_open_proven",
                 "peripheral_client_first_open_proven", "mdmdetect_called_with_modem_argument_proven",
                 "matching_android_12l_vendor_build_proven",
                 "smem_item134_published_before_start_proven", "live_voice_sms_data_proven"):
        if evidence.get(name) is not False:
            errors.append("unproven_runtime_or_revision:" + name)
    if (lib.get("exact_subsys_modem_string") is not False or
            client.get("exact_subsys_modem_string") is not False):
        errors.append("exact_path_not_observed")
    if doc.get("status") != "REVIEW_REQUIRED" or doc.get("hardware_tested") is not False:
        errors.append("unsafe_status")
    if doc.get("ci_source", {}).get("run_id") != 51489775992:
        errors.append("incorrect_ci_provenance")
    for key in ("adb", "device_access", "vendor_binary_execution", "smem_read",
                "smem_write", "modem_start", "flash", "merge", "upstream_submission"):
        if doc.get("safety", {}).get(key) is not False:
            errors.append("unsafe:" + key)
    return errors

class PathEvidence(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(PATH.read_text(encoding="utf-8"))
    def test_source_only_claims(self):
        self.assertEqual(verify(self.doc), [])
    def test_reject_first_open_claim(self):
        d = copy.deepcopy(self.doc)
        d["conclusions"]["pm_service_first_open_proven"] = True
        self.assertIn("unproven_runtime_or_revision:pm_service_first_open_proven", verify(d))
    def test_reject_fake_exact_path(self):
        d = copy.deepcopy(self.doc)
        d["vendor"]["mdmdetect"]["exact_subsys_modem_string"] = True
        self.assertIn("exact_path_not_observed", verify(d))
    def test_reject_revision_equivalence(self):
        d = copy.deepcopy(self.doc)
        d["conclusions"]["matching_android_12l_vendor_build_proven"] = True
        self.assertIn("unproven_runtime_or_revision:matching_android_12l_vendor_build_proven", verify(d))
    def test_reject_unsafe_modem_start(self):
        d = copy.deepcopy(self.doc)
        d["safety"]["modem_start"] = True
        self.assertIn("unsafe:modem_start", verify(d))

if __name__ == "__main__":
    unittest.main()
