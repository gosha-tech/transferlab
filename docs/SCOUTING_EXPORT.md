# TransferLab scouting export

Build the site with the checked-in source snapshots, using the same build steps as
[Verify TransferLab](../.github/workflows/verify.yml). Then generate the local export.

~~~powershell
python scripts/scouting_export.py --output _scouting --summary _site/data/scouting-coverage.json
~~~

The report counts every player in the build. The current field counts measure how
many unique players have each observation in their current season. The counts by
season use the whole roster as the denominator for each field. Use the role and
league groups to see the applicable roster sizes. The Beta priority count uses
the [fixed player IDs](../data/priority_cohort.json) selected on 8 December 2026
by observed minutes in the preceding completed season across all leagues.
Ties used the permanent TransferLab ID. Every refresh measures the same cohort.
The current competition count also includes players below the model's minutes
threshold when the same tournament supplies all four basic fields.
Identical normalized names and dates of birth are counted for identity review.
Existing IDs remain stable for favorites, profile links, and historical records.
Club membership can be confirmed by distinct recent appearances in the same
domestic league. Historical competition reconciliation uses stable IDs to
prevent a provider sample and an archive from counting the same season twice.
The profile census counts dated club and role evidence from the latest 45 days
separately from older sourced observations. The role may describe a broad
position from a club roster or the most common position in recent matches.

Confirmed namesake links are excluded from match aggregation and the club
checks used for contract matching. The raw observations remain available for
review. Shared names and multiple provider IDs alone are insufficient to
remove a link. The verified exclusions currently cover:

- Liam Henderson of Falkirk and the midfielder who played for Empoli and
  Sampdoria. [Falkirk squad](https://falkirkfc.co.uk/squad/) ·
  [Sampdoria profile](https://www.sampdoria.it/player/202627-liam-henderson/)
- Luis Díaz of Bayern and the Costa Rican winger registered by New England.
  [Bayern profile](https://fcbayern.com/en/teams/first-team/luis-diaz) ·
  [New England announcement](https://www.revolutionsoccer.net/news/revolution-sign-costa-rican-winger-luis-diaz-on-free-transfer)
- Luis Suárez of Inter Miami and the Colombian forward registered by Sporting.
  [Inter Miami profile](https://www.intermiamicf.com/players/luis-suarez/) ·
  [Sporting profile](https://backoffice.sporting.pt/pt/futebol/equipa-principal/plantel/luis-javier-suarez-charris)
- João Pedro of Chelsea and namesakes in other clubs.
  [Chelsea biography](https://www.chelseafc.com/en/news/article/everything-you-need-to-know-about-joao-pedro) ·
  [Charlotte announcement](https://www.charlottefootballclub.com/news/charlotte-fc-transfers-joao-pedro-to-radomiak-radom) ·
  [Atlético de San Luis profile](https://www.atleticodesanluis.mx/jugadores/detalle/433) ·
  [Al Wasl announcement](https://www.alwaslsc.ae/en-gb/news-details/AlWasl-Signs-Forward-Joao-Pedro) ·
  [J.League profile](https://www.jleague.jp/en/player/1650730/) ·
  [Liga Portugal registration](https://www.ligaportugal.pt/news/28214/inscricoes-oficiais-liga-portugal-betclic-%28atualizacao-28-de-agosto%29) ·
  [Grêmio profile](https://gremio.net/futebol/perfil/603)

`two_season_evidence` reports the catalog and fixed priority cohort separately.
For each player it uses the current and preceding season keys for their league
calendar. Each season needs a dated observation from a recognized source with
positive minutes and appearances and recorded goals and assists in one
competition row. The preceding season may use archival observations. The
report also counts the intersection with current club evidence dated within
45 days of the build. These are coverage counts for observations, which can
include partial seasons.
When the source reports match coverage for individual basic metrics, aligned
basics require minutes, goals and assists to cover every counted appearance.
The exported row preserves partial observations and their match counts in
`basic_metric_match_coverage` when available.
The report separately counts recent current rows with explicit match coverage
for all basic metrics. The combined count also requires dated basic observations
from the preceding season and recent current club evidence.
The report also counts explicit match coverage in the preceding season and
the profiles that meet this requirement in both seasons, with fresh current
statistics and recent current club evidence.
The priority league breakdown applies the same checks to players grouped by
their current profile league and uses the fixed cohort for its priority counts.
The domestic intersection requires fresh basic statistics in that league,
dated basic statistics in the same league in the preceding season, and recent
evidence of the current club.
For the current domestic season, the report counts players with fresh dated
basics, dated basics outside the freshness check, and no qualifying dated basics.
Dated coverage excludes snapshots dated after the build, even when the latest
recorded match predates the build.
`previous_dated_complete_totals` requires one dated competition row marked
complete by its provider through the snapshot date. The corresponding combined
count also requires fresh current statistics and recent current club evidence.
The report also counts players whose current basic statistics meet the source's
freshness window. The same recent competition row must supply all four basic
fields. The combined count also requires dated basic statistics in the preceding
season and recent evidence of the current club.

`profile_fields` counts coverage across the catalog. `priority_profile_fields`
uses the same definitions for the fixed cohort, including sourced positions,
contract terms, licensed photos, independent market values and dated archival
observations. Its denominator is the fixed cohort size in `two_season_evidence`.
The contract census separates recorded current terms from terms backed by a
dated current source. It also counts source observations dated within 45 days
of the build. This window measures the age of the evidence, independently of
the announced expiry date or the precision of the term.

CI publishes the aggregate report as the **scouting-coverage** artifact. Local
records are for research on the worker machine. Check each provider's terms and
photo attribution before reusing figures or images in a release. A licensed
Commons portrait leaves the current club and game action to visual verification.

## Schema version 1

- `_scouting/index.json` lists the `schema_version`, `dataset_id`, build date
  `as_of`, player count, metric definitions and the count and SHA-256 for each
  shard. The manifest is replaced after the shards are written.
- `_scouting/<dataset_id>/<prefix>.json` maps stable TransferLab player IDs to
  records. `prefix` is the first two characters of the SHA-256 of the UTF-8 ID.
- A player record contains `player_id`, `name`, `club`, `position`, `role`,
  `position_as_of`, `position_source`, `position_verified`, `birth_date`,
  `birth_source`, `registration_evidence`, `contract`, `current_season`, `coverage_status`,
  `seasons`, `model_valuation`, `independent_market_value`,
  `archival_market_observation` and `photo`.
- A season key uses the provider's European season or calendar year, for example
  `2026/27` or `2026`. Each row has an ID and name for the competition, source
  and dates, a freshness assessment, and `values` for observed metrics. The
  `season_total_complete` flag refers to the provider's totals through its
  snapshot date. A lower bound on starts uses the separate `starts_lower_bound`.
- Advanced observations also carry their own provider, timestamp and measured
  minutes. `per90` uses those minutes and remains `null` when they cannot be
  determined. Compare like provider definitions, including the difference between
  PL-catalogue chances created and PitchAPI key passes. A missing key means the
  provider observation is unavailable. A numeric zero is a recorded value.
- `model_valuation` is the latest dated model observation for the player at the
  time of the build, with the version, recorded club and revision when available.
  `independent_market_value` uses the same identity-confirmed, rights-reviewed
  input as Hidden Gems. `archival_market_observation` stores the latest dated
  historical point available in the site, separately from current market inputs.
  `null` means the comparison input is unavailable. Each
  licensed portrait includes the author when available, file page and license.
  Reviewed portraits include the date and the setting where they were taken.
  Registration evidence records confirmed loans, returns and transfers. Contracts
  preserve source publication date and the precision of the announced term.

## Local 11footy research

The November 10, 2026 release covers the top and second tiers of England,
Spain, Germany, Italy and France, plus the four UEFA club tournaments in the
importer's manifest. The author requires attribution to 11footy and limits use
to noncommercial purposes. The report records the release and latest observed
match for the 2024/25, 2025/26 and 2026/27 samples. [Release assets and checksums](https://github.com/fm-devlab/11footy-dataset/releases/tag/11footy-2026-11-10)

Save the registry and selected competition archives from the manifest to
`.local-sources/11footy-2026-11-10/`. The importer checks the original archive
hashes and release metadata, then matches normalized name and date of birth
one-to-one in both registries. The five top-tier archives remain the default.

~~~powershell
python scripts/research_11footy.py
python scripts/scouting_export.py --output _scouting --research _scouting/11footy-research.json
~~~

The supplement attaches `noncommercial_research` to the local record. The
primary tournament totals, Beta coverage and model inputs use the website
sources. The site hash in the supplement must match the build used for the
export. Tracked-shot xG and npxG come from the 11footy shot model. Their rates
use the minutes of appearances where those observations were measured.

## Statistical Twins

The player profile compares domestic league observations over a selected
season. It requires 450 measured minutes for each player and a shared
source, role and set of at least six metrics. Individual metric rates
require at least 180 minutes of their own observations. The nearest
profiles use the root mean square of percentile differences, scaled from
0 to 10. The display shows the source, comparison population, rates and
percentiles. The league and estimated budget filters narrow the candidate
list while keeping the comparison scale fixed.

The transfer mode uses the selected player's current verified club and role.
It shows how many players at that club meet the observation threshold,
then lists profiles at other verified clubs within the selected TransferLab
value limit. The comparison describes statistical fit and a model budget.

The market comparison in Hidden Gems uses fresh rights-reviewed prices,
verified club evidence and at least 450 minutes. Its position, league,
age and direction filters apply to the same comparison population.
Each row includes both values, the difference in euros and percentage
of the market value, and the source dates.

## Refreshing data

The Pages workflow is set for 04:00 UTC daily (07:00 Moscow time) on GitHub's
default branch. PR #13 has a separate explicit preview and staging workflow.
The preview records before-and-after coverage and runs the browser checks.
Its staging step can save the validated PitchAPI cache to the PR branch.

The fixed cohort initially had 621 of 1,000 profiles with the basic current
statistics. After the match and minutes audit tightened those checks, the
same saved source snapshot yielded 580 of 1,000. The candidate retained all
10,557 IDs and found no games-and-minutes contradictions across its 39,085
sourced competition rows. These counts describe the staged data validation.

The daily build refreshes the authorized providers, reconciles club evidence
and recalculates the index, monetary model and Hidden Gems. Each provider has
a request budget or a bounded refresh. An invalid provider response restores
its last valid snapshot. Registry membership, match totals and the browser
checks must pass before GitHub saves updates. Dated forecast and scouting
archives retain the previous entries. The `transferlab-data-refresh` artifact
contains the coverage, model and source health reports.

PitchAPI covers the two recent seasons on the checked free credentials.
Sportmonks and Soccer Data have separately gated access checks using
`SPORTMONKS_API_TOKEN` and `SOCCER_DATA_API_KEY`. Review their terms before
incorporating any results into the published database.

Wikimedia's public APIs resolve small batches against exact external IDs and
birth dates where possible. The importer waits until a supplied retry time
before making more automated requests. Individually reviewed photos in
`data/verified_commons_photos.json` carry their own license and attribution.

## American Soccer Analysis

`data/asa_mls.json` contains MLS observations from American Soccer Analysis,
matched by name and date of birth and aggregated across played fixtures in
calendar years 2024, 2025 and 2026. The adapted snapshot uses CC BY-SA 4.0.
Assists are ASA primary assists. For overlapping MLS totals, the build
keeps one observation per player and season. Additional indicators keep
their own provider and measured minutes. Confirmed starts from a partial
sample remain a lower bound. [American Soccer Analysis API](https://app.americansocceranalysis.com/api/v1/__docs__/) · [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)

## API-Football historical research

The 2 December 2026 access check confirmed that the active Free subscription has
100 requests per day. Premier League players were available for 2024/25. The
provider denied 2025/26 and 2026/27 and advertised seasons starting in 2022–2024.
The subsequent six-league import confirmed a maximum of three player pages
per competition. It matched 150 players to existing IDs and recorded 167
player–competition–club observations. The coverage baseline and supplement are
reported by season and metric. Current and archival site rows keep their sources.

The same-repository PR workflow uses the existing `API_FOOTBALL_KEY` secret
for explicit, quota-limited checks or import commits on PR #13. It counts
attempted calls, stops on provider restrictions and leaves at least 6.5 seconds
between requests. The public report contains aggregate counts. The matched
records are transferred to the local worker as an age-encrypted artifact.
The recipient file is public. The corresponding decryption key is local.

~~~powershell
python scripts/scouting_export.py --output _scouting --api-research .local-sources/api-football-issue22-2024-25/research.json
~~~

The optional `api_football_research` field provides season-level club stints
with distinct competition IDs and provider position labels. The full registry
fingerprint or each included player's identity fingerprint must match. A rate
uses the same club stint's reported minutes. The supplement stays out of the
site and its public coverage totals. The Pages workflow reads this API only
when `API_FOOTBALL_PUBLIC_REFRESH` is enabled for a rights-reviewed
integration. [API-Football terms](https://www.api-football.com/terms)

Hidden Gems uses dated current-season tournament observations within 45 days
to qualify a 450-minute sample. It counts a competition once and requires a
verified current club and a rights-reviewed market value for a price comparison.
