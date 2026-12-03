# ForgeGraph authoring example

This is a **benchmark problem draft**, generated through a pre-release version of Harbor Task Wrapper using Codex. It asks a solver to implement a recoverable incremental build engine. It does not include that engine.

Read the [task](instruction.md), [technical specification](SPECIFICATION.md), [public scenarios](public_cases.json), and [Chinese author notes](AUTHOR_NOTES.zh-CN.md). The [authoring brief](BRIEF.md) describes what the authoring run was asked to produce. The specification defines 13 numbered requirements; the public fixtures contain 14 scenarios and 31 steps.

The retained authoring checker validates file completeness, requirement references, fixture shape and selected consistency constraints. It never executes a ForgeGraph implementation:

```sh
cd examples/forgegraph
python3 check_draft.py
python3 -m unittest discover -s tests -v
```

The checker has 15 regression tests. Passing them does not establish that every expected engine result is correct. An independent reference implementation, complete behavioral verifier, container execution and difficulty calibration remain future work. The candidate resource budget in the author notes is uncalibrated.

See [run evidence and scope](../../docs/EXAMPLES.md). Raw model traces and machine-specific generation records are deliberately not part of this example.
