# AGENTS.md

## Scope

Repo-local routing/context only. Do not repeat global Codex instructions. Global instructions control default behavior, commits, security, validation, and final response format unless this file gives a more specific repo-local rule.

## Context budget

- Start with `Path map`; read only rows relevant to the task.
- Prefer `rg`, targeted file reads, manifest reads, and nearby examples.
- Open linked files under `docs/agents/` only when the task matches their trigger.
- If editing a path with a nested `AGENTS.md`, read that file before editing.
- Avoid broad tree reads.

## Path map

| Path | Purpose | Read first | Edit notes | Avoid unless required |
|---|---|---|---|---|
| `pyproject.toml` | Python package metadata, dependencies, test extra, CLI script entrypoint. | For dependency, package, or command changes. | Keep setuptools packaging and `ant-upload-checker` entrypoint aligned. | New tooling/config unless requested. |
| `README.md`, `changelog.md` | User-facing behavior, install instructions, release notes. | For docs, packaging, or behavior verification. | Keep examples consistent with actual CLI behavior. | Large copied command output or local paths. |
| `ant_upload_checker/main.py` | CLI orchestration pipeline. | For end-to-end flow or entrypoint changes. | Keep orchestration thin; delegate behavior to owning modules. | Module internals unless changing that step. |
| `ant_upload_checker/setup_functions.py` | Interactive prompts, `.env` persistence, path/API-key validation. | For settings, prompts, env loading, path handling. | Preserve interactive `inquirer` flow and `.env` keys. | Real credentials or private paths. |
| `ant_upload_checker/film_processor.py` | File discovery, GuessIt parsing, dataframe creation, existing CSV merge. | For media scanning, parsed attributes, CSV compatibility. | Preserve dataframe column names and dtypes expected downstream. | Expensive broad filesystem scans in tests. |
| `ant_upload_checker/film_searcher.py` | ANT API search, retry/rate-limit behavior, title retry heuristics. | For API/search behavior and title matching. | Mock network calls in tests; preserve API response shape. | Live ANT requests during validation. |
| `ant_upload_checker/dupe_checker.py`, `ant_upload_checker/constants.py` | Duplicate decision logic and banned release groups. | For duplicate/banned/uploadable outcomes. | Keep output status strings compatible with CSV skip logic. | Reordering large constants without need. |
| `ant_upload_checker/output.py` | Final CSV writer. | For output path, encoding, or file creation behavior. | Keep `Film list.csv` output contract unless requested. | Broad output-format changes. |
| `ant_upload_checker/tests/` | Pytest coverage for processor, searcher, dupe checker, setup functions. | For nearby examples before changing behavior. | Add focused tests beside matching module tests. | Snapshot/golden files; none currently present. |

## Task routing

- ANT API/search behavior: inspect `ant_upload_checker/film_searcher.py`, title helper tests, response fixtures in `ant_upload_checker/tests/test_film_searcher.py`, and caller expectations.
- Film parsing/dataframe behavior: inspect `ant_upload_checker/film_processor.py`, matching processor tests, and downstream columns used by search/dupe/output modules.
- Duplicate/banned decision behavior: inspect `ant_upload_checker/dupe_checker.py`, `ant_upload_checker/constants.py`, and `ant_upload_checker/tests/test_dupe_checker.py`.
- CLI/script behavior: inspect `ant_upload_checker/main.py`, owning module for changed step, README run instructions, and matching tests.
- Setup/config behavior: inspect `ant_upload_checker/setup_functions.py`, env key expectations, path validation tests, and README setup flow.
- Config/build/CI behavior: inspect exact changed config plus command/workflow that consumes it.
- Test-only work: inspect target behavior and nearest existing test style; avoid production edits unless needed.
- Docs-only work: inspect relevant doc plus source only if verifying behavior.
- Bug fix: inspect reproduction path, failing or missing test, owning module, and nearby similar fixes.

## Key invariants

- Public CLI command is `ant-upload-checker`, backed by `ant_upload_checker.main:main`.
- User settings are stored in `.env` keys `API_KEY`, `INPUT_FOLDERS`, and `OUTPUT_FOLDER`; never persist real keys in repo artifacts.
- Output CSV contract centers on `Film list.csv` and columns `Full file path`, `Parsed film title`, `Film size (GB)`, `Resolution`, `Codec`, `Source`, `Release group`, `Already on ANT?`, and `Info`.
- Existing CSV skip/merge behavior depends on duplicate statuses beginning with `Duplicate` and banned statuses beginning with `Banned`.
- Live ANT network behavior should be isolated behind mocks for tests.

## Repo commands

Fill exact commands from manifests/docs. Use package manager already used by repo.

| Purpose | Command |
|---|---|
| install | `pip install -e .[test]` |
| lint | Not configured in manifest/docs |
| typecheck | Not configured in manifest/docs |
| unit tests | `python -m pytest ant_upload_checker/tests` |
| targeted test | `python -m pytest ant_upload_checker/tests/test_<module>.py -k '<test_name_or_expression>'` |
| build | Not configured in manifest/docs |
| format check | Not configured in manifest/docs |

## Validation selection

- Source change: run targeted test first, then lint/typecheck/build if practical.
- Search/API change: run `test_film_searcher.py` with network mocked; do not use live ANT unless explicitly requested.
- Parser/dataframe change: run `test_film_processor.py`, then full tests if dataframe columns or merge behavior changed.
- Duplicate logic change: run `test_dupe_checker.py`, then full tests if status strings or dataframe columns changed.
- Setup/env/path change: run `test_setup_functions.py`; avoid depending on a real `.env`.
- Config/CI change: run smallest command validating changed config.
- Docs-only change: no tests required unless docs are generated or validated.
- Unknown command: inspect manifests/docs; do not invent commands.

## Local summaries

Keep each under 40 words. Summaries are for routing, not documentation.

- `ant_upload_checker`: Installable Python package for scanning local film files, parsing media metadata, querying ANT, marking duplicates/uploadable items, and writing a CSV report.
- `ant_upload_checker/tests`: Pytest suite with mocked API behavior and tmp-path based filesystem checks for core modules.
- `pyproject.toml`: Setuptools project metadata, runtime dependencies, test extra, and console script declaration.
- `README.md`: User setup, run, update, development install, known issues, and example CSV output.

## Deferred context files

Create these only if useful. Open only when trigger matches.

| Trigger | File |
|---|---|
| architecture or cross-module design | `docs/agents/architecture.md` |
| testing strategy, fixtures, or flaky tests | `docs/agents/testing.md` |
| debugging production-like failures | `docs/agents/debugging.md` |
| release, versioning, changelog, packaging | `docs/agents/release.md` |
| security-sensitive code paths | `docs/agents/security.md` |

## Generated/low-value paths

Do not read or edit unless directly required.

- `.env`
- `.venv/`
- `__pycache__/`
- `.pytest_cache/`
- `*.egg-info/`
- `build/`, `dist/`
- Generated `Film list.csv` and `Film list old version backup.csv`

## Nested AGENTS suggestions

During initialization, add suggested nested files here if local rules would materially reduce context.

| Path | Why nested guidance may help |
|---|---|
| None currently | The repo is small enough for one root routing file. |

## Edit discipline

- Identify owning path from `Path map` before editing.
- Read nearest implementation and test examples first.
- Make the smallest correct change.
- Do not normalize formatting outside touched lines.
- Do not move code across directories unless requested.
- If multiple areas are touched, re-check whether nested `AGENTS.md` files apply.
