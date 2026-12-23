#!/usr/bin/env python3
"""Step 852: traceability matrix must reflect committed source-only evidence."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "validation/pixel5a-first-start-phone-function-blocker-matrix-852.json"
EXPECTED = {
    "FIRST_START_REQUESTER", "FIRST_START_ORDER", "ITEM134_ACK",
    "EXISTING_ITEM_REUSE", "MPSS_BEFORE_PUBLICATION",
    "VOICE_CALLS", "SMS", "MOBILE_DATA", "ANDROID_RECOVERY",
}

def check(matrix, root=ROOT):
    failures = []
    if matrix.get("schema_version") != 1 or matrix.get("status") != "REVIEW_REQUIRED":
        failures.append("review_required_status")
    if matrix.get("codename") != "barbet" or matrix.get("scope") != "source_only_modem_first_start_and_phone_function_traceability":
        failures.append("source_scope")
    entries = matrix.get("blocking_requirements", [])
    ids = [x.get("id") for x in entries]
    if len(ids) != len(set(ids)) or set(ids) != EXPECTED:
        failures.append("blocker_identifiers")
    allowed = set(matrix.get("source_evidence", []))
    for path in allowed:
        if not path.startswith("validation/") or not (root / path).is_file():
            failures.append("missing_evidence_source:" + path)
    for item in entries:
        ident = item.get("id", "")
        basis = item.get("basis")
        if basis not in allowed:
            failures.append(ident + ":basis_unlisted")
            continue
        source = json.loads((root / basis).read_text(encoding="utf-8"))
        if not item.get("next_source_only_action"):
            failures.append(ident + ":missing_next_action")
        if "field" in item:
            field = item["field"].split(".")
            val = source
            for key in field:
                if not isinstance(val, dict):
                    val = None
                    break
                val = val.get(key)
            if val is not item.get("expected") or item.get("status") != "unverified":
                failures.append(ident + ":source_mismatch")
        else:
            cap = next((x for x in source.get("capabilities", [])
                        if x.get("id") == item.get("capability")), None)
            if cap is None or cap.get("status") != "not_tested" or cap.get("evidence") != [] or item.get("status") != "not_tested":
                failures.append(ident + ":capability_promoted")
    a = matrix.get("authorization", {})
    for key in ("adb", "phone_access", "modem_start", "smem_write", "flash", "upstream_submission", "merge"):
        if a.get(key) is not False:
            failures.append("unsafe_authorization:" + key)
    return failures

class BlockerMatrixTests(unittest.TestCase):
    def setUp(self):
        self.matrix = json.loads(MATRIX.read_text(encoding="utf-8"))

    def test_grounded_matrix(self):
        self.assertEqual(check(self.matrix), [])

    def test_fail_unsafe_release(self):
        self.matrix["authorization"]["flash"] = True
        self.assertIn("unsafe_authorization:flash", check(self.matrix))

    def test_fail_claimed_proven_order(self):
        e = next(x for x in self.matrix["blocking_requirements"] if x["id"] == "FIRST_START_ORDER")
        e["expected"] = True
        self.assertIn("FIRST_START_ORDER:source_mismatch", check(self.matrix))

    def test_fail_fabricated_call_success(self):
        e = next(x for x in self.matrix["blocking_requirements"] if x["id"] == "VOICE_CALLS")
        e["status"] = "passed"
        self.assertIn("VOICE_CALLS:capability_promoted", check(self.matrix))

    def test_fail_deleted_blocker(self):
        self.matrix["blocking_requirements"].pop()
        self.assertIn("blocker_identifiers", check(self.matrix))

if __name__ == "__main__":
    unittest.main()
