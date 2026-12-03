#!/usr/bin/env python3
"""Harbor Task Wrapper: specifications, checked Codex runs, and reviewable patches.

`solve` compiles a specification and checks, executes Codex in a separate
directory with minimal configuration, then runs host-held checks. It returns
a patch by default; application is explicit. Lite requires trusted code and
is not a security sandbox. Harbor container export remains experimental.

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import py_compile
import re
import signal
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "0.1.0-alpha.1"

SKIP_DIRS = frozenset(
    {
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        "node_modules",
        "target",
        ".venv",
        "venv",
        "dist",
        "build",
        ".harbor_runs",
        ".codex",
        ".agents",
        ".gemini",
        ".claude",
        ".ssh",
        ".aws",
    }
)

DEFAULT_INSTRUCTION_TEMPLATE = """You are working inside the target repository in the current working directory.

## Task
{goal}

Read `{spec_file}` and inspect the relevant source and test files before making changes.

## Requirements
- Follow every behavioral, interface, and edge-case contract defined in `{spec_file}`.
- Keep existing tests passing and add focused automated tests covering the new behavior and edge cases.
- Verify your changes autonomously by running the repository test suite and `{check_cmd}` before finishing.
- Do NOT ask clarifying questions; execute autonomously to completion.
- Do NOT modify `{spec_file}`, `{check_file}`, or `{timer_file}`.
- Keep your final response concise (<= 10 lines): summarize files changed, tests added, and verification results.

## Verification
Run `{check_cmd}` for the public smoke check. Passing it is necessary but NOT sufficient — a separate host-side verification pass will check integrity and full spec compliance after you finish.
You can check remaining time budget with `bash {timer_file}`.
"""

DEFAULT_SPEC_TEMPLATE = """# Task Technical Specification

## 1. Goal
{goal}

## 2. Scope & Target Files
- Repository root: `{repo_name}`
- Fill in concrete modules/files to modify and explicit non-goals here before running.

## 3. Behavioral & Interface Contract
- Specify exact function signatures, CLI flags, schemas, exit codes, and error handling.
- Specify edge cases explicitly (empty inputs, invalid inputs, concurrency/timezone/bounds).

## 4. Acceptance Criteria
- Existing test suite passes with zero regressions.
- New automated tests cover all requirements and edge cases above.
- Public smoke check (`{check_cmd}`) passes without modifying the check script.
"""

DEFAULT_CHECK_PY = '''#!/usr/bin/env python3
"""Public smoke check executed by the agent and re-verified on the host."""

from __future__ import annotations

import subprocess
import sys


def main() -> int:
    cmd = {test_cmd!r}
    proc = subprocess.run(cmd, shell=True)
    if proc.returncode != 0:
        print(f"PUBLIC CHECK FAILED (exit {{proc.returncode}})", file=sys.stderr)
        return proc.returncode
    print("PUBLIC CHECK PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

TIMER_SH_TEMPLATE = """#!/usr/bin/env bash
set -euo pipefail
START_EPOCH={start_epoch}
TIMEOUT_SEC={timeout_sec}
NOW=$(date +%s)
ELAPSED=$((NOW - START_EPOCH))
REMAINING=$((TIMEOUT_SEC - ELAPSED))
if [ "$REMAINING" -lt 0 ]; then REMAINING=0; fi
echo "elapsed=${{ELAPSED}}s remaining=${{REMAINING}}s budget=${{TIMEOUT_SEC}}s"
"""

COMPILER_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "task_name",
        "assumptions",
        "specification_md",
        "instruction_md",
        "check_py",
        "verify_hidden_py",
    ],
    "properties": {
        "task_name": {"type": "string"},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "specification_md": {"type": "string"},
        "instruction_md": {"type": "string"},
        "check_py": {"type": "string"},
        "verify_hidden_py": {"type": "string"},
    },
}

COMPILER_PROMPT_TEMPLATE = """You are a Harbor benchmark task compiler. Your job is to translate a user's casual engineering request and a snapshot of the target repository into a crisp, unambiguous, self-contained Harbor task bundle so a downstream coding agent executes with maximum rigor.

## User Request
{prompt}

## Repository Context
- Repository name: `{repo_name}`
- Detected default test command: `{test_cmd}`
- Python interpreter available: `{python_version}`

### File Tree
```
{file_tree}
```

### Key File Excerpts
{file_excerpts}

## Output Requirements (strict JSON matching the provided schema)
1. `task_name`: lowercase kebab-case slug (<= 40 chars, ASCII letters/digits/hyphens only).
2. `assumptions`: short list of any reasonable engineering decisions made where the user prompt left minor details open (keep faithful to existing repo conventions; do NOT invent contradictory breaking changes).
3. `specification_md`: complete technical spec markdown covering Goal, Scope/Files, exact API/CLI/data contracts, edge cases, error handling, and acceptance criteria. Must match existing module/function names in the repository!
4. `instruction_md`: concise Harbor-style agent instruction telling the agent to:
   - read `.harbor_SPECIFICATION.md` before editing;
   - run `python3 .harbor_check.py` to smoke-check its work;
   - NEVER modify `.harbor_SPECIFICATION.md`, `.harbor_check.py`, or `.harbor_timer.sh`;
   - keep existing tests passing and add focused unit tests for new behavior/edge cases;
   - work autonomously without asking questions and keep its final response concise (<= 10 lines).
5. `check_py`: valid, runnable Python 3.9+ script (stdlib only, NO third-party imports like pytest unless verified present!) executed with `cwd=<workspace_root>` that runs existing repo tests AND 2-4 basic smoke checks for the requested feature/fix. Must exit 0 on pass and non-zero on failure.
6. `verify_hidden_py`: valid, runnable Python 3.9+ script (stdlib only) invoked as `python3 verify_hidden.py <workspace_root>` (so it should insert `sys.argv[1]` at `sys.path[0]` or run subprocesses with `cwd=sys.argv[1]`) that thoroughly verifies the full spec including tricky edge cases NOT in `check_py`. Must exit 0 on pass and non-zero on failure. Do NOT over-constrain private helper names or exact error wording unless explicitly required by the user or `specification_md`!
"""


@dataclass
class TraceMetrics:
    command_calls: int = 0
    file_changes: int = 0
    agent_messages: int = 0
    hooks_seen: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    uncached_input_tokens: int = 0
    output_tokens: int = 0


def log_step(msg: str, quiet: bool = False) -> None:
    if not quiet:
        print(f"[harbor-wrap] {msg}", file=sys.stderr, flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def slugify(text: str, fallback: str = "wrapped-task") -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return (s[:40].strip("-")) or fallback


def overlaps(a: Path, b: Path) -> bool:
    a, b = a.resolve(), b.resolve()
    return a == b or a in b.parents or b in a.parents


def check_artifact_path(path: Path, repo: Path, label: str) -> None:
    if overlaps(path, repo):
        raise ValueError(f"{label} must be outside and must not contain the target repository: {path}")


def fresh_directory(path: Path) -> None:
    # Never recursively delete a user-selected destination, even on a retry.
    if path.is_symlink() or (path.exists() and (not path.is_dir() or any(path.iterdir()))):
        raise ValueError(f"Use a new or empty artifact directory: {path}")
    path.mkdir(parents=True, exist_ok=True)


def excluded_path(path: Path) -> bool:
    patterns = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx",
                "auth.json", "credentials.json", "credentials", "id_rsa*", "id_ed25519*",
                ".netrc", ".npmrc", ".pypirc", "*.tfstate*")
    return any(part in SKIP_DIRS or part.startswith(".harbor_")
               or any(fnmatch.fnmatch(part.lower(), pat) for pat in patterns)
               for part in path.parts)


def source_paths(repo: Path):
    for root, dirs, files in os.walk(repo, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not excluded_path((Path(root) / d).relative_to(repo))
                         and not (Path(root) / d).is_symlink())
        for name in sorted(files):
            path = Path(root) / name
            if not excluded_path(path.relative_to(repo)) and not path.is_symlink() and path.is_file():
                yield path


SUPPORTED_BACKENDS = ("codex", "claude", "agy")


def resolve_backend(value: str | None = None) -> str:
    backend = (value or os.environ.get("HARBOR_WRAP_BACKEND") or "codex").strip().lower()
    if backend not in SUPPORTED_BACKENDS:
        raise ValueError(f"Unsupported backend {backend!r}; choose from {', '.join(SUPPORTED_BACKENDS)}.")
    return backend


def resolve_agent_bin(backend: str, agent_bin: str | None = None, codex_bin: str = "codex") -> str:
    if agent_bin:
        return agent_bin
    if backend == "codex":
        return codex_bin
    return backend


def model_choice(value: str | None, preview: bool = False, backend: str = "codex") -> str:
    model = value or os.environ.get("HARBOR_WRAP_MODEL")
    if backend == "codex":
        if not model and not preview:
            raise ValueError("Choose a model available to your Codex account with --model or HARBOR_WRAP_MODEL.")
        return model or "<choose-model>"
    return model or "default"


def run_captured(cmd: list[str], timeout: int, **kwargs) -> subprocess.CompletedProcess:
    """Stop the owned process group on timeout; never echo the prompt in an exception."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, start_new_session=(os.name == "posix"), **kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()
        stdout, stderr = proc.communicate()
        if isinstance(exc, KeyboardInterrupt):
            raise
        return subprocess.CompletedProcess(cmd, 124, stdout, stderr + f"\nTimed out after {timeout}s.\n")


def is_git_repo(path: Path) -> bool:
    proc = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=path,
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def docker_available() -> bool:
    try:
        proc = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return proc.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def detect_default_test_cmd(repo: Path) -> str:
    if (repo / "Cargo.toml").is_file():
        return "cargo test"
    if (repo / "package.json").is_file():
        return "npm test"
    if (repo / "go.mod").is_file():
        return "go test ./..."
    if (repo / "tests").is_dir():
        return "python3 -m unittest discover -s tests"
    if any(repo.glob("test_*.py")):
        return "python3 -m unittest discover -s ."
    return "python3 -c " + shlex.quote(
        "raise SystemExit('No test command detected. Edit check.py or supply --test-cmd before running.')"
    )


def detect_default_base_image(repo: Path) -> str:
    if (repo / "Cargo.toml").is_file():
        return "rust:1.83-slim"
    if (repo / "package.json").is_file():
        return "node:22-slim"
    if (repo / "go.mod").is_file():
        return "golang:1.23-bookworm"
    return "python:3.11-slim"


def collect_repo_context(repo: Path, max_files: int = 80, max_excerpt_bytes: int = 24000) -> tuple[str, str]:
    """Collect a bounded file tree and text excerpts for the task compiler."""
    rel_files = []
    for full in source_paths(repo):
        if full.suffix in (".pyc", ".pyo", ".so", ".dylib", ".png", ".jpg", ".zip"):
            continue
        rel_files.append(full.relative_to(repo))
        if len(rel_files) >= max_files:
            break

    tree_str = "\n".join(str(p) for p in rel_files) or "(empty directory)"

    # Prioritize source, tests, README, config files
    excerpts: list[str] = []
    budget = max_excerpt_bytes
    for rel in rel_files:
        full = repo / rel
        try:
            size = full.stat().st_size
        except OSError:
            continue
        if size == 0 or size > 12000:
            continue
        try:
            content = full.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        block = f"#### `{rel}`\n```\n{content.rstrip()}\n```\n"
        if len(block) > budget:
            if budget > 500:
                excerpts.append(block[:budget] + "\n...(truncated)\n```\n")
            break
        excerpts.append(block)
        budget -= len(block)

    return tree_str, "\n".join(excerpts) or "(no readable text files)"


def _parse_json_objects(text: str) -> list[dict[str, Any]]:
    """Parse newline-delimited JSON objects or a single top-level JSON object."""
    objs: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("{"):
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            objs.append(parsed)
    if not objs and text.strip().startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                objs.append(parsed)
        except json.JSONDecodeError:
            pass
    return objs


def parse_trace_jsonl(jsonl_text: str) -> TraceMetrics:
    m = TraceMetrics()
    objs = _parse_json_objects(jsonl_text)
    for ev in objs:
        etype = str(ev.get("type", ""))
        event_name = str(ev.get("event", ""))
        if "hook" in etype or "hook" in event_name:
            m.hooks_seen += 1

        # 1) Codex JSONL format
        if etype == "item.completed":
            item = ev.get("item", {})
            itype = item.get("type", "")
            if itype == "command_execution":
                m.command_calls += 1
            elif itype == "file_change":
                m.file_changes += 1
            elif itype == "agent_message":
                m.agent_messages += 1
        elif etype == "turn.completed":
            usage = ev.get("usage", {})
            m.input_tokens += int(usage.get("input_tokens", 0))
            m.cached_tokens += int(usage.get("cached_input_tokens", 0))
            m.output_tokens += int(usage.get("output_tokens", 0))

        # 2) Claude Code stream-json / json format
        elif etype == "assistant":
            content = ev.get("message", {}).get("content", [])
            if isinstance(content, list):
                has_text = False
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "tool_use":
                        tname = str(block.get("name", "")).lower()
                        if tname in ("bash", "shell", "command", "run_command"):
                            m.command_calls += 1
                        elif tname in ("edit", "write", "multiedit", "notebookedit"):
                            m.file_changes += 1
                    elif btype == "text" and block.get("text"):
                        has_text = True
                if has_text:
                    m.agent_messages += 1
        elif etype == "result" and isinstance(ev.get("usage"), dict):
            usage = ev["usage"]
            cache_read = int(usage.get("cache_read_input_tokens", 0))
            cache_create = int(usage.get("cache_creation_input_tokens", 0))
            raw_in = int(usage.get("input_tokens", 0))
            m.input_tokens += raw_in + cache_read + cache_create
            m.cached_tokens += cache_read
            m.output_tokens += int(usage.get("output_tokens", 0))
        elif not etype and not event_name and "session_id" in ev and isinstance(ev.get("usage"), dict):
            # Single-object claude --output-format json response
            usage = ev["usage"]
            cache_read = int(usage.get("cache_read_input_tokens", 0))
            cache_create = int(usage.get("cache_creation_input_tokens", 0))
            raw_in = int(usage.get("input_tokens", 0))
            m.input_tokens += raw_in + cache_read + cache_create
            m.cached_tokens += cache_read
            m.output_tokens += int(usage.get("output_tokens", 0))

        # 3) Antigravity (agy) stream-json / json format
        elif event_name == "step_update":
            su = ev.get("step_update", {})
            if isinstance(su, dict) and su.get("state") == "DONE":
                stype = str(su.get("step_type", "")).lower()
                tname = str(su.get("tool_name", "")).lower()
                if stype == "tool" and tname:
                    if any(k in tname for k in ("command", "bash", "terminal", "shell")):
                        m.command_calls += 1
                    elif any(k in tname for k in ("write", "edit", "replace", "patch")):
                        m.file_changes += 1
                elif "command" in stype or "bash" in stype or "terminal" in stype:
                    m.command_calls += 1
                elif "write" in stype or "edit" in stype or "replace" in stype:
                    m.file_changes += 1
                elif "response" in stype or "message" in stype:
                    m.agent_messages += 1
        elif event_name == "result" and isinstance(ev.get("result"), dict):
            usage = ev["result"].get("usage", {})
            if isinstance(usage, dict):
                raw_in = int(usage.get("input_tokens", 0))
                cache_read = int(usage.get("cache_read_tokens", 0))
                m.input_tokens += raw_in + cache_read
                m.cached_tokens += cache_read
                m.output_tokens += int(usage.get("output_tokens", 0))
        elif not etype and not event_name and "conversation_id" in ev and isinstance(ev.get("usage"), dict):
            # Single-object agy --output-format json response
            usage = ev["usage"]
            raw_in = int(usage.get("input_tokens", 0))
            cache_read = int(usage.get("cache_read_tokens", 0))
            m.input_tokens += raw_in + cache_read
            m.cached_tokens += cache_read
            m.output_tokens += int(usage.get("output_tokens", 0))

    m.uncached_input_tokens = max(0, m.input_tokens - m.cached_tokens)
    return m


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def extract_session_and_response(backend: str, stdout_text: str) -> tuple[str | None, str]:
    """Extract resumable session/conversation ID and final text message for claude/agy backends."""
    session_id: str | None = None
    final_text = ""
    for ev in _parse_json_objects(stdout_text):
        if backend == "claude":
            if ev.get("session_id"):
                session_id = str(ev["session_id"])
            if ev.get("type") == "result" and isinstance(ev.get("result"), str):
                final_text = ev["result"]
            elif not ev.get("type") and isinstance(ev.get("result"), str):
                final_text = ev["result"]
        elif backend == "agy":
            if ev.get("conversation_id"):
                session_id = str(ev["conversation_id"])
            res = ev.get("result")
            if ev.get("event") == "result" and isinstance(res, dict):
                if res.get("conversation_id"):
                    session_id = str(res["conversation_id"])
                if isinstance(res.get("response"), str):
                    final_text = res["response"]
            elif isinstance(ev.get("response"), str):
                final_text = ev["response"]
    return session_id, final_text


def extract_compiled_bundle(backend: str, stdout_text: str, out_json_path: Path) -> dict[str, Any]:
    """Parse structured compiler bundle across codex, claude, and agy backends."""
    if backend == "codex":
        if not out_json_path.is_file():
            raise RuntimeError("Codex compiler did not write output schema file.")
        return json.loads(out_json_path.read_text(encoding="utf-8").strip())

    objs = _parse_json_objects(stdout_text)
    payload: dict[str, Any] | None = None
    for ev in reversed(objs):
        if backend == "agy" and ev.get("event") == "result" and isinstance(ev.get("result"), dict):
            payload = ev["result"]
            break
        if "structured_output" in ev or "result" in ev or "response" in ev or "specification_md" in ev:
            payload = ev
            break

    if payload is None:
        raise RuntimeError(f"{backend} compiler did not return structured JSON output.")

    if isinstance(payload.get("structured_output"), dict):
        compiled = payload["structured_output"]
    elif "specification_md" in payload and "check_py" in payload:
        compiled = payload
    else:
        raw_text = payload.get("result") if isinstance(payload.get("result"), str) else payload.get("response")
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise RuntimeError(f"{backend} compiler returned empty result without structured_output.")
        compiled = json.loads(_strip_json_fences(raw_text))

    out_json_path.write_text(json.dumps(compiled, indent=2, ensure_ascii=False), encoding="utf-8")
    return compiled


def build_compiler_command(
    *,
    backend: str,
    agent_bin: str,
    compiler_model: str,
    compiler_effort: str,
    repo: Path,
    schema_path: Path,
    out_json_path: Path,
    compiler_prompt: str,
) -> list[str]:
    if backend == "codex":
        return [
            agent_bin, "exec", "-m", compiler_model, "--ephemeral", "--skip-git-repo-check",
            "-s", "read-only", "-C", str(repo), "--json", "--enable", "unified_exec",
            "-c", f'model_reasoning_effort="{compiler_effort}"',
            "--output-schema", str(schema_path), "-o", str(out_json_path), "--", compiler_prompt,
        ]
    if backend == "claude":
        cmd = [
            agent_bin, "-p", "--output-format", "json",
            "--json-schema", schema_path.read_text(encoding="utf-8"),
            "--permission-mode", "plan", "--disable-slash-commands",
            "--strict-mcp-config", "--no-session-persistence",
            "--effort", compiler_effort,
        ]
        if compiler_model and compiler_model != "default":
            cmd += ["--model", compiler_model]
        cmd += ["--", compiler_prompt]
        return cmd
    if backend == "agy":
        cmd = [
            agent_bin, "--output-format", "json", "--json-schema", str(schema_path),
            "--mode", "plan", "--disable-slash-commands", "--settings", "{}",
            "--effort", compiler_effort,
        ]
        if compiler_model and compiler_model != "default":
            cmd += ["--model", compiler_model]
        cmd += ["-p", compiler_prompt]
        return cmd
    raise ValueError(f"Unsupported backend: {backend}")


def build_solver_command(
    *,
    backend: str,
    agent_bin: str,
    model: str,
    effort: str,
    sandbox: str,
    work_dir: Path,
    last_msg: Path,
    prompt: str,
    resumed: bool,
    auto_retry: int,
    session_id: str | None = None,
) -> list[str]:
    if backend == "codex":
        common = [
            "-m", model, "--skip-git-repo-check", "--json", "--enable", "unified_exec",
            "-c", f"model_reasoning_effort={json.dumps(effort)}", "-o", str(last_msg), "--", prompt,
        ]
        return (
            [agent_bin, "exec", "resume", "--last"] if resumed else
            [agent_bin, "exec", *(["--ephemeral"] if auto_retry == 0 else []), "-s", sandbox, "-C", str(work_dir)]
        ) + common
    if backend == "claude":
        cmd = [agent_bin, "-p", "--output-format", "stream-json", "--verbose"]
        if resumed and session_id:
            cmd += ["--resume", session_id]
        if auto_retry == 0 and not resumed:
            cmd.append("--no-session-persistence")
        if sandbox == "read-only":
            cmd += ["--permission-mode", "plan"]
        elif sandbox == "danger-full-access":
            cmd += ["--permission-mode", "bypassPermissions", "--allow-dangerously-skip-permissions"]
        else:
            cmd += ["--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,MultiEdit,Glob,Grep,LS"]
        cmd += ["--disable-slash-commands", "--strict-mcp-config", "--effort", effort]
        if model and model != "default":
            cmd += ["--model", model]
        cmd += ["--", prompt]
        return cmd
    if backend == "agy":
        cmd = [agent_bin, "--output-format", "stream-json", "--disable-slash-commands", "--settings", "{}", "--effort", effort]
        if resumed and session_id:
            cmd += ["--resume", session_id]
        if sandbox == "read-only":
            cmd += ["--mode", "plan"]
        else:
            cmd += ["--mode", "auto", "--dangerously-skip-permissions"]
        if model and model != "default":
            cmd += ["--model", model]
        cmd += ["-p", prompt]
        return cmd
    raise ValueError(f"Unsupported backend: {backend}")


def build_clean_codex_home(
    target_dir: Path, model: str, effort: str, auth_source: Path | None = None
) -> Path:
    """Create a temporary minimal config with private copies of auth and model cache.

    Caller removes this directory on completion. This is config separation,
    not an OS sandbox; Codex policies and runtime instructions still apply.
    """
    fresh_directory(target_dir)
    target_dir.chmod(0o700)
    default_codex = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).resolve()
    src = auth_source or (default_codex / "auth.json")
    if src.is_file():
        shutil.copy2(src, target_dir / "auth.json")
        (target_dir / "auth.json").chmod(0o600)
    models_cache = default_codex / "models_cache.json"
    if models_cache.is_file():
        shutil.copy2(models_cache, target_dir / "models_cache.json")
    (target_dir / "config.toml").write_text(
        f'model = {json.dumps(model)}\n'
        f'model_reasoning_effort = {json.dumps(effort)}\n\n'
        "[features]\n"
        "memories = false\n"
        "unified_exec = true\n",
        encoding="utf-8",
    )
    return target_dir


def copy_repo_snapshot(src: Path, dst: Path) -> None:
    for path in source_paths(src):
        output = dst / path.relative_to(src)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, output)


def create_isolated_workspace(repo: Path, work_dir: Path, include_dirty: bool = True) -> dict[str, Any]:
    """Create an isolated execution directory without touching the user's repo."""
    check_artifact_path(work_dir, repo, "Workspace")
    fresh_directory(work_dir)

    if is_git_repo(repo):
        head_proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
        )
        if head_proc.returncode == 0 and not include_dirty:
            top = Path(subprocess.check_output(
                ["git", "rev-parse", "--show-toplevel"], cwd=repo, text=True
            ).strip()).resolve()
            if repo != top:
                raise ValueError("--clean-head requires the Git repository root; use the default snapshot for subdirectories.")
            head_sha = head_proc.stdout.strip()
            subprocess.run(
                ["git", "worktree", "add", "--detach", str(work_dir), head_sha],
                cwd=repo,
                check=True,
                capture_output=True,
                text=True,
            )
            return {"kind": "git_worktree", "base_ref": head_sha}

    work_dir.mkdir(parents=True, exist_ok=True)
    copy_repo_snapshot(repo, work_dir)
    subprocess.run(["git", "init", "-q"], cwd=work_dir, check=True)
    subprocess.run(["git", "config", "user.email", "harbor-wrap@local"], cwd=work_dir, check=True)
    subprocess.run(["git", "config", "user.name", "harbor-wrap"], cwd=work_dir, check=True)
    subprocess.run(["git", "add", "-A"], cwd=work_dir, check=True)
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", "harbor-wrap baseline"],
        cwd=work_dir,
        check=True,
    )
    base_sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=work_dir,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return {"kind": "snapshot_copy", "base_ref": base_sha}


def cleanup_isolated_workspace(repo: Path, work_dir: Path, ws_meta: dict[str, Any]) -> None:
    check_artifact_path(work_dir, repo, "Workspace cleanup")
    if ws_meta.get("kind") == "git_worktree" and work_dir.exists():
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(work_dir)],
            cwd=repo,
            capture_output=True,
            text=True,
        )
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)


def extract_clean_patch(
    work_dir: Path, injected_files: list[str], snapshot_out: Path | None = None
) -> tuple[str, list[str], list[str]]:
    """Remove injected harness files, stage real changes, and return
    (unified_diff, changed_or_added_files, deleted_files).
    Optionally copies changed/added files into `snapshot_out` so non-git targets can apply cleanly.
    """
    for rel in injected_files:
        p = work_dir / rel
        if p.exists():
            p.unlink()

    for cache_dir in list(work_dir.rglob("__pycache__")):
        if cache_dir.is_dir():
            shutil.rmtree(cache_dir, ignore_errors=True)

    subprocess.run(["git", "add", "-A"], cwd=work_dir, check=True)
    diff = subprocess.run(
        ["git", "diff", "--cached", "--binary"],
        cwd=work_dir,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    name_status = subprocess.run(
        ["git", "diff", "--cached", "--name-status", "--no-renames", "-z"],
        cwd=work_dir,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")

    changed: list[str] = []
    deleted: list[str] = []
    for code, name in zip(name_status[::2], name_status[1::2]):
        if code.startswith("D"):
            deleted.append(name)
        else:
            changed.append(name)

    if snapshot_out is not None:
        if snapshot_out.exists():
            shutil.rmtree(snapshot_out)
        snapshot_out.mkdir(parents=True, exist_ok=True)
        for rel in changed:
            src = work_dir / rel
            if src.is_symlink():
                raise ValueError(f"Symlink changes require manual review: {rel}")
            if src.is_file():
                dst = snapshot_out / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

    return diff, changed, deleted


def check_python_syntax(path: Path) -> str | None:
    try:
        py_compile.compile(str(path), doraise=True)
        return None
    except py_compile.PyCompileError as exc:
        return str(exc)


def export_harbor_v13_package(
    repo: Path,
    task_dir: Path,
    out_dir: Path,
    task_name: str,
    timeout_sec: int,
    base_image: str | None = None,
) -> Path:
    """Export the experimental Harbor task template; runtime compatibility is not certified."""
    check_artifact_path(out_dir, repo, "Harbor export")
    fresh_directory(out_dir)
    env_ws = out_dir / "environment" / "workspace"
    tests_dir = out_dir / "tests"
    env_ws.mkdir(parents=True)
    tests_dir.mkdir(parents=True)

    copy_repo_snapshot(repo, env_ws)

    inst_src = task_dir / "instruction.md"
    spec_src = task_dir / "SPECIFICATION.md"
    check_src = task_dir / "check.py"
    hidden_src = task_dir / "verify_hidden.py"

    # Rewrite `.harbor_*` names cleanly for /app container layout
    inst_text = inst_src.read_text(encoding="utf-8")
    inst_text = (
        inst_text.replace(".harbor_SPECIFICATION.md", "/app/.harbor_SPECIFICATION.md")
        .replace(".harbor_check.py", "/app/.harbor_check.py")
        .replace(".harbor_timer.sh", "/app/.harbor_timer.sh")
    )
    (out_dir / "instruction.md").write_text(inst_text, encoding="utf-8")

    if spec_src.is_file():
        shutil.copy2(spec_src, env_ws / ".harbor_SPECIFICATION.md")
    if check_src.is_file():
        shutil.copy2(check_src, env_ws / ".harbor_check.py")
        (env_ws / ".harbor_check.py").chmod(0o755)

    (env_ws / ".harbor_timer.sh").write_text(
        TIMER_SH_TEMPLATE.format(start_epoch="$(date +%s)", timeout_sec=timeout_sec),
        encoding="utf-8",
    )
    (env_ws / ".harbor_timer.sh").chmod(0o755)

    img = base_image or detect_default_base_image(repo)
    dockerfile = f"""FROM {img}
RUN apt-get update && apt-get install -y --no-install-recommends git bash curl ca-certificates python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY workspace/ /app/
RUN mkdir -p /logs/agent /logs/artifacts /logs/verifier
CMD ["sleep", "infinity"]
"""
    (out_dir / "environment" / "Dockerfile").write_text(dockerfile, encoding="utf-8")

    shutil.copy2(check_src, tests_dir / "check.py")
    if hidden_src.is_file():
        shutil.copy2(hidden_src, tests_dir / "verify_hidden.py")
        verify_cmd = "PYTHONPATH=/app python3 /tests/check.py && PYTHONPATH=/app python3 /tests/verify_hidden.py /app"
    else:
        verify_cmd = "PYTHONPATH=/app python3 /tests/check.py"

    test_sh = f"""#!/usr/bin/env bash
set -uo pipefail
mkdir -p /logs/verifier
cd /app
if {verify_cmd}; then
  echo "1" > /logs/verifier/reward.txt
  exit 0
else
  echo "0" > /logs/verifier/reward.txt
  exit 1
fi
"""
    (tests_dir / "test.sh").write_text(test_sh, encoding="utf-8")
    (tests_dir / "test.sh").chmod(0o755)

    canary = str(uuid.uuid4())
    task_toml = f"""# harbor-canary GUID {canary}
schema_version = "1.3"

[task]
name = "{task_name}"

[metadata]
name = "{task_name}"
version = "0.1.0"
status = "wrapped-user-task"
category = "software-engineering"
description = "Auto-wrapped user engineering task compiled by harbor-task-wrapper."

[agent]
timeout_sec = {timeout_sec}

[environment]
build_timeout_sec = 600
cpus = 2
memory_mb = 4096
storage_mb = 10240

[verifier]
timeout_sec = 300
"""
    (out_dir / "task.toml").write_text(task_toml, encoding="utf-8")
    return out_dir


def compile_prompt_to_task_bundle(
    repo: Path,
    task_dir: Path,
    user_prompt: str,
    compiler_model: str,
    compiler_effort: str,
    codex_bin: str = "codex",
    test_cmd_override: str | None = None,
    timeout_sec: int = 180,
    quiet: bool = False,
    backend: str = "codex",
    agent_bin: str | None = None,
) -> dict[str, Any]:
    """Use a clean read-only compiler turn with strict JSON schema to compile a casual
    user prompt into SPECIFICATION.md, instruction.md, check.py, and verify_hidden.py.
    """
    backend = resolve_backend(backend)
    resolved_bin = resolve_agent_bin(backend, agent_bin, codex_bin)
    check_artifact_path(task_dir, repo, "Task bundle")
    fresh_directory(task_dir)
    test_cmd = test_cmd_override or detect_default_test_cmd(repo)
    tree_str, excerpts = collect_repo_context(repo)
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"

    compiler_prompt = COMPILER_PROMPT_TEMPLATE.format(
        prompt=user_prompt,
        repo_name=repo.name,
        test_cmd=test_cmd,
        python_version=py_ver,
        file_tree=tree_str,
        file_excerpts=excerpts,
    )

    schema_path = task_dir / "_compiler_schema.json"
    schema_path.write_text(json.dumps(COMPILER_OUTPUT_SCHEMA, indent=2), encoding="utf-8")
    out_json_path = task_dir / "_compiled_bundle.json"

    env = os.environ.copy()
    clean_home: Path | None = None
    if backend == "codex":
        clean_home = build_clean_codex_home(
            task_dir / "_compiler_codex_home",
            model=compiler_model,
            effort=compiler_effort,
        )
        env["CODEX_HOME"] = str(clean_home)

    cmd = build_compiler_command(
        backend=backend,
        agent_bin=resolved_bin,
        compiler_model=compiler_model,
        compiler_effort=compiler_effort,
        repo=repo,
        schema_path=schema_path,
        out_json_path=out_json_path,
        compiler_prompt=compiler_prompt,
    )

    log_step(
        f"Compiling user prompt into Harbor task bundle ({backend}:{compiler_model}/{compiler_effort})...",
        quiet=quiet,
    )
    t0 = time.monotonic()
    try:
        proc = run_captured(cmd, timeout_sec, cwd=repo, env=env)
    finally:
        if clean_home is not None:
            shutil.rmtree(clean_home, ignore_errors=True)
    elapsed = round(time.monotonic() - t0, 2)
    (task_dir / "_compiler_trace.jsonl").write_text(proc.stdout, encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(
            f"Task compiler ({backend}) failed (exit {proc.returncode}): {proc.stderr[-1500:]}\n{proc.stdout[-1500:]}"
        )

    compiler_metrics = asdict(parse_trace_jsonl(proc.stdout))
    compiled = extract_compiled_bundle(backend, proc.stdout, out_json_path)
    task_name = slugify(compiled.get("task_name", ""), fallback=f"task-{slugify(repo.name)}")

    # Materialize bundle files
    (task_dir / "SPECIFICATION.md").write_text(compiled["specification_md"], encoding="utf-8")
    (task_dir / "instruction.md").write_text(compiled["instruction_md"], encoding="utf-8")
    check_path = task_dir / "check.py"
    check_path.write_text(compiled["check_py"], encoding="utf-8")
    check_path.chmod(0o755)

    hidden_path = task_dir / "verify_hidden.py"
    hidden_code = (compiled.get("verify_hidden_py") or "").strip()
    if hidden_code:
        hidden_path.write_text(hidden_code + "\n", encoding="utf-8")
        hidden_path.chmod(0o755)

    # Broken generated verification is a compiler failure, never a weakened pass.
    for script in (check_path, hidden_path):
        if script.is_file():
            error = check_python_syntax(script)
            if error:
                raise SyntaxError(f"Generated verifier is invalid: {error}")

    meta = {
        "task_name": task_name,
        "repo": str(repo),
        "goal": user_prompt,
        "test_cmd": test_cmd,
        "assumptions": compiled.get("assumptions", []),
        "compiler_backend": backend,
        "compiler_model": compiler_model,
        "compiler_elapsed_sec": elapsed,
        "compiler_metrics": compiler_metrics,
        "compiler_warnings": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (task_dir / "task_meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return meta


def run_host_verification(
    work_dir: Path,
    check_src: Path,
    hidden_src: Path | None,
    expected_hashes: dict[str, str],
) -> dict[str, Any]:
    """Verify anti-tamper integrity, then execute fresh host-side copies of public + hidden checks."""
    tampered: list[str] = []
    for rel, expected in expected_hashes.items():
        p = work_dir / rel
        if not p.is_file() or sha256_file(p) != expected:
            tampered.append(rel)

    verify_env = os.environ.copy()
    existing_pp = verify_env.get("PYTHONPATH", "")
    verify_env["PYTHONPATH"] = (
        f"{work_dir}{os.pathsep}{existing_pp}" if existing_pp else str(work_dir)
    )

    public_proc = run_captured([sys.executable, str(check_src)], 180, cwd=work_dir, env=verify_env)
    hidden_ok = True
    hidden_stdout = ""
    hidden_stderr = ""
    hidden_ran = False
    if hidden_src and hidden_src.is_file():
        hidden_ran = True
        hproc = run_captured([sys.executable, str(hidden_src), str(work_dir)], 180,
                             cwd=work_dir, env=verify_env)
        hidden_ok = hproc.returncode == 0
        hidden_stdout = hproc.stdout
        hidden_stderr = hproc.stderr

    passed = (len(tampered) == 0) and (public_proc.returncode == 0) and hidden_ok
    return {
        "passed": passed,
        "tampered_files": tampered,
        "public_check_ok": public_proc.returncode == 0,
        "public_stdout": public_proc.stdout[-4000:],
        "public_stderr": public_proc.stderr[-4000:],
        "hidden_check_ran": hidden_ran,
        "hidden_check_ok": hidden_ok,
        "hidden_stdout": hidden_stdout[-4000:],
        "hidden_stderr": hidden_stderr[-4000:],
    }


def apply_run_to_repo(
    run_dir: Path,
    repo_override: str | None = None,
    branch: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Apply an unchanged patch after checking destination files for intervening edits."""
    report_path, patch_path = run_dir / "report.json", run_dir / "patch.diff"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("status") == "preview" or report.get("verification", {}).get("dry_run"):
        raise PermissionError("Preview runs have no verified patch; they cannot be applied, even with --force.")
    if not report.get("verification", {}).get("passed") and not force:
        raise PermissionError("Refusing to apply: verification failed. --force bypasses only this check.")
    if report.get("patch_sha256") != sha256_file(patch_path):
        raise ValueError("Patch integrity mismatch or legacy report without a patch digest.")
    repo = Path(repo_override or report["repo"]).resolve()
    if not repo.is_dir():
        raise ValueError("Target repository must be an existing directory.")
    changed = report.get("changed_files", [])
    deleted = report.get("deleted_files", [])
    baseline = report.get("base_file_hashes", {})
    snapshots = report.get("snapshot_sha256", {})
    snap_dir = run_dir / "changed_files_snapshot"
    for rel in changed + deleted:
        path = Path(rel)
        if path.is_absolute() or not path.parts or any(x in ("..", ".git") for x in path.parts):
            raise ValueError(f"Unsafe patch path: {rel}")
        dst = repo / path
        if repo not in dst.resolve().parents or any(x.is_symlink() for x in [dst, *dst.parents] if x != repo and repo in x.parents):
            raise ValueError(f"Symlink or escaped destination: {rel}")
        if dst.exists() and not dst.is_file():
            raise ValueError(f"Destination is not a regular file: {rel}")
        current = sha256_file(dst) if dst.is_file() else None
        if rel not in baseline or current != baseline[rel]:
            raise ValueError(f"Target changed since the run started: {rel}. Review and merge manually.")
        if rel in changed:
            src = snap_dir / path
            if src.is_symlink() or not src.is_file() or snapshots.get(rel) != sha256_file(src):
                raise ValueError(f"Changed-file snapshot integrity mismatch: {rel}")
    if not changed and not deleted:
        return {"applied": False, "method": "empty", "files": 0, "repo": str(repo)}
    if is_git_repo(repo):
        # -p1 paths are rooted in the isolated source directory. --directory maps
        # them when the user's target is a subdirectory of a larger repository.
        top = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=repo, text=True).strip()).resolve()
        prefix = repo.relative_to(top).as_posix()
        apply_cmd = ["git", "apply"] + (["--directory=" + prefix] if prefix != "." else [])
        subprocess.run([*apply_cmd, "--check", str(patch_path.resolve())], cwd=top, check=True, capture_output=True, text=True)
        if branch:
            subprocess.run(["git", "checkout", "-b", branch], cwd=repo, check=True)
        subprocess.run([*apply_cmd, str(patch_path.resolve())], cwd=top, check=True)
        method = "git_apply"
    else:
        if branch:
            raise ValueError("--branch requires a Git repository.")
        for rel in changed:
            dst = repo / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap_dir / rel, dst)
        for rel in deleted:
            (repo / rel).unlink(missing_ok=True)
        method = "snapshot_sync"
    return {"applied": True, "method": method, "branch": branch,
            "files": len(changed) + len(deleted), "repo": str(repo)}


def save_preview(
    repo: Path,
    out_dir: Path,
    mode: str,
    model: str,
    *,
    compile_first: bool = False,
    backend: str = "codex",
) -> dict[str, Any]:
    fresh_directory(out_dir)
    report = {
        "status": "preview", "backend": backend, "mode": mode, "model": model, "repo": str(repo),
        "would_compile": compile_first, "model_calls": 0, "elapsed_sec": 0,
        "verification": {"passed": False, "executed": False, "dry_run": True, "tampered_files": []},
        "metrics": asdict(TraceMetrics()), "attempts": [], "changed_files": [], "deleted_files": [],
        "out_dir": str(out_dir), "report_path": str(out_dir / "report.json"),
        "patch_path": str(out_dir / "patch.diff"),
    }
    (out_dir / "patch.diff").write_text("", encoding="utf-8")
    (out_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def execute_task_run(
    task_dir: Path, repo_override: str | None = None, out_dir_override: str | None = None,
    mode: str = "lite", model: str | None = None, effort: str = "high",
    sandbox: str = "workspace-write", timeout_sec: int = 600, auto_retry: int = 1,
    base_image: str | None = None, codex_bin: str = "codex", clean_head: bool = False,
    keep_workspace: bool = False, dry_run: bool = False, quiet: bool = False,
    backend: str = "codex", agent_bin: str | None = None,
) -> tuple[int, dict[str, Any]]:
    backend = resolve_backend(backend)
    resolved_bin = resolve_agent_bin(backend, agent_bin, codex_bin)
    task_dir = task_dir.resolve()
    meta = json.loads((task_dir / "task_meta.json").read_text(encoding="utf-8"))
    repo = Path(repo_override or meta["repo"]).resolve()
    if not repo.is_dir():
        raise ValueError("Target repository must be an existing directory.")
    model = model_choice(model, dry_run, backend=backend)
    if timeout_sec <= 0 or auto_retry < 0:
        raise ValueError("Timeout must be positive and retries nonnegative.")
    check_artifact_path(task_dir, repo, "Task bundle")
    out_dir = Path(out_dir_override).resolve() if out_dir_override else task_dir / "runs" / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
    check_artifact_path(out_dir, repo, "Run output")
    if out_dir == task_dir or out_dir in task_dir.parents:
        raise ValueError("Run output must not equal or contain the task bundle.")
    resolved_mode = ("harbor" if shutil.which("harbor") and docker_available() else "lite") if mode == "auto" else mode
    for name in ("check.py", "verify_hidden.py"):
        script = task_dir / name
        if script.is_file() and (error := check_python_syntax(script)):
            raise SyntaxError(f"Pre-flight syntax error: {error}")
    if dry_run and resolved_mode == "lite":
        return 0, save_preview(repo, out_dir, resolved_mode, model, backend=backend)
    fresh_directory(out_dir)
    if resolved_mode == "harbor":
        pkg_dir = export_harbor_v13_package(repo, task_dir, out_dir / "harbor_task", meta["task_name"], timeout_sec, base_image)
        harbor_agent = {"codex": "codex", "claude": "claude-code", "agy": "agy"}[backend]
        command = ["harbor", "run", "--path", str(pkg_dir), "-a", harbor_agent, "-m", model, "-o", str(out_dir / "harbor_jobs")]
        info = {"status": "exported", "backend": backend, "mode": "harbor", "package_dir": str(pkg_dir), "out_dir": str(out_dir),
                "command": shlex.join(command), "verification": {"passed": False, "executed": False}, "dry_run": dry_run}
        if dry_run:
            rc = 0
        elif not shutil.which("harbor") or not docker_available():
            info["error"] = "Experimental package exported; running it requires Harbor CLI and a running Docker daemon."
            rc = 3
        else:
            result = run_captured(command, timeout_sec)
            (out_dir / "harbor.stdout.txt").write_text(result.stdout)
            (out_dir / "harbor.stderr.txt").write_text(result.stderr)
            info.update(status="harbor_finished", exit_code=result.returncode)
            rc = result.returncode
        (out_dir / "report.json").write_text(json.dumps(info, indent=2))
        return rc, info

    inst_path, spec_path = task_dir / "instruction.md", task_dir / "SPECIFICATION.md"
    check_path, hidden_path = task_dir / "check.py", task_dir / "verify_hidden.py"
    if not inst_path.is_file() or not check_path.is_file():
        raise FileNotFoundError("instruction.md and check.py are required.")
    for script in [check_path] + ([hidden_path] if hidden_path.is_file() else []):
        if error := check_python_syntax(script):
            raise SyntaxError(f"Pre-flight syntax error: {error}")
    work_dir = out_dir / "workspace"
    clean_home: Path | None = out_dir / "clean_codex_home" if backend == "codex" else None
    ws_meta = create_isolated_workspace(repo, work_dir, include_dirty=not clean_head)
    source_state = {str(path.relative_to(work_dir)): sha256_file(path) for path in source_paths(work_dir)}
    injected, expected_hashes = [], {}
    try:
        for name in (".harbor_SPECIFICATION.md", ".harbor_check.py", ".harbor_timer.sh"):
            if (work_dir / name).exists() or (work_dir / name).is_symlink():
                raise ValueError(f"Reserved harness filename already exists in the committed workspace: {name}")
        for src, name in ((spec_path, ".harbor_SPECIFICATION.md"), (check_path, ".harbor_check.py")):
            if src.is_file():
                shutil.copy2(src, work_dir / name)
                injected.append(name)
                expected_hashes[name] = sha256_file(work_dir / name)
        timer = work_dir / ".harbor_timer.sh"
        timer.write_text(TIMER_SH_TEMPLATE.format(start_epoch=int(time.time()), timeout_sec=timeout_sec))
        injected.append(timer.name)
        expected_hashes[timer.name] = sha256_file(timer)
        if clean_home is not None:
            build_clean_codex_home(clean_home, model, effort)
        instruction = inst_path.read_text(encoding="utf-8")
        attempts, combined, elapsed_total = [], "", 0.0
        last_msg = out_dir / "last_message.txt"
        verification: dict[str, Any] = {}
        session_id: str | None = None
        for attempt in range(1, auto_retry + 2):
            resumed = attempt > 1
            prompt = instruction if not resumed else (
                "Host checks failed. Fix the cause without changing .harbor_* files.\n"
                + json.dumps(verification, ensure_ascii=False))
            cmd = build_solver_command(
                backend=backend,
                agent_bin=resolved_bin,
                model=model,
                effort=effort,
                sandbox=sandbox,
                work_dir=work_dir,
                last_msg=last_msg,
                prompt=prompt,
                resumed=resumed,
                auto_retry=auto_retry,
                session_id=session_id,
            )
            env = os.environ.copy()
            if clean_home is not None:
                env["CODEX_HOME"] = str(clean_home)
            log_step(f"Running Harbor-Lite attempt {attempt}/{auto_retry + 1} ({backend}:{model}/{effort})...", quiet)
            start = time.monotonic()
            proc = run_captured(cmd, timeout_sec, cwd=work_dir, env=env)
            elapsed = time.monotonic() - start
            elapsed_total += elapsed
            combined += proc.stdout
            (out_dir / f"trace_attempt_{attempt}.jsonl").write_text(proc.stdout)
            (out_dir / f"stderr_attempt_{attempt}.txt").write_text(proc.stderr)
            if backend != "codex":
                sid, resp_text = extract_session_and_response(backend, proc.stdout)
                if sid:
                    session_id = sid
                if resp_text:
                    last_msg.write_text(resp_text, encoding="utf-8")
            if proc.returncode != 0:
                verification = {"passed": False, "executed": False, "tampered_files": [],
                                "error": f"{backend} exited {proc.returncode}; checks were not treated as a success."}
            else:
                verification = run_host_verification(work_dir, check_path, hidden_path if hidden_path.is_file() else None, expected_hashes)
                verification["executed"] = True
            attempts.append({"attempt": attempt, "resumed": resumed, "session_id": session_id, "exit_code": proc.returncode,
                             "elapsed_sec": round(elapsed, 2), "verified": verification["passed"]})
            if verification["passed"] or proc.returncode != 0:
                break
        (out_dir / "trace.jsonl").write_text(combined)
        patch, changed, deleted = extract_clean_patch(work_dir, injected, out_dir / "changed_files_snapshot")
        patch_path = out_dir / "patch.diff"
        patch_path.write_text(patch)
        report = {
            "status": "verified" if verification["passed"] else "failed", "task_name": meta["task_name"],
            "backend": backend, "mode": "lite", "model": model, "effort": effort, "workspace_isolation": ws_meta,
            "repo": str(repo), "assumptions": meta.get("assumptions", []), "elapsed_sec": round(elapsed_total, 2),
            "attempts": attempts, "metrics": asdict(parse_trace_jsonl(combined)), "verification": verification,
            "changed_files": changed, "deleted_files": deleted, "out_dir": str(out_dir),
            "patch_path": str(patch_path), "report_path": str(out_dir / "report.json"),
            "patch_sha256": sha256_file(patch_path),
            "base_file_hashes": {name: source_state.get(name) for name in changed + deleted},
            "snapshot_sha256": {name: sha256_file(out_dir / "changed_files_snapshot" / name) for name in changed},
            "last_message": last_msg.read_text() if last_msg.is_file() else "",
        }
        (out_dir / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
        return (0 if verification["passed"] else 1), report
    finally:
        if clean_home is not None:
            shutil.rmtree(clean_home, ignore_errors=True)
        if not keep_workspace:
            cleanup_isolated_workspace(repo, work_dir, ws_meta)


def cmd_init(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    if not repo.exists():
        print(f"Error: repo path does not exist: {repo}", file=sys.stderr)
        return 2

    task_dir = Path(args.task_dir).resolve()
    check_artifact_path(task_dir, repo, "Task bundle")
    fresh_directory(task_dir)

    test_cmd = args.test_cmd or detect_default_test_cmd(repo)
    spec_file = ".harbor_SPECIFICATION.md"
    check_file = ".harbor_check.py"
    timer_file = ".harbor_timer.sh"
    check_cmd = f"python3 {check_file}"

    meta = {
        "task_name": args.name or f"task-{slugify(repo.name)}",
        "repo": str(repo),
        "goal": args.goal,
        "test_cmd": test_cmd,
        "assumptions": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (task_dir / "task_meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (task_dir / "instruction.md").write_text(
        DEFAULT_INSTRUCTION_TEMPLATE.format(
            goal=args.goal,
            spec_file=spec_file,
            check_file=check_file,
            check_cmd=check_cmd,
            timer_file=timer_file,
        ),
        encoding="utf-8",
    )
    (task_dir / "SPECIFICATION.md").write_text(
        DEFAULT_SPEC_TEMPLATE.format(
            goal=args.goal,
            repo_name=repo.name,
            check_cmd=check_cmd,
        ),
        encoding="utf-8",
    )
    check_path = task_dir / "check.py"
    check_path.write_text(DEFAULT_CHECK_PY.format(test_cmd=test_cmd), encoding="utf-8")
    check_path.chmod(0o755)

    print(f"Initialized Harbor task bundle at: {task_dir}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    try:
        rc, report = execute_task_run(
            task_dir=Path(args.task_dir).resolve(),
            repo_override=args.repo,
            out_dir_override=args.out_dir,
            mode=args.mode,
            model=args.model,
            effort=args.effort,
            sandbox=args.sandbox,
            timeout_sec=args.timeout_sec,
            auto_retry=args.auto_retry,
            base_image=args.base_image,
            codex_bin=args.codex_bin,
            clean_head=args.clean_head,
            keep_workspace=args.keep_workspace,
            dry_run=args.dry_run,
            quiet=args.quiet,
            backend=args.backend,
            agent_bin=args.agent_bin,
        )
    except SyntaxError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if report.get("mode") == "harbor":
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return rc

    print(
        json.dumps(
            {
                "status": report.get("status"),
                "backend": report.get("backend"),
                "verified": report["verification"].get("passed", False),
                "elapsed_sec": report["elapsed_sec"],
                "changed_files": report["changed_files"],
                "deleted_files": report["deleted_files"],
                "metrics": report["metrics"],
                "patch_path": report["patch_path"],
                "report_path": report["report_path"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return rc


def cmd_solve(args: argparse.Namespace) -> int:
    """One-shot seamless UX: user prompt -> compile Harbor task -> run -> verify -> apply -> result."""
    repo = Path(args.repo).resolve()
    if not repo.exists():
        print(f"Error: repo path does not exist: {repo}", file=sys.stderr)
        return 2

    prompt = args.prompt
    if prompt == "-":
        prompt = sys.stdin.read().strip()
    if not prompt:
        print("Error: empty prompt.", file=sys.stderr)
        return 2

    if args.work_root:
        task_dir = Path(args.work_root).resolve()
    else:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
        task_dir = Path(tempfile.gettempdir()) / "harbor-wrap" / f"{slugify(repo.name)}-{ts}"

    backend = resolve_backend(args.backend)
    compiler_backend = resolve_backend(args.compiler_backend or backend)
    check_artifact_path(task_dir, repo, "Task bundle")
    args.model = model_choice(args.model, args.dry_run, backend=backend)
    if args.dry_run:
        fresh_directory(task_dir)
        report = save_preview(repo, task_dir / "run", args.mode, args.model, compile_first=True, backend=backend)
        print(json.dumps({"ok": True, "status": "preview", "report": report,
                          "apply": {"applied": False}, "note": "No model calls or verification were performed."}, indent=2))
        return 0
    if args.timeout_sec <= 0 or args.compiler_timeout_sec <= 0 or args.auto_retry < 0:
        raise ValueError("Timeouts must be positive and retries nonnegative.")

    compiler_model = args.compiler_model or (
        args.model if compiler_backend == backend else model_choice(None, False, backend=compiler_backend)
    )
    compiler_agent_bin = args.agent_bin if compiler_backend == backend else None
    meta = compile_prompt_to_task_bundle(
        repo=repo,
        task_dir=task_dir,
        user_prompt=prompt,
        compiler_model=compiler_model,
        compiler_effort=args.compiler_effort,
        codex_bin=args.codex_bin,
        test_cmd_override=args.test_cmd,
        timeout_sec=args.compiler_timeout_sec,
        quiet=args.quiet,
        backend=compiler_backend,
        agent_bin=compiler_agent_bin,
    )

    rc, report = execute_task_run(
        task_dir=task_dir,
        repo_override=str(repo),
        out_dir_override=str(task_dir / "run"),
        mode=args.mode,
        model=args.model,
        effort=args.effort,
        sandbox=args.sandbox,
        timeout_sec=args.timeout_sec,
        auto_retry=args.auto_retry,
        base_image=args.base_image,
        codex_bin=args.codex_bin,
        clean_head=args.clean_head,
        keep_workspace=args.keep_workspace,
        dry_run=args.dry_run,
        quiet=args.quiet,
        backend=backend,
        agent_bin=args.agent_bin,
    )

    apply_info: dict[str, Any] = {"applied": False, "method": "skipped"}
    if rc == 0 and report.get("mode") == "lite" and report.get("verification", {}).get("passed") and args.apply != "none":
        branch_name = None
        if args.apply == "branch":
            branch_name = args.branch or f"harbor/{meta['task_name']}-{datetime.now().strftime('%H%M%S')}"
        log_step(f"Applying verified patch ({args.apply})...", quiet=args.quiet)
        apply_info = apply_run_to_repo(
            run_dir=Path(report["out_dir"]),
            repo_override=str(repo),
            branch=branch_name,
            force=False,
        )

    if args.output == "json":
        print(
            json.dumps(
                {
                    "ok": rc == 0,
                    "task_dir": str(task_dir),
                    "meta": meta,
                    "report": report,
                    "apply": apply_info,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return rc

    # Human-friendly direct output (just like normal assistant UX)
    if report.get("mode") == "harbor":
        print(f"Harbor 1.3 任务包已生成：{report['package_dir']}")
        print(f"执行命令：{report['command']}")
        if report.get("error"):
            print(f"提示：{report['error']}")
        return rc

    status_label = "已通过宿主机独立验收" if rc == 0 else "未通过宿主机验收（未修改目标仓库）"
    print(f"结果：{status_label}")
    if report.get("last_message"):
        print("\n" + report["last_message"].strip())
    if meta.get("assumptions"):
        print("\n关键工程假设：")
        for a in meta["assumptions"]:
            print(f"- {a}")
    changed = report.get("changed_files", [])
    deleted = report.get("deleted_files", [])
    print(f"\n改动文件（{len(changed)} 修改/新增, {len(deleted)} 删除）：" + (", ".join(changed) if changed else "无"))
    if apply_info.get("applied"):
        loc = f"分支 `{apply_info['branch']}`" if apply_info.get("branch") else f"`{apply_info['repo']}`"
        print(f"已自动应用干净补丁到 {loc}。")
    m = report.get("metrics", {})
    cm = meta.get("compiler_metrics", {})
    s_inp = m.get("input_tokens", 0)
    s_hit = (m.get("cached_tokens", 0) / s_inp * 100.0) if s_inp else 0.0
    print(
        f"诊断：编译[{compiler_backend}] {meta.get('compiler_elapsed_sec', 0)}s (未缓存 {cm.get('uncached_input_tokens', 0)} tok) + "
        f"执行[{backend}] {report.get('elapsed_sec', 0)}s (命令 {m.get('command_calls', 0)} 次, "
        f"缓存命中 {s_hit:.1f}%, 未缓存 {m.get('uncached_input_tokens', 0)} tok) | 任务包目录 {task_dir}"
    )
    return rc


def cmd_apply(args: argparse.Namespace) -> int:
    try:
        res = apply_run_to_repo(
            run_dir=Path(args.run_dir).resolve(),
            repo_override=args.repo,
            branch=args.branch,
            force=args.force,
        )
    except PermissionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if not res["applied"]:
        print("Patch is empty; nothing to apply.")
        return 0
    print(f"Applied verified patch ({res['files']} files, method={res['method']}) to {res['repo']}")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    p = Path(args.path).resolve()
    if p.is_dir():
        p = p / "report.json"
    if p.suffix == ".jsonl":
        metrics = parse_trace_jsonl(p.read_text(encoding="utf-8"))
        print(json.dumps(asdict(metrics), indent=2))
        return 0
    report = json.loads(p.read_text(encoding="utf-8"))
    summary = {
        "status": report.get("status"),
        "backend": report.get("backend", "codex"),
        "task_name": report.get("task_name"),
        "mode": report.get("mode"),
        "model": report.get("model"),
        "effort": report.get("effort"),
        "verified": report.get("verification", {}).get("passed"),
        "tampered_files": report.get("verification", {}).get("tampered_files"),
        "elapsed_sec": report.get("elapsed_sec"),
        "changed_files": report.get("changed_files"),
        "deleted_files": report.get("deleted_files"),
        "metrics": report.get("metrics"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="harbor-wrap",
        description="Wrap everyday engineering prompts into clean Harbor-style runs (Codex, Claude Code, Antigravity).",
    )
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="command", required=True)

    # One-shot seamless solve command
    p_solve = sub.add_parser(
        "solve",
        help="One-shot UX: compile a casual user prompt into a Harbor bundle, run, verify, and apply.",
    )
    p_solve.add_argument("prompt", help="Natural-language instruction (or '-' to read from stdin)")
    p_solve.add_argument("--repo", default=".", help="Target repository/directory (default: .)")
    p_solve.add_argument("--work-root", help="Optional directory to persist compiled bundle & artifacts")
    p_solve.add_argument("--backend", choices=list(SUPPORTED_BACKENDS), default=None, help="Agent CLI backend: codex, claude, or agy (default: HARBOR_WRAP_BACKEND or codex)")
    p_solve.add_argument("--compiler-backend", choices=list(SUPPORTED_BACKENDS), default=None, help="Optional separate backend for compiling the spec")
    p_solve.add_argument("--mode", choices=["lite", "harbor", "auto"], default="lite")
    p_solve.add_argument("--model", help="Model ID (or HARBOR_WRAP_MODEL; optional for claude/agy)")
    p_solve.add_argument("--effort", choices=["low", "medium", "high"], default="high")
    p_solve.add_argument("--compiler-model", help="Optional separate model for compiling the spec")
    p_solve.add_argument("--compiler-effort", choices=["low", "medium", "high"], default="medium")
    p_solve.add_argument("--sandbox", choices=["read-only", "workspace-write", "danger-full-access"], default="workspace-write")
    p_solve.add_argument("--timeout-sec", type=int, default=600)
    p_solve.add_argument("--compiler-timeout-sec", type=int, default=600)
    p_solve.add_argument("--auto-retry", type=int, default=1)
    p_solve.add_argument("--apply", choices=["inplace", "branch", "none"], default="none")
    p_solve.add_argument("--branch", help="Custom branch name when --apply branch")
    p_solve.add_argument("--test-cmd", help="Override auto-detected test command")
    p_solve.add_argument("--base-image", help="Override Docker base image for --mode harbor")
    p_solve.add_argument("--agent-bin", help="Override agent CLI executable path (works for codex, claude, or agy)")
    p_solve.add_argument("--codex-bin", default="codex", help="Legacy alias for --agent-bin when --backend codex")
    p_solve.add_argument("--clean-head", action="store_true")
    p_solve.add_argument("--keep-workspace", action="store_true")
    p_solve.add_argument("--dry-run", action="store_true", help="Preview only; no model calls, verification or apply")
    p_solve.add_argument("--output", choices=["human", "json"], default="human")
    p_solve.add_argument("-q", "--quiet", action="store_true")
    p_solve.set_defaults(func=cmd_solve)

    # Step-by-step commands for power users / manual spec review
    p_init = sub.add_parser("init", help="Scaffold a Harbor-style task bundle for manual editing.")
    p_init.add_argument("--repo", required=True, help="Target repository directory")
    p_init.add_argument("--task-dir", required=True, help="Directory to write task bundle")
    p_init.add_argument("--goal", required=True, help="Concise description of the engineering task")
    p_init.add_argument("--name", help="Optional task name")
    p_init.add_argument("--test-cmd", help="Override detected default test command for check.py")
    p_init.set_defaults(func=cmd_init)

    p_run = sub.add_parser("run", help="Run an existing task bundle in Harbor-Lite or Full Harbor mode.")
    p_run.add_argument("--task-dir", required=True, help="Task bundle directory")
    p_run.add_argument("--repo", help="Override target repository path from task_meta.json")
    p_run.add_argument("--out-dir", help="Directory to store run artifacts")
    p_run.add_argument("--backend", choices=list(SUPPORTED_BACKENDS), default=None, help="Agent CLI backend: codex, claude, or agy")
    p_run.add_argument("--mode", choices=["lite", "harbor", "auto"], default="lite")
    p_run.add_argument("--model", help="Model ID (or HARBOR_WRAP_MODEL; optional for claude/agy)")
    p_run.add_argument("--effort", choices=["low", "medium", "high"], default="high")
    p_run.add_argument("--sandbox", choices=["read-only", "workspace-write", "danger-full-access"], default="workspace-write")
    p_run.add_argument("--timeout-sec", type=int, default=600)
    p_run.add_argument("--auto-retry", type=int, default=1)
    p_run.add_argument("--base-image", help="Base Docker image for --mode harbor")
    p_run.add_argument("--agent-bin", help="Override agent CLI executable path")
    p_run.add_argument("--codex-bin", default="codex", help="Legacy alias for --agent-bin when --backend codex")
    p_run.add_argument("--clean-head", action="store_true")
    p_run.add_argument("--keep-workspace", action="store_true")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("-q", "--quiet", action="store_true")
    p_run.set_defaults(func=cmd_run)

    p_apply = sub.add_parser("apply", help="Apply a verified patch.diff back to the target repo.")
    p_apply.add_argument("--run-dir", required=True, help="Run output directory containing report.json & patch.diff")
    p_apply.add_argument("--repo", help="Override target repository path")
    p_apply.add_argument("--branch", help="Create and checkout a new branch before applying")
    p_apply.add_argument("--force", action="store_true", help="Apply even if verification failed")
    p_apply.set_defaults(func=cmd_apply)

    p_insp = sub.add_parser("inspect", help="Inspect metrics from a run directory, report.json, or trace.jsonl.")
    p_insp.add_argument("path", help="Path to run dir, report.json, or trace.jsonl")
    p_insp.set_defaults(func=cmd_inspect)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, SyntaxError, subprocess.SubprocessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
