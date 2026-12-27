#!/usr/bin/env python3
"""Offline, read-only identity comparison for explicitly supplied local files.

Linux only: regular-file descriptors are inspected with O_PATH before a read
handle is acquired. Never open subsystem nodes, execute vendor binaries,
contact a device, mount images, fetch files, or upload results. The caller must
supply an authorized, already-extracted, local offline directory containing
vendor/; this tool cannot authenticate its association with a physical phone.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import struct
import sys
from pathlib import Path

REFERENCE=Path(__file__).resolve().parents[1]/"validation/pixel5a-offline-artifact-reference-892.json"
MAX_BYTES=16*1024*1024
MAX_HEADERS=4096
PATHS={"pm_service":"vendor/bin/pm-service","mdmdetect":"vendor/lib64/libmdmdetect.so",
       "peripheral_client":"vendor/lib64/libperipheral_client.so"}
ELF_EXPECT={"class":64,"endianness":"little","machine":183,"types":[2,3]}
FORBIDDEN_ROOTS=("/dev","/proc","/sys","/run","/var/run")

class IntakeError(Exception):
    def __init__(self,code):self.code=code

def git_blob(raw):
    return hashlib.sha1(b"blob "+str(len(raw)).encode("ascii")+b"\0"+raw).hexdigest()

def hex_value(value,length=None):
    return isinstance(value,str) and bool(re.fullmatch("[0-9a-f]+",value)) and (
        len(value)==length if length is not None else (len(value)%2==0 and 2<=len(value)<=256))

def validate_reference(m):
    if not isinstance(m,dict) or m.get("schema_version")!=1:
        raise IntakeError("INVALID_REFERENCE")
    artifacts=m.get("artifacts")
    if not isinstance(artifacts,list) or len(artifacts)!=len(PATHS):
        raise IntakeError("INVALID_REFERENCE")
    seen=set()
    for a in artifacts:
        if not isinstance(a,dict):raise IntakeError("INVALID_REFERENCE")
        ident=a.get("id")
        if ident not in PATHS or ident in seen or a.get("local_path")!=PATHS[ident]:
            raise IntakeError("INVALID_REFERENCE")
        seen.add(ident)
        n=a.get("expected_bytes")
        if type(n) is not int or not 1<=n<=MAX_BYTES or not hex_value(a.get("expected_git_blob_sha1"),40):
            raise IntakeError("INVALID_REFERENCE")
        if a.get("expected_elf")!=ELF_EXPECT:
            raise IntakeError("INVALID_REFERENCE")
        if a.get("expected_sha256") is not None and not hex_value(a["expected_sha256"],64):
            raise IntakeError("INVALID_REFERENCE")
        if a.get("expected_gnu_build_id") is not None and not hex_value(a["expected_gnu_build_id"]):
            raise IntakeError("INVALID_REFERENCE")
    return artifacts

def root_fd(root):
    # Reject nonabsolute, root itself, traversal and virtual device roots.
    if not isinstance(root,(str,os.PathLike)):raise IntakeError("UNSAFE_ROOT")
    text=os.fspath(root)
    if not isinstance(text,str) or "\0" in text or not text.startswith("/"):
        raise IntakeError("UNSAFE_ROOT")
    parts=[p for p in text.split("/") if p]
    if not parts or any(p in (".","..") for p in parts):raise IntakeError("UNSAFE_ROOT")
    path="/"+"/".join(parts)
    if any(path==bad or path.startswith(bad+"/") for bad in FORBIDDEN_ROOTS):
        raise IntakeError("UNSAFE_ROOT")
    if not sys.platform.startswith("linux") or not hasattr(os,"O_PATH"):
        raise IntakeError("UNSUPPORTED_HOST")
    flags=os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
    fd=os.open("/",flags)
    try:
        for part in parts:
            new=os.open(part,flags,dir_fd=fd)
            os.close(fd);fd=new
        return fd
    except OSError:
        os.close(fd)
        raise IntakeError("ROOT_UNAVAILABLE_OR_UNSAFE")

def snapshot(s):
    return (s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

def read_regular(root,relative):
    # Each directory is opened without following symlinks. O_PATH on the
    # final component obtains metadata without opening a device/FIFO for IO.
    # Only then reopen the same validated inode through our own descriptor.
    parts=relative.split("/")
    if relative not in PATHS.values():raise IntakeError("UNSAFE_RELATIVE_PATH")
    dfd=os.dup(root);pfd=None;rfd=None
    try:
        flags=os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
        for part in parts[:-1]:
            new=os.open(part,flags,dir_fd=dfd)
            os.close(dfd);dfd=new
        pfd=os.open(parts[-1],os.O_PATH|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=dfd)
        first=os.fstat(pfd)
        if not stat.S_ISREG(first.st_mode):raise IntakeError("UNSAFE_NONREGULAR_OR_SYMLINK")
        if not 0<=first.st_size<=MAX_BYTES:raise IntakeError("TOO_LARGE")
        try:
            rfd=os.open("/proc/self/fd/"+str(pfd),os.O_RDONLY|os.O_CLOEXEC|os.O_NONBLOCK)
        except OSError:
            raise IntakeError("UNREADABLE_OR_UNSAFE")
        if snapshot(os.fstat(rfd))!=snapshot(first):raise IntakeError("CHANGED_DURING_READ")
        chunks=[];left=first.st_size+1
        while left:
            chunk=os.read(rfd,min(left,65536))
            if not chunk:break
            chunks.append(chunk);left-=len(chunk)
        raw=b"".join(chunks)
        if len(raw)!=first.st_size or snapshot(os.fstat(rfd))!=snapshot(first):
            raise IntakeError("CHANGED_DURING_READ")
        return raw
    except FileNotFoundError:raise IntakeError("MISSING")
    except NotADirectoryError:raise IntakeError("UNSAFE_DIRECTORY")
    except PermissionError:raise IntakeError("UNREADABLE")
    except OSError:raise IntakeError("UNREADABLE_OR_UNSAFE")
    finally:
        for fd in (rfd,pfd,dfd):
            if fd is not None:os.close(fd)

def checked_region(raw,offset,size):
    if offset<0 or size<0 or offset>len(raw) or size>len(raw)-offset:
        raise IntakeError("MALFORMED_ELF")
    return raw[offset:offset+size]

def note_ids(raw,offset,size):
    data=checked_region(raw,offset,size);pos=0;ids=set();count=0
    while pos<len(data):
        if len(data)-pos<12:
            if all(x==0 for x in data[pos:]):break
            raise IntakeError("MALFORMED_ELF_NOTE")
        namesz,descsz,kind=struct.unpack_from("<III",data,pos);pos+=12
        if namesz==0 and descsz==0 and kind==0:
            if all(x==0 for x in data[pos:]):break
            raise IntakeError("MALFORMED_ELF_NOTE")
        if namesz>65536 or descsz>MAX_BYTES:
            raise IntakeError("MALFORMED_ELF_NOTE")
        name=checked_region(data,pos,namesz);pos+=(namesz+3)&~3
        desc=checked_region(data,pos,descsz);pos+=(descsz+3)&~3
        if pos>len(data):raise IntakeError("MALFORMED_ELF_NOTE")
        count+=1
        if count>MAX_HEADERS:raise IntakeError("MALFORMED_ELF_NOTE")
        if kind==3 and name.rstrip(b"\0")==b"GNU":
            if not 1<=len(desc)<=128:raise IntakeError("MALFORMED_ELF_BUILD_ID")
            ids.add(desc.hex())
    return ids

def parse_elf(raw):
    if len(raw)<64 or raw[:4]!=b"\x7fELF":raise IntakeError("NOT_ELF64")
    if raw[4]!=2 or raw[5]!=1 or raw[6]!=1:raise IntakeError("UNSUPPORTED_ELF_FORMAT")
    ident,typ,machine,ver,entry,phoff,shoff,flags,ehsize,phsize,phnum,shsize,shnum,shstr=struct.unpack_from(
        "<16sHHIQQQIHHHHHH",raw)
    if ver!=1 or ehsize!=64 or phnum>MAX_HEADERS or shnum>MAX_HEADERS or phnum==0xffff:
        raise IntakeError("MALFORMED_ELF")
    if typ not in (2,3) or machine!=183:raise IntakeError("WRONG_ELF_TARGET")
    if (phnum and (phsize!=56 or phoff<64)) or (shnum and (shsize!=64 or shoff<64)):
        raise IntakeError("MALFORMED_ELF")
    if (not shnum and shoff) or (not phnum and phoff):
        raise IntakeError("UNSUPPORTED_ELF_EXTENDED_HEADERS")
    if phnum:checked_region(raw,phoff,phsize*phnum)
    if shnum:checked_region(raw,shoff,shsize*shnum)
    regions=set()
    for i in range(phnum):
        p=struct.unpack_from("<IIQQQQQQ",raw,phoff+phsize*i)
        if p[0]==4:regions.add((p[2],p[5])) # PT_NOTE
    for i in range(shnum):
        s=struct.unpack_from("<IIQQQQIIQQ",raw,shoff+shsize*i)
        if s[1]==7:regions.add((s[4],s[5])) # SHT_NOTE
    ids=set()
    # Bound cumulative note bytes even for hostile overlapping regions.
    if sum(size for _,size in regions)>MAX_BYTES:raise IntakeError("MALFORMED_ELF_NOTE")
    for off,size in sorted(regions):ids.update(note_ids(raw,off,size))
    if len(ids)>1:raise IntakeError("CONFLICTING_ELF_BUILD_IDS")
    return dict(elf_class=64,endianness="little",machine=machine,elf_type=typ,
                gnu_build_id=next(iter(ids)) if ids else None,
                gnu_build_id_status="present" if ids else "not_present")

def compare_one(raw,a):
    actual=dict(bytes=len(raw),git_blob_sha1=git_blob(raw),sha256=hashlib.sha256(raw).hexdigest())
    base=dict(id=a["id"],local_path=a["local_path"],observed=actual)
    checks=dict(size=actual["bytes"]==a["expected_bytes"],
                git_blob_sha1=actual["git_blob_sha1"]==a["expected_git_blob_sha1"],
                sha256=(actual["sha256"]==a["expected_sha256"] if a.get("expected_sha256") is not None else None),
                gnu_build_id=None,elf_target=False)
    base["checks"]=checks
    base["reference_sha256_status"]="pinned_comparison" if a.get("expected_sha256") is not None else "observed_only_reference_not_pinned"
    base["reference_build_id_status"]="pinned_comparison" if a.get("expected_gnu_build_id") is not None else "observed_only_reference_not_pinned"
    try:
        actual["elf"]=parse_elf(raw);checks["elf_target"]=True
    except IntakeError as exc:
        return dict(base,status="INVALID_ELF",reason=exc.code)
    if a.get("expected_gnu_build_id") is not None:
        checks["gnu_build_id"]=actual["elf"]["gnu_build_id"]==a["expected_gnu_build_id"]
    status="MATCH_PINNED_REFERENCE_VALUES" if all(x is not False for x in checks.values()) else "DIFFERENT"
    return dict(base,status=status)

def make_report(results,root_status):
    all_match=len(results)==len(PATHS) and all(x["status"]=="MATCH_PINNED_REFERENCE_VALUES" for x in results)
    return dict(schema_version=1,step=892,scope="offline_local_files_only",
                checkpoint_status="REVIEW_REQUIRED",
                comparison_status="ALL_PINNED_REFERENCE_VALUES_MATCH" if all_match else "REVIEW_REQUIRED",
                root_status=root_status,artifacts=results,
                installed_vendor_equivalence_proven=False,first_modem_start_proven=False,
                phone_ready=False,phone_operations=0,vendor_execution=False,network_requests=0,
                upload_performed=False,
                note="Local file comparison does not establish installed phone identity or runtime behavior.")

def compare(root,reference):
    artifacts=validate_reference(reference)
    try:fd=root_fd(root)
    except IntakeError as exc:
        return make_report([dict(id=a["id"],local_path=a["local_path"],status="NOT_CHECKED")
                            for a in artifacts],exc.code)
    try:
        out=[]
        for a in artifacts:
            try:out.append(compare_one(read_regular(fd,a["local_path"]),a))
            except IntakeError as exc:
                out.append(dict(id=a["id"],local_path=a["local_path"],status=exc.code))
        return make_report(out,"LOCAL_DIRECTORY_OPENED")
    finally:os.close(fd)

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root",required=True,help="Absolute already-extracted local directory containing vendor/")
    ap.add_argument("--confirm-offline-files",action="store_true",required=True,
                    help="Confirm files are authorized local offline artifacts, not device/control interfaces")
    args=ap.parse_args(argv)
    try:
        reference=json.loads(REFERENCE.read_text(encoding="utf-8"))
        result=compare(args.root,reference)
    except (IntakeError,OSError,ValueError,TypeError):
        result=make_report([],"INVALID_OR_UNAVAILABLE_REFERENCE")
    print(json.dumps(result,indent=2,sort_keys=True))
    return 0 if result["comparison_status"]=="ALL_PINNED_REFERENCE_VALUES_MATCH" else 2

if __name__=="__main__":
    raise SystemExit(main())
