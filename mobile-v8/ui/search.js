importScripts('ranking.js')
let load
onmessage=async({data:m})=>{
  try{
    load??=fetch('index.json').then(r=>{
      if(!r.ok)throw Error('Missing search index')
      return r.json()
    }).then(TLRanking.engine)
    postMessage((await load)(m))
  }catch{
    load=null
    postMessage({id:m.id,error:true})
  }
}
