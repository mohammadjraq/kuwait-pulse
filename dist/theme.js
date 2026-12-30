// Report designs: built-in presets, saved themes (IndexedDB) and uploaded artwork.
const FONTS={
 en:{system:['System (Arial)',null],inter:['Inter','inter'],merriweather:['Merriweather','merriweather'],montserrat:['Montserrat','montserrat']},
 ar:{system:['System / النظام',null],cairo:['Cairo / القاهرة','cairo'],tajawal:['Tajawal / تجوال','tajawal'],amiri:['Amiri / أميري','amiri']}
}
const BASE={primary:'#0b1f33',secondary:'#008c82',paper:'#ffffff',ink:'#0b1f33',muted:'#4e6072',link:'#1256c4',mark:'#fef0ae',borderColor:'#dee6ed',
 header:'band',footer:'rule',headerText:'',footerText:'',fontEn:'system',fontAr:'system',headSize:24,bodySize:17,border:'card',separator:'line',
 org:'',dept:'',title:'',watermark:'',wmAlpha:.08,pageNumbers:true,qr:true,cover:true,coverText:false,mono:false,logo:'',coverImg:'',bg:'',margins:null}
const PRESETS={
 default:{...BASE},
 corporate:{...BASE,primary:'#12335b',secondary:'#2f6fd0',ink:'#14243a',fontEn:'inter',fontAr:'cairo',header:'band',footer:'band',border:'accent'},
 government:{...BASE,primary:'#14432f',secondary:'#a8843a',ink:'#17241d',muted:'#55625b',link:'#14432f',borderColor:'#d8cfb8',mark:'#f3e3b0',fontEn:'merriweather',fontAr:'amiri',header:'centered',footer:'rule',border:'line',separator:'double',headSize:23,bodySize:16},
 minimalist:{...BASE,primary:'#111111',secondary:'#555555',ink:'#111111',muted:'#555555',link:'#111111',mark:'#dddddd',borderColor:'#cccccc',fontEn:'inter',fontAr:'tajawal',header:'minimal',footer:'minimal',border:'none',mono:true}
}
const IMAGE_KEYS=['logo','coverImg','bg']
const freshDesign=(id,extra)=>JSON.parse(JSON.stringify({...(PRESETS[id]||PRESETS.default),...extra}))

// Uploaded images are too large for localStorage.
function store(mode,run){
 return new Promise((resolve,reject)=>{
  const open=indexedDB.open('pulseReports',1)
  open.onupgradeneeded=()=>open.result.createObjectStore('kv')
  open.onerror=()=>reject(open.error)
  open.onsuccess=()=>{const tx=open.result.transaction('kv',mode),req=run(tx.objectStore('kv'));tx.oncomplete=()=>{resolve(req.result);open.result.close()};tx.onerror=tx.onabort=()=>{reject(tx.error);open.result.close()}}
 })
}
const dbGet=k=>store('readonly',s=>s.get(k)),dbSet=(k,v)=>store('readwrite',s=>s.put(v,k))

const loadImage=src=>new Promise((resolve,reject)=>{const img=new Image();img.onload=()=>resolve(img);img.onerror=reject;img.src=src})
const readURL=blob=>new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=reject;r.readAsDataURL(blob)})

// PNG, JPG or the first page of a PDF, scaled down to print size. `png` keeps transparency (logos).
async function readArtwork(file,{maxW=1680,maxH=2376,png=false}={}){
 if(file.size>15e6)throw Error('size')
 let source,w,h
 if(file.type==='application/pdf'||/\.pdf$/i.test(file.name)){
  const pdf=await import('./vendor/pdf.min.mjs')
  pdf.GlobalWorkerOptions.workerSrc='vendor/pdf.worker.min.mjs'
  const task=pdf.getDocument({data:new Uint8Array(await file.arrayBuffer()),isEvalSupported:false})
  const page=await (await task.promise).getPage(1),one=page.getViewport({scale:1}),view=page.getViewport({scale:Math.min(maxW/one.width,maxH/one.height)})
  source=document.createElement('canvas');source.width=w=Math.round(view.width);source.height=h=Math.round(view.height)
  await page.render({canvasContext:source.getContext('2d'),viewport:view}).promise
  await task.destroy()
 }else{
  if(!/^image\/(png|jpeg)$/.test(file.type))throw Error('type')
  source=await loadImage(await readURL(file));w=source.naturalWidth;h=source.naturalHeight
 }
 const scale=Math.min(1,maxW/w,maxH/h),canvas=document.createElement('canvas'),ctx=canvas.getContext('2d')
 canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale))
 if(!png){ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,canvas.height)}
 ctx.drawImage(source,0,0,canvas.width,canvas.height)
 return png?canvas.toDataURL('image/png'):canvas.toDataURL('image/jpeg',.92)
}

// The empty area of a letterhead: the longest run of blank rows, then of blank columns, on the 840x1188 page.
async function safeArea(src){
 const W=210,H=297,canvas=document.createElement('canvas'),ctx=canvas.getContext('2d',{willReadFrequently:true})
 canvas.width=W;canvas.height=H;ctx.drawImage(await loadImage(src),0,0,W,H)
 const px=ctx.getImageData(0,0,W,H).data
 // The paper colour is the most common one, so a tinted letterhead still reads as blank.
 const seen=new Map()
 for(let i=0;i<px.length;i+=4){const k=(px[i]>>4)+','+(px[i+1]>>4)+','+(px[i+2]>>4);const e=seen.get(k)||[0,i];e[0]++;seen.set(k,e)}
 const at=[...seen.values()].sort((a,b)=>b[0]-a[0])[0][1]
 const inked=(x,y)=>{const i=(y*W+x)*4;return Math.abs(px[i]-px[at])+Math.abs(px[i+1]-px[at+1])+Math.abs(px[i+2]-px[at+2])>45}
 const longest=(n,blank)=>{let best=[0,0],start=0;for(let i=0;i<=n;i++)if(i==n||!blank(i)){if(i-start>best[1]-best[0])best=[start,i];start=i+1}return best}
 const [top,bottom]=longest(H,y=>{let n=0;for(let x=10;x<W-10;x++)n+=inked(x,y);return n<=2})
 const [left,right]=longest(W,x=>{let n=0;for(let y=top;y<bottom;y++)n+=inked(x,y);return n<=2})
 const clamp=(v,min,max)=>Math.round(Math.min(max,Math.max(min,v)))
 // Artwork that covers the whole page leaves no blank area to find: keep generous fixed margins.
 if(bottom-top<H*.3||right-left<W*.4)return {top:170,right:64,bottom:130,left:64}
 return {top:clamp(top*4+12,40,400),right:clamp((W-right)*4+12,44,220),bottom:clamp((H-bottom)*4+12,40,300),left:clamp(left*4+12,44,220)}
}
