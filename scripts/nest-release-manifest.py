#!/usr/bin/env python3
"""Validate and retain a plain Nest candidate release record; never build/promote."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import tempfile
from typing import Any

LIMIT = 4 * 1024 * 1024
TOKEN = r"[a-z0-9][a-z0-9._-]{0,127}"
SHA = r"[0-9a-f]{40}"
DIGEST = r"sha256:[0-9a-f]{64}"
IMAGE = r"[a-z0-9][a-z0-9._:-]*(?:/[a-z0-9][a-z0-9._-]*)+@" + DIGEST
PROJECT = r"nest/(?:[a-z0-9][a-z0-9._-]*/)*[a-z0-9][a-z0-9._-]*"
STAGES = {"stage0", "stage1", "stage2", "stage3", "tool"}
TOOL_CONSUMERS = {"nest/tools/" + name for name in (
    "bolt", "pdk", "agent", "firefox", "camofox", "llama.cpp",
    "whisper.cpp", "hadrian", "chromium", "ghc", "r10k", "buildah",
)}


class Invalid(ValueError):
    """An unusable release record. Error messages never echo input values."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def fields(value, names, where):
    require(type(value) is dict and set(value) == set(names.split()),
            where + ": unexpected or missing fields")


def match(value, pattern, where):
    require(type(value) is str and re.fullmatch(pattern, value) is not None,
            where + ": invalid value")


def text(value, where):
    require(type(value) is str and 0 < len(value) <= 512
            and all(32 <= ord(c) < 127 for c in value), where + ": invalid text")


def canonical(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def digest(value):
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def json_integer(value):
    require(len(value.lstrip("-")) <= 20, "oversized JSON integer")
    return int(value)


def load(path, *, exact=False):
    with open(path, "rb") as stream:
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT, "JSON exceeds size limit")
    try:
        value = json.loads(raw, object_pairs_hook=unique_object, parse_int=json_integer,
                           parse_constant=lambda _: (_ for _ in ()).throw(Invalid("nonfinite JSON number")))
        require(not exact or raw == canonical(value), "ordinary: expected canonical JSON bytes")
        return value
    except Invalid:
        raise
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise Invalid("malformed JSON") from exc


def absolute_path(value, where):
    text(value, where)
    path = PurePosixPath(value)
    require(path.is_absolute() and str(path) == value and ".." not in path.parts,
            where + ": requires canonical absolute path")
    return path


def producer(value, source_project, sources):
    fields(value, "project sha pipeline job", "producer")
    require(value["project"] == source_project, "producer: wrong project")
    require(value["sha"] == sources[source_project], "producer: wrong source")
    for key in ("pipeline", "job"):
        require(type(value[key]) is int and value[key] > 0, "producer: invalid numeric identity")


def expectations(value: Any):
    fields(value, "schema kind release sources executor members consumers", "expectations")
    require(type(value["schema"]) is int and value["schema"] in (1, 2)
            and value["kind"] == "nest_release_expectations", "expectations: unsupported schema/kind")
    match(value["release"], TOKEN, "release")
    sources = value["sources"]
    require(type(sources) is dict and 4 <= len(sources) <= 128, "sources: invalid inventory")
    for project, sha in sources.items():
        match(project, PROJECT, "source project")
        match(sha, SHA, "source SHA")
    require({"nest/config", "nest/overlay", "nest/gentoo/portage", "nest/gentoo/haskell"} <= set(sources),
            "sources: missing config, overlay, Portage or Haskell")
    fields(value["executor"], "source image", "executor")
    match(value["executor"]["source"], SHA, "executor source SHA")
    # Schema 1 deliberately retains its historical same-source meaning. Schema
    # 2 separately pins the recipe/config checkout and the executor build; its
    # exact native job, receipt, module inventory and image are still acquired.
    require(value["schema"] == 2 or value["executor"]["source"] == sources["nest/config"],
            "executor: stale config source")
    match(value["executor"]["image"], IMAGE, "executor image")
    members = value["members"]
    require(type(members) is list and 0 < len(members) <= 1024, "members: invalid inventory")
    indexed = {}
    selections = set()
    hosts = set()
    identity_references = set()
    for member in members:
        if not isinstance(member, dict):
            raise Invalid("member: invalid fields")
        private_fields = " identity_reference identity_ca_sha256" if member.get("stage") == "stage3" else ""
        fields(member, "id stage project cpu platform variant host mode bases compatibility identity_root" + private_fields, "member")
        match(member["id"], TOKEN, "member ID")
        require(member["id"] not in indexed, "members: duplicate ID")
        stage = member["stage"]
        require(type(stage) is str and stage in STAGES, "member: unknown stage")
        project = member["project"]
        require(type(project) is str and project in sources, "member: missing source project")
        require(project == "nest/" + stage if stage != "tool" else project.startswith("nest/tools/"),
                "member: wrong source project")
        for key in ("cpu", "variant"):
            match(member[key], TOKEN, "member " + key)
        for key in ("platform", "host"):
            if member[key] is not None:
                match(member[key], TOKEN, "member " + key)
        require((member["platform"] is not None) == (stage in {"stage2", "stage3"}),
                "member: platform required only for Stage 2/3")
        require((member["host"] is not None) == (stage == "stage3"), "member: host required only for Stage 3")
        require(member["mode"] in ("fresh", "refresh"), "member: explicit fresh/refresh required")
        selection = tuple(member[k] for k in ("stage", "project", "cpu", "platform", "variant", "host"))
        require(selection not in selections, "members: duplicate selection")
        selections.add(selection)
        # Stage 0 derives both outputs from one build/base; only Stage 1 consumes
        # a normal/debug input pair. Output pairing remains mandatory for both.
        base_keys = "normal debug" if stage == "stage1" else "image"
        fields(member["bases"], base_keys, "member bases")
        for image in member["bases"].values():
            match(image, IMAGE, "base image")
        compatibility = member["compatibility"]
        if stage in {"stage2", "stage3"}:
            fields(compatibility, "kernel modules_abi firmware bootloader", "compatibility")
            for item in compatibility.values():
                text(item, "compatibility")
        else:
            fields(compatibility, "", "compatibility")
        if stage == "stage3":
            identity = absolute_path(member["identity_root"], "identity root")
            require(member["host"] not in hosts, "members: duplicate host publication")
            hosts.add(member["host"])
            root = PurePosixPath("/nest/releases") / value["release"] / "hosts" / member["host"]
            require(identity != root and identity not in root.parents and root not in identity.parents,
                    "member: identity and generation trees overlap")
            reference = member["identity_reference"]
            match(reference, r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", "identity reference")
            match(member["identity_ca_sha256"], r"[0-9a-f]{64}", "identity CA pin")
            require(identity.name == reference, "member: identity path does not name the exact generation")
            require(reference not in identity_references, "members: duplicate identity reference")
            identity_references.add(reference)
        else:
            require(member["identity_root"] is None, "member: identity only belongs to Stage 3")
        indexed[member["id"]] = member
    consumers = value["consumers"]
    require(type(consumers) is list and len(consumers) <= 128, "consumers: invalid inventory")
    seen = set()
    for consumer in consumers:
        fields(consumer, "project decision reason members", "consumer")
        match(consumer["project"], PROJECT, "consumer project")
        require(consumer["project"] not in seen, "consumers: duplicate project")
        seen.add(consumer["project"])
        require(consumer["decision"] in ("rebuild", "reuse", "defer", "retire"), "consumer: missing decision")
        text(consumer["reason"], "consumer reason")
        ids = consumer["members"]
        require(type(ids) is list and all(type(i) is str for i in ids)
                and len(ids) == len(set(ids)), "consumer: invalid member list")
        require(all(i in indexed and indexed[i]["project"] == consumer["project"] for i in ids),
                "consumer: wrong output member")
        actual = {i for i, row in indexed.items() if row["project"] == consumer["project"]}
        require(set(ids) == actual, "consumer: incomplete member selection")
        require(bool(ids) == (consumer["decision"] in ("rebuild", "reuse")),
                "consumer: reuse/rebuild requires exact members; deferred/retired cannot publish")
    # The caller supplies the full independently selected closure, including legacy consumers.
    require({row["project"] for row in members} <= seen, "consumers: unclassified producer")
    require(TOOL_CONSUMERS <= seen, "consumers: unclassified known tool consumer")
    return indexed


def validate(expected: Any, record: Any):
    indexed = expectations(expected)
    fields(record, "schema kind release expectations_digest outputs", "release record")
    require(type(record["schema"]) is int and record["schema"] == 1
            and record["kind"] == "nest_release_candidate", "release record: unsupported schema/kind")
    require(record["release"] == expected["release"], "release record: wrong release")
    require(record["expectations_digest"] == digest(expected), "release record: changed inputs/matrix")
    outputs = record["outputs"]
    require(type(outputs) is list and len(outputs) == len(indexed), "outputs: incomplete matrix")
    seen = set()
    roots = set()
    for output in outputs:
        fields(output, "member producer executor artifacts", "output")
        member = output["member"]
        require(type(member) is dict and type(member.get("id")) is str
                and member["id"] in indexed, "output: unknown member")
        require(member == indexed[member["id"]], "output: input/compatibility mismatch")
        require(member["id"] not in seen, "outputs: duplicate member")
        seen.add(member["id"])
        producer(output["producer"], member["project"], expected["sources"])
        require(output["executor"] == expected["executor"], "output: stale executor")
        stage = member["stage"]
        keys = "normal debug" if stage in {"stage0", "stage1"} else ("root" if stage == "stage3" else "image")
        fields(output["artifacts"], keys, "output artifacts")
        if stage == "stage3":
            root = output["artifacts"]["root"]
            fields(root, "path dataset_guid content_digest", "root artifact")
            require(root["path"] == "/nest/releases/" + expected["release"] + "/hosts/" + member["host"],
                    "root artifact: not the versioned host generation")
            match(root["dataset_guid"], r"[1-9][0-9]{0,19}", "root dataset GUID")
            match(root["content_digest"], DIGEST, "root content digest")
            require(root["dataset_guid"] not in roots, "root artifact: duplicate dataset identity")
            roots.add(root["dataset_guid"])
        else:
            for image in output["artifacts"].values():
                match(image, IMAGE, "output image")
            if stage in {"stage0", "stage1"}:
                require(output["artifacts"]["normal"].split("@")[-1] != output["artifacts"]["debug"].split("@")[-1],
                        "output: normal/debug must be distinct")
    # Embed the independently checked selection, so retained records are self-describing.
    return {"schema": 1, "kind": "nest_release_manifest", "expectations": expected, "candidate": record}


HOST = r"[a-z0-9][a-z0-9-]{0,62}"
HEX64 = r"[0-9a-f]{64}"
ORDINARY = "nest_ordinary_release_manifest"


def check_executor(value):
    fields(value, "source image", "executor")
    match(value["source"], SHA, "executor source")
    match(value["image"], IMAGE, "executor image")


def ordinary_inventory(inventory: Any) -> dict[str, Any]:
    # Trust the independently pinned inventory join for selection and native
    # receipts. Check the entire embedded graph cover, not just wave parents.
    fields(inventory, "schema kind selection_digest release sources graphs outputs promotion_authorized "
           "resource_verification image_compatibility_verification", "OS inventory")
    require(type(inventory["schema"]) is int and inventory["schema"] == 1
            and inventory["kind"] == "nest_os_inventory" and inventory["promotion_authorized"] is False
            and inventory["resource_verification"] == "offline_consistency_only"
            and inventory["image_compatibility_verification"] == "not_performed", "invalid OS inventory")
    match(inventory["selection_digest"], DIGEST, "selection")
    sources = inventory["sources"]
    require(type(sources) is dict and {"nest/config", "nest/overlay", "nest/gentoo/portage",
            "nest/gentoo/haskell", "nest/stage0", "nest/stage1", "nest/stage2"} <= set(sources), "OS sources")
    for name, sha in sources.items():
        match(name, PROJECT, "OS project")
        match(sha, SHA, "OS source")
    outputs: dict[str, Any] = inventory["outputs"]
    require(type(outputs) is dict and outputs and type(inventory["graphs"]) is list, "OS outputs")
    cover = set()
    for graph in inventory["graphs"]:
        fields(graph, "architecture graph_sha256 graph_pipeline acceptance_job acceptance_digest executor members", "graph")
        fields(graph["executor"], "job receipt_digest", "graph executor")
        fields(graph["executor"]["job"], "archive_size job name pipeline project source", "graph executor job")
        match(graph["executor"]["receipt_digest"], DIGEST, "executor receipt")
        match(graph["graph_sha256"], HEX64, "graph")
        match(graph["acceptance_digest"], DIGEST, "graph acceptance")
        require(type(graph["members"]) is list and graph["members"], "empty graph")
        for name in graph["members"]:
            match(name, TOKEN, "graph member")
            require(name not in cover, "duplicate graph member")
            cover.add(name)
    require(cover == set(outputs), "incomplete OS inventory")
    jobs = set()
    for name, row in outputs.items():
        fields(row, "member producer executor artifacts", "OS output")
        member = row["member"]
        fields(member, "id stage project cpu platform variant host mode bases compatibility identity_root", "OS member")
        stage = member["stage"]
        require(stage in ("stage0", "stage1", "stage2") and member["id"] == name
                and member["project"] == "nest/" + stage and member["host"] is None
                and member["identity_root"] is None, "wrong OS member")
        producer(row["producer"], member["project"], sources)
        require(row["producer"]["job"] not in jobs, "duplicate OS producer")
        jobs.add(row["producer"]["job"])
        check_executor(row["executor"])
        artifacts = row["artifacts"]
        fields(artifacts, "image" if stage == "stage2" else "normal debug", "OS artifacts")
        for image in artifacts.values():
            match(image, IMAGE, "OS image")
        require(len({image.split("@")[1] for image in artifacts.values()}) == len(artifacts), "duplicate OS image")
        match(member["cpu"], TOKEN, "CPU")
        match(member["variant"], TOKEN, "variant")
        fields(member["compatibility"], "kernel modules_abi firmware bootloader" if stage == "stage2" else "", "OS compatibility")
        fields(member["bases"], "normal debug" if stage == "stage1" else "image", "OS bases")
        for image in member["bases"].values():
            match(image, IMAGE, "OS base")
    for row in outputs.values():
        member = row["member"]
        if member["stage"] == "stage0":
            continue
        if member["stage"] == "stage1":
            parent = "stage0-" + member["cpu"]
            require(parent in outputs and member["bases"] == outputs[parent]["artifacts"], "wrong Stage 1 bases")
        else:
            parent = "stage1-" + member["cpu"] + "-" + member["variant"]
            require(parent in outputs and member["bases"]["image"] == outputs[parent]["artifacts"].get("debug"),
                    "wrong Stage 2 base")
    return outputs


def ordinary_inputs(pins: Any, inventory: Any, inputs: Any):
    fields(pins, "release inventory_digest inputs_digest publications_digest", "ordinary pins")
    match(pins["release"], TOKEN, "release")
    require(pins["inventory_digest"] == digest(inventory) and pins["inputs_digest"] == digest(inputs),
            "ordinary: changed inventory or build inputs")
    outputs = ordinary_inventory(inventory)
    fields(inputs, "release os_inventory_sha256 builds", "ordinary inputs")
    require(inputs["release"] == inventory["release"] == pins["release"]
            and inputs["os_inventory_sha256"] == pins["inventory_digest"][7:], "ordinary: stale inventory")
    require(type(inputs["builds"]) is list and 0 < len(inputs["builds"]) <= 128, "ordinary: invalid builds")
    selected, jobs, containers = {}, set(), set()
    for build in inputs["builds"]:
        fields(build, "host builder container job pipeline predecessor stage2 stage3 compatibility "
               "executor executor_config runner_digest served_config", "ordinary build")
        host = build["host"]
        match(host, HOST, "host")
        match(build["builder"], HOST, "builder")
        for key in ("stage3", "served_config"):
            match(build[key], SHA, key)
        for key in ("container", "executor_config"):
            match(build[key], HEX64, key)
        check_executor(build["executor"])
        # Runner and resolved executor references need not be identical.
        match(build["runner_digest"], IMAGE, "runner image")
        for key in ("pipeline", "job"):
            require(type(build[key]) is int and build[key] > 0, "invalid Stage 3 producer")
        require(host not in selected and build["job"] not in jobs and build["container"] not in containers,
                "ordinary: duplicate host, producer or container")
        jobs.add(build["job"])
        containers.add(build["container"])
        match(build["predecessor"], TOKEN, "predecessor")
        require(build["predecessor"] in outputs, "missing predecessor")
        parent = outputs[build["predecessor"]]
        require(parent["member"]["stage"] == "stage2"
                and build["stage2"] == parent["artifacts"]["image"]
                and build["compatibility"] == parent["member"]["compatibility"], "ordinary: wrong predecessor")
        fields(build["compatibility"], "kernel modules_abi firmware bootloader", "compatibility")
        for item in build["compatibility"].values():
            text(item, "compatibility")
        platform = parent["member"]["platform"]
        match(platform, TOKEN, "platform")
        selected[host] = (build, platform)
    return selected


def validate_ordinary(pins: Any, inventory: Any, inputs: Any, publications: Any):
    selected = ordinary_inputs(pins, inventory, inputs)
    fields(publications, "schema kind release inputs_digest outputs", "ordinary publications")
    require(type(publications["schema"]) is int and publications["schema"] == 1
            and publications["kind"] == "nest_ordinary_publications"
            and publications["release"] == pins["release"] and publications["inputs_digest"] == pins["inputs_digest"]
            and digest(publications) == pins["publications_digest"], "ordinary: stale publications")
    rows: list[Any] = publications["outputs"]
    require(type(rows) is list and len(rows) == len(selected), "ordinary: incomplete publications")
    outputs: dict[str, Any] = {}
    seen = set()
    for row in rows:
        fields(row, "host build_digest identity export finish", "ordinary publication")
        host = row["host"]
        match(host, HOST, "publication host")
        require(host in selected and host not in outputs, "ordinary: unknown or duplicate publication")
        build, platform = selected[host]
        require(row["build_digest"] == digest(build), "ordinary: stale build")
        identity = row["identity"]
        fields(identity, "path verified evidence_digest", "ordinary identity")
        require(identity["path"] == "/nest/hosts/" + host and identity["verified"] is True, "unverified host identity")
        match(identity["evidence_digest"], DIGEST, "identity evidence")
        export, finish = row["export"], row["finish"]
        fields(export, "archive_digest content_digest", "export")
        fields(finish, "archive_digest root", "finish")
        root = finish["root"]
        fields(root, "path dataset_guid content_digest", "root")
        match(root["dataset_guid"], r"[1-9][0-9]{0,19}", "dataset GUID")
        match(root["content_digest"], DIGEST, "content digest")
        match(export["archive_digest"], DIGEST, "archive digest")
        require(root["path"] == "/nest/releases/" + pins["release"] + "/hosts/" + host
                and root["content_digest"] == export["content_digest"]
                and finish["archive_digest"] == export["archive_digest"], "ordinary: publication mismatch")
        for value in (root["dataset_guid"], root["content_digest"], export["archive_digest"], identity["evidence_digest"]):
            require(value not in seen, "ordinary: reused publication evidence")
            seen.add(value)
        outputs[host] = {"member": {"id": "stage3-" + host, "platform": platform,
                                    "compatibility": build["compatibility"]}, "artifacts": {"root": root}}
    manifest = {"schema": 1, "kind": ORDINARY, "pins": pins, "inventory": inventory,
                "inputs": inputs, "publications": publications}
    return manifest, outputs


def generation_binding(manifest: Any, policies: Any, scope: Any = None):
    """Reconcile local generation assertions with a complete runtime manifest.

    This is metadata admission, not independent resource or approval evidence.
    The native producer still checks actual content, host and dataset identities.
    """
    if type(manifest) is dict and manifest.get("kind") == ORDINARY:
        fields(manifest, "schema kind pins inventory inputs publications", "ordinary manifest")
        checked, outputs = validate_ordinary(manifest["pins"], manifest["inventory"], manifest["inputs"],
                                             manifest["publications"])
        release = checked["pins"]["release"]
    else:
        fields(manifest, "schema kind expectations candidate", "manifest")
        require(type(manifest["schema"]) is int and manifest["schema"] == 1
                and manifest["kind"] == "nest_release_manifest", "manifest: unsupported schema/kind")
        checked = validate(manifest["expectations"], manifest["candidate"])
        release = checked["expectations"]["release"]
        outputs = {row["member"]["host"]: row for row in checked["candidate"]["outputs"]
                   if row["member"]["stage"] == "stage3"}
    require(canonical(checked) == canonical(manifest), "manifest: inconsistent content")
    runtime = digest(checked)
    require(type(policies) is dict and 0 < len(policies) <= 128, "generation: invalid host scope")
    bindings = {}
    host_policies: dict[str, Any] = policies
    for hostname, policy in host_policies.items():
        match(hostname, r"[a-z0-9][a-z0-9-]{0,62}", "generation host")
        require(hostname in outputs and type(policy) is dict, "generation: missing host output")
        output = outputs[hostname]
        root = output["artifacts"]["root"]
        require(policy.get("hostname") == hostname and policy.get("release") == runtime
                and policy.get("build_release") == release
                and policy.get("source") == root["path"]
                and policy.get("content_digest") == root["content_digest"]
                and policy.get("destination") == "/var/lib/nest/generations/" + runtime.split(":")[1],
                "generation: publication/runtime/content mismatch")
        bindings[hostname] = {"member": output["member"]["id"], "root": root,
                              "platform": output["member"]["platform"],
                              "kernel": output["member"]["compatibility"]["kernel"]}
    if scope is not None:
        require(type(scope) is dict and scope.get("release") == runtime, "generation: wave release mismatch")
        # The immutable root records its build source. The wave independently
        # selects the main catalog to apply after boot; a tooling/catalog fix
        # must not force an otherwise unchanged OS generation to be rebuilt.
        match(scope.get("config_source"), SHA, "wave catalog source")
        hosts = scope.get("hosts")
        require(type(hosts) is list and all(type(host) is dict for host in hosts)
                and len(hosts) == len(bindings) and {host.get("name") for host in hosts} == set(bindings),
                "generation: incomplete wave scope")
        for host in hosts:
            bound = bindings[host["name"]]
            require(host.get("kernel") == bound["kernel"] and host.get("platform") == bound["platform"],
                    "generation: wave compatibility mismatch")
    return {"schema": 1, "kind": "nest_generation_release_binding", "manifest_digest": runtime,
            "hosts": bindings, "resource_verification": "not_performed", "reset_authorized": False}


def retain(directory, payload):
    """No-clobber local artifact publication, not a release alias or ZFS publisher."""
    directory = Path(directory)
    require(directory.is_absolute() and directory.resolve() == directory and directory.is_dir(),
            "output directory must already exist and be canonical")
    target = directory / ("release-" + hashlib.sha256(payload).hexdigest() + ".json")
    fd, temporary = tempfile.mkstemp(prefix=".release-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            pass
        directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        require(not target.is_symlink() and target.is_file(), "retained artifact is not a regular file")
        with open(target, "rb") as stream:
            require(stream.read(len(payload) + 1) == payload, "retained artifact conflicts with expected bytes")
        return str(target)
    finally:
        os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--ordinary-pins", help="independent ordinary release and digest pins JSON")
    parser.add_argument("--inventory")
    parser.add_argument("--build-inputs")
    mode.add_argument("--expectations", help="independently frozen input and member selection JSON")
    parser.add_argument("--candidate", required=True, help="actual producer output JSON")
    parser.add_argument("--output-dir", help="optional existing canonical durable directory; default is read-only")
    args = parser.parse_args()
    try:
        record = load(args.candidate, exact=bool(args.ordinary_pins))
        if args.ordinary_pins:
            require(args.inventory and args.build_inputs, "ordinary: inventory and build inputs required")
            expected = load(args.ordinary_pins)
            manifest, _ = validate_ordinary(expected, load(args.inventory, exact=True),
                                            load(args.build_inputs, exact=True), record)
        else:
            require(args.inventory is None and args.build_inputs is None, "unexpected ordinary inputs")
            expected = load(args.expectations)
            manifest = validate(expected, record)
        payload = canonical(manifest)
        path = retain(args.output_dir, payload) if args.output_dir else None
        print(json.dumps({"schema": 1, "kind": "nest_release_manifest_validation",
                          "release": expected["release"], "manifest_digest": digest(manifest),
                          "expectations_digest": digest(expected), "members": len(record["outputs"]),
                          "path": path, "readback_verified": path is not None,
                          "resource_verification": "not_performed", "promotion_authorized": False}, sort_keys=True))
        return 0
    except (Invalid, OSError, RecursionError, TypeError) as exc:
        # Never leak filesystem names, submitted fields or producer secret material.
        message = str(exc) if isinstance(exc, Invalid) else "unreadable or invalid input/output"
        print(json.dumps({"schema": 1, "error": message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
