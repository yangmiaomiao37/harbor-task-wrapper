<p align="center"><img src="assets/logo.svg" width="72" alt="Harbor Task Wrapper logo"></p>

# Harbor Task Wrapper

[![Tests](https://github.com/yangmiaomiao37/harbor-task-wrapper/actions/workflows/tests.yml/badge.svg)](https://github.com/yangmiaomiao37/harbor-task-wrapper/actions/workflows/tests.yml)

**Turn a coding request into an explicit specification, a checked execution, and a patch you can review.**

[中文说明](README.zh-CN.md) · [Quick start](#quick-start) · [How it works](#how-it-works) · [Limits and trust](docs/TRUST.md) · [Example run](docs/EXAMPLES.md)

Harbor Task Wrapper is a local Python CLI and agent skill for developers who want more than a coding agent's final message. It compiles your request into a task contract and checks, runs Codex in a separate work directory, repeats the checks on the host, and returns the patch with an execution report.

**Status: `0.1.0-alpha.1`.** Lite is the supported workflow. Harbor container export is experimental. The project is independent of OpenAI and Harbor and is not an official integration or marketplace listing.

## Why use it?

- **Make acceptance explicit.** Keep `SPECIFICATION.md`, a public check, and a host-held check alongside each run.
- **Keep the result reviewable.** The default returns `patch.diff`; applying changes is a separate choice.
- **Separate agent configuration.** Use a temporary minimal `CODEX_HOME`, without copying your personal config or installed skills into it.
- **Keep evidence.** Inspect verification results, attempts, compiler/solver token counters, and the final message.
- **Recover from check failures.** An optional bounded retry resumes the same Codex session with the failure report.

Good fits include reproducible bugs, small features, tested refactors, and authoring tasks with machine-checkable deliverables. GUI operations, online account changes, and subjective quality judgments need other workflows. Generated tests can miss requirements: a green report means those checks passed.

## Quick start

You need **Python 3.9+**, Git, and a Codex CLI that supports `exec`, `--json`, `--output-schema`, and `unified_exec`. For model execution, configure Codex authentication and choose a model available to your account. The wrapper itself has no third-party Python dependencies. Supported host platforms are macOS and Linux.

```sh
git clone https://github.com/yangmiaomiao37/harbor-task-wrapper.git
cd harbor-task-wrapper
python3 -m unittest discover -s tests -v
```

Tests use a mock Codex executable. They make no model calls and need no login or Docker.

Try the included deliberately broken addition function in a temporary directory:

```sh
demo_dir="$(mktemp -d)"
cp -R examples/addition "$demo_dir/repo"

# Preview only: no model calls, no verification, no application.
python3 scripts/harbor_wrap.py solve \
  --repo "$demo_dir/repo" --work-root "$demo_dir/preview" --dry-run \
  "Fix add(a, b) and add tests for negative operands."

# Replace this value with a model ID your Codex account supports.
export HARBOR_WRAP_MODEL="your-model-id"

# Real run: compilation and solving both consume model usage.
python3 scripts/harbor_wrap.py solve \
  --repo "$demo_dir/repo" --work-root "$demo_dir/result" \
  --auto-retry 0 \
  "Fix add(a, b) and add tests for negative operands."

python3 scripts/harbor_wrap.py inspect "$demo_dir/result/run"
cat "$demo_dir/result/run/patch.diff"

# Apply after reviewing the result.
python3 scripts/harbor_wrap.py apply --run-dir "$demo_dir/result/run"
```

The demo's original test fails by design before the fix. Use a new output directory for each run. Artifact directories must be outside, and must not contain, the target repository. The wrapper refuses overlapping paths and nonempty output destinations.

## How it works

```mermaid
flowchart LR
    A[Request + repository context] --> B[Compile specification and checks]
    B --> C[Codex in separate work directory]
    C --> D[Host-side checks and integrity checks]
    D --> E[Report + patch]
    E --> F[Optional guarded application]
```

1. **Compile.** A Codex call receives bounded repository excerpts and returns a structured task bundle. Invalid generated Python checks stop the run.
2. **Execute.** Lite copies a filtered source snapshot into a separate Git workspace. `--clean-head` instead requests a detached worktree from the committed revision and requires the Git repository root. Codex receives the specification and public check.
3. **Verify.** Host-held copies of the checks run against the candidate workspace. The wrapper checks protected injected files for changes. A failed Codex process never becomes a verified result.
4. **Return.** The patch excludes injected harness files. Application checks the patch and changed-file snapshot digests, plus the current destination file contents, before writing. Intervening user edits require manual reconciliation.

Typical artifacts:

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

Treat run directories as private: they can contain source code, prompts, outputs, and local paths. Temporary Codex homes contain private authentication copies while a run is active and are removed on normal completion or handled failure. Abrupt host/process termination can leave artifacts behind.

## Choose the workflow

| Command / option | Behavior |
| --- | --- |
| `solve` | Compile, execute, verify, and return a patch. Default: `--apply none`. |
| `solve --dry-run` | Save a plan with `status: preview`; skip **all** model calls, checks, and application. |
| `init` | Write a scaffold for manual editing. Complete its spec and check before `run`. |
| `run` | Execute an existing task bundle. |
| `run --dry-run` | Preview Lite execution; in Harbor mode, export the experimental package without running it. |
| `inspect` | Read a saved report or trace counters. |
| `apply` | Apply an unchanged patch when destination files still match the run's baseline. |
| `--apply inplace` / `branch` | Opt into application after successful Lite checks. Branch mode checks out a new branch. |

Select a model with `--model` or `HARBOR_WRAP_MODEL`. There is no account-specific hardcoded default. `--compiler-model` can choose a different compiler. Defaults: compiler effort `medium`, solver effort `high`, compiler timeout 600 seconds, solver timeout 600 seconds **per attempt**, one retry. Set `--auto-retry 0` to use at most one solver attempt. Token counters describe observed usage; they are not a dollar estimate or a hard token budget.

### Agent skill

Install a self-contained skill without changing your Codex configuration:

```sh
python3 scripts/install_skill.py
```

This creates `~/.agents/skills/harbor-task-wrapper` with the runner included. Existing installations are not overwritten. Use `--dest` for another location. Then invoke `$harbor-task-wrapper` in a Codex session; restart the session if discovery has not refreshed. See the [official local skill documentation](https://learn.chatgpt.com/docs/build-skills#where-to-save-skills).

The repository also includes an agy-compatible `plugin.json`:

```sh
agy plugin validate . --strict
agy plugin install /absolute/path/to/harbor-task-wrapper
```

agy is optional. Installing this plugin does not register an OpenAI marketplace listing, provide model access, or replace Codex authentication.

### Experimental Harbor export

`--mode harbor` exports a Harbor-shaped container package and can invoke the installed `harbor run` when Docker is available. This path has **no Lite-style patch return and no parsed Harbor reward result**. A successful Harbor process exit is not reported as verified by this wrapper. Export layout has local tests; container execution and cross-version Harbor compatibility have not been certified. `auto` selects this path only when both Harbor and Docker are available. Use `lite` when you need the checked patch workflow described above.

## Trust, limitations, and evidence

**Run on trusted repositories.** Generated checks run on the host with your privileges. A work directory and minimal configuration are not a security sandbox. Common credential filenames are omitted from default snapshots and compiler excerpts; this is not a general secret detector. Custom provider configuration is not copied into the minimal Codex home. See [the trust model](docs/TRUST.md) before using private or untrusted code.

The included [example notes](docs/EXAMPLES.md) distinguish mock integration tests, real model smoke tests, and a benchmark-authoring experiment. We do not claim a general quality improvement or a fixed token-saving percentage.

## Development

```sh
python3 -m unittest discover -s tests -v
python3 scripts/harbor_wrap.py --help
```

CI runs the no-model tests on Linux and macOS. See [contribution guidance](CONTRIBUTING.md), [changes](CHANGELOG.md), and [MIT license](LICENSE).
