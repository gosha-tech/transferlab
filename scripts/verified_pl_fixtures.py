"""Reconcile Premier League match additions by fixture, not export calendar day."""
from collections import defaultdict
from math import isfinite
from sync_pl import export_time
from sync_pitchapi import team_norm


LIVERPOOL_LEEDS = '148'
REPORT = 'https://www.liverpoolfc.com/matches/mens-team/liverpool-v-leeds-united-english-premier-league-20261212'
# Liverpool's report confirms these eight starters completed the 0–0 match.
LIVERPOOL_FULL_MATCH = ('116535','606702','544877','494595','424876','243298','445087','591386')


def pl_team(name):
    key=team_norm(name)
    return {'leeds':'leedsunited','spurs':'tottenham','brighton':'brightonhovealbion',
            'brightonandhovealbion':'brightonhovealbion','nottmforest':'nottinghamforest',
            'newcastle':'newcastleunited','wolves':'wolverhamptonwanderers'}.get(key,key)


class PremierLeagueFixtures:
    def __init__(self, fixtures):
        self.fixtures = dict(fixtures)
        self.fixtures.setdefault(LIVERPOOL_LEEDS,{
            'kickoff':'2026-12-12T15:00:00+00:00','home':'Liverpool','away':'Leeds United'})
        self.keys=defaultdict(list)
        for fid, fixture in self.fixtures.items():
            day=export_time(fixture['kickoff']).date().isoformat()
            clubs=frozenset(pl_team(fixture[key]) for key in ('home','away'))
            self.keys[day,clubs].append(fid)

    def identify(self, day, teams):
        candidates=self.keys.get((day,frozenset(pl_team(team) for team in teams)),())
        return candidates[0] if len(candidates)==1 else None

    def outside_aggregate(self, entry, day, fid, export_date):
        if fid and fid in (entry.get('fixture_ids') or ()):
            return False
        if fid and entry.get('match_coverage')=='complete_fixture_logs' and 'fixture_ids' in entry:
            return True
        cutoff=entry.get('as_of') or export_date
        if not cutoff:
            return False
        if fid:
            try:
                return export_time(self.fixtures[fid]['kickoff']) > export_time(cutoff)
            except ValueError:
                pass
        # Date-only fallback for older snapshots or an unidentified fixture.
        return day > str(cutoff)[:10]

    def minute_evidence(self, entries, supplements):
        players = {}
        for pid, row in entries.items():
            if str(row.get('pl_code')) != pid or row.get('match_coverage') != 'complete_fixture_logs':
                continue
            players[pid] = {
                'club': pl_team(row.get('team')),
                'season': row.get('season'),
                'exported_at': row.get('as_of'),
                'base_minutes': (row.get('stats') or {}).get('minutes'),
                'fixture_ids': row.get('fixture_ids') or [],
                'fixture_minutes': row.get('fixture_minutes'),
                'supplement_minutes': supplements.get(pid, {}),
            }
        fixtures = {fid: [fixture['kickoff'], pl_team(fixture['home']), pl_team(fixture['away'])]
                    for fid, fixture in self.fixtures.items()}
        return {'players': players, 'fixtures': fixtures}

    def add_official(self, groups, entries, players, today, published_at):
        fixture=self.fixtures[LIVERPOOL_LEEDS]
        day=export_time(fixture['kickoff']).date().isoformat()
        if day != '2026-12-12' or day > today.isoformat() or self.identify(
                day,('Liverpool','Leeds United'))!=LIVERPOOL_LEEDS:
            return {}
        added={}
        for pid in LIVERPOOL_FULL_MATCH:
            player=players.get(pid)
            prior=entries.get(pid)
            if (not player or not prior or prior.get('stats',{}).get('minutes') is None
                    or pl_team(prior.get('team'))!='liverpool'
                    or player.get('league')!='Premier League'
                    or not self.outside_aggregate(prior,day,LIVERPOOL_LEEDS,published_at)):
                continue
            key=('2026/27',pid,'39')
            game_id='pl:'+LIVERPOOL_LEEDS
            verified={'minutes':90,'starts':1,'goals':0,'assists':0}
            existing=groups[key]
            same_match=[i for i,(mid,_,_) in enumerate(existing) if mid==game_id]
            if same_match:
                for i in same_match:
                    mid,stats,match_day=existing[i]
                    existing[i]=(mid,{**stats,**verified},match_day)
            else:
                existing.append((game_id,verified,day))
            added[pid]={'fixture_id':game_id,'as_of':day,'source_url':REPORT}
        return added


def positive_minutes(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def fixture_minute_slice(evidence, pid, season, totals):
    row = evidence.get('players', {}).get(pid)
    if not row or row['season'] != season or not row['club'] or not positive_minutes(row['base_minutes']):
        return None
    base_ids = set(row['fixture_ids'])
    supplements = row['supplement_minutes']
    all_ids = base_ids | supplements.keys()
    fixtures = evidence['fixtures']
    if (base_ids & supplements.keys() or len(base_ids) != len(row['fixture_ids'])
            or len(all_ids) != totals.get('matches') or not all_ids <= fixtures.keys()
            or any(row['club'] not in fixtures[fid][1:] for fid in supplements)
            or not all(positive_minutes(value) for value in supplements.values())
            or row['base_minutes'] + sum(supplements.values()) != totals.get('minutes')):
        return None
    try:
        export = export_time(row['exported_at'])
        if any(export_time(fixtures[fid][0]) > export for fid in base_ids):
            return None
    except ValueError:
        return None
    minutes = row['fixture_minutes']
    if minutes is not None and (
            minutes.keys() != base_ids or not all(positive_minutes(value) for value in minutes.values())
            or sum(minutes.values()) != row['base_minutes']):
        return None
    return row, base_ids, all_ids, export


def verified_minute_handover(before, after, pid, season, old_totals, new_totals):
    """Explain a minute decrease by replacement of the same verified fixtures."""
    prior = fixture_minute_slice(before, pid, season, old_totals)
    current = fixture_minute_slice(after, pid, season, new_totals)
    if prior is None or current is None:
        return {}
    old, old_base, old_games, old_export = prior
    new, new_base, new_games, new_export = current
    if (new_export <= old_export or old['club'] != new['club']
            or not old_games <= new_games or not old_base <= new_base
            or any(new['club'] not in after['fixtures'][fid][1:] for fid in new_base-old_base)
            or any(before['fixtures'][fid] != after['fixtures'][fid] for fid in old_games)):
        return {}
    minutes = new['fixture_minutes']
    old_minutes = old['fixture_minutes']
    if (minutes is None or sum(minutes[fid] for fid in old_base) != old['base_minutes']
            or old_minutes is not None and any(minutes[fid] != old_minutes[fid] for fid in old_base)):
        return {}
    supplements = old['supplement_minutes']
    if any(new['supplement_minutes'].get(fid) != supplements[fid] for fid in supplements.keys()-new_base):
        return {}
    promoted = {fid: [supplements[fid], minutes[fid]] for fid in sorted(supplements.keys() & new_base)}
    # Permit the observed one-minute counting difference on the same fixture.
    # Every other decrease remains subject to the published-history guard.
    if any(previous-current not in (0, 1) for previous, current in promoted.values()):
        return {}
    return {fid: pair for fid, pair in promoted.items() if pair[0] != pair[1]}
