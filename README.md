# Glass Receipt

**Check a test report against its evidence, offline.** A reviewer picks the runs that
must be present. The verifier compares the reported counts with the captured summaries
and can compare the entire receipt with a manifest hash the reviewer already has.

A report can describe a failing test accurately. A receipt with missing tests can carry
a perfectly matching manifest. Glass Receipt distinguishes those cases.

## Check a real report

Use Python 3.8+ and a trusted checkout. No packages or network access are needed.

```sh
python verify.py --bundle bundle-protoprimer-143 --root 209eab8facfd85798cd08f557224e48a55bf3ba76982f814568b1c0a49658be2
```

```text
PROFILE: protoprimer-143
INTEGRITY: PASS
REPLAY: PASS (53/53 cells recomputed)
ROW: PASS
ROOT: 209eab8facfd85798cd08f557224e48a55bf3ba76982f814568b1c0a49658be2
ROOT CHECK: PASS
VERDICT: VERIFIED (root matches the supplied root)
```

The [report](bundle-protoprimer-143/report.md) compares 13 proposed fixes for
[protoprimer #143](https://github.com/uvsmtid/protoprimer/issues/143).
For each PR, the verifier checks suite counts, working tree status after `./prime`,
the referee score and whether the PR's own tests caught planted breaks.
One more comparison covers the original `main` suite.

Add `--json` to see each measurement alongside its evidence path. For instance, PR #147
has **1,474 passes and two failures**. A report claiming 1,476 passes fails replay
even after someone rebuilds the manifest.

## Make a smaller receipt

This synthetic example contains two PRs and a baseline. PR #102 has one failing test.
The reviewer requires both PRs with `--suites 101,102`. The baseline is always required.

```sh
python -I make_bundle.py examples/suites.tsv example-receipt
python -I verify.py --bundle example-receipt --suites 101,102 --root 7fd1040167870a03a4c68836209d6db7aac15039b0189a04f79dbbb2f6a51559
```

Expect `3/3`, `ROW: N/A` and `VERDICT: VERIFIED`. The builder refuses to replace
an existing directory. Pick a fresh output name for a second run.
[Use your own summaries](README-bundle.md) or inspect [the three input lines](examples/suites.tsv).

## Read the verdict

| Verdict | Exit | Meaning |
| --- | --- | --- |
| `VERIFIED` | 0 | All required checks passed and the supplied manifest hash matched. |
| `CONSISTENT` | 0 | All internal checks passed. No expected hash was supplied. |
| `NOT VERIFIED` | 1 | A required check failed, input was unreadable or the supplied hash differed. |
| Usage error | 2 | Fix the arguments and run again. |

For a release decision, obtain the expected root from an independent, trusted record
and pass it with `--root`. A hash copied from the same delivery only demonstrates
agreement with that delivery. The example roots here are reproducibility checks.
The verifier cannot authenticate an author, witness a run or establish whether a log
was fabricated. It never runs the tests described in the receipt.

**Use the current [verifier](verify.py) outside the receipt.** The sealed historical
copy inside the example [ignores CLI flags](https://github.com/NexumCorpus/glass-receipt/pull/1).
From inside that directory, run `python -I ../verify.py --bundle .` with the original
`--root` above. With no arguments the current verifier selects the sealed example and
reports consistency. It no longer scans neighboring folders.

## Try to fool it

```sh
python -I selftest.py
python -B -m unittest -v
```

The self-test edits temporary copies. A changed count fails replay. Changed prose passes
replay but differs from the original root. Removing every evidence file fails replay
even with a **matching new root**. The tests also remove all 53 required inputs one at a
time and check malformed records, incorrect PR attribution and incomplete reports.

## What the original trial taught us

The report recommended #148. The maintainer merged a later PR, #159, that kept
`bash` when installed. Our first referee penalized that behavior. The report records
the correction. A replayable score can still reflect a poor criterion.

[Trial 1](TRIAL-1.md), [trial 2](TRIAL-2.md) and [trial 3](TRIAL-3.md) preserve the original
blind reviews, including a contamination risk in trial 2. They describe the historical verifier.
No trial established general accuracy or independent adoption.

A [Nexum Corpus](https://github.com/NexumCorpus) project. [MIT license](LICENSE).
