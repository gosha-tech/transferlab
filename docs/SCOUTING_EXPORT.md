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

## Refreshing data

The scheduled Pages workflow can refresh authorized sources with the repository's
existing credentials. PitchAPI counts every request against the configured
budget and rotates league-season indexes when the budget limits coverage. It
keeps the last successful timestamp if a run adds no player reports.

For the optional API-Football source, save the authorized key in the site
repository under **Settings → Secrets and variables → Actions → New repository
secret**, using the name `API_FOOTBALL_KEY`. The next scheduled build can read
that secret. Plan limits and commercial terms depend on the provider agreement.
