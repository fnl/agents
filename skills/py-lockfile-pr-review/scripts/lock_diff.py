#!/usr/bin/env python3
"""Diff pyproject.toml and the lock file (poetry.lock or uv.lock) between two git revisions.

Reports every added, removed and re-versioned package (direct and transitive), changes to
direct dependency constraints, and sanity-checks that the head lock satisfies pyproject.

Usage (run inside the project directory that holds pyproject.toml and the lock file):
    python lock_diff.py [--base REV] [--head REV|WORKTREE] [--json]

Needs Python 3.11+ (tomllib) or `tomli`, plus `packaging`.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

LOCK_FILES = ("poetry.lock", "uv.lock")
TOKEN = re.compile(r"(\^|~=|~|==|>=|<=|!=|>|<|=)?\s*([0-9A-Za-z.*+!_-]+)")


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True, stderr=subprocess.PIPE)


def default_base() -> str:
    for main in ("origin/main", "origin/master", "main", "master"):
        try:
            return git("merge-base", "HEAD", main).strip()
        except subprocess.CalledProcessError:
            continue
    sys.exit("Could not find a merge base; pass --base explicitly.")


def read_at(rev: str, filename: str) -> Optional[str]:
    if rev == "WORKTREE":
        path = Path(filename)
        return path.read_text() if path.exists() else None
    try:
        return git("show", f"{rev}:./{filename}")
    except subprocess.CalledProcessError:
        return None


def load_lock(text: str) -> Dict[str, Dict[str, Any]]:
    packages = tomllib.loads(text).get("package", [])
    result = {}
    for package in packages:
        source = package.get("source", {})
        if isinstance(source, dict) and ("editable" in source or "virtual" in source):
            continue
        result[normalize(package["name"])] = package
    return result


def dependency_names(package: Dict[str, Any]) -> List[str]:
    deps = package.get("dependencies", {})
    if isinstance(deps, dict):
        return sorted(normalize(name) for name in deps)
    return sorted(normalize(dep["name"]) for dep in deps)


def poetry_to_pep440(constraint: str) -> str:
    """Translate a poetry constraint to PEP 440; alternatives (||) are joined with '|'."""
    clauses: List[str] = []
    for alternative in constraint.split("||"):
        parts = []
        for op, version in TOKEN.findall(alternative.replace(",", " ")):
            if version == "*":
                continue
            release = [int(n) for n in re.findall(r"\d+", version.split("+")[0])[:4]]
            if op == "^" and release:
                index = next((i for i, n in enumerate(release) if n), len(release) - 1)
                upper = release[:index] + [release[index] + 1]
                parts += [f">={version}", "<" + ".".join(map(str, upper))]
            elif op == "~" and release:
                index = 1 if len(release) > 1 else 0
                upper = release[:index] + [release[index] + 1]
                parts += [f">={version}", "<" + ".".join(map(str, upper))]
            elif op in ("", "="):
                parts.append(f"=={version}")
            else:
                parts.append(f"{op}{version}")
        clauses.append(",".join(parts))
    return "|".join(clauses)


def direct_dependencies(pyproject: Dict[str, Any]) -> Dict[Tuple[str, str], str]:
    """Return {(group, normalized name): constraint} for poetry and PEP 621 / uv projects."""
    found: Dict[Tuple[str, str], str] = {}

    def add_poetry(group: str, table: Dict[str, Any]) -> None:
        for name, spec in table.items():
            if name.lower() == "python":
                continue
            if isinstance(spec, dict):
                spec = spec.get("version", f"<non-registry: {sorted(spec)}>")
            found[(group, normalize(name))] = str(spec)

    poetry = pyproject.get("tool", {}).get("poetry", {})
    add_poetry("main", poetry.get("dependencies", {}))
    add_poetry("dev", poetry.get("dev-dependencies", {}))
    for group, body in poetry.get("group", {}).items():
        add_poetry(group, body.get("dependencies", {}))

    def add_pep508(group: str, entries: List[Any]) -> None:
        for entry in entries:
            if isinstance(entry, str):
                req = Requirement(entry)
                found[(group, normalize(req.name))] = str(req.specifier) or "*"

    project = pyproject.get("project", {})
    add_pep508("main", project.get("dependencies", []))
    for extra, entries in project.get("optional-dependencies", {}).items():
        add_pep508(f"extra:{extra}", entries)
    for group, entries in pyproject.get("dependency-groups", {}).items():
        add_pep508(group, entries)
    add_pep508("dev", pyproject.get("tool", {}).get("uv", {}).get("dev-dependencies", []))
    return found


def satisfies(constraint: str, version: str, is_poetry: bool) -> Optional[bool]:
    """True/False, or None when the constraint is not a registry version range."""
    if constraint.startswith("<non-registry"):
        return None
    spec = poetry_to_pep440(constraint) if is_poetry else constraint
    if spec in ("", "*"):
        return True
    return any(SpecifierSet(alt).contains(version, prereleases=True) for alt in spec.split("|"))


def sanity_check(pyproject: Dict[str, Any], lock: Dict[str, Dict[str, Any]], is_poetry: bool) -> List[str]:
    problems = []
    for (group, name), constraint in sorted(direct_dependencies(pyproject).items()):
        package = lock.get(name)
        if package is None:
            problems.append(f"[{group}] {name} {constraint}: NOT IN LOCK")
            continue
        if satisfies(constraint, package["version"], is_poetry) is False:
            problems.append(f"[{group}] {name} {constraint}: lock has {package['version']} (VIOLATES)")
    return problems


def compare(old: Dict[str, Dict[str, Any]], new: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    both = sorted(old.keys() & new.keys())
    return {
        "added": [{"name": n, "version": new[n]["version"]} for n in sorted(new.keys() - old.keys())],
        "removed": [{"name": n, "version": old[n]["version"]} for n in sorted(old.keys() - new.keys())],
        "changed": [
            {"name": n, "old": old[n]["version"], "new": new[n]["version"]}
            for n in both
            if old[n]["version"] != new[n]["version"]
        ],
        "same_version_dependency_changes": [
            {"name": n, "old_deps": dependency_names(old[n]), "new_deps": dependency_names(new[n])}
            for n in both
            if old[n]["version"] == new[n]["version"] and dependency_names(old[n]) != dependency_names(new[n])
        ],
    }


def toml_changes(old: Dict[Tuple[str, str], str], new: Dict[Tuple[str, str], str]) -> List[str]:
    return [
        f"[{key[0]}] {key[1]}: {old.get(key, '(absent)')} -> {new.get(key, '(absent)')}"
        for key in sorted(old.keys() | new.keys())
        if old.get(key) != new.get(key)
    ]


def print_report(report: Dict[str, Any]) -> None:
    changes = report["lock_changes"]
    print(f"{report['lock_file']}: {report['base'][:10]} -> {report['head']}")
    print("\npyproject direct-dependency changes:")
    print("\n".join(f"  {line}" for line in report["pyproject_changes"]) or "  none")
    for title, key in (("ADDED", "added"), ("REMOVED", "removed")):
        print(f"\n{title}:")
        print("\n".join(f"  {p['name']} {p['version']}" for p in changes[key]) or "  none")
    print("\nVERSION CHANGED:")
    print("\n".join(f"  {p['name']}: {p['old']} -> {p['new']}" for p in changes["changed"]) or "  none")
    print("\nSAME VERSION, DEPENDENCIES CHANGED:")
    print("\n".join(f"  {p['name']}: {p['old_deps']} -> {p['new_deps']}"
                    for p in changes["same_version_dependency_changes"]) or "  none")
    print("\nSANITY (pyproject vs lock):")
    print("\n".join(f"  {p}" for p in report["sanity_problems"]) or "  OK: all direct dependencies satisfied")
    print(f"\nnote: {report['note']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", help="base revision (default: merge-base with origin/main)")
    parser.add_argument("--head", default="HEAD", help="head revision or WORKTREE (default: HEAD)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()

    lock_name = next((name for name in LOCK_FILES if Path(name).exists()), None)
    if lock_name is None or not Path("pyproject.toml").exists():
        sys.exit("Run inside a directory containing pyproject.toml and poetry.lock or uv.lock.")
    base = args.base or default_base()

    old_lock_text, new_lock_text = read_at(base, lock_name), read_at(args.head, lock_name)
    old_toml_text, new_toml_text = read_at(base, "pyproject.toml"), read_at(args.head, "pyproject.toml")
    if new_lock_text is None or new_toml_text is None:
        sys.exit(f"{lock_name} or pyproject.toml missing at {args.head}.")

    new_lock = load_lock(new_lock_text)
    new_toml = tomllib.loads(new_toml_text)
    old_toml_deps = direct_dependencies(tomllib.loads(old_toml_text)) if old_toml_text else {}

    report = {
        "lock_file": lock_name,
        "base": base,
        "head": args.head,
        "pyproject_changes": toml_changes(old_toml_deps, direct_dependencies(new_toml)),
        "lock_changes": compare(load_lock(old_lock_text) if old_lock_text else {}, new_lock),
        "sanity_problems": sanity_check(new_toml, new_lock, lock_name == "poetry.lock"),
        "note": "content-hash freshness is not checked here; run `poetry check --lock` or `uv lock --check`.",
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)
    sys.exit(1 if report["sanity_problems"] else 0)


if __name__ == "__main__":
    main()
