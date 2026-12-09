#!/usr/bin/env python3
"""Compile a pinned checkout locally and retain its raw catalog privately."""
import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_BYTES = 32 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{40}\Z")


def git(path, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(path), *args], text=True,
                                   stderr=subprocess.DEVNULL, timeout=30).strip()


def verify_tree(root, revision, module_paths=(), *, private_sibling=None):
    if Path(git(root, "rev-parse", "--show-toplevel")) != root:
        raise ValueError("expected a separate Git checkout")
    tree = subprocess.check_output(["git", "--no-replace-objects", "-C", str(root), "ls-tree",
                                    "-rz", "--full-tree", revision], timeout=30)
    expected = set()
    directories = set()
    module_relatives = {path.relative_to(root) for path in module_paths}
    for entry in filter(None, tree.split(b"\0")):
        metadata, name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        relative = Path(os.fsdecode(name))
        if (relative.is_absolute() or ".." in relative.parts or ".git" in relative.parts
                or kind != b"blob" or mode not in {b"100644", b"100755", b"120000"}):
            raise ValueError("unsupported immutable source entry")
        expected.add(relative)
        directories.update(relative.parents)
        if any(relative.is_relative_to(module) for module in module_relatives):
            raise ValueError("module directory overlaps tracked control source")
        path = root / relative
        if any((root / parent).is_symlink() for parent in relative.parents):
            raise ValueError("source directory cannot be a symlink")
        observed = path.lstat().st_mode
        if mode == b"120000" and stat.S_ISLNK(observed):
            link = os.readlink(path)
            try:
                destination = path.resolve(strict=True)
            except OSError as exc:
                raise ValueError("immutable source link target unavailable") from exc
            sibling_link = (
                private_sibling is not None
                and relative in (Path("files/private"), Path("manifests/private"))
                and link == f"../../private/{relative.parent}"
                and destination == private_sibling / relative.parent
            )
            if not destination.is_relative_to(root) and not sibling_link:
                raise ValueError("immutable source type or mode mismatch")
            data = os.fsencode(link)
        elif (mode != b"120000" and stat.S_ISREG(observed)
              and bool(observed & stat.S_IXUSR) == (mode == b"100755")):
            data = path.read_bytes()
        else:
            raise ValueError("immutable source type or mode mismatch")
        if hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest().encode() != oid:
            raise ValueError("immutable source bytes differ")

    def fail(error):
        raise error

    for base, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        for name in dirs + files:
            path = Path(base) / name
            relative = path.relative_to(root)
            if relative == Path(".git") or path in module_paths:
                if name in dirs and not path.is_symlink():
                    dirs.remove(name)
                continue
            if relative not in (directories if not path.is_symlink() and path.is_dir() else expected):
                raise ValueError("unexpected compiler input")


def module_roots(checkout):
    config = checkout / "environment.conf"
    if not config.is_file():
        raise ValueError("environment configuration missing")
    match = re.search(r"(?m)^\s*modulepath\s*=\s*(.*?)\s*$", config.read_text())
    if not match:
        raise ValueError("module path unresolved")
    roots = []
    for item in match.group(1).split(":"):
        path = (checkout / item).resolve()
        if not path.is_dir() or path != (checkout / item).absolute() or checkout not in path.parents:
            raise ValueError("invalid module path")
        roots.append(path)
    return roots


def verify_module_pins(checkout, pins):
    roots = module_roots(checkout)
    dirs = {p for root in roots for p in root.iterdir()}
    if any(p.is_symlink() or not p.is_dir() or p.name.startswith(".") for p in dirs):
        raise ValueError("unexpected module input")
    supplied = {Path(p).resolve(): rev for p, rev in pins.items()}
    if dirs != set(supplied):
        raise ValueError("module identities incomplete or unexpected")
    for path, revision in supplied.items():
        if not isinstance(revision, str) or not SHA.fullmatch(revision):
            raise ValueError("invalid module pin")
        if git(path, "rev-parse", "HEAD") != revision:
            raise ValueError("module revision mismatch")
        sibling = path.parent / "private"
        # Both trees must be verified. Only the conventional Nest links may
        # cross into the private module in the same declared module directory.
        verify_tree(path, revision, private_sibling=sibling if path.name == "nest" and sibling in supplied else None)
    return roots


def compile_catalog(checkout, certname, compiler):
    # Puppet's environment selection is name-based. Bind that name to this exact
    # materialized checkout in a temporary environment path, never to a shared cache.
    with tempfile.TemporaryDirectory(prefix="catalog-env-") as work:
        codedir = Path(work)
        environments = codedir / "environments"
        environments.mkdir()
        link = environments / ("accepted_" + git(checkout, "rev-parse", "HEAD"))
        link.symlink_to(checkout, target_is_directory=True)
        result = subprocess.run([compiler, "catalog", "compile", certname, "--log_level", "err",
                                 "--render-as", "json", "--environment", link.name,
                                 "--codedir", str(codedir), "--confdir", str(codedir / "conf"),
                                 "--vardir", str(codedir / "var"), "--rundir", str(codedir / "run"),
                                 "--logdir", str(codedir / "log"), "--publicdir", str(codedir / "public"),
                                 "--ssldir", str(codedir / "ssl")],
                                cwd=checkout, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                check=False, timeout=180)
    if result.returncode:
        raise ValueError("OpenVox catalog compilation failed")
    return result.stdout


def produce(checkout, expected_control_sha, certname, destination, *, native_commit, broker_revision, module_pins=None,
            compiler="puppet", compile_bytes=None):
    checkout = Path(checkout).resolve()
    destination = Path(destination)
    if not SHA.fullmatch(expected_control_sha) or git(checkout, "rev-parse", "HEAD") != expected_control_sha:
        raise ValueError("control checkout identity mismatch")
    roots = verify_module_pins(checkout, module_pins or {})
    verify_tree(checkout, expected_control_sha, roots)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,252}", certname):
        raise ValueError("invalid certname")
    if not isinstance(native_commit, str) or not SHA.fullmatch(native_commit):
        raise ValueError("invalid independently selected Native commit")
    if not isinstance(broker_revision, str) or not SHA.fullmatch(broker_revision):
        raise ValueError("invalid independently selected Broker revision")
    if not destination.is_dir() or destination.is_symlink():
        raise ValueError("private output directory required")
    info = destination.stat()
    if info.st_mode & 0o077 or info.st_uid != os.geteuid():
        raise ValueError("output directory must be private and caller-owned")
    raw = compile_bytes(checkout, certname, compiler) if compile_bytes else compile_catalog(checkout, certname, compiler)
    if git(checkout, "rev-parse", "HEAD") != expected_control_sha:
        raise ValueError("control checkout identity changed during compile")
    roots = verify_module_pins(checkout, module_pins or {})
    verify_tree(checkout, expected_control_sha, roots)

    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_BYTES:
        raise ValueError("invalid compiler output")
    try:
        doc = json.loads(raw, object_pairs_hook=_unique)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("invalid compiler catalog") from exc
    if (not isinstance(doc, dict) or doc.get("name") != certname or
            doc.get("version") != expected_control_sha or doc.get("environment") != "accepted_" + expected_control_sha or
            not isinstance(doc.get("catalog_uuid"), str) or
            not re.fullmatch(r"[0-9a-f-]{36}", doc["catalog_uuid"])):
        raise ValueError("compiler output identity mismatch")
    resources = doc.get("resources")
    if not isinstance(resources, list):
        raise ValueError("compiled resource pin mismatch")
    native = [r for r in resources if isinstance(r, dict) and r.get("type") == "Exec"
              and r.get("title") == "sync_hermes_source"]
    broker = [r for r in resources if isinstance(r, dict) and r.get("type") == "Vcsrepo"
              and r.get("title") == "/opt/hermes-agent/agent-request-broker"]
    native_command = ("/usr/bin/python3.13 /opt/hermes-agent/bin/hermes-source-sync "
                      f"/opt/hermes-agent/src nest --commit {native_commit}")
    if (len(native) != 1 or len(broker) != 1
            or not isinstance(native[0].get("parameters"), dict)
            or native[0]["parameters"].get("command") != native_command
            or not isinstance(broker[0].get("parameters"), dict)
            or broker[0]["parameters"].get("revision") != broker_revision):
        raise ValueError("compiled resource pin mismatch")
    # Match the tags used by the managed Hermes apply, not unrelated host files.
    selected_tags = {"hermes_source", "nest::app::hermes::install"}
    for resource in resources:
        if isinstance(resource, dict) and resource.get("type") == "File":
            tags = resource.get("tags", [])
            parameters = resource.get("parameters", {})
            if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                raise ValueError("invalid compiled File tags")
            if selected_tags.intersection(tags) and (
                not isinstance(parameters, dict) or "source" in parameters
            ):
                raise ValueError("deferred File source in scoped Hermes catalog")
    receipt = {"certname": certname, "control_sha": expected_control_sha,
               "native_commit": native_commit, "broker_revision": broker_revision,
               "sha256": hashlib.sha256(raw).hexdigest(), "uuid": doc["catalog_uuid"]}
    _atomic_private(destination / "catalog.json", raw)
    _atomic_private(destination / "receipt.json", (json.dumps(receipt, sort_keys=True) + "\n").encode())
    return receipt


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate catalog key")
        result[key] = value
    return result


def _atomic_private(path, data):
    fd, tmp = tempfile.mkstemp(prefix=".catalog-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout")
    parser.add_argument("expected_control_sha")
    parser.add_argument("certname")
    parser.add_argument("destination")
    parser.add_argument("--compiler", default="puppet")
    parser.add_argument("--module-pin", action="append", default=[], metavar="PATH=SHA")
    parser.add_argument("--native-commit", required=True)
    parser.add_argument("--broker-revision", required=True)
    args = parser.parse_args()
    try:
        pins = {}
        for item in args.module_pin:
            path, sep, sha = item.rpartition("=")
            if not sep or path in pins:
                raise ValueError("invalid module pin argument")
            pins[path] = sha
        print(json.dumps(produce(args.checkout, args.expected_control_sha, args.certname,
                                 args.destination, native_commit=args.native_commit,
                                 broker_revision=args.broker_revision, module_pins=pins,
                                 compiler=args.compiler), sort_keys=True))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError, RecursionError):
        print("Catalog production refused; no catalog bytes emitted", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
