---
name: py-lockfile-pr-review
description: Review a PR or branch that changes pyproject.toml and a poetry.lock or uv.lock. Lists every changed package including transitive ones, sanity-checks pyproject against the lock, verifies the deployment really installs from the lock, then checks changed versions against PyPI and OSV for advisories, malware and releases younger than 72 hours, and proposes remediations. Use when reviewing dependency or lock file changes, bumping packages, "supply chain" or "cooldown" checks, or asking whether a lock file is deployed as-is.
---

# Lockfile PR Review

Read-only review. Never edit files unless the user asks; show diffs of proposed edits instead.
Scripts need Python 3.11+ (or `tomli`) and `packaging`; run them as
`uv run --with packaging python <script>` or `poetry run python <script>` if the system Python lacks it.
Script paths below are relative to this skill folder.

If the current interpreter is not Python 3.11+ or `packaging` ins't available, abort your work and inform the user how to best switch to a compatible version.

## Workflow

Copy this checklist and tick it off. Steps 2 and 3 are gates.

- [ ] 1. Inventory changes and sanity-check
- [ ] 2. Gate: does deployment honor the lock?
- [ ] 3. Supply-chain check of changed versions
- [ ] 4. Report and remediation

### 1. Inventory and sanity check

Run inside the project directory (where `pyproject.toml` and the lock live):

```
python <skill>/scripts/lock_diff.py --json > /tmp/diff.json   # then without --json for reading
```

It diffs against the merge base with `origin/main` (override with `--base`, `--head WORKTREE` for uncommitted work).
It lists added, removed and re-versioned packages (direct AND transitive), changed direct constraints,
and checks every direct dependency in `pyproject.toml` is satisfied by the lock.
Also run `poetry check --lock` or `uv lock --check` when available (content-hash freshness).

If the sanity check fails or the lock is stale: report it and stop. Everything downstream assumes a consistent lock.

### 2. Gate: deployment honors the lock

Find how the project is built and deployed (Dockerfiles, CI workflows, deploy scripts) and judge it using
[REFERENCE.md](REFERENCE.md#a-does-deployment-honor-the-lock). Trace the whole chain from lock to running environment.

- NOT honored (versions can differ from the lock, including transitive): raise it as a concern, explain exactly why with file and line references, and ABORT. Do not run step 3.
- Honored: continue. Record weaker findings (no hash verification, unpinned `pip`, floating base image) as warnings for the report.

### 3. Supply-chain check

```
python <skill>/scripts/supply_chain_check.py --from-json /tmp/diff.json --lock <lockfile> --min-age-hours 72
```

For every added or re-versioned package it reports youngest-file upload age, yanked state, PyPI and OSV advisories
(`MAL-` IDs are malware), lock-vs-PyPI hash agreement, and the newest older release that is old enough and OSV-clean.
Exit code 2 = advisory/yanked/hash mismatch, 1 = too young or unverifiable, 0 = clear.

- Any advisory, malware ID, yank or hash mismatch: flag loudly at the top of the report, before anything else.
- Packages younger than 72h: list them separately as "too young to be sure about".
- Packages not found on PyPI (private index): list as UNVERIFIED. Never call them safe.

### 4. Report and remediation

Report title: Include the PR number and the branch name.
Put the report into a temporary file named `lockfile-pr-review-$PR_NUMBER-$BRANCH_NAME.md`.
Use this order: loud security findings, deployment concerns, too-young packages, unverified packages, then remediations
from [REFERENCE.md](REFERENCE.md#c-remediation-ladder). For transitive dependencies prefer every option that
keeps them out of `pyproject.toml`; lifting into the toml is the last resort and needs a stated reason.

## Pitfalls

- Do not stop at packages named in `pyproject.toml`; most of the risk is in transitive changes.
- A parent package may pin its children exactly (e.g. an internal utils package pinning `litellm`). Name the parent.
- A matching hash only proves the lock agrees with the index, not that the release is benign.
- Age is measured from the youngest file of a release, matching Poetry's own cooldown semantics.
- Only state tool features you have verified for the version in use; check the Poetry or uv version that generated the lock and the one CI pins.
- Advisory databases only know reported problems. Say so; no content scan is performed.
