import hashlib
import importlib.util
import json
import os
import stat
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

TASK = Path(__file__).resolve().parents[2] / "scripts" / "stage_puppet_catalog.py"
spec = importlib.util.spec_from_file_location("stage_puppet_catalog", TASK)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class StageCatalogTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.catalog = json.dumps({"name": "fixture.example", "version": "a" * 40,
                                   "environment": "accepted_" + "a" * 40,
                                   "catalog_uuid": "550e8400-e29b-41d4-a716-446655440000"}).encode()
        self.digest = hashlib.sha256(self.catalog).hexdigest()

    def tearDown(self):
        self.temp.cleanup()

    def stage(self, **changes):
        params = {"catalog": self.catalog.decode(), "expected_sha256": self.digest,
                  "certname": "fixture.example", "environment": "accepted_" + "a" * 40,
                  "revision": "a" * 40}
        params.update(changes)
        lstat = Path.lstat

        def root_owned(path, **kwargs):
            info = lstat(path, **kwargs)
            mode = info.st_mode if path == self.root else stat.S_IFDIR | 0o755
            return type("DirectoryInfo", (), {"st_uid": 0, "st_mode": mode})()

        # Model protected ancestry without privileges; real scratch writes
        # and the staging directory's mode still pass through the real code.
        with patch.object(module, "ROOT", self.root), patch.object(os, "geteuid", return_value=0), patch.object(Path, "lstat", root_owned):
            return module.stage(params)

    def test_rejects_caller_selected_output_directory(self):
        with self.assertRaises(ValueError):
            self.stage(output_dir=str(self.root))

    def test_refuses_writable_staging_directory(self):
        self.root.chmod(0o777)
        with self.assertRaises(ValueError):
            self.stage()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_stages_exact_compiler_bytes_under_digest_name(self):
        self.assertEqual(self.stage(), {
            "staged": True, "sha256": self.digest, "certname": "fixture.example",
            "revision": "a" * 40, "environment": "accepted_" + "a" * 40,
            "uuid": "550e8400-e29b-41d4-a716-446655440000",
        })
        path = self.root / (self.digest + ".json")
        self.assertEqual(path.read_bytes(), self.catalog)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_refuses_catalog_without_canonical_uuid(self):
        for value in (None, "550E8400-E29B-41D4-A716-446655440000", "not-a-uuid"):
            with self.subTest(value=value):
                doc = json.loads(self.catalog)
                if value is None:
                    del doc["catalog_uuid"]
                else:
                    doc["catalog_uuid"] = value
                raw = json.dumps(doc)
                with self.assertRaisesRegex(ValueError, "catalog UUID"):
                    self.stage(catalog=raw, expected_sha256=hashlib.sha256(raw.encode()).hexdigest())
                self.assertEqual(list(self.root.iterdir()), [])

    def test_rejects_mismatched_authority_without_replacing_existing_catalog(self):
        self.stage()
        path = self.root / (self.digest + ".json")
        before = path.read_bytes()
        for change in ({"expected_sha256": "b" * 64}, {"certname": "other.example"},
                       {"environment": "wrong"}, {"revision": "c" * 40}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.stage(**change)
            self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
