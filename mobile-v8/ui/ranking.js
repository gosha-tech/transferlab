// One order for static leaderboards, in-page results and worker pages.
;(function (root) {
  // Amounts are in millions internally. Unqualified small decimals keep
  // the original million-euro input convention. Plain 5+ digit integers
  // and currency-only inputs are read as euros.
  function amount(raw){
    let s=String(raw??'').trim().toLowerCase()
    const eur=/^(?:€|eur)\s*|\s*(?:€|eur|евро)$/iu.test(s)
    s=s.replace(/^(?:€|eur)\s*|\s*(?:€|eur|евро)$/giu,'').trim()
    const suffix=s.match(/\s*(тысяч(?:а|и)?|тыс\.?|[kк]|млн\.?|миллион(?:а|ов)?|[mм])$/iu)?.[1]
    if(suffix)s=s.slice(0,-suffix.length).trim()
    if(/^[1-9]\d{0,2}(?:[ \u00a0\u202f]\d{3})+$/u.test(s))s=s.replace(/\s/g,'')
    if(!suffix&&/^[1-9]\d{0,2}(?:,\d{3})+$/.test(s))s=s.replaceAll(',','')
    s=s.replace(',','.').replace(/^\./,'0.')
    if(!/^\d{1,10}(?:\.\d{1,6})?$/.test(s))return null
    const factor=suffix?(/^(тыс|k|к)/iu.test(suffix)?1000:1e6):eur||s.length>=5&&!s.includes('.')?1:1e6
    const value=Number(s)*factor
    return value>=1&&value<1e10&&Math.abs(value-Math.round(value))<.00001?Math.round(value)/1e6:null
  }
  const type=r=>r[13]?.type||'model'
  const grade=r=>r[6]??r[13]?.grade
  const price=r=>r[7]??r[13]?.value
  function accepted(r,coverage){
    if(!coverage)return true
    if(coverage==='priced')return r[6]!=null
    if(coverage==='projected')return r[6]!=null&&type(r)!=='model'
    return type(r)===coverage
  }
  function compare(column=6, direction='desc') {
    const key=Number(column), sign=direction==='asc' ? 1 : -1
    return (a,b)=>{
      if((key===6||key===7)&&type(a)==='group'&&type(b)==='group'){
        return sign*((key===6?grade(a)-grade(b):price(a)-price(b)))||a[1].localeCompare(b[1])
      }
      const x=a[key], y=b[key]
      if ((x==null)!==(y==null)) return x==null ? 1 : -1
      if (x!==y) return sign*(x<y ? -1 : 1)
      // Keep ties stable, including when a filter or page size changes.
      return (b[6]??-1)-(a[6]??-1) || (b[8]??-1)-(a[8]??-1) ||
        (a[1]===b[1] ? (a[0]===b[0]?0:a[0]<b[0]?-1:1) : a[1]<b[1]?-1:1)
    }
  }
  const fold=s=>String(s).normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase()
    .replace(/ø/g,'o').replace(/ł/g,'l').replace(/ß/g,'ss').replace(/[^\p{L}\p{N}]+/gu,' ').trim()
  // Only apply phonetic matching to Cyrillic input. Latin fragments, IDs
  // and one-letter searches keep their exact ordering and matching rules.
  const sound=s=>s.replace(/sch|shch/g,'sh').replace(/ph/g,'f').replace(/kh/g,'h')
    .replace(/tz/g,'ts').replace(/ck|qu/g,'k').replace(/c(?=[iey])/g,'s')
    .replace(/c(?!h)/g,'k').replace(/w/g,'v').replace(/ou/g,'u')
    .replace(/[yj]/g,'i').replace(/([a-z])\1+/g,'$1')
  let previous,terms
  function hit(q,name,club){
    if(!q)return true
    if(q.length===1)return name.split(' ').some(w=>w.startsWith(q))
    if(name.includes(q)||club.includes(q))return true
    if(!q.includes(' ')&&!q.includes('~'))return false
    // Compile the different spellings once per query, not for every row.
    if(previous!==q){
      previous=q
      terms=q.split(' ').map(word=>word.split('~'))
    }
    const parts=(name+' '+club).split(' ')
    return terms.every(([token,phonetic,...alternatives])=>parts.some(w=>
      w.startsWith(token)||alternatives.includes(w)||phonetic&&sound(w).startsWith(phonetic)))
  }
  function matches(r,q,f,name=fold(r[1]),club=fold(r[2])) {
    // A single initial matches given names or surnames, then TL Index
    // decides ordering even if an apostrophe created a one-letter token.
    return (hit(q,name,club)||r[0]===f.q) &&
      accepted(r,f.coverage)&&(!f.played||r[8]>0&&!r[0].startsWith('mls26-'))&&(!f.role||r[4]===f.role)&&(!f.league||(f.league==='@MLS'?r[0].startsWith('mls26-'):r[3]===f.league))&&
      (!f.age||r[5]!=null&&r[5]<=+f.age)&&(!f.price||(r[7]!=null||f.coverage==='group')&&price(r)<=(f.budget??amount(f.price)??-1))&&
      (!f.minutes||r[8]!=null&&r[8]>=+f.minutes)&&(!f.rated||r[6]!=null)
  }
  // Common Cyrillic names, followed by transliteration for other queries.
  const aliases=new Map(Object.entries({
    'райя':'raya','рая':'raya','райа':'raya','рейя':'raya','рай':'raya','давид':'david',
    'жоан':'joan','доан гарсия':'joan garcia','гарсия':'garcia','гарсиа':'garcia','хоан':'joan',
    'алисон':'alisson','алиссон':'alisson','али':'alisson','бекер':'becker','беккер':'becker',
    'келлехер':'kelleher','келехер':'kelleher','вербрюгген':'verbruggen','вербругген':'verbruggen',
    'вирц':'wirtz','виртц':'wirtz','флориан':'florian','мбаппе':'mbappe','килиан':'kylian',
    'холланд':'haaland','холанд':'haaland','халанд':'haaland','холанн':'haaland','эрлинг':'erling',
    'фоден':'foden','фил':'phil','ямаль':'yamal','ламин':'lamine','кейн':'kane','харри':'harry',
    'гарри':'harry','салах':'salah','собослаи':'szoboszlai','гравенберх':'gravenberch','ньони':'nyoni',
    'ван дейк':'van dijk','ван дайк':'van dijk','дуэ':'doue','гюлер':'guler','исак':'isak',
    'экитике':'ekitike','гакпо':'gakpo','олисе':'olise',
    'гирасси':'guirassy','серу':'serhou','грифо':'grifo','шик':'schick','патрик':'patrik','сорлот':'sorloth','серлот':'sorloth','олис':'olise',
    'шерки':'cherki','черки':'cherki','райан':'rayan','раян':'rayan','олизе':'olise','доннарумма':'donnarumma','куртуа':'courtois','беллингем':'bellingham',
    'сака':'saka','букайо':'bukayo','букаё':'bukayo','месси':'messi','майами':'miami','мюллер':'muller','ливерпуль':'liverpool','ливер':'liverpool','арсенал':'arsenal',
    'барселона':'barcelona','барса':'barcelona','реал':'real','мадрид':'madrid','брентфорд':'brentford',
    'брайтон':'brighton','манчестер':'manchester','сити':'city','ман сити':'manchester city','мс':'manchester city',
    'мю':'manchester united','юнайтед':'united','бавария':'bayern','челси':'chelsea','псж':'paris saint germain',
    'вирджил':'virgil','вирджилл':'virgil','виргил':'virgil','верджил':'virgil','ввд':'van dijk',
    'дейк':'dijk','дайк':'dijk','ван':'van','вандейк':'van dijk','вандайк':'van dijk',
    'доан':'joan','барт':'bart','дэвид':'david','дехеа':'de gea','гвардиол':'gvardiol',
    'райэн':'ryan','райан гравенберх':'ryan gravenberch','рьян':'ryan','верджилл':'virgil',
    'жаке':'jacquet','жереми':'jeremy','фримпонг':'frimpong','жереми фримпонг':'jeremie frimpong',
    'баркола':'barcola','гомес':'gomez','джо':'joe','керкез':'kerkez','керкес':'kerkez',
    'джованни':'giovanni','леони':'leoni','араухо':'araujo','рональд':'ronald','эндо':'endo',
    'нгуомоха':'ngumoha','нгумоха':'ngumoha','рио':'rio','кумас':'koumas','киеза':'chiesa',
    'цимикас':'tsimikas','брадли':'bradley','конор':'conor','георги':'giorgi','мамардашвили':'mamardashvili',
    'александр':'alexander','александер исак':'alexander isak','маккалистер':'mac allister','макалистер':'mac allister',
    'конате':'konate','рафиня':'raphinha','виктор':'viktor','кобель':'kobel','грегор':'gregor',
    'тибо':'thibaut','джанлуиджи':'gianluigi','эмилиано':'emiliano','мартинес':'martinez',
    'бруну':'bruno','бруно':'bruno','фернандеш':'fernandes','фернандес':'fernandez',
    'луис':'luis','диас':'diaz','лаутаро':'lautaro','усман':'ousmane','меньян':'maignan','майк':'mike',
    'ашраф':'achraf','хакими':'hakimi','гримальдо':'grimaldo','альварес':'alvarez','хулиан':'julian',
    'траффорд':'trafford','джеймс':'james','гюллер':'guler','арда':'arda','арсен':'arsen',
    'мендеш':'mendes','нуну':'nuno','жорж':'georges','сорлотт':'sorloth','гриффо':'grifo',
    'лондонский арсенал':'arsenal','боруссия дортмунд':'dortmund','тоттенхем':'tottenham','вулверхэмптон':'wolves',
    'вест хэм':'west ham','лестер':'leicester','ноттингем':'nottingham','вильярреал':'villarreal',
    'лацио':'lazio','рома':'roma','байер леверкузен':'leverkusen','лион':'lyon','монако':'monaco',
    'борнмут':'bournemouth','эвертон':'everton','лидс':'leeds','фулхэм':'fulham','аталанта':'atalanta',
    'ман юнайтед':'manchester united','манчестер сити':'manchester city',
    'интер майами':'inter miami','бавария мюнхен':'bayern','атлетико мадрид':'atletico',

    'холланн':'haaland','холан':'haalan','мбапе':'mbappe','мбап':'mbap',
    'вирт':'wirt','вирс':'wirtz','вирц фло':'florian wirtz','фло':'flo',
    'мохаммед':'mohamed','мохамед':'mohamed','мо':'mo','салаха':'salah',
    'доминик':'dominik','собослай':'szoboszlai','собо':'szoboszlai',
    'хьюго':'hugo','уго':'hugo','экитикэ':'ekitike','трей':'trey','коди':'cody','брэдли':'bradley',
    'макаллистер':'mac allister','мак':'mac','аллистер':'allister','алексис':'alexis',
    'трент':'trent','александер':'alexander','арнольд':'arnold','роналду':'ronaldo',
    'криштиану':'cristiano','винисиус':'vinicius','жуниор':'junior','лионель':'lionel',
    'джуд':'jude','джамал':'jamal','мусиала':'musiala','вальверде':'valverde',
    'майкл':'michael','деклан':'declan','райс':'rice','дембеле':'dembele','рафинья':'raphinha',
    'дезире':'desire','педри':'pedri','пальмер':'palmer','палмер':'palmer','коул':'cole',
    'дьекереш':'gyokeres','гьокереш':'gyokeres','кварацхелия':'kvaratskhelia','хвича':'khvicha',
    'пари':'paris','ман':'manchester','манчестер юнайтед':'manchester united',
    'атлетико':'atletico','ювентус':'juventus','наполи':'napoli','марсель':'marseille',
    'лондон':'london','дортмунд':'dortmund','боруссия':'borussia','байер':'bayer','мюнхен':'munchen',
    'вилла':'villa','ньюкасл':'newcastle','лфк':'liverpool','бенфика':'benfica','аякс':'ajax',
    'интер':'inter','милан':'milan','тоттенхэм':'tottenham','зенит':'zenit','динамо':'dinamo','спартак':'spartak'
  }).map(([k,v])=>[fold(k),v]))
  const letters='a b v g d e zh z i k l m n o p r s t u f kh ts ch sh shch - y - e yu ya'.split(' ')
  const alphabet=[...'абвгдежзиклмнопрстуфхцчшщъыьэюя']
  const translit=new Map(alphabet.map((c,i)=>[c,letters[i]==='-'?'':letters[i]]))
  const prefixes=new Map()
  for(const [word,spelling] of aliases){
    if(word.includes(' ')||spelling.includes(' '))continue
    for(let i=2;i<word.length;i++){
      const key=word.slice(0,i)
      if(!prefixes.has(key))prefixes.set(key,new Set())
      prefixes.get(key).add(spelling)
    }
  }
  function query(str=''){
    const q=fold(str)
    if(!/[а-я]/.test(q))return q
    return aliases.get(q) || q.split(' ').map(s=>{
      if(aliases.has(s))return aliases.get(s)
      const token=s.replace(/[а-я]/g,c=>translit.get(c)??c)
      if(!token)return s
      if(!/[а-я]/.test(s)||token.length<2)return token
      const extra=prefixes.get(s)
      if(!extra&&token.length<3)return token
      return [token,token.length>=3?sound(token):'',...extra||[]].join('~')
    }).join(' ')
  }
  function engine(rows){
    const all=[...rows].sort(compare()).map(row=>({row,name:fold(row[1]),club:fold(row[2])}))
    const unique=i=>[...new Set(all.map(x=>x.row[i]).filter(Boolean))].sort()
    const roles=unique(4),leagues=unique(3)
    return m=>{
      if(m.type==='options')return {id:m.id,roles,leagues}
      const q=query(m.q),f=m.filters||{q:m.q}
      const list=all.filter(x=>matches(x.row,q,f,x.name,x.club))
      if(f.sort&&(f.sort!=='6'||f.direction==='asc')){
        const byColumn=compare(f.sort,f.direction)
        list.sort((a,b)=>byColumn(a.row,b.row))
      }else if(q.length>1&&!m.filters){
        // Relevance applies to suggestions only. All tables keep numeric order.
        // A single first or last name is ambiguous. Keep the highest index
        // first among complete word matches, including one-word names.
        const rank=x=>x.row[0]===m.q?0:
          (x.name===q||x.name.endsWith(' '+q)||x.name.startsWith(q+' '))?1:
          x.name.startsWith(q)?2:x.name.includes(q)?3:4
        list.sort((a,b)=>rank(a)-rank(b))
      }
      const start=m.start||0
      return {id:m.id,total:list.length,rows:list.slice(start,start+(m.limit||6)).map(x=>x.row)}
    }
  }
  const api={accepted,type,price,grade,amount,compare,fold,query,matches,hit,engine}
  if(typeof module==='object')module.exports=api
  else root.TLRanking=api
})(globalThis)
