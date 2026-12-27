#!/usr/bin/env python3
"""Step 892 synthetic fixtures only; no vendor ELF or device access."""
import copy
import hashlib
import json
import os
import runpy
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
T=runpy.run_path(str(ROOT/"tools/pixel5a-offline-artifact-identity-892.py"))
COMPARE=T["compare"];PARSE=T["parse_elf"];GIT=T["git_blob"];PATHS=T["PATHS"]
MAX_BYTES=T["MAX_BYTES"];EXPECTED=T["ELF_EXPECT"];ERR=T["IntakeError"]
REFERENCE=ROOT/"validation/pixel5a-offline-artifact-reference-892.json"
BUILD_ID=bytes(range(20))
MARKER=b"synthetic-fixture-only"

def note(desc=BUILD_ID):
    return struct.pack("<III",4,len(desc),3)+b"GNU\0"+desc+b"\0"*((-len(desc))%4)

def fixture(notes=None,arch=183,via_section=False):
    ident=b"\x7fELF\x02\x01\x01"+b"\0"*9
    has=notes is not None
    pieces=[]
    if has and via_section:
        phoff=0;phnum=0;phsize=0;shoff=64;shnum=2;shsize=64
        pieces=[b"\0"*64,struct.pack("<IIQQQQIIQQ",0,7,0,0,192,len(notes),0,0,4,0),notes]
    elif has:
        phoff=64;phnum=1;phsize=56;shoff=0;shnum=0;shsize=0
        pieces=[struct.pack("<IIQQQQQQ",4,4,120,0,0,len(notes),len(notes),4),notes]
    else:
        phoff=0;phnum=0;phsize=0;shoff=0;shnum=0;shsize=0
    header=struct.pack("<16sHHIQQQIHHHHHH",ident,3,arch,1,0,phoff,shoff,0,64,phsize,phnum,shsize,shnum,0)
    return header+b"".join(pieces)+MARKER

def synthetic_reference(raw,sha=True,build=True):
    return dict(schema_version=1,artifacts=[
        dict(id=k,local_path=p,expected_bytes=len(raw),expected_git_blob_sha1=GIT(raw),
             expected_sha256=hashlib.sha256(raw).hexdigest() if sha else None,
             expected_gnu_build_id=BUILD_ID.hex() if build else None,expected_elf=EXPECTED)
        for k,p in PATHS.items()])

def status(report,ident="pm_service"):
    return next(x for x in report["artifacts"] if x["id"]==ident)

class SyntheticFixtures(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="armada-892-fixtures-")
        self.root=Path(self.temp.name)/"offline"
        self.root.mkdir()
        self.raw=fixture(note())
        self.ref=synthetic_reference(self.raw)
    def tearDown(self):self.temp.cleanup()

    def put(self,ident,data=None):
        f=self.root/PATHS[ident]
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_bytes(self.raw if data is None else data)
        return f

    def all(self,data=None):
        for ident in PATHS:self.put(ident,data)

    def run_compare(self,ref=None):
        return COMPARE(self.root,self.ref if ref is None else ref)

    def test_all_matching(self):
        self.all()
        r=self.run_compare()
        self.assertEqual(r["comparison_status"],"ALL_PINNED_REFERENCE_VALUES_MATCH")
        self.assertEqual(r["checkpoint_status"],"REVIEW_REQUIRED")
        self.assertTrue(all(x["status"]=="MATCH_PINNED_REFERENCE_VALUES" for x in r["artifacts"]))
        self.assertTrue(all(all(v is True for v in x["checks"].values()) for x in r["artifacts"]))
        for key in ("installed_vendor_equivalence_proven","first_modem_start_proven","phone_ready","vendor_execution","upload_performed"):
            self.assertIs(r[key],False)
        self.assertEqual(r["phone_operations"],0)
        self.assertEqual(r["network_requests"],0)

    def test_mismatch_same_size(self):
        self.all();self.put("pm_service",self.raw[:-1]+b"!")
        x=status(self.run_compare())
        self.assertEqual(x["status"],"DIFFERENT")
        self.assertIs(x["checks"]["size"],True)
        self.assertIs(x["checks"]["git_blob_sha1"],False)

    def test_sha256_mismatch_independent(self):
        self.all();self.ref["artifacts"][0]["expected_sha256"]="0"*64
        x=status(self.run_compare())
        self.assertIs(x["checks"]["git_blob_sha1"],True)
        self.assertIs(x["checks"]["sha256"],False)
        self.assertEqual(x["status"],"DIFFERENT")

    def test_build_id_mismatch_independent(self):
        self.all();self.ref["artifacts"][0]["expected_gnu_build_id"]="ff"*20
        x=status(self.run_compare())
        self.assertEqual(x["status"],"DIFFERENT")
        self.assertIs(x["checks"]["gnu_build_id"],False)

    def test_missing_files(self):
        self.put("pm_service")
        r=self.run_compare()
        self.assertEqual(status(r,"mdmdetect")["status"],"MISSING")
        self.assertEqual(r["comparison_status"],"REVIEW_REQUIRED")

    def test_missing_root(self):
        r=COMPARE(self.root/"missing",self.ref)
        self.assertTrue(all(x["status"]=="NOT_CHECKED" for x in r["artifacts"]))
        self.assertEqual(r["comparison_status"],"REVIEW_REQUIRED")

    def test_symlink_final(self):
        f=self.root/PATHS["pm_service"];f.parent.mkdir(parents=True)
        dest=Path(self.temp.name)/"other";dest.write_bytes(self.raw)
        f.symlink_to(dest)
        self.assertEqual(status(self.run_compare())["status"],"UNSAFE_NONREGULAR_OR_SYMLINK")

    def test_symlink_ancestor(self):
        dest=Path(self.temp.name)/"outside";dest.mkdir()
        (self.root/"vendor").symlink_to(dest,target_is_directory=True)
        self.assertEqual(status(self.run_compare())["status"],"UNSAFE_DIRECTORY")

    def test_symlink_root(self):
        link=Path(self.temp.name)/"link";link.symlink_to(self.root,target_is_directory=True)
        r=COMPARE(link,self.ref)
        self.assertEqual(r["root_status"],"ROOT_UNAVAILABLE_OR_UNSAFE")

    def test_fifo_never_read(self):
        f=self.root/PATHS["pm_service"];f.parent.mkdir(parents=True)
        os.mkfifo(f)
        with patch("os.read",side_effect=AssertionError("special file read attempted")):
            r=self.run_compare()
        self.assertEqual(status(r)["status"],"UNSAFE_NONREGULAR_OR_SYMLINK")

    def test_final_directory_rejected(self):
        (self.root/PATHS["pm_service"]).mkdir(parents=True)
        self.assertEqual(status(self.run_compare())["status"],"UNSAFE_NONREGULAR_OR_SYMLINK")

    def test_forbidden_root_lexically_rejected(self):
        # No /dev access: assert rejection before any open.
        with patch("os.open",side_effect=AssertionError("forbidden root accessed")):
            r=COMPARE("/dev",self.ref)
        self.assertEqual(r["root_status"],"UNSAFE_ROOT")

    def test_traversal_root_rejected(self):
        with patch("os.open",side_effect=AssertionError("traversal accessed")):
            r=COMPARE(str(self.root)+"/../outside",self.ref)
        self.assertEqual(r["root_status"],"UNSAFE_ROOT")

    def test_manifest_path_override_rejected(self):
        self.ref["artifacts"][0]["local_path"]="../outside"
        with patch("os.open",side_effect=AssertionError("invalid reference accessed")):
            with self.assertRaises(ERR):self.run_compare()

    def test_too_large_not_read(self):
        f=self.put("pm_service",b"")
        with f.open("r+b") as fp:fp.truncate(MAX_BYTES+1)
        with patch("os.read",side_effect=AssertionError("oversized input read")):
            r=self.run_compare()
        self.assertEqual(status(r)["status"],"TOO_LARGE")

    def test_not_elf(self):
        self.put("pm_service",b"synthetic non-elf")
        self.assertEqual(status(self.run_compare())["status"],"INVALID_ELF")

    def test_wrong_architecture(self):
        self.put("pm_service",fixture(note(),arch=62))
        x=status(self.run_compare())
        self.assertEqual(x["reason"],"WRONG_ELF_TARGET")

    def test_truncated_note(self):
        self.put("pm_service",fixture(note()[:-1]))
        self.assertEqual(status(self.run_compare())["status"],"INVALID_ELF")

    def test_conflicting_build_ids(self):
        self.put("pm_service",fixture(note()+note(b"\xff"*20)))
        self.assertEqual(status(self.run_compare())["reason"],"CONFLICTING_ELF_BUILD_IDS")

    def test_section_note_fallback(self):
        self.assertEqual(PARSE(fixture(note(),via_section=True))["gnu_build_id"],BUILD_ID.hex())

    def test_no_build_id_observed_only(self):
        raw=fixture(None);self.all(raw)
        r=self.run_compare(synthetic_reference(raw,sha=False,build=False))
        x=status(r)
        self.assertEqual(x["status"],"MATCH_PINNED_REFERENCE_VALUES")
        self.assertIsNone(x["observed"]["elf"]["gnu_build_id"])
        self.assertIsNone(x["checks"]["gnu_build_id"])
        self.assertEqual(x["reference_build_id_status"],"observed_only_reference_not_pinned")

    def test_reference_unknown_extra_ids(self):
        self.all();r=self.run_compare(synthetic_reference(self.raw,sha=False,build=False))
        x=status(r)
        self.assertIsNone(x["checks"]["sha256"])
        self.assertIsNone(x["checks"]["gnu_build_id"])
        self.assertEqual(x["observed"]["elf"]["gnu_build_id"],BUILD_ID.hex())
        self.assertEqual(x["reference_sha256_status"],"observed_only_reference_not_pinned")
        self.assertFalse(r["installed_vendor_equivalence_proven"])

    def test_no_root_or_payload_in_report(self):
        self.all();output=json.dumps(self.run_compare())
        self.assertNotIn(str(self.root),output)
        self.assertNotIn(MARKER.decode(),output)

    def test_changed_file_detected(self):
        self.put("pm_service")
        # Simulate metadata inconsistency after opening the read descriptor.
        original=os.fstat;calls=0
        def changed(fd):
            nonlocal calls
            result=original(fd);calls+=1
            if calls==2:
                class Changed:
                    def __getattr__(self,k):
                        if k=="st_size":return result.st_size+1
                        return getattr(result,k)
                return Changed()
            return result
        with patch("os.fstat",side_effect=changed):
            r=self.run_compare()
        self.assertEqual(status(r)["status"],"CHANGED_DURING_READ")

    def test_production_reference_from_prior_evidence(self):
        m=json.loads(REFERENCE.read_text())
        records={}
        for a in m["source"]["source_evidence"]:
            raw=(ROOT/a["path"]).read_bytes()
            self.assertEqual(GIT(raw),a["git_blob_sha1"])
            d=json.loads(raw);records[d["step"]]=d
        expected=dict(records[890]["source"]["pm_service"])
        other=records[890]["source"]["mdmdetect"]
        peripheral=records[885]["source"]["binaries"]["peripheral_client"]
        pins={"pm_service":expected,"mdmdetect":other,"peripheral_client":peripheral}
        self.assertEqual(m["source"]["revision"],records[890]["source"]["revision"])
        self.assertEqual(m["target"]["codename"],"barbet")
        T["validate_reference"](m)
        for a in m["artifacts"]:
            p=pins[a["id"]]
            self.assertEqual(a["expected_bytes"],p["bytes"])
            self.assertEqual(a["expected_git_blob_sha1"],p["blob_sha1"])
            self.assertEqual(a["public_source_path"],p["path"])
            self.assertIsNone(a["expected_sha256"])
            self.assertIsNone(a["expected_gnu_build_id"])
        self.assertTrue(all(x is False for x in m["authorization"].values()))

if __name__=="__main__":
    r=unittest.main(exit=False).result
    if not r.wasSuccessful():raise SystemExit(1)
    print("STEP892_SYNTHETIC_FIXTURE_TESTS=PASS")
    print("STEP892_RESULT_JSON="+json.dumps(dict(step=892,tests_run=r.testsRun,tests_passed=r.testsRun,
        reference_artifacts=len(PATHS),synthetic_fixtures_only=True,real_artifacts_read=0,
        installed_vendor_equivalence_proven=False,first_modem_start_proven=False,phone_ready=False,
        phone_operations=0,vendor_execution=False,network_requests_by_verifier=0,upload_performed=False),sort_keys=True))
