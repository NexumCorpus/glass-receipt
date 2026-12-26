"""Make a suites-only receipt from a UTF-8 TSV. See README-bundle.md."""
import argparse
import sys
from pathlib import Path

# Also support python -I. Only the builder needs this trusted sibling.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify


def prepare(source):
    with source.open("rb") as f:
        data = f.read(verify.MAX_FILE + 1)
    verify.require(len(data) <= verify.MAX_FILE, "input exceeds 1 MiB")
    records = {}
    for i, line in enumerate(data.decode("utf-8").splitlines(), 1):
        rev = line.partition("\t")[0]
        verify.require(rev not in records, f"duplicate revision on line {i}")
        verify.require(len(records) <= verify.MAX_PRS, "too many revisions")
        try:
            counts = verify.suite_counts(rev, line)
        except verify.Invalid as exc:
            raise verify.Invalid(f"line {i}: {exc}") from None
        records[rev] = (line, counts)
    verify.require("main" in records, "missing main")
    prs = verify.parse_prs(",".join(rev for rev in records if rev != "main"))
    verify.require(set(records) == {"main", *prs}, "expected a single PR number per row")

    files = {}
    report = ["# Suite results", "", verify.SUITE_HEADER, "|---|---|---|"]
    for rev in ("main", *prs):
        line, (passed, failed) = records[rev]
        report.append(f"| {rev} | {passed} | {failed} |")
        files[f"evidence/ci-{rev}/summary.tsv"] = (line + "\n").encode("utf-8")
    files["report.md"] = ("\n".join(report) + "\n").encode("utf-8")
    files[verify.MANIFEST] = "".join(
        f"{verify.sha(files[path])}  {path}\n" for path in sorted(files)
    ).encode("utf-8")
    return files, prs


def build(source, out):
    files, prs = prepare(source)
    out.mkdir()  # Exclusive. Never replace an existing directory or file.
    for name, data in files.items():  # The manifest is always written last.
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as f:
            f.write(data)
    print("PROFILE: suites")
    print("PRS:", ",".join(prs))
    print("ROOT:", verify.sha(files[verify.MANIFEST]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("input", type=Path, help="one TSV summary per revision, including main")
    parser.add_argument("output", type=Path, help="new receipt directory under an existing parent")
    args = parser.parse_args()
    try:
        build(args.input, args.output)
    except FileExistsError:
        parser.error("output already exists, choose a new directory")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
