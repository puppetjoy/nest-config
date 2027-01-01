from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import json
import hashlib
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import textwrap
from typing import cast
import unittest
from unittest import mock
import zipfile


sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER = REPO_ROOT / "files" / "hermes-backup-generation"
PROFILES = ("talon", "star", "beryl", "quill")
loader = importlib.machinery.SourceFileLoader('hermes_generation', str(HELPER))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
generation = importlib.util.module_from_spec(spec)
loader.exec_module(generation)


class CaptureReleaseTest(unittest.TestCase):
    def check_release(self, mounts, status, *, guids='123 123 123 123 123', destroys='',
                      backup=0, unmount=0, create=0, expected_umount=0, expected_destroy=0):
        plan = (REPO_ROOT / 'plans/app/hermes/backup.pp').read_text()
        script = plan.split('@(CAPTURE)\n', 1)[1].split('| CAPTURE', 1)[0]
        # Separate input streams also advance in command substitutions. No real
        # storage commands are on PATH, even if the plan changes unexpectedly.
        mocks = r'''
            set -euo pipefail
            exec 3<<<"$1" 4<<<"$2" 5<<<"$3" 6>&2
            capture_source=owl/crypt/home/joy@hermes-capture-abcd1234
            capture_path=/home/joy/.zfs/snapshot/hermes-capture-abcd1234
            capture_helper=/unused
            awk_bin=$(command -v awk)
            PATH=/nonexistent
            awk() { "$awk_bin" "$@"; }
            rm() { echo "rm $*" >&2; }
            sleep() { :; }
            umount() { echo "umount $*" >&2; return "$UNMOUNT"; }
            zfs() {
                echo "zfs $*" >&6
                case "$*" in
                    "snapshot $capture_source") return "$CREATE" ;;
                    "get -Hp -o value guid $capture_source") read -r guid <&4 && echo "$guid" ;;
                    "get -Hp -o value creation $capture_source") echo 100 ;;
                    "destroy $capture_source")
                        read -r result <&5 || return 9
                        case "$result" in
                            ok) return 0 ;;
                            busy) echo "cannot destroy snapshot $capture_source: dataset is busy" >&2 ;;
                            *) echo denied >&2 ;;
                        esac
                        return 1 ;;
                    *) return 9 ;;
                esac
            }
            findmnt() {
                [[ "$*" == '-krnC -o ID,PARENT,SOURCE,TARGET,FSTYPE,FSROOT,FS-OPTIONS' ]] || return 9
                echo '52 46 owl/crypt/home/joy /home/joy zfs / rw'
                read -r row <&3 || return 9
                case "$row" in
                    absent) ;;
                    foreign) echo "71 52 tmpfs $capture_path tmpfs / rw" ;;
                    stacked) printf '%s\n' "71 52 $capture_source $capture_path zfs / ro"{,} ;;
                    error) return 1 ;;
                    *) echo "$row 52 $capture_source $capture_path zfs / ro,xattr" ;;
                esac
            }
        '''
        result = subprocess.run(
            ['bash', '-c', mocks + script + '\nbackup() { return "$BACKUP"; }; backup', 'capture',
             mounts.replace(' ', '\n'), guids.replace(' ', '\n'), destroys.replace(' ', '\n')],
            env={'BACKUP': str(backup), 'UNMOUNT': str(unmount), 'CREATE': str(create)},
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        calls = result.stderr.splitlines()
        self.assertEqual(calls.count('rm -f -- /unused'), int(not create), calls)
        self.assertEqual([s for s in calls if s.startswith('umount ')],
                         ['umount -ci -- /home/joy/.zfs/snapshot/hermes-capture-abcd1234'] * expected_umount)
        self.assertEqual([s for s in calls if s.startswith('zfs destroy ')],
                         ['zfs destroy owl/crypt/home/joy@hermes-capture-abcd1234'] * expected_destroy)

    def test_normal_release(self):
        self.check_release('71 71 absent', 0, destroys='ok', expected_umount=1, expected_destroy=1)
        self.check_release('absent absent', 0, destroys='ok', expected_destroy=1)
        self.check_release('absent absent', 37, backup=37, destroys='ok', expected_destroy=1)

    def test_refuse_drift_and_errors(self):
        self.check_release('', 7, create=7)
        for rows in ['foreign', 'stacked', 'error', '71 72']:
            with self.subTest(rows=rows):
                self.check_release(rows, 1)
        self.check_release('71 71 absent', 1, guids='123 123 456', expected_umount=1)
        self.check_release('71', 1, guids='123 456')
        self.check_release('71 71', 1, unmount=1, expected_umount=1)
        self.check_release('71 71 72', 1, expected_umount=1)
        self.check_release('absent absent', 1, destroys='denied', expected_destroy=1)

    def test_busy_is_bounded_and_revalidated(self):
        self.check_release('71 71 absent absent', 0, destroys='busy ok', expected_umount=1, expected_destroy=2)
        self.check_release('absent absent absent', 1, guids='123 123 456', destroys='busy', expected_destroy=1)
        for backup in [0, 37]:
            self.check_release('absent absent absent absent', backup or 1, backup=backup,
                               destroys='busy busy busy', expected_destroy=3)


class HermesBackupGenerationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.backup_dir = self.root / "backups"
        self.call_log = self.root / "calls"
        self.fake_hermes = self.root / "hermes"
        self.fake_hermes.write_text(
            textwrap.dedent(
                f"""\
                #!{sys.executable}
                import os
                from pathlib import Path
                import sys
                import zipfile

                args = sys.argv[1:]
                if args[0] != "backup" or args[1] != "--output":
                    raise SystemExit(2)
                output = Path(args[2])
                if not output.is_relative_to(Path(os.environ['TMPDIR'])):
                    raise SystemExit('capture output must be inside local native scratch')
                print('native progress belongs on stderr, not the JSON receipt')
                with Path(os.environ["HERMES_TEST_CALL_LOG"]).open("a") as log:
                    log.write("backup\\n")
                with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr("config.yaml", "model: test\\n")
                    archive.writestr("auth.json", '{{"providers": {{}}}}\\n')
                    archive.writestr("kanban.db", "shared-kanban")
                    for profile in {PROFILES!r}:
                        archive.writestr(f"profiles/{{profile}}/config.yaml", f"profile: {{profile}}\\n")
                """
            ),
            encoding="utf-8",
        )
        self.fake_hermes.chmod(0o700)
        self.environment = os.environ.copy()
        self.environment["HERMES_TEST_CALL_LOG"] = str(self.call_log)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_helper(self, *args: str) -> dict[str, object]:
        result = subprocess.run(
            [sys.executable, str(HELPER), *args],
            check=True,
            capture_output=True,
            env=self.environment,
            text=True,
        )
        return json.loads(result.stdout)

    def backup(self, checkpoint: str, retain: int = 24, *extra: str) -> dict[str, object]:
        return self.run_helper(
            "backup",
            "--backup-dir",
            str(self.backup_dir),
            "--hermes-bin",
            str(self.fake_hermes),
            "--stage-dir",
            str(self.root / 'stage'),
            "--checkpoint",
            checkpoint,
            "--retain",
            str(retain),
            *extra,
        )

    def test_capture_is_local_and_final_receipt_matches_bytes(self) -> None:
        result = self.backup('local-capture')
        archive = self.backup_dir / str(result['archive'])
        self.assertEqual(result['sha256'], hashlib.sha256(archive.read_bytes()).hexdigest())
        receipt = json.loads(archive.with_suffix('.json').read_text())
        self.assertEqual(receipt['sha256'], result['sha256'])
        self.assertEqual(stat.S_IMODE(archive.with_suffix('.json').stat().st_mode), 0o600)
        self.assertEqual(list((self.root / 'stage').iterdir()), [])
        self.assertEqual(list(self.backup_dir.glob('*.transfer')), [])

    def verify_args(self, receipt: dict[str, object]):
        args = generation.parser().parse_args([
            'verify', '--backup-dir', str(self.backup_dir), '--checkpoint', str(receipt['checkpoint']),
            '--expected-sha256', str(receipt['sha256']), '--max-age-seconds', '3600',
        ])
        args.required_profile = list(PROFILES)
        return args

    def test_verify_reads_exact_generation_without_capture_prune_or_content_output(self) -> None:
        self.backup('previous')
        receipt = self.backup('current')
        before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_mode) for path in self.backup_dir.iterdir()}
        result = self.run_helper('verify', '--backup-dir', str(self.backup_dir), '--checkpoint', 'current',
                                 '--expected-sha256', str(receipt['sha256']), '--max-age-seconds', '3600')
        self.assertEqual(result['action'], 'verified')
        self.assertEqual(result['sha256'], receipt['sha256'])
        self.assertFalse(result['restore_verified'])
        self.assertFalse(result['execution_authorized'])
        self.assertNotIn('providers', json.dumps(result))
        self.assertEqual(self.call_log.read_text(), 'backup\nbackup\n')
        after = {path.name: (path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_mode) for path in self.backup_dir.iterdir()}
        self.assertEqual(after, before)

    def test_verify_missing_storage_or_lock_does_not_initialize_it(self) -> None:
        args = self.verify_args({'checkpoint': 'missing', 'sha256': 'a' * 64})
        with self.assertRaises(FileNotFoundError):
            generation.verify_generation(args)
        self.assertFalse(self.backup_dir.exists())
        self.backup_dir.mkdir(mode=0o700)
        with self.assertRaises(FileNotFoundError):
            generation.verify_generation(args)
        self.assertEqual(list(self.backup_dir.iterdir()), [])

    def test_verify_refuses_busy_retention_lock_without_waiting(self) -> None:
        args = self.verify_args(self.backup('locked'))
        with (self.backup_dir / '.generation.lock').open('rb') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                generation.verify_generation(args)

    def test_verify_refuses_same_size_corruption_and_wrong_expected_digest(self) -> None:
        receipt = self.backup('corrupt-verification')
        args = self.verify_args(receipt)
        args.expected_sha256 = 'a' * 64
        with self.assertRaises(RuntimeError):
            generation.verify_generation(args)
        args.expected_sha256 = receipt['sha256']
        archive = self.backup_dir / str(receipt['archive'])
        raw = bytearray(archive.read_bytes())
        raw[50] ^= 1
        archive.write_bytes(raw)
        with self.assertRaises(RuntimeError):
            generation.verify_generation(args)

    def test_verify_refuses_malformed_incomplete_or_miscounted_receipts(self) -> None:
        receipt = self.backup('bad-receipt')
        args = self.verify_args(receipt)
        path = self.backup_dir / 'hermes-home-bad-receipt.json'
        original = json.loads(path.read_text())
        mutations = [[], None, {'verified': False}, {'format': 'profile-backup'}, {'members': 999},
                     {'bytes': True}, {'required_shared': []}, {'required_profiles': None},
                     {'required_profiles': [{}]}, {'required_profiles': ['talon']},
                     {'created_at': '2030-02-30T00:00:00Z'}, {'created_at': '2030-01-01T00:00:00+00:00'}]
        for mutation in mutations:
            changed = dict(original, **mutation) if isinstance(mutation, dict) else mutation
            path.write_text(json.dumps(changed))
            with self.subTest(mutation=mutation), self.assertRaises((RuntimeError, ValueError)):
                generation.verify_generation(args)

    def test_verify_checks_age_after_hash_and_refuses_future_timestamp(self) -> None:
        receipt = self.backup('age')
        args = self.verify_args(receipt)
        path = self.backup_dir / 'hermes-home-age.json'
        metadata = json.loads(path.read_text())
        metadata['created_at'] = '2030-01-01T00:00:00Z'
        path.write_text(json.dumps(metadata))
        for hour, allowed in [(0, True), (1, True), (2, False)]:
            with self.subTest(hour=hour), mock.patch.object(generation, 'datetime', wraps=datetime) as clock:
                clock.now.return_value = datetime(2030, 1, 1, hour, tzinfo=timezone.utc)
                if allowed:
                    self.assertEqual(generation.verify_generation(args)['action'], 'verified')
                else:
                    with self.assertRaises(RuntimeError):
                        generation.verify_generation(args)
        with mock.patch.object(generation, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = datetime(2029, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
            with self.assertRaises(RuntimeError):
                generation.verify_generation(args)

    def test_verify_refuses_public_files_and_symlinks_without_permission_repair(self) -> None:
        receipt = self.backup('private')
        args = self.verify_args(receipt)
        self.backup_dir.chmod(0o755)
        with self.assertRaises(RuntimeError):
            generation.verify_generation(args)
        self.assertEqual(stat.S_IMODE(self.backup_dir.stat().st_mode), 0o755)
        self.backup_dir.chmod(0o700)
        archive = self.backup_dir / str(receipt['archive'])
        archive.chmod(0o644)
        with self.assertRaises(RuntimeError):
            generation.verify_generation(args)
        self.assertEqual(stat.S_IMODE(archive.stat().st_mode), 0o644)
        archive.chmod(0o600)
        saved = archive.with_suffix('.saved')
        archive.rename(saved)
        archive.symlink_to(saved)
        with self.assertRaises(RuntimeError):
            generation.verify_generation(args)

    def test_verify_requires_explicit_bounded_age_and_literal_digest(self) -> None:
        args = self.verify_args(self.backup('policy'))
        for age in (0, -1, 604801):
            args.max_age_seconds = age
            with self.assertRaises(ValueError):
                generation.verify_generation(args)
        args.max_age_seconds = 3600
        for digest in ('latest', 'sha256:' + 'a' * 64, 'A' * 64):
            args.expected_sha256 = digest
            with self.assertRaises(ValueError):
                generation.verify_generation(args)

    def test_failed_capture_keeps_previous_generation_and_publishes_nothing(self) -> None:
        first = self.backup('prior')
        self.fake_hermes.write_text(f'#!{sys.executable}\nimport sys\nsys.exit(9)\n')
        with self.assertRaises(subprocess.CalledProcessError):
            self.backup('failed')
        self.assertTrue((self.backup_dir / str(first['archive'])).exists())
        self.assertFalse((self.backup_dir / 'hermes-home-failed.zip').exists())
        self.assertFalse((self.backup_dir / 'hermes-home-failed.json').exists())
        self.assertEqual(list((self.root / 'stage').iterdir()), [])

    def test_final_storage_cannot_be_capture_scratch(self) -> None:
        with self.assertRaises(ValueError):
            generation._local_stage(self.backup_dir / 'stage', self.backup_dir)
        with mock.patch.object(generation.subprocess, 'run', return_value=mock.Mock(stdout='nfs4\n')):
            with self.assertRaises(ValueError):
                generation._local_stage(self.root / 'network-stage', self.backup_dir)

    def test_transfer_failure_and_collision_never_overwrite_final(self) -> None:
        staged = self.root / 'staged.zip'
        staged.write_bytes(b'new verified archive')
        self.backup_dir.mkdir()
        final = self.backup_dir / 'hermes-home-collision.zip'
        final.write_bytes(b'prior archive')
        digest = generation._sha256(staged)
        with self.assertRaises(FileExistsError):
            generation._publish_archive(staged, final, digest)
        self.assertEqual(final.read_bytes(), b'prior archive')
        final.unlink()
        with mock.patch.object(generation.shutil, 'copyfileobj', side_effect=OSError('injected ENOSPC')):
            with self.assertRaises(OSError):
                generation._publish_archive(staged, final, digest)
        self.assertFalse(final.exists())
        self.assertEqual(list(self.backup_dir.iterdir()), [])

    def test_metadata_failure_is_not_reused_or_pruned(self) -> None:
        self.backup('prior')
        args = generation.parser().parse_args([
            'backup', '--backup-dir', str(self.backup_dir), '--stage-dir', str(self.root / 'stage'),
            '--hermes-bin', str(self.fake_hermes), '--checkpoint', 'no-receipt', '--retain', '1',
        ])
        args.required_profile = list(PROFILES)
        with mock.patch.dict(os.environ, self.environment), mock.patch.object(
            generation, '_atomic_json', side_effect=OSError('injected receipt failure'),
        ):
            with self.assertRaises(OSError):
                generation.create_generation(args)
        self.assertTrue((self.backup_dir / 'hermes-home-prior.zip').exists())
        with self.assertRaises(subprocess.CalledProcessError):
            self.backup('no-receipt')
        self.assertEqual(self.call_log.read_text(), 'backup\nbackup\n')

    def test_no_prune_preserves_all_prior_generations(self) -> None:
        self.backup('prior')
        result = self.backup('preserved', 1, '--no-prune')
        self.assertEqual(result['pruned'], [])
        self.assertEqual(len(list(self.backup_dir.glob('*.zip'))), 2)

    def test_incomplete_archive_is_never_published(self) -> None:
        self.fake_hermes.write_text(textwrap.dedent(f'''\
            #!{sys.executable}
            import sys, zipfile
            with zipfile.ZipFile(sys.argv[3], 'w') as archive:
                archive.writestr('config.yaml', 'incomplete')
        '''))
        with self.assertRaises(subprocess.CalledProcessError):
            self.backup('incomplete')
        self.assertFalse(list(self.backup_dir.glob('*.zip')))
        self.assertFalse(list(self.backup_dir.glob('*.json')))

    def test_strict_database_contract_is_opt_in_and_requires_named_databases(self) -> None:
        receipt = self.backup('strict-databases')
        archive_path = self.backup_dir / str(receipt['archive'])
        with zipfile.ZipFile(archive_path, 'a') as archive:
            for member in ('state.db', 'profiles/talon/state.db',
                           'profiles/star/state.db', 'profiles/beryl/state.db',
                           'profiles/quill/state.db',
                           'kanban/boards/agent-requests/kanban.db',
                           'kanban/boards/agent-requests-dev/kanban.db'):
                archive.writestr(member, 'synthetic database')
        # Legacy/default verification remains compatible with the same archive.
        args = self.verify_args(receipt)
        self.assertEqual(generation._verify_archive(archive_path, tuple(PROFILES))['members'], 14)
        args.strict_database_members = True
        self.assertEqual(generation._verify_archive(archive_path, tuple(PROFILES), strict_database_members=True)['members'], 14)
        deficient = self.root / 'deficient.zip'
        with zipfile.ZipFile(archive_path) as source, zipfile.ZipFile(deficient, 'w') as target:
            for member in source.infolist():
                if member.filename != 'profiles/talon/state.db':
                    target.writestr(member, source.read(member.filename))
        with self.assertRaisesRegex(RuntimeError, 'profiles/talon/state.db'):
            generation._verify_archive(deficient, tuple(PROFILES), strict_database_members=True)

    def test_strict_database_contract_rejects_nonfile_board_member(self) -> None:
        receipt = self.backup('directory-board')
        path = self.backup_dir / str(receipt['archive'])
        with zipfile.ZipFile(path, 'a') as archive:
            for member in ('state.db', *(f'profiles/{p}/state.db' for p in PROFILES),
                           'kanban/boards/agent-requests-dev/kanban.db',
                           'kanban/boards/agent-requests/kanban.db/'):
                archive.writestr(member, 'fixture' if not member.endswith('/') else '')
        with self.assertRaisesRegex(RuntimeError, 'kanban/boards/agent-requests/kanban.db'):
            generation._verify_archive(path, tuple(PROFILES), strict_database_members=True)

    def test_strict_database_capture_verification_uses_real_helper(self) -> None:
        self.fake_hermes.write_text(textwrap.dedent(f'''\
            #!{sys.executable}
            import os, sys, zipfile
            from pathlib import Path
            output = Path(sys.argv[3])
            with zipfile.ZipFile(output, 'w') as archive:
                archive.writestr('config.yaml', 'x')
                archive.writestr('auth.json', '{{}}')
                archive.writestr('kanban.db', 'shared')
                for profile in {PROFILES!r}:
                    archive.writestr(f'profiles/{{profile}}/config.yaml', 'x')
                for member in ('state.db', 'profiles/talon/state.db',
                               'profiles/star/state.db', 'profiles/beryl/state.db',
                               'profiles/quill/state.db',
                               'kanban/boards/agent-requests/kanban.db',
                               'kanban/boards/agent-requests-dev/kanban.db'):
                    archive.writestr(member, 'synthetic database')
        '''))
        self.fake_hermes.chmod(0o700)
        result = self.backup('strict-capture', 24, '--strict-database-members')
        self.assertEqual(result['action'], 'created')
        receipt = json.loads((self.backup_dir / 'hermes-home-strict-capture.json').read_text())
        self.assertEqual(receipt['required_database_members'], [
            'state.db', 'profiles/talon/state.db', 'profiles/star/state.db',
            'profiles/beryl/state.db', 'profiles/quill/state.db',
            'kanban/boards/agent-requests/kanban.db',
            'kanban/boards/agent-requests-dev/kanban.db'])
        args = self.verify_args(result)
        args.strict_database_members = True
        self.assertEqual(generation.verify_generation(args)['action'], 'verified')
        self.assertEqual(self.backup('strict-capture', 24, '--strict-database-members')['action'], 'reused')
        del receipt['required_database_members']
        (self.backup_dir / 'hermes-home-strict-capture.json').write_text(json.dumps(receipt))
        with self.assertRaisesRegex(RuntimeError, 'does not cover strict database members'):
            generation.verify_generation(args)
        with self.assertRaises(subprocess.CalledProcessError):
            self.backup('strict-capture', 24, '--strict-database-members')

    def test_same_size_corruption_is_not_reused(self) -> None:
        result = self.backup('corrupt')
        archive = self.backup_dir / str(result['archive'])
        payload = bytearray(archive.read_bytes())
        # Change payload bytes but leave the central directory and length intact.
        payload[50] ^= 1
        archive.write_bytes(payload)
        with self.assertRaises(subprocess.CalledProcessError):
            self.backup('corrupt')
        self.assertEqual(self.call_log.read_text(), 'backup\n')

    def test_four_profile_callers_create_one_restorable_full_home_generation(self) -> None:
        # Exercise real independent publishers contending on the generation flock.
        with ThreadPoolExecutor(max_workers=len(PROFILES)) as executor:
            results = list(executor.map(lambda _profile: self.backup("rollout-326eb96b"), PROFILES))

        self.assertEqual([result["action"] for result in results].count("created"), 1)
        self.assertEqual([result["action"] for result in results].count("reused"), 3)
        self.assertEqual(self.call_log.read_text(encoding="utf-8"), "backup\n")
        archives = list(self.backup_dir.glob("*.zip"))
        self.assertEqual([archive.name for archive in archives], ["hermes-home-rollout-326eb96b.zip"])
        self.assertFalse(any(profile in archives[0].name for profile in PROFILES))
        self.assertEqual(stat.S_IMODE(archives[0].stat().st_mode), 0o600)

        restore_root = self.root / "restored"
        with zipfile.ZipFile(archives[0]) as archive:
            self.assertIsNone(archive.testzip())
            archive.extractall(restore_root)
        self.assertEqual((restore_root / "kanban.db").read_text(), "shared-kanban")
        for profile in PROFILES:
            self.assertEqual(
                (restore_root / "profiles" / profile / "config.yaml").read_text(),
                f"profile: {profile}\n",
            )

    def hold_args(self, receipt, action='hold', hold_id='fixture-hold', release=None):
        args = self.verify_args(receipt)
        args.command = action
        args.hold_id = hold_id
        args.release = release or 'sha256:' + 'a' * 64
        return args

    def test_release_hold_preserves_old_generation_across_capture_and_prune(self) -> None:
        first = self.backup('held')
        held = generation.retain_generation(self.hold_args(first))
        path = self.backup_dir / '.generation-hold-fixture-hold.json'
        self.assertTrue(held['held'])
        self.assertTrue(held['readback_verified'])
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        before = path.read_bytes(), path.stat().st_mtime_ns
        self.assertEqual(generation.retain_generation(self.hold_args(first)), held)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        second = self.backup('later', 1)
        self.run_helper('prune', '--backup-dir', str(self.backup_dir), '--retain', '1')
        self.assertTrue((self.backup_dir / str(first['archive'])).exists())
        self.assertTrue((self.backup_dir / str(second['archive'])).exists())
        self.assertTrue(generation.retain_generation(self.hold_args(first, 'check-hold'))['held'])
        self.backup('third', 1)
        released = generation.retain_generation(self.hold_args(first, 'release-hold'))
        self.assertFalse(released['held'])
        self.assertFalse(path.exists())
        self.assertTrue((self.backup_dir / str(first['archive'])).exists())
        self.run_helper('prune', '--backup-dir', str(self.backup_dir), '--retain', '1')
        self.assertFalse((self.backup_dir / str(first['archive'])).exists())
        self.assertEqual(self.call_log.read_text(), 'backup\nbackup\nbackup\n')

    def test_exclusive_hold_locks_use_writable_descriptors_for_nfs(self) -> None:
        receipt = self.backup('nfs-lock')
        native_flock = fcntl.flock
        modes = []

        def nfs_flock(fd, operation):
            access = fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE
            modes.append(access)
            if operation & fcntl.LOCK_EX and access == os.O_RDONLY:
                raise OSError(9, 'NFS exclusive lock requires write access')
            return native_flock(fd, operation)

        with mock.patch.object(generation.fcntl, 'flock', side_effect=nfs_flock):
            for action in ('hold', 'check-hold', 'release-hold'):
                generation.retain_generation(self.hold_args(receipt, action))
        self.assertEqual(modes, [os.O_RDWR, os.O_RDONLY, os.O_RDWR])

    def test_independent_holds_require_independent_exact_release(self) -> None:
        first = self.backup('shared-held')
        generation.retain_generation(self.hold_args(first, hold_id='one'))
        generation.retain_generation(self.hold_args(first, hold_id='two', release='sha256:' + 'b' * 64))
        for action in ('hold', 'check-hold', 'release-hold'):
            with self.subTest(action=action), self.assertRaises(RuntimeError):
                generation.retain_generation(self.hold_args(first, action, hold_id='one', release='sha256:' + 'c' * 64))
        generation.retain_generation(self.hold_args(first, 'release-hold', hold_id='one'))
        self.backup('newest', 1)
        self.assertTrue((self.backup_dir / str(first['archive'])).exists())

    def test_hold_and_check_hash_but_prune_does_not_rehash_old_archives(self) -> None:
        first = self.backup('no-rehash')
        generation.retain_generation(self.hold_args(first))
        self.backup('newest')
        with mock.patch.object(generation, '_sha256', side_effect=AssertionError('prune must not rehash')):
            self.assertEqual(generation._prune(self.backup_dir, 1), [])
        archive = self.backup_dir / str(first['archive'])
        data = bytearray(archive.read_bytes())
        data[50] ^= 1
        archive.write_bytes(data)
        with self.assertRaises(RuntimeError):
            generation.retain_generation(self.hold_args(first, 'check-hold'))
        self.assertTrue((self.backup_dir / '.generation-hold-fixture-hold.json').exists())

    def test_busy_lock_refuses_every_hold_action(self) -> None:
        first = self.backup('lock-hold')
        with (self.backup_dir / '.generation.lock').open('rb') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            for action in ('hold', 'check-hold', 'release-hold'):
                with self.subTest(action=action), self.assertRaises(BlockingIOError):
                    generation.retain_generation(self.hold_args(first, action))
        self.assertFalse(list(self.backup_dir.glob('.generation-hold-*')))

    def test_verification_and_hold_publication_share_one_exclusive_lock(self) -> None:
        first = self.backup('lock-span')
        real_hash = generation._sha256

        def hash_while_locked(path):
            with (self.backup_dir / '.generation.lock').open('rb') as competitor:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(competitor.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return real_hash(path)

        with mock.patch.object(generation, '_sha256', side_effect=hash_while_locked):
            generation.retain_generation(self.hold_args(first))

    def test_invalid_holds_stop_prune_before_any_deletion(self) -> None:
        first = self.backup('invalid-hold')
        generation.retain_generation(self.hold_args(first))
        self.backup('newest')
        path = self.backup_dir / '.generation-hold-fixture-hold.json'
        valid = path.read_bytes()
        mutations = [b'{}', valid + b'garbage', valid.replace(b'"schema": 1', b'"schema": true'),
                     valid.replace(b'"schema": 1', b'"schema": 1, "schema": 1'), b'x' * 16385]
        for raw in mutations:
            path.write_bytes(raw)
            with self.subTest(raw=raw[:40]), self.assertRaises((ValueError, RuntimeError)):
                generation._prune(self.backup_dir, 1)
            self.assertTrue((self.backup_dir / str(first['archive'])).exists())
        path.write_bytes(valid)
        path.chmod(0o644)
        with self.assertRaises(RuntimeError):
            generation._prune(self.backup_dir, 1)
        path.chmod(0o600)
        original = self.root / 'saved-hold'
        path.rename(original)
        path.symlink_to(original)
        with self.assertRaises(OSError):
            generation._prune(self.backup_dir, 1)
        path.unlink()
        os.mkfifo(path, 0o600)
        with self.assertRaises(RuntimeError):
            generation._prune(self.backup_dir, 1)

    def test_dangling_hold_and_bad_receipt_prevent_unrelated_pruning(self) -> None:
        first = self.backup('dangling')
        generation.retain_generation(self.hold_args(first))
        self.backup('unrelated-old')
        self.backup('newest')
        metadata = self.backup_dir / 'hermes-home-dangling.json'
        metadata.write_text('{}')
        with self.assertRaises(RuntimeError):
            generation._prune(self.backup_dir, 1)
        self.assertTrue((self.backup_dir / 'hermes-home-unrelated-old.zip').exists())
        metadata.unlink()
        with self.assertRaises(FileNotFoundError):
            generation._prune(self.backup_dir, 1)
        self.assertTrue((self.backup_dir / 'hermes-home-unrelated-old.zip').exists())

    def test_failed_hold_publication_does_not_capture_or_prune(self) -> None:
        first = self.backup('publication')
        with mock.patch.object(generation, '_atomic_json', side_effect=OSError('injected ENOSPC')):
            with self.assertRaises(OSError):
                generation.retain_generation(self.hold_args(first))
        self.assertFalse(list(self.backup_dir.glob('.generation-hold-*')))
        self.assertTrue((self.backup_dir / str(first['archive'])).exists())
        self.assertEqual(self.call_log.read_text(), 'backup\n')

    def test_native_retention_commands_survive_process_exit(self) -> None:
        first = self.backup('native-held')
        common = ['--backup-dir', str(self.backup_dir), '--checkpoint', 'native-held',
                  '--expected-sha256', str(first['sha256']), '--hold-id', 'native-id', '--release', 'sha256:' + 'a' * 64]
        held = self.run_helper('hold', *common, '--max-age-seconds', '3600')
        self.assertTrue(held['held'])
        before = {path.name: path.read_bytes() for path in self.backup_dir.iterdir()}
        checked = self.run_helper('check-hold', *common, '--max-age-seconds', '3600')
        self.assertTrue(checked['held'])
        self.assertEqual(checked['verification']['kind'], 'nest_hermes_generation_verification')
        self.assertEqual(checked['verification']['action'], 'verified')
        self.assertEqual(checked['verification']['max_age_seconds'], 3600)
        for key in ('checkpoint', 'archive', 'sha256', 'bytes', 'members', 'required_profiles'):
            self.assertEqual(checked['verification'][key], checked['hold'][key])
        self.assertNotIn('verification', held)
        self.assertEqual({path.name: path.read_bytes() for path in self.backup_dir.iterdir()}, before)
        released = self.run_helper('release-hold', *common)
        self.assertFalse(released['held'])
        self.assertNotIn('verification', released)
        self.assertTrue((self.backup_dir / str(first['archive'])).exists())
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_helper('release-hold', *common)
        self.assertEqual(self.call_log.read_text(), 'backup\n')

    def test_stale_hold_remains_protected_but_can_be_explicitly_released(self) -> None:
        first = self.backup('stale-held')
        generation.retain_generation(self.hold_args(first))
        metadata = self.backup_dir / 'hermes-home-stale-held.json'
        row = json.loads(metadata.read_text())
        row['created_at'] = '2000-01-01T00:00:00Z'
        metadata.write_text(json.dumps(row))
        with self.assertRaises(RuntimeError):
            generation.retain_generation(self.hold_args(first, 'check-hold'))
        self.backup('newest', 1)
        self.assertTrue((self.backup_dir / str(first['archive'])).exists())
        self.assertFalse(generation.retain_generation(self.hold_args(first, 'release-hold'))['held'])

    def test_failed_release_scope_does_not_remove_existing_hold(self) -> None:
        first = self.backup('release-scope')
        generation.retain_generation(self.hold_args(first))
        for field, value in [('expected_sha256', 'b' * 64), ('required_profile', ['talon'])]:
            args = self.hold_args(first, 'release-hold')
            setattr(args, field, value)
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                generation.retain_generation(args)
            self.assertTrue((self.backup_dir / '.generation-hold-fixture-hold.json').exists())

    def test_elapsed_week_keeps_latest_pair_across_outage(self) -> None:
        manual = self.backup('manual')
        checkpoints = {}
        for day, hour in [(day, 17) for day in range(1, 10)] + [(22, 5), (22, 8), (22, 11)]:
            stamp = datetime(2025, 1, day, hour, tzinfo=timezone.utc)
            result = self.backup(stamp.strftime('cron-%Y%m%dT%H'), 1, '--no-prune')
            archive = self.backup_dir / str(result['archive'])
            receipt = archive.with_suffix('.json')
            data = json.loads(receipt.read_text())
            databases = ['state.db', 'kanban/boards/agent-requests/kanban.db',
                         'kanban/boards/agent-requests-dev/kanban.db',
                         *(f'profiles/{name}/state.db' for name in PROFILES)]
            data.update(snapshot_epoch=int(stamp.timestamp()), required_database_members=databases,
                        verified_ledgers=databases + ['kanban.db', 'shared-state.db'])
            receipt.write_text(json.dumps(data))
            checkpoints[day, hour] = archive
        # An incomplete generation, changed mtime and a long outage cannot advance retention.
        orphan = self.backup_dir / 'hermes-home-cron-20250201T08.zip'
        orphan.write_bytes(b'incomplete')
        checkpoints[1, 17].touch()
        damaged = checkpoints[22, 11].with_suffix('.json')
        original = damaged.read_bytes()
        damaged.write_text('{}')
        self.assertEqual(generation._prune(self.backup_dir, 1, protect=checkpoints[22, 11]), [])
        damaged.write_bytes(original)
        latest = checkpoints[22, 11]
        boundary = datetime(2025, 1, 29, 5, tzinfo=timezone.utc).timestamp()
        with mock.patch.object(generation.time, 'time', return_value=boundary + 1):
            removed = generation._prune(self.backup_dir, 1, protect=latest)
        self.assertEqual(set(removed), {str(path) for key, path in checkpoints.items()
                                        if key not in {(22, 8), (22, 11)}})
        self.assertTrue(orphan.exists())
        self.assertTrue((self.backup_dir / str(manual['archive'])).exists())
        self.assertEqual(generation._prune(self.backup_dir, 1), [])

        checkpoint = self.backup_dir / str(manual['archive'])
        receipt = checkpoint.with_suffix('.json')
        data = json.loads(receipt.read_text())
        data['created_at'] = '2025-01-22T05:00:00Z'
        receipt.write_text(json.dumps(data))
        checkpoint.touch()
        with mock.patch.object(generation.time, 'time', return_value=boundary):
            self.assertEqual(generation._prune(self.backup_dir, 1), [])
        with mock.patch.object(generation.time, 'time', return_value=boundary + 1):
            self.assertEqual(generation._prune(self.backup_dir, 1, protect=latest), [str(checkpoint)])

    def test_retention_is_manual_generation_count(self) -> None:
        self.backup("checkpoint-1", retain=2)
        self.backup("checkpoint-2", retain=2)
        self.backup("checkpoint-3", retain=2)

        self.assertEqual(
            sorted(path.name for path in self.backup_dir.glob("*.zip")),
            ["hermes-home-checkpoint-2.zip", "hermes-home-checkpoint-3.zip"],
        )

    def test_legacy_cleanup_dry_run_is_exact_and_apply_preserves_newest(self) -> None:
        self.backup("known-good")
        legacy = []
        for index, profile in enumerate(PROFILES):
            path = self.backup_dir / f"{profile}-hermes-2026092{index}-010203.zip"
            path.write_bytes(bytes([index]))
            os.utime(path, (index + 1, index + 1))
            legacy.append(path)

        dry_run = self.run_helper("legacy-cleanup", "--backup-dir", str(self.backup_dir))
        self.assertEqual(dry_run["action"], "legacy-cleanup-dry-run")
        self.assertEqual(dry_run["protected_newest_legacy"], [str(legacy[-1])])
        candidates = cast(list[str], dry_run["candidates"])
        self.assertIsInstance(candidates, list)
        self.assertEqual(set(candidates), {str(path) for path in legacy[:-1]})
        self.assertTrue(all(path.exists() for path in legacy))

        applied = self.run_helper(
            "legacy-cleanup",
            "--backup-dir",
            str(self.backup_dir),
            "--apply",
        )
        self.assertEqual(applied["readback_survivors"], [str(legacy[-1])])
        self.assertTrue(legacy[-1].exists())
        self.assertTrue(all(not path.exists() for path in legacy[:-1]))


if __name__ == "__main__":
    unittest.main()
