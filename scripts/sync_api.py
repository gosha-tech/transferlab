#!/usr/bin/env python3
"""Daily, quota-aware API-Football season player-statistics sync.

Never invent absent metrics. The free tier normally limits /players to pages 1-3;
a partial snapshot is explicitly marked as such.
"""
from __future__ import annotations
import argparse
import datetime as dt
import json
import os
import pathlib

from api_football import ApiError, ApiFootball

ROOT=pathlib.Path(__file__).resolve().parents[1]
DEST=ROOT/'data'/'live.json'
# id/name pairs are validated against the league object in each returned record.
COMPETITIONS=[
 (39,'АПЛ','Premier League'),(2,'Лига чемпионов','UEFA Champions League'),
 (45,'Кубок Англии','FA Cup'),(48,'Кубок лиги Англии','League Cup'),
 (140,'Ла Лига','La Liga'),(143,'Кубок Испании','Copa del Rey'),
 (78,'Бундеслига','Bundesliga'),(81,'Кубок Германии','DFB Pokal'),
 (135,'Серия А','Serie A'),(137,'Кубок Италии','Coppa Italia'),
 (61,'Лига 1','Ligue 1'),(66,'Кубок Франции','Coupe de France'),
 (94,'Португалия','Primeira Liga'),(144,'Бельгия','Jupiler Pro League'),
 (203,'Турция','Süper Lig'),(307,'Саудовская лига','Pro League'),
 (253,'MLS','Major League Soccer'),(3,'Лига Европы','UEFA Europa League'),
 (848,'Лига конференций','UEFA Europa Conference League')
]
CALENDAR_YEAR={253}
def season_key(cid,year):
    return str(year) if cid in CALENDAR_YEAR else str(year)+'/27' if year==2026 else str(year)+'/'+str((year+1)%100).zfill(2)
def number(value):
    if value is None or value=='':return None
    try:return int(value)
    except (ValueError,TypeError):return None
def extract_record(item,cid,year):
    player=item.get('player') or {}
    pid=number(player.get('id'))
    if pid is None:return []
    output=[]
    for st in item.get('statistics') or []:
        lg=st.get('league') or {}
        if number(lg.get('id'))!=cid or number(lg.get('season'))!=year:continue
        team=st.get('team') or {}
        tid=number(team.get('id'))
        if tid is None:continue
        g=st.get('games') or {}
        goals=st.get('goals') or {}
        shots=st.get('shots') or {}
        passes=st.get('passes') or {}
        tackles=st.get('tackles') or {}
        cards=st.get('cards') or {}
        drib=st.get('dribbles') or {}
        output.append({
            'api_id':pid,'name':str(player.get('name') or '').strip(),
            'first':str(player.get('firstname') or '').strip(),
            'last':str(player.get('lastname') or '').strip(),
            'birth':(player.get('birth') or {}).get('date'),
            'nationality':player.get('nationality'),
            'height':player.get('height'),
            'photo':player.get('photo'),
            'team':team.get('name'),'team_id':tid,
            'competition_id':cid,'competition':lg.get('name'),
            'season':season_key(cid,year),'season_year':year,
            'position':g.get('position'),
            'games':{'matches':number(g.get('appearences')),
                     'starts':number(g.get('lineups')),
                     'minutes':number(g.get('minutes')),
                     'goals':number(goals.get('total')),
                     'assists':number(goals.get('assists')),
                     'shots':number(shots.get('total')),
                     'shots_on_target':number(shots.get('on')),
                     'passes':number(passes.get('total')),
                     'key_passes':number(passes.get('key')),
                     'tackles':number(tackles.get('total')),
                     'interceptions':number(tackles.get('interceptions')),
                     'dribbles':number(drib.get('success')),
                     'yellow_cards':number(cards.get('yellow')),
                     'red_cards':number(cards.get('red'))}
        })
    return output
STOP_REASONS = {
    'season_restricted', 'subscription_restricted', 'rate_limited',
    'budget_exhausted', 'credential_rejected', 'credential_or_access_rejected',
    'redirect_refused',
}


def merge_record(previous, observed):
    merged = {**previous, **{k: v for k, v in observed.items() if v is not None and v != ''}}
    merged['games'] = {**(previous.get('games') or {}),
                       **{k: v for k, v in observed['games'].items() if v is not None}}
    return merged


def sync(client, year, max_pages=3, dest=DEST):
    status = client.status()
    if not status['active']:
        raise ApiError('inactive_subscription')
    if not client.remaining:
        raise ApiError('budget_exhausted')
    if status['plan'] in ('Free','Unspecified'):
        max_pages = min(3, max_pages)
    current = json.loads(dest.read_text(encoding='utf-8')) if dest.exists() else {}
    all_records={(r.get('api_id'),r.get('competition_id'),r.get('season_year'),r.get('team_id')):r
                 for r in current.get('records',[]) if isinstance(r,dict)}
    coverage={(c.get('id'),c.get('year')):c for c in current.get('coverage',[]) if isinstance(c,dict)}
    errors = []
    updated = []
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    for cid,label,_ in COMPETITIONS:
        if not client.remaining:break
        total = read_pages = 0
        new_for_comp = {}
        stop = False
        for pg in range(1,max_pages+1):
            if not client.remaining:break
            try:
                response = client.request('/players', {'league':cid,'season':year,'page':pg})
                paging = response.get('paging') or {}
                total = number(paging.get('total'))
                if number(paging.get('current')) != pg or total is None or total < pg:
                    raise ApiError('invalid_page')
                rows = [r for item in response['response'] if isinstance(item,dict)
                        for r in extract_record(item,cid,year)
                        if any(v is not None for v in r['games'].values())]
                if not rows:
                    raise ApiError('no_matching_player_statistics')
            except ApiError as error:
                errors.append({'competition_id':cid,'page':pg,'reason':error.reason})
                stop = error.reason in STOP_REASONS
                break
            read_pages += 1
            for row in rows:
                record_key = (row['api_id'],cid,year,row['team_id'])
                new_for_comp[record_key] = merge_record(all_records.get(record_key,{}),row)
            if pg>=total:break
        if new_for_comp:
            all_records.update(new_for_comp)
            updated.append(cid)
            last_load = {'loaded_pages':read_pages,'total_pages':total,
                         'complete':read_pages>=total,'players_seen':len(new_for_comp),
                         'observed_at':now}
            previous = coverage.get((cid,year),{})
            # The new retrieval can be partial even when the saved dataset is complete.
            best = (previous if previous.get('complete') and not last_load['complete']
                    or int(previous.get('loaded_pages') or 0)>read_pages else last_load)
            coverage[(cid,year)] = {**best,'id':cid,'name':label,'year':year,
                                    'last_retrieval':last_load}
        if stop:break
    if not updated:
        raise ApiError(errors[0]['reason'] if errors else 'no_matching_player_statistics')
    complete = len(updated)==len(COMPETITIONS) and all(
        coverage[(cid,year)]['last_retrieval']['complete'] for cid in updated)
    payload={'schema_version':1,'updated_at':now,'provider':'API-Football',
             'status':'full' if complete else 'partial','season_year':year,'requests_used':client.attempts,
             'updated_competitions':updated,
             'coverage':sorted(coverage.values(),key=lambda r:(r['year'],r['id'])),
             'records':sorted(all_records.values(),key=lambda r:(r['season_year'],r['competition_id'],r['api_id'],r.get('team_id') or 0)),
             'errors':errors,'note':'Statistics reflect only fetched competitions, pages and available API metrics; not a full all-competitions season.'}
    dest.parent.mkdir(exist_ok=True,parents=True)
    staging=dest.with_suffix('.tmp')
    staging.write_text(json.dumps(payload,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
    staging.replace(dest)
    print('Updated',len(payload['records']),'competition-player-team records;',
          client.attempts,'attempted requests;',len(errors),'competition failures')
def selftest():
    row={'player':{'id':42,'name':'Example Player','firstname':'Example','lastname':'Player'},
         'statistics':[{'team':{'id':5,'name':'Example FC'},'league':{'id':2,'season':2026,'name':'Champions League'},
                        'games':{'appearences':2,'lineups':1,'minutes':110,'position':'Attacker'},
                        'goals':{'total':1,'assists':0},'shots':{'total':3}}]}
    got=extract_record(row,2,2026)
    assert len(got)==1 and got[0]['games']['assists']==0 and got[0]['games']['minutes']==110
    assert extract_record(row,39,2026)==[]
    assert extract_record(row,2,2025)==[]
    assert season_key(39,2026)=='2026/27' and season_key(253,2026)=='2026'
    from tempfile import TemporaryDirectory
    from unittest.mock import Mock, patch

    with TemporaryDirectory() as tmp, patch(__name__+'.COMPETITIONS',[(2,'UCL','UCL')]):
        dest=pathlib.Path(tmp)/'live.json'
        old = {**got[0],'games':{**got[0]['games'],'passes':44}}
        dest.write_text(json.dumps({'records':[old]}),encoding='utf-8')
        initial = dest.read_bytes()
        client=Mock(remaining=3, attempts=1)
        client.status.return_value={'active':True,'plan':'Free'}
        for error in ('season_restricted','rate_limited'):
            client.request.side_effect=ApiError(error)
            client.request.reset_mock()
            try:
                sync(client,2026,dest=dest)
            except ApiError as failure:
                assert failure.reason==error
            else:
                raise AssertionError('An inaccessible provider was accepted')
            assert dest.read_bytes()==initial and client.request.call_count==1
        client.request.side_effect=None
        client.request.return_value={'paging':{'current':1,'total':1},'response':[row]}
        sync(client,2026,dest=dest)
        saved=json.loads(dest.read_text(encoding='utf-8'))
        assert saved['records'][0]['games']['passes']==44
        assert saved['updated_competitions']==[2]
    print('API schema tests OK')
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--self-test',action='store_true')
    today = dt.datetime.now(dt.timezone.utc).date()
    parser.add_argument('--year',type=int,default=today.year-(today.month<7))
    args=parser.parse_args()
    if args.self_test:return selftest()
    key=os.getenv('API_FOOTBALL_KEY','').strip()
    if not key:
        parser.exit(2,'API-Football: secret_missing. Saved dataset retained.\n')
    client=ApiFootball(key, budget=int(os.getenv('API_REQUEST_BUDGET','35')),
                      interval=float(os.getenv('API_REQUEST_INTERVAL_SECONDS','6.5')))
    try:
        sync(client,args.year,max_pages=max(1,int(os.getenv('API_MAX_PAGES','3'))))
    except ApiError as error:
        parser.exit(2,f'API-Football: {error.reason}, {client.attempts} billable attempts. Saved dataset retained.\n')
if __name__=='__main__':main()
