import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "produce_puppet_catalog.py"
spec = importlib.util.spec_from_file_location("produce_puppet_catalog", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ProducerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.checkout = self.root / "checkout"
        self.checkout.mkdir()
        self.git(self.checkout, "init", "-q")
        (self.checkout / "environment.conf").write_text(f"modulepath = modules\nconfig_version = /usr/bin/git -C {self.checkout} rev-parse HEAD\n")
        (self.checkout / "manifests").mkdir()
        (self.checkout / "manifests" / "site.pp").write_text('node "fixture.example" { notify { "inert": } }\n')
        (self.checkout / "modules").mkdir()
        self.expected = self.commit(self.checkout)
        self.destination = self.root / "private"
        self.destination.mkdir(mode=0o700)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def git(path, *args):
        return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()

    def commit(self, path):
        self.git(path, "add", "-A")
        self.git(path, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
        return self.git(path, "rev-parse", "HEAD")

    def test_compiles_exact_checkout_and_keeps_catalog_private_with_receipt(self):
        native, broker = "a" * 40, "b" * 40
        (self.checkout / "manifests" / "site.pp").write_text(
            "define vcsrepo(String $revision) {}\n"
            "exec { 'sync_hermes_source': "
            f"command => '/usr/bin/python3.13 /opt/hermes-agent/bin/hermes-source-sync /opt/hermes-agent/src nest --commit {native}' }}\n"
            f"vcsrepo {{ '/opt/hermes-agent/agent-request-broker': revision => '{broker}' }}\n"
        )
        revision = self.commit(self.checkout)
        result = module.produce(self.checkout, revision, "fixture.example", self.destination,
                                native_commit=native, broker_revision=broker)
        catalog = (self.destination / "catalog.json").read_bytes()
        self.assertEqual(result["sha256"], hashlib.sha256(catalog).hexdigest())
        self.assertEqual(result["native_commit"], native)
        self.assertEqual(result["broker_revision"], broker)
        self.assertEqual((self.destination / "catalog.json").stat().st_mode & 0o777, 0o600)

    def test_refuses_deferred_source_in_scoped_install_without_publishing(self):
        native, broker = "a" * 40, "b" * 40
        manifest = self.checkout / "manifests" / "site.pp"
        manifest.write_text(
            "define vcsrepo(String $revision) {}\n"
            "exec { 'sync_hermes_source': "
            f"command => '/usr/bin/python3.13 /opt/hermes-agent/bin/hermes-source-sync /opt/hermes-agent/src nest --commit {native}' }}\n"
            f"vcsrepo {{ '/opt/hermes-agent/agent-request-broker': revision => '{broker}' }}\n"
            "file { '/unused-fixture': source => 'puppet:///modules/fixture/other' }\n"
            "file { '/selected-fixture': tag => 'hermes_source', %s }\n"
            % "source => 'puppet:///modules/fixture/installer'"
        )
        revision = self.commit(self.checkout)
        with self.assertRaisesRegex(ValueError, "deferred File source"):
            module.produce(self.checkout, revision, "fixture.example", self.destination,
                           native_commit=native, broker_revision=broker)
        self.assertEqual(list(self.destination.iterdir()), [])
        manifest.write_text(manifest.read_text().replace(
            "source => 'puppet:///modules/fixture/installer'", "content => 'exact bytes'"))
        revision = self.commit(self.checkout)
        module.produce(self.checkout, revision, "fixture.example", self.destination,
                       native_commit=native, broker_revision=broker)
        self.assertTrue((self.destination / "catalog.json").is_file())

    def test_refuses_unbound_native_option_and_unrelated_broker_resource(self):
        resources = [
            {"type": "Exec", "title": "sync_hermes_source",
             "parameters": {"command": f"sync {self.expected} --commit {'b' * 40}"}},
            {"type": "Vcsrepo", "title": "/opt/hermes/agent-request-broker",
             "parameters": {"revision": self.expected}},
        ]
        raw = json.dumps({"name": "fixture.example", "version": self.expected,
                          "environment": "accepted_" + self.expected,
                          "catalog_uuid": "00000000-0000-0000-0000-000000000000",
                          "resources": resources}).encode()
        with self.assertRaisesRegex(ValueError, "compiled resource pin mismatch"):
            module.produce(self.checkout, self.expected, "fixture.example", self.destination,
                           native_commit=self.expected, broker_revision=self.expected,
                           compile_bytes=lambda *args: raw)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_requires_exact_manifest_bytes_before_compiling(self):
        manifest = self.checkout / "manifests" / "site.pp"
        self.git(self.checkout, "update-index", "--assume-unchanged", "manifests/site.pp")
        manifest.write_text('node "fixture.example" { notify { "different fixture" : } }\n')
        self.assertEqual(self.git(self.checkout, "status", "--porcelain"), "")
        with self.assertRaisesRegex(ValueError, "immutable source bytes"):
            module.produce(self.checkout, self.expected, "fixture.example", self.destination,
                           native_commit=self.expected, broker_revision=self.expected,
                           compile_bytes=lambda *args: self.fail("compiler invoked before byte verification"))
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_refuses_changed_checkout_before_compiling(self):
        (self.checkout / "manifests" / "site.pp").write_text('node "fixture.example" { notify { "changed": } }\n')
        self.commit(self.checkout)
        with self.assertRaises(ValueError):
            module.produce(self.checkout, self.expected, "fixture.example", self.destination,
                           native_commit=self.expected, broker_revision=self.expected,
                           compiler="/usr/sbin/puppet")
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_refuses_compiler_output_with_wrong_identity(self):
        def wrong(*args, **kwargs):
            return json.dumps({"name": "fixture.example", "version": self.expected,
                               "environment": "accepted_" + self.expected,
                               "catalog_uuid": "00000000-0000-0000-0000-000000000000",
                               "resources": []}).encode()
        with self.assertRaises(ValueError):
            module.produce(self.checkout, self.expected, "fixture.example", self.destination,
                           native_commit=self.expected, broker_revision=self.expected, compile_bytes=wrong)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_verifies_only_the_declared_pinned_private_sibling_links(self):
        nest = self.checkout / "modules/nest"
        private = self.checkout / "modules/private"
        for path in (nest / "files", private / "files"):
            path.mkdir(parents=True)
        target = private / "files/inert"
        target.write_text("fixture\n")
        (nest / "files/private").symlink_to("../../private/files")
        for path in (nest, private):
            self.git(path, "init", "-q")
        pins = {str(p): self.commit(p) for p in (nest, private)}
        self.assertEqual(module.verify_module_pins(self.checkout, pins), [nest.parent])
        with self.assertRaisesRegex(ValueError, "module identities incomplete"):
            module.verify_module_pins(self.checkout, {str(nest): pins[str(nest)]})
        target.write_text("unverified\n")
        with self.assertRaisesRegex(ValueError, "immutable source bytes differ"):
            module.verify_module_pins(self.checkout, pins)
        target.write_text("fixture\n")
        (nest / "files/alternate").symlink_to("../../private/files")
        pins[str(nest)] = self.commit(nest)
        with self.assertRaisesRegex(ValueError, "immutable source type or mode mismatch"):
            module.verify_module_pins(self.checkout, pins)

    def test_requires_independent_module_pin_for_each_materialized_module(self):
        module_dir = self.checkout / "modules" / "unpinned"
        module_dir.mkdir()
        (module_dir / "metadata.json").write_text('{"name":"fixture-unpinned"}')
        self.commit(self.checkout)
        with self.assertRaises(ValueError):
            module.produce(self.checkout, self.expected, "fixture.example", self.destination,
                           native_commit=self.expected, broker_revision=self.expected,
                           compiler="/usr/sbin/puppet")


if __name__ == "__main__":
    unittest.main()
