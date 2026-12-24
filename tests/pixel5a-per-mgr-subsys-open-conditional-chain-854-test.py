#!/usr/bin/env python3
"""Step 854: fail-closed provenance of conditional peripheral-manager modem path.

All data are local committed, source-only records. No device/kernel operations.
"""
import copy
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "validation"

def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))

def validate(audit, older, identity, graph, barrier):
    problems = []
    src = audit.get("sources", {})
    kernel = src.get("kernel", {})
    android = src.get("android", {})
    sources = older.get("sources", {})
    for key in ("commit", "path", "blob"):
        if kernel.get(key) != sources.get("kernel", {}).get(key):
            problems.append("kernel_source_mismatch:" + key)
    for key, old_key in (("commit", "commit"), ("init_path", "init_path"),
                         ("init_blob", "init_blob")):
        if android.get(key) != sources.get("android", {}).get(old_key):
            problems.append("android_source_mismatch:" + key)
    observed = audit.get("observed_source_edges", [])
    proven = {(e.get("from"), e.get("to"), e.get("kind")) for e in observed}
    expected = {
        ("persist.vendor.modem.esim.reset=done", "vendor.per_mgr", "explicit_init_start"),
        ("persist.vendor.modem.esim.reset=noneed", "vendor.per_mgr", "explicit_init_start"),
        ("sys.boot_completed=1", "vendor.per_mgr", "explicit_init_start"),
        ("init.svc.vendor.per_mgr=running", "per_proxy", "explicit_init_start"),
        ("subsys_device_open", "subsystem_get_with_fwname", "kernel_function_call"),
        ("subsys_device_close", "subsystem_put", "kernel_function_call"),
    }
    if proven != expected or len(observed) != len(expected):
        problems.append("unsupported_or_missing_source_edge")
    if any(not e.get("evidence") for e in observed):
        problems.append("missing_source_anchor")
    conditional = audit.get("conditional_path", {})
    expected_identity = identity.get("observed", {})
    if conditional.get("binary") != expected_identity.get("per_mgr_binary") or (
        conditional.get("candidate_device") != expected_identity.get("modem_node")):
        problems.append("binary_device_identity_mismatch")
    if conditional.get("start_service") != graph.get("observed", {}).get("per_mgr_binary", "").replace("/vendor/bin/pm-service", "vendor.per_mgr"):
        problems.append("service_identity_mismatch")
    if conditional.get("kernel_open_handler") != "subsys_device_open" or (
        conditional.get("kernel_get_call") != "subsystem_get_with_fwname"):
        problems.append("kernel_call_mismatch")
    if conditional.get("kernel_release_handler") != "subsys_device_close" or (
        conditional.get("kernel_put_call") != "subsystem_put"):
        problems.append("kernel_close_mismatch")
    for flag in ("proprietary_binary_open_proven", "proprietary_first_start_caller_identified",
                 "device_access_proven", "real_modem_started",
                 "SMEM_item134_ready_before_first_start_proven"):
        if conditional.get(flag) is not False:
            problems.append("unsupported_runtime_claim:" + flag)
    if conditional.get("kernel_open_is_potential_start") is not True:
        problems.append("lost_kernel_open_potential")
    for key in ("per_mgr_binary_actually_opens_subsys_modem", "live_first_firmware_start_trace_captured"):
        if older.get("observed", {}).get(key) is not False:
            problems.append("historical_source_scope_changed:" + key)
    if barrier.get("observed", {}).get("probe_signals_first_modem_start_barrier") is not False:
        problems.append("smem_barrier_scope_changed")
    pending = {(e.get("from"), e.get("to")) for e in audit.get("unverified_edges", [])}
    if pending != {
        ("pm-service", "/dev/subsys_modem"),
        ("modemsmem_probe_completed", "first_modem_start"),
        ("SMEM_item134_published", "MPSS_item134_consumer_ack"),
    }:
        problems.append("missing_conditional_edge")
    if audit.get("status") != "REVIEW_REQUIRED" or audit.get("hardware_tested") is not False:
        problems.append("status_or_hardware_claim")
    for key in ("adb", "phone_access", "device_open", "smem_read", "smem_write",
                "modem_start", "flash", "release", "merge"):
        if audit.get("safety", {}).get(key) is not False:
            problems.append("unsafe_authorization:" + key)
    return problems

class ConditionalChain(unittest.TestCase):
    def setUp(self):
        self.audit = read("pixel5a-per-mgr-subsys-open-conditional-chain-854.json")
        self.older = read("pixel5a-modem-subsys-char-device-first-start-audit.json")
        self.identity = read("pixel5a-peripheral-manager-init-identity-audit.json")
        self.graph = read("pixel5a-android-init-modem-start-event-graph.json")
        self.barrier = read("pixel5a-modemsmem-item134-first-start-barrier-audit.json")
    def check(self, audit):
        return validate(audit, self.older, self.identity, self.graph, self.barrier)
    def test_committed_source_only_chain(self):
        self.assertEqual(self.check(self.audit), [])
    def test_reject_binary_open_claim(self):
        c = copy.deepcopy(self.audit)
        c["conditional_path"]["proprietary_binary_open_proven"] = True
        self.assertIn("unsupported_runtime_claim:proprietary_binary_open_proven", self.check(c))
    def test_reject_unproven_device_edge(self):
        c = copy.deepcopy(self.audit)
        c["observed_source_edges"].append({"from":"pm-service","to":"/dev/subsys_modem","kind":"kernel_function_call","evidence":"speculation"})
        self.assertIn("unsupported_or_missing_source_edge", self.check(c))
    def test_reject_item134_ack_claim(self):
        c = copy.deepcopy(self.audit)
        c["unverified_edges"].pop()
        self.assertIn("missing_conditional_edge", self.check(c))
    def test_reject_source_drift(self):
        c = copy.deepcopy(self.audit)
        c["sources"]["kernel"]["blob"] = "unverified"
        self.assertIn("kernel_source_mismatch:blob", self.check(c))
    def test_reject_device_access(self):
        c = copy.deepcopy(self.audit)
        c["safety"]["device_open"] = True
        self.assertIn("unsafe_authorization:device_open", self.check(c))

if __name__ == "__main__":
    unittest.main()
