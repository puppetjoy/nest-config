#!/usr/bin/env python3
"""Validate compiler catalog bytes against independent bindings, then stage atomically."""
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path("/var/lib/nest/puppet-catalogs")
MAX_BYTES = 32 * 1024 * 1024


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate catalog field")
        obj[key] = value
    return obj


def stage(params):
    required = {"catalog", "expected_sha256", "certname", "environment", "revision"}
    if type(params) is not dict or set(params) != required:
        raise ValueError("invalid catalog staging parameters")
    certname, revision, environment, expected = (params[k] for k in
        ("certname", "revision", "environment", "expected_sha256"))
    if not isinstance(certname, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,252}", certname):
        raise ValueError("invalid certname")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("invalid revision")
    if environment != "accepted_" + revision or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("invalid independent catalog binding")
    raw = params["catalog"]
    if not isinstance(raw, str):
        raise ValueError("invalid catalog bytes")
    data = raw.encode("utf-8")
    if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("catalog digest mismatch")

    doc = json.loads(data, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    if not isinstance(doc, dict) or doc.get("name") != certname or doc.get("version") != revision or doc.get("environment") != environment:
        raise ValueError("catalog identity mismatch")
    catalog_uuid = doc.get("catalog_uuid")
    try:
        canonical_uuid = str(uuid.UUID(catalog_uuid)) if isinstance(catalog_uuid, str) else None
    except ValueError:
        canonical_uuid = None
    if canonical_uuid is None or canonical_uuid != catalog_uuid:
        raise ValueError("invalid catalog UUID")
    if os.geteuid() != 0:
        raise ValueError("catalog staging requires root")
    for directory in (*reversed(ROOT.parents), ROOT):
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError("invalid staging directory")
    target = ROOT / (expected + ".json")
    fd, temporary = tempfile.mkstemp(prefix=".catalog-", dir=ROOT)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"staged": True, "sha256": expected, "certname": certname,
            "revision": revision, "environment": environment, "uuid": catalog_uuid}


def main():
    try:
        # Run as a script after private file transfer. Never pass catalog bytes
        # as a Bolt argument or task parameter.
        path, expected, certname, revision = sys.argv[1:]
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
                raise ValueError("catalog input must be a private root-owned file")
            raw = handle.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("catalog staging input too large")
        print(json.dumps(stage({"catalog": raw.decode("utf-8"), "expected_sha256": expected,
                                "certname": certname, "revision": revision,
                                "environment": "accepted_" + revision}), sort_keys=True))
        return 0
    except (ValueError, TypeError, OSError, RecursionError):
        print(json.dumps({"_error": {"msg": "Catalog staging rejected; no catalog bytes emitted"}}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
