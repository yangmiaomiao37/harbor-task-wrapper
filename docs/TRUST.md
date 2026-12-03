# Trust and execution boundaries

This Alpha is an automation tool for trusted local repositories. It is not a containment system for malicious code or an adversarial benchmark verifier.

## What runs where

The compiler sends bounded source excerpts and the request to the selected Codex model. Default source snapshots and excerpts skip common credential names (`.env*`, auth/credentials files, private key extensions and common SSH keys), agent configuration directories, symlinks and build caches. Arbitrary secrets embedded in ordinary source files are not detected. Codex itself can use filesystem tools: excerpt filtering does not restrict those tools' access. Review the repository and the active Codex sandbox policy before model use.

Lite normally creates a filtered snapshot and initializes an independent Git baseline. The explicit `--clean-head` option instead uses a detached Git worktree of HEAD (repository-root targets only), so committed content is included even if the default snapshot filters would omit it. Worktrees share Git object storage. Neither mode changes the underlying OS permission model.

Temporary `CODEX_HOME` directories use private copies of `auth.json` and, if available, `models_cache.json` from the caller's `CODEX_HOME` or `~/.codex`. Personal config and installed skills are not copied. The selected model, reasoning effort and minimal feature settings are written afresh. Custom provider endpoints and profiles are not carried over. Normal environment-based Codex authentication can still apply. [Official environment-variable reference](https://learn.chatgpt.com/docs/config-file/environment-variables).

Temporary homes are removed after normal execution and handled failures, including timeouts. A hard kill or machine crash can leave them on disk. Run artifacts are private; inspect local leftovers before sharing anything. The wrapper does not modify the live auth file and does not publish credentials.

## Host-held checks

The wrapper keeps verifier sources outside the candidate workspace and hashes the injected public files. The host reruns the retained check sources against the candidate. A syntax error stops execution. Checks may import candidate modules or start subprocesses, and run with the host user's filesystem and environment privileges. There is no separate OS identity or container boundary in Lite. A malicious candidate may attack this trust model. For adversarial evaluation, design and validate a separate isolated verifier.

Generated checks can be incomplete, incorrect, overly narrow, or overly strict. Compiler and solver can share assumptions. A host-held check is not an independent human oracle and is not proof of full correctness. Retry feedback may reveal details of the host-held checks to the solver. The `hidden` name describes placement, not a confidentiality guarantee.

## Files and application

Task and run outputs must be disjoint from the target repository. Existing nonempty artifact directories are refused instead of recursively deleted. Normal runs return a patch; applying is opt-in. Source symlinks are omitted from default snapshots, and changed-file symlink submissions require manual review.

Before application, the wrapper checks the saved patch and changed-file snapshots against their recorded hashes and compares affected destination files with the run's baseline. This catches accidental artifact edits and intervening user changes. These hashes are stored in an editable local report, not signed by a trusted service. They are not an adversarial authenticity mechanism. Non-Git application copies files individually and is not a multi-file transaction; review and back up important work.

`--force` bypasses failed-check refusal only. It cannot apply a preview, bypass digest validation, or overwrite files changed since the baseline. Older reports without the new integrity fields require manual patch review.

## Experimental container exporter

The exporter creates a package using the project's current Harbor-shaped template and can invoke the installed CLI. Public verifier source is also retained under `/tests`. This is not an audited container security boundary. Runtime dependency setup, task schema compatibility, authentication, result interpretation and artifact extraction need validation for the target Harbor version. No Lite-style patch is applied from this path.
