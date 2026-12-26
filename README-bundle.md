# Receipt formats

The **reviewer** chooses a profile and records the expected revisions before checking.
Keep that decision and the expected root separate from the delivered directory. Use
a trusted copy of `verify.py` with a stationary local directory. Nothing inside the
receipt is executed.

## Suite summaries

Start with [examples/suites.tsv](examples/suites.tsv). Each UTF-8 line holds four
tab-separated fields, without a header.

| Field | Example | Rule |
| --- | --- | --- |
| Revision | `102` | `main` once, plus 1–100 unique positive PR numbers of up to 9 digits each |
| Test command exit | `1` | `0` for no failures, `1` for at least one failure |
| Elapsed time | `5s` | Whole seconds with an `s` suffix |
| Summary | `1 failed, 12 passed in 4.05s` | A single pytest-style summary with at least one passed or failed test |

The summary requires a pass count, including `0 passed` when all tests fail.
A positive failure count may precede it and a positive skip count may follow it.
The duration can include a parenthesized clock, as in `12 passed in 62.01s (0:01:02)`.
Unsupported summaries, duplicate revisions and exit/count disagreements stop the build.

```sh
python -I make_bundle.py examples/suites.tsv example-receipt
python -I verify.py --bundle example-receipt --suites 101,102 --json
```

The builder creates a new directory under an existing parent. It writes one normalized
UTF-8/LF line to each `evidence/ci-<revision>/summary.tsv`, a Markdown table to
`report.md` and the manifest last. The table starts with `main`, followed by PRs in
numeric order. Reordering the input lines or switching CRLF and LF gives the same
root. The builder never deletes or replaces output. If a write is interrupted, inspect
that directory and choose a new output path.

The example's JSON shows `CONSISTENT` because no root was supplied. To compare with
the expected example, run

```sh
python -I verify.py --bundle example-receipt --suites 101,102 --root 7fd1040167870a03a4c68836209d6db7aac15039b0189a04f79dbbb2f6a51559 --json
```

Inspect `cells` for a trace such as

```json
{
  "revision": "102",
  "metric": "suite",
  "path": "evidence/ci-102/summary.tsv",
  "reported": "12 passed, 1 failed",
  "observed": "12 passed, 1 failed"
}
```

Here one cell compares both counts for a revision. Elapsed times and skip counts
are outside the reported comparison. A receipt with only #101 fails when the reviewer
asks for #101 and #102. Changing the requested list changes the claim under review.
The producer's printed PR list and root are useful for handoff. They cannot tell the
reviewer which runs ought to exist.

## Sealed protoprimer example

Omitting `--suites` selects a fixed contract for PRs #144–#156. The ranking table in
`report.md` must contain exactly those PRs, with one baseline statement.
The verifier requires each suite summary plus three other files per PR.

| File under `evidence/pr-<PR>/` | Comparison |
| --- | --- |
| `git_status_after_prime.txt` | Empty for a clean tree, status records for a dirty tree |
| `referee_proto.log` | Worktree attribution and 17 distinct named outcomes reconciled with the final summary |
| `mutation.tsv` | One clean control, MASK and M1–M4, including explicit M1 exemptions |

The historical `adversary-row.json` is a separate observation. The verifier checks
field types and agreement between the recorded exit code and flag. It cannot decide
whether the underlying tool made the right call. The archived README and verifier
are required as data. The modern builder creates suite summaries only.

The replay excludes ranking preferences, prose, the Diff column and descriptive
notes on test quality. A root comparison covers those bytes without interpreting them.

## File and trust boundaries

- Each line of `MANIFEST.sha256` holds a lowercase SHA-256 digest, two spaces and a
  relative path with forward slashes. List every file except the manifest itself once.
  The root is the SHA-256 of the manifest's exact bytes, including line endings.
- The verifier reads only names fixed by the profile. It rejects unexpected paths,
  symbolic links, Windows reparse points and special files. Each file is limited to
  1 MiB and the total to 16 MiB. The builder accepts up to 1 MiB of TSV input.
- The verifier compares a single in-memory copy of each file. Use a stable local
  directory under your control. Concurrent filesystem changes, alternate streams and
  filesystem metadata are outside this format.
- A check can only assess evidence present in the receipt against the scope you chose.
  Keep independent records of the test invocation and source revision, and rerun the
  work when the decision depends on the truth of the logs.
