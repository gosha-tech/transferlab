"""Place the comparison tool inside the existing player profile."""
import json
from pathlib import Path

from player_competitions import DOMESTIC, archive_competition_id


def inject_statistical_twins(html):
    league_ids={records[0][0] for records in DOMESTIC.values()}
    domestic=sorted(league_ids|{archive_competition_id(league) for league in league_ids})
    script=(Path(__file__).resolve().parents[1]/'assets/statistical_twins.js').read_text(encoding='utf-8')
    markup='<details id="statisticalTwins" class="profile-source-details twins-panel"><summary>Statistical Twins</summary><div></div></details>'
    insertions=(
        ('<div class="stat-grid"><div><small data-i="starts">',markup,False),
        ('  function renderProfile(){','  const twinsDomesticIds=new Set('+json.dumps(domestic)+');\n'+script+'\n',False),
        ('renderTournamentSelector(p);renderVerifiedProfileMeta(p);','renderTwinsProfile(p);',True),
    )
    for marker,content,after in insertions:
        if html.count(marker)!=1:
            raise RuntimeError('Unique Statistical Twins profile anchor missing')
        html=html.replace(marker,marker+content if after else content+marker,1)
    return html
