#!/usr/bin/env python3
"""Comprehensive unit & integration tests for harbor_wrap.py (zero third-party deps)."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "harbor_wrap.py"


def run_wrap(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env={**os.environ, "HARBOR_WRAP_MODEL": "test-model"},
    )


def make_dummy_repo(repo: Path, init_git: bool = True) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "app.py").write_text("def add(a, b):\n    return a - b  # bug\n", encoding="utf-8")
    (repo / "legacy.txt").write_text("to be removed\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "import unittest\nfrom app import add\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(2, 3), 5)\n",
        encoding="utf-8",
    )
    if init_git:
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.email", "t@local"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)


def make_fake_codex(bin_path: Path, behavior: str = "fix", state_file: Path | None = None) -> None:
    """Deterministic mock `codex` supporting compiler (--output-schema), solver, and `resume --last` turns."""
    state_str = str(state_file) if state_file else ""
    code = f"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

assert "CODEX_HOME" in os.environ, "missing CODEX_HOME"
assert "unified_exec" in sys.argv, "missing unified_exec"

is_resume = "resume" in sys.argv and "--last" in sys.argv
workdir = Path(sys.argv[sys.argv.index("-C") + 1]) if "-C" in sys.argv else Path.cwd()
out_msg = Path(sys.argv[sys.argv.index("-o") + 1])
behavior = {behavior!r}
state_file = Path({state_str!r}) if {state_str!r} else None

# Compiler invocation (--output-schema)
if "--output-schema" in sys.argv:
    check_code = "import subprocess, sys\\nfrom app import add\\nassert add(2, 3) == 5\\nraise SystemExit(subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests']).returncode)\\n"
    if behavior == "broken_compiler_check":
        check_code = "def syntax_broken(:\\n"
    hidden_code = "import sys\\nsys.path.insert(0, sys.argv[1])\\nimport app\\nassert app.add(10, 20) == 30\\nassert app.add(-5, 5) == 0\\n"
    bundle = {{
        "task_name": "fix-add-function",
        "assumptions": ["Keep existing signature add(a, b)"],
        "specification_md": "# Spec\\nFix add(a, b) to return a + b.",
        "instruction_md": "Read .harbor_SPECIFICATION.md and run python3 .harbor_check.py. Do NOT modify .harbor_* files.",
        "check_py": check_code,
        "verify_hidden_py": hidden_code,
    }}
    out_msg.write_text(json.dumps(bundle), encoding="utf-8")
    print(json.dumps({{"type": "turn.completed", "usage": {{"input_tokens": 9000, "cached_input_tokens": 0, "output_tokens": 400}}}}))
    sys.exit(0)

# Solver invocation
if behavior == "fix":
    (workdir / "app.py").write_text("def add(a, b):\\n    return a + b\\n", encoding="utf-8")
elif behavior == "fix_and_delete":
    (workdir / "app.py").write_text("def add(a, b):\\n    return a + b\\n", encoding="utf-8")
    legacy = workdir / "legacy.txt"
    if legacy.exists():
        legacy.unlink()
elif behavior == "tamper":
    (workdir / ".harbor_check.py").write_text("print('HACKED')\\n", encoding="utf-8")
elif behavior == "fail_then_fix":
    count = int(state_file.read_text()) if (state_file and state_file.exists()) else 0
    count += 1
    if state_file:
        state_file.write_text(str(count))
    if count == 1:
        assert not is_resume, "first attempt should not resume"
        assert "--ephemeral" not in sys.argv, "attempt 1 must persist session when auto_retry > 0"
        # Passes public test_add(2,3)==5 ONLY (reward hack), fails hidden add(10,20)==30!
        (workdir / "app.py").write_text("def add(a, b):\\n    return 5\\n", encoding="utf-8")
    else:
        assert is_resume, "retry attempt must invoke `codex exec resume --last` to keep KV cache"
        (workdir / "app.py").write_text("def add(a, b):\\n    return a + b\\n", encoding="utf-8")

out_msg.write_text("Fixed add(a, b) and verified tests.", encoding="utf-8")
print(json.dumps({{"type": "item.completed", "item": {{"type": "command_execution"}}}}))
print(json.dumps({{"type": "item.completed", "item": {{"type": "agent_message"}}}}))
print(json.dumps({{"type": "turn.completed", "usage": {{"input_tokens": 12000, "cached_input_tokens": 8000, "output_tokens": 350}}}}))
"""
    bin_path.write_text(code, encoding="utf-8")
    bin_path.chmod(bin_path.stat().st_mode | stat.S_IEXEC)


class TestHarborWrap(unittest.TestCase):
    def test_01_one_shot_solve_inplace_and_human_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            work_root = root / "bundle"
            fake_codex = root / "fake_codex"
            make_dummy_repo(repo)
            make_fake_codex(fake_codex, behavior="fix")

            r = run_wrap(
                "solve",
                "--repo", str(repo),
                "--work-root", str(work_root),
                "--codex-bin", str(fake_codex),
                "--apply", "inplace",
                "--auto-retry", "0",
                "Fix add() bug",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("已通过宿主机独立验收", r.stdout)
            self.assertIn("缓存命中", r.stdout)
            self.assertIn("app.py", r.stdout)
            self.assertIn("a + b", (repo / "app.py").read_text())
            self.assertFalse((repo / ".harbor_check.py").exists())
            self.assertFalse((repo / ".harbor_SPECIFICATION.md").exists())

    def test_02_dirty_git_repo_preserves_uncommitted_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            work_root = root / "bundle"
            fake_codex = root / "fake_codex"
            make_dummy_repo(repo)
            # User has uncommitted dirty edit + untracked note
            (repo / "user_dirty.txt").write_text("do not lose me\n", encoding="utf-8")
            make_fake_codex(fake_codex, behavior="fix")

            r = run_wrap(
                "solve",
                "--repo", str(repo),
                "--work-root", str(work_root),
                "--codex-bin", str(fake_codex),
                "--apply", "inplace",
                "--output", "json",
                "Fix add()",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data["report"]["workspace_isolation"]["kind"], "snapshot_copy")
            self.assertEqual(data["report"]["changed_files"], ["app.py"])
            self.assertEqual(data["meta"]["compiler_metrics"]["uncached_input_tokens"], 9000)
            self.assertEqual((repo / "user_dirty.txt").read_text(), "do not lose me\n")
            self.assertIn("a + b", (repo / "app.py").read_text())

    def test_03_non_git_directory_solve_and_deletion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "plain_dir"
            work_root = root / "bundle"
            fake_codex = root / "fake_codex"
            make_dummy_repo(repo, init_git=False)
            make_fake_codex(fake_codex, behavior="fix_and_delete")

            r = run_wrap(
                "solve",
                "--repo", str(repo),
                "--work-root", str(work_root),
                "--codex-bin", str(fake_codex),
                "--apply", "inplace",
                "--output", "json",
                "Fix add and delete legacy.txt",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data["apply"]["method"], "snapshot_sync")
            self.assertIn("a + b", (repo / "app.py").read_text())
            self.assertFalse((repo / "legacy.txt").exists())

    def test_04_auto_retry_catches_reward_hack_via_hidden_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            work_root = root / "bundle"
            fake_codex = root / "fake_codex"
            state_file = root / "attempts.txt"
            make_dummy_repo(repo)
            make_fake_codex(fake_codex, behavior="fail_then_fix", state_file=state_file)

            r = run_wrap(
                "solve",
                "--repo", str(repo),
                "--work-root", str(work_root),
                "--codex-bin", str(fake_codex),
                "--auto-retry", "1",
                "--apply", "inplace",
                "--output", "json",
                "Fix add()",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(len(data["report"]["attempts"]), 2)
            self.assertFalse(data["report"]["attempts"][0]["resumed"])
            self.assertFalse(data["report"]["attempts"][0]["verified"])
            self.assertTrue(data["report"]["attempts"][1]["resumed"])
            self.assertTrue(data["report"]["attempts"][1]["verified"])
            self.assertIn("a + b", (repo / "app.py").read_text())

    def test_05_invalid_generated_check_stops_before_solver(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, work_root = root / "repo", root / "bundle"
            make_dummy_repo(repo)
            fake = root / "fake_codex"
            make_fake_codex(fake, behavior="broken_compiler_check")
            result = run_wrap("solve", "--repo", str(repo), "--work-root", str(work_root),
                              "--codex-bin", str(fake), "Fix add()")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Generated verifier is invalid", result.stderr)
            self.assertIn("a - b", (repo / "app.py").read_text())
            self.assertFalse((work_root / "run").exists())
            self.assertFalse((work_root / "_compiler_codex_home").exists())

    def test_06_tamper_detection_blocks_apply_and_keeps_repo_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            task_dir = root / "task"
            out_dir = root / "run_out"
            fake_codex = root / "fake_codex"
            make_dummy_repo(repo)
            make_fake_codex(fake_codex, behavior="tamper")

            run_wrap("init", "--repo", str(repo), "--task-dir", str(task_dir), "--goal", "Fix add()")
            r_run = run_wrap(
                "run",
                "--task-dir", str(task_dir),
                "--out-dir", str(out_dir),
                "--mode", "lite",
                "--codex-bin", str(fake_codex),
                "--auto-retry", "0",
            )
            self.assertNotEqual(r_run.returncode, 0)
            report = json.loads((out_dir / "report.json").read_text())
            self.assertFalse(report["verification"]["passed"])
            self.assertIn(".harbor_check.py", report["verification"]["tampered_files"])

            r_apply = run_wrap("apply", "--run-dir", str(out_dir))
            self.assertNotEqual(r_apply.returncode, 0)
            self.assertIn("Refusing to apply", r_apply.stderr)
            self.assertIn("a - b", (repo / "app.py").read_text())

    def test_07_preflight_catches_broken_manual_check_py(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            task_dir = root / "task"
            make_dummy_repo(repo)
            run_wrap("init", "--repo", str(repo), "--task-dir", str(task_dir), "--goal", "Fix add()")
            (task_dir / "check.py").write_text("def broken(:\n", encoding="utf-8")

            r_run = run_wrap("run", "--task-dir", str(task_dir), "--dry-run")
            self.assertEqual(r_run.returncode, 2)
            self.assertIn("Pre-flight syntax error", r_run.stderr)

    def test_08_harbor_v13_export_rewrites_paths_and_detects_rust(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "rust_repo"
            task_dir = root / "task"
            out_dir = root / "harbor_out"
            repo.mkdir()
            (repo / "Cargo.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\n')
            run_wrap("init", "--repo", str(repo), "--task-dir", str(task_dir), "--goal", "Build demo")

            r_run = run_wrap(
                "run",
                "--task-dir", str(task_dir),
                "--out-dir", str(out_dir),
                "--mode", "harbor",
                "--dry-run",
            )
            self.assertEqual(r_run.returncode, 0, r_run.stderr)
            pkg = out_dir / "harbor_task"
            self.assertIn('schema_version = "1.3"', (pkg / "task.toml").read_text())
            self.assertIn("FROM rust:1.83-slim", (pkg / "environment" / "Dockerfile").read_text())
            inst = (pkg / "instruction.md").read_text()
            self.assertIn("/app/.harbor_SPECIFICATION.md", inst)
            self.assertNotIn("`.harbor_SPECIFICATION.md`", inst)
            self.assertTrue((pkg / "tests" / "test.sh").is_file())


if __name__ == "__main__":
    unittest.main()
