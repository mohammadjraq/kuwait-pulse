"""API for one owner. Every /api route needs ADMIN_TOKEN; only /health is public."""
import hmac, json, os, re, subprocess
from datetime import datetime, timedelta
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
import agent
import gdelt
import social
import websearch
from matching import norm
from sources import NAMES, UNAVAILABLE, LIMITED, RSS, WEBSITES, PDF_INDEX, disabled, fetch
from store import TZ, db, get_keywords, set_keywords, matched_articles

app = FastAPI(title='Kuwait Pulse', docs_url=None, redoc_url=None, openapi_url=None)
WORKERS = ('monitor', 'scanner', 'backfill', 'agent')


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


IMAGE_TYPES = {b'\xff\xd8\xff': 'image/jpeg', b'\x89PNG': 'image/png', b'GIF8': 'image/gif', b'RIFF': 'image/webp'}
FAVICON = re.compile(r'https://www\.google\.com/s2/favicons\?sz=64&domain=[a-z0-9.-]{1,200}')


@app.get('/api/image', dependencies=api)
def image(u: str = Query(max_length=2000)):
    """Serves an outlet logo or a stored article image from this site, so reports can draw it."""
    if not FAVICON.fullmatch(u):
        with db() as c:
            if not c.execute('SELECT 1 FROM agent_meta WHERE image=?', (u,)).fetchone():
                raise HTTPException(404, 'Unknown image')
    try:
        data = fetch(u, 6_000_000, 15)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise HTTPException(502, 'Image could not be read')
    kind = next((kind for start, kind in IMAGE_TYPES.items() if data.startswith(start)), None)
    if not kind:
        raise HTTPException(415, 'Not an image')
    return Response(data, media_type=kind, headers={'Cache-Control': 'private, max-age=86400'})


@app.get('/api/article', dependencies=api)
def article(u: str = Query(max_length=2000)):
    """The stored text of one article, for the feed's full article view."""
    with db() as c:
        row = c.execute("SELECT body FROM pages WHERE url=? AND origin!='pdf'", (u,)).fetchone()
    if not row:
        raise HTTPException(404, 'Unknown article')
    return dict(text=row[0] or '')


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
                    poll_seconds=60)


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


@app.get('/desk')
@app.get('/desk/')
def old_address():
    return RedirectResponse('/')


app.mount('/', StaticFiles(directory=os.path.join(os.path.dirname(__file__), 'dist'), html=True), name='site')
