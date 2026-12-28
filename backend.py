"""Single-user pilot. Bind to loopback only. RSS collection is an explicit operator action."""
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
import sqlite3, os, re, time, sys, html, json, logging, hashlib
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse
import xml.etree.ElementTree as XML
import subprocess
from scan import process, TZ, datetime, next_scan

app=FastAPI(title='Kuwait Pulse pilot')
app.mount('/desk',StaticFiles(directory='dist',html=True),name='desk')
FEEDS={0:'https://kuwaittimes.com/rssFeed/0',1:'https://alseyassah.com/rssFeed/0/',3:'https://www.arabtimesonline.com/rssFeed/0/'}
def db():
    c=sqlite3.connect(os.getenv('PULSE_DB','pulse.db'),timeout=30)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS articles(source INTEGER,published TEXT,title TEXT,summary TEXT,url TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY,source INTEGER,checked TEXT,status TEXT,items INTEGER);
    CREATE TABLE IF NOT EXISTS editions(digest TEXT PRIMARY KEY,day TEXT,url TEXT,report TEXT);
    """)
    return c

def read(url,limit=4_000_000):
    return subprocess.run(['curl','-fsSL','--proto-redir','=https','--max-redirs','3','--max-time','60','--max-filesize',str(limit),
                           '-A','KuwaitPulsePilot/0.1',url],check=True,stdout=subprocess.PIPE).stdout

def parse(i,data):
    if b'<!DOCTYPE' in data.upper():raise ValueError('Unsupported XML')
    records=[]
    for item in XML.fromstring(data).findall('./channel/item'):
        url=(item.findtext('link') or '').strip()
        if urlparse(url).scheme!='https' or urlparse(url).netloc!=urlparse(FEEDS[i]).netloc:continue
        title=(item.findtext('title') or '').strip()
        if not title:continue
        stamp=parsedate_to_datetime(item.findtext('pubDate'))
        if not stamp.tzinfo:raise ValueError('Unknown publication timezone')
        body=html.unescape(re.sub('<[^>]+>',' ',item.findtext('description') or ''))
        records.append((i,stamp.astimezone(TZ).strftime('%Y-%m-%dT%H:%M'),title,' '.join(body.split())[:600],url))
    if not records:raise ValueError('Empty or changed RSS format')
    return records

def ingest(i,data):
    rows=parse(i,data)
    with db() as c:
        c.executemany('INSERT OR REPLACE INTO articles VALUES (?,?,?,?,?)',rows)
    return len(rows)
def poll():
    for i,url in FEEDS.items():
        n=0
        try:
            n=ingest(i,read(url))
            status='RSS retrieved'
        except Exception as exc:
            logging.exception('Source %s',i)
            status='Failed '+type(exc).__name__
        stamp=datetime.now(TZ).isoformat(timespec='seconds')
        with db() as c:c.execute('INSERT INTO attempts(source,checked,status,items) VALUES(?,?,?,?)',(i,stamp,status,n))
        print(stamp,i,status,n,flush=True)

@app.get('/api/news')
def news():
    with db() as c:
        rows=c.execute('SELECT * FROM articles ORDER BY published DESC LIMIT 2000').fetchall()
        health={}
        for i in FEEDS:
            event=c.execute('SELECT checked,status,items FROM attempts WHERE source=? ORDER BY id DESC LIMIT 1',(i,)).fetchone()
            if event:health[i]={'status':f'{event[1]} · {event[2]} · {event[0][:16]}'}
        return dict(articles=rows,health=health)
@app.get('/api/editions')
def editions():
    with db() as c:
        return [dict(url=url,**json.loads(report)) for url,report in c.execute('SELECT url,report FROM editions ORDER BY day DESC')]
def edition(day):
    data=read('https://kuwaittimes.com/archive-pdf/').decode()
    url=f'https://kuwaittimes.com/uploads/pdf/{day:%Y/%m/%d}/kt_pdf-{day:%Y%m%d}-1.pdf'
    if url not in data:raise ValueError('No matching issue in publisher archive')
    payload=read(url,80_000_000)
    digest=hashlib.sha256(payload).hexdigest()
    Path('cache').mkdir(exist_ok=True)
    path=Path('cache')/(digest+'.pdf')
    if not path.exists():path.write_bytes(payload)
    result=process(path,day)
    with db() as c:c.execute('INSERT OR REPLACE INTO editions VALUES(?,?,?,?)',(digest,str(day),url,json.dumps(result)))
    print(result,flush=True)
    return result
if __name__=='__main__':
    cmd=sys.argv[1]
    if cmd=='once':poll()
    elif cmd=='rss':
        while True:
            poll()
            time.sleep(max(300,int(os.getenv('PULSE_SECONDS','900'))))
    elif cmd=='scan':edition(datetime.fromisoformat(sys.argv[2]).date())
    elif cmd=='night':
        while True:
            try:edition(datetime.now(TZ).date())
            except Exception:logging.exception('Newspaper retry scheduled')
            now=datetime.now(TZ)
            time.sleep(max(1,(next_scan(now)-now).total_seconds()))
