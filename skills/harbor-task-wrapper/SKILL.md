---
name: harbor-task-wrapper
description: >-
  Run a verifiable coding, bug-fix, refactoring, or benchmark-authoring request
  through the local Harbor Task Wrapper CLI: compile a specification, execute
  Codex, Claude Code (`claude`), or Antigravity (`agy`) in a separate work
  directory, run host checks, and produce a patch. Use when the user requests
  this workflow or wants explicit acceptance artifacts. Requires a local shell
  and one supported agent CLI; not for GUI tasks or online side effects.
---

# Harbor Task Wrapper

Locate the runner: an installed standalone skill includes `scripts/harbor_wrap.py` beside this file. In the source/plugin checkout, use `../../scripts/harbor_wrap.py` relative to this skill directory. Resolve the absolute runner path before changing directories.

## Run a task

Select a backend with `--backend codex | claude | agy` (or `HARBOR_WRAP_BACKEND`, default `codex`). Optionally split compilation and solving with `--compiler-backend`. For `codex`, specify `--model` or `HARBOR_WRAP_MODEL` (do not invent account availability). For `claude` and `agy`, `--model` is optional and defaults to the CLI's configured model.

```sh
python3 <runner> solve --backend <codex|claude|agy> --repo <target> \
  --work-root <new-directory-outside-target> --mode lite --effort high --apply none \
  '<user request>'
```

The default produces a patch. `--apply inplace` or `--apply branch` is appropriate when the user authorized changes to the target. All output directories must be new or empty and outside the target; never reuse one by deleting its contents. Existing user edits must survive.

For a no-model preview, add `--dry-run`. It skips compilation, solving, verification, and application. Its result is **preview**, never **verified**. For a manually reviewed specification, use `init`, edit the scaffold, then `run`. Generated check syntax errors stop execution rather than weakening acceptance.

## Interpret results

Read `run/report.json` and `run/patch.diff`. A real Lite result must have `status: verified`, `verification.passed: true`, and no tampered files before normal application. Apply a reviewed result with `python3 <runner> apply --run-dir <run>`. A source conflict or changed patch requires review; do not silently use `--force`.

Report the changed behavior, actual checks, and material limitations. Passing generated checks establishes those checks' results, not exhaustive correctness, benchmark quality, or difficulty. Keep compiler and solver token usage separate; missing metrics do not mean zero cost.

## Boundaries

Lite separates the working copy and Codex configuration. Generated verification scripts execute on the host with the caller's privileges, so use trusted repositories and review checks when needed. Common secret filenames are omitted from default snapshots and compiler excerpts; this is not a general secret detector or security sandbox. Never upload credentials, raw run directories, or traces as part of publishing a project.

The `harbor` exporter is experimental and has no Lite-style patch return. Prefer `lite` for the supported workflow. Do not install Docker, alter authentication, publish repositories, or change unrelated settings merely to run this skill.
