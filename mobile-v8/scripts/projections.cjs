'use strict'
// Secondary estimates for records that did not qualify for Index 3.1.
// ONLY original TL grades enter the neighbour pool. No fees or market data.
const assert=require('node:assert/strict')
const broad={DF:['CB','LB/RB'],MF:['DM','CM','AM'],FW:['ST','LW/RW']}
const keeper={save_rate:38,high_claims:14,runs_out:9,passes:12,clean_sheets:12,errors_to_goal:10,goals_conceded:5}
const median=a=>a.sort((x,y)=>x-y)[a.length>>1]
const round=n=>Math.round(n*1000)/1000
const weights=[.5,.32,.18]
function seasons(d){
 const slots=[]
 for(const [year,s] of Object.entries(Object.keys(d.seasons).length?d.seasons:d.curated)){
   if(!(s.minutes>0))continue
   const cups=d.cups[year]
   if(cups?.length&&cups.every(c=>c.id==='tm-FIWC'||/^world[- ]cup$/i.test(c.name)))continue
   const offset=2026-Number(year.slice(0,4))
   if(!Number.isInteger(offset)||offset<0||offset>3)continue
   // Never sum parallel calendar and winter competitions as two full years.
   if(slots[offset]&&slots[offset].s.minutes>=s.minutes)continue
   slots[offset]={year,s,offset}
 }
 const current=slots.slice(0,3).filter(Boolean)
 return current.length?current:slots.slice(3).filter(Boolean)
}
function stats(d,meta){
 const role=d.item[4],roles=broad[role]||[role], fields={}
 for(const k of roles)for(const [key,pct] of Object.entries(k==='GK'?keeper:meta.roles[k])){
   if(key!=='discipline')fields[key]=(fields[key]||0)+pct/roles.length
 }
 const entries=seasons(d),rates={}, years=[]
 let total=0, regular=0, mass=0
 for(const {year,s,offset} of entries){
   total+=s.minutes
   const w=weights[offset]??weights[2]
   regular+=w*Math.min(1,s.minutes/(offset===0?1350:2700))
   mass+=w
   years.push([year,s.minutes])
   for(const [k,weight] of Object.entries(fields)){
     const exposure=key=>s.metricMinutes?.[key]??(!s.metricMinutes&&Number.isFinite(s[key])?s.minutes:0)
     let den=exposure(k),x=s[k]
     if(k==='save_rate'){
       den=exposure('saves')
       if(den!==exposure('goals_conceded')||!(s.saves+s.goals_conceded>0))continue
       x=s.saves/(s.saves+s.goals_conceded)*den/90
     }
     if(!Number.isFinite(x)||den<=0||den>s.minutes+.01)continue
     const a=rates[k]??={v:0,n:0,mins:0,weight}
     a.v+=90*x*w
     a.n+=den*w
     a.mins+=den
   }
 }
 for(const a of Object.values(rates))a.rate=a.v/a.n
 return {d,role,roles,rates,years,total,level:meta.strength[d.item[3]]??.72,regular:mass?regular/mass:0,archive:entries[0]?.offset===3}
}
function createEstimator(profiles,meta){
 const all=[...profiles.values()].map(d=>stats(d,meta))
 const core=all.filter(x=>x.d.adjustment&&x.d.item[6]!=null),cache=new Map()
 function cohort(x){
   if(cache.has(x.role))return cache.get(x.role)
   const members=core.filter(other=>x.roles.includes(other.role))
   // Use qualifying recorded actions, even if the player does not have a TL
   // grade. In particular do not treat a keeper's raw save total as quality.
   const byMetric={}, reference={}
   for(const a of all)if(x.roles.includes(a.role)||x.role===a.role){
     for(const [name,r] of Object.entries(a.rates)){
       if(r.mins>=450)(byMetric[name]??=[]).push(r.rate)
     }
   }
   for(const [name,values] of Object.entries(byMetric)){
     if(values.length<12)continue
     values.sort((a,b)=>a-b)
     const lo=values[Math.floor(.025*values.length)],hi=values[Math.ceil(.975*values.length)-1]
     const capped=values.map(v=>Math.min(hi,Math.max(lo,v)))
     const mean=capped.reduce((s,v)=>s+v,0)/values.length
     const sd=Math.sqrt(capped.reduce((s,v)=>s+(v-mean)**2,0)/values.length)
     if(sd>1e-6)reference[name]={mean,sd}
   }
   const group={members,reference}
   cache.set(x.role,group)
   return group
 }
 function project(x){
   const {d,total,regular,level,role,years,archive}=x
   const {members,reference}=cohort(x)
   const distance=y=>{
     const age=d.item[5]!=null&&y.d.item[5]!=null?Math.abs(d.item[5]-y.d.item[5])/10:0
     const league=4*Math.abs(level-y.level)+(d.item[3]===y.d.item[3]?0:.15)
     return league+(total?Math.abs(Math.log((total+180)/(y.total+180)))+Math.abs(regular-y.regular):age)
   }
   const n=total?31:21
   const peers=members.filter(y=>y!==x).map(y=>[distance(y),y]).sort((a,b)=>a[0]-b[0]).slice(0,n).map(a=>a[1])
   assert.equal(peers.length,n)
   const center=median(peers.map(y=>y.d.item[6]))
   if(!total)return {type:'group',grade:center,value:median(peers.map(y=>y.d.item[7])),n}
   const gk=role==='GK', past=d.archiveKeeper
   // Adjust only the part of the peer grade above neutral for a weaker
   // competition than the peer pool. No bonus for missing measurements.
   const league=Math.min(1,level/median(peers.map(y=>y.level)))
   const base=55+(center-55)*league
   const metrics=[]
   let shift=0,coverage=0
   for(const [k,r] of Object.entries(x.rates)){
     const ref=reference[k]
     if(!ref||r.weight<=0)continue
     const direction=['errors_to_goal','goals_conceded'].includes(k)?-1:1
     const z=Math.max(-2.5,Math.min(2.5,direction*(r.rate-ref.mean)/ref.sd))
     const impact=11.25*z*r.weight/100*r.mins/(r.mins+450)
     metrics.push([k,round(r.rate),r.mins,round(impact)])
     shift+=impact
     coverage+=r.weight
   }
   // Where an independent keeper shot report exists, use it instead of
   // counting the same season's events twice.
   if(gk&&past){
     shift=(past.grade-base)*Math.min(.8,past.minutes/(past.minutes+900))
     metrics.length=0
   }
   const reliability=archive?.45:Math.min(1,Math.sqrt(total/900))
   const scaled=61+(base+shift-61)*reliability
   const score=Math.round(Math.max(1,Math.min(99,scaled)))
   const type=archive?'archive':past||coverage>=15&&total>=180?'limited':'minutes'
   return {score,total,type,years,center,base:round(base),n,shift:round(shift),reliability:round(reliability),metrics}
 }
 return {all,project}
}
module.exports={createEstimator,seasons,broad}
