# Implement ForgeGraph

An offline asset pipeline may have dozens of independent conversions and several consumers of the same product. Implement a local build engine that runs the selected dependency closure, reuses verified content across invocations, and recovers when a tool fails or a build stops midway.

Submit a Python 3.11+ entry point named `forgegraph.py` and any local implementation modules it needs. From the workspace, a caller runs `python3 /path/to/forgegraph.py [--jobs N] [--target ID]...`, repeating the entire `--target ID` pair for additional selections. Use only the standard library. Subprocesses, threads, hashing and local persistence are available. Work offline, without a package manager or delegation to an existing build engine.

The [ForgeGraph specification](SPECIFICATION.md) governs graph validation, file visibility, scheduling, cache keys, publication, recovery and the JSON report. Verification uses the CLI against fresh and reused workspaces. The [public scenarios](public_cases.json) give literal inputs and expected observations. Additional checks may vary those inputs and interruption points under the same numbered requirements. Leave the contract and fixtures intact. Private storage and scheduling choices are yours within the published interface. Remote execution, hostile-code isolation, and power-loss durability are outside the assignment.
