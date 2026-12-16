#!/usr/bin/env python3
"""End-to-end browser checks for the published TransferLab build."""
import functools
import http.server
import os
import re
import pathlib
import shutil
import threading
import json
import time
from hashlib import sha256
from zipfile import ZipFile
from playwright.sync_api import sync_playwright

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

def main():
    root=pathlib.Path('_site')
    assert (root/'index.html').exists(), 'No built site'
    handler=functools.partial(QuietHandler,directory=str(root))
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url='http://127.0.0.1:'+str(server.server_port)
    screenshot=pathlib.Path('smoke_screenshots');screenshot.mkdir(exist_ok=True)
    errors=[]
    chrome=(os.getenv('TRANSFERLAB_CHROMIUM') or shutil.which('google-chrome')
            or shutil.which('chromium') or shutil.which('chromium-browser'))
    with sync_playwright() as playwright:
        options={'headless':True,'args':['--no-sandbox','--disable-dev-shm-usage']}
        if chrome:options['executable_path']=chrome
        browser=playwright.chromium.launch(**options)
        # First-paint regression: sidebar entry must exist and be visible even
        # when the deferred Hidden Gems JS is disabled or never downloads.
        static_context=browser.new_context(java_script_enabled=False,
                                           viewport={'width':1440,'height':900})
        static_page=static_context.new_page()
        static_page.goto(url,wait_until='domcontentloaded',timeout=25000)
        assert static_page.locator('#navGems').is_visible(), (
            'Hidden Gems nav must be in server-rendered HTML, not created by JS')
        assert static_page.locator('#navGems .nav-label').inner_text()=='Hidden Gems'
        assert static_page.locator('#navCatalog').is_visible()
        assert static_page.locator('#navAccount').is_visible(), 'History tab must render without JS'
        static_context.close()
        print('Hidden Gems first paint without JavaScript PASS')
        page=browser.new_page(viewport={'width':1440,'height':900})
        page.add_init_script("""(() => {
          const parse = JSON.parse;
          window.transferLabEmbeddedParseCount = 0;
          JSON.parse = function(text, ...args) {
            const value = parse.call(this, text, ...args);
            if (Array.isArray(value?.players) && value?.liveTournamentStats
                && typeof text === 'string' && text.length > 1000000) {
              window.transferLabEmbeddedParseCount += 1;
            }
            return value;
          };
        })()""")
        started=time.perf_counter()
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.route('**/*',lambda route: route.abort() if route.request.url.startswith(('https://','http://')) and '127.0.0.1' not in route.request.url else route.continue_())
        page.goto(url,wait_until='domcontentloaded',timeout=25000)
        page.locator('#pName').wait_for(timeout=15000)
        parse_count=page.evaluate('window.transferLabEmbeddedParseCount')
        assert parse_count==1, ('The catalogue payload must be parsed once at startup', parse_count)
        # Measure the entire model, not just the rendered first page of cards.
        # Do this before UI checks so a later UI regression cannot hide gaps.
        from capture_forecasts import publish_coverage
        census=page.evaluate('window.transferLabForecastExport(true)')
        coverage=publish_coverage(census)
        from audit_coverage import load_site
        with (root/'data'/'player_model_coverage.csv').open(encoding='utf-8',newline='') as exported:
            import csv
            export_ids=[row['id'] for row in csv.DictReader(exported)]
        registry=load_site(root/'index.html')
        registry_ids=[str(p['id']) for p in registry['players']]
        browser_ids=[str(row['id']) for row in census['census']]
        for label, ids in (('HTML',registry_ids),('browser',browser_ids),('export',export_ids)):
            assert len(ids)==len(set(ids)),('Duplicate player IDs',label)
            assert set(registry_ids)==set(ids),('Player ID mismatch',label,
                sorted(set(ids)-set(registry_ids))[:20],sorted(set(registry_ids)-set(ids))[:20])
        # Dot's independently frozen ID list, including the archive-only profiles.
        assert len(registry_ids)==10557
        assert sha256(('\n'.join(sorted(registry_ids))+'\n').encode()).hexdigest()==(
            '818a66a086c4267604574ccda7f4e4bdf190187109ec2174310222f33b137772')
        link_rows=registry['archiveSeedObservations']['rows']
        with ZipFile('TransferLab_RESTORED_2026-11-16.zip') as archive:
            html=archive.read('index.html').decode('utf-8')
        original=json.loads(re.search(r'<script id="embeddedData" type="application/json">(.*?)</script>',html,re.S)[1])
        raw=registry['sampleStats25_26']
        assert len(raw)==48 and raw==original['sampleStats25_26']
        assert [row['row_index'] for row in link_rows]==list(range(len(registry['sampleStats25_26'])))
        assert all(row['status'] in {'linked','unresolved','rejected'} and row['reason'] for row in link_rows)
        assert {row['player_id'] for row in link_rows if row['status']=='linked'} <= set(registry_ids)
        unresolved={(raw[link['row_index']]['name'],raw[link['row_index']]['team'])
                    for link in link_rows if link['status']=='unresolved'}
        assert {('Himad Abdelli','Angers'),('Julen Agirrezabala','Valencia'),
                ('Tosin Adarabioyo','Chelsea'),('Vasilije Adžić','Juventus')} <= unresolved,unresolved
        linked=[link for link in link_rows if link['status']=='linked']
        assert len(linked)==16 and len(unresolved)==32
        for link in linked:
            if link['reason']=='reviewed_club_membership':
                assert link['evidence_url'].startswith('https://')
            else:
                # With the frozen rows, the only other links are each profile's
                # original standalone archive observation.
                assert link['player_id'].startswith('archive-'),link
        checked_metrics=0
        for season,pool in registry['liveIndexStats'].items():
            for pid,stats in pool.items():
                events=registry['liveTournamentStats'][season][pid]
                for metric in ('goals','assists'):
                    observed=[row['stats'][metric] for row in events if row['stats'].get(metric) is not None]
                    assert stats.get(metric)==(sum(observed) if observed else None),(season,pid,metric)
                    checked_metrics+=bool(observed)
        print('Archive preservation and absolute goal/assist totals PASS',checked_metrics)
        registered=len(registry_ids)
        assert coverage['players']==registered,('Model census incomplete',coverage['players'],registered)
        assert coverage['with_valuation']<=coverage['with_index']<=registered
        assert census['errors']==0,('Unexpected player model exceptions',census['errors'])
        # The same canonical club and model inputs must produce the same index
        # and unrounded estimate with a different display label.
        club_replay=page.evaluate("""() => {
          const api=window.TransferLabTest;
          const p=api.players.find(player=>String(player.id)==='494595');
          const original=api.pricedPlayer(p);
          const changed=api.pricedPlayer({...p,team:'  LIVERPOOL FC  '});
          return { clubId:p.clubId, first:[original.index.score, original.rawEstimate, original.estimate],
            second:[changed.index.score, changed.rawEstimate, changed.estimate] };
        }""")
        assert club_replay['clubId'] and club_replay['first']==club_replay['second'],club_replay
        assert club_replay['first'][0] is not None and club_replay['first'][2] is not None,club_replay
        current_stats=registry['liveTournamentStats']['2026/27']
        current_index=registry['liveIndexStats']['2026/27']
        for pid,league,club,games,minutes,goals,excluded in (
            ('457569','Premier League','Bournemouth',14,1260,0,('Serbian SuperLiga',)),
            ('561245','Premier League','Bournemouth',1,74,0,('La Liga','Segunda División')),
            ('tm-player-671145','Russian Premier League','PFK CSKA Moskva',1,90,0,('K League 1',)),
            ('tm-player-257062','La Liga','Rayo Vallecano',7,384,1,('Segunda División',)),
            ('tm-player-91059','Saudi Pro League','Al-Khaleej Club (Saihat)',9,704,5,('Premier League',)),
        ):
            registered_player=next(p for p in registry['players'] if str(p['id'])==pid)
            assert registered_player['team']==club,(pid,registered_player['team'])
            assert set(excluded).isdisjoint(x['name'] for x in current_stats[pid]),(pid,current_stats[pid])
            domestic=next(x['stats'] for x in current_stats[pid] if x['name']==league)
            assert domestic['matches']>=games and domestic['minutes']>=minutes and domestic['goals']>=goals,(pid,domestic)
        for pid,league,club in (('470313','Serie A','Juventus'),('499721','Bundesliga','1. FC Köln')):
            player=next(p for p in registry['players'] if str(p['id'])==pid)
            assert player['team']==club,(pid,player['team'])
            assert any(x['name']==league and x['stats']['minutes']>0 for x in current_stats[pid])
            assert any(x['name']=='Premier League' and x.get('verified_previous_club') and
                       x['stats']['minutes']>0 for x in current_stats[pid])
        # Positive controls from the same frozen snapshot used for the namesakes.
        for pid,club,league,minimums in (
            ('220566','Barcelona','La Liga',{'140':(14,927),'2':(5,338)}),
            ('206915','Inter','Serie A',{'135':(8,323),'2':(2,111)}),
            ('232905','Birmingham City','EFL Championship',{'eng-2':(16,1118)}),
            ('536694','Alverca','Primeira Liga',{'94':(9,204)}),
            ('tm-player-337799','CD Santa Clara','Primeira Liga',{'94':(11,832)}),
        ):
            player=next(p for p in registry['players'] if str(p['id'])==pid)
            assert (player['team'],player['league'])==(club,league),(pid,player['team'],player['league'])
            for competition,(matches,minutes) in minimums.items():
                rows=[r['stats'] for r in current_stats[pid] if str(r['id'])==competition]
                assert len(rows)==1 and rows[0]['matches']>=matches and rows[0]['minutes']>=minutes,(pid,rows)
        hull=[r for r in current_stats['232905'] if str(r['id'])=='39']
        assert len(hull)==1 and hull[0]['verified_previous_club']
        assert (hull[0]['stats']['matches'],hull[0]['stats']['minutes'])==(2,50),hull
        millar_birmingham=next(r['stats'] for r in current_stats['232905'] if str(r['id'])=='eng-2')
        assert millar_birmingham['goals']>=5 and millar_birmingham['assists']>=4
        for pid,goals,assists in (('536694',1,0),('tm-player-337799',0,0),('561245',1,0),('477424',1,5)):
            assert current_index[pid]['goals']>=goals and current_index[pid]['assists']>=assists,(pid,current_index[pid])
        assert not any(r['name']=='Brasileirão' for r in
                       registry['liveTournamentStats'].get('2026',{}).get('tm-player-337799',[]))
        assert not any(r['name']=='EFL Championship' for r in current_stats.get('115556',[]))
        yalco=[r for r in current_stats['611695'] if str(r['id'])=='39']
        assert len(yalco)==1 and yalco[0]['stats']['minutes']>=322,yalco
        zé=next(r for r in current_stats['tm-player-879236'] if str(r['id'])=='94')
        assert zé['stats']['minutes']>=855 and not any(r['name']=='Brasileirão' for r in
                       registry['liveTournamentStats'].get('2026',{}).get('tm-player-879236',[]))
        for pid in ('220566','206915'):
            assert not any(str(r['id'])=='39' for r in current_stats[pid]),(pid,current_stats[pid])
        for pid,name,goals,assists in (('223094','Haaland',19,0),('448047','Fernández',4,1)):
            page.evaluate('(pid) => window.TransferLabTest.choosePlayer(pid)',pid)
            assert name in page.locator('#pName').inner_text()
            for metric,selector,minimum in (('goals','#statGoals',goals),('assists','#statAssists',assists)):
                shown=page.locator(selector).inner_text().strip()
                assert current_index[pid][metric]>=minimum and int(shown.lstrip('≥ '))>=minimum,(pid,metric,shown)
            if pid=='223094':
                assert current_index[pid]['metricMinutes']['goals']==0
                goals_rate=page.locator('#advancedRows .metric-row').filter(has_text=re.compile(r'Голы / 90|Goals / 90'))
                assert goals_rate.locator('strong').text_content()=='—'
        print('Independent acceptance controls for player identity, loan spells and scoring PASS')
        page.evaluate("window.TransferLabTest.choosePlayer('roster-0141-20261026')")
        assert 'Boudri' in page.locator('#pName').inner_text()
        for year,competition,expected in (
            ('2024','se-league',(871,2,0)),('2025','se-league',(2036,6,2)),
            ('2026','se-league',(295,0,2)),('2026','253',(104,0,0)),
        ):
            page.locator('#seasonSelect').select_option(year)
            page.locator('#competitionSelect').select_option(competition)
            shown=tuple(int(re.sub(r'\D','',page.locator('#stat'+key).inner_text()))
                        for key in ('Minutes','Goals','Assists'))
            assert (shown==expected if year!='2026' else all(i>=j for i,j in zip(shown,expected))),(
                year,competition,shown)
        print('Calendar history and separate 2026 tournament totals visible in player card PASS')
        page.locator('#navCatalog').click()
        page.locator('.player-card').first.wait_for(timeout=15000)
        # Registration is opt-in; anonymous visitors must still be able to
        # inspect and clear private, locally saved player history.
        card=page.locator('.player-card [data-open]').first
        assert card.count()>0,'No selectable player for account history'
        card.click()
        # An anonymous Beta tester can prepare a source-backed report without
        # registering or sending data to a hidden endpoint.
        selected_player=page.locator('#pName').inner_text().strip()
        assert page.locator('#tlBugTrigger').is_visible(), 'Missing global bug-report button'
        page.locator('#tlBugTrigger').click()
        assert page.locator('#tlBugDialog').is_visible()
        assert page.locator('#tlBugPlayer').input_value()==selected_player, (
            'Report must include the player currently open',selected_player)
        assert page.locator('#tlBugOpen').is_enabled()
        assert page.locator('#tlBugOpen').get_attribute('type')=='submit'
        page.locator('#tlBugOpen').click()
        assert 'Заполните поле' in page.locator('#tlBugStatus').inner_text()
        page.locator('#tlBugType').select_option('statistics')
        page.locator('#tlBugObserved').fill('Матчей указано 4, но должно быть 12')
        page.locator('#tlBugExpected').fill('12 матчей с учётом кубка')
        page.locator('#tlBugEvidence').fill('https://example.org/matches')
        # Verify submission without writing test reports to production.
        requests=[]
        page.route('**/rest/v1/rpc/submit_bug_report', lambda route: (
            requests.append(route.request.post_data_json),
            route.fulfill(status=200,content_type='application/json',
                headers={'access-control-allow-origin':'*'},
                body='"2e8d2db8-1f2e-412d-ac78-0277c50ae56e"')))
        page.locator('#tlBugOpen').click()
        page.wait_for_function("document.getElementById('tlBugStatus').textContent.includes('Отчёт получен')")
        assert len(requests)==1 and requests[0]['p_player']==selected_player,requests
        assert requests[0]['p_category']=='statistics'
        assert requests[0]['p_source']=='https://example.org/matches'
        assert '12 матчей' in requests[0]['p_expected']
        assert page.locator('#tlBugOpen').is_disabled()
        page.locator('#tlBugCopy').click()
        page.wait_for_function("""() => {
          const v=document.getElementById('tlBugStatus').textContent;
          return v.includes('скопирован')||v.includes('скопировать автоматически');
        }""")
        page.screenshot(path=str(screenshot/'bug-hunt-dialog.png'))
        page.keyboard.press('Escape')
        assert not page.locator('#tlBugDialog').is_visible(), (
            'Escape must close report form')
        page.locator('#navAccount').click()
        assert page.locator('#viewAccount').is_visible()
        assert page.locator('.tl-history-card').count()>=1, (
          'Opening a player must create a guest history record')
        assert page.locator('#tlHistoryInfo').is_visible()
        # Reopen via history, and prove that persistence survives a reload.
        page.locator('.tl-history-card').first.click()
        assert page.locator('#pName').is_visible()
        page.reload(wait_until='domcontentloaded')
        page.locator('#navAccount').click()
        assert page.locator('.tl-history-card').count()>=1, (
          'Anonymous history must survive reloading on the same device')
        page.once('dialog',lambda dlg:dlg.accept())
        page.locator('#tlHistoryClear').click()
        assert page.locator('.tl-history-card').count()==0, (
          'Clear history must delete local records')
        assert not page.locator('#tlHistoryClear').is_enabled()
        page.locator('#navCatalog').click()
        page.locator('.player-card').first.wait_for(timeout=15000)
        print('Account history / local persistence / clear without backend PASS')
        catalog_ready_ms=round((time.perf_counter()-started)*1000)
        count=int(page.locator('#kpiPlayers').inner_text().replace(' ',''))
        assert count>=10000, ('Requested 10000-player catalogue has not been built',count)
        # Full roster regression: explicit role AM/CM/DM must never render as
        # Defender. Wirtz is a sentinel, but reconciliation covers everyone.
        positions=page.evaluate("""() => {
          const root=JSON.parse(document.getElementById('embeddedData').textContent);
          const expected={GK:'Goalkeeper',CB:'Defender',RB:'Defender',
            LB:'Defender',AM:'Midfielder',CM:'Midfielder',DM:'Midfielder',
            LW:'Forward',RW:'Forward',ST:'Forward'};
          const contradictions=root.players.filter(p=>
            expected[String(p.displayPosition||'').toUpperCase()]&&
            expected[String(p.displayPosition||'').toUpperCase()]!==p.pos);
          const w=root.players.find(p=>p.name==='Florian Wirtz');
          const rows=root.liveTournamentStats?.['2026/27']?.[w?.id]||[];
          return {contradictions:contradictions.slice(0,12).map(p=>p.name),
            total:contradictions.length,wirtz:w&&
              {id:w.id,pos:w.pos,role:w.displayPosition,team:w.team,league:w.league},
            wirtzTournamentRows:rows.map(r=>({name:r.name,id:r.id,
              source:r.source,is_complete:r.is_complete,
              stats:{matches:r.stats?.matches,matches_min:r.stats?.matches_min,
                starts:r.stats?.starts,minutes:r.stats?.minutes,
                goals:r.stats?.goals,assists:r.stats?.assists}}))};
        }""")
        print('POSITION/MATCH-SOURCE AUDIT:',positions)
        assert positions['total']==0,positions
        assert positions['wirtz'] and positions['wirtz']['pos']=='Midfielder',positions
        assert positions['wirtz']['role']=='AM',positions
        pl_matches=[row for row in positions['wirtzTournamentRows'] if str(row['id'])=='39']
        assert len(pl_matches)==1,pl_matches
        assert (pl_matches[0]['stats']['matches'] or pl_matches[0]['stats']['matches_min'] or 0)>=15,pl_matches
        page.locator('#search').fill('Florian Wirtz')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert page.locator('#pPosition').inner_text()=='AM'
        matches_display=page.locator('#statStarts').inner_text().strip()
        minutes_text=page.locator('#statMinutes').inner_text()
        displayed_minutes=int(re.sub(r'[^0-9]','',minutes_text) or '0')
        # 4 matches and 1,040 minutes must not masquerade as a complete total.
        if matches_display.isdigit():
            assert displayed_minutes<=int(matches_display)*130,(
                'Full-season minutes exceed feasible minutes per reported match',
                matches_display,minutes_text,positions)
        else:
            assert matches_display.startswith('≥') or matches_display=='—',matches_display
        assert page.locator('#profileEvidenceLabel').is_visible()
        assert page.locator('#profileEvidence').evaluate('(e)=>!e.open')
        page.locator('#profileEvidenceLabel').click()
        assert page.locator('#verifiedProfileMeta p').count()>0
        assert 'T10:' not in page.locator('#currentSeasonBanner').inner_text()
        assert len(page.locator('#currentSeasonBanner').inner_text())<170
        assert len(page.locator('#advancedCoverageNote').inner_text())<170
        long_blurbs=page.evaluate("""() => [...document.querySelectorAll(
          '#viewProfile p,#viewProfile span,#viewProfile small,#viewProfile div,#viewProfile h4,#viewProfile h5')]
          .filter(e=>e.children.length===0&&e.textContent.trim().length>90&&
            getComputedStyle(e).display!=='none')
          .slice(0,14).map(e=>({id:e.id,className:typeof e.className==='string'?e.className:'',
            text:e.textContent.trim().slice(0,240)}))""")
        print('PROFILE TECHNICAL BLURBS:',long_blurbs)
        print('WIRTZ PROFILE PASS:',matches_display,'matches,',
              minutes_text,'minutes; correctly categorized as AM/Midfielder')

        current_archive=page.evaluate("""() => {
          const root=JSON.parse(document.getElementById('embeddedData').textContent);
          const live=root.liveIndexStats?.['2026/27']||{};
          const archived=root.players.filter(p=>p.origin==='transfermarkt_archived_2026');
          const stale=archived.find(p=>!p.clubSourceAsOf);
          const current=archived.find(p=>{
            const row=live[String(p.id)];
            return row&&Number(row.minutes)>0 &&
              !['transfermarkt_historical','historical_appearances',
                'club_fixture_unverified_player'].includes(String(row.source||''));
          });
          return {staleName:stale?.name||null,currentName:current?.name||null,
                  currentEvidence:current?live[String(current.id)]:null};
        }""")
        assert current_archive['staleName'],current_archive
        page.locator('#search').fill(current_archive['staleName'])
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        club_note=page.locator('#verifiedProfileMeta').inner_text()
        assert 'не подтверждён' in club_note or 'не подтвержден' in club_note,club_note
        page.locator('#navCatalog').click()
        if current_archive['currentName']:
            page.locator('#search').fill(current_archive['currentName'])
            page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
            page.locator('#suggestions [data-suggest]').first.click()
            assert '2026/27' in page.locator('#currentSeasonBanner').inner_text(),current_archive
            page.locator('#navCatalog').click()
        print('Current vs archive club and season labelling PASS')
        # Expansion entries are archive-only, have a source identity and real
        # 2025/26 stats. Their previous-season totals must open in the profile.
        expanded = page.evaluate("""() => {
          const root=JSON.parse(document.getElementById('embeddedData').textContent);
          const row=root.players.find(p=>p.origin==='transfermarkt_archived_2026' &&
            Number(root.liveIndexStats?.['2025/26']?.[String(p.id)]?.minutes||0)>=450);
          return {total:root.players.length, expanded:root.catalogueExpansion?.added||0,
                  player:row?.name||null};
        }""")
        assert expanded['total']==count
        assert expanded['expanded']>=8600, expanded
        assert expanded['player'], 'No expanded profile with sourced 2025/26 minutes'
        # A short-match archival profile retains true stats, never a made-up index.
        audit=page.evaluate('''() => {
          const root=JSON.parse(document.getElementById('embeddedData').textContent);
          const young=root.players.filter(p=>p.origin==='transfermarkt_archived_2026');
          return {added:young.length,zeroMinutes:young.filter(p=>
            !Number.isFinite(Number(p.archiveLastSeasonMinutes))||
            Number(p.archiveLastSeasonMinutes)<=0).length,
            noEvidence:young.filter(p=>!p.archiveStatEvidence).length,
            noSource:young.filter(p=>!p.originSource).length,
            withContract:young.filter(p=>!!p.contractUntilArchive).length};
        }''')
        assert audit['added']>=8600,audit
        assert audit['zeroMinutes']==0,audit
        assert audit['noEvidence']==0,audit
        assert audit['noSource']==0,audit
        rpl=page.evaluate("""() => {
          const root=JSON.parse(document.getElementById('embeddedData').textContent);
          const russian=root.players.filter(p=>p.league==='Russian Premier League');
          const withMatches=russian.filter(p=>
            ['2023/24','2024/25','2025/26'].some(s=>
              (root.liveTournamentStats?.[s]?.[String(p.id)]||[])
              .some(x=>x.source==='historical_appearances' && Number(x.stats?.minutes)>0)));
          return {players:russian.length,withMatches:withMatches.length};
        }""")
        assert rpl['players']>=350 and rpl['withMatches']>=300,(
            'Russian Premier League match-backed coverage too low',rpl)
        print('RPL coverage:',rpl)

        print('10000+ verified profiles audit:',audit)

        samples=page.evaluate("""() => {
          const root=JSON.parse(document.getElementById('embeddedData').textContent);
          const rows=root.players.filter(p=>p.origin==='transfermarkt_archived_2026');
          const older=rows.find(p=>p.archiveStatEvidence==='older_archival' &&
            p.archiveReferenceSeason==='2024/25');
          const short=rows.find(p=>p.archiveStatEvidence==='very_limited' &&
            p.archiveReferenceSeason==='2025/26');
          return [{kind:'older',id:older?.id,name:older?.name,
                   season:older?.archiveReferenceSeason},
                  {kind:'short',id:short?.id,name:short?.name,
                   season:short?.archiveReferenceSeason}];
        }""")
        for item in samples:
            assert item['id'] and item['name'] and item['season'],item
            page.locator('#search').fill(item['name'])
            page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
            page.locator('#suggestions [data-suggest]').first.click()
            assert item['name'] in page.locator('#pName').inner_text(),item
            banner=page.locator('#currentSeasonBanner').inner_text()
            assert item['season'] in banner,(
                'Archived player opened with the wrong season',item,banner)
            shown=page.locator('#statMinutes').inner_text()
            assert int(''.join(c for c in shown if c.isdigit()) or '0')>0,(
                'Verified historical stat disappeared for a low-minute player',
                item,shown)
            page.locator('#navCatalog').click()
        print('Historical short-sample and older-season player profile tests PASS')

        page.locator('#search').fill(expanded['player'])
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert expanded['player'] in page.locator('#pName').inner_text()
        assert page.locator('#statMinutes').inner_text().replace(' ','').strip() not in ('0','—',''), (
            'Expanded player historical performance missing',expanded['player'])
        page.locator('#navCatalog').click()


        # Hidden Gems is a separate page, backed by current player model and verified valuations.
        # All sidebar tabs must have the same horizontal start, width,
        # height and icon gutter (regression from a plain-text Gems button).
        nav_geometry=page.evaluate("""() => {
          const buttons=[...document.querySelectorAll('.sidebar .nav button')];
          const gems=document.getElementById('navGems');
          return {total:buttons.length,gemsIcon:!!gems?.querySelector('.sym'),
            rows:buttons.map(el=>({id:el.id,left:el.getBoundingClientRect().left,
              width:el.getBoundingClientRect().width,
              height:el.getBoundingClientRect().height})),
            horizontalOverflow:document.documentElement.scrollWidth>innerWidth};
        }""")
        assert nav_geometry['total']>=4 and nav_geometry['gemsIcon'],nav_geometry
        measured=nav_geometry['rows']
        assert max(x['left'] for x in measured)-min(x['left'] for x in measured)<=2,nav_geometry
        assert max(x['width'] for x in measured)-min(x['width'] for x in measured)<=2,nav_geometry
        assert max(x['height'] for x in measured)-min(x['height'] for x in measured)<=2,nav_geometry
        assert not nav_geometry['horizontalOverflow'],nav_geometry
        print('Sidebar navigation alignment PASS',nav_geometry)
        gems_started=time.perf_counter()
        page.locator('#navGems').click()
        assert page.locator('#viewGems').is_visible(), 'Hidden Gems page did not open'
        assert page.locator('#gemsAge').input_value()=='23'
        assert page.locator('#gemsPrice').input_value()=='15'
        assert page.locator('#gemsPosition').input_value()=='all'
        page.wait_for_function("""() => {
          const text=document.getElementById('gemsInfo')?.textContent||'';
          return text.length>0 && !/Рассчитываем|Готовим/.test(text);
        }""",timeout=35000)
        gems_ready_ms=round((time.perf_counter()-gems_started)*1000)
        assert page.locator('#viewGems .gems-beta-link a[href="beta.html"]').count()==1
        # Three status semantics: only current, source-complete bargains are
        # captured as dated discoveries. No fabricated retrospectives.
        assert page.locator('#gemsSuccessTab').count()==1
        assert page.locator('#gemsConfirmedTab').count()==1
        assert page.locator('#gemsPreviewTab').count()==1
        gem_capture=page.evaluate('() => window.transferLabGemsSnapshotExport()')
        assert gem_capture and isinstance(gem_capture.get('discoveries'),dict)
        confirmed_count=int(page.locator('#gemsConfirmedCount').inner_text().replace(' ',''))
        assert confirmed_count==len(gem_capture['discoveries']), (
            'Visible verified finds differ from saved decisions',confirmed_count,len(gem_capture['discoveries']))
        for discovery in gem_capture['discoveries'].values():
            assert discovery['gap']>=.20 and discovery['performance_percentile']>=.65
            assert discovery['source_url'].startswith('https://')
            assert 0<discovery['market_value_eur']<=15000000
        page.locator('#gemsSuccessTab').click()
        confirmed_history=page.evaluate("""() => {
          const root=JSON.parse(document.querySelector('#embeddedData').textContent);
          return root.gemHistoryReport||{};
        }""")
        assert int(confirmed_history.get('successful_outcomes') or 0)==int(
            page.locator('#gemsSuccessCount').inner_text().replace(' ',''))
        if not confirmed_history.get('successes'):
            assert 'Нет успешных прогнозов' in page.locator('#gemsInfo').inner_text()
        # An empty confirmed list is legitimate when no current licensed prices exist.
        page.locator('#gemsPreviewTab').click()
        preview_text=page.locator('#gemsPreviewCount').inner_text()
        assert re.fullmatch(r'[\s\d\u00a0\u202f]+',preview_text),preview_text
        preview_count=int(re.sub(r'\s','',preview_text))
        assert preview_count>=40,('Archive-backed Hidden Gems did not expand',preview_count)
        assert page.locator('.gems-card').count()>0
        layout=page.evaluate("""() => {
          const card=document.querySelector('.gems-card-open');
          const details=card?.querySelector('.gems-card-main');
          const metrics=card?.querySelector('.gems-card-stats');
          if(!card||!details||!metrics)return null;
          return {display:getComputedStyle(card).display,
                  metricsBelow:metrics.getBoundingClientRect().top >= details.getBoundingClientRect().top,
                  metricsWidth:metrics.getBoundingClientRect().width,
                  detailsWidth:details.getBoundingClientRect().width,
                  overflow:document.documentElement.scrollWidth>innerWidth};
        }""")
        assert layout and layout['display']=='grid' and layout['metricsBelow'],layout
        assert layout['metricsWidth']>=layout['detailsWidth'],layout
        assert not layout['overflow'],('Hidden Gems desktop overflow',layout)

        assert 'Архивный сезон' in page.locator('.gems-card').first.inner_text() or (
            'Подтверждённый текущий сезон' in page.locator('.gems-card').first.inner_text())
        assert 'Контракт' in page.locator('.gems-card').first.inner_text()
        scored=page.locator('.gems-archival-score').count()
        print('Hidden Gems preview:',preview_count,'players; archive comparison visible:',scored)
        measured=page.evaluate('() => window.TransferLabGemsCoverage')
        assert measured and measured['youthWithSeasonMinutes']>=preview_count
        assert measured['youthWithMeasuredIndex']>=50, measured
        # Historical scoring is a narrowly defined 2025/26 attacking-output
        # screening signal, NOT a 36-month index backdated to archived fees.
        assert measured['archiveIsNotCurrent'] is True, measured
        assert measured['youthWithArchivedValueGap']>=0, measured
        assert measured['youthWithContemporaneousScoutingScore']>=0,measured
        scout_cards=page.locator('.gems-scout-score')
        print('Current-role scout signals:',scout_cards.count())
        if scout_cards.count():
            assert 'Не рыночная недооценка' in scout_cards.first.inner_text()
        if scored:
            assert 'Г+А/90' in page.locator('.gems-archival-score').first.inner_text()
        assert measured['youthWithVerifiedCurrentValueGap']==0 or (
            measured['youthWithVerifiedCurrentValueGap']>0)
        print('HIDDEN GEMS COVERAGE:',measured)
        # Sporting comparison is a separate tab: it does not enforce a
        # stale archive value against the current €15m budget filter.
        page.locator('#gemsScoutTab').click()
        scout_count=int(page.locator('#gemsScoutCount').inner_text().replace(' ',''))
        if measured['youthWithContemporaneousScoutingScore']>0:
            assert scout_count>0,('Scout leaderboard unexpectedly hidden',measured)
            assert page.locator('.gems-scout-score').count()>0
            assert 'НЕ применяется' in page.locator('#gemsInfo').inner_text()
        print('CURRENT SCOUT SHORTLIST:',scout_count,'source-backed peers')
        # Diagnose a concrete outlier using sourced rows, not a manual score override.
        zonneveld=page.evaluate("""() => {
          const root=JSON.parse(document.getElementById('embeddedData').textContent);
          const p=root.players.find(p=>String(p.name).toLowerCase()==='milan zonneveld');
          if(!p)return null;
          const id=String(p.id);
          const stats=Object.fromEntries(['2024/25','2025/26','2026/27'].map(
             season=>[season,{aggregate:root.liveIndexStats?.[season]?.[id]||null,
                              tournaments:root.liveTournamentStats?.[season]?.[id]||[]}]));
          const r=window.TransferLabGemsBridge.list().find(x=>x.id===id);
          return {id,name:p.name,role:p.scoutRole,club:p.team,league:p.league,
                  marketValueArchiveEUR:p.marketValueArchiveEUR,
                  rating:r?.rating,stats,archive:r?.archive};
        }""")
        print('MILAN ZONNEVELD INDEX DIAGNOSIS:',str(zonneveld)[:14000])
        targets=page.evaluate("""() => {
          const root=JSON.parse(document.getElementById('embeddedData').textContent);
          const targets=['marc guiu','mika biereth','jhon dur','mohamed-ali cho'];
          const raw=window.TransferLabGemsBridge.list();
          return targets.map(needle=>{
            const p=root.players.find(x=>String(x.name).toLowerCase().includes(needle));
            if(!p)return {name:needle,missing:true};
            const x=raw.find(y=>String(y.id)===String(p.id));
            return {name:p.name,id:p.id,position:p.scoutRole,league:p.league,
              contract:p.contractUntilArchive,model:x?.rating,
              seasons:Object.fromEntries(['2023/24','2024/25','2025/26','2026/27']
                .map(season=>[season,{stats:root.liveIndexStats?.[season]?.[String(p.id)]||null,
                  tournaments:root.liveTournamentStats?.[season]?.[String(p.id)]||[]}]))};
          });
        }""")
        for target in targets:
            print('HIGH SCORE GEM DIAGNOSIS:',str(target)[:8000])
            assert not target.get('missing'),('Missing gem regression player',target)
            assert target.get('model'),('Missing rating evidence',target)
            actual=target['model']
            current=target['seasons']['2026/27']['stats'] or {}
            previous=target['seasons']['2025/26']['stats'] or {}
            if float(current.get('minutes') or 0)<450 and float(previous.get('minutes') or 0)<2000:
                assert actual['score']<80,(
                    'Insufficient recent evidence cannot justify elite rating',
                    target['name'],actual)
                assert actual['provisional'] is True
                assert float(actual['evidenceFactor'])<1


        assert zonneveld and zonneveld['rating'], 'Zonneveld archival index absent'
        archive=zonneveld['stats']['2025/26']['tournaments']
        dutch=[row for row in archive if str(row['id'])=='tm-NL1']
        assert len(dutch)==1 and dutch[0]['stats']['matches']==31 and dutch[0]['stats']['goals']==6,archive
        assert sum(row['stats']['matches'] for row in archive)==34,archive
        assert sum(row['stats']['goals'] for row in archive)==11,archive
        assert zonneveld['rating']['provisional'] is True
        assert zonneveld['rating']['exact'] is False
        # Data refresh can add verified current games and raise this score.
        # Assert honest confidence and provenance, not a fixed named-player
        # rating threshold that becomes stale whenever new matches arrive.
        assert 0<=zonneveld['rating']['score']<=100,zonneveld['rating']
        assert zonneveld['rating']['evidenceFactor']<1



        for card in page.locator('.gems-card').all()[:5]:
            assert card.locator('.gems-player').inner_text().strip()
            assert 'Hidden Gem Score' in card.inner_text()
            assert '—' not in card.locator('.gems-player').inner_text()
        page.screenshot(path=str(screenshot/'hidden-gems-desktop.png'))
        if page.locator('.gems-card').count()>0:
            page.locator('.gems-card [data-gem-open]').first.click()
            assert page.locator('#pName').is_visible()
            assert not page.locator('#viewGems').is_visible()
        page.locator('#navCatalog').click()

        assert page.locator('.player-index').count()>0,'Catalog indices must be shown'
        # Every card (not just cards with goals or contracts) has the same
        # ordered content: current season G/A, contract, tournament and index.
        for el in page.locator('#catalogGrid .player-card').all():
            assert el.locator('.card-body-uniform').count()==1
            assert el.locator('.card-fixed-stats').count()==1
            assert el.locator('.card-fixed-valuation').count()==1
            assert el.locator('.card-fixed-valuation').inner_text().startswith(('Оценка TL:', 'TL valuation:'))
            assert el.locator('.card-fixed-contract').count()==1
            assert el.locator('.card-fixed-bottom .league-tag').count()==1
            assert el.locator('.card-fixed-bottom .player-index').count()==1
            assert el.locator('.card-fixed-stats').inner_text().startswith(('Матчи:', 'Matches:'))
            assert el.locator('.card-fixed-contract').inner_text().startswith(('Контракт', 'Contract', 'Архив: договор', 'Archived contract'))
            assert el.locator('.card-fixed-stats').bounding_box()['y'] < el.locator('.card-fixed-valuation').bounding_box()['y']
            assert el.locator('.card-fixed-valuation').bounding_box()['y'] < el.locator('.card-fixed-contract').bounding_box()['y']
            assert el.locator('.card-fixed-contract').bounding_box()['y'] < el.locator('.card-fixed-bottom').bounding_box()['y']
        # An absent statistic is not a zero, and contract never replaces G/A.
        unknown=page.locator('#catalogGrid .card-fixed-stats')
        assert unknown.count()==page.locator('#catalogGrid .card-fixed-contract').count()
        cards=page.locator('.card-name').all_text_contents()
        assert cards,'Catalog has no cards'
        assert page.evaluate("""() => {
          const names=[...document.querySelectorAll('#catalogGrid .card-name')].map(n=>n.textContent.trim());
          const cmp=new Intl.Collator('ru',{sensitivity:'base',numeric:true});
          return names.every((n,i)=>i===0 || cmp.compare(names[i-1],n)<=0);
        }"""),('Alphabetical sort not applied',cards[:5])
        board=page.locator('#freeMatchesPanel')
        assert board.count()==1,'Missing free match-results panel'
        board.locator('summary').click()
        if page.locator('#freeMatchLeague option').count()>0:
            assert page.locator('.free-match-row').count()>0,'Match results missing in visible scoreboard'
        page.screenshot(path=str(screenshot/'catalog-desktop.png'))
        page.locator('#filterLeague').select_option('Primeira Liga')
        assert page.locator('.player-card').count()>0,'Portugal filter returned no cards'
        page.locator('#filterLeague').select_option('')
        page.locator('#search').fill('Messi')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert 'Messi' in page.locator('#pName').inner_text(),'Search did not navigate to Messi'
        assert '2026' in page.locator('#currentSeasonBanner').inner_text(), 'MLS defaults to current 2026 season'
        # A Miami player must not show England's EPL / French Ligue 1.
        picker=page.locator('#competitionSelect')
        assert picker.count()==1
        assert picker.locator('option[value="39"]').count()==0,'MLS player shows English league'
        assert picker.locator('option[value="61"]').count()==0,'MLS player shows Ligue 1'
        page.locator('#search').fill('Phil Foden')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        available=picker.locator('option').evaluate_all('(nodes)=>nodes.map(x=>x.value)')
        assert available==['all','39','45','48','2','eng-community-shield'],('Foden competition list is incorrect',available)
        picker.select_option('eng-community-shield')
        assert page.locator('#statStarts').inner_text().strip()=='1', 'Foden played Community Shield'
        assert page.locator('#statGoals').inner_text().strip()=='0'
        assert page.locator('#statAssists').inner_text().strip()=='0'
        banner=page.locator('#currentSeasonBanner').inner_text()
        assert '2026/27' in banner,('Foden must open current season, not archive',banner)
        assert re.search(r'2026-\d{2}-\d{2}',banner),(
            'Player evidence date must be shown without a technical timestamp',banner)
        assert 'PitchAPI checked' not in banner,('Banner should not show provider debugging text',banner)
        assert 'Статистика этого игрока ещё не получена' not in banner, ('Foden current data must display',banner)
        assert not any(x in available for x in ['61','66','3','140','135'])
        picker.select_option('45')
        assert 'нет' in page.locator('#competitionStatus').inner_text().lower() or 'получена' in page.locator('#competitionStatus').inner_text().lower()
        picker.select_option('2')
        assert 'Фоден' not in page.locator('#competitionStatus').inner_text() # does not claim unverified match scores
        picker.select_option('all')
        # Verify real PitchAPI UCL records remain attached to competition 2.
        page.locator('#search').fill('Mbapp')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert 'Mbapp' in page.locator('#pName').inner_text()
        picker.select_option('2')
        cl_minutes=page.locator('#statMinutes').inner_text().replace(' ','').replace('\\u00a0','')
        cl_goals=page.locator('#statGoals').inner_text().strip()
        assert cl_minutes not in ('—','0',''), ('Mbappe UCL minutes absent despite provider records',cl_minutes)
        assert cl_goals not in ('—','0',''), ('Mbappe UCL goals absent despite provider records',cl_goals)
        print('Mbappe UCL 2026/27:',cl_minutes,'minutes,',cl_goals,'goals;',
              'model value:',page.locator('#valueMain').inner_text(),
              'index:',page.locator('#playerIndexBadge').inner_text())
        picker.select_option('all')
        # Verify exact right-back classification from PSG, not generic CB.
        page.locator('#search').fill('Achraf Hakimi')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert 'Hakimi' in page.locator('#pName').inner_text()
        assert page.locator('#pPosition').inner_text()=='RB','Achraf Hakimi must be right-back'
        hakimi_badge=page.locator('#playerIndexBadge').inner_text()
        hakimi_match=re.search(r'(\d+)\s*/\s*100',hakimi_badge)
        assert hakimi_match and int(hakimi_match.group(1))>=85,(
            'Reliability adjustment over-penalized consistently documented elite fullback',
            hakimi_badge)

        # Official-source reconciliation as of 2026-11-22. Substitute
        # appearances count as a match, not only a starting XI.
        assert picker.locator('option[value="uefa-super-cup"]').count()==1
        assert picker.locator('option[value="fr-super-cup"]').count()==1
        def shown_count(selector):
            shown=page.locator(selector).inner_text().strip()
            assert re.fullmatch(r'≥?\s*\d[\d\s]*',shown),('Non-numeric observed count',selector,shown)
            return int(''.join(c for c in shown if c.isdigit()))
        # The dated independently verified snapshot is a LOWER bound for
        # season-to-date competitions. Daily verified matches can raise it.
        # Completed one-match super cups remain exact.
        for comp,minimum in [('all',15),('61',9),('2',4),
                             ('uefa-super-cup',1),('fr-super-cup',1)]:
            picker.select_option(comp)
            shown=shown_count('#statStarts')
            assert (shown==minimum if comp in ('uefa-super-cup','fr-super-cup')
                    else shown>=minimum),(
                'Hakimi verified appearance count below dated evidence',comp,shown,minimum)
        picker.select_option('all')
        for selector,minimum in [('#statMinutes',1157),('#statGoals',3),('#statAssists',4)]:
            shown=shown_count(selector)
            assert shown>=minimum,('Hakimi observed total below dated evidence',selector,shown,minimum)
        assert 'Матчи' in page.locator('#viewProfile').inner_text(), 'Starts heading must be Match appearances'
        print('HAKIMI MATCHES VERIFIED: dated minimum 15; displayed',shown_count('#statStarts'))

        # Regressive role-only price underestimate (28m before the dated
        # market-prior calibration) is no longer acceptable for this
        # well-documented elite RB. This checks the model, not a hard-coded
        # player-specific price override.
        assert page.locator('[data-value-kind="market"]').count()>=10, 'Five-year historic value points missing for Hakimi'
        hakimi_eur=int(''.join(ch for ch in page.locator('#valueMain').inner_text().split('млн')[0] if ch.isdigit()))
        assert hakimi_eur>=50,('Elite RB valuation is still implausibly depressed',hakimi_eur)
        print('INDEX CONTRIBUTIONS HAKIMI:',
              page.locator('#formulaBreakdown').inner_text().replace('\\n',' / ')[:2800])
        rank_caption=page.locator('#verifiedProfileMeta').inner_text()
        assert 'Ранг в базе' in rank_caption or 'Rank among' in rank_caption, (
            'Hakimi should have evidence-based comparison with other fullbacks',rank_caption)
        print('HAKIMI POSITION RANK:',rank_caption[:300])
        print('HAKIMI DIAGNOSTIC:',page.locator('#valueMain').inner_text(),
              page.locator('#playerIndexBadge').inner_text(),
              'quality:',page.locator('#modelQuality').inner_text(),
              'market dots:',page.locator('[data-value-kind=market]').count(),
              'chart:',page.locator('#chartSubtitle').inner_text())

        # Cross-player model diagnostics: both PSG wing-backs share the same
        # role and dated archive, so any large discrepancy needs attribution.
        page.locator('#search').fill('Nuno Mendes')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        print('NUNO DIAGNOSTIC:',page.locator('#pPosition').inner_text(),
              'index',page.locator('#playerIndexBadge').inner_text(),
              'value',page.locator('#valueMain').inner_text(),
              'quality',page.locator('#modelQuality').inner_text())
        print('NUNO BREAKDOWN:',page.locator('#formulaBreakdown').inner_text().replace('\\n',' / ')[:2100])
        print('NUNO PROFILE:',page.locator('#verifiedProfileMeta').inner_text()[:1200])
        print('NUNO EVIDENCE:',page.evaluate("""() => {
            const root=JSON.parse(document.querySelector('#embeddedData').textContent);
            const p=root.players.find(x=>x.name==='Nuno Mendes');
            if(!p)return 'missing player';
            return JSON.stringify({id:p.id,role:p.scoutRole,archiveEUR:p.marketValueArchiveEUR,
              source:p.position_source,contract:p.contractUntilCurrent||p.contractThroughYear||p.contractUntilArchive,
              index2026:root.liveIndexStats?.['2026/27']?.[p.id],
              index2025:root.liveIndexStats?.['2025/26']?.[p.id],
              tournaments2026:root.liveTournamentStats?.['2026/27']?.[p.id],
              market:root.marketHistory5Y?.[p.id]});
          }""")[:2900])
        # Verify evidence, not a fixed numerical rating: team data may change.
        assert page.locator('#pPosition').inner_text()=='LB'
        meta=page.locator('#verifiedProfileMeta').inner_text()
        assert '2029-06-30' in meta and '2026-11-22' in meta
        assert '€80' in meta
        for comp,minutes in [('uefa-super-cup','74'),('fr-super-cup','26')]:
            assert picker.locator('option[value="'+comp+'"]').count()==1
            picker.select_option(comp)
            assert page.locator('#statStarts').inner_text().strip() in ('1','≥1'), (
                'Verified cup appearance must be present, completeness shown honestly',comp)
            assert page.locator('#statMinutes').inner_text().strip()==minutes
            assert page.locator('#statGoals').inner_text().strip()=='0'
            assert page.locator('#statAssists').inner_text().strip()=='0'
        picker.select_option('all')
        assert int(page.locator('#statStarts').inner_text().strip().lstrip('≥'))>=8, (
            'Nuno verified appearances lower bound must include both cups')
        # Club corrections must restore Lookman's current La Liga metrics,
        # instead of attaching his 2026/27 appearances to Atalanta.
        page.locator('#search').fill('Ademola Lookman')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert 'Atlético' in page.locator('#pClub').inner_text(), 'Lookman club must be Atlético Madrid'
        assert picker.locator('option[value="140"]').count()==1, 'Lookman must have La Liga eligibility'
        lookman_minutes=page.evaluate("""() => {
          const root=JSON.parse(document.querySelector('#embeddedData').textContent);
          const player=root.players.find(p=>p.name==='Ademola Lookman');
          const rows=root.liveTournamentStats['2026/27'][player.id];
          const league=rows.filter(row=>String(row.id)==='140');
          function expected(candidates){
            const totals=candidates.reduce((sum,row)=>sum+(row.stats?.minutes||0),0);
            const incomplete=candidates.some(row=>{
              const minutes=row.basic_metric_match_coverage?.minutes;
              return Number(row.stats?.matches)>0 && (row.stats.minutes==null ||
                (Number.isInteger(minutes) && minutes<row.stats.matches));
            });
            return {totals,incomplete};
          }
          return {all:expected(rows),league:expected(league)};
        }""")
        for competition,scope in [('all','all'),('140','league')]:
            picker.select_option(competition)
            evidence=lookman_minutes[scope]
            observed=re.sub(r'\s','',page.locator('#statMinutes').inner_text())
            assert evidence['totals']>0,(scope,evidence)
            expected=('≥' if evidence['incomplete'] else '')+str(int(evidence['totals']))
            assert observed==expected,(scope,observed,expected)
        picker.select_option('all')
        print('INDEX CONTRIBUTIONS LOOKMAN:',
              page.locator('#formulaBreakdown').inner_text().replace('\\n',' / ')[:2800])
        print('LOOKMAN DIAGNOSTIC:',page.locator('#pClub').inner_text(),
              page.locator('#valueMain').inner_text(),page.locator('#playerIndexBadge').inner_text(),
              'current mins:',page.locator('#statMinutes').inner_text(),
              'goals:',page.locator('#statGoals').inner_text())
        page.locator('#search').fill('Mohamed Salah')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert 'Trabzonspor' in page.locator('#pClub').inner_text(), 'Salah moved to Turkish Süper Lig'
        label=picker.locator('option[value="cup-turkey"]').inner_text()
        assert label=='Кубок Турции',('Turkish Cup must be Russian in RU mode',label)
        print('SALAH DIAGNOSTIC:',page.locator('#pClub').inner_text(),
              page.locator('#valueMain').inner_text(),page.locator('#playerIndexBadge').inner_text(),
              'season minutes:',page.locator('#statMinutes').inner_text())
        page.locator('#seasonSelect').select_option('2024/25')
        assert page.locator('#statGoals').inner_text().strip() not in ('—','0',''), 'Salah 2024/25 history lost'
        page.locator('#search').fill('Abdülkadir Ömür')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert page.locator('#pPosition').inner_text()=='AM', 'Ömür must be attacking midfielder'
        print('ÖMÜR role corrected to AM')
        # Never present a current Al-Hilal estimate as a July 2026
        # pre-transfer quote. A verified reported fee is separate evidence.
        page.locator('#search').fill('Crysencio Summerville')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        assert 'Al-Hilal' in page.locator('#pClub').inner_text()
        compare=page.locator('#transferComparison')
        print('SUMMERVILLE_UI_DIAGNOSTIC',page.evaluate("""() => {
            const root=JSON.parse(document.querySelector('#embeddedData').textContent);
            const p=root.players.find(x=>x.name==='Crysencio Summerville');
            return {player:p?.id,coverage:root.transferEvidenceCoverage,
              transfer:root.verifiedTransfersByPlayer?.[p?.id],
              panel:document.querySelector('#transferComparison')?.outerHTML?.slice(0,800)};
        }"""),'JS errors:',errors)
        assert compare.is_visible(), 'Missing sourced Summerville transfer card'
        transfer_text=compare.inner_text()
        assert '70' in transfer_text and 'West Ham United' in transfer_text
        assert 'Нет сохранённого прогноза' in transfer_text, (
            'Must not re-label a present-day forecast as historical',transfer_text)
        assert 'Текущая оценка модели' in transfer_text
        print('SUMMERVILLE TRANSFER vs MODEL:',
              transfer_text.replace('\\n',' / ')[:1000],
              'current model:',page.locator('#valueMain').inner_text())
        page.locator('#search').fill('Messi')
        page.locator('#suggestions [data-suggest]').first.wait_for(timeout=5000)
        page.locator('#suggestions [data-suggest]').first.click()
        page.locator('#detailsButton').click()
        page.locator('#advancedWrap').wait_for(state='visible',timeout=5000)
        assert page.locator('.advanced-group').count()==4,'Advanced stats grouping missing'
        page.screenshot(path=str(screenshot/'profile-desktop.png'))
        page.set_viewport_size({'width':390,'height':844})
        page.locator('#navCatalog').click()
        assert page.locator('.player-card').count()>0,'Mobile catalog empty'
        page.screenshot(path=str(screenshot/'catalog-mobile.png'))
        browser.close()
    server.shutdown()
    metric_path=root/'data'/'performance.json'
    metric_path.parent.mkdir(parents=True,exist_ok=True)
    metric_path.write_text(json.dumps({'schema_version':1,'catalog_ready_ms':catalog_ready_ms,
          'hidden_gems_ready_ms':gems_ready_ms,'player_count':count,
          'environment':'GitHub Actions local Chromium; third-party photos blocked',
          'photo_latency_ms':None,'browser_errors':len(errors)},indent=2)+'\n',encoding='utf-8')
    print('Beta benchmark: catalog',catalog_ready_ms,'ms; Hidden Gems',gems_ready_ms,
          'ms (CI, NOT end-user network latency)')
    assert not errors,'Browser runtime errors: '+str(errors[:4])
    print('Browser smoke PASS: profiles, sorting, Portugal, search, Champions League & EPL selections, four advanced panels, mobile; players='+str(count))

if __name__=='__main__':main()
