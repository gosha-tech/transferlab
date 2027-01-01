'use strict'
const fs=require('node:fs'),assert=require('node:assert/strict')
const {priceProfile,value}=require('./value.cjs'),terms=require('./terms.json')
const compareTo=process.argv[2]
const load=(key,base='dist')=>JSON.parse(fs.readFileSync(base+'/'+key+'.json','utf8'))
const overview=load('overview'), rows=load('index'), roster=new Map(rows.map(r=>[r[0],r]))
const {compare,engine}=require('../dist/ranking.js')
const sorted=rows.filter(r=>r[6]!=null).sort(compare())
assert.deepEqual(overview.top,sorted.slice(0,6))
assert.equal(roster.size,overview.count)
assert.equal(sorted.length,overview.rated)
assert.equal(overview.valueVersion,'2.0')
assert.deepEqual(overview.hero,roster.get(overview.hero[0]))
const gems=load('gems')
for(const r of gems)assert.deepEqual(r,roster.get(r[0]))
assert.deepEqual(overview.gems,gems.slice(0,6))
let rated=0,keepers=0,refs=0,records=0,withSources=0,addedPoints=0,twins=0,priorCount=0
if(compareTo){
 const prev=load('index',compareTo)
 assert.equal(rows.length,prev.length)
 for(const [i,b] of prev.entries()){
   const r=rows[i]
   assert.deepEqual(r.slice(0,6),b.slice(0,6))
   assert.deepEqual(r.slice(8,13),b.slice(8,13))
   if(b[6]!=null&&!b[13])assert.deepEqual(b,r)
 }
 assert(fs.readFileSync('dist/window.json').equals(fs.readFileSync(compareTo+'/window.json')))
}
for(let i=0;i<512;i++){
 const file='p'+i, chunk=load(file), before=compareTo?load(file,compareTo):null
 for(const [id,d] of Object.entries(chunk)){
   const {item:r}=d
   assert.deepEqual(r,roster.get(id))
   assert.equal(r[7],d.estimate)
   assert.equal(r[6],d.score)
   assert(!('prior' in d))
   if(compareTo){
     const prev=before[id]
     assert.deepEqual(prev.adjustment,d.adjustment)
     assert.deepEqual(prev.seasons,d.seasons)
     assert.deepEqual(prev.cups,d.cups)
     assert.deepEqual(prev.transfers,d.transfers)
     for(const [day,v] of prev.history)assert(d.history.some(t=>t[0]===day&&t[1]===v))
     if(prev.prior>0&&prev.estimate!=null)priorCount++
     addedPoints+=d.history.length-prev.history.length
   }
   if(d.marketSources){
     withSources++
     for(const [date,url] of Object.entries(d.marketSources)){
       assert(new URL(url).protocol==='https:')
       assert.equal(d.history.filter(t=>t[0]===date).length,1)
       assert(date<=overview.stamp.slice(0,10))
     }
   }
   if(overview.hero[0]===id)assert.deepEqual(overview.history,d.history)
   for(const [other] of d.peer?.twins||[]){assert.deepEqual(other,roster.get(other[0]));twins++}
   assert(r[6]!=null||r[13].type==='group')
   if(d.projection){
      assert(!d.adjustment)
      const p=d.projection
      assert.equal(p.type,r[13].type)
      assert.equal(p.score,r[6])
      assert.equal(p.total,p.years.reduce((n,y)=>n+y[1],0))
      assert(p.total>0&&p.years.length<=3)
      for(const [y,n] of p.years)assert.equal(n,(d.seasons[y]??d.curated[y]).minutes)
      assert.equal(p.type==='archive',p.years[0][0]==='2023/24')
      assert(p.metrics.every(([k,rate,mins,points])=>Number.isFinite(rate)&&Number.isFinite(points)&&mins>0&&mins<=p.total))
   }
   if(r[6]!=null){
     const v=d.valuation;assert.equal(v.amount,r[7])
     assert(v.amount>0&&Number.isFinite(v.amount))
     assert.equal(v.amount,Object.values(v.factors).reduce((a,b)=>a*b,1))
     assert.equal(v.factors.sample,Math.min(1,Math.sqrt((d.adjustment??d.projection).total/2700)))
     // A different market, old price and player name cannot influence the result.
     const masked={...d,p:{...d.p,name:'test',marketValueArchiveEUR:1e12},history:[['2026-12-20',5000]],prior:1,estimate:99,item:r.with(7,1000)}
     assert.deepEqual(v,priceProfile(masked,overview.stamp,terms))
     if(r[4]==='GK'){assert.equal(v.factors.premium,1);keepers++}
     rated++
   }else{assert.equal(d.estimate,null); assert(!d.valuation);assert(r[13].value>0&&r[13].grade>0);assert(!d.projection);refs++}
   if(id==='seed-0001'&&overview.stamp.startsWith('2026-12-28')){
     assert.equal(d.score,96);assert.equal(d.estimate.toFixed(1),'255.0')
     assert.deepEqual(d.history.slice(-2),[['2026-07-22',220],['2026-12-15',250]])
   }
   records++
 }
}
assert.equal(records,roster.size);assert.equal(rated,overview.rated)
for(const role of Object.keys(overview.priceCurves.bases)){
 const p={role,age:19,term:5,minutes:4000,league:'La Liga',tier:'elite'}
 let last=0
 for(let score=1;score<=100;score++){
   const current=value({...p,score}).amount
   assert(current>last)
   last=current
 }
 if(role==='LW/RW')assert(last>260)
}
const find=engine(rows)
const top=find({filters:{sort:'7',direction:'desc'},limit:25}).rows
assert.deepEqual(top,rows.slice().sort(compare(7)).slice(0,25))
assert(find({filters:{sort:'7',price:'150'},limit:99999}).rows.every(r=>r[7]!=null&&r[7]<=150))
assert.equal(find({q:'Ямаль'}).rows[0][7],find({q:'Yamal'}).rows[0][7])
console.log({records,rated,keepers,refs,twins,withSources,addedPoints,priorCount})
