# Changelog

## Unreleased

- Add multi-CLI backend support via `--backend codex | claude | agy` (or `HARBOR_WRAP_BACKEND`), `--compiler-backend`, and `--agent-bin`:
  - **Codex (`codex`, default):** minimal `CODEX_HOME`, `--output-schema`, `exec resume --last`.
  - **Claude Code (`claude`):** non-interactive `-p`, `--json-schema`, `--disable-slash-commands`, `--strict-mcp-config`, `stream-json` telemetry, and `--resume <session_id>`.
  - **Antigravity (`agy`):** `-p <prompt>`, `--json-schema <path>`, `--disable-slash-commands`, `--settings {}`, `stream-json` telemetry (`tool_name` + `cache_read_tokens`), and `--resume <conversation_id>`.
  - Add mock integration tests in `tests/test_backends.py` covering `claude`, `agy`, session resume, tamper detection, preview mode, and mixed compiler/solver backends; verified `agy` end-to-end on `examples/addition`.
- Add vector hero banner (`assets/banner.svg`) and 1280×640 GitHub social preview card (`assets/social-preview.png`).
- Add 3-way animated Pelican Coast Ride visual showcase (`assets/pelican_comparison.mp4`, `assets/pelican_comparison.gif`, hero/filmstrip renders, and unmodified HTML fixtures under `examples/pelican-showdown/`).
- Upgrade bilingual `README.md` and `README.zh-CN.md` with badges, visual demos, and collapsible high-DPI galleries.
- Add GitHub issue and pull request templates under `.github/`.

## 0.1.0-alpha.1

First standalone release preparation.

- Refuse overlapping source/artifact paths and reuse of nonempty artifact directories.
- Make `solve --dry-run` model-free and distinguish preview from verified execution; previews cannot be applied.
- Default to returning a patch. Require explicit application and check destination baselines and artifact digests.
- Stop on invalid generated checks and unsuccessful Codex processes instead of reporting a weakened pass.
- Use private temporary auth copies and clean them after handled execution; skip common credential paths in default snapshots/excerpts.
- Keep compiler and solver diagnostics separate; bound retries and terminate owned process groups on timeout.
- Select the model explicitly or through `HARBOR_WRAP_MODEL`; add a self-contained local skill installer.
- Add bilingual documentation, an intentionally broken addition demo, a trust model, and no-model regression CI.

Harbor container export remains experimental. No claim of general token savings, benchmark-quality certification, or adversarial isolation is made.
