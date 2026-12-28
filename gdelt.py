"""Free keyword web search through the GDELT DOC API. No key.

GDELT only supplies links. Title, text and date come from the page itself, and a page is stored
only when it matches the keyword. GDELT allows one request every 5 seconds per address and
searches English text, so one keyword is searched per cycle, using its English terms.
"""
import json, logging, os
from datetime import datetime, timedelta
import httpx
from matching import matches, norm, variants
from sources import AGENT, fetch, read_article, source_for, local
from store import TZ, db, now, save_page, get_keywords, canonical

ENDPOINT = 'https://api.gdeltproject.org/api/v2/doc/doc'
MAX_PAGES = 15  # new pages read per search


def enabled():
    return os.getenv('GDELT_SEARCH_ENABLED', 'true').lower() == 'true'


def terms(keyword):
    return [t for t in (' '.join(v.replace('"', ' ').split()) for v in variants(keyword)) if t.isascii() and len(t) >= 3]


def query(keyword):
    quoted = [f'"{t}"' if ' ' in t or '-' in t else t for t in terms(keyword)]
    # GDELT accepts parentheses only around OR.
    return (f'({" OR ".join(quoted)})' if len(quoted) > 1 else quoted[0]) + ' kuwait'


def due():
    """(keyword, term, searched before) for the keyword waiting longest, or None."""
    interval = max(3600, int(os.getenv('GDELT_INTERVAL_SECONDS', '21600')))
    cutoff = (datetime.now(TZ) - timedelta(seconds=interval)).isoformat(timespec='seconds')
    with db() as c:
        _, keys = get_keywords(c)
        waiting = []
        for n, k in enumerate(keys):
            if not k['on'] or not terms(k):
                continue
            term = norm(k['v'])
            at, status = c.execute("SELECT at, status FROM social_calls WHERE platform='gdelt' AND term=? "
                                   'ORDER BY id DESC LIMIT 1', (term,)).fetchone() or ('', '')
            # A refused or failed search is retried next cycle, not after the full interval.
            if status == 'ok' and at > cutoff:
                continue
            done = c.execute("SELECT 1 FROM social_calls WHERE platform='gdelt' AND term=? AND status='ok'",
                             (term,)).fetchone()
            waiting.append((at, n, k, term, bool(done)))
    if not waiting:
        return None
    _, _, keyword, term, done = min(waiting, key=lambda w: w[:2])
    return keyword, term, done


def poll(client=None, fetcher=fetch):
    """One search. New matching pages go to the feed."""
    if not enabled():
        return
    found = due()
    if not found:
        return
    keyword, term, searched = found
    with db() as c:
        call = c.execute("INSERT INTO social_calls(platform,term,at,status) VALUES('gdelt',?,?,'started')",
                         (term, now())).lastrowid
    stored = 0
    try:
        params = dict(query=query(keyword), mode='artlist', format='json', maxrecords=50, sort='datedesc',
                      timespan='3d' if searched else '1month')
        owned = client is None
        client = client or httpx.Client(timeout=60, headers={'User-Agent': AGENT})
        try:
            response = client.get(ENDPOINT, params=params)
        finally:
            if owned:
                client.close()
        if response.status_code != 200:
            raise RuntimeError(f'HTTP {response.status_code}')
        urls = [a['url'] for a in response.json().get('articles', []) if a.get('url', '').startswith('https://')]
        with db() as c:
            have = {k for k, in c.execute("SELECT key FROM pages WHERE body!=''")}
        for url in [u for u in dict.fromkeys(urls) if canonical(u) not in have][:MAX_PAGES]:
            try:
                a = read_article(fetcher(url, 3_000_000, 30))
            except Exception:
                continue
            source = source_for(url)
            if (a['published'] and a['title'] and a['published'] <= datetime.now(TZ) + timedelta(days=1)
                    and matches(source, a['title'], f"{a['summary']} {a['body']}", keyword)):
                with db() as c:
                    save_page(c, source, local(a['published']), a['title'], a['summary'], url, 'web', a['body'])
                stored += 1
        status = 'ok'
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        logging.warning('Web search: %s', reason)
        status = 'failed ' + reason
    with db() as c:
        c.execute('UPDATE social_calls SET status=?, items=? WHERE id=?', (status, stored, call))


def status(c):
    """What the feed shows for free web search."""
    if not enabled():
        return dict(state='off')
    last = c.execute("SELECT status, at FROM social_calls WHERE platform='gdelt' ORDER BY id DESC LIMIT 1").fetchone()
    if not last or last[0] == 'started':
        return dict(state='waiting')
    state = 'ok' if last[0] == 'ok' else 'busy' if last[0] == 'failed HTTP 429' else 'failed'
    return dict(state=state, detail=last[0], checked=last[1])
