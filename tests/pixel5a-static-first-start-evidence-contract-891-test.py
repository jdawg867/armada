#!/usr/bin/env python3
"""Step 891: fail-closed source-only consolidation and observation-plan gate.

Read committed evidence JSON; no network, subprocess, device, or vendor code.
Static findings cannot authorize or substitute for hardware observation.
"""
import copy
import hashlib
import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CONTRACT=ROOT/"validation/pixel5a-static-first-start-evidence-contract-891.json"
REFS={
    "transactions": "validation/pixel5a-peripheral-client-api-transaction-map-885.json",
    "timer_notification": "validation/pixel5a-service-connect-timer-notification-886.json",
    "timer_entry": "validation/pixel5a-timer-callback-entry-validation-887.json",
    "registration": "validation/pixel5a-peripheral-object-registration-888.json",
    "pathname": "validation/pixel5a-discovery-pathname-input-889.json",
    "layout": "validation/pixel5a-discovery-record-layout-890.json",
    "blocker_matrix": "validation/pixel5a-first-start-phone-function-blocker-matrix-852.json",
    "init": "validation/pixel5a-android-init-modem-start-event-graph.json",
    "manager": "validation/pixel5a-android-peripheral-manager-first-start-audit.json",
    "item134": "validation/pixel5a-modemsmem-item134-first-start-barrier-audit.json",
    "publication": "validation/pixel5a-modemsmem-publication-first-request-audit.json",
    "kernel_open": "validation/pixel5a-modem-subsys-char-device-first-start-audit.json",
    "order": "validation/pixel5a-modem-publication-order-audit.json",
    "phone": "validation/pixel5a-phone-capabilities.json"
}
LATE={"transactions":885,"timer_notification":886,"timer_entry":887,
      "registration":888,"pathname":889,"layout":890}
STAGES={"DISCOVERY_LAYOUT":"static_supported","PATHNAME_FIELD":"static_supported",
        "OBJECT_REGISTRATION":"static_candidate","CONNECT_ACK_MAPPING":"static_candidate",
        "CALLBACK_OR_ACK":"static_candidate","CONDITIONAL_OPEN_AND_KERNEL":"static_candidate"}
BLOCKERS={
    "INSTALLED_VENDOR_EQUIVALENCE","ACTUAL_PATH_AND_OBJECT","CALLBACK_ACK_RUNTIME",
    "FIRST_START_REQUESTER","FIRST_START_ORDER","ITEM134_ACK","EXISTING_ITEM_REUSE",
    "MPSS_BEFORE_PUBLICATION","FINAL_VENDOR_BOOT_DTB","VOICE_CALLS","SMS","MOBILE_DATA","ANDROID_RECOVERY"}
PHONE_BLOCKERS={"VOICE_CALLS":"voice_calls","SMS":"sms","MOBILE_DATA":"mobile_data","ANDROID_RECOVERY":"recovery"}
AUTH={"adb","phone_access","smem_read","smem_write","smem_alloc","modem_start",
      "driver_activation","firmware_modification","flash","hardware_testing","release_ready","merge","upstream_submission"}
RUNTIME={"installed_vendor_equivalent","record_contents_proven","object_identity_proven",
         "concrete_pathname_proven","actual_callback_or_ack_proven","successful_open_proven",
         "first_modem_start_proven","smem_item134_owner_proven","smem_item134_order_proven",
         "smem_item134_consumer_ack_proven","non_destructive_reuse_proven","radio_registration_proven","phone_ready"}
FORBIDDEN={
    "adb_or_device_access_in_current_checkpoint","open_or_read_subsystem_character_nodes_including_dev_subsys_modem",
    "open_or_read_unreviewed_driver_control_interfaces","smem_read_or_write_or_alloc",
    "start_stop_restart_services_or_remoteproc","load_unload_drivers_or_enable_pas",
    "reboot_boot_unlock_flash_or_partition_mutation","trigger_callback_or_send_binder_or_qmi_requests",
    "instrument_or_attach_tracer_to_live_vendor_process","modify_init_properties_selinux_or_firmware",
    "place_calls_send_sms_or_generate_cellular_traffic","upload_private_vendor_files_or_unredacted_logs",
    "merge_or_upstream_submission"}
PLAN_STAGES={"OFFLINE_PROVENANCE":"source_only","PASSIVE_EXISTING_OBSERVATIONS":"separate_explicit_approval_required",
             "ORDER_AND_OWNERSHIP_REVIEW":"source_only_requirements",
             "FUTURE_HARDWARE_VALIDATION":"separate_explicit_approval_required"}
REV="908d0c8a70a2e882ad8d30156daf5a633f32ac60"
VENDOR="TheMuppets/proprietary_vendor_google_barbet"
BLOBS={"pm_service":"2bef07a3ab80a58b55156c9d6b419f62a92defc8",
       "mdmdetect":"177f26d5f27dfdc214056e9b26809657dbef7286",
       "peripheral_client":"f7f89cfca6fc660150ff403bde3531885635b2d4"}

def git_blob(raw):
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()

def read_evidence():
    records={};digests={}
    for ident,path in REFS.items():
        raw=(ROOT/path).read_bytes()
        records[ident]=json.loads(raw)
        digests[ident]=git_blob(raw)
    return records,digests

def false_map(value,keys):
    return isinstance(value,dict) and set(value)==keys and all(value[k] is False for k in keys)

def ids_unique(entries,expected):
    return isinstance(entries,list) and all(isinstance(x,dict) for x in entries) and \
           len(entries)==len(expected) and {x.get("id") for x in entries}==set(expected)

def read_path(obj,path):
    for k in path.split("."):
        if not isinstance(obj,dict):return None
        obj=obj.get(k)
    return obj

def evaluate(c,d,hashes):
    errors=[]
    def must(ok,label):
        if not ok:errors.append(label)
    must(c.get("schema_version")==1 and c.get("step")==891 and c.get("status")=="REVIEW_REQUIRED" and
         c.get("phase")=="source-research" and c.get("scope")=="source_only_static_first_start_consolidation_and_read_only_observation_plan","contract_boundary")
    target=c.get("target",{})
    must(target.get("codename")=="barbet" and target.get("soc")=="SM7250" and
         target.get("purpose")=="daily-driver smartphone","target")
    must(false_map(c.get("authorization"),AUTH),"authorization")
    must(false_map(c.get("unverified_runtime"),RUNTIME),"runtime_promotion")
    safety=c.get("safety",{})
    must(safety.get("phone_operations")==0 and type(safety.get("phone_operations")) is int and
         safety.get("smem_operations")==0 and type(safety.get("smem_operations")) is int and
         safety.get("vendor_execution") is False and safety.get("runtime_observation_performed") is False,"operations")
    sources=c.get("source_records",{})
    must(set(sources)==set(REFS)==set(d)==set(hashes),"source_set")
    for ident,path in REFS.items():
        ref=sources.get(ident,{})
        must(ref.get("path")==path and ref.get("git_blob_sha1")==hashes.get(ident),"source_pin:"+ident)
    stages=c.get("static_chain",[])
    must(ids_unique(stages,STAGES),"static_stage_ids")
    for s in stages:
        ident=s.get("id")
        must(s.get("classification")==STAGES.get(ident) and bool(s.get("finding")) and bool(s.get("not_proven")),
             "static_stage_boundary:"+str(ident))
        must(bool(s.get("sources")) and set(s.get("sources",[]))<=set(REFS),"static_stage_sources:"+str(ident))
    blockers=c.get("runtime_blockers",[])
    must(ids_unique(blockers,BLOCKERS),"blocker_ids")
    for b in blockers:
        ident=b.get("id")
        must(b.get("status")==("not_tested" if ident in PHONE_BLOCKERS else "unverified") and
             bool(b.get("evidence_needed")) and bool(b.get("resolution")),"blocker_status:"+str(ident))
        must(bool(b.get("sources")) and set(b.get("sources",[]))<=set(REFS),"blocker_sources:"+str(ident))
    plan=c.get("observation_plan",{})
    must(plan.get("state")=="PLAN_ONLY_NOT_AUTHORIZED","plan_state")
    must(set(plan.get("forbidden_actions",[]))==FORBIDDEN,"forbidden_actions")
    must(bool(plan.get("evidence_rules")),"evidence_rules")
    ps=plan.get("stages",[])
    must(ids_unique(ps,PLAN_STAGES),"plan_stage_ids")
    for p in ps:
        ident=p.get("id")
        must(p.get("authorization")==PLAN_STAGES.get(ident) and bool(p.get("input")) and
             bool(p.get("actions")) and bool(p.get("exit_criteria")),"plan_scope:"+str(ident))

    # Independently recheck pinned source boundaries; digest matching alone
    # cannot legitimize an erroneous runtime promotion.
    for ident,step in LATE.items():
        a=d[ident];v=a.get("verified",{});s=a.get("source",{});ci=a.get("ci",{})
        must(a.get("step")==step and a.get("status")=="REVIEW_REQUIRED" and
             a.get("checkpoint_ci_status")=="PASS" and ci.get("conclusion")=="success" and
             ci.get("passed_steps")==ci.get("total_steps") and ci.get("total_steps",0)>0,
             "late_ci:"+ident)
        must(v.get("blob_verified") is True and v.get("vendor_execution") is False and
             v.get("phone_operations")==0 and
             all(v.get(k) is False for k in ("first_modem_start_proven","pathname_proven","smem_item134_order_proven")),
             "late_boundary:"+ident)
        must(s.get("repository")==VENDOR and s.get("revision")==REV,"vendor_revision:"+ident)
        pins=s.get("binaries",s)
        must(pins.get("pm_service",{}).get("blob_sha1")==BLOBS["pm_service"],"pm_pin:"+ident)
        if ident in ("pathname","layout"):
            must(pins.get("mdmdetect",{}).get("blob_sha1")==BLOBS["mdmdetect"],"mdm_pin:"+ident)
        if ident=="transactions":
            must(pins.get("peripheral_client",{}).get("blob_sha1")==BLOBS["peripheral_client"],"client_pin")
        auth=a.get("safety",{})
        must(auth.get("phone_operations")==0 and all(auth.get(k) is False for k in
            ("adb","smem_read","smem_write","vendor_execution","modem_activation","flashing","merge","upstream_submission")),
            "late_safety:"+ident)

    v=d["layout"]["verified"];layout=v["buffer_layout"]
    summary=c.get("static_summary",{})
    expected=dict(pinned_public_vendor_revision=REV,buffer_bytes=layout["total_buffer_bytes"],
                  header_bytes=layout["header_bytes"],record_stride=layout["record_stride_bytes"],
                  groups=[layout["group0"],layout["group1"]],name_record_offset=4,path_record_offset=68,
                  path_object_offset=16,timer_object_offset=176,list_payload_offset=16,
                  connect_transaction=3,ack_transaction=5,conditional_open_site="0xab1c")
    must(summary==expected,"static_summary")
    must(layout==dict(total_buffer_bytes=10808,header_bytes=8,record_stride_bytes=900,
                      group0={"offset":8,"capacity":4},group1={"offset":3608,"capacity":8},
                      name_field_offset=4,path_field_offset=68),"layout")
    must(v.get("static_record_arithmetic_verified") is True and v.get("actual_record_contents_proven") is False
         and v.get("runtime_identity_proven") is False,"layout_boundary")
    arithmetic=v["provider_record_arithmetic"]
    must(len(arithmetic)==3 and [(x["record_base_offset"],x["count_guard_limit"]) for x in arithmetic]==[(8,4),(3608,8),(8,4)]
         and all(x["multiply_add"]["op"]=="SMADDL" and 900 in x["constant_candidates"][x["stride_operand"]]
                 for x in arithmetic),"record_arithmetic")
    frames=v["service_cfg_frame_slices"]
    must(len(frames)==4 and all(x["modeled_discovery_dominates_target"] is True and
         x["recognized_fixed_frame_candidate"] is True and x["stack_pointer_changes_on_slice"]==[]
         and x["exhaustive_stack_effects_proven"] is False for x in frames),"frame_boundary")

    v=d["pathname"]["verified"]
    calls=v["string8_setto_candidates"]
    must(len(calls)==2 and [(x["destination_object_offset_candidates"],x["affine_origin_candidates"]["1"]) for x in calls]==
         [([0],[{"offset":4,"root":"entry_x1"}]),([16],[{"offset":68,"root":"entry_x1"}])],"setto_offsets")
    formats=v["provider_formatter_candidates"]
    must(len(formats)==2 and all(x["affine_origin_candidates"]["0"]==[{"offset":68,"root":"entry_x0"}] and
         any(y["string"]=="/dev/subsys_%s" for y in x["string_materializations"]) for x in formats),"formatter_offsets")
    must(v.get("actual_record_contents_proven") is False and v.get("target_string8_abi_proven") is False,"pathname_boundary")

    v=d["registration"]["verified"]
    must(v["registration_payload_base_offsets"]==[0] and all(x["outer_payload"]["offset"]==16
         for x in v["connect_ack_lookup_candidates"]) and len(v["connect_ack_lookup_candidates"])==2,
         "registration_layout")
    must(v.get("live_registration_proven") is False and v.get("object_alias_proven") is False,"registration_boundary")
    v=d["timer_entry"]["verified"]
    must(len(v["timer_use_field_candidates"])==3 and all(x["load"]["offset"]==176 for x in v["timer_use_field_candidates"]),
         "timer_field")
    must(v["conditional_open_site"]=={"site":"0xab1c","symbol":"__open_2"} and
         all(x["runtime_feasibility_proven"] is False for x in v["conditional_cfg_witnesses"].values()),
         "open_boundary")
    must(v.get("actual_timer_firing_proven") is False and v.get("actual_acknowledgement_proven") is False and
         v.get("open_success_proven") is False,"timer_runtime_boundary")
    v=d["transactions"]["verified"]
    slots={x["offset"]:x for x in v["slot_mapping"]}
    must(slots[48]["candidate_transaction_codes"]==[3] and slots[48]["service_target"]=="0x6808" and
         slots[64]["candidate_transaction_codes"]==[5] and slots[64]["service_target"]=="0x6b88" and
         v.get("actual_virtual_dispatch_proven") is False,"transaction_mapping")

    # Keep the prior blocker matrix and real phone manifest unchanged.
    original=d["blocker_matrix"]
    must(original.get("status")=="REVIEW_REQUIRED" and
         {e["id"] for e in original["blocking_requirements"]}<=BLOCKERS and
         all(x is False for x in original["authorization"].values()),"original_matrix")
    negative_fields={
        "init":("observed.modemsmem_completion_to_first_start_edge_proven","observed.ready_props_prove_modemsmem_probe_complete"),
        "manager":("observed.first_MPSS_start_exact_call_trace_verified","observed.non_destructive_reuse_currently_implemented"),
        "item134":("observed.item134_modem_consumption_acknowledged","observed.probe_signals_first_modem_start_barrier"),
        "publication":("observed.correct_item134_existing_owner_and_reinit_policy_known","observed.MPSS_start_after_item134_population_proven"),
        "kernel_open":("observed.per_mgr_binary_actually_opens_subsys_modem","observed.live_first_firmware_start_trace_captured"),
    }
    for ident,fields in negative_fields.items():
        for field in fields:must(read_path(d[ident],field) is False,"original_runtime:"+ident+":"+field)
    must(read_path(d["kernel_open"],"observed.character_open_may_trigger_initial_subsystem_powerup") is True,
         "subsystem_open_safety")
    must(d["order"].get("classification")=="source_only_no_order_guarantee" and
         d["order"].get("hardware_verified") is False and all(x is False for x in d["order"]["authorization"].values()),
         "publication_order")
    phone=d["phone"]
    must(phone.get("phase")=="source-research" and phone.get("purpose")=="daily-driver smartphone" and
         all(phone.get(k) is False for k in ("hardware_testing_authorized","driver_activation_authorized",
                                           "firmware_modification_authorized","release_ready")),"phone_gate")
    must(len(phone.get("capabilities",[]))>0 and all(x.get("status")=="not_tested" and x.get("evidence")==[]
         for x in phone.get("capabilities",[])),"phone_capabilities")
    return errors

class EvidenceGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original=json.loads(CONTRACT.read_text(encoding="utf-8"))
        cls.data,cls.hashes=read_evidence()

    def setUp(self):self.c=copy.deepcopy(self.original)
    def check(self):return evaluate(self.c,self.data,self.hashes)

    def test_current_contract(self):self.assertEqual(self.check(),[])
    def test_reject_runtime_promotion(self):
        self.c["unverified_runtime"]["first_modem_start_proven"]=True
        self.assertIn("runtime_promotion",self.check())
    def test_reject_device_authorization(self):
        self.c["authorization"]["phone_access"]=True
        self.assertIn("authorization",self.check())
    def test_reject_missing_blocker(self):
        self.c["runtime_blockers"].pop()
        self.assertIn("blocker_ids",self.check())
    def test_reject_early_voice_pass(self):
        next(x for x in self.c["runtime_blockers"] if x["id"]=="VOICE_CALLS")["status"]="passed"
        self.assertIn("blocker_status:VOICE_CALLS",self.check())
    def test_reject_subsystem_open(self):
        self.c["observation_plan"]["forbidden_actions"].remove("open_or_read_subsystem_character_nodes_including_dev_subsys_modem")
        self.assertIn("forbidden_actions",self.check())
    def test_reject_unapproved_observation(self):
        next(s for s in self.c["observation_plan"]["stages"] if s["id"]=="PASSIVE_EXISTING_OBSERVATIONS")["authorization"]="source_only"
        self.assertIn("plan_scope:PASSIVE_EXISTING_OBSERVATIONS",self.check())
    def test_reject_unpinned_source(self):
        self.c["source_records"]["layout"]["git_blob_sha1"]="0"*40
        self.assertIn("source_pin:layout",self.check())
    def test_reject_modified_record_geometry(self):
        self.c["static_summary"]["record_stride"]=901
        self.assertIn("static_summary",self.check())
    def test_reject_static_to_runtime_classification(self):
        self.c["static_chain"][0]["classification"]="runtime_verified"
        self.assertIn("static_stage_boundary:DISCOVERY_LAYOUT",self.check())
    def test_reject_source_modem_claim(self):
        d=copy.deepcopy(self.data);d["pathname"]["verified"]["first_modem_start_proven"]=True
        self.assertIn("late_boundary:pathname",evaluate(self.c,d,self.hashes))
    def test_reject_inferred_item134_ack(self):
        d=copy.deepcopy(self.data);d["item134"]["observed"]["item134_modem_consumption_acknowledged"]=True
        self.assertIn("original_runtime:item134:observed.item134_modem_consumption_acknowledged",evaluate(self.c,d,self.hashes))
    def test_reject_phone_capability_promotion(self):
        d=copy.deepcopy(self.data);d["phone"]["capabilities"][0]["status"]="passed"
        self.assertIn("phone_capabilities",evaluate(self.c,d,self.hashes))
    def test_reject_open_trigger_denial(self):
        d=copy.deepcopy(self.data);d["kernel_open"]["observed"]["character_open_may_trigger_initial_subsystem_powerup"]=False
        self.assertIn("subsystem_open_safety",evaluate(self.c,d,self.hashes))

if __name__=="__main__":
    r=unittest.main(exit=False).result
    if not r.wasSuccessful():raise SystemExit(1)
    print("STEP891_CONSOLIDATION=PASS")
    print("STEP891_RESULT_JSON="+json.dumps(dict(step=891,source_records=len(REFS),static_chain_stages=len(STAGES),
        remaining_blockers=len(BLOCKERS),plan_stages=len(PLAN_STAGES),negative_test_count=r.testsRun-1,
        tests_run=r.testsRun,tests_passed=r.testsRun,
        observation_plan_authorized=False,phone_operations=0,vendor_execution=False,
        first_modem_start_proven=False,phone_ready=False),sort_keys=True))
