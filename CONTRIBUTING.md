# Contributing

Start with a reproducible problem and the user-visible behavior you want to change. Keep pull requests focused and include a regression test for behavioral fixes.

```sh
python3 -m unittest discover -s tests -v
```

These tests use a fake Codex executable. Do not require model credentials, paid calls, Docker, or an agy installation in the default test suite. Keep runtime code compatible with Python 3.9+, macOS and Linux, and avoid third-party runtime dependencies.

Before a real integration run, use a disposable source directory and an artifact directory outside it. Review generated checks. Record model/CLI configuration, what ran, and what remained unverified. Do not commit raw credentials, `.env` files, private source excerpts, or run traces. Sanitized evidence should state its limitations.

Useful contributions include task-contract quality, smaller reproducible regressions, timeout/cancellation handling, result observability and independently tested Harbor compatibility. Changes to default application, model selection or validation behavior should update both READMEs and the changelog.

By contributing, you agree that your contributions are provided under the repository's MIT license.
