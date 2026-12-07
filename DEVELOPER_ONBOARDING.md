# Developer onboarding: automated-paper-distribution

## Start here

This repository contains the paper wallet distribution app. Start with [README](README.md) for the current behavior and operating instructions. Read any local `AGENTS.md`, `CONTRIBUTING.md`, `CODEX.md`, and security guidance before changing code. This workspace contains independent Git repositories; run Git commands inside this repository.

Python 3.12+, Rust, and the Catecash `zingolib-cli` build described in [README](README.md). Create a virtual environment and install `requirements.txt` using the README steps.

## Shared development workflow

Follow the [Catecash development workflow](https://github.com/catecash/.github/blob/main/docs/DEVELOPMENT_WORKFLOW.md) for project item selection, solution and step planning, parallel work, verification, pushes, and status updates. Apply the repository-specific checks and release instructions below.

## Local verification

`.venv/bin/python -m unittest discover -s tests -v`

## Naming conventions

Use `snake_case` for Python modules, functions, variables, and test files; `PascalCase` for classes; and `UPPER_SNAKE_CASE` for constants. Follow PEP 8 and any existing formatter. Name tests for the behavior they protect.

## Review and release

Keep generated PDFs, keys, funding wallets, and operator data outside Git. Each PDF contains spending keys.
