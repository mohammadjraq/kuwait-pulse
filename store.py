"""SQLite storage shared by the API and the worker processes."""
import json, os, sqlite3
from bisect import bisect_right
from itertools import accumulate
from contextlib import contextmanager
from datetime import datetime
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo
from matching import matches, norm, variants

TZ = ZoneInfo('Asia/Kuwait')

# Aliases carry the Arabic/English counterpart so publisher text in either language matches.
DEFAULTS = [('الهيئة العامة للغذاء والتغذية', 'Public Authority for Food and Nutrition'), ('سلامة الغذاء', 'food safety'),
            ('ريم الفليج', 'Reem Al-Fulaij, Reem Al Fulaij'), ('PAFN', ''), ('الأمن الغذائي', ''), ('Food security', '')]

SCHEMA = """
CREATE TABLE IF NOT EXISTS pages(key TEXT PRIMARY KEY, url TEXT, source INTEGER, published TEXT, title TEXT,
  summary TEXT, body TEXT, clean TEXT, origin TEXT, found TEXT);
CREATE INDEX IF NOT EXISTS pages_published ON pages(published);
CREATE TABLE IF NOT EXISTS web_hits(key TEXT, term TEXT, PRIMARY KEY(key, term));
CREATE TABLE IF NOT EXISTS keywords(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER, data TEXT);
CREATE TABLE IF NOT EXISTS jobs(term TEXT PRIMARY KEY, keyword TEXT, created TEXT, updated TEXT, coverage TEXT);
CREATE TABLE IF NOT EXISTS editions(url TEXT PRIMARY KEY, source INTEGER, day TEXT, digest TEXT, status TEXT,
  attempts INTEGER, report TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, source INTEGER, channel TEXT, checked TEXT, status TEXT, items INTEGER);
CREATE TABLE IF NOT EXISTS calls(id INTEGER PRIMARY KEY, at TEXT, day TEXT, term TEXT, purpose TEXT, status TEXT,
  input_tokens INTEGER, output_tokens INTEGER, searches INTEGER);
CREATE TABLE IF NOT EXISTS social_calls(id INTEGER PRIMARY KEY, platform TEXT, term TEXT, at TEXT, status TEXT,
  items INTEGER, newest TEXT);
CREATE TABLE IF NOT EXISTS agent_seen(normal TEXT PRIMARY KEY, url TEXT, key TEXT, checked TEXT);
CREATE TABLE IF NOT EXISTS agent_meta(key TEXT PRIMARY KEY, site TEXT, image TEXT, undated INTEGER, updated TEXT);
CREATE TABLE IF NOT EXISTS agent_searches(id INTEGER PRIMARY KEY, at TEXT, day TEXT, term TEXT, page INTEGER, status TEXT,
  results INTEGER);
CREATE TABLE IF NOT EXISTS agent_runs(id INTEGER PRIMARY KEY, started TEXT, finished TEXT, status TEXT, keywords INTEGER,
  searches INTEGER, added INTEGER, updated INTEGER, duplicates INTEGER, errors TEXT);
CREATE TABLE IF NOT EXISTS agent_trigger(id INTEGER PRIMARY KEY CHECK(id=1), requested TEXT);
CREATE TABLE IF NOT EXISTS workers(name TEXT PRIMARY KEY, beat TEXT, state TEXT, detail TEXT);
"""


def now():
    return datetime.now(TZ).isoformat(timespec='seconds')


@contextmanager
def db():
    c = sqlite3.connect(os.getenv('PULSE_DB', 'pulse.db'), timeout=30)
    try:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript(SCHEMA)
        with c:
            yield c
    finally:
        c.close()


def canonical(url):
    """One key per article: decoded path, no tracking parameters or trailing slash."""
    p = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if not k.startswith('utm_') and k not in ('ts', 'fbclid')])
    return urlunsplit(('https', p.netloc.lower().removeprefix('www.'), unquote(p.path).rstrip('/'), query,
                       p.fragment if p.fragment.startswith('page=') else ''))


def save_page(c, source, published, title, summary, url, origin, body=''):
    """Insert once per canonical URL. A later, fuller copy adds the body without duplicating."""
    key = canonical(url)
    old = c.execute('SELECT summary, body FROM pages WHERE key=?', (key,)).fetchone()
    if old:
        summary, body = summary or old[0], body or old[1]
    clean = norm(f'{title} {summary} {body}')
    if old:
        c.execute('UPDATE pages SET title=?, summary=?, body=?, clean=? WHERE key=?', (title, summary, body, clean, key))
    else:
        c.execute('INSERT INTO pages VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (key, quote(url, safe=":/?&=#%+,;@!$'()*~-._"), source, published, title, summary, body, clean, origin, now()))
    return key


def keyword(v, aliases=''):
    return dict(v=v, on=True, mode=0, source=-1, priority=1, group='', exclude='', aliases=aliases)


def get_keywords(c):
    row = c.execute('SELECT revision, data FROM keywords').fetchone()
    if row:
        return row[0], json.loads(row[1])
    keys = [keyword(*k) for k in DEFAULTS]
    c.execute('INSERT OR IGNORE INTO keywords VALUES(1,0,?)', (json.dumps(keys, ensure_ascii=False),))
    queue_backfills(c, keys)
    return 0, keys


def set_keywords(c, revision, keys):
    """Returns the new revision, or None when the caller's copy is stale."""
    current, _ = get_keywords(c)
    changed = c.execute('UPDATE keywords SET revision=revision+1, data=? WHERE revision=?',
                        (json.dumps(keys, ensure_ascii=False), revision)).rowcount
    if not changed:
        return None
    queue_backfills(c, keys)
    return current + 1


def queue_backfills(c, keys):
    """One 30-day job per term, the first time it is enabled."""
    for k in keys:
        term = norm(k['v'])
        if k['on'] and len(term) >= 3:
            c.execute('INSERT OR IGNORE INTO jobs VALUES(?,?,?,?,?)',
                      (term, json.dumps(k, ensure_ascii=False), now(), now(), '{}'))


def excerpt(text, keys, around=14):
    """A short quote around the first match, for records with no publisher summary (PDF pages)."""
    words = text.replace('\u0640', '').split()
    ends = list(accumulate(len(norm(w)) for w in words))
    joined = ''.join(map(norm, words))
    for k in keys:
        for v in variants(k):
            at = joined.find(norm(v)) if norm(v) else -1
            if at >= 0:
                i = bisect_right(ends, at)
                return '… ' + ' '.join(words[max(0, i - around):i + around]) + ' …'
    return ''


def matched_articles(c, limit=2000):
    _, keys = get_keywords(c)
    hits = {}
    for key, term in c.execute('SELECT key, term FROM web_hits'):
        hits.setdefault(key, set()).add(term)
    meta = {key: dict(name=site or '', image=image or '', undated=bool(undated), updated=updated or '')
            for key, site, image, undated, updated in c.execute('SELECT key, site, image, undated, updated FROM agent_meta')}
    # Anything a Google search returned gets the fuller card, even if another reader stored it first.
    for key, in c.execute('SELECT DISTINCT key FROM agent_seen'):
        meta.setdefault(key, dict(name='', image='', undated=False, updated=''))
    out = []
    rows = c.execute('SELECT key, url, source, published, title, summary, body, clean, origin, found FROM pages '
                     'ORDER BY published DESC')
    for key, url, source, published, title, summary, body, clean, origin, found in rows:
        terms, found_keys = [], []
        for k in keys:
            if not k['on']:
                continue
            web = norm(k['v']) in hits.get(key, ()) and matches(source, title, f'{summary} {body}',
                                                              {**k, 'mode': 0, 'v': title, 'aliases': ''}, clean)
            if web or matches(source, title, f'{summary} {body}', k, clean):
                terms.append(k['v'])
                found_keys.append(k)
        if terms:
            summary = summary or excerpt(body, found_keys)
            out.append([source, published, title, summary, url, terms, origin, found]
                       + ([meta[key]] if key in meta else []))
            if len(out) == limit:
                break
    return out


def beat(name, state, detail=''):
    with db() as c:
        c.execute('INSERT OR REPLACE INTO workers VALUES(?,?,?,?)', (name, now(), state, detail[:300]))


def attempt(source, channel, status, items=0):
    with db() as c:
        c.execute('INSERT INTO attempts(source,channel,checked,status,items) VALUES(?,?,?,?,?)',
                  (source, channel, now(), status, items))
    print(now(), channel, source, status, items, flush=True)
