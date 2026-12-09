#!/usr/bin/env python3
"""Run the real managed wrapper with disposable command fakes, never Puppet."""

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/run_puppet.sh"
FAKE = '''#!/bin/sh
printf '%s\\n' "${0##*/} $*" >> "$FIXTURE_CALLS"
case "${0##*/}" in
  uname) printf '%s\\n' Linux ;;
  id) printf '%s\\n' 0 ;;
  ruby) printf '%s\\n' "$FIXTURE_PRIVATE" ;;
  puppet)
    if [ "$1" = config ]; then printf '%s\\n' fixture; exit 0; fi
    if [ -n "${FIXTURE_ARGV:-}" ]; then
      printf '%s\\n' "$@" > "$FIXTURE_ARGV"
    fi
    exit "$FIXTURE_EXIT" ;;
  systemctl)
    [ "$1" = show ] || exit 1
    case "$2:$3" in
      puppet-run.service:--property=Job) printf '%s\\n' "${FIXTURE_SERVICE_JOB:-0}" ;;
      *:--property=Job) printf '%s\\n' '' ;;
      *:--property=ActiveState) printf '%s\\n' inactive ;;
      *:--property=MainPID|*:--property=ControlPID) printf '%s\\n' 0 ;;
      *) exit 1 ;;
    esac ;;
  flock) exit "${FIXTURE_FLOCK_EXIT:-0}" ;;
  *) exit 99 ;;
esac
'''


class NativePuppetExitTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="nest-puppet-exit-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.calls = self.root / "calls"
        for name in ("uname", "id", "ruby", "puppet", "systemctl", "flock"):
            path = self.root / name
            path.write_text(FAKE)
            path.chmod(0o700)

    def invoke(self, native, preserve=None, args=(), flock_exit=0, extra_env=None):
        self.calls.write_text("")
        env = {"PATH": str(self.root), "FIXTURE_CALLS": str(self.calls),
               "FIXTURE_ARGV": str(self.root / "argv"), "FIXTURE_FLOCK_EXIT": str(flock_exit),
               "FIXTURE_EXIT": str(native), "PUPPET_AGENT_LOCK_FILE": str(self.root / "lock")}
        if preserve is not None:
            env["PUPPET_PRESERVE_DETAILED_EXIT"] = preserve
        env.update(extra_env or {})
        result = subprocess.run(["/bin/sh", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=10)
        return result, self.calls.read_text().splitlines()

    def test_legacy_and_explicit_false_keep_zero_two_success_mapping(self):
        for preserve in (None, "false"):
            for native in (0, 1, 2, 4, 6, 37):
                with self.subTest(preserve=preserve, native=native):
                    result, calls = self.invoke(native, preserve)
                    self.assertEqual(result.returncode, 0 if native == 2 else native)
                    self.assertEqual(calls.count("puppet agent --test"), 1)

    def test_opt_in_retains_every_native_exit_without_implicit_repeat(self):
        for native in (0, 1, 2, 4, 6, 37):
            with self.subTest(native=native):
                result, calls = self.invoke(native, "true")
                self.assertEqual(result.returncode, native)
                self.assertEqual(calls.count("puppet agent --test"), 1)
                self.assertEqual(sum(call.startswith("flock -n ") for call in calls), 1)

    def test_malformed_selection_refuses_before_service_or_lock_commands(self):
        for preserve in ("TRUE", " true", "1"):
            with self.subTest(preserve=preserve):
                result, calls = self.invoke(0, preserve)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])
                self.assertFalse((self.root / "lock").exists())

    def test_private_report_arguments_are_forwarded_without_shell_reparsing(self):
        args = ["--lastrunreport", "/private path/$(must-not-execute).yaml", "--tags="]
        result, _calls = self.invoke(0, "true", args=args)
        self.assertEqual(result.returncode, 0)
        self.assertEqual((self.root / "argv").read_text().splitlines(), ["agent", "--test", *args])

    def test_failed_blocking_lock_never_runs_native_agent(self):
        result, calls = self.invoke(0, "true", flock_exit=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(call.startswith("puppet ") for call in calls))

    def test_catalog_binding_refuses_before_service_or_lock_commands(self):
        for binding in ({"PUPPET_EXPECTED_REVISION": "a" * 40},
                        {"PUPPET_CATALOG_SHA256": "b" * 64},
                        {"PUPPET_EXPECTED_REVISION": "wrong", "PUPPET_CATALOG_SHA256": "b" * 64}):
            with self.subTest(binding=binding):
                result, calls = self.invoke(0, extra_env=binding)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])
                self.assertFalse((self.root / "lock").exists())


    def test_guarded_run_refuses_a_queued_service_after_acquiring_lock(self):
        # Stub catalog staging; exercise the real wrapper and scheduler check.
        result, calls = self.invoke(0, extra_env={
            "PUPPET_EXPECTED_REVISION": "a" * 40, "PUPPET_CATALOG_SHA256": "b" * 64,
            "FIXTURE_PRIVATE": str(self.root / "private"), "FIXTURE_SERVICE_JOB": "99",
        })
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(call.startswith("puppet agent ") for call in calls))
        lock = next(i for i, call in enumerate(calls) if call.startswith("flock -n "))
        check = calls.index("systemctl show puppet-run.service --property=Job --value")
        self.assertLess(lock, check)


if __name__ == "__main__":
    unittest.main()
