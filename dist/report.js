let title='',org='',accent='#008c82',qr=true
function reports(){
 const rows=selected.map(u=>articles().find(a=>a[4]==u)).filter(Boolean)
 return '<div class="list stack"><h1>'+t('Reports','التقارير')+'</h1><section><h2>'+t('Media briefing','التقرير الإعلامي')+'</h2>'+(!rows.length?'<p class="sp">'+t('Select articles in the feed to create an A4 briefing.','حدّد الأخبار لإنشاء تقرير بحجم A4.')+'</p>'+btn('go(1)',t('Choose articles','اختيار الأخبار'),1,'primary'):'<label>'+t('Report title','عنوان التقرير')+'<input maxlength=55 value="'+esc(title)+'" placeholder="'+t('Media briefing','التقرير الإعلامي')+'" oninput="title=this.value"></label><label>'+t('Organization','الجهة')+'<input maxlength=55 value="'+esc(org)+'" oninput="org=this.value"></label><div class="between"><input aria-label="Brand" type=color value="'+accent+'" oninput="accent=this.value"><label class="row"><input type=checkbox '+(qr?'checked':'')+' onchange="qr=this.checked">'+t('QR for videos','رمز QR للفيديو')+'</label></div>'+rows.map((a,i)=>'<div class="row sp"><b>'+(i+1)+'</b><div dir=auto style="flex:1">'+esc(a[2])+'</div>'+(i?btn('move('+i+')',t('Move up','رفع')):'')+ib('selected.splice('+i+',1);render()',11,t('Remove','إزالة'))+'</div>').join('')+'<div class="actions">'+btn('makePDF(true)',t('Preview','معاينة'),9,'outline')+btn('makePDF(false)',t('Download PDF','تنزيل PDF'),16,'primary')+'</div>')+'</section><section><h2>'+t('Saved report selections','اختيارات التقارير المحفوظة')+'</h2>'+S.reports.map((r,i)=>btn('restore('+i+')',esc(r.title)+' · '+r.day+' ('+r.urls.length+')',3,'mini')).join('')+'</section></div>'
}
function move(i){selected.splice(i-1,0,selected.splice(i,1)[0]);render()}
function restore(i){const r=S.reports[i];selected=r.urls.slice();title=r.title;org=r.org;accent=r.accent;qr=r.qr;render()}
function makePDF(preview){
 const rows=selected.map(u=>articles().find(a=>a[4]==u)).filter(Boolean)
 const doc=new jspdf.jsPDF({unit:'mm',format:'a4'}),canvas=document.createElement('canvas'),ctx=canvas.getContext('2d')
 canvas.width=1680;canvas.height=2376;ctx.scale(2,2)
 const navy='#0b1f33',blue='#1256c4',muted='#4e6072',name=title.trim()||t('Media briefing','التقرير الإعلامي'),day=new Date().toLocaleDateString('en-GB',{timeZone:'Asia/Kuwait'})
 const box=(x,y,w,h,c)=>{ctx.fillStyle=c;ctx.fillRect(x,y,w,h)}
 function line(str,y,size,c=navy,bold=false,x=64,w=712,rtl=S.ar){ctx.fillStyle=c;ctx.font=(bold?'bold ':'')+size+'px Arial, sans-serif';ctx.direction=rtl?'rtl':'ltr';ctx.textAlign=rtl?'right':'left';ctx.fillText(str,rtl?x+w:x,y,w)}
 function wrap(str,y,size,limit,bold=false){
 const rtl=/[\u0600-\u06ff]/.test(str);let parts=[],s='';ctx.font=(bold?'bold ':'')+size+'px Arial, sans-serif'
 for(const word of str.split(/\s+/)){if(s&&ctx.measureText(s+' '+word).width>704){parts.push(s);s=''}s+=(s?' ':'')+word}parts.push(s)
 parts.slice(0,limit).forEach((v,i)=>line(v+(i==limit-1&&parts.length>limit?'…':''),y+i*(size+9),size,bold?navy:muted,bold,64,712,rtl))}
 // The original's address, printed left to right and cut to fit, styled so it reads as a link.
 function source(url,y,rtl,code){
 const x=code&&rtl?176:64,w=code?600:712,label=t('Open original source','فتح المصدر الأصلي')+' ↗'
 ctx.font='bold 18px Arial, sans-serif';const lw=Math.min(w,ctx.measureText(label).width)
 line(label,y,18,blue,true,x,w);box(rtl?x+w-lw:x,y+4,lw,1.5,blue)
 let shown=url;try{shown=decodeURI(url)}catch{}
 shown=shown.replace(/^https?:\/\/(www\.)?/,'');ctx.font='14px Arial, sans-serif'
 if(ctx.measureText(shown).width>w){while(ctx.measureText(shown+'…').width>w)shown=shown.slice(0,-1);shown+='…'}
 line(shown,y+26,14,blue,false,rtl?x+w-ctx.measureText(shown).width:x,w,false)
 return [x,y-22,w,56,url]
 }
 const pages=1+Math.ceil(rows.length/3)
 for(let p=0;p<pages;p++){
 if(p)doc.addPage()
 box(0,0,840,1188,'white');box(0,0,840,12,accent)
 let links=[]
 if(!p){
 box(0,12,840,535,navy);line('Kuwait Pulse',92,30,'white',true);line(org,218,23,'white');line(name,302,52,'white',true);line(day+'    /    Kuwait',381,20,'white');box(64,465,712,5,accent)
 line(t('Coverage overview','نظرة عامة'),639,30,navy,true)
 line(rows.length+t(' articles  •  ',' أخبار  •  ')+new Set(rows.map(a=>a[0])).size+t(' publishers',' مصادر'),695,22,muted)
 Array.from(new Set(rows.map(a=>a[0]))).slice(0,7).forEach((s,i)=>line(outlet(s)+'     /     '+rows.filter(a=>a[0]==s).length,754+i*43,20,navy,true))
 line(t('Selected coverage only  •  Times shown in Kuwait time','تغطية مختارة فقط  •  الأوقات بتوقيت الكويت'),1085,16,muted)
 }else{
 line(name,67,24,navy,true)
 rows.slice((p-1)*3,p*3).forEach(([s,d,h,b,u],i)=>{
 let y=114+332*i,url=new URL(u).href,code=qr&&isVideo(rows[(p-1)*3+i])
 box(64,y,712,2,accent);line(publisher(rows[(p-1)*3+i])+'    /    '+stamp(rows[(p-1)*3+i]),y+34,17,muted,true)
 wrap(h,y+78,25,2,true);wrap(b,y+151,18,3)
 if(/^https?:/.test(url))links.push([64,y+50,712,70,url],source(url,y+268,S.ar,code))
 if(code){const matrix=qrcode(0,'M');matrix.addData(url);matrix.make();const n=matrix.getModuleCount(),r=88/n;for(let j=0;j<n;j++)for(let k=0;k<n;k++)if(matrix.isDark(j,k))box((S.ar?64:688)+k*r,y+229+j*r,r+.15,r+.15,'black')}
 })}
 box(64,1120,712,1,'#cedae2');line('KUWAIT PULSE      /      '+day+'                                    '+(p+1)+' / '+pages,1155,15,muted,true)
 if(preview){if(!p)modal.innerHTML=btn('modal.close()',t('Close','إغلاق'),11);modal.insertAdjacentHTML('beforeend','<div style="position:relative;direction:ltr"><img style="display:block;width:100%;border:1px solid #ddd" src="'+canvas.toDataURL('image/jpeg',.85)+'">'+links.map(([x,y,w,h,url])=>'<a target=_blank rel=noopener href="'+esc(url)+'" aria-label="'+t('Open original source','فتح المصدر الأصلي')+'" style="position:absolute;left:'+x/8.4+'%;top:'+y/11.88+'%;width:'+w/8.4+'%;height:'+h/11.88+'%"></a>').join('')+'</div>')}
 else{doc.addImage(canvas.toDataURL('image/jpeg',.96),'JPEG',0,0,210,297);links.forEach(([x,y,w,h,url])=>doc.link(x/4,y/4,w/4,h/4,{url}))}
 }
 if(preview)return modal.showModal()
 doc.save('Kuwait-Pulse-'+day.replaceAll('/','-')+'.pdf')
 S.reports.unshift({title:name,org,day,accent,qr,urls:selected.slice()});S.reports=S.reports.slice(0,20);render()
}
render();sync();setInterval(sync,60000)
