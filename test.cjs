const fs=require('fs'),vm=require('vm'),assert=require('assert')
const dom={documentElement:{},body:{},activeElement:null,querySelector:()=>({}),querySelectorAll:()=>[]}
let ctx=vm.createContext({assert,URL,localStorage:{getItem:()=>null,setItem(){},removeItem(){}},document:dom,setTimeout,clearTimeout,scrollTo(){}})
vm.runInContext(['dist/data.js','dist/app.js'].map(f=>fs.readFileSync(f,'utf8')).join('\n')+`
assert(matches([0,'','الغـذاء_والتغذيه',''],key('الغذاء والتغذية')))
assert(!matches([0,'','PAFNKWT',''],{...key('PAFN'),mode:1}))
assert(matches([0,'','PAFN.',''],{...key('pafn'),mode:1}))
assert(!matches([0,'','PAFN','sports'],{...key('PAFN'),exclude:'sports'}))
assert(matches([0,'','PAFN',''],{...key('هيئة'),aliases:'PAFN'}))
assert(!matches([0,'','PAFN',''],{...key('PAFN'),source:1}))
assert.equal(hits().length,5)
query='pafn';assert.equal(filtered().length,2)
source=2;assert.equal(filtered().length,0)
resetFilters();from='2026-12-01';assert.equal(filtered().length,2)
resetFilters()
for(const [path,type] of [
 ['example.com/story','website'],['example.com/issue.PDF#page=3','pdf'],
 ['example.com/read?format=pdf','pdf'],['www.instagram.com/p/abc','instagram'],
 ['m.youtube.com/watch','youtube'],['youtu.be/abc','youtube'],
 ['x.com/user/status/1','x'],['twitter.com/user','x'],
 ['notx.com/article','website'],['instagram.com.example.org','website']
])assert.equal(feedChannel([0,'','','','https://'+path]),type)
const edition=[0,'','','','https://example.org/issue',[],'pdf']
assert.equal(feedChannel(edition),'pdf')
assert.equal(feedIcon([0,'','','','invalid']),'')
assert(cards().includes('class="feed-icon feed-website"'))
S.ar=true
assert(feedIcon(edition).includes('aria-label="النسخة الورقية"'))
S.ar=false
// server-verified matches in full text, live records, and newly arrived items first
assert(matches([0,'','x','',  'u',['PAFN']],key('PAFN')))
assert(!matches([0,'','x','','u',['PAFN']],{...key('PAFN'),on:false}))
live=[[10,'2026-12-01T10:00','Old web item PAFN','','https://example.com/a',['PAFN'],'web']]
fresh.add('https://example.com/a');assert.equal(articles()[0][4],'https://example.com/a')
assert.equal(publisher(articles()[0]),'example.com')
live=[[1,archive[1][1],archive[1][2],'',encodeURI(archive[1][4]),[],'rss']]
assert.equal(articles().length,archive.length)
`,ctx)
// Python and JavaScript must agree on matching.
module.exports=ctx
if(process.argv[2]==='match'){
 const cases=JSON.parse(fs.readFileSync(0,'utf8'))
 ctx.cases=cases
 console.log(JSON.stringify(vm.runInContext('cases.map(([text,k])=>matches([0,"",text,""],{...key(""),...k}))',ctx)))
}
