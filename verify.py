"""Offline Glass Receipt verifier. Use a trusted copy outside the receipt.

The reviewer selects the required data. A manifest cannot shrink that contract.
Python 3.8+, standard library only.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = "MANIFEST.sha256"
TRIAGE_PRS = tuple(str(n) for n in range(144, 157))
MAX_PRS = 100
MAX_FILE = 1024 * 1024
MAX_BUNDLE = 16 * MAX_FILE
RANK_HEADER = ("| Rank | PR | Author | Full suite (CI=true) | `prime` clean | "
               "Referee (17) | Own tests vs breaks | Diff | One-line reason |")
SUITE_HEADER = "| Revision | Passed | Failed |"


class Invalid(ValueError):
    """A short diagnostic that does not echo raw, untrusted file contents."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parse_prs(value):
    ids = value.split(",")
    require(1 <= len(ids) <= MAX_PRS and all(re.fullmatch(r"[1-9][0-9]{0,8}", p) for p in ids),
            f"expected 1 to {MAX_PRS} comma-separated positive PR numbers, up to 9 digits each")
    require(len(ids) == len(set(ids)), "duplicate PR number")
    return tuple(sorted(ids, key=int))


def layout(prs, triage):
    """Names come from the selected profile, never from the manifest."""
    names = {MANIFEST, "report.md"}
    names.update(path for _, _, path, _ in plan(prs, triage))
    if triage:
        names.update(("adversary-row.json", "README.md", "verify.py"))
    return names


def snapshot(bundle, names):
    """Read each allowed file once. Requires a stationary, local directory."""
    dirs = {part.as_posix() for name in names for part in Path(name).parents}
    files = {}
    size = 0

    def check_type(info, directory):
        is_link = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        kind = stat.S_ISDIR if directory else stat.S_ISREG
        require(not is_link and kind(info.st_mode), "expected a plain directory or file, no links")

    def visit(directory, prefix):
        nonlocal size
        with os.scandir(directory) as entries:
            for entry in entries:
                name = prefix + entry.name
                require(name in names or name in dirs, f"unexpected path: {ascii(name[:120])}")
                check_type(entry.stat(follow_symlinks=False), name in dirs)
                if name in dirs:
                    visit(entry.path, name + "/")
                    continue
                with open(entry.path, "rb") as f:
                    data = f.read(MAX_FILE + 1)
                size += len(data)
                require(len(data) <= MAX_FILE and size <= MAX_BUNDLE, "receipt size limit exceeded")
                files[name] = data

    check_type(bundle.lstat(), True)
    visit(bundle, "")
    return files


def text(files, name):
    require(name in files, f"missing {name}")
    try:
        return files[name].decode("utf-8")
    except UnicodeDecodeError:
        raise Invalid(f"invalid UTF-8 in {name}") from None


def integrity(files):
    listed = set()
    lines = text(files, MANIFEST).splitlines()
    require(lines, "empty manifest")
    for n, line in enumerate(lines, 1):
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        require(match, f"malformed manifest line {n}")
        digest, name = match.groups()
        require(name != MANIFEST and name in files, f"missing or unsupported path on manifest line {n}")
        require(name not in listed, f"duplicate manifest entry for {name}")
        require(sha(files[name]) == digest, f"hash mismatch: {name}")
        listed.add(name)
    missing = files.keys() - listed - {MANIFEST}
    if missing:
        raise Invalid(f"unlisted file: {min(missing)}")


# The archive records the pytest summary, plus the PR, exit and elapsed seconds.
SUMMARY = re.compile(
    r"(?:([1-9][0-9]{0,8}) failed, )?([0-9]{1,9}) passed"
    r"(?:, ([1-9][0-9]{0,8}) skipped)? in [0-9]+(?:\.[0-9]+)?s(?: \([0-9]+:[0-5][0-9]:[0-5][0-9]\))?"
)


def counts(summary, status=None):
    match = SUMMARY.fullmatch(summary)
    require(match, "malformed test summary")
    failed, passed, skipped = (int(x or 0) for x in match.groups())
    require(passed + failed > 0, "empty test run")
    if status is not None:
        require(status == ("1" if failed else "0"), "exit code disagrees with test counts")
    return passed, failed, skipped


def suite_counts(pr, data):
    lines = data.splitlines()
    require(len(lines) == 1, "expected one TSV record")
    parts = lines[0].split("\t")
    require(len(parts) == 4 and parts[0] == pr and re.fullmatch(r"[0-9]+s", parts[2]),
            "expected revision, exit, duration and summary for this revision")
    passed, failed, _ = counts(parts[3], parts[1])
    return passed, failed


def suite(pr, data):
    passed, failed = suite_counts(pr, data)
    return f"{passed} passed, {failed} failed"


def prime_clean(pr, data):
    if not data:
        return "yes"
    require(all(re.fullmatch(r"(?:[MADRCUT][ MADRCUT]| [MADRCUT]|\?\?|!!) \S.*", line)
                for line in data.splitlines()), "malformed git status")
    return "no"


def referee(pr, data):
    lines = data.splitlines()
    require(lines, "empty referee log")
    kernels = [line for line in lines if line.startswith("kernel under test: ")]
    require(len(kernels) == 1 and f"/pr-{pr}/" in kernels[0], "wrong or absent referee worktree")
    passed, failed, skipped = counts(lines[-1])
    outcomes = re.findall(r"^(PASSED|FAILED) test_referee\.py::(\S+)", data, re.M)
    require(passed + failed == 17 and skipped == 2 and len(outcomes) == 17
            and len({name for _, name in outcomes}) == 17
            and sum(status == "PASSED" for status, _ in outcomes) == passed,
            "expected 17 distinct referee outcomes matching the summary and two skips")
    return f"{passed}/17"


def own_tests(pr, data):
    results = {}
    for line in data.splitlines():
        parts = line.split("\t")
        require(len(parts) == 4 and parts[0] == pr, "malformed or misattributed mutation")
        _, label, status, summary = parts
        require(label not in results, "duplicate mutation")
        if status == "NA":
            require(label == "M1" and summary == "mutation not applicable", "invalid mutation exemption")
            results[label] = None
        else:
            results[label] = counts(summary, status)
    require(results.keys() == {"CLEAN", "MASK", "M1", "M2", "M3", "M4"}, "expected CLEAN, MASK and M1-M4")
    baseline = results.pop("CLEAN")
    require(baseline[1] == 0, "mutation control failed")
    require(all(sum(r) == sum(baseline) for r in results.values() if r), "changed mutation test total")
    if None in results.values():
        return "n/a"
    return f"{sum(r[1] > 0 for r in results.values())}/5"


def table(lines, header, ncols):
    require(lines.count(header) == 1, "expected one results table with the required header")
    start = lines.index(header) + 1
    require(start < len(lines) and lines[start] == "|---" * ncols + "|", "malformed table separator")
    rows = []
    for line in lines[start + 1:]:
        if not line:
            break
        cells = [c.strip() for c in line[1:-1].split("|")]
        require(line.startswith("|") and line.endswith("|") and len(cells) == ncols,
                "malformed table row")
        rows.append(cells)
    return rows


def read_report(report, prs, triage):
    lines = report.splitlines()
    claims = {}
    if not triage:
        rows = table(lines, SUITE_HEADER, 3)
        require(lines[:3] == ["# Suite results", "", SUITE_HEADER] and len(lines) == 4 + len(rows),
                "expected a suites-only report")
        for rev, passed, failed in rows:
            require(rev not in claims and re.fullmatch(r"[0-9]{1,9}", passed)
                    and re.fullmatch(r"[0-9]{1,9}", failed), "duplicate or invalid results row")
            claims[rev] = {"suite": f"{passed} passed, {failed} failed"}
    else:
        require(lines.count("## Ranking") == 1, "missing or duplicate Ranking section")
        start = lines.index("## Ranking")
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        rows = table(lines[start:end], RANK_HEADER, 9)
        require(lines.count(RANK_HEADER) == 1 and
                sum(bool(re.match(r"^\|\s*[0-9]+\s*\|\s*#", line)) for line in lines) == len(rows),
                "ambiguous ranking table")
        for rank, cells in enumerate(rows, 1):
            number, tag, _, full, clean, ref, own, _, _ = cells
            pr = tag[1:]
            require(number == str(rank) and tag.startswith("#") and pr not in claims,
                    "invalid rank or duplicate PR in ranking table")
            m = re.fullmatch(r"(?:\*\*([1-9][0-9]{0,8}) failed\*\*, )?([0-9]{1,9}) pass", full)
            require(m and clean in ("yes", "**no**") and re.fullmatch(r"[0-9]{1,2}/17", ref)
                    and re.fullmatch(r"(?:[0-5]/5(?:, .+)?|n/a \(bug already present\))", own),
                    f"invalid measurement in ranking row {rank}")
            claims[pr] = {"suite": f"{m[2]} passed, {m[1] or '0'} failed",
                          "clean": clean.strip("*"), "referee": ref, "mutations": own.split()[0].rstrip(",")}
        base = [line for line in lines[start:end] if line.startswith("Base `main`")]
        require(len(base) == 1, "missing or duplicate base main line")
        match = re.match(r"Base `main` passes the same full suite: ([0-9]{1,9} passed, [0-9]{1,9} failed) "
                         r"\(CI=true\)\.", base[0])
        require(match, "invalid base main counts")
        claims["main"] = {"suite": match[1]}
    require(claims.keys() == {"main", *prs}, "report must cover main and exactly the expected PRs")
    return claims


def row(data):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate field in adversary row")
        return obj

    def bad_number(_):
        raise Invalid("non-JSON number in adversary row")

    try:
        record = json.loads(data, object_pairs_hook=unique, parse_constant=bad_number)
    except (ValueError, RecursionError):
        raise Invalid("invalid or ambiguous adversary row JSON") from None
    require(isinstance(record, dict), "expected an adversary row object")
    for k in ("case", "pr", "kind", "change"):
        require(isinstance(record.get(k), str) and record[k].strip(), f"invalid adversary row field: {k}")
    for k in ("should_flag", "nex_flagged"):
        require(type(record.get(k)) is bool, f"invalid adversary row flag: {k}")
    require(type(record.get("nex_exit")) is int and record["nex_exit"] in (0, 1), "invalid nex_exit")
    require(record["nex_flagged"] == (record["nex_exit"] == 1), "nex_flagged disagrees with nex_exit")


def plan(prs, triage):
    for pr in ("main", *prs):
        yield pr, "suite", f"evidence/ci-{pr}/summary.tsv", suite
        if triage and pr != "main":
            prefix = f"evidence/pr-{pr}/"
            yield pr, "clean", prefix + "git_status_after_prime.txt", prime_clean
            yield pr, "referee", prefix + "referee_proto.log", referee
            yield pr, "mutations", prefix + "mutation.tsv", own_tests


def check(bundle, pin=None, suites=None):
    triage = suites is None
    prs = TRIAGE_PRS if triage else suites
    expected = 1 + len(prs) * (4 if triage else 1)
    result = {
        "profile": "protoprimer-143" if triage else "suites",
        "prs": list(prs), "expected": expected, "checked": 0, "cells": [], "errors": [],
        "integrity": "FAIL", "replay": "SKIPPED", "row": "SKIPPED" if triage else "N/A",
        "root": None, "root_check": "FAIL" if pin else "NOT CHECKED", "verdict": "NOT VERIFIED",
    }
    errors = result["errors"]
    try:
        files = snapshot(bundle, layout(prs, triage))
        if MANIFEST in files:
            result["root"] = sha(files[MANIFEST])
            if pin is not None and pin == result["root"]:
                result["root_check"] = "PASS"
        integrity(files)
        result["integrity"] = "PASS"
    except OSError as exc:
        errors.append(f"cannot read receipt ({type(exc).__name__})")
        return result
    except Invalid as exc:
        errors.append(str(exc))
        return result

    if triage:
        try:
            row(text(files, "adversary-row.json"))
            result["row"] = "PASS"
        except Invalid as exc:
            result["row"] = "FAIL"
            errors.append(str(exc))
        for name in ("README.md", "verify.py"):
            if name not in files:
                errors.append(f"missing archived file: {name}")

    result["replay"] = "FAIL"
    try:
        claims = read_report(text(files, "report.md"), prs, triage)
    except Invalid as exc:
        errors.append(str(exc))
        return result

    for pr, metric, name, parse in plan(prs, triage):
        said = claims[pr][metric]
        cell = {"revision": pr, "metric": metric, "path": name, "reported": said, "observed": None}
        result["cells"].append(cell)
        try:
            value = parse(pr, text(files, name))
            result["checked"] += 1
            cell["observed"] = value
            if value != said:
                errors.append(f"{'main' if pr == 'main' else '#' + pr} {metric}: "
                              f"report says {said}, evidence says {value}")
        except Invalid as exc:
            errors.append(str(exc) if name in str(exc) else f"{name}: {exc}")

    if (result["checked"] == expected and expected > 1
            and all(c["reported"] == c["observed"] for c in result["cells"])):
        result["replay"] = "PASS"
    if pin is not None and result["root_check"] != "PASS":
        errors.append("manifest differs from the caller's expected root")
    if not errors and result["replay"] == "PASS":
        result["verdict"] = "VERIFIED" if pin is not None else "CONSISTENT"
    return result


def show(result):
    print(f"PROFILE: {result['profile']}")
    print(f"INTEGRITY: {result['integrity']}")
    print(f"REPLAY: {result['replay']} ({result['checked']}/{result['expected']} cells recomputed)")
    print(f"ROW: {result['row']}")
    print(f"ROOT: {result['root'] or 'unavailable'}")
    print(f"ROOT CHECK: {result['root_check']}")
    for error in result["errors"]:
        print(f"  - {error}")
    suffix = {"VERIFIED": " (root matches the supplied root)",
              "CONSISTENT": " (root not checked, supply --root to compare)"}
    print("VERDICT:", result["verdict"] + suffix.get(result["verdict"], ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--bundle", action="append", type=Path, metavar="PATH",
                        help="receipt directory (defaults to the sealed example)")
    parser.add_argument("--root", action="append", metavar="SHA256", help="independently expected manifest hash")
    parser.add_argument("--suites", action="append", metavar="PR,PR,...",
                        help="suite summaries only, requiring main and exactly these PRs")
    parser.add_argument("--json", action="store_true", help="include a per-cell trace as JSON")
    args = parser.parse_args()
    for name in ("bundle", "root", "suites"):
        if len(getattr(args, name) or []) > 1:
            parser.error(f"supply --{name} only once")
    pin = args.root[0].lower() if args.root else None
    if pin is not None and not re.fullmatch("[0-9a-f]{64}", pin):
        parser.error("supply --root with exactly 64 hexadecimal digits")
    if args.suites and not args.bundle:
        parser.error("--suites requires --bundle")
    try:
        prs = parse_prs(args.suites[0]) if args.suites else None
    except Invalid as exc:
        parser.error(str(exc))
    bundle = args.bundle[0] if args.bundle else HERE / "bundle-protoprimer-143"
    result = check(bundle, pin, prs)
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        show(result)
    return 1 if result["verdict"] == "NOT VERIFIED" else 0


if __name__ == "__main__":
    sys.exit(main())
