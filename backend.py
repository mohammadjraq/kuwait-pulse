"""API for one owner. Every /api route needs ADMIN_TOKEN; only /health is public."""
import hashlib, hmac, json, os
from datetime import date, datetime, timedelta
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
import agent
import gdelt
import social
import websearch
import workers as pipeline
from matching import norm
from sources import NAMES, UNAVAILABLE, LIMITED, RSS, WEBSITES, PDF_INDEX, DOMAINS, disabled
from store import TZ, db, get_keywords, set_keywords, matched_articles, now

app = FastAPI(title='Kuwait Pulse', docs_url=None, redoc_url=None, openapi_url=None)
WORKERS = ('monitor', 'scanner', 'backfill', 'agent')
UPLOAD_LIMIT = 80_000_000
# Publishers that print a newspaper (all but the KUNA wire), with the site an uploaded result links to.
PAPERS = {i: ('https://www.annaharkw.com/Home' if i == 8 else f'https://{d}/') for d, i in DOMAINS.items() if i != 2}


def owner(authorization: str = Header('')):
    token = os.getenv('ADMIN_TOKEN', '')
    if len(token) < 24:
        raise HTTPException(503, 'ADMIN_TOKEN is not configured (at least 24 characters)')
    if not hmac.compare_digest(authorization.encode(), f'Bearer {token}'.encode()):
        raise HTTPException(401, 'Access key required')


api = [Depends(owner)]


class Keyword(BaseModel):
    model_config = ConfigDict(extra='ignore')
    v: str = Field(max_length=80)
    on: bool = True
    mode: int = Field(0, ge=0, le=1)
    source: int = Field(-1, ge=-1, le=10)
    priority: int = Field(1, ge=0, le=2)
    group: str = Field('', max_length=60)
    exclude: str = Field('', max_length=300)
    aliases: str = Field('', max_length=300)


class Keywords(BaseModel):
    revision: int
    keys: list[Keyword] = Field(max_length=30)


class Term(BaseModel):
    term: str = Field(max_length=80)


def worker_status(c):
    rows = {r[0]: r for r in c.execute('SELECT name, beat, state, detail FROM workers')}
    out = {}
    for name in WORKERS:
        _, beat_, state, detail = rows.get(name, (name, None, 'not started', ''))
        # A long OCR or fetch step beats less often than the 60 s idle heartbeat.
        limit = timedelta(seconds=int(os.getenv('WORKER_STALE_SECONDS', '900')))
        alive = bool(beat_) and datetime.now(TZ) - datetime.fromisoformat(beat_) < limit
        out[name] = dict(alive=alive, state=state, detail=detail, last_seen=beat_)
    return out


@app.get('/health')
def health():
    """Public liveness: database readable. Worker liveness is a flag, so a slow worker never fails a deploy."""
    with db() as c:
        status = worker_status(c)
    return dict(status='ok', workers_alive=all(w['alive'] for w in status.values()))


@app.get('/api/workers', dependencies=api)
def workers():
    with db() as c:
        return worker_status(c)


@app.get('/api/keywords', dependencies=api)
def read_keywords():
    with db() as c:
        revision, keys = get_keywords(c)
    return dict(revision=revision, keys=keys)


@app.put('/api/keywords', dependencies=api)
def write_keywords(body: Keywords):
    with db() as c:
        revision = set_keywords(c, body.revision, [k.model_dump() for k in body.keys])
    if revision is None:
        raise HTTPException(409, 'Keywords changed elsewhere')
    return dict(revision=revision)


@app.get('/api/news', dependencies=api)
def news():
    with db() as c:
        articles = matched_articles(c)
        health_ = {}
        for i in range(len(NAMES) - 1):
            rows = c.execute('SELECT channel, status, items, checked FROM attempts WHERE id IN '
                             '(SELECT max(id) FROM attempts WHERE source=? AND channel!="sitemap" GROUP BY channel)', (i,)).fetchall()
            parts = [f'{status} · {checked[:16]}' for _, status, _, checked in rows]
            if not parts:
                parts = ['disabled' if i in disabled() else
                         'Waiting for first check' if i in RSS or i in WEBSITES or i in PDF_INDEX else
                         UNAVAILABLE['website'].get(i, 'Not available')]
            health_[i] = dict(status=' | '.join(parts))
        social_ = social.status(c)
        web = websearch.status(c) if websearch.state() == 'enabled' else gdelt.status(c)
    return dict(articles=articles, health=health_, social=social_, web=web)


@app.get('/api/scan', dependencies=api)
def scan_results():
    """Real edition runs, per-keyword backfill coverage and search usage."""
    with db() as c:
        _, keys = get_keywords(c)
        editions = [{**json.loads(r), 'source': s, 'day': d, 'url': u, 'status': st, 'updated': up}
                    for u, s, d, st, up, r in c.execute(
                        'SELECT url,source,day,status,updated,report FROM editions ORDER BY day DESC, source LIMIT 60')]
        jobs = {t: json.loads(cov) for t, cov in c.execute('SELECT term, coverage FROM jobs')}
        backfill = [dict(keyword=k['v'], **{n: jobs.get(norm(k['v']), {}).get(n, {'status': 'queued'})
                                            for n in ('website', 'pdf', 'openai')}) for k in keys if k['on']]
        return dict(editions=editions, backfill=backfill, workers=worker_status(c),
                    openai=dict(state=websearch.state(), **websearch.usage(c)),
                    pdf_sources={NAMES[i]: LIMITED['pdf'].get(i, 'monitored') for i in PDF_INDEX if i not in disabled()},
                    pdf_unavailable={NAMES[i]: why for i, why in UNAVAILABLE['pdf'].items()},
                    uploads=uploads(c),
                    poll_seconds=60)


def uploads(c):
    rows = c.execute("SELECT source, day, status, report FROM editions WHERE report LIKE '%\"upload\": true%' "
                     'ORDER BY updated DESC LIMIT 5')
    return [dict(source=s, day=d, status=st, pages=json.loads(r).get('pages'), error=json.loads(r).get('error'))
            for s, d, st, r in rows]


@app.post('/api/editions', status_code=202, dependencies=api)
async def upload_edition(request: Request, source: int, day: date):
    """The body is one PDF issue. The scanner worker reads it; only its text is kept."""
    if source not in PAPERS:
        raise HTTPException(422, 'Unknown newspaper')
    if day > datetime.now(TZ).date() + timedelta(days=1):
        raise HTTPException(422, 'The issue date is in the future')
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > UPLOAD_LIMIT:
            raise HTTPException(413, 'The PDF is larger than 80 MB')
    if not data.startswith(b'%PDF-'):
        raise HTTPException(415, 'Not a PDF file')
    digest = hashlib.sha256(data).hexdigest()
    path = pipeline.upload_path(digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    # The digest keeps a supplement apart from the main issue of the same day.
    url = f'{PAPERS[source]}?issue={day}-{digest[:8]}'
    with db() as c:
        c.execute('INSERT OR REPLACE INTO editions VALUES(?,?,?,?,?,?,?,?)',
                  (url, source, str(day), digest, 'queued', 0, json.dumps(dict(upload=True)), now()))
    return dict(status='queued')


@app.post('/api/search', dependencies=api)
def search_now(body: Term):
    """Manual paid search for one saved keyword. Subject to the same approval flag and limits."""
    if websearch.state() != 'enabled':
        raise HTTPException(403, websearch.state())
    with db() as c:
        _, keys = get_keywords(c)
    k = next((k for k in keys if k['on'] and norm(k['v']) == norm(body.term)), None)
    if not k:
        raise HTTPException(404, 'Not an enabled keyword')
    result = websearch.search(k, 30, 'manual')
    if result['status'].startswith('paused'):
        raise HTTPException(429, result['status'])
    return result


def scheduler(authorization: str = Header('')):
    """The cron job holds AGENT_TOKEN, which can start a search run and nothing else."""
    token = os.getenv('AGENT_TOKEN', '')
    if len(token) >= 24 and hmac.compare_digest(authorization.encode(), f'Bearer {token}'.encode()):
        return
    owner(authorization)


@app.post('/api/agent/run', status_code=202, dependencies=[Depends(scheduler)])
def run_agent():
    if not agent.configured():
        raise HTTPException(503, 'SERPER_API_KEY is not set')
    agent.request_run()
    return dict(status='queued')


@app.get('/api/agent/log', dependencies=api)
def agent_log():
    """Internal execution log of the hourly Google search agent."""
    with db() as c:
        return agent.log(c)



# Edition discovery is independent of saved keywords and never downloads PDF bodies.
from concurrent.futures import ThreadPoolExecutor, wait
from threading import Lock
from time import monotonic
from sources import fetch, parse_rss, pdf_links

_EDITION_FEEDS = {1: 'https://alseyassah.com/rssFeed/100/', 3: 'https://www.arabtimesonline.com/rssFeed/89/'}
_pool = ThreadPoolExecutor(max_workers=5)
_guard = Lock()
_checks = {}


def latest_issue(i, today):
    if i in PDF_INDEX:
        links = pdf_links(i, today - timedelta(days=7))
        day = max((d for d in links if d <= today and links[d].startswith('https://')), default=None)
        if day:
            return dict(day=day.isoformat(), url=links[day], pdf=True)
    else:
        records = parse_rss(i, fetch(_EDITION_FEEDS[i], 2_000_000, 12))
        post = max((r for r in records if r[1][:10] <= today.isoformat()), key=lambda r: r[1], default=None)
        if post:
            return dict(day=post[1][:10], url=post[4], pdf=False)


@app.get('/api/editions', dependencies=api)
def latest_editions():
    today = datetime.now(TZ).date()
    jobs = {}
    with _guard:
        for i in (set(PDF_INDEX) | set(_EDITION_FEEDS)) - disabled():
            previous = _checks.get(i)
            if not previous or (previous[2].done() and (previous[0] != today or monotonic() >= previous[1])):
                _checks[i] = (today, monotonic() + 295, _pool.submit(latest_issue, i, today))
            jobs[i] = _checks[i][2]
    if jobs:
        wait(jobs.values(), timeout=12)
    return {i: f.result() for i, f in jobs.items() if f.done() and not f.exception() and f.result()}


@app.get('/desk')
@app.get('/desk/')
def old_address():
    return RedirectResponse('/')


app.mount('/', StaticFiles(directory=os.path.join(os.path.dirname(__file__), 'dist'), html=True), name='site')
