<p align="center">
  <img src="assets/banner.svg" alt="Harbor Task Wrapper — Explicit specs, isolated Codex runs, host-held checks, guarded patches" width="100%">
</p>

<p align="center">
  <a href="https://github.com/yangmiaomiao37/harbor-task-wrapper/actions/workflows/tests.yml"><img src="https://github.com/yangmiaomiao37/harbor-task-wrapper/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/backends-Codex%20%7C%20Claude%20Code%20%7C%20Antigravity-6366f1?style=flat-square" alt="Backends: Codex, Claude Code, Antigravity">
  <img src="https://img.shields.io/badge/python-3.9%2B-3776ab?style=flat-square" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/dependencies-stdlib%20only-10b981?style=flat-square" alt="Zero third-party dependencies">
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-64748b?style=flat-square" alt="macOS and Linux">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-0ea5e9?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <strong>Turn a coding request into an explicit specification, a checked execution, and a patch you can review.</strong>
</p>

<p align="center">
  <a href="README.zh-CN.md">中文说明</a> ·
  <a href="#visual-comparison">Visual Demo</a> ·
  <a href="#supported-cli-backends">CLI Backends</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#how-it-works">How It Works</a> ·
  <a href="docs/TRUST.md">Limits &amp; Trust</a> ·
  <a href="docs/EXAMPLES.md">Examples &amp; Evidence</a>
</p>

---

Harbor Task Wrapper is a local Python CLI and agent skill for developers who want more than a coding agent's final message. It compiles your request into a task contract and checks, executes **Codex**, **Claude Code (`claude`)**, or **Antigravity (`agy`)** in a separate work directory with minimal/clean settings, repeats the checks on the host, and returns a guarded `patch.diff` alongside an execution report.

> **Status: `0.1.0-alpha.1`** · Lite is the supported workflow; Harbor container export is experimental. Independent open-source project (not an official OpenAI, Anthropic, Google, or Harbor product).

---

## Visual comparison

What happens when the **same model** receives the **same single-file prompt** (*"Pelican riding a bicycle along the coast"* — articulated pedals without foot slip, flapping wings, subtle head bob, wind-blown feathers, looping clouds & waves, pause/resume/replay, `prefers-reduced-motion`) across three setups: default noisy `~/.codex`, a clean isolated `CODEX_HOME`, and full `harbor-wrap` (with an auto-compiled headless Chrome `getScreenCTM()` geometry verifier)?

<p align="center">
  <img src="assets/pelican_comparison.gif" alt="3-way animated Pelican Coast Ride comparison" width="100%">
</p>

- 🎬 **Full 1600×900 24fps HD video (with 2× pedal & feather close-up):** [`assets/pelican_comparison.mp4`](assets/pelican_comparison.mp4)
- 🌐 **Inspect all 3 unmodified HTML outputs directly in your browser:** [`1_default_codex.html`](examples/pelican-showdown/1_default_codex.html) · [`2_tier1_astra.html`](examples/pelican-showdown/2_tier1_astra.html) · [`3_tier3_harbor.html`](examples/pelican-showdown/3_tier3_harbor.html)
- 📊 **Detailed observation notes & runtime tradeoffs:** [`examples/pelican-showdown/README.md`](examples/pelican-showdown/README.md) · [`docs/EXAMPLES.md`](docs/EXAMPLES.md#a-single-file-animation-comparison-pelican-coast-ride)

<details>
<summary><strong>Expand high-DPI side-by-side renders &amp; 4-phase close-up filmstrip</strong></summary>

![Full-page comparison](assets/pelican_anim_hero.png)

![4-phase close-up filmstrip](assets/pelican_anim_filmstrip.png)

</details>

---

## Why use it?

| Problem with ad-hoc agent runs | What Harbor Task Wrapper changes |
| :--- | :--- |
| Requirements stay implicit in chat prose | **Explicit contract:** generates `SPECIFICATION.md`, a public `check.py`, and an optional host-held `verify_hidden.py`. |
| Agents directly edit your working tree | **Reviewable patch by default:** `--apply none` returns `patch.diff`; explicit `apply` verifies patch/snapshot digests and destination baselines before writing. |
| Personal plugins, memories, and hooks add noise | **Separated `CODEX_HOME`:** runs in a clean temporary configuration without copying personal skills or settings. |
| "Tests pass" without proof or diagnostics | **Auditable artifacts:** preserves `report.json`, compiler & solver token counters, attempt traces, and tamper detection on protected harness files. |
| One-shot failure leaves you restarting from scratch | **Bounded session retry:** optionally resumes the same Codex session with the failure report (`--auto-retry`). |

Good fits include reproducible bugs, well-scoped features, tested refactors, and authoring tasks with machine-checkable deliverables. GUI operations, online account changes, and purely subjective tasks belong in lighter workflows. Generated tests can miss requirements: a green report means those checks passed.

---

## Supported CLI backends

Switch backends with `--backend codex | claude | agy` (or `export HARBOR_WRAP_BACKEND=...`), and optionally mix compiler and solver CLIs via `--compiler-backend`:

| Backend | Flag / binary | Clean-config isolation | Structured compile | Session resume (`--auto-retry`) | Verification status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Codex** (default) | `--backend codex` (`codex`) | Temporary minimal `CODEX_HOME` | `--output-schema` | `codex exec resume --last` | Live end-to-end + mock CI |
| **Antigravity** | `--backend agy` (`agy`) | `--disable-slash-commands --settings "{}"` | `--json-schema <file>` | `--resume <conversation_id>` | Live end-to-end (`examples/addition`) + mock CI |
| **Claude Code** | `--backend claude` (`claude`) | `--disable-slash-commands --strict-mcp-config` | `--json-schema <json>` | `--resume <session_id>` | CLI flags aligned + mock CI |

```sh
# Use Antigravity (agy) — --model is optional (uses CLI default if omitted)
python3 scripts/harbor_wrap.py solve --backend agy \
  --repo /path/to/repo --work-root /tmp/out-agy \
  "Fix the bug and add regression tests."

# Use Claude Code (claude) — --model is optional
python3 scripts/harbor_wrap.py solve --backend claude \
  --repo /path/to/repo --work-root /tmp/out-claude \
  "Fix the bug and add regression tests."

# Mix backends: compile spec/tests with Antigravity, solve with Claude Code
python3 scripts/harbor_wrap.py solve --compiler-backend agy --backend claude \
  --repo /path/to/repo --work-root /tmp/out-mixed \
  "Fix the bug and add regression tests."
```

---

## Quick start

Requirements: **Python 3.9+**, **Git**, and at least one supported agent CLI (**Codex**, **Claude Code `claude`**, or **Antigravity `agy`**) on macOS or Linux (**zero third-party Python dependencies**).

### 1. Clone and run no-model tests

```sh
git clone https://github.com/yangmiaomiao37/harbor-task-wrapper.git
cd harbor-task-wrapper
python3 -m unittest discover -s tests -v
```

Tests run against mock `codex`, `claude`, and `agy` executables — no login, API spend, or Docker required.

### 2. Try the included broken-addition demo

```sh
demo_dir="$(mktemp -d)"
cp -R examples/addition "$demo_dir/repo"

# Preview only: zero model calls, zero verification, zero file changes.
python3 scripts/harbor_wrap.py solve \
  --repo "$demo_dir/repo" --work-root "$demo_dir/preview" --dry-run \
  "Fix add(a, b) and add tests for negative operands."

# Option A: Codex (replace with any model ID available to your Codex account)
export HARBOR_WRAP_MODEL="your-model-id"
python3 scripts/harbor_wrap.py solve \
  --backend codex --repo "$demo_dir/repo" --work-root "$demo_dir/result" \
  --auto-retry 0 \
  "Fix add(a, b) and add tests for negative operands."

# Option B: Antigravity (agy) or Claude Code (claude) — --model is optional
# python3 scripts/harbor_wrap.py solve \
#   --backend agy --repo "$demo_dir/repo" --work-root "$demo_dir/result-agy" \
#   --auto-retry 0 "Fix add(a, b) and add tests for negative operands."

python3 scripts/harbor_wrap.py inspect "$demo_dir/result/run"
cat "$demo_dir/result/run/patch.diff"

# Apply only after reviewing the patch.
python3 scripts/harbor_wrap.py apply --run-dir "$demo_dir/result/run"
```

> Use a fresh output directory outside (and not containing) the target repository for each run. The wrapper refuses overlapping paths and non-empty destinations to protect your source tree.

---

## How it works

```mermaid
flowchart LR
    A[Request + repo context] --> B[Compile spec & checks]
    B --> C[Agent CLI in isolated work dir]
    C --> D[Host-held checks & tamper audit]
    D --> E[Report + patch.diff]
    E --> F[Optional guarded apply]
```

1. **Compile.** A read-only compiler turn (`codex`, `claude`, or `agy`) receives bounded repository excerpts and produces a structured task bundle (`SPECIFICATION.md`, `check.py`, optional `verify_hidden.py`). Invalid generated Python checks stop the run immediately.
2. **Execute.** Lite copies a filtered source snapshot into an isolated Git workspace (or uses `--clean-head` for a detached worktree from `HEAD`). The selected CLI receives the specification and public check with minimal/clean configuration.
3. **Verify.** Host-held copies of the checks run against the candidate workspace, and SHA-256 digests confirm injected harness files were not altered. A failed agent process never becomes a verified result.
4. **Return.** `patch.diff` excludes injected harness files. `apply` checks patch & changed-file digests plus current destination contents before writing so intervening user edits are never silently overwritten.

<details>
<summary><strong>Inspect typical run artifact layout</strong></summary>

```text
result/
├── SPECIFICATION.md        # Contract for this run
├── instruction.md
├── check.py                # Public check
├── verify_hidden.py        # Host-held check, if generated
├── task_meta.json          # Compiler settings and metrics
├── _compiler_trace.jsonl
└── run/
    ├── patch.diff
    ├── report.json
    ├── trace.jsonl
    └── changed_files_snapshot/
```

Treat run directories as private: they can contain source code, prompts, outputs, and local paths. Temporary Codex homes hold private `0600` authentication copies during execution and are cleaned up on normal completion or handled failure.

</details>

---

## CLI reference

| Command / flag | Behavior |
| :--- | :--- |
| `solve` | Compile, execute, verify, and return a patch. Default: `--apply none`. |
| `solve --dry-run` | Save a `status: preview` plan; skip **all** model calls, checks, and application. |
| `init` | Write a scaffold (`SPECIFICATION.md` + `check.py`) for manual review/editing before `run`. |
| `run` | Execute an existing task bundle. |
| `run --dry-run` | Preview Lite execution; in `--mode harbor`, export the experimental package without running it. |
| `inspect` | Print a saved report and compiler/solver usage counters. |
| `apply` | Apply an unchanged verified patch when destination files still match the baseline. |
| `--backend codex\|claude\|agy` | Select the agent CLI backend (or set `HARBOR_WRAP_BACKEND`; default `codex`). |
| `--compiler-backend ...` | Use a different backend for compiling specs/checks vs solving. |
| `--agent-bin <path>` | Override the executable path for the chosen backend (`--codex-bin` remains a legacy alias). |
| `--apply inplace` / `branch` | Opt into applying after successful Lite checks (`branch` creates and checks out a new branch). |

For `codex`, select a model via `--model` or `HARBOR_WRAP_MODEL` (no account-specific default is hardcoded); for `claude` and `agy`, `--model` is optional and defaults to the CLI's configured model. Use `--compiler-model` to pick a separate compiler model. Defaults: compiler effort `medium`, solver effort `high`, timeout `600s` per phase/attempt, `--auto-retry 1`. Set `--auto-retry 0` for a single attempt.

---

## Agent skill & plugin install

Install a self-contained Codex skill without changing your Codex configuration:

```sh
python3 scripts/install_skill.py
```

This installs `~/.agents/skills/harbor-task-wrapper` (use `--dest` for another location; existing installations are not overwritten). Invoke `$harbor-task-wrapper` in a Codex session. See the [official local skill documentation](https://learn.chatgpt.com/docs/build-skills#where-to-save-skills).

The repository also ships an optional `agy`-compatible `plugin.json`:

```sh
agy plugin validate . --strict
agy plugin install /absolute/path/to/harbor-task-wrapper
```

### Experimental Harbor container export

`--mode harbor` exports a Harbor-shaped container task package and can invoke `harbor run` when Docker is available. This path has **no Lite-style patch return and no parsed Harbor reward result**, and container execution is not yet certified across Harbor versions. Use the default `--mode lite` for the checked patch workflow.

---

## Trust, limitations, and evidence

**Run on trusted repositories.** Generated checks execute on the host with your user privileges — an isolated work directory and minimal `CODEX_HOME` are not a security sandbox. Common credential filenames (`.env`, `auth.json`, `*.key`) are omitted from default snapshots and excerpts, which is not a general secret detector. Read [docs/TRUST.md](docs/TRUST.md) before using on private or untrusted code.

See [docs/EXAMPLES.md](docs/EXAMPLES.md) for concrete evidence spanning mock regression tests, a real bug-fix run, a benchmark-authoring draft ([ForgeGraph](examples/forgegraph/README.md)), and the 3-way animated HTML comparison ([Pelican Showdown](examples/pelican-showdown/README.md)). We do not claim a universal score increase or a fixed token-saving percentage.

---

## Development & contributing

```sh
python3 -m unittest discover -s tests -v
python3 scripts/harbor_wrap.py --help
```

GitHub Actions runs the no-model regression suite on Ubuntu (`3.9`, `3.11`, `3.13`) and macOS (`3.11`). See [CONTRIBUTING.md](CONTRIBUTING.md), [CHANGELOG.md](CHANGELOG.md), and [LICENSE](LICENSE) (MIT).
