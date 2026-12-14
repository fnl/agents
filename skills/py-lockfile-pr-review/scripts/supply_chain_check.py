#!/usr/bin/env python3
"""Check package versions against PyPI and OSV for supply-chain risk.

For each package version it reports: youngest file upload age, yanked status, advisories
(PyPI and OSV, including MAL- malware entries) and, with --lock, whether the lock file
hashes match the digests PyPI serves. For versions that are too young it suggests the
newest older release that is old enough and OSV-clean.

Usage:
    python supply_chain_check.py --from-json diff.json [--lock poetry.lock] [--min-age-hours 48]
    python supply_chain_check.py boto3==1.43.120 litellm==1.103.7

`diff.json` is the output of `lock_diff.py --json`. Needs `packaging`; read-only, network access.
Exit code: 2 = advisory/yanked/hash mismatch, 1 = too young or unverifiable, 0 = all clear.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

from packaging.version import InvalidVersion, Version

PYPI = "https://pypi.org/pypi"
OSV = "https://api.osv.dev/v1/query"


def fetch_json(url: str, payload: Optional[dict] = None) -> Optional[dict]:
    data = json.dumps(payload).encode() if payload else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def parse_time(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def youngest_upload(files: List[dict]) -> Optional[dt.datetime]:
    times = [parse_time(f["upload_time_iso_8601"]) for f in files]
    return max(times) if times else None


def osv_ids(name: str, version: str) -> List[Dict[str, str]]:
    result = fetch_json(OSV, {"package": {"name": name, "ecosystem": "PyPI"}, "version": version}) or {}
    return [{"id": v["id"], "summary": v.get("summary", "")} for v in result.get("vulns", [])]


def lock_hashes(lock_path: Path) -> Dict[str, Dict[str, str]]:
    """Return {normalized name: {filename: sha256}} for poetry.lock and uv.lock."""
    hashes: Dict[str, Dict[str, str]] = {}
    for package in tomllib.loads(lock_path.read_text()).get("package", []):
        entries = {}
        for item in package.get("files", []):
            entries[item["file"]] = item["hash"]
        sdist = package.get("sdist")
        for item in ([sdist] if sdist else []) + package.get("wheels", []):
            entries[item["url"].rsplit("/", 1)[-1]] = item["hash"]
        hashes[re.sub(r"[-_.]+", "-", package["name"]).lower()] = entries
    return hashes


def hash_mismatches(name: str, pypi_files: List[dict], locked: Dict[str, Dict[str, str]]) -> List[str]:
    expected = {f["filename"]: "sha256:" + f["digests"]["sha256"] for f in pypi_files}
    key = re.sub(r"[-_.]+", "-", name).lower()
    return sorted(
        filename for filename, digest in locked.get(key, {}).items() if expected.get(filename) != digest
    )


def fallback_version(name: str, current: str, min_age: dt.timedelta, now: dt.datetime) -> Optional[Tuple[str, dt.datetime]]:
    project = fetch_json(f"{PYPI}/{name}/json")
    if not project:
        return None
    current_version = Version(current)
    candidates = []
    for text, files in project["releases"].items():
        try:
            version = Version(text)
        except InvalidVersion:
            continue
        if not files or any(f.get("yanked") for f in files):
            continue
        if version >= current_version or (version.is_prerelease and not current_version.is_prerelease):
            continue
        uploaded = youngest_upload(files)
        if uploaded and now - uploaded >= min_age:
            candidates.append((version, text, uploaded))
    for _, text, uploaded in sorted(candidates, reverse=True):
        if not osv_ids(name, text):
            return text, uploaded
    return None


def check(name: str, version: str, min_age: dt.timedelta, now: dt.datetime, locked) -> Dict[str, Any]:
    result: Dict[str, Any] = {"name": name, "version": version, "flags": [], "status": "OK"}
    release = fetch_json(f"{PYPI}/{name}/{version}/json")
    if release is None:
        result.update(status="UNVERIFIED", detail="not found on PyPI (private index?)")
        return result

    files = release["urls"]
    uploaded = youngest_upload(files)
    result["uploaded"] = uploaded.strftime("%Y-%m-%d %H:%M") + "Z" if uploaded else "unknown"
    result["age_hours"] = round((now - uploaded).total_seconds() / 3600) if uploaded else None

    advisories = osv_ids(name, version) + [{"id": v["id"], "summary": ""} for v in release.get("vulnerabilities", [])]
    if advisories:
        result["advisories"] = advisories
        malware = any(a["id"].startswith("MAL-") for a in advisories)
        result["flags"].append("MALWARE" if malware else "VULNERABLE")
    if any(f.get("yanked") for f in files):
        result["flags"].append("YANKED")
    if locked is not None:
        bad = hash_mismatches(name, files, locked)
        if bad:
            result["hash_mismatch"] = bad
            result["flags"].append("HASH-MISMATCH")
    if result["flags"]:
        result["status"] = "/".join(result["flags"])
    elif uploaded is None or now - uploaded < min_age:
        result["status"] = "TOO YOUNG"
        result["fallback"] = fallback_version(name, version, min_age, now)
    return result


def collect(args: argparse.Namespace) -> List[Tuple[str, str]]:
    packages = [tuple(item.split("==", 1)) for item in args.packages]
    if args.from_json:
        changes = json.loads(Path(args.from_json).read_text())["lock_changes"]
        packages += [(p["name"], p["version"]) for p in changes["added"]]
        packages += [(p["name"], p["new"]) for p in changes["changed"]]
    return sorted(set(packages))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("packages", nargs="*", help="name==version")
    parser.add_argument("--from-json", help="output of lock_diff.py --json")
    parser.add_argument("--lock", help="poetry.lock or uv.lock to verify hashes against PyPI")
    parser.add_argument("--min-age-hours", type=float, default=48)
    args = parser.parse_args()

    packages = collect(args)
    if not packages:
        sys.exit("No packages given.")
    now = dt.datetime.now(dt.timezone.utc)
    min_age = dt.timedelta(hours=args.min_age_hours)
    locked = lock_hashes(Path(args.lock)) if args.lock else None
    results = [check(name, version, min_age, now, locked) for name, version in packages]

    print(f"Checked at {now:%Y-%m-%d %H:%M}Z, minimum age {args.min_age_hours:g}h (youngest file counts)\n")
    print(f"{'package':32} {'version':14} {'youngest file (UTC)':22} {'age':>7}  status")
    for r in results:
        age = f"{r['age_hours']}h" if r.get("age_hours") is not None else "-"
        print(f"{r['name']:32} {r['version']:14} {r.get('uploaded', '-'):22} {age:>7}  {r['status']}")
    for r in results:
        for advisory in r.get("advisories", []):
            print(f"\n!! {r['name']} {r['version']}: {advisory['id']} {advisory['summary']}")
        if r.get("hash_mismatch"):
            print(f"\n!! {r['name']} {r['version']}: lock hash differs from PyPI for {r['hash_mismatch']}")
        if r["status"] == "UNVERIFIED":
            print(f"\n?? {r['name']} {r['version']}: {r['detail']}")
        if r["status"] == "TOO YOUNG":
            fallback = r.get("fallback")
            text = f"{fallback[0]} (uploaded {fallback[1]:%Y-%m-%d %H:%M}Z, no OSV advisories)" if fallback else "none found"
            print(f"\n.. {r['name']} {r['version']}: too young; newest eligible older release: {text}")

    severe = any(r["flags"] for r in results)
    soft = any(r["status"] in ("TOO YOUNG", "UNVERIFIED") for r in results)
    sys.exit(2 if severe else 1 if soft else 0)


if __name__ == "__main__":
    main()
