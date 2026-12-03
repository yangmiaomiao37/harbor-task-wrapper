#!/usr/bin/env python3
"""Multi-backend unit & integration tests for Claude Code (`claude`) and Antigravity (`agy`)."""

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


def run_wrap(
    *args: str,
    env_extra: dict[str, str] | None = None,
    strip_model_env: bool = True,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if strip_model_env:
        env.pop("HARBOR_WRAP_MODEL", None)
        env.pop("HARBOR_WRAP_BACKEND", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
    )


def make_dummy_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "app.py").write_text("def add(a, b):\n    return a - b  # bug\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text(
        "import unittest\nfrom app import add\n\n"
        "class T(unittest.TestCase):\n"
        "    def test_add(self):\n"
        "        self.assertEqual(add(2, 3), 5)\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@local"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)


def make_fake_claude(bin_path: Path, behavior: str = "fix", state_file: Path | None = None) -> None:
    """Deterministic mock `claude` CLI matching verified `claude -p` flags and JSON output."""
    state_str = str(state_file) if state_file else ""
    code = f"""#!/usr/bin/env python3
import json, sys
from pathlib import Path

argv = sys.argv[1:]
assert "-p" in argv, f"missing -p: {{argv}}"
assert "--disable-slash-commands" in argv, f"missing --disable-slash-commands: {{argv}}"
assert "--strict-mcp-config" in argv, f"missing --strict-mcp-config: {{argv}}"

behavior = {behavior!r}
state_file = Path({state_str!r}) if {state_str!r} else None
workdir = Path.cwd()

# Compiler invocation (--json-schema)
if "--json-schema" in argv:
    assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "json"
    assert "--permission-mode" in argv and argv[argv.index("--permission-mode") + 1] == "plan"
    assert "--no-session-persistence" in argv
    schema_obj = json.loads(argv[argv.index("--json-schema") + 1])
    assert "properties" in schema_obj and "specification_md" in schema_obj["properties"]
    bundle = {{
        "task_name": "fix-add-claude",
        "assumptions": ["Keep existing signature add(a, b)"],
        "specification_md": "# Spec\\nFix add(a, b) to return a + b.",
        "instruction_md": "Read .harbor_SPECIFICATION.md and run python3 .harbor_check.py. Do NOT modify .harbor_* files.",
        "check_py": "import subprocess, sys\\nfrom app import add\\nassert add(2, 3) == 5\\nraise SystemExit(subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests']).returncode)\\n",
        "verify_hidden_py": "import sys\\nsys.path.insert(0, sys.argv[1])\\nimport app\\nassert app.add(10, 20) == 30\\nassert app.add(-5, 5) == 0\\n",
    }}
    print(json.dumps({{
        "type": "result",
        "subtype": "success",
        "session_id": "claude-comp-001",
        "result": "",
        "structured_output": bundle,
        "usage": {{
            "input_tokens": 1200,
            "cache_creation_input_tokens": 500,
            "cache_read_input_tokens": 300,
            "output_tokens": 250,
        }},
    }}))
    sys.exit(0)

# Solver invocation
assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "stream-json"
assert "--verbose" in argv
is_resume = "--resume" in argv

if behavior == "fix":
    (workdir / "app.py").write_text("def add(a, b):\\n    return a + b\\n", encoding="utf-8")
elif behavior == "tamper":
    (workdir / ".harbor_check.py").write_text("print('HACKED')\\n", encoding="utf-8")
elif behavior == "fail_then_fix":
    count = int(state_file.read_text()) if (state_file and state_file.exists()) else 0
    count += 1
    if state_file:
        state_file.write_text(str(count))
    if count == 1:
        assert not is_resume, "attempt 1 must not pass --resume"
        assert "--no-session-persistence" not in argv, "attempt 1 must persist session when auto_retry > 0"
        (workdir / "app.py").write_text("def add(a, b):\\n    return 5\\n", encoding="utf-8")
    else:
        assert is_resume, "retry attempt must pass --resume"
        assert argv[argv.index("--resume") + 1] == "claude-sess-123"
        (workdir / "app.py").write_text("def add(a, b):\\n    return a + b\\n", encoding="utf-8")

print(json.dumps({{
    "type": "assistant",
    "session_id": "claude-sess-123",
    "message": {{
        "content": [
            {{"type": "tool_use", "name": "Edit", "input": {{"file_path": "app.py"}}}},
            {{"type": "tool_use", "name": "Bash", "input": {{"command": "python3 .harbor_check.py"}}}},
            {{"type": "text", "text": "Fixed add(a, b) and verified tests."}},
        ]
    }},
}}))
print(json.dumps({{
    "type": "result",
    "subtype": "success",
    "session_id": "claude-sess-123",
    "result": "Fixed add(a, b) with Claude Code.",
    "usage": {{
        "input_tokens": 800,
        "cache_creation_input_tokens": 200,
        "cache_read_input_tokens": 6000,
        "output_tokens": 310,
    }},
}}))
"""
    bin_path.write_text(code, encoding="utf-8")
    bin_path.chmod(bin_path.stat().st_mode | stat.S_IEXEC)


def make_fake_agy(bin_path: Path, behavior: str = "fix", state_file: Path | None = None) -> None:
    """Deterministic mock `agy` (Antigravity) CLI matching live-verified `-p <prompt>` & stream-json schema."""
    state_str = str(state_file) if state_file else ""
    code = f"""#!/usr/bin/env python3
import json, sys
from pathlib import Path

argv = sys.argv[1:]
assert "-p" in argv, f"missing -p: {{argv}}"
p_idx = argv.index("-p")
assert p_idx + 1 < len(argv) and not argv[p_idx + 1].startswith("-"), f"-p must take prompt arg: {{argv}}"
assert "--disable-slash-commands" in argv, f"missing --disable-slash-commands: {{argv}}"
assert "--settings" in argv and argv[argv.index("--settings") + 1] == "{{}}"

behavior = {behavior!r}
state_file = Path({state_str!r}) if {state_str!r} else None
workdir = Path.cwd()

# Compiler invocation (--json-schema <path>)
if "--json-schema" in argv:
    assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "json"
    assert "--mode" in argv and argv[argv.index("--mode") + 1] == "plan"
    schema_path = Path(argv[argv.index("--json-schema") + 1])
    assert schema_path.is_file(), f"agy --json-schema expects file path, got: {{schema_path}}"
    bundle = {{
        "task_name": "fix-add-agy",
        "assumptions": ["Keep existing signature add(a, b)"],
        "specification_md": "# Spec\\nFix add(a, b) to return a + b.",
        "instruction_md": "Read .harbor_SPECIFICATION.md and run python3 .harbor_check.py. Do NOT modify .harbor_* files.",
        "check_py": "import subprocess, sys\\nfrom app import add\\nassert add(2, 3) == 5\\nraise SystemExit(subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests']).returncode)\\n",
        "verify_hidden_py": "import sys\\nsys.path.insert(0, sys.argv[1])\\nimport app\\nassert app.add(10, 20) == 30\\nassert app.add(-5, 5) == 0\\n",
    }}
    print(json.dumps({{
        "conversation_id": "agy-comp-001",
        "status": "SUCCESS",
        "response": "",
        "structured_output": bundle,
        "usage": {{
            "input_tokens": 3000,
            "output_tokens": 280,
            "thinking_tokens": 120,
            "cache_read_tokens": 1500,
        }},
    }}))
    sys.exit(0)

# Solver invocation
assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "stream-json"
assert "--mode" in argv and argv[argv.index("--mode") + 1] == "auto"
assert "--dangerously-skip-permissions" in argv
is_resume = "--resume" in argv

if behavior == "fix":
    (workdir / "app.py").write_text("def add(a, b):\\n    return a + b\\n", encoding="utf-8")
elif behavior == "fail_then_fix":
    count = int(state_file.read_text()) if (state_file and state_file.exists()) else 0
    count += 1
    if state_file:
        state_file.write_text(str(count))
    if count == 1:
        assert not is_resume, "attempt 1 must not pass --resume"
        (workdir / "app.py").write_text("def add(a, b):\\n    return 5\\n", encoding="utf-8")
    else:
        assert is_resume, "retry attempt must pass --resume"
        assert argv[argv.index("--resume") + 1] == "agy-conv-789"
        (workdir / "app.py").write_text("def add(a, b):\\n    return a + b\\n", encoding="utf-8")

print(json.dumps({{"event": "step_update", "step_update": {{"state": "DONE", "step_type": "tool", "tool_name": "edit_file"}}}}))
print(json.dumps({{"event": "step_update", "step_update": {{"state": "DONE", "step_type": "tool", "tool_name": "run_command"}}}}))
print(json.dumps({{"event": "step_update", "step_update": {{"state": "DONE", "step_type": "agent_response"}}}}))
print(json.dumps({{
    "event": "result",
    "result": {{
        "conversation_id": "agy-conv-789",
        "status": "SUCCESS",
        "response": "Fixed add(a, b) with Antigravity.",
        "usage": {{
            "input_tokens": 3000,
            "output_tokens": 340,
            "thinking_tokens": 180,
            "cache_read_tokens": 6000,
        }},
    }},
}}))
"""
    bin_path.write_text(code, encoding="utf-8")
    bin_path.chmod(bin_path.stat().st_mode | stat.S_IEXEC)


class TestBackends(unittest.TestCase):
    def test_01_claude_solve_retry_resume_and_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            work_root = root / "bundle"
            fake_claude = root / "fake_claude"
            state_file = root / "state.txt"
            make_dummy_repo(repo)
            make_fake_claude(fake_claude, behavior="fail_then_fix", state_file=state_file)

            proc = run_wrap(
                "solve",
                "--backend", "claude",
                "--agent-bin", str(fake_claude),
                "--auto-retry", "1",
                "--repo", str(repo),
                "--work-root", str(work_root),
                "--output", "json",
                "Fix add(a, b) to add instead of subtract",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            res = json.loads(proc.stdout)
            report = res["report"]
            self.assertTrue(res["ok"])
            self.assertEqual(report["status"], "verified")
            self.assertEqual(report["backend"], "claude")
            self.assertEqual(report["model"], "default")
            self.assertEqual(len(report["attempts"]), 2)
            self.assertFalse(report["attempts"][0]["resumed"])
            self.assertTrue(report["attempts"][1]["resumed"])
            self.assertEqual(report["attempts"][0]["session_id"], "claude-sess-123")
            # Token & tool-call telemetry summed across 2 attempts from Claude stream-json
            metrics = report["metrics"]
            self.assertEqual(metrics["cached_tokens"], 12000)
            self.assertEqual(metrics["input_tokens"], 14000)
            self.assertEqual(metrics["uncached_input_tokens"], 2000)
            self.assertEqual(metrics["command_calls"], 2)
            self.assertEqual(metrics["file_changes"], 2)
            self.assertEqual(metrics["agent_messages"], 2)
            self.assertFalse(res["apply"]["applied"])
            # Explicit apply works cleanly
            apply_proc = run_wrap("apply", "--run-dir", str(work_root / "run"), "--repo", str(repo))
            self.assertEqual(apply_proc.returncode, 0, msg=apply_proc.stderr + apply_proc.stdout)
            self.assertIn("return a + b", (repo / "app.py").read_text(encoding="utf-8"))

    def test_02_claude_preview_without_model_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            preview_root = root / "preview"
            tamper_root = root / "tamper"
            fake_claude = root / "fake_claude"
            make_dummy_repo(repo)
            make_fake_claude(fake_claude, behavior="tamper")

            # Dry-run preview works with zero model flag and without invoking fake_claude
            prev = run_wrap(
                "solve",
                "--backend", "claude",
                "--agent-bin", str(root / "nonexistent_claude"),
                "--dry-run",
                "--repo", str(repo),
                "--work-root", str(preview_root),
                "--output", "json",
                "Fix add(a, b)",
            )
            self.assertEqual(prev.returncode, 0, msg=prev.stderr + prev.stdout)
            prev_res = json.loads(prev.stdout)
            self.assertEqual(prev_res["report"]["status"], "preview")
            self.assertEqual(prev_res["report"]["backend"], "claude")
            self.assertEqual(prev_res["report"]["model"], "default")
            self.assertFalse(prev_res["report"]["verification"]["passed"])

            # Tamper attempt is blocked and source repo remains clean
            tamper = run_wrap(
                "solve",
                "--backend", "claude",
                "--agent-bin", str(fake_claude),
                "--apply", "inplace",
                "--auto-retry", "0",
                "--repo", str(repo),
                "--work-root", str(tamper_root),
                "--output", "json",
                "Fix add(a, b)",
            )
            self.assertNotEqual(tamper.returncode, 0)
            tamper_res = json.loads(tamper.stdout)
            self.assertFalse(tamper_res["ok"])
            self.assertFalse(tamper_res["apply"]["applied"])
            self.assertIn(".harbor_check.py", tamper_res["report"]["verification"]["tampered_files"])
            self.assertIn("return a - b", (repo / "app.py").read_text(encoding="utf-8"))

    def test_03_agy_solve_retry_resume_and_inspect(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            work_root = root / "bundle"
            fake_agy = root / "fake_agy"
            state_file = root / "state.txt"
            make_dummy_repo(repo)
            make_fake_agy(fake_agy, behavior="fail_then_fix", state_file=state_file)

            proc = run_wrap(
                "solve",
                "--backend", "agy",
                "--agent-bin", str(fake_agy),
                "--auto-retry", "1",
                "--repo", str(repo),
                "--work-root", str(work_root),
                "--output", "json",
                "Fix add(a, b) to add instead of subtract",
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            res = json.loads(proc.stdout)
            report = res["report"]
            self.assertTrue(res["ok"])
            self.assertEqual(report["status"], "verified")
            self.assertEqual(report["backend"], "agy")
            self.assertEqual(len(report["attempts"]), 2)
            self.assertTrue(report["attempts"][1]["resumed"])
            self.assertEqual(report["attempts"][0]["session_id"], "agy-conv-789")
            # Agy input_tokens is uncached; total = uncached(3000) + cached(6000) = 9000 per attempt
            metrics = report["metrics"]
            self.assertEqual(metrics["cached_tokens"], 12000)
            self.assertEqual(metrics["input_tokens"], 18000)
            self.assertEqual(metrics["uncached_input_tokens"], 6000)
            self.assertEqual(metrics["command_calls"], 2)
            self.assertEqual(metrics["file_changes"], 2)
            self.assertEqual(metrics["agent_messages"], 2)

            insp = run_wrap("inspect", str(work_root / "run"))
            self.assertEqual(insp.returncode, 0, msg=insp.stderr + insp.stdout)
            insp_data = json.loads(insp.stdout)
            self.assertEqual(insp_data["backend"], "agy")
            self.assertTrue(insp_data["verified"])

    def test_04_mixed_compiler_agy_and_solver_claude_via_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            work_root = root / "bundle"
            bin_dir = root / "bin"
            bin_dir.mkdir()
            make_dummy_repo(repo)
            make_fake_agy(bin_dir / "agy", behavior="fix")
            make_fake_claude(bin_dir / "claude", behavior="fix")

            path_env = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
            proc = run_wrap(
                "solve",
                "--compiler-backend", "agy",
                "--auto-retry", "0",
                "--repo", str(repo),
                "--work-root", str(work_root),
                "--output", "json",
                "Fix add(a, b)",
                env_extra={"PATH": path_env, "HARBOR_WRAP_BACKEND": "claude"},
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            res = json.loads(proc.stdout)
            self.assertTrue(res["ok"])
            self.assertEqual(res["report"]["status"], "verified")
            self.assertEqual(res["report"]["backend"], "claude")
            self.assertEqual(res["meta"]["compiler_backend"], "agy")
            self.assertEqual(res["report"]["task_name"], "fix-add-agy")

    def test_05_codex_still_requires_model_while_claude_and_agy_do_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            make_dummy_repo(repo)
            proc = run_wrap(
                "solve",
                "--backend", "codex",
                "--repo", str(repo),
                "--work-root", str(root / "out"),
                "Fix add(a, b)",
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Choose a model available to your Codex account", proc.stderr)


if __name__ == "__main__":
    unittest.main()
