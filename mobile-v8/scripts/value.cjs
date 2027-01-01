'use strict'
// TL Value 2.0, millions of EUR. Only sporting, age and contract data enter.
// Keep historical observations, player IDs and the price archive outside value().
const version='2.0'
const bases={ST:5.6,'LW/RW':5.3,AM:5,CM:4.2,DM:4,'LB/RB':5.5,CB:4.7,GK:4.1}
// MLS supplies only broad positional groups. Use their constituent role mean.
for(const [role,keys] of Object.entries(require('./projections.cjs').broad)){
 bases[role]=Number((keys.reduce((sum,k)=>sum+bases[k],0)/keys.length).toFixed(3))
}
const leagues={'Premier League':1.16,'La Liga':1.14,Bundesliga:1.12,'Serie A':1.08,'Ligue 1':1.02,MLS:.82,'Saudi Pro League':.78,'Brasileirão':.83}
const clubs={elite:3.65,strong:3,upper:2.3,standard:1.65}
const field=[[20,1.36],[22,1.24],[25,1.14],[27,1.06],[30,.82],[33,.50],[36,.28],[39,.16],[42,.09]]
const keeper=[[20,1.18],[23,1.14],[27,1.12],[30,1.03],[33,.85],[36,.55],[39,.32],[42,.18],[45,.09]]
const deal=[[0,.8],[1,.92],[2,.98],[3,1.02],[4,1.07]]
const years=(end,start)=>(Date.parse(end)-Date.parse(start))/(365.2425*86400000)
function interpolate(x,points){
 if(!Number.isFinite(x))return 1
 if(x<=points[0][0])return points[0][1]
 for(let i=1;i<points.length;i++){
   const [a,b]=points[i-1],[c,d]=points[i]
   if(x<=c)return b+(d-b)*(x-a)/(c-a)
 }
 return points.at(-1)[1]
}
function value({role,score,minutes,league,tier,age,term}){
 if(!Number.isFinite(score)||score<=0||score>100||!Object.hasOwn(bases,role)||
    !Number.isFinite(minutes)||minutes<=0)throw Error('Invalid TL Value inputs')
 const t=Math.min(1,Math.max(0,(score-80)/15))
 const factors={
   base:bases[role],
   league:leagues[league]??1,
   club:clubs[tier]??clubs.standard,
   performance:(.65+(score/55)**1.9)*Math.min(1,(score/80)**4),
   age:interpolate(age,role==='GK'?keeper:field),
   contract:interpolate(term,deal),
   sample:Math.min(1,Math.sqrt(minutes/2700)),
   premium:role==='GK'?1:1+1.25*t*t*(3-2*t)
 }
 const amount=Object.values(factors).reduce((product,n)=>product*n,1)
 if(!Number.isFinite(amount)||amount<=0)throw Error('Invalid TL Value')
 return {factors,amount}
}
function priceProfile(d,stamp,{clubTiersById,contracts}){
 const {p,item}=d,grade=d.adjustment??d.projection
 if(!grade||item[6]==null)return null
 const date=stamp.slice(0,10),birthAge=years(date,p.birth)
 const age=Number.isFinite(birthAge)&&birthAge>=14&&birthAge<65?birthAge:item[5]
 const listed=contracts?.[p.id]
 const year=p.contractThroughYear??(listed?.club===p.team?listed.year:null)
 const expiry=p.contractUntilCurrent||(year?String(year):null)
 const remaining=years(/^\d{4}$/.test(expiry)?expiry+'-06-30':expiry,date)
 const term=Number.isFinite(remaining)&&remaining>=0?remaining:null
 const result=value({role:item[4],score:grade.score,minutes:grade.total,league:p.league,
   tier:clubTiersById?.[p.clubId],age,term})
 return {...result,asOf:date,expiry:term===null?null:expiry}
}
module.exports={version,priceProfile,value,field,keeper,deal,bases,leagues,clubs}
