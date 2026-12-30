// Draws A4 report pages on canvas. The preview and the PDF use the same page images.
const PAGE_W=840,PAGE_H=1188
const fontsLoaded=new Map()
// Arabic faces are limited to Arabic characters, so each script gets the font chosen for it.
function loadFont(script,name){
 const file=FONTS[script][name]?.[1]
 if(!file)return Promise.resolve()
 const key=script+name
 if(!fontsLoaded.has(key))fontsLoaded.set(key,Promise.all([400,700].map(w=>{
  const face=new FontFace('pulse-'+script+'-'+name,'url(fonts/'+file+'-'+(script=='ar'?'arabic':'latin')+'-'+w+'-normal.woff2)',{weight:String(w),...(script=='ar'?{unicodeRange:'U+0600-06FF, U+0750-077F, U+08A0-08FF, U+FB50-FDFF, U+FE70-FEFF'}:{})})
  document.fonts.add(face);return face.load()
 })).catch(()=>fontsLoaded.delete(key)))
 return fontsLoaded.get(key)
}
const family=d=>[d.fontAr!='system'&&'"pulse-ar-'+d.fontAr+'"',d.fontEn!='system'&&'"pulse-en-'+d.fontEn+'"','Arial','sans-serif'].filter(Boolean).join(',')
const isRTL=s=>/^[^A-Za-z\u00c0-\u024f\u0590-\u08ff]*[\u0590-\u08ff]/.test(s)

function painter(d){
 const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d')
 canvas.width=PAGE_W*2;canvas.height=PAGE_H*2;ctx.scale(2,2)
 const font=(size,bold)=>(bold?'700 ':'400 ')+size+'px '+family(d)
 const box=(x,y,w,h,c)=>{ctx.fillStyle=c;ctx.fillRect(x,y,w,h)}
 const round=(x,y,w,h,r)=>{ctx.beginPath();ctx.roundRect(x,y,w,h,r)}
 const width=(s,size,bold)=>{ctx.font=font(size,bold);return ctx.measureText(s).width}
 // align: 'start' follows the text's direction.
 function text(s,x,y,w,{size=17,bold=false,color=d.ink,rtl=isRTL(s),align='start'}={}){
  ctx.fillStyle=color;ctx.font=font(size,bold);ctx.direction=rtl?'rtl':'ltr'
  ctx.textAlign=align=='center'?'center':(align=='end')!=rtl?'right':'left'
  ctx.fillText(s,ctx.textAlign=='center'?x+w/2:ctx.textAlign=='right'?x+w:x,y,w)
 }
 function wrap(s,w,size,bold,limit){
  const lines=[];let line=''
  ctx.font=font(size,bold)
  for(const word of String(s).split(/\s+/).filter(Boolean)){if(line&&ctx.measureText(line+' '+word).width>w){lines.push(line);line=''}line+=(line?' ':'')+word}
  if(line)lines.push(line)
  if(lines.length>limit){lines.length=limit;lines[limit-1]+='…'}
  return lines
 }
 // Highlight positions come from the browser's own layout, which handles mixed Arabic and English.
 function marks(line,x,y,w,size,bold,rtl,pattern){
  if(!pattern)return
  const found=[...line.matchAll(pattern)].filter(m=>m[0])
  if(!found.length)return
  const probe=document.createElement('span')
  probe.textContent=line;probe.dir=rtl?'rtl':'ltr'
  probe.style.cssText='position:absolute;left:0;top:0;visibility:hidden;white-space:pre;font:'+font(size,bold)
  document.body.append(probe)
  const origin=probe.getBoundingClientRect(),shrink=Math.min(1,w/origin.width),left=rtl?x+w-origin.width*shrink:x
  for(const m of found){
   const range=document.createRange();range.setStart(probe.firstChild,m.index);range.setEnd(probe.firstChild,m.index+m[0].length)
   for(const r of range.getClientRects())box(left+(r.left-origin.left)*shrink,y-size*.92,r.width*shrink,size*1.22,d.mark)
  }
  probe.remove()
 }
 function paragraph(lines,x,y,w,o){
  const rtl=isRTL(lines.join(' '))
  lines.forEach((l,i)=>{const base=y+o.size+i*o.leading;marks(l,x,base,w,o.size,o.bold,rtl,o.pattern);text(l,x,base,w,{...o,rtl})})
 }
 // Draws an image inside a box, cropping it ('cover') or keeping all of it ('contain').
 function picture(img,x,y,w,h,fit='cover',align='center'){
  const scale=(fit=='cover'?Math.max:Math.min)(w/img.naturalWidth,h/img.naturalHeight),iw=img.naturalWidth*scale,ih=img.naturalHeight*scale
  ctx.save();ctx.beginPath();ctx.rect(x,y,w,h);ctx.clip()
  if(d.mono)ctx.filter='grayscale(1)'
  ctx.drawImage(img,align=='left'?x:align=='right'?x+w-iw:x+(w-iw)/2,y+(h-ih)/2,iw,ih);ctx.restore()
 }
 return {canvas,ctx,box,round,text,wrap,paragraph,picture,width}
}

// The content rectangle, inside an uploaded letterhead's blank area when there is one.
function frame(d){
 const m=d.bg?d.margins||{top:170,right:64,bottom:130,left:64}:{top:0,right:56,bottom:24,left:56}
 return {x:m.left,w:PAGE_W-m.left-m.right,top:m.top,bottom:PAGE_H-m.bottom}
}
function watermark(p,d){
 if(!d.watermark.trim())return
 const c=p.ctx;c.save();c.globalAlpha=d.wmAlpha;c.translate(PAGE_W/2,PAGE_H/2);c.rotate(-Math.PI/4)
 p.text(d.watermark,-430,30,860,{size:92,bold:true,color:d.primary,align:'center'});c.restore()
}
function reportName(d){return d.title.trim()||t('Media briefing','التقرير الإعلامي')}
const reportDay=()=>new Date().toLocaleDateString('en-GB',{timeZone:'Asia/Kuwait'})
const orgLine=d=>[d.org,d.dept].map(s=>s.trim()).filter(Boolean).join('  •  ')

// Returns the y where article content may start.
function header(p,d,f,logo){
 const rtl=S.ar,name=reportName(d),sub=[orgLine(d),d.headerText.trim()].filter(Boolean).join('  |  '),top=f.top
 const logoW=logo?Math.min(150,logo.naturalWidth*48/logo.naturalHeight):0
 const tx=f.x+(rtl&&logo?logoW+18:0),tw=f.w-(logo?logoW+18:0),lx=rtl?f.x:f.x+f.w-logoW
 if(d.header=='band'){
  const h=sub?92:74,full=!d.bg
  p.box(full?0:f.x-16,top,full?PAGE_W:f.w+32,h,d.primary);p.box(full?0:f.x-16,top+h,full?PAGE_W:f.w+32,5,d.secondary)
  if(logo){p.box(lx-6,top+h/2-30,logoW+12,60,'white');p.picture(logo,lx,top+h/2-24,logoW,48,'contain')}
  p.text(name,tx,top+(sub?40:47),tw,{size:26,bold:true,color:'white',rtl,align:'start'})
  if(sub)p.text(sub,tx,top+70,tw,{size:15,color:'white',rtl})
  return top+h+24
 }
 let y=top+(d.bg?0:30)
 if(d.header=='centered'){
  if(logo){p.picture(logo,f.x,y,f.w,48,'contain');y+=58}
  p.text(name,f.x,y+28,f.w,{size:27,bold:true,color:d.primary,align:'center',rtl});y+=38
  if(sub){p.text(sub,f.x,y+17,f.w,{size:15,color:d.muted,align:'center',rtl});y+=26}
  p.box(f.x,y+8,f.w,3,d.primary);p.box(f.x,y+14,f.w,1,d.secondary)
  return y+32
 }
 if(logo)p.picture(logo,lx,y,logoW,48,'contain')
 const big=d.header=='minimal'?20:26
 p.text(name,tx,y+big,tw,{size:big,bold:true,color:d.primary,rtl})
 if(sub)p.text(sub,tx,y+big+24,tw,{size:14,color:d.muted,rtl})
 y+=Math.max(sub?big+34:big+14,logo?54:0)
 if(d.header=='rule'){p.box(f.x,y+4,f.w,3,d.secondary);y+=7}else p.box(f.x,y+6,f.w,1,d.borderColor)
 return y+24
}
// Returns the y where article content must end.
function footer(p,d,f,n,total){
 const h=44,y=f.bottom-h,label=d.footerText.trim()||(d.org.trim()||'Kuwait Pulse'),number=d.pageNumbers?n+' / '+total:''
 let color=d.muted
 if(d.footer=='band'){const full=!d.bg;p.box(full?0:f.x-16,y+4,full?PAGE_W:f.w+32,h-4,d.primary);color='white'}
 else if(d.footer=='rule')p.box(f.x,y+8,f.w,1.5,d.secondary)
 p.text(label+'   •   '+reportDay(),f.x,y+31,f.w-90,{size:14,color,rtl:S.ar})
 if(number)p.text(number,f.x+(S.ar?0:f.w-80),y+31,80,{size:14,bold:true,color,rtl:false,align:S.ar?'start':'end'})
 return y-10
}

// One feed card in the order the feed shows it. Returns its height; draws only when `draw`.
function card(p,d,a,x,y,w,asset,opt,draw){
 const [,,head,body,url]=a,pad=d.border=='none'?0:18,ix=x+pad,iw=w-pad*2,rtl=S.ar,hs=d.headSize,bs=d.bodySize
 const titles=p.wrap(head,iw,hs,true,opt.headLines),text=p.wrap(body,iw,bs,false,opt.bodyLines)
 const image=asset.image&&opt.imageH?opt.imageH:0,code=d.qr&&isVideo(a),foot=code?104:76
 const h=(pad||6)+36+(image?image+14:0)+10+titles.length*(hs*1.38)+(text.length?8+text.length*(bs*1.5):0)+14+foot+(pad?6:14)
 if(!draw)return h
 const c=p.ctx
 if(d.border=='card'){p.round(x,y,w,h,16);c.strokeStyle=d.borderColor;c.lineWidth=1.5;c.stroke()}
 else if(d.border=='accent'){p.box(rtl?x+w-5:x,y,5,h,d.secondary);c.strokeStyle=d.borderColor;c.lineWidth=1;c.strokeRect(x,y,w,h)}
 else if(d.border=='line'){c.strokeStyle=d.borderColor;c.lineWidth=1.5;c.strokeRect(x,y,w,h)}
 let cy=y+(pad||6)
 // Outlet logo (initials when it cannot be loaded), publisher and channel.
 const tile=rtl?ix+iw-36:ix
 p.round(tile,cy,36,36,9);c.fillStyle=d.mono?'#eeeeee':'#e2f6f1';c.fill()
 if(asset.logo){p.box(tile,cy,36,36,'white');p.picture(asset.logo,tile+5,cy+5,26,26,'contain')}
 else p.text(sources[a[0]].split(' ').map(s=>s[0]).join('').slice(0,3),tile,cy+24,36,{size:14,bold:true,color:d.secondary,align:'center',rtl:false})
 const channel=feedChannel(a),name=publisher(a)+(channel?'  ·  '+t(feedIcons[channel][0],feedIcons[channel][1]):'')
 p.text(name,rtl?ix:ix+46,cy+24,iw-46,{size:16,bold:true,rtl})
 cy+=36
 if(image){c.save();p.round(ix,cy+14,iw,image,10);c.clip();p.picture(asset.image,ix,cy+14,iw,image);c.restore();cy+=image+14}
 cy+=10
 p.paragraph(titles,ix,cy,iw,{size:hs,leading:hs*1.38,bold:true,color:d.ink,pattern:opt.pattern});cy+=titles.length*hs*1.38
 if(text.length){cy+=8;p.paragraph(text,ix,cy,iw,{size:bs,leading:bs*1.5,color:d.muted,pattern:opt.pattern});cy+=text.length*bs*1.5}
 cy+=14
 if(d.separator=='dots'){c.save();c.setLineDash([2,5]);c.strokeStyle=d.secondary;c.lineWidth=2;c.beginPath();c.moveTo(ix,cy);c.lineTo(ix+iw,cy);c.stroke();c.restore()}
 else if(d.separator!='none'){p.box(ix,cy,iw,1,d.borderColor);if(d.separator=='double')p.box(ix,cy+4,iw,1,d.borderColor)}
 // Source, date and the original's address.
 const qrSize=84,sx=code&&rtl?ix+qrSize+16:ix,sw=code?iw-qrSize-16:iw
 p.text(publisher(a)+'  ·  '+stamp(a),sx,cy+26,sw,{size:14,color:d.muted,rtl})
 p.text(t('Open original source','فتح المصدر الأصلي')+' ↗',sx,cy+48,sw,{size:15,bold:true,color:d.link,rtl})
 let shown=url;try{shown=decodeURI(url)}catch{}
 shown=shown.replace(/^https?:\/\/(www\.)?/,'')
 if(p.width(shown,12)>sw){while(p.width(shown+'…',12)>sw)shown=shown.slice(0,-1);shown+='…'}
 p.text(shown,sx,cy+67,sw,{size:12,color:d.link,rtl:false,align:rtl?'end':'start'})
 if(/^https?:/.test(url)){
  const href=new URL(url).href
  opt.links.push([sx,cy+8,sw,66,href])
  if(image)opt.links.push([ix,y+(pad||6)+50,iw,image,href])
  if(code){const m=qrcode(0,'M');m.addData(href);m.make();const n=m.getModuleCount(),r=qrSize/n,qx=rtl?ix:ix+iw-qrSize
   p.box(qx-3,cy+11,qrSize+6,qrSize+6,'white')
   for(let j=0;j<n;j++)for(let k=0;k<n;k++)if(m.isDark(j,k))p.box(qx+k*r,cy+14+j*r,r+.15,r+.15,'black')}
 }
 return h
}

function cover(p,d,f,rows,logo){
 const rtl=S.ar,name=reportName(d),plain=d.header=='minimal'
 let y=f.top
 if(!d.bg&&!plain){p.box(0,0,PAGE_W,520,d.primary);p.box(f.x,470,f.w,5,d.secondary)}
 const color=d.bg||plain?d.primary:'white'
 y+=d.bg?10:60
 if(logo){const w=Math.min(f.w,logo.naturalWidth*80/logo.naturalHeight),x=rtl?f.x+f.w-w:f.x
  if(!d.bg&&!plain)p.box(x-8,y-8,w+16,96,'white')
  p.picture(logo,x,y,w,80,'contain')}
 else p.text('Kuwait Pulse',f.x,y+40,f.w,{size:30,bold:true,color,rtl})
 y+=130
 if(orgLine(d)){p.text(orgLine(d),f.x,y,f.w,{size:22,color,rtl});y+=30}
 p.wrap(name,f.w,46,true,3).forEach(line=>{y+=58;p.text(line,f.x,y,f.w,{size:46,bold:true,color,rtl:isRTL(line)})})
 y+=50;p.text(reportDay()+'   /   '+t('Kuwait','الكويت'),f.x,y,f.w,{size:19,color,rtl})
 y=Math.max(y+60,d.bg||plain?y+60:590)
 p.text(t('Coverage overview','نظرة عامة'),f.x,y,f.w,{size:28,bold:true,color:d.primary,rtl});y+=42
 p.text(rows.length+t(' articles  •  ',' أخبار  •  ')+new Set(rows.map(publisher)).size+t(' publishers',' مصادر'),f.x,y,f.w,{size:21,color:d.muted,rtl});y+=20
 for(const s of new Set(rows.map(publisher))){if(y>f.bottom-110)break;y+=38;p.text(s+'   /   '+rows.filter(a=>publisher(a)==s).length,f.x,y,f.w,{size:19,bold:true,rtl})}
 p.text(t('Selected coverage only  •  Times shown in Kuwait time','تغطية مختارة فقط  •  الأوقات بتوقيت الكويت'),f.x,f.bottom-40,f.w,{size:14,color:d.muted,rtl})
}

// rows: article records. assets: url -> {logo,image}. art: decoded logo, coverImg and bg.
async function drawReport(d,rows,assets,art){
 await Promise.all([loadFont('en',d.fontEn),loadFont('ar',d.fontAr)])
 const f=frame(d),keys=S.keys.filter(k=>k.on&&k.v.trim()).map(k=>k.v.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))
 const pattern=keys.length?new RegExp(keys.join('|'),'gi'):null
 const base=p=>{p.box(0,0,PAGE_W,PAGE_H,d.paper);if(art.bg)p.ctx.drawImage(art.bg,0,0,PAGE_W,PAGE_H)}
 // First decide which cards go on which page, shrinking a card that cannot fit on a page by itself.
 const probe=painter(d),start=header(probe,d,f,art.logo),end=footer(probe,d,f,1,1),room=end-start
 const groups=[[]];let used=0
 for(const a of rows){
  const opt={pattern,headLines:3,bodyLines:4,imageH:230,links:[]},size=()=>card(probe,d,a,f.x,0,f.w,assets.get(a[4])||{},opt,false)
  let h=size()
  // Fill the rest of a page with a slightly smaller image before moving on.
  const left=room-used
  if(h>left&&used&&(assets.get(a[4])||{}).image&&opt.imageH-(h-left)>=130){opt.imageH-=h-left;h=size()}
  if(h>room){opt.imageH=Math.max(90,opt.imageH-(h-room));h=size()}
  while(h>room&&(opt.bodyLines||opt.headLines>1||opt.imageH)){if(opt.bodyLines)opt.bodyLines--;else if(opt.imageH)opt.imageH=0;else opt.headLines--;h=size()}
  if(used&&used+h>room){groups.push([]);used=0}
  groups[groups.length-1].push({a,opt,h});used+=h+18
 }
 const front=d.coverImg||d.cover?1:0,total=front+groups.length,pages=[]
 if(front){
  const p=painter(d),links=[]
  if(art.coverImg){p.box(0,0,PAGE_W,PAGE_H,'white');p.picture(art.coverImg,0,0,PAGE_W,PAGE_H,'contain')
   if(d.coverText){p.box(f.x-16,PAGE_H/2-70,f.w+32,170,'rgba(255,255,255,.9)');p.text(reportName(d),f.x,PAGE_H/2,f.w,{size:42,bold:true,color:d.primary,align:'center',rtl:S.ar});p.text([orgLine(d),reportDay()].filter(Boolean).join('  •  '),f.x,PAGE_H/2+56,f.w,{size:19,color:d.muted,align:'center',rtl:S.ar})}}
  else{base(p);cover(p,d,f,rows,art.logo);if(d.pageNumbers)p.text('1 / '+total,f.x,f.bottom-12,f.w,{size:14,color:d.muted,align:'center',rtl:false})}
  watermark(p,d);pages.push({canvas:p.canvas,links})
 }
 for(const [n,group] of groups.entries()){
  const p=painter(d),links=[];base(p)
  let y=header(p,d,f,art.logo);footer(p,d,f,n+1+front,total)
  for(const item of group){item.opt.links=links;card(p,d,item.a,f.x,y,f.w,assets.get(item.a[4])||{},item.opt,true);y+=item.h+18}
  watermark(p,d);pages.push({canvas:p.canvas,links})
 }
 return pages.map(({canvas,links})=>({src:canvas.toDataURL('image/jpeg',.93),links}))
}
