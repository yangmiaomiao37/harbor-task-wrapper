"""Regression tests for preview, output ownership, and patch application."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_harbor_wrap import SCRIPT, make_dummy_repo, make_fake_codex, run_wrap

spec = importlib.util.spec_from_file_location('release_wrapper', SCRIPT)
wrapper = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = wrapper
spec.loader.exec_module(wrapper)


class ReleaseSafety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / 'repo'
        make_dummy_repo(self.repo, init_git=False)
        self.bundle = self.root / 'bundle'
        self.fake = self.root / 'fake_codex'
        make_fake_codex(self.fake)

    def solve(self, *extra):
        return run_wrap('solve', '--repo', str(self.repo), '--work-root', str(self.bundle),
                        '--codex-bin', str(self.fake), '--auto-retry', '0', '--output', 'json',
                        *extra, 'Fix add')

    def init(self):
        r = run_wrap('init', '--repo', str(self.repo), '--task-dir', str(self.bundle), '--goal', 'Fix add')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_solve_preview_does_not_call_even_compiler_or_apply(self):
        result = self.solve('--dry-run', '--codex-bin', str(self.root / 'does-not-exist'), '--apply', 'inplace')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['report']['model_calls'], 0)
        self.assertFalse(data['report']['verification']['passed'])
        self.assertFalse(data['apply']['applied'])
        self.assertFalse((self.bundle / '_compiler_codex_home').exists())
        self.assertIn('a - b', (self.repo / 'app.py').read_text())
        forced = run_wrap('apply', '--run-dir', str(self.bundle / 'run'), '--force')
        self.assertNotEqual(forced.returncode, 0)
        self.assertIn('Preview', forced.stderr)

    def test_run_preview_has_no_workspace_and_is_unverified(self):
        self.init()
        out = self.root / 'preview'
        r = run_wrap('run', '--task-dir', str(self.bundle), '--out-dir', str(out), '--dry-run')
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads((out / 'report.json').read_text())
        self.assertEqual(report['status'], 'preview')
        self.assertFalse(report['verification']['executed'])
        self.assertFalse((out / 'workspace').exists())

    def test_artifact_overlaps_are_rejected_before_source_writes(self):
        before = (self.repo / 'app.py').read_bytes()
        for destination in (self.repo, self.repo / 'bundle', self.repo.parent):
            with self.subTest(destination=destination):
                r = run_wrap('solve', '--repo', str(self.repo), '--work-root', str(destination),
                             '--dry-run', 'Fix add')
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual((self.repo / 'app.py').read_bytes(), before)
        self.assertFalse((self.repo / 'bundle').exists())

    def test_old_out_dir_workspace_collision_preserves_source(self):
        self.init()
        # Old create_isolated_workspace deleted this exact repository before inspection.
        destination = self.root / 'workspace'
        self.repo.rename(destination)
        r = run_wrap('run', '--task-dir', str(self.bundle), '--repo', str(destination),
                     '--out-dir', str(self.root), '--dry-run')
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue((destination / 'app.py').is_file())

    def test_existing_artifacts_not_overwritten(self):
        self.bundle.mkdir()
        sentinel = self.bundle / 'sentinel.txt'
        sentinel.write_text('keep')
        r = self.solve('--dry-run')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(sentinel.read_text(), 'keep')

    def test_symlink_alias_to_repository_is_rejected(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.repo, target_is_directory=True)
        r = run_wrap('solve', '--repo', str(self.repo), '--work-root', str(alias), '--dry-run', 'Fix')
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue((self.repo / 'app.py').exists())

    def test_default_produces_patch_and_explicit_apply_works(self):
        r = self.solve()
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data['report']['verification']['passed'])
        self.assertFalse(data['apply']['applied'])
        self.assertIn('a - b', (self.repo / 'app.py').read_text())
        r = run_wrap('apply', '--run-dir', str(self.bundle / 'run'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('a + b', (self.repo / 'app.py').read_text())
        self.assertFalse((self.bundle / 'run' / 'clean_codex_home').exists())

    def test_intervening_user_edit_blocks_non_git_apply(self):
        self.assertEqual(self.solve().returncode, 0)
        (self.repo / 'app.py').write_text('user has edited this')
        r = run_wrap('apply', '--run-dir', str(self.bundle / 'run'), '--force')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((self.repo / 'app.py').read_text(), 'user has edited this')

    def test_patch_mutation_blocks_apply(self):
        self.assertEqual(self.solve().returncode, 0)
        path = self.bundle / 'run' / 'patch.diff'
        path.write_text(path.read_text() + '\nchanged\n')
        r = run_wrap('apply', '--run-dir', str(self.bundle / 'run'))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('a - b', (self.repo / 'app.py').read_text())

    def test_snapshot_mutation_blocks_non_git_apply(self):
        self.assertEqual(self.solve().returncode, 0)
        (self.bundle / 'run' / 'changed_files_snapshot' / 'app.py').write_text('tampered')
        r = run_wrap('apply', '--run-dir', str(self.bundle / 'run'))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('a - b', (self.repo / 'app.py').read_text())

    def test_common_secret_files_not_in_context_or_snapshot(self):
        (self.repo / '.env').write_text('dummy private value')
        (self.repo / 'auth.json').write_text('dummy auth')
        (self.repo / 'certificate.key').write_text('dummy key')
        external = self.root / 'outside.txt'
        external.write_text('dummy external')
        (self.repo / 'external-link').symlink_to(external)
        tree, excerpts = wrapper.collect_repo_context(self.repo)
        for value in ('dummy private', 'dummy auth', 'dummy key', 'dummy external'):
            self.assertNotIn(value, excerpts)
        target = self.root / 'snapshot'
        target.mkdir()
        wrapper.copy_repo_snapshot(self.repo, target)
        for name in ('.env', 'auth.json', 'certificate.key', 'external-link'):
            self.assertFalse((target / name).exists())
        self.assertTrue((target / 'app.py').exists())

    def test_auth_copy_is_private_and_does_not_link_live_auth(self):
        credentials = self.root / 'source-auth.json'
        credentials.write_text('{"example":true}')
        home = self.root / 'clean'
        wrapper.build_clean_codex_home(home, 'example-model', 'high', credentials)
        self.assertFalse((home / 'auth.json').is_symlink())
        (home / 'auth.json').write_text('changed')
        self.assertEqual(credentials.read_text(), '{"example":true}')
        self.assertEqual((home / 'auth.json').stat().st_mode & 0o777, 0o600)

    def test_timed_out_command_is_failure_without_prompt_echo(self):
        proc = wrapper.run_captured([sys.executable, '-c', 'import time; time.sleep(10)'], 1)
        self.assertEqual(proc.returncode, 124)
        self.assertIn('Timed out', proc.stderr)

    def test_nested_git_repository_apply_targets_subdirectory(self):
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        r = self.solve('--apply', 'inplace')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('a + b', (self.repo / 'app.py').read_text())
        self.assertFalse((self.root / 'app.py').exists())

    def test_solver_error_does_not_become_verified(self):
        original = self.fake.read_text()
        self.fake.write_text(original.replace('# Solver invocation', 'sys.exit(9)\n# Solver invocation'))
        r = self.solve('--apply', 'inplace')
        self.assertNotEqual(r.returncode, 0)
        report = json.loads((self.bundle / 'run' / 'report.json').read_text())
        self.assertFalse(report['verification']['passed'])
        self.assertFalse(report['verification']['executed'])
        self.assertEqual(report['attempts'][0]['exit_code'], 9)

    def test_empty_repo_scaffold_cannot_silently_pass(self):
        empty = self.root / 'empty'
        empty.mkdir()
        result = run_wrap('init', '--repo', str(empty), '--task-dir', str(self.bundle), '--goal', 'Implement feature')
        self.assertEqual(result.returncode, 0, result.stderr)
        result = subprocess.run([sys.executable, str(self.bundle / 'check.py')], cwd=empty,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('No test command detected', result.stderr)

    def test_patch_inventory_handles_unicode_tabs_and_renames(self):
        name = '目录/数据\t表.txt'
        before = self.repo / name
        before.parent.mkdir()
        before.write_text('old content')
        work = self.root / 'workspace'
        wrapper.create_isolated_workspace(self.repo, work)
        (work / name).write_text('new content')
        (work / 'legacy.txt').rename(work / 'renamed.txt')
        snapshot = self.root / 'changed'
        patch_text, changed, deleted = wrapper.extract_clean_patch(work, [], snapshot)
        self.assertEqual(set(changed), {name, 'renamed.txt'})
        self.assertEqual(deleted, ['legacy.txt'])
        self.assertEqual((snapshot / name).read_text(), 'new content')
        self.assertIn('diff --git', patch_text)

    def test_clean_head_refuses_nested_target_instead_of_running_entire_repo(self):
        for command in (['git', 'init', '-q'], ['git', 'config', 'user.name', 'Test'],
                        ['git', 'config', 'user.email', 'test@local'], ['git', 'add', 'repo'],
                        ['git', 'commit', '-qm', 'baseline']):
            subprocess.run(command, cwd=self.root, check=True)
        with self.assertRaisesRegex(ValueError, 'repository root'):
            wrapper.create_isolated_workspace(self.repo, self.root / 'clean', include_dirty=False)

    def test_harbor_export_preserves_source_check_and_spec_names(self):
        self.init()
        for name in ('check.py', 'SPECIFICATION.md', 'timer.sh'):
            (self.repo / name).write_text('original source')
        result = run_wrap('run', '--task-dir', str(self.bundle), '--mode', 'harbor',
                          '--dry-run', '--out-dir', str(self.root / 'export'))
        self.assertEqual(result.returncode, 0, result.stderr)
        package = self.root / 'export/harbor_task'
        for name in ('check.py', 'SPECIFICATION.md', 'timer.sh'):
            self.assertEqual((package / 'environment/workspace' / name).read_text(), 'original source')
        self.assertTrue((package / 'tests/check.py').exists())
        self.assertTrue((package / 'environment/workspace/.harbor_check.py').exists())


if __name__ == '__main__':
    unittest.main()
