#!/usr/bin/env python3
"""Step 847: ensure research-only status cannot silently become daily-driver readiness.

Reads only the committed Pixel 5a capability manifest. No device, ADB,
firmware, modem, network, or kernel operations.
"""
import copy
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "validation/pixel5a-phone-capabilities.json"
CORE = {"voice_calls", "sms", "mms", "mobile_data", "emergency_calls", "recovery"}
EXPECTED = {
    "voice_calls", "sms", "mms", "mobile_data", "emergency_calls",
    "wifi", "bluetooth", "gnss", "touchscreen", "display", "audio",
    "cameras", "battery_charging", "suspend_resume", "sensors",
    "fingerprint", "nfc", "notifications", "recovery",
}
PROHIBITED_GATES = (
    "hardware_testing_authorized",
    "driver_activation_authorized",
    "firmware_modification_authorized",
    "release_ready",
)

def evaluate(document):
    errors = []
    if (document.get("schema_version"), document.get("codename"),
        document.get("soc"), document.get("purpose")) != (
            1, "barbet", "SM7250", "daily-driver smartphone"):
        errors.append("wrong-device-or-purpose")
    if document.get("phase") != "source-research":
        errors.append("research-stage-must-not-be-promoted-implicitly")
    for name in PROHIBITED_GATES:
        if document.get(name) is not False:
            errors.append("unsafe-gate:" + name)
    items = document.get("capabilities")
    if not isinstance(items, list):
        return errors + ["invalid-capabilities"]
    by_id = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            errors.append("invalid-capability-item")
            continue
        ident = item["id"]
        if ident in by_id:
            errors.append("duplicate:" + ident)
        by_id[ident] = item
        if item.get("status") != "not_tested":
            errors.append("unverified-capability:" + ident)
        if item.get("evidence") != []:
            errors.append("hardware-evidence-not-collected:" + ident)
        if not isinstance(item.get("requirement"), str) or not item["requirement"].strip():
            errors.append("missing-requirement:" + ident)
        if item.get("mandatory") is not (ident not in {"fingerprint", "nfc"}):
            errors.append("mandatory-classification:" + ident)
    if set(by_id) != EXPECTED:
        errors.append("capability-set-drift")
    if not CORE.issubset(by_id):
        errors.append("missing-phone-or-recovery-gate")
    return errors

class PhoneFunctionSourceOnly(unittest.TestCase):
    def setUp(self):
        self.document = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def test_reviewed_source_only_manifest(self):
        self.assertEqual(evaluate(self.document), [])

    def test_reject_unverified_calls_pass(self):
        change = copy.deepcopy(self.document)
        next(x for x in change["capabilities"] if x["id"] == "voice_calls")["status"] = "passed"
        self.assertIn("unverified-capability:voice_calls", evaluate(change))

    def test_reject_release_promotion(self):
        change = copy.deepcopy(self.document)
        change["release_ready"] = True
        self.assertIn("unsafe-gate:release_ready", evaluate(change))

    def test_reject_firmware_or_driver_activation(self):
        for gate in ("firmware_modification_authorized", "driver_activation_authorized"):
            with self.subTest(gate=gate):
                change = copy.deepcopy(self.document)
                change[gate] = True
                self.assertIn("unsafe-gate:" + gate, evaluate(change))

    def test_reject_emergency_call_claim(self):
        change = copy.deepcopy(self.document)
        next(x for x in change["capabilities"] if x["id"] == "emergency_calls")["status"] = "passed"
        self.assertIn("unverified-capability:emergency_calls", evaluate(change))

    def test_reject_recovery_gate_removal(self):
        change = copy.deepcopy(self.document)
        change["capabilities"] = [x for x in change["capabilities"] if x["id"] != "recovery"]
        self.assertIn("missing-phone-or-recovery-gate", evaluate(change))

    def test_reject_unverified_fabricated_evidence(self):
        change = copy.deepcopy(self.document)
        next(x for x in change["capabilities"] if x["id"] == "sms")["evidence"] = ["not-a-device-test"]
        self.assertIn("hardware-evidence-not-collected:sms", evaluate(change))

if __name__ == "__main__":
    unittest.main()
