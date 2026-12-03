# Examples and evidence

## A small bug fix through the real Codex CLI

During `0.1.0-alpha.1` preparation, the wrapper processed this request in a disposable directory:

> Fix `math_util.add` to correctly add integers, preserve the signature, and add a negative-operand regression test.

The source initially returned `a - b`. The compiler produced a specification and public/host-held checks. One solver attempt changed the implementation to `a + b` and added a test for `add(-2, -3) == -5`. Both host checks passed, and protected harness files were unchanged. Default execution left the original source untouched. Explicit `apply` then copied the reviewed changes back, and both destination tests passed.

| Property | Observed value |
| --- | --- |
| Run date | 2026-12-03 UTC / 2026-12-02 Pacific |
| Host | macOS |
| Codex CLI | `0.167.0-alpha.4.1` |
| Model used in this account | `gpt-6.2-astra` |
| Compiler | `medium`, 42.27 seconds |
| Solver | `high`, 67.86 seconds, one attempt |
| Result | `verified`, two changed files |

[Sanitized counters and result](smoke-result.json) retain compiler and solver usage separately. No authentication, raw traces, source-machine paths or account identifiers are included. These timings are one observation, not a performance guarantee. Model names and access depend on the account; choose an available model when reproducing the example. Minor release-preparation changes after this smoke test were verified with the regression suite.

Use the [README quick start](../README.md#quick-start) and the [deliberately broken addition fixture](../examples/addition/math_util.py) to reproduce the workflow. A real run consumes model usage. No-model CI uses a mock executable and exercises failure paths without a subscription.

## A SWE Marathon authoring run

[ForgeGraph](../examples/forgegraph/README.md) demonstrates a different use: producing a structured problem statement and its authoring checks. The task asks future solvers to build an incremental dependency engine with content-based caching, bounded concurrency and interruption recovery.

The authoring run used a pre-release prototype with `gpt-6.2-astra`: compiler effort `medium`, solver effort `high`. Compilation took 161.72 seconds and generation took 549.67 seconds in one solver attempt. Public and host-held checks passed. The retained output contains 13 numbered requirements, 14 public scenarios, 31 steps, and an authoring checker with 15 regression tests.

This evidence establishes successful generation and structural validation of a **draft**. The public scenarios have not been run against a real ForgeGraph engine. There is no completed independent reference solution, full behavioral grader, or difficulty calibration. The product can support an authoring process; it does not certify the resulting benchmark.

## A single-file animation comparison (Pelican Coast Ride)

[Pelican Showdown](../examples/pelican-showdown/README.md) compares three unmodified single-file `pelican.html` outputs generated from the same five-bullet prompt (pelican riding a bicycle along the coast with articulated pedals, flapping wings, subtle head bob, wind-blown feathers, looping clouds/waves, pause/resume/replay controls, and `prefers-reduced-motion`) using `gpt-6.2-astra` on macOS:

| Setup | Size / Lines | Automated Chrome CDP check | Notable differences & tradeoffs |
| --- | ---: | --- | --- |
| Default `~/.codex` (desktop plugins + memories + hooks) | 13.1 KB / 62 | 4/4 distinct frames, pause/resume/replay work, 0 errors | Fast (~96s), 2-link leg IK works, but **omitted wind-blown head feathers** (animated a scarf instead), drew only one wing, wrote 0 tests, and replay resumed playback under `prefers-reduced-motion`. |
| Isolated clean `CODEX_HOME` (`high`, `memories=false`, `unified_exec=true`) | 22.4 KB / 288 | 4/4 distinct frames, pause/resume/replay work, 0 errors | 308 SVG nodes, independent wind-blown head crest (`±5°`) & tail (`±3°`), dual wings, 5-layer waves, timer, and **5/5 self-written unit tests passing**; longer runtime (~420s under `high` effort). |
| `harbor-wrap` (auto-compiled spec + Chrome `getScreenCTM()` verifier) | 23.5 KB / 304 | 4/4 distinct frames, pause/resume/replay work, 0 errors | Compiler generated a 7.2 KB headless Chrome `getScreenCTM()` geometry verifier (19 SVG landmarks, `<5%` crank-radius foot-slip tolerance across 74 angles). Output added a `±14°` head feather tuft, pitching feet, sailor cap, speed-synced 6-layer coast, and strict `prefers-reduced-motion` on replay; highest latency (~107s compile + full high-effort solve). |

This is a single-prompt visual comparison illustrating both the verification gains and the latency tradeoff of heavier compilation on creative frontend tasks; it is not a general benchmark claim. See [`assets/pelican_comparison.mp4`](../assets/pelican_comparison.mp4) and [`examples/pelican-showdown/`](../examples/pelican-showdown/README.md) to inspect the outputs directly.

## What the automated tests cover

The wrapper suite checks compilation and solving with a mock Codex executable, retries, check failures, failed processes, model-free previews, protected files, overlapping artifact paths, source preservation, credential-file filtering, patch/destination integrity, Unicode filenames, nested Git targets, skill installation, and experimental package layout. CI runs these on Linux and macOS. The ForgeGraph suite separately exercises the authoring checker on valid and intentionally invalid draft fixtures.

These are regression tests for the supported behavior. They are not proof of adversarial containment, complete model correctness, or a general improvement in token efficiency.
