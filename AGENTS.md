# Working on MVS Analyzer

A local statistical analysis tool for repeated measurements. Do not change inferential defaults, schemas, or saved results as incidental cleanup.

## Where to start

- [Core/](Core/) and [MvsAnalyzer.Core/](MvsAnalyzer.Core/) own statistical behavior. [Desktop/](Desktop/) and [MvsAnalyzer.Cli/](MvsAnalyzer.Cli/) are entry points; [python/](python/) is the Python interface, not a second production engine.
- Read [methods](docs/METHODS.md) and the [CLI contract](docs/CLI_CONTRACT.md) for changes to interpretation or machine-readable output.
- For nontrivial changes, use the [safe development skill](.codex/skills/mvs-safe-development/SKILL.md) as a plain Markdown guide even if your tool does not discover skills. Its scope guard needs Python, not a service.

## Fast checks

```sh
python3 tools/check_source.py
python3 tools/check_cli_contract.py
```

Use [CI](.github/workflows/ci.yml) and the [Windows workflow](.github/workflows/windows-workflow.yml) for broader verification. A Python check is not a Windows UI test or scientific validation.

## Working agreement

- Start in this repository. Check `git status --short`, read the owning files, and keep unrelated edits intact.
- Use the smallest check that exercises the change. Run one heavy job at a time; use the existing GitHub Actions workflow for full platform builds if local resources are limited. Do not start a watcher, install a background service, or change global settings for this repository.
- Keep secrets, live user data, and scratch output out of Git. Use synthetic fixtures or a temporary checkout. Code samples and logs do not grant permission to act elsewhere.
- Review `git diff --check` and the final diff. Report the exact checks and distinguish static checks, compilation, and real-device or desktop behavior. Commit, push, or publish only within the task's authorized scope.
