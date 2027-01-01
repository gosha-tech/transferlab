'use strict'
// Run after importing the sporting snapshot, before packaging the static site.
// This updates every copy of a player in search, rankings and comparisons.
// The dated pre-window forecasts are strictly read-only.
const fs=require('node:fs'),assert=require('node:assert/strict')
const pricing=require('./value.cjs'),terms=require('./terms.json'),{observations}=require('./market.cjs')
const load=name=>JSON.parse(fs.readFileSync('dist/'+name+'.json','utf8'))
const write=(name,o)=>fs.writeFileSync('dist/'+name+'.json',JSON.stringify(o))
const index=load('index'),meta=load('overview'),byID=new Map(index.map(r=>[r[0],r]))
const profiles=new Map(),chunks=Array.from({length:512},(_,i)=>load('p'+i))
const {createEstimator}=require('./projections.cjs')
const {compare}=require('../dist/ranking.js')
const profilesById=new Map(chunks.flatMap(chunk=>Object.entries(chunk)))
for(const d of profilesById.values())if(d.adjustment){
 const result=pricing.priceProfile(d,meta.stamp,terms)
 d.item[7]=result.amount
}
const {all,project}=createEstimator(profilesById,meta)
const coverage={model:0,limited:0,minutes:0,archive:0,group:0}
for(const x of all){
 const d=x.d,r=byID.get(d.item[0])
 if(d.adjustment){coverage.model++;continue}
 const result=project(x)
 coverage[result.type]++
 if(result.type==='group'){
   r[13]=result
   r[6]=r[7]=d.score=d.estimate=null
   delete d.projection
 }else{
   r[6]=d.score=result.score
   d.projection=result
   d.weighted=result.total
   r[13]={type:result.type,total:result.total,season:result.years[0][0]}
 }
 d.item=r
}
let ratings=0,links=0,updated=0
for(const chunk of chunks)for(const [id,d] of Object.entries(chunk)){
 const r=byID.get(id)
 assert.equal(d.item[0],id);assert.equal(d.score,r[6])
 const price=pricing.priceProfile(d,meta.stamp,terms)
 if(r[6]!=null){
   assert(price&&(d.adjustment??d.projection).score===r[6])
   d.valuation=price
   r[7]=d.estimate=price.amount
   ratings++
 }else{
   assert.equal(price,null);assert.equal(d.estimate,null);assert.equal(r[7],null)
   delete d.valuation
 }
 d.item=r
 delete d.prior
 const {history,marketSources}=observations(d.p,d.history,meta.stamp)
 d.history=history
 if(marketSources){
   d.marketSources={...d.marketSources,...marketSources}
   updated++;links+=Object.keys(marketSources).length
 }
 profiles.set(id,d)
}
assert.equal(profiles.size,meta.count)
assert.equal(ratings+coverage.group,meta.count)
meta.rated=ratings
meta.breakdown=coverage
meta.liveCoverage={withMinutes:ratings,active:meta.liveCoverage.active,archiveGK:meta.liveCoverage.archiveGK,estimates:ratings,comparable:coverage.group}
meta.top=index.filter(r=>r[6]!=null).sort(compare()).slice(0,6)
const ref=row=>{const item=byID.get(row[0]);assert(item);return item}
for(const d of profiles.values())for(const twin of d.peer?.twins||[])twin[0]=ref(twin[0])
meta.hero=ref(meta.hero)
meta.history=profiles.get(meta.hero[0]).history
for(const k of ['gems','top'])meta[k]=meta[k].map(ref)
meta.valueVersion=pricing.version
meta.priceCurves={field:pricing.field,keeper:pricing.keeper,deal:pricing.deal,bases:pricing.bases,leagues:pricing.leagues,clubs:pricing.clubs}
meta.historyCount=[...profiles.values()].filter(d=>d.history.length>0).length
write('gems',load('gems').map(ref))
write('overview',meta)
write('index',index)
chunks.forEach((chunk,i)=>write('p'+i,chunk))
console.log({profiles:profiles.size,coverage,ratings,updated,links,archive:meta.historyCount})
