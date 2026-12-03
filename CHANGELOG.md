# Changelog

## Unreleased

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
