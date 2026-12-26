#!/usr/bin/env python3
"""Step 851: cross-evidence contract for Pixel 5a modem first-start safety.

Reads pinned source-audit JSON and the daily-driver phone manifest only.
This is not an Android, modem, ADB, or device test.
"""
import copy
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "validation"
FILES = {
    "init": "pixel5a-android-init-modem-start-event-graph.json",
    "manager": "pixel5a-android-peripheral-manager-first-start-audit.json",
    "item": "pixel5a-modemsmem-item134-first-start-barrier-audit.json",
    "order": "pixel5a-modem-publication-order-audit.json",
    "phone": "pixel5a-phone-capabilities.json",
}
CORE = {"voice_calls", "sms", "mms", "mobile_data", "emergency_calls", "recovery"}

def load():
    return {name: json.loads((ROOT / path).read_text(encoding="utf-8"))
            for name, path in FILES.items()}

def evaluate(d):
    errors = []
    init, manager, item, order, phone = (
        d["init"], d["manager"], d["item"], d["order"], d["phone"]
    )
    for label, audit in (("init", init), ("manager", manager), ("item", item)):
        if audit.get("schema_version") != 1 or audit.get("hardware_tested") is not False:
            errors.append(label + ":not_source_only")
    if init.get("observed", {}).get("init_has_explicit_wait_for_modemsmem_before_per_mgr") is not False:
        errors.append("init_wait_unverified")
    if init.get("observed", {}).get("modemsmem_completion_to_first_start_edge_proven") is not False:
        errors.append("first_start_edge_unverified")
    if init.get("observed", {}).get("per_mgr_binary_call_graph_inspected") is not False:
        errors.append("manager_binary_callgraph_unverified")
    if init.get("observed", {}).get("ready_props_prove_modemsmem_probe_complete") is not False:
        errors.append("init_ready_property_not_ack")
    events = {x.get("id"): x for x in init.get("events", []) if isinstance(x, dict)}
    for name in ("modemsmem_probe_completed", "item134_payload_published",
                 "modem_pil_first_start"):
        if events.get(name, {}).get("kind") != "unverified_external_event":
            errors.append("unverified_event_reclassified:" + name)
    m = manager.get("observed", {})
    for key in ("peripheral_manager_binary_source_inspected",
                "first_MPSS_start_exact_call_trace_verified",
                "ready_properties_prove_driver_probe_completed",
                "non_destructive_reuse_currently_implemented"):
        if m.get(key) is not False:
            errors.append("manager_boundary:" + key)
    if manager.get("non_destructive_requirements", {}).get("mode") != "requirements_only_not_implemented":
        errors.append("manager_requirement_not_implementation")
    item_observed = item.get("observed", {})
    for key in ("probe_signals_first_modem_start_barrier",
                "android_init_waits_on_item134_ack",
                "item134_modem_consumption_acknowledged",
                "live_radio_recovery_verified"):
        if item_observed.get(key) is not False:
            errors.append("item134_boundary:" + key)
    if item_observed.get("smem_item_number") != 134:
        errors.append("unexpected_smem_item")
    if order.get("classification") != "source_only_no_order_guarantee":
        errors.append("ordering_not_verified")
    missing = set(order.get("not_established", []))
    for fact in ("vendor_item_134_before_mpss_start",
                 "vendor_item_134_publication_completion_or_memory_visibility",
                 "cellular_calls_sms_data_or_modem_boot"):
        if fact not in missing:
            errors.append("unverified_order_fact_missing:" + fact)
    if phone.get("phase") != "source-research" or phone.get("release_ready") is not False:
        errors.append("phone_phase_promoted")
    for gate in ("hardware_testing_authorized", "driver_activation_authorized",
                 "firmware_modification_authorized"):
        if phone.get(gate) is not False:
            errors.append("hardware_gate:" + gate)
    caps = phone.get("capabilities", [])
    by_id = {x.get("id"): x for x in caps if isinstance(x, dict)}
    for cid in sorted(CORE):
        item_cap = by_id.get(cid, {})
        if item_cap.get("status") != "not_tested" or item_cap.get("evidence") != []:
            errors.append("unverified_phone_capability:" + cid)
    return errors

class FirstStartEvidenceContract(unittest.TestCase):
    def setUp(self):
        self.data = load()

    def test_cross_source_current_state(self):
        self.assertEqual(evaluate(self.data), [])

    def test_reject_premature_first_start_claim(self):
        d = copy.deepcopy(self.data)
        d["init"]["observed"]["modemsmem_completion_to_first_start_edge_proven"] = True
        self.assertIn("first_start_edge_unverified", evaluate(d))

    def test_reject_ready_property_as_probe_ack(self):
        d = copy.deepcopy(self.data)
        d["manager"]["observed"]["ready_properties_prove_driver_probe_completed"] = True
        self.assertIn("manager_boundary:ready_properties_prove_driver_probe_completed", evaluate(d))

    def test_reject_assumed_item134_consumer_ack(self):
        d = copy.deepcopy(self.data)
        d["item"]["observed"]["item134_modem_consumption_acknowledged"] = True
        self.assertIn("item134_boundary:item134_modem_consumption_acknowledged", evaluate(d))

    def test_reject_proprietary_binary_inference(self):
        d = copy.deepcopy(self.data)
        d["init"]["observed"]["per_mgr_binary_call_graph_inspected"] = True
        self.assertIn("manager_binary_callgraph_unverified", evaluate(d))

    def test_reject_unverified_call_result(self):
        d = copy.deepcopy(self.data)
        next(x for x in d["phone"]["capabilities"] if x["id"] == "voice_calls")["status"] = "passed"
        self.assertIn("unverified_phone_capability:voice_calls", evaluate(d))

    def test_reject_unapproved_device_activation(self):
        d = copy.deepcopy(self.data)
        d["phone"]["driver_activation_authorized"] = True
        self.assertIn("hardware_gate:driver_activation_authorized", evaluate(d))

if __name__ == "__main__":
    unittest.main()
