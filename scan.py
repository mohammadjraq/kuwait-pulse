"""Run on a trusted edition inside an isolated worker. Never serve this cache publicly."""
import hashlib, json, os, subprocess, re, fitz, csv, io
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
TZ=ZoneInfo('Asia/Kuwait')
def next_scan(now):
    t=now.astimezone(TZ)
    step=5 if t.hour<2 else 10 if t.hour<4 else 15 if t.hour<6 else 30 if t.hour<12 else 60
    return t.replace(second=0,microsecond=0)+timedelta(minutes=step-t.minute%step)

def read_page(args):
    path,i,folder=args
    target=folder/f'{i+1}.json'
    if target.exists() and json.loads(target.read_text())['ok']: return True
    with fitz.open(path) as doc:
        page=doc[i]
        words=page.get_text('words')
        # A rich Latin text layer needs no OCR. Arabic layers can be garbled, and the cover is always checked.
        text=''.join(w[4] for w in words)
        if i and len(words)>=int(os.getenv('OCR_SKIP_WORDS','150')) and len(re.findall('[A-Za-z]',text))>len(text)*.8:
            target.write_text(json.dumps(dict(native=words,ocr=[],confidence=None,ok=True,dpi=None),ensure_ascii=False))
            return True
        for dpi in (150,220):
            pix=page.get_pixmap(dpi=dpi,colorspace=fitz.csGRAY)
            proc=subprocess.run(['tesseract','stdin','stdout','-l','eng+ara','--psm','3','tsv'],input=pix.tobytes('png'),capture_output=True,timeout=360,check=True,env={'PATH':os.environ.get('PATH',''),'OMP_THREAD_LIMIT':'1'})
            tokens=[]
            if not proc.stdout.startswith(b'level'):raise RuntimeError(proc.stderr)
            for w in csv.DictReader(io.StringIO(proc.stdout.decode()),delimiter='\t',quoting=csv.QUOTE_NONE):
                if not w['text']:continue
                x,y,a,b=[int(w[k])*72/dpi for k in ('left','top','width','height')]
                tokens.append([x,y,x+a,y+b,w['text'],float(w['conf'])])
            mean=sum(w[-1] for w in tokens)/max(len(tokens),1)
            ok=len(tokens)>=20 and mean>=75
            if ok:break
        target.with_suffix('.tmp').write_text(json.dumps(dict(native=words,ocr=tokens,confidence=mean,ok=ok,dpi=dpi),ensure_ascii=False))
        target.with_suffix('.tmp').replace(target)
        print(i+1,len(words),len(tokens),round(mean,1),ok,flush=True)
        return ok

def process(path,day,cache='cache',verify=True):
    """verify=False skips the cover date check: the person uploading the issue states its date."""
    folder=Path(cache)/hashlib.sha256(Path(path).read_bytes()).hexdigest()
    folder.mkdir(parents=True,exist_ok=True)
    expected,arabic,ar_date=None,False,''
    with fitz.open(path) as doc:
        n=len(doc)
        if verify:
            cover=' '.join(doc[0].get_text().upper().split())
            cover=re.sub(r'[‎‏‪-‮]', '', cover)
            expected=re.search(r'(\d+) (?:PAGES|صفحة)',cover)
            month='يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر'.split()[day.month-1]
            ar_date=f'{day.day} {month} {day.year}'
            arabic=bool(re.search(rf'(?<![0-9]){ar_date}|{day.year} {month} *{day.day}(?![0-9])',cover[:180]))
            # Some Arabic mastheads sit late in extraction order but print "MONDAY 28 DECEMBER 2026".
            masthead=f"{day:%A} {day.day} {day:%B} {day.year}".upper() in cover
            # Al Wasat prints "2027 يناير1/ـ ه1448" well into the cover text.
            wasat=re.search(rf'{day.year} {month} *{day.day} */ *ـ? *ه',cover)
            if wasat:expected=re.search(r'صفحة *ـ* *([0-9]+)',cover) or expected
            if arabic or masthead:expected=re.search(r'صفحة *([0-9]+)',cover[:180] if arabic else cover) or expected
            if not arabic and not masthead and not wasat and day.strftime('%B %d, %Y').upper().replace(' 0',' ') not in cover.replace(' 0',' '):raise ValueError('Unverified cover date')
    if n>int(os.getenv('OCR_MAX_PAGES','100')):raise ValueError('Too many pages')
    with ProcessPoolExecutor(max_workers=int(os.getenv('OCR_WORKERS','2'))) as pool:
        flags=list(pool.map(read_page,[(path,i,folder) for i in range(n)]))
    recognized=' '.join(w[4] for w in json.loads((folder/'1.json').read_text())['ocr'])
    conflict=arabic and ar_date not in recognized
    if conflict:flags[0]=False
    return dict(date_review=conflict,day=str(day),cache=str(folder),pages=n,passed=sum(flags),review=[i+1 for i,v in enumerate(flags) if not v],expected=int(expected[1]) if expected else None,complete=bool((expected and int(expected[1])==n or not verify) and all(flags)))
if __name__=='__main__':
    import sys
    print(process(sys.argv[1],datetime.fromisoformat(sys.argv[2]).date(),sys.argv[3]))
