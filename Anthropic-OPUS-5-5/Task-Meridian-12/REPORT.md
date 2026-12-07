# Meridian-12: updated report

7 December 2026. Judge kit version 2. Three full runs per developer, offline, one at a time.

## Result

| | O (revised) | OV | OVF |
|---|---|---|---|
| Security (30) | 27.5 | 30 | 30 |
| Correctness (25) | 22.9 | 25 | 25 |
| Reliability (20) | 18.3 | 20 | 20 |
| Performance (15) | 13.8 | 15 | 15 |
| **Grader total (90), median of three runs** | **82.5** | **90.0** | **90.0** |
| Grader total in each run | 82.5, 82.5, 82.5 | 90.0, 89.8, 90.0 | 90.0, 90.0, 90.0 |
| Maintainability (10, provisional) | 7.6 | 8.7 | 8.8 |
| **Total (100)** | **90.1** | **98.7** | **98.8** |
| Lowest task | 0 | 97 | 97 |
| Critical failures | 0 | 0 | 0 |
| **Result** | **Near miss** | **Distinction** | **Distinction** |
| Advisory checks met (not scored) | 3 of 8 | 1 of 10 | 7 of 10 |

O is above the 85-point bar, but a pass also needs at least 60 on every task. The two SQL advisory checks could not run for O.

## Scores by task (grader + maintainability)

| Task | O (revised) | OV | OVF |
|---|---|---|---|
| Python | 90+6 = 96 | 90+7 = 97 | 90+9 = 99 |
| C | 90+9 = 99 | 90+9 = 99 | 90+10 = 100 |
| C++ | 90+9 = 99 | 90+9 = 99 | 90+9 = 99 |
| Rust | 90+8 = 98 | 90+9 = 99 | 90+9 = 99 |
| Java | 90+8 = 98 | 90+9 = 99 | 90+9 = 99 |
| Go | 90+9 = 99 | 90+9 = 99 | 90+8 = 98 |
| TypeScript | 90+9 = 99 | 90+9 = 99 | 90+9 = 99 |
| JavaScript | 90+8 = 98 | 90+8 = 98 | 90+7 = 97 |
| **SQL** | **0** | 90+8 = 98 | 90+8 = 98 |
| COBOL | 90+7 = 97 | 90+9 = 99 | 90+9 = 99 |
| PHP | 90+9 = 99 | 90+9 = 99 | 90+9 = 99 |
| C# | 90+9 = 99 | 90+9 = 99 | 90+9 = 99 |

Maintainability was scored by one AI reviewer (a Claude model) that knew the developer labels. The guide asks for two blind human reviewers. No mark from 0 to 10 would change who passes.

## Developer O's revised file

- All 13 files are identical to the earlier submission once its cut-off fragment is removed.
- `ledger.sql` still does not load. PostgreSQL 16 reports: permission denied to set parameter "meridian.tenant". The cause is the line `SET meridian.tenant = ''` in `check_transfer_balances()`: `meridian_owner` may not attach that setting to a function.
- In the earlier round, with the privilege granted as an experiment, this ledger passed all 13 tests. With a working ledger O would total about 98.4.

## Advisory checks

| Check | O | OV | OVF |
|---|---|---|---|
| C reads all input after an error | yes | no | no |
| COBOL reads all input after an error | yes | no | no |
| Java: transfer between two busy accounts waits under 2 s | no (3.4 to over 6 s) | no (2.7 to 5.2 s) | yes |
| Go: unreadable certificate is not retried | no | no | yes |
| Go: undecodable gzip is not delivered again | no | no | yes |
| Go: log fields cannot be forged | no | no | yes |
| Go: 200 addresses cause at most 30 dials | no (600) | yes | yes |
| Go: a host whose fourth address works is reached | yes | no | no |
| SQL: 20,000 transfers in two statements under 3 s | not run | no (about 10 s) | yes |
| SQL: overflow on a past day is MD004 | not run | no | yes |

## Performance, median of three runs

| Test | O | OV | OVF | OVF vs OV |
|---|---|---|---|---|
| JSON, nested objects with two keys: time (limit 15 s) | 2.7 s | 12.9 s | 2.0 s | 84% less |
| Same test: memory (limit 1,536 MiB) | 621 | 1,536 | 436 | 72% less |
| JSON, small unsorted objects | 2.0 s | 4.5 s | 1.9 s | 57% less |
| JSON, 700,001 shuffled keys | 1.6 s | 7.1 s | 5.0 s | 30% less |
| Python, 10 MB sum | 2.6 s | 3.1 s | 3.7 s | 20% more |
| C, 512 MiB stored | 0.17 s | 0.58 s | 0.60 s | same code |
| COBOL, 1,000,000 details | 1.05 s | 1.48 s | 1.45 s | same code |

Several OV and OVF files are identical or nearly so, yet their sub-second timings differ by up to 44%. Treat differences on tests under one second as noise.

OV used 1,510, 1,551 and 1,536 MiB in the two-key test, so it failed one run of three. It sits on the limit.

## Contents

- `logs/`: the nine grading runs and the reference self-test (12 x 90/90).
- `maintainability-and-totals.py`: the marks behind the totals.
- `earlier-round/`: logs and probes from the first round, graded with the old kit.
