# TransferLab scouting export

Build the site with the checked-in source snapshots, using the same build steps as
[Verify TransferLab](../.github/workflows/verify.yml). Then generate the local export.

~~~powershell
python scripts/scouting_export.py --output _scouting --summary _site/data/scouting-coverage.json
~~~

The report counts every player in the build. The current field counts measure how
many unique players have each observation in their current season. The counts by
season use the whole roster as the denominator for each field. Use the role and
league groups to see the applicable roster sizes. The Beta priority count ranks
by the preceding complete season and keeps the existing release criteria. The
separate current competition count includes players below the model's minutes
threshold when the same tournament supplies all four basic fields.
Identical normalized names and dates of birth are counted for identity review.
Existing IDs remain stable for favorites, profile links, and historical records.
Club membership can be confirmed by distinct recent appearances in the same
domestic league. Historical competition reconciliation uses stable IDs to
prevent a provider sample and an archive from counting the same season twice.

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
  `position_as_of`, `birth_date`, `contract`, `current_season`, `coverage_status`,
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
  Contract records preserve source publication date and precision. A club
  announcement with a year alone yields a year in the profile.

## Local 11footy research

The local importer accepts the November 10, 2026 release for England, Spain,
Germany, Italy and France. The author requires attribution to 11footy and limits
use to noncommercial purposes. The source includes 2024/25, 2025/26 and
observations from 2026/27 through the available played fixtures. The report
includes the release date and latest observed match for each sample. [Release
assets and checksums](https://github.com/fm-devlab/11footy-dataset/releases/tag/11footy-2026-11-10)

Save the six compressed databases listed in the importer's source manifest to
`.local-sources/11footy-2026-11-10/`. The importer checks the original archive
hash and release metadata. It matches exact normalized name and date of birth
and keeps only unambiguous matches in both registries.

~~~powershell
python scripts/research_11footy.py
python scripts/scouting_export.py --output _scouting --research _scouting/11footy-research.json
~~~

The supplement attaches `noncommercial_research` to the local record. The
primary tournament totals, Beta coverage and model inputs use the website
sources. The site hash in the supplement must match the build used for the
export. Tracked-shot xG and npxG come from the 11footy shot model. Their rates
use the minutes of appearances where those observations were measured.

## Refreshing data

The scheduled Pages workflow can refresh authorized sources with the repository's
existing credentials. PitchAPI counts every request against the configured
budget and rotates league-season indexes when the budget limits coverage. It
keeps the last successful timestamp if a run adds no player reports.

Wikimedia's public APIs resolve small batches against exact external IDs and
birth dates where possible. The importer waits until a supplied retry time
before making more automated requests. Individually reviewed photos in
`data/verified_commons_photos.json` carry their own license and attribution.

For the optional API-Football source, save the authorized key in the site
repository under **Settings → Secrets and variables → Actions → New repository
secret**, using the name `API_FOOTBALL_KEY`. The next scheduled build can read
that secret. Plan limits and commercial terms depend on the provider agreement.
