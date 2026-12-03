import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallSkill(unittest.TestCase):
    def test_installed_skill_can_invoke_bundled_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'skills' / 'harbor-task-wrapper'
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/install_skill.py'), '--dest', str(target)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((target / 'SKILL.md').is_file())
            runner = target / 'scripts/harbor_wrap.py'
            self.assertEqual(runner.read_bytes(), (ROOT / 'scripts/harbor_wrap.py').read_bytes())
            help_result = subprocess.run([sys.executable, str(runner), '--help'], capture_output=True, text=True)
            self.assertEqual(help_result.returncode, 0)
            self.assertIn('solve', help_result.stdout)

    def test_existing_install_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'skill'
            target.mkdir()
            sentinel = target / 'local-change.txt'
            sentinel.write_text('keep')
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/install_skill.py'), '--dest', str(target)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(sentinel.read_text(), 'keep')
            self.assertFalse((target / 'SKILL.md').exists())
