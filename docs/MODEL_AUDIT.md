# TransferLab model audit

On the 8 December 2026 candidate build, the browser model returned a
supported index and valuation for 6,464 of 10,557 players. Of these
indices, 5,984 were provisional. The median index adjustment from
competition, peer ranking and evidence confidence was −4 points.

## Eligibility by role

| Role | Profiles | Supported indices before | Supported indices after | Provisional after |
| --- | ---: | ---: | ---: | ---: |
| Centre-back | 1,936 | 0 | 653 | 507 |
| Goalkeeper | 819 | 0 | 21 | 21 |
| All roles | 10,557 | 6,464 | 7,138 | 6,512 |

The old shared threshold required 15 points of attacking evidence from
centre-backs. Their attacking categories totalled 10 points. The candidate
uses at least 180 measured minutes of defensive events for that role.

Goalkeeper clean sheets were present in competition rows and were omitted
from the index inputs. The candidate uses clean sheets per 90 over their
own measured minutes. The minimum is 450 minutes. Every resulting
goalkeeper index remains provisional because clean sheets are a
team-dependent outcome and the model still lacks consistently measured
shot-stopping evidence.

## Valuation inputs and comparison

The published calculation combines index, playing time, role, age,
competition, club tier and contract evidence. The runtime audit groups
coverage and observed results by each of those inputs. Age, club and league
group averages reflect different player populations.

The scouting coverage report counts saved valuations with a recorded index
from 0 to 100 and those with evidence dated within 45 days before or on the
forecast date. It reports both counts for the fixed priority cohort and the
full catalog. These counts describe archived forecasts and their recorded
inputs. The runtime audit measures the model on a new build.
The capture takes the latest date among the competition observations that
contribute to its current minutes total. A smaller duplicate observation cannot
advance that date. The last match date takes precedence over snapshot dates.
Capture accepts a calendar date only if it is on or before the forecast date.
Missing, invalid and future evidence dates remain blank in the coverage export
and are omitted from new archive entries.
The capture summary reports index and valuation availability, including profiles
with an index and no valuation. `fixed_priority` repeats the same measures and
missing reasons for the fixed cohort. It is empty when the complete cohort is
unavailable in the capture.

The archival market prior affected 772 valuations on the pre-fix audit.
Its median weight was 74.5%. The median absolute shift from the unblended
amount was €8.407m, with a shift of at least €10m for 321 profiles.
Future forecast snapshots record role, league and age so that error and
bias can be grouped using the player's state at the forecast date.

## Historical checks

The prospective Winter 2027 protocol starts with buyers in the Premier
League. The official registration window runs from 1 January to 1 February
2027 at 23:00 GMT. Its source is the [Premier League calendar](https://www.premierleague.com/en/about/faq/off-the-pitch).
The scope is frozen before the window opens. Other associations require their
own pre-registered window. The first run evaluates the current TransferLab
model. Any model tuned on winter outcomes must be tested in a later window.

The production capture keeps each distinct snapshot in the existing forecast
archive. The exact model commit, workflow run and attempt, generation time,
built HTML and data-file hashes identify its inputs. Data are known to the
capture by generation time. Source observation dates stay separate. The
existing Pages job uploads the canonical snapshot in its refresh artifact.
Independent verification reads the GitHub server timestamp, verifies the
artifact digest and compares the exact archived snapshot bytes. A capture
with missing or expired publication proof is ineligible.

Enter each announced transaction in `winter_2027_observations` in the existing
verified transfer manifest. Keep disputed, loan and undisclosed deals in the
ledger for the coverage funnel. Record canonical player and club IDs, buyer
league and association, registration and official evidence of the first
public disclosure. Record earlier official completion separately where it
precedes disclosure. Provide the guaranteed amount and original currency
from the primary fee source. Use the last available ECB daily reference rate
before the cutoff for non-EUR fees and archive its source. Registration and
completion are distinct observations.

`python scripts/forecast_backtest.py --verify-publications` checks GitHub
artifacts with existing repo access. GitHub requires an authenticated token
with Actions read access to retrieve artifact bytes. The script accepts a
credential from its environment. The report includes evidence exclusions,
median log and absolute log error, EUR MAE and paired market comparisons.
It reports a buyer-club bootstrap interval when there are at least 20 pairs
across at least five clubs. Under 20 qualifying deals the results are
preliminary. With zero eligible deals no accuracy statistic is published.

Historical comparisons use the earlier of the deal and its first verified
public announcement as the cutoff. Scoring requires a permanent transfer
with a club-disclosed guaranteed amount or audited fixed consideration.
For paired comparisons, the archived market quote must predate the
TransferLab forecast. Both predictions are scored against the same fee.
The archived market observation can be up to 180 days old.

The checked sample contains four club-documented transfers from 2021–2023.
Each has a dated market observation for the selling club. The market
baseline had an MAE of €11.88m and median absolute percentage error of
21.32%. The TransferLab forecast archive started in November 2026.
There were zero eligible TransferLab predictions or paired comparisons in
this sample. The four cases are a check of the evaluation method. A
chronologically held-out sample of verified transfers is required to
measure the model's pricing accuracy or compare new coefficients.

Run the browser audit against the site build and the historical check
against the frozen Transfermarkt valuation archive for research.

~~~powershell
python scripts/audit_model_runtime.py --site _site/index.html --output model-audit.json
python scripts/historical_fee_benchmark.py --market-archive player_valuations.csv.gz --output transfer-backtest.json
~~~

[Official fee sources and deal dates](../data/historical_fee_sample.json) ·
[Dated market archive](https://github.com/dcaribou/transfermarkt-datasets)
