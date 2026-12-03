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

## What the automated tests cover

The wrapper suite checks compilation and solving with a mock Codex executable, retries, check failures, failed processes, model-free previews, protected files, overlapping artifact paths, source preservation, credential-file filtering, patch/destination integrity, Unicode filenames, nested Git targets, skill installation, and experimental package layout. CI runs these on Linux and macOS. The ForgeGraph suite separately exercises the authoring checker on valid and intentionally invalid draft fixtures.

These are regression tests for the supported behavior. They are not proof of adversarial containment, complete model correctness, or a general improvement in token efficiency.
