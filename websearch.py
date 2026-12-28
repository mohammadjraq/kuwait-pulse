"""OpenAI Responses API web search, used only to discover URLs.

Titles, text and dates always come from the cited page itself, never from the model.
The API key is read from the environment and never stored, returned or logged.
"""
import json, os
from datetime import datetime, timedelta
import httpx
from matching import norm, variants
from sources import fetch, read_article, source_for, local
from store import TZ, db, now, save_page, canonical

ENDPOINT = 'https://api.openai.com/v1/responses'
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['equivalents', 'urls'], 'properties': {
    'equivalents': {'type': 'array', 'items': {'type': 'string'}},
    'urls': {'type': 'array', 'items': {'type': 'string'}}}}


def setting(name, default):
    return max(0, int(os.getenv(name, default)))


def state():
    """Paid searches need both the key and an explicit approval flag."""
    if os.getenv('OPENAI_SEARCH_ENABLED', 'false').lower() != 'true':
        return 'disabled: awaiting approval (OPENAI_SEARCH_ENABLED is not true)'
    if not os.getenv('OPENAI_API_KEY'):
        return 'unavailable: OPENAI_API_KEY is not set'
    return 'enabled'


def usage(c):
    today = datetime.now(TZ).date().isoformat()
    day = c.execute('SELECT count(*) FROM calls WHERE day=?', (today,)).fetchone()[0]
    month = c.execute('SELECT count(*) FROM calls WHERE day LIKE ?', (today[:7] + '%',)).fetchone()[0]
    return dict(today=day, daily_limit=setting('OPENAI_DAILY_LIMIT', 10), month=month,
                monthly_limit=setting('OPENAI_MONTHLY_LIMIT', 300))


def status(c):
    """What the feed shows for web search."""
    current = state()
    if current != 'enabled':
        return dict(state='off' if current.startswith('disabled') else 'no key')
    last = c.execute('SELECT status, at FROM calls ORDER BY id DESC LIMIT 1').fetchone()
    if not last or last[0] == 'started':
        return dict(state='waiting')
    return dict(state='ok' if last[0] == 'completed' else 'failed', detail=last[0], checked=last[1])


def reserve(term, purpose):
    """Count the request before sending it, so failures and crashes cannot exceed a limit."""
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        u = usage(c)
        if u['today'] >= u['daily_limit'] or u['month'] >= u['monthly_limit']:
            return None
        return c.execute('INSERT INTO calls(at,day,term,purpose,status) VALUES(?,?,?,?,?)',
                         (now(), datetime.now(TZ).date().isoformat(), term, purpose, 'started')).lastrowid


def request_body(keyword, since):
    terms = ' | '.join(variants(keyword))
    return dict(
        model=os.getenv('OPENAI_MODEL', 'gpt-6-luna'), store=False, reasoning={'effort': 'low'},
        tools=[{'type': 'web_search', 'search_context_size': 'low',
                'user_location': {'type': 'approximate', 'country': 'KW', 'timezone': 'Asia/Kuwait'}}],
        tool_choice='required', max_tool_calls=setting('OPENAI_MAX_TOOL_CALLS', 4),
        max_output_tokens=setting('OPENAI_MAX_OUTPUT_TOKENS', 3000), include=['web_search_call.action.sources'],
        text={'format': {'type': 'json_schema', 'name': 'search', 'strict': True, 'schema': SCHEMA}},
        input=f'Find news articles about Kuwait published since {since.isoformat()} that mention this topic: {terms}. '
              'Search in Arabic and in English. In "equivalents" give the Arabic and English names of the topic. '
              'In "urls" list only original article pages you actually retrieved. Do not invent URLs.')


def parse_response(data):
    """(equivalents, urls); a URL counts only if the search tool itself returned it."""
    seen, text, searches = set(), '', 0
    for item in data.get('output', []):
        if item.get('type') == 'web_search_call':
            searches += 1
            action = item.get('action') or {}
            for source in [*(action.get('sources') or []), action]:
                if source.get('url'):
                    seen.add(canonical(source['url']))
        for part in item.get('content') or []:
            if part.get('type') == 'output_text':
                text += part.get('text', '')
                seen.update(canonical(a['url']) for a in part.get('annotations') or [] if a.get('url'))
    result = json.loads(text)
    urls = [u for u in result['urls'] if u.startswith('https://') and canonical(u) in seen]
    return result['equivalents'][:8], list(dict.fromkeys(urls))[:20], searches


def search(keyword, days, purpose, client=None, fetcher=fetch):
    """Returns a coverage record. Stores only pages with a verified date and the term in their text."""
    if state() != 'enabled':
        return dict(status=state())
    term = norm(keyword['v'])
    call = reserve(term, purpose)
    if not call:
        return dict(status='paused: usage limit reached')
    since = datetime.now(TZ).date() - timedelta(days=days)
    try:
        owned = client is None
        client = client or httpx.Client(timeout=120)
        try:
            response = client.post(ENDPOINT, json=request_body(keyword, since),
                                   headers={'Authorization': 'Bearer ' + os.environ['OPENAI_API_KEY']})
        finally:
            if owned:
                client.close()
        if response.status_code != 200:
            raise RuntimeError(f'HTTP {response.status_code}')  # never log the response or headers
        data = response.json()
        equivalents, urls, searches = parse_response(data)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        with db() as c:
            c.execute('UPDATE calls SET status=? WHERE id=?', ('failed ' + reason, call))
        return dict(status='failed: ' + reason)

    wanted = [n for n in map(norm, [*variants(keyword), *equivalents]) if len(n) >= 3]
    stored = undated = rejected = 0
    for url in urls:
        try:
            article = read_article(fetcher(url, 3_000_000, 30))
        except Exception:
            rejected += 1
            continue
        if not article['published']:
            undated += 1
            continue
        clean = norm(f"{article['title']} {article['summary']} {article['body']}")
        day = article['published'].astimezone(TZ).date()
        if not article['title'] or day < since or day > datetime.now(TZ).date() or not any(w in clean for w in wanted):
            rejected += 1
            continue
        with db() as c:
            key = save_page(c, source_for(url), local(article['published']), article['title'], article['summary'], url,
                            'web', article['body'])
            c.execute('INSERT OR IGNORE INTO web_hits VALUES(?,?)', (key, term))
        stored += 1
    used = data.get('usage') or {}
    with db() as c:
        c.execute('UPDATE calls SET status=?, input_tokens=?, output_tokens=?, searches=? WHERE id=?',
                  ('completed', used.get('input_tokens'), used.get('output_tokens'), searches, call))
    return dict(status='searched: incomplete by nature, one bounded web search', stored=stored,
                undated=undated, rejected=rejected)
