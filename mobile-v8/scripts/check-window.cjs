'use strict'
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm')
const TLRanking=require('../dist/ranking.js')
const meta=require('../dist/overview.json'), rows=require('../dist/index.json'), windowArchive=require('../dist/window.json')
const find=TLRanking.engine(rows)
const ctx={TLRanking,URL,Date:class extends Date{static now(){return Date.parse('2027-01-15T10:00:00Z')}}}
vm.runInNewContext(fs.readFileSync('dist/january.js','utf8')+'\nthis.api={January,LocalTransfer}',ctx)
const {January,LocalTransfer}=ctx.api
const filter=(f={})=>find({filters:f,limit:rows.length}).rows
const priced=rows.filter(r=>r[7]!=null&&r[7]<=.8)
const active=filter({price:'800 000',played:true})
assert(active.every(r=>r[8]>0&&!r[0].startsWith('mls26-')&&r[7]<=.8))
assert.equal(filter({played:true}).length,meta.liveCoverage.active)
assert.equal(filter({price:'800к',coverage:'model'}).length,priced.filter(r=>!r[13]).length)
assert.equal(new Set(rows.map(r=>r[0])).size,Object.keys(windowArchive.players).length)
for(const [coverage,n] of Object.entries(meta.breakdown)){
 const selected=filter({coverage})
 assert.equal(selected.length,n)
 assert(selected.every(r=>TLRanking.type(r)===coverage))
 for(const sort of ['6','7'])for(const direction of ['asc','desc']){
   const sorted=filter({sort,direction,coverage})
   assert(sorted.every((r,i)=>!i||TLRanking.compare(sort,direction)(sorted[i-1],r)<=0))
 }
}
for(const r of rows){
 assert(windowArchive.players[r[0]])
 assert(TLRanking.price(r)>0&&Number.isFinite(TLRanking.price(r)))
 assert(Number.isInteger(TLRanking.grade(r))&&TLRanking.grade(r)>0&&TLRanking.grade(r)<100)
}
for(const s of ['0.8','0,8','800к','800тысяч','800K','800 тыс. €','€800 000','800000','800,000','0,8 млн','€0.8m']){
 assert.equal(January.numeric(s),.8,s)
 const t=filter({price:s})
 assert.equal(t.length,priced.length)
 assert(t.every(r=>r[7]>0&&r[7]<=.8))
}
for(const [s,u] of [['800','k'],['0,8','m'],['800000','€']])assert.equal(January.numeric(s,u),.8)
for(const x of ['bad','-31','-1k','0','1e3','800.23.4','20k€junk','1e+6','€',NaN,'0,000000003','2,foo'])assert.equal(January.numeric(x),null)
const player=windowArchive.players['seed-0001'],deal={fee:.8,kind:'fixed',to:'Club',date:'2027-01-01',link:'https://example.org/'}
assert(January.valid(deal))
assert(!January.valid({...deal,link:''}))
assert(!January.valid({...deal,link:'javascript:0'}))
assert(!January.valid({...deal,date:'2027-01-16'}))
const diff=overrides=>January.diff(player,{...deal,...overrides},windowArchive.cutoff)
assert(diff({}).eligible)
assert.equal(diff({}).delta,.8-player.value)
assert(!diff({date:windowArchive.cutoff}).eligible)
assert(!diff({kind:'reported'}).eligible)
assert(!diff({kind:'loan',fee:null}).eligible)
assert(!January.diff(Object.values(windowArchive.players).find(p=>p.basis==='peers'),deal,windowArchive.cutoff).eligible)
const csv=January.ratingsCsv(rows,meta.stamp.slice(0,10))
assert.equal(csv.split('\r\n').length,rows.length+1)
assert(csv.includes('"255002365"')||!meta.stamp.startsWith('2026-12-28'))
assert(csv.includes('"group";"";"";'))
assert(January.dump(windowArchive,new Map([['seed-0001',deal]]),true).includes('"800000"'))
assert(January.ratingsCsv([rows[0].with(1,'=1+1')],'date').includes("'=1+1"))
const known=new Set(rows.map(r=>r[0]))
const file={format:'TransferLab-local-1',favorites:['seed-0001','no-such-player','seed-0001'],compare:['494595'],deals:{'seed-0001':deal}}
const clean=LocalTransfer.prepared(JSON.parse(JSON.stringify(file)),known)
assert.equal(clean.favorites.length,1)
assert.throws(()=>LocalTransfer.prepared({...file,format:'unknown'},known))
assert.throws(()=>LocalTransfer.prepared({...file,deals:{'seed-0001':{...deal,link:'http://example.org/'}}},known))
const existing={...file,favorites:['494595'],compare:['seed-0001'],deals:{'seed-0001':{...deal,fee:3}}}
const merged=LocalTransfer.merge(existing,clean)
assert.equal(merged.favorites.length,2)
assert.equal(merged.compare[0],'seed-0001')
assert.equal(merged.deals['seed-0001'].fee,3)
assert.deepEqual(LocalTransfer.merge(merged,clean),merged)
console.log({coverage:meta.breakdown,csv:rows.length,budget800k:priced.length,active800k:active.length,active:meta.liveCoverage.active,verified:'parsing, filters, price ordering, accuracy eligibility, backup merge'})

