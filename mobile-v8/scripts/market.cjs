'use strict'
// Separately sourced, dated observations of Transfermarkt values. Keys are
// verified TM profile numbers or an explicit local ID and birth date pair.
const champ='https://www.championat.com/football/'
const reports=[
 ['2026-07-22',champ+'news-6555400-transfermarkt-nazval-samyh-dorogih-igrokov-mira-posle-chm-2026.html',{
   418560:220,937958:220,342229:200,566723:170,581678:160,683840:140,
   371998:140,487469:140,670681:140,357662:120
 }],
 ['2026-10-07','https://football24.ru/allnews/england/apl-premier-league/300249-transfermarkt-sostavil-rejting-samyh-podeshevevshih-i-podorozhavshih-igrokov-apl.html',{598577:85}],
 ['2026-12-15',champ+'news-6741708-chetyre-igroka-barsy-i-pyat-iz-reala-v-top-10-samyh-dorogih-v-la-lige-transfermarkt.html',{
   937958:250,581678:200,342229:200,683840:150,861410:120,636703:120,
   1390649:120,576024:110,371998:110,962110:100
 }],
 ['2026-12-15','https://amp.rbc.ru/rbcnews/sport/15/12/2026/6b212cf1e3f7c72845e21300',{566723:200}],
 ['2026-12-17',champ+'news-6744098-virc-isak-i-buaddi-voshli-v-top-16-samyh-dorogih-igrokov-apl-po-versii-transfermarkt.html',{
   418560:220,357662:120,567576:120,648195:120,503743:120,607223:110,
   598577:100,349066:100,1097139:100,495666:100,451276:100,708265:100,
   'tl:475168:2001-09-26':100,687626:100,433177:100,568177:100
 }],
 ['2026-12-17','https://www.championat.ru/football/news-6744116-futbolist-liverpulya-ngumoa-stal-samym-podorozhavshim-igrokom-apl-po-versii-transfermarkt.html',{
   1108466:75,1108475:25,984096:45,1045123:35,1005583:30,679423:55,
   'tl:tm-player-1012564:2006-08-03':75,1226357:35,1049020:15
 }]
]
function observations(p,archive,stamp){
 const tm=p.source_url?.match(/^https:\/\/(?:www\.)?transfermarkt\.[a-z.]+\/.*\/spieler\/(\d+)\/?$/i)?.[1]
 const local='tl:'+p.id+':'+p.birth
 const history=archive.slice(), links={}
 for(const [date,url,prices] of reports){
   const v=prices[tm]??prices[local]
   if(!v||date>stamp.slice(0,10))continue
   const existing=history.find(pt=>pt[0]===date)
   if(existing&&existing[1]!==v)throw Error('Conflicting market observation '+p.id+' '+date)
   if(!existing)history.push([date,v])
   links[date]=url
 }
 if(!Object.keys(links).length)return {history}
 history.sort((a,b)=>a[0].localeCompare(b[0]))
 return {history,marketSources:links}
}
module.exports={observations,reports}
