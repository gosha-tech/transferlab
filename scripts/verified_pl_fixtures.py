"""Reconcile Premier League match additions by fixture, not export calendar day."""
from collections import defaultdict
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
