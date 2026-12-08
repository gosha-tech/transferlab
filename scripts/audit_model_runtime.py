#!/usr/bin/env python3
"""Measure index and valuation behavior across every profile in a built site."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median


HOOK = 'window.transferLabForecastExport=function'
AUDIT = """
window.transferLabModelAudit = () => players.map(p => {
  const model = pricedPlayer(p), index = model.index;
  const evidence = ROOT.gemsCurrentStatEvidence?.[String(p.id)];
  const supported = !index.proxy && Number.isFinite(index.score);
  return {
    id: String(p.id), role: index.role, league: p.league,
    age: derivedAge(p), club_tier: clubLevel(p),
    contract: p.contractUntilCurrent ? 'dated_current' :
      p.contractThroughYear ? 'current_year_only' :
      p.contractUntilArchive ? 'archive_only' : 'missing',
    index: supported ? index.score : null,
    raw_index: supported ? index.rawScore : null,
    league_factor: index.leagueAdjustment?.factor ?? null,
    weighted_minutes: index.rolling?.weightedMinutes ?? null,
    current_minutes: evidence?.minutes ?? null,
    exact_index: supported ? index.exact : false,
    estimate: supported ? model.estimate : null,
    unblended: supported ? model.rawEstimate : null,
    prior_weight: model.marketPriorWeight ?? 0,
    prior_date: model.marketPriorAsOf ?? null,
    portability: Boolean(model.carriedElitePerformance)
  };
});
"""


def observed_rows(site, browser_path):
    from playwright.sync_api import sync_playwright

    html = site.read_text(encoding='utf-8')
    if html.count(HOOK) != 1:
        raise ValueError('Unexpected valuation export in the built site')
    audited = html.replace(HOOK, AUDIT + HOOK, 1)
    origin = 'https://transferlab-model-audit.invalid/'
    allowed = {'assets/site.js', 'assets/hidden_gems.js', 'assets/account.js',
               'assets/feedback.js', 'assets/site.css', 'assets/hidden_gems.css',
               'assets/account.css', 'assets/feedback.css'}
    with sync_playwright() as driver:
        launch = {'headless':True, 'args':['--disable-dev-shm-usage']}
        if browser_path:
            launch['executable_path'] = str(browser_path)
        browser = driver.chromium.launch(**launch)
        try:
            page = browser.new_page(timezone_id='UTC', service_workers='block')

            def route_request(route):
                url = route.request.url
                if url == origin:
                    return route.fulfill(status=200, content_type='text/html; charset=utf-8', body=audited)
                if url.startswith(origin) and url[len(origin):] in allowed:
                    asset = site.parent / url[len(origin):]
                    if asset.is_file():
                        return route.fulfill(path=asset)
                return route.abort()

            page.route('**/*', route_request)
            page.goto(origin, wait_until='domcontentloaded', timeout=60_000)
            page.wait_for_function('typeof window.transferLabModelAudit === "function"', timeout=20_000)
            return page.evaluate("""() => ({
                built_at: JSON.parse(document.getElementById('embeddedData').textContent).siteBuiltAtUTC,
                rows: window.transferLabModelAudit()
            })""")
        finally:
            browser.close()


def measured(values):
    values = list(v for v in values if v is not None)
    return round(median(values), 3) if values else None


def totals(rows):
    supported = [r for r in rows if r['index'] is not None]
    priced = [r for r in supported if r['estimate'] is not None]
    anchored = [r for r in priced if r['prior_weight'] > 0 and r['unblended'] is not None]
    changes = [r['estimate'] - min(260,max(.4,r['unblended'])) for r in anchored]
    return {
        'profiles':len(rows), 'with_index':len(supported), 'with_valuation':len(priced),
        'provisional_index':sum(not r['exact_index'] for r in supported),
        'median_index':measured(r['index'] for r in supported),
        'median_index_delta_after_adjustments':measured(
            r['index']-r['raw_index'] for r in supported if r['raw_index'] is not None),
        'median_estimate_eur_m':measured(r['estimate'] for r in priced),
        'without_current_minutes_in_evidence_feed':sum(not r['current_minutes'] for r in supported),
        'median_effective_league_factor':measured(r['league_factor'] for r in supported),
        'with_archival_market_prior':len(anchored),
        'median_market_prior_weight':measured(r['prior_weight'] for r in anchored),
        'median_absolute_valuation_change_due_to_prior_eur_m':measured(map(abs,changes)),
        'prior_changes_valuation_by_10m_or_more':sum(abs(v)>=10 for v in changes),
        'valuation_cap_hits':sum(r['estimate']>=260 for r in priced),
        'portable_top_league_evidence':sum(r['portability'] for r in priced),
    }


def by(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return {str(name):totals(group) for name,group in groups.items()}


def age_group(row):
    age = row['age']
    if age is None:
        return 'unknown'
    return '20 or younger' if age<=20 else '21–23' if age<=23 else '24–28' if age<=28 else '29–32' if age<=32 else '33+'


def minutes_group(row):
    minutes = row['weighted_minutes'] or 0
    return 'under 450' if minutes<450 else '450–899' if minutes<900 else '900–1799' if minutes<1800 else '1800+'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', type=Path, default=Path('_site/index.html'))
    parser.add_argument('--browser', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    data = observed_rows(args.site, args.browser)
    rows = data['rows']
    if len(rows)!=10557 or len({r['id'] for r in rows})!=len(rows):
        raise ValueError('The valuation audit did not cover the complete registry')
    report = {'schema_version':1, 'build_as_of':data['built_at'], 'overall':totals(rows),
              'by_role':by(rows, lambda p:p['role'] or 'unknown'),
              'by_league':by(rows, lambda p:p['league'] or 'unknown'),
              'by_contract':by(rows, lambda p:p['contract']),
              'by_club_tier':by(rows, lambda p:p['club_tier'] or 'unknown'),
              'by_age':by(rows, age_group), 'by_minutes':by(rows, minutes_group),
              'market_prior_dates':dict(Counter(r['prior_date'] for r in rows if r['prior_weight']>0)),
              'method':'Observed behavior of the existing browser model. Group differences do not measure predictive accuracy.'}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report['overall'], ensure_ascii=False))


if __name__ == '__main__':
    main()
