// Report customization screen: themes, live preview, article order and export.
let design=freshDesign('default'),base='default',dirty=false,themes=[],preferred='',pages=[],pageNo=0,zoom=100,openGroups=new Set(['text']),drawn='',drawing=0,timer,saveTimer,naming=''
const rowsNow=()=>{const all=new Map(articles().map(a=>[a[4],a]));return selected.map(u=>all.get(u)).filter(Boolean)}
const presetName=id=>({default:t('Default','الافتراضي'),corporate:t('Corporate','مؤسسي'),government:t('Government','حكومي'),minimalist:t('Minimalist','بسيط')})[id]
const custom=()=>themes.find(x=>x.id===base)
const savedValues=()=>custom()?.design||PRESETS[base]||PRESETS.default
const storageFailed=()=>toast(t('This browser could not store the design','تعذر حفظ التصميم في هذا المتصفح'))

function keepDraft(){clearTimeout(saveTimer);saveTimer=setTimeout(()=>dbSet('draft',{design,base,dirty}).catch(storageFailed),300)}
async function loadThemes(){
 try{
  const [list,pref,draft]=await Promise.all(['themes','preferred','draft'].map(dbGet))
  themes=list||[];preferred=pref||''
  if(draft?.dirty){design={...BASE,...draft.design};base=draft.base;dirty=true}
  else useTheme(preferred||draft?.base||'default',true)
 }catch{storageFailed()}
 if(page==3)render()
}
function useTheme(id,quiet){
 const saved=themes.find(x=>x.id===id),keep={org:design.org,dept:design.dept,title:design.title}
 base=saved?id:PRESETS[id]?id:'default'
 design=saved?{...BASE,...JSON.parse(JSON.stringify(saved.design))}:freshDesign(base,keep)
 dirty=false
 if(!quiet){keepDraft();render()}
}
function change(key,value,redo){
 design[key]=value;dirty=true;keepDraft()
 if(redo)return render()
 const status=$('#themeStatus');if(status)status.textContent=themeLabel()
 schedule()
}
function setMargin(side,value){change('margins',{...design.margins,[side]:value})}
async function upload(input,key){
 const file=input.files[0]
 if(!file)return
 toast(t('Reading file…','جارٍ قراءة الملف…'))
 try{
  const data=await readArtwork(file,key=='logo'?{maxW:600,maxH:300,png:true}:{})
  if(key=='bg')design.margins=await safeArea(data)
  change(key,data,true);toast(t('File added','تمت إضافة الملف'))
 }catch(e){toast(e.message=='size'?t('The file is larger than 15 MB','الملف أكبر من 15 ميغابايت'):t('Could not read that file. Use PNG, JPG or PDF.','تعذرت قراءة الملف. استخدم PNG أو JPG أو PDF.'))}
}
function clearArt(key){if(key=='bg')design.margins=null;change(key,'',true)}
const themeLabel=()=>(custom()?.name||presetName(base))+(dirty?t(' — unsaved changes',' — تغييرات غير محفوظة'):'')+(preferred===base&&!dirty?t(' · default',' · الافتراضي للتقارير'):'')

async function writeThemes(){try{await dbSet('themes',themes);await dbSet('preferred',preferred);keepDraft()}catch{storageFailed()}}
function askName(mode){naming=mode;render();$('#themeName')?.select()}
function saveName(e){
 e.preventDefault()
 const name=e.target.elements.name.value.trim()
 if(!name)return
 if(naming=='rename'&&custom())custom().name=name
 else{const id='t'+Date.now().toString(36);themes.push({id,name,design:JSON.parse(JSON.stringify(design))});base=id;dirty=false;toast(t('Theme saved','تم حفظ القالب'))}
 naming='';writeThemes();render()
}
function updateTheme(){custom().design=JSON.parse(JSON.stringify(design));dirty=false;writeThemes();render();toast(t('Theme saved','تم حفظ القالب'))}
function duplicateTheme(){const id='t'+Date.now().toString(36);themes.push({id,name:(custom()?.name||presetName(base))+t(' copy',' - نسخة'),design:JSON.parse(JSON.stringify(design))});base=id;dirty=false;writeThemes();render()}
function deleteTheme(){
 if(!custom()||!confirm(t('Delete this theme?','حذف هذا القالب؟')))return
 themes=themes.filter(x=>x.id!==base);if(preferred===base)preferred=''
 useTheme('default',true);writeThemes();render()
}
function preferTheme(){preferred=base;writeThemes();render();toast(t('New reports will use this theme','ستستخدم التقارير الجديدة هذا القالب'))}
function resetDesign(){const keep=custom()?{}:{org:design.org,dept:design.dept,title:design.title};design={...BASE,...JSON.parse(JSON.stringify(savedValues())),...keep};dirty=false;keepDraft();render()}

const field=(label,key,max=60,placeholder='')=>'<label>'+label+'<input dir=auto maxlength='+max+' value="'+esc(design[key])+'" placeholder="'+placeholder+'" oninput="change(\''+key+'\',this.value)"></label>'
const color=(label,key)=>'<label class="swatch"><input type=color value="'+design[key]+'" oninput="change(\''+key+'\',this.value)">'+label+'</label>'
const choice=(label,key,list)=>'<label>'+label+'<select onchange="change(\''+key+'\',this.value)">'+list.map(([v,l])=>'<option value="'+v+'" '+(design[key]==v?'selected':'')+'>'+l+'</option>').join('')+'</select></label>'
const range=(label,value,min,max,step,call)=>'<label>'+label+' <output>'+value+'</output><input class="range" type=range min='+min+' max='+max+' step='+step+' value="'+value+'" oninput="this.previousElementSibling.value=this.value;'+call+'"></label>'
const check=(label,key)=>'<label class="row"><input type=checkbox '+(design[key]?'checked':'')+' onchange="change(\''+key+'\',this.checked,true)">'+label+'</label>'
const artwork=(label,key,accept)=>'<div class="artwork"><label>'+label+'<input type=file accept="'+accept+'" onchange="upload(this,\''+key+'\')"></label>'+(design[key]?'<div class="row"><img alt="" src="'+design[key]+'">'+btn('clearArt(\''+key+'\')',t('Remove','إزالة'),11,'link')+'</div>':'')+'</div>'
const group=(id,title,body)=>'<details '+(openGroups.has(id)?'open':'')+' ontoggle="this.open?openGroups.add(\''+id+'\'):openGroups.delete(\''+id+'\')"><summary>'+title+'</summary>'+body+'</details>'

function studio(rows){
 const chips=[...Object.keys(PRESETS).map(id=>[id,presetName(id)]),...themes.map(x=>[x.id,esc(x.name)])]
 const fonts=script=>Object.entries(FONTS[script]).map(([v,[l]])=>[v,l])
 const art='image/png,image/jpeg,application/pdf'
 return '<section class="stack"><h2>'+t('Theme','القالب')+'</h2><div class="chips">'+chips.map(([id,l])=>'<button class="'+(id===base?'on':'')+'" aria-pressed='+(id===base)+' onclick="useTheme(\''+id+'\')">'+(id===preferred?'★ ':'')+l+'</button>').join('')+'</div><p id="themeStatus" class="found">'+themeLabel()+'</p>'
 +(naming?'<form class="row" onsubmit="saveName(event)"><input id="themeName" name="name" maxlength=40 required aria-label="'+t('Theme name','اسم القالب')+'" placeholder="'+t('Theme name','اسم القالب')+'" value="'+esc(naming=='rename'?custom()?.name||'':t('My theme','قالبي'))+'"><button class="primary">'+t('Save','حفظ')+'</button><button type=button onclick="naming=\'\';render()">'+t('Cancel','إلغاء')+'</button></form>'
 :'<div class="chips tools">'+(custom()?btn('updateTheme()',t('Save changes','حفظ التغييرات'),null,'outline')+btn("askName('rename')",t('Rename','إعادة تسمية'),null,'outline')+btn('deleteTheme()',t('Delete','حذف'),null,'outline danger'):'')+btn("askName('save')",t('Save as template','حفظ كقالب'),null,'outline')+btn('duplicateTheme()',t('Duplicate','تكرار'),null,'outline')+btn('preferTheme()',t('Set as default','تعيين كافتراضي'),null,'outline')+btn('resetDesign()',t('Reset','إعادة ضبط'),null,'outline')+'</div>')
 +group('text',t('Titles and organization','العناوين والجهة'),field(t('Report title','عنوان التقرير'),'title',55,t('Media briefing','التقرير الإعلامي'))+field(t('Organization','الجهة'),'org',55)+field(t('Department','الإدارة'),'dept',55))
 +group('brand',t('Logo, cover and letterhead','الشعار والغلاف والورق الرسمي'),artwork(t('Organization logo (PNG, JPG)','شعار الجهة (PNG، JPG)'),'logo','image/png,image/jpeg')+artwork(t('Custom cover page (PNG, JPG, PDF)','صفحة غلاف خاصة (PNG، JPG، PDF)'),'coverImg',art)+(design.coverImg?check(t('Print the report title on the cover','طباعة عنوان التقرير على الغلاف'),'coverText'):check(t('Include a cover page','إضافة صفحة غلاف'),'cover'))
  +artwork(t('Page background or letterhead (PNG, JPG, PDF)','خلفية الصفحة أو الورق الرسمي (PNG، JPG، PDF)'),'bg',art)
  +(design.bg&&design.margins?'<p class="found">'+t('Content margins were set from the letterhead. Adjust if needed.','ضُبطت الهوامش حسب الورق الرسمي. يمكنك تعديلها.')+'</p><div class="pair">'+[['top',t('Top','أعلى'),400],['bottom',t('Bottom','أسفل'),300],['left',t('Left','يسار'),220],['right',t('Right','يمين'),220]].map(([s,l,max])=>range(l,design.margins[s],20,max,2,"setMargin('"+s+"',+this.value)")).join('')+'</div>':''))
 +group('colors',t('Colors','الألوان'),'<div class="pair">'+color(t('Primary','الأساسي'),'primary')+color(t('Secondary','الثانوي'),'secondary')+color(t('Text','النص'),'ink')+color(t('Page','الصفحة'),'paper')+color(t('Keyword highlight','تمييز الكلمات'),'mark')+color(t('Borders','الحدود'),'borderColor')+'</div>'+check(t('Monochrome images','صور بلون واحد'),'mono'))
 +group('type',t('Fonts and sizes','الخطوط والأحجام'),choice(t('English font','الخط الإنجليزي'),'fontEn',fonts('en'))+choice(t('Arabic font','الخط العربي'),'fontAr',fonts('ar'))+range(t('Headline size','حجم العنوان'),design.headSize,18,34,1,"change('headSize',+this.value)")+range(t('Body text size','حجم النص'),design.bodySize,13,24,1,"change('bodySize',+this.value)"))
 +group('layout',t('Header, footer and borders','الرأس والتذييل والحدود'),choice(t('Header design','تصميم الرأس'),'header',[['band',t('Color band','شريط ملون')],['rule',t('Underlined','بخط سفلي')],['centered',t('Centered formal','رسمي في الوسط')],['minimal',t('Minimal','مبسط')]])+field(t('Header text','نص الرأس'),'headerText',70)+choice(t('Footer design','تصميم التذييل'),'footer',[['rule',t('Line','خط')],['band',t('Color band','شريط ملون')],['minimal',t('Minimal','مبسط')]])+field(t('Footer text','نص التذييل'),'footerText',70)
  +choice(t('Article border','حدود الخبر'),'border',[['card',t('Rounded card','بطاقة مستديرة')],['accent',t('Accent edge','حافة ملونة')],['line',t('Square frame','إطار مربع')],['none',t('None','بدون')]])+choice(t('Separator','الفاصل'),'separator',[['line',t('Line','خط')],['double',t('Double line','خط مزدوج')],['dots',t('Dotted','منقط')],['none',t('None','بدون')]]))
 +group('extras',t('Watermark, page numbers and QR','العلامة المائية والترقيم ورمز QR'),field(t('Watermark text','نص العلامة المائية'),'watermark',30)+range(t('Watermark opacity','شفافية العلامة'),design.wmAlpha,.02,.4,.01,"change('wmAlpha',+this.value)")+check(t('Page numbers','ترقيم الصفحات'),'pageNumbers')+check(t('QR codes for videos','رمز QR للفيديو'),'qr'))
 +'</section><section><h2>'+t('Articles','الأخبار')+' <span class="badge">'+rows.length+'</span></h2>'+rows.map((a,i)=>'<div class="row order"><b>'+(i+1)+'</b><div dir=auto>'+esc(a[2])+'</div>'+'<button onclick="move('+i+',-1)" '+(i?'':'disabled')+' aria-label="'+t('Move up','رفع')+'">↑</button><button onclick="move('+i+',1)" '+(i<rows.length-1?'':'disabled')+' aria-label="'+t('Move down','خفض')+'">↓</button>'+ib("drop("+i+")",11,t('Remove','إزالة'))+'</div>').join('')+'</section>'
}
function reports(){
 const rows=rowsNow()
 const saved='<section><h2>'+t('Saved report selections','اختيارات التقارير المحفوظة')+'</h2>'+S.reports.map((r,i)=>btn('restore('+i+')',esc(r.title)+' · '+r.day+' ('+r.urls.length+')',3,'mini')).join('')+'</section>'
 if(!rows.length)return '<div class="list stack"><h1>'+t('Reports','التقارير')+'</h1><section><h2>'+t('Media briefing','التقرير الإعلامي')+'</h2><p class="sp">'+t('Select articles in the feed to create an A4 briefing.','حدّد الأخبار لإنشاء تقرير بحجم A4.')+'</p>'+btn('go(1)',t('Choose articles','اختيار الأخبار'),1,'primary')+'</section>'+saved+'</div>'
 queueMicrotask(()=>{paint();schedule(0)})
 return '<h1>'+t('Customize report','تخصيص التقرير')+'</h1><div class="studio"><div class="stack">'+studio(rows)+saved+'</div><section class="preview"><div class="between bar"><div class="row">'+'<button id="prev" onclick="turn(-1)" aria-label="'+t('Previous page','الصفحة السابقة')+'">'+(S.ar?'›':'‹')+'</button><span id="pageNo" dir=ltr>…</span><button id="next" onclick="turn(1)" aria-label="'+t('Next page','الصفحة التالية')+'">'+(S.ar?'‹':'›')+'</button></div><div class="row"><button onclick="setZoom(-25)" aria-label="'+t('Zoom out','تصغير')+'">−</button><button id="zoomLevel" onclick="setZoom(0)" title="'+t('Fit width','ملاءمة العرض')+'">'+zoom+'%</button><button onclick="setZoom(25)" aria-label="'+t('Zoom in','تكبير')+'">+</button></div></div><div id="viewport" dir=ltr></div><div class="actions">'+btn('exportPDF()',t('Download PDF','تنزيل PDF'),16,'primary')+'</div></section></div>'
}
function paint(){
 const view=$('#viewport')
 if(!view)return
 if(!pages.length){view.innerHTML='<p class="sp">'+t('Preparing preview…','جارٍ إعداد المعاينة…')+'</p>';return}
 pageNo=Math.max(0,Math.min(pageNo,pages.length-1))
 const {src,links}=pages[pageNo]
 view.innerHTML='<div class="sheet" style="width:'+zoom+'%"><img alt="'+t('Report page ','صفحة التقرير ')+(pageNo+1)+'" src="'+src+'">'+links.map(([x,y,w,h,url])=>'<a target=_blank rel=noopener href="'+esc(url)+'" aria-label="'+t('Open original source','فتح المصدر الأصلي')+'" style="left:'+x/8.4+'%;top:'+y/11.88+'%;width:'+w/8.4+'%;height:'+h/11.88+'%"></a>').join('')+'</div>'
 $('#pageNo').textContent=(pageNo+1)+' / '+pages.length
 $('#prev').disabled=!pageNo;$('#next').disabled=pageNo==pages.length-1;$('#zoomLevel').textContent=zoom+'%'
}
function turn(n){pageNo+=n;paint();$('#viewport').scrollTop=0}
function setZoom(n){zoom=n?Math.max(50,Math.min(300,zoom+n)):100;paint()}
function move(i,n){selected.splice(i+n,0,selected.splice(i,1)[0]);render()}
function drop(i){selected.splice(selected.indexOf(rowsNow()[i][4]),1);render()}

// Outlet logos and article images are fetched through our own server: a canvas cannot be exported with other sites' images.
const remote=new Map()
function proxied(url){
 if(!token||!local)return null
 if(!remote.has(url))remote.set(url,fetch('/api/image?u='+encodeURIComponent(url),{headers:{Authorization:'Bearer '+token},signal:AbortSignal.timeout(20000)})
  .then(r=>{if(!r.ok)throw Error();return r.blob()}).then(readURL).then(loadImage).catch(()=>{setTimeout(()=>remote.delete(url),60000);return null}))
 return remote.get(url)
}
async function assetsFor(rows){
 return new Map(await Promise.all(rows.map(async a=>{
  if(!a[8])return [a[4],{}]
  const [logo,image]=await Promise.all([proxied('https://www.google.com/s2/favicons?sz=64&domain='+new URL(a[4]).hostname),a[8].image?proxied(a[8].image):null])
  return [a[4],{logo,image}]
 })))
}
const decoded=new Map()
async function artFor(d){
 const art={}
 for(const k of IMAGE_KEYS)if(d[k]){if(!decoded.has(d[k]))decoded.set(d[k],loadImage(d[k]));art[k]=await decoded.get(d[k])}
 return art
}
const signature=rows=>JSON.stringify([design,rows,S.ar,local,reportDay(),S.keys.map(k=>[k.v,k.on])],(k,v)=>IMAGE_KEYS.includes(k)&&v?v.length+v.slice(-40):v)
function schedule(delay=250){clearTimeout(timer);timer=setTimeout(refresh,delay)}
// Redraws only when something visible changed, and drops results that a newer change has overtaken.
async function refresh(){
 const rows=rowsNow(),key=signature(rows)
 if(!rows.length||key===drawn)return true
 const run=++drawing,d={...design}
 $('#viewport')?.classList.add('busy')
 try{
  const out=await drawReport(d,rows,await assetsFor(rows),await artFor(d))
  if(run!==drawing)return false
  pages=out;drawn=key
 }catch(e){console.error(e);toast(t('Could not build the preview','تعذر إعداد المعاينة'));return false}
 $('#viewport')?.classList.remove('busy');paint()
 return true
}
async function exportPDF(){
 clearTimeout(timer)
 while(signature(rowsNow())!==drawn)if(!await refresh()&&signature(rowsNow())===drawn)break;else if(!pages.length)return
 const doc=new jspdf.jsPDF({unit:'mm',format:'a4'})
 pages.forEach(({src,links},i)=>{if(i)doc.addPage();doc.addImage(src,'JPEG',0,0,210,297);links.forEach(([x,y,w,h,url])=>doc.link(x/4,y/4,w/4,h/4,{url}))})
 const day=reportDay()
 doc.save('Kuwait-Pulse-'+day.replaceAll('/','-')+'.pdf')
 const kept=Object.fromEntries(Object.entries(design).filter(([k])=>!IMAGE_KEYS.includes(k)))
 S.reports.unshift({title:reportName(design),day,themeId:base,design:kept,urls:selected.slice()});S.reports=S.reports.slice(0,20);render()
}
function restore(i){
 const r=S.reports[i],theme=themes.find(x=>x.id===r.themeId)
 selected=r.urls.slice();pageNo=0
 base=theme?r.themeId:PRESETS[r.themeId]?r.themeId:'default'
 // Artwork is not copied into each saved selection: it comes from the theme it was saved with.
 const art=theme?Object.fromEntries(IMAGE_KEYS.map(k=>[k,theme.design[k]||''])):{}
 design={...BASE,...(r.design||{title:r.title,org:r.org,secondary:r.accent||BASE.secondary,qr:r.qr}),...art}
 dirty=true;keepDraft();render();scrollTo(0,0)
}
render();loadThemes();sync();setInterval(sync,60000)
