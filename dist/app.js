const $=q=>document.querySelector(q),main=$('main'),modal=$('dialog')
let S={ar:false,dark:false,run:false,saved:[],reports:[],keys:['الهيئة العامة للغذاء والتغذية','سلامة الغذاء','ريم الفليج','PAFN','الأمن الغذائي','Food security'].map(key),...JSON.parse(localStorage.getItem('pulse1')||'{}')}
function key(v){return {v,on:true,mode:0,source:-1,priority:1,group:'',exclude:'',aliases:''}}
let page=0,selected=[],live=[],local=false,notice
// Server connection. The access key stays in this browser and is only sent to this site's own /api.
let token=localStorage.getItem('pulseToken')||'',link='',scan=null,revision=null,synced=S.synced||'',pushing=false,syncing=false,known=null,fresh=new Set()
const t=(a,b)=>S.ar?b:a, outlet=i=>t(sources,arabic)[i], esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;')
function persist(){try{localStorage.setItem('pulse1',JSON.stringify(S))}catch{toast(t('Storage unavailable','التخزين غير متاح'))}
 if(revision!==null&&JSON.stringify(S.keys)!==synced)pushKeys()}
function toast(msg){clearTimeout(notice);$('#toast').textContent=msg;$('#toast').className='show';notice=setTimeout(()=>$('#toast').className='',3800)}
const paths=['M3 10L12 3l9 7v11h-6v-7H9v7H3z','M5 4h16v15q0 2-2 2H5q-2 0-2-2V8h2v11M9 8h8M9 12h8M9 16h5','M4 20v-7h3v7zM11 20V4h3v16zM18 20V9h3v11z','M6 2h8l5 5v15H5V2h1M14 2v6h5M9 12h6M9 16h6','M9 4l1-2h4l1 2 3 1 2 1 2 4-2 2 1 4-3 3-3-1-1 4h-4l-1-4-3 1-3-3 1-4-2-2 2-4 2-1zM16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0','M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11','M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6','M12 5v14M5 12h14','M4 8h5m4 0h7M4 16h9m4 0h3M13 8a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 16a2 2 0 1 1-4 0 2 2 0 1 1 4 0','M16 10a6 6 0 1 1-12 0 6 6 0 1 1 12 0M15 15l6 6','M6 3h12v18l-6-4-6 4z','M6 6l12 12M6 18L18 6','M7 4v16l13-8z','M8 5v14M16 5v14','M2 12h5l3-9 4 18 3-9h5','M9 4L6 20M18 4l-3 16M4 9h17M3 15h17','M12 2v13m-5-5 5 5 5-5M4 16v5h16v-5','M12 3v2m0 14v2M3 12h2m14 0h2M6 6l1 1m10 10 1 1M6 18l1-1M17 7l1-1M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0']
function icon(i){return '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[i]+'"/></svg>'}
const btn=(fn,label,i,cls='')=>'<button class="'+cls+'" onclick="'+fn+'">'+(i==null?'':icon(i))+label+'</button>',ib=(fn,i,title,cls='')=>'<button class="'+cls+'" onclick="'+fn+'" aria-label="'+title+'" title="'+title+'">'+icon(i)+'</button>'
function norm(x){return x.normalize('NFKC').toLowerCase().replace(/[ـ\u064b-\u065f\u0670]/g,'').replace(/[أإآٱ]/g,'ا').replace(/[ىئ]/g,'ي').replace(/ة/g,'ه').replace(/ؤ/g,'و').replace(/[^\p{L}\p{N}]/gu,'')}
function matches(a,k){
 if(!k.on||!k.v.trim()||k.source>=0&&a[0]!=k.source)return false
 // Matches found by the server in full article or PDF page text, which is not sent to the browser.
 if(a[5]?.includes(k.v))return true
 const text=a[2]+' '+a[3],clean=norm(text)
 if(k.exclude.split(/[,،]/).some(v=>norm(v)&&clean.includes(norm(v))))return false
 if(k.mode==1)return new RegExp('(?<![\\p{L}\\p{N}])'+k.v.trim().replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'(?![\\p{L}\\p{N}])','iu').test(text)
 return [k.v,...k.aliases.split(/[,،]/)].some(v=>norm(v)&&clean.includes(norm(v)))
}
const same=u=>{try{u=decodeURI(u)}catch{}return u.replace('://www.','://').replace(/\/$/,'')}
function articles(){return [...new Map([...archive,...live].map(a=>[same(a[4]),a])).values()].sort((a,b)=>b[1].localeCompare(a[1]))}
function hits(){return articles().filter(a=>S.keys.some(k=>matches(a,k)))}
// A result with no publication date shows when it was found, and says so.
function stamp(a){if(a[8]?.undated)return discovered(a);return new Date(a[1]+'+03:00').toLocaleString(t('en-GB','ar-KW'),{timeZone:'Asia/Kuwait',day:'numeric',month:'short',year:'numeric',...(a[6]=='pdf'?{}:{hour:'2-digit',minute:'2-digit',hour12:false})})}
// Minutes since publication, shown for the last hour. PDF pages only carry a date.
function ago(a){const m=Math.floor((Date.now()-new Date(a[1]+'+03:00'))/60000);return a[6]!='pdf'&&!a[8]?.undated&&m>=0&&m<60?(m?t(m+' min ago','قبل '+m+' د'):t('just now','الآن'))+' · ':''}
const publisher=a=>a[0]==10?a[8]?.name||new URL(a[4]).hostname.replace(/^www\./,''):outlet(a[0])
// Extra details of Google search results (a[8]): logo, image, keyword, discovery time and updates.
const logo=a=>a[8]?'<img alt="" referrerpolicy=no-referrer onerror="this.remove()" src="https://www.google.com/s2/favicons?sz=64&domain='+encodeURIComponent(new URL(a[4]).hostname)+'">':''
const picture=a=>a[8]?.image?'<img class="featured" alt="" loading=lazy referrerpolicy=no-referrer onerror="this.remove()" src="'+esc(a[8].image)+'">':''
const discovered=a=>t('Found ','اكتُشف ')+new Date(a[7]).toLocaleString(t('en-GB','ar-KW'),{timeZone:'Asia/Kuwait',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',hour12:false})
const when=a=>ago(a)+stamp(a)+(a[8]&&!a[8].undated?' · '+discovered(a):'')
const matched=a=>a[8]?'<p class="matched">'+S.keys.filter(k=>matches(a,k)).map(k=>'<mark dir=auto>'+esc(k.v)+'</mark>').join(' ')+'</p>':''
function options(list,val){return list.map((x,i)=>'<option value="'+i+'" '+(i==val?'selected':'')+'>'+esc(x)+'</option>').join('')}
function go(i){page=i;render();scrollTo(0,0)}
function render(){
 persist();document.documentElement.dir=t('ltr','rtl');document.documentElement.lang=t('en','ar');document.body.className=S.dark?'dark':''
 $('header').innerHTML='<div class="brand">'+icon(14)+'Kuwait<span>Pulse</span></div><div class="row">'+btn('S.ar=!S.ar;render()',t('العربية','English'))+ib('S.dark=!S.dark;render()',S.dark?17:5,t('Theme','المظهر'))+'<button class="avatar" onclick="go(4)">MJ</button></div>'
 $('nav').innerHTML=t(['Home','Feed','Analytics','Reports','Settings'],['الرئيسية','الأخبار','التحليلات','التقارير','الإعدادات']).map((v,i)=>btn('go('+i+')',v,i,page==i?'on':'')).join('')
 main.innerHTML=[home,feed,analytics,reports,settings][page]();updateBar()
}
const statusText=()=>local?t('Server monitoring • live','رصد الخادم • مباشر'):link=='denied'?t('Access key rejected','مفتاح الوصول مرفوض'):link=='offline'?t('Server offline • archive','الخادم غير متصل • الأرشيف'):t('Archive preview','معاينة الأرشيف')
function home(){
 const news=hits()
 return '<div class="hero"><small class="row">'+icon(14)+statusText().toUpperCase()+'</small><h1>'+t('Keyword monitor','رصد الكلمات المفتاحية')+'</h1><p id="count">'+count()+'</p>'+btn('toggleRun()',S.run?t('Pause monitoring','إيقاف الرصد مؤقتاً'):t('Start monitoring','بدء الرصد'),S.run?13:12,'primary')+'</div><div class="grid"><div class="stack"><section><div class="between"><div class="row"><h2>'+t('Keywords','الكلمات المفتاحية')+'</h2><span class="badge">'+S.keys.length+'</span></div>'+btn('allKeys()',S.keys.some(k=>k.on)?t('Pause all','إيقاف الكل'):t('Enable all','تفعيل الكل'),null,'link')+'</div>'+S.keys.map((k,i)=>'<div class="row keyword">'+icon(15)+'<input aria-label="'+t('Keyword','كلمة')+' '+(i+1)+'" placeholder="'+t('Enter keyword','أدخل كلمة')+'" value="'+esc(k.v)+'" oninput="S.keys['+i+'].v=this.value;refreshHome()" onchange="persist()" onkeydown="if(event.key===\'Enter\')this.blur()"><input class="switch" type=checkbox aria-label="'+t('Enabled','تفعيل')+'" '+(k.on?'checked':'')+' onchange="S.keys['+i+'].on=this.checked;render()">'+ib('edit('+i+')',8,t('Keyword settings','إعدادات الكلمة'))+ib('removeKey('+i+')',6,t('Delete','حذف'),'danger')+'</div><p class="found" id="found'+i+'">'+keyStatus(k)+'</p>').join('')+btn('addKey()',t('Add keyword','إضافة كلمة'),7,'add')+'</section>'+paperPanel()+'</div><aside class="stack">'+uploadBox()+'<section><div class="between"><h2>'+t('Recent mentions','أحدث الإشارات')+'</h2>'+btn('go(1)',t('View feed','الأخبار'),null,'link')+'</div><div id="recent">'+recent(news)+'</div></section></aside></div>'
}
// Newspapers that can be added by hand: everything but the KUNA wire and the web.
function uploadBox(){return '<section class="stack"><h2>'+t('Newspaper PDF','صحيفة PDF')+'</h2>'+(local?btn('uploadForm()',t('Upload an issue','رفع عدد'),7,'add')+'<div id="uploads">'+uploadList()+'</div>':'<p>'+t('Connect in Settings to upload an issue.','اتصل من الإعدادات لرفع عدد.')+'</p>')+'</section>'}
function uploadList(){return (scan?.uploads||[]).map(u=>'<p class="found">'+esc(outlet(u.source))+' · <bdi>'+u.day+'</bdi> · '+(u.status==='queued'?t('Reading… this can take several minutes','جارٍ القراءة… قد تستغرق عدة دقائق'):u.status==='failed'?t('Could not be read','تعذرت قراءته'):u.pages+t(u.pages===1?' page searchable':' pages searchable',' صفحة قابلة للبحث')+(u.status==='review'?t(', some unclear',' · بعضها غير واضح'):''))+'</p>').join('')}
function uploadForm(){
 const today=new Date().toLocaleDateString('en-CA',{timeZone:'Asia/Kuwait'})
 modal.innerHTML='<form><h2>'+t('Upload a newspaper PDF','رفع صحيفة PDF')+'</h2><label>'+t('Newspaper','الصحيفة')+'<select name="source">'+[8,0,1,3,4,5,6,7,9].map(i=>'<option value="'+i+'">'+esc(outlet(i))+'</option>').join('')+'</select></label><label>'+t('Issue date','تاريخ العدد')+'<input type=date name="day" value="'+today+'" max="'+today+'" required></label><label>'+t('PDF file, up to 80 MB','ملف PDF بحد أقصى 80 ميجابايت')+'<input type=file name="file" accept="application/pdf,.pdf" required></label><p id="uploadNote" role=status></p><div class="actions"><button type=button onclick="modal.close()">'+t('Cancel','إلغاء')+'</button><button class="primary">'+t('Upload','رفع')+'</button></div></form>'
 modal.querySelector('form').onsubmit=upload;modal.showModal()
}
async function upload(e){
 e.preventDefault()
 const form=e.target,file=form.file.files[0],send=form.querySelector('.primary'),note=form.querySelector('#uploadNote')
 if(file.size>80e6){note.textContent=t('This file is larger than 80 MB.','الملف أكبر من 80 ميجابايت.');return}
 send.disabled=true;note.textContent=t('Uploading…','جارٍ الرفع…')
 try{
  const r=await fetch('/api/editions?source='+form.source.value+'&day='+form.day.value,{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/pdf'},body:file})
  if(!r.ok)throw r.status
  modal.close();toast(t('Uploaded. Reading the pages now.','تم الرفع. جارٍ قراءة الصفحات.'));sync()
 }catch(status){send.disabled=false;note.textContent=status===415?t('This is not a PDF file.','هذا ليس ملف PDF.'):t('Upload failed. Try again.','تعذر الرفع. حاول مرة أخرى.')}
}
function recent(news){return news.slice(0,3).map(a=>'<button class="mini" onclick="jump('+articles().indexOf(a)+')"><small>'+esc(publisher(a))+' · '+ago(a)+stamp(a)+'</small><div dir="auto">'+esc(a[2])+'</div></button>').join('')||empty()}
function count(){return S.keys.filter(k=>k.on&&k.v.trim()).length+t(' enabled keywords  ·  ',' كلمات مفعلة  ·  ')+hits().length+t(' matching articles',' أخبار مطابقة')}
// Saved to the server on change, not per keystroke, so half-typed words are never searched.
function refreshHome(){const list=$('#uploads');if(list)list.innerHTML=uploadList();$('#count').textContent=count();$('#recent').innerHTML=recent(hits());S.keys.forEach((k,i)=>{const line=$('#found'+i);if(line)line.innerHTML=keyStatus(k)})}
// What the server's newspaper and website search has done for one keyword.
function keyStatus(k){
 if(!k.on||!k.v.trim())return ''
 if(!local)return t('Connect in Settings to search PDF newspapers and websites','اتصل من الإعدادات للبحث في الصحف والمواقع')
 const job=scan?.backfill.find(j=>j.keyword===k.v)
 if(!job)return norm(k.v).length<3?t('Too short to search past issues','قصيرة جداً للبحث في الأعداد السابقة'):t('Saving…','جارٍ الحفظ…')
 const found=hits().filter(a=>matches(a,k)),pdf=found.filter(a=>a[6]==='pdf').length
 const counts=t('PDF pages: ','صفحات PDF: ')+pdf+' · '+t('Articles: ','الأخبار: ')+(found.length-pdf)
 const {website:web,pdf:paper}=job
 const state=web.status==='in progress'?t('Searching websites…','جارٍ البحث في المواقع…'):paper.status==='in progress'?t('Searching PDF newspapers…','جارٍ البحث في الصحف…'):web.status==='finished'&&paper.status==='finished'?t('Searched','تم البحث'):t('Waiting to search','بانتظار البحث')
 return state+' · '+counts
}
function allKeys(){const on=!S.keys.some(k=>k.on);S.keys.forEach(k=>k.on=on);render()}
function toggleRun(){S.run=!S.run;render();if(S.run){sync();go(1);toast(local?t('Updating from the server','جارٍ التحديث من الخادم'):t('Matching saved articles only. Live feeds are offline.','البحث في الأرشيف فقط. الرصد المباشر غير متصل.'))}}
function addKey(){S.keys.push(key(''));render();$('.keyword:last-of-type input')?.focus();Array.from(document.querySelectorAll('.keyword input:first-of-type')).pop().focus()}
function removeKey(i){S.keys.splice(i,1);render()}
function edit(i){
 let k=S.keys[i]
 modal.innerHTML='<form><h2>'+esc(k.v||t('Keyword settings','إعدادات الكلمة'))+'</h2>'+[[t('Match','المطابقة'),'mode',t(['Expanded','Exact'],['موسعة','حرفية'])],[t('Priority','الأولوية'),'priority',t(['Low','Normal','High'],['منخفضة','عادية','عالية'])],[t('Source','المصدر'),'source',t(sources,arabic)]].map(([l,f,o])=>'<label>'+l+'<select name="'+f+'">'+(f=='source'?'<option value="-1">'+t('All','الكل')+'</option>':'')+options(o,k[f])+'</select></label>').join('')+[[t('Folder','المجلد'),'group'],[t('Expanded aliases, comma separated','بدائل مفصولة بفاصلة'),'aliases'],[t('Exclude words','استبعاد كلمات'),'exclude']].map(([l,f])=>'<label>'+l+'<input name="'+f+'" value="'+esc(k[f])+'"></label>').join('')+'<div class="actions"><button type=button onclick="modal.close()">'+t('Cancel','إلغاء')+'</button><button class="primary">'+t('Save','حفظ')+'</button></div></form>'
 modal.querySelector('form').onsubmit=e=>{e.preventDefault();Object.assign(k,Object.fromEntries(new FormData(e.target)));for(const f of ['mode','priority','source'])k[f]=Number(k[f]);modal.close();render()};modal.showModal()
}
function jump(i){query='';go(1);$('#a'+i)?.scrollIntoView({block:'center'})}
function empty(){return '<p class="sp">'+t('No matches in the available archive. Coverage is incomplete.','لا توجد نتائج في الأرشيف المتاح. التغطية غير مكتملة.')+'</p>'}
let query=''
function feed(){return '<div class="list"><input type=search class="sp" dir=auto aria-label="'+t('Search mentions','البحث في الإشارات')+'" placeholder="'+t('Search mentions','البحث في الإشارات')+'" value="'+esc(query)+'" oninput="query=this.value;redraw()"><div id="cards" class="list">'+cards()+'</div></div>'}
function found(){return hits().filter(a=>norm(a[2]+a[3]+publisher(a)).includes(norm(query)))}
function highlight(s){let html=esc(s);const values=S.keys.filter(k=>k.on&&k.v.trim()).map(k=>esc(k.v).replace(/[.*+?^${}()|[\]\\]/g,'\\$&'));return values.length?html.replace(new RegExp(values.join('|'),'gi'),'<mark>$&</mark>'):html}
const feedIcons={
 website:['Website','موقع إلكتروني','<circle cx="12" cy="12" r="9.5"/><ellipse cx="12" cy="12" rx="4.2" ry="9.5"/><path d="M3 12h18"/>'],
 pdf:['Newspaper edition','النسخة الورقية','<path d="M5 21h14a2 2 0 0 0 2-2V3H7v16a2 2 0 0 1-4 0V8h4"/><path d="M10 7h8m-8 10h8m-3-6h3m-3 3h3"/><rect x="10" y="10.5" width="2.5" height="4" fill="currentColor" stroke="none"/>'],
 instagram:['Instagram','إنستغرام','<rect x="2.8" y="2.8" width="18.4" height="18.4" rx="5.4" stroke-width="2.1"/><circle cx="12" cy="12" r="4.4" stroke-width="2.1"/><circle fill="white" stroke="none" cx="17.6" cy="6.6" r="1.3"/>'],
 youtube:['YouTube','يوتيوب','<rect x="1" y="4.6" width="22" height="14.8" rx="4.5" fill="white" stroke="none"/><path d="M10 8.5v7l6-3.5Z" fill="#ff0033" stroke="none"/>'],
 x:['X','إكس','<path fill="white" stroke="none" fill-rule="evenodd" d="M2 3h6.5L14 10l6-7h2l-7 8.3L22.5 21H16l-5.8-7.5L3.8 21H1.6l7.6-8.8ZM5.2 4.6 16.8 19.4h2.5L7.7 4.6Z"/>'],
}
function feedChannel(a){
 if(a[6]==='pdf')return 'pdf'
 let url
 try{url=new URL(a[4])}catch{return null}
 if(!/^https?:$/.test(url.protocol))return null
 const host=url.hostname.replace(/\.$/,'')
 if(/(^|\.)instagram\.com$/.test(host))return 'instagram'
 if(/(^|\.)(youtube\.com|youtu\.be|youtube-nocookie\.com)$/.test(host))return 'youtube'
 if(/(^|\.)(x\.com|twitter\.com)$/.test(host))return 'x'
 return /\.pdf$/i.test(url.pathname)||url.searchParams.get('format')==='pdf'?'pdf':'website'
}
// Only links that point at a video itself; a post or article that merely embeds one can't be told apart.
function isVideo(a){
 let url
 try{url=new URL(a[4])}catch{return false}
 const host=url.hostname.replace(/\.$/,''),path=url.pathname
 if(/(^|\.)youtu\.be$/.test(host))return path.length>1
 if(/(^|\.)(youtube\.com|youtube-nocookie\.com)$/.test(host))return /^\/(watch$|shorts\/|live\/|embed\/)/.test(path)
 if(/(^|\.)instagram\.com$/.test(host))return /\/(reel|reels|tv)\//.test(path)
 if(/(^|\.)(x\.com|twitter\.com)$/.test(host))return /\/status\/\d+\/video\//.test(path)
 if(/(^|\.)tiktok\.com$/.test(host))return /\/video\//.test(path)
 return false
}
function feedIcon(a){
 const type=feedChannel(a)
 if(!type)return ''
 const [en,ar,shape]=feedIcons[type],label=t(en,ar)
 return '<span class="feed-icon feed-'+type+'" role="img" aria-label="'+label+'" title="'+label+'"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+shape+'</svg></span>'
}
function cards(){const rows=found()
 return '<b>'+rows.length+t(' results',' نتائج')+'</b>'+(rows.map(a=>{
 let [s,d,h,p,url]=a,i=articles().indexOf(a)
 return '<article id=a'+i+'><div class="between"><div class="row"><input aria-label="Select" type=checkbox '+(selected.includes(url)?'checked':'')+' onchange="choose('+i+')"><span class="tile">'+sources[s].split(' ').map(w=>w[0]).join('')+logo(a)+'</span><b dir="auto">'+esc(publisher(a))+'</b>'+feedIcon(a)+(fresh.has(url)?'<span class="badge">'+t('New','جديد')+'</span>':'')+(a[8]?.updated?'<span class="badge">'+t('Updated','محدّث')+'</span>':'')+'</div>'+ib('bookmark('+i+')',10,t('Bookmark','حفظ'),S.saved.includes(url)?'primary':'')+'</div>'+picture(a)+'<h2 class="sp" dir=auto>'+highlight(h)+'</h2><p dir=auto>'+highlight(p)+'</p>'+matched(a)+'<footer class="between"><span>'+esc(publisher(a))+' · '+when(a)+'</span><a target=_blank rel=noopener href="'+esc(url)+'">'+t('Original','المصدر')+'</a></footer></article>'}).join('')||(query?'<p class="sp">'+t('No mentions match your search.','لا توجد إشارات تطابق بحثك.')+'</p>':empty()))
}
function redraw(){$('#cards').innerHTML=cards();updateBar()}
function toggle(arr,url){if(arr.includes(url))arr.splice(arr.indexOf(url),1);else arr.push(url)}
function choose(i){toggle(selected,articles()[i][4]);updateBar()}
function bookmark(i){toggle(S.saved,articles()[i][4]);persist();redraw()}
function updateBar(){$('#bar').innerHTML=page==1&&selected.length?selected.length+t(' selected',' محدد')+btn('go(3)',t('Export PDF','تصدير PDF'),3,'primary')+ib('selected=[];redraw()',11,t('Clear','إلغاء')):''}
function analytics(){
 const a=hits(),graph=(title,rows)=>'<section><h2>'+title+'</h2>'+rows.map(([label,n])=>'<div class="sp"><div class="between"><bdi>'+esc(label)+'</bdi><b>'+n+'</b></div><div class="track"><div style="width:'+100*n/Math.max(1,a.length)+'%"></div></div></div>').join('')+'</section>'
 return '<h1>'+t('Analytics','التحليلات')+'</h1><p>'+statusText()+' · '+a.length+t(' matching articles',' أخبار مطابقة')+'</p><div class="grid">'+graph(t('Mentions by keyword','حسب الكلمة'),S.keys.filter(k=>k.on).map(k=>[k.v,a.filter(x=>matches(x,k)).length]))+graph(t('Sources','المصادر'),sources.map((_,i)=>[outlet(i),a.filter(x=>x[0]==i).length]).filter(x=>x[1]))+'</div>'+btn('csv()',t('Export CSV','تصدير CSV'),16,'primary sp')
}
function csv(){const link=document.createElement('a');link.href=URL.createObjectURL(new Blob(['\ufeffSource,Date,Headline,URL\n'+hits().map(([i,d,h,p,u])=>[sources[i],d,h,u].map(v=>'"'+v.replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"').join(',')).join('\n')],{type:'text/csv'}));link.download='Kuwait-Pulse.csv';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),5000)}
function settings(){return '<div class="list stack"><h1>'+t('Settings','الإعدادات')+'</h1><section class="stack"><h2>'+t('Workspace','مساحة العمل')+'</h2><p>'+(local?t('Keywords are synced with the server. Report selections stay in this browser. Push notifications are not available.','تُزامن الكلمات مع الخادم. تبقى اختيارات التقارير في هذا المتصفح. التنبيهات غير متاحة.'):t('Keywords and report selections are saved in this browser only. Priority is a preference. Push and cloud sync are offline.','تُحفظ الكلمات واختيارات التقارير في هذا المتصفح فقط. الأولوية تفضيل محفوظ. التنبيهات والمزامنة غير متصلة.'))+'</p>'+btn('S.ar=!S.ar;render()',t('العربية','English'),null,'outline')+btn('S.dark=!S.dark;render()',t('Switch theme','تغيير المظهر'),5,'outline')+'</section>'+access()+'</div>'}
function access(){return '<section class="stack"><h2>'+t('Server access','الوصول إلى الخادم')+'</h2><p>'+statusText()+'</p>'+(token?btn('disconnect()',t('Disconnect this browser','فصل هذا المتصفح'),11,'outline'):'<form onsubmit="connect(event)" class="stack"><label>'+t('Access key','مفتاح الوصول')+'<input type=password name=key autocomplete=current-password minlength=24 required></label><button class="primary">'+t('Connect','اتصال')+'</button></form>')+'</section>'}
function connect(e){e.preventDefault();token=e.target.key.value.trim();localStorage.setItem('pulseToken',token);S.run=true;checkPapers();sync().then(render)}
function disconnect(){token=link='';delete S.synced;delete S.sent;delete S.revision;synced='';issues={};localStorage.removeItem('pulseToken');local=false;live=[];scan=null;revision=known=null;fresh.clear();render()}
async function api(path,options={}){
 const r=await fetch(path,{cache:'no-store',...options,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'}})
 if(!r.ok)throw Object.assign(Error(),{status:r.status})
 return r.json()
}
// What the server last confirmed is kept in the browser, so a change that never reached it is sent on the next visit.
function remember(rev,body){revision=S.revision=rev;synced=S.synced=body;delete S.sent;localStorage.setItem('pulse1',JSON.stringify(S))}
function adopt(data){S.keys=data.keys;remember(data.revision,JSON.stringify(data.keys))}
// Sent at once and one at a time; keepalive lets the request finish after the app is closed.
async function pushKeys(){
 if(pushing)return
 pushing=true
 const body=JSON.stringify(S.keys)
 try{
  S.sent=body;localStorage.setItem('pulse1',JSON.stringify(S))
  remember((await api('/api/keywords',{method:'PUT',keepalive:true,body:JSON.stringify({revision,keys:JSON.parse(body)})})).revision,body)
  pushing=false
  if(JSON.stringify(S.keys)!==synced)return pushKeys()
  sync()
 }catch(e){
  pushing=false
  if(e.status==409){adopt(await api('/api/keywords'));render();toast(t('Keywords were updated on another device','تم تحديث الكلمات من جهاز آخر'))}else toast(t('Keywords not saved on the server','تعذر حفظ الكلمات على الخادم'))
 }
}
async function sync(){
 if(!token||syncing)return
 syncing=true
 const was=link;let changed=false
 try{
 const keys=await api('/api/keywords')
 if(revision===null){
  // A never-edited server takes this browser's keywords; otherwise the server list wins.
  // An unsent change from the last visit wins, unless another device has changed the list since.
  const unsent=S.synced&&JSON.stringify(S.keys)!==S.synced&&(keys.revision===S.revision||JSON.stringify(keys.keys)===S.sent)
  if(keys.revision==0||unsent){revision=keys.revision;await pushKeys()}else{adopt(keys);changed=true}
 }else if(JSON.stringify(S.keys)!==synced)await pushKeys()
 else if(keys.revision>revision){adopt(keys);changed=true}
 const [data,runs]=await Promise.all([api('/api/news'),api('/api/scan')])
 // A finished upload shows its results even while monitoring is paused.
 const read=scan?.uploads&&JSON.stringify(scan.uploads)!==JSON.stringify(runs.uploads)
 scan=runs;local=true;link='ok'
 if(known===null||S.run||read){
  if(known)data.articles.forEach(a=>{if(!known.has(a[4]))fresh.add(a[4])})
  known=new Set(data.articles.map(a=>a[4]));changed=changed||JSON.stringify(live)!==JSON.stringify(data.articles);live=data.articles
 }
 }catch(e){local=false;link=e.status==401?'denied':'offline'}
 syncing=false
 const typing=document.activeElement?.matches('input,select,textarea')||modal.open
 if(link!=was&&!typing)render()
 else if(changed){if(page==1)redraw();else if(page==0&&!typing)render();else if(page==0)refreshHome();else if(!typing)render()}
 else if(page==1&&!typing)redraw()
 else if(page==0)refreshHome()
}

// Keep publisher access available even when the monitoring service is offline.
const papers=["https://kuwaittimes.com/archive-pdf/","https://alseyassah.com/عدد-اليوم/","","https://www.arabtimesonline.com/e-paper/","https://www.alraimedia.com/newspaper/pdf","https://www.alqabas.com/account/","https://pdf.alanba.com.kw/","https://www.aljarida.com/الأعداد-السابقة","https://www.annaharkw.com/annahar/Pdfs.aspx","https://alwasat.com.kw/mobile/newspdf.aspx"]
let issues={}
function paperRows(){
 const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Kuwait'}).format(new Date())
 return [4,5,6,7,1,8,9,0,3].map(i=>{
  const item=issues[i]
  let href=papers[i],label=({
   5:t('Subscriber access','دخول المشتركين'),9:t('PDF edition','عدد PDF'),
   6:t('Edition viewer','تصفح العدد'),8:t('PDF archive','أعداد PDF'),
   4:t('PDF editions','أعداد PDF'),7:t('PDF archive','أعداد PDF'),0:t('PDF archive','أعداد PDF')
  })[i]||t('E-paper','النسخة الإلكترونية')
  if(item && /^https:\/\//.test(item.url) && item.day<=today){
   href=item.url
   label=(item.pdf?'PDF · ':t('Posted · ','تاريخ النشر · '))+(item.day===today?t('Today','اليوم'):item.day)
  }
  return '<a class="paperRow" href="'+esc(href)+'" target="_blank" rel="noopener noreferrer">'+icon(1)+'<strong>'+esc(outlet(i))+'</strong><small>'+esc(label)+'</small><span aria-hidden="true">↗</span></a>'
 }).join('')
}
function paperPanel(){
 return '<section><div class="row"><h2>'+t('Daily newspapers','الصحف اليومية')+'</h2><span class="badge">9</span></div><div id="paperList">'+paperRows()+'</div></section>'
}

let checkingPapers=false
async function checkPapers(){
 if(!token||checkingPapers||document.hidden)return
 const session=token
 checkingPapers=true
 try{
  const result=await api('/api/editions',{signal:AbortSignal.timeout(30000)})
  if(token===session)issues=result
 }catch{issues={}}
 finally{
  checkingPapers=false
  const list=$('#paperList')
  if(list)list.innerHTML=paperRows()
 }
}
if(typeof window!=='undefined'){
 window.addEventListener('focus',checkPapers)
 window.setInterval(checkPapers,300000)
 checkPapers()
}
