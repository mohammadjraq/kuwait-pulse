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
page=1;assert(feed().includes('type=search'));assert(!/<select|type=date|<h1/.test(feed()));assert.equal(feed().match(/<article/g).length,5);assert(feed().includes('<b>5 results</b>'));
query='seafood';assert.equal(feed().match(/<article/g).length,1);query='كونا';S.ar=true;assert.equal(feed().match(/<article/g).length,1);S.ar=false;query='zzz';assert(feed().includes('No mentions match your search.'));query='';page=0
for(const [path,type] of [
 ['example.com/story','website'],['example.com/issue.PDF#page=3','pdf'],
 ['example.com/read?format=pdf','pdf'],['www.instagram.com/p/abc','instagram'],
 ['m.youtube.com/watch','youtube'],['youtu.be/abc','youtube'],
 ['x.com/user/status/1','x'],['twitter.com/user','x'],
 ['notx.com/article','website'],['instagram.com.example.org','website']
])assert.equal(feedChannel([0,'','','','https://'+path]),type)
for(const [path,video] of [
 ['www.youtube.com/watch?v=abc',true],['youtu.be/abc',true],['youtube.com/shorts/abc',true],['youtube.com/@channel',false],
 ['www.instagram.com/reel/abc/',true],['www.instagram.com/p/abc',false],['x.com/user/status/1/video/1',true],
 ['x.com/user/status/1',false],['kuwaittimes.com/article/1/video-report',false]
])assert.equal(isVideo([0,'','','','https://'+path]),video,path)
const edition=[0,'','','','https://example.org/issue',[],'pdf']
assert.equal(feedChannel(edition),'pdf')
assert.equal(feedIcon([0,'','','','invalid']),'')
assert(cards().includes('class="feed-icon feed-website"'))
S.ar=true
assert(feedIcon(edition).includes('aria-label="النسخة الورقية"'))
S.ar=false
// server-verified matches in full text and live records, ordered newest first by the minute
assert(matches([0,'','x','',  'u',['PAFN']],key('PAFN')))
assert(!matches([0,'','x','','u',['PAFN']],{...key('PAFN'),on:false}))
live=[[10,'2026-12-01T10:00','Old web item PAFN','','https://example.com/a',['PAFN'],'web']]
fresh.add('https://example.com/a');assert.notEqual(articles()[0][4],'https://example.com/a')
assert.equal(publisher(live[0]),'example.com')
live=[[0,'2027-01-01T10:01','later','','https://example.com/later',[],'rss'],[0,'2027-01-01T10:02','latest','','https://example.com/latest',[],'rss']]
assert.deepEqual(Array.from(articles().slice(0,2),a=>a[2]),['latest','later'])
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
