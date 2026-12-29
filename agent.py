"""Hourly Google search agent: one background worker for every enabled keyword.

For each keyword it does what a person does on Google: type it exactly as saved, choose
Tools > Past 24 hours, read the result pages, and keep what has not been collected before.
Google is queried through Serper (serper.dev); `tbs=qdr:d` is Google's own Past 24 hours filter.
A Railway cron job asks for a run through POST /api/agent/run; this worker carries it out.
"""
import json, logging, os, re, time
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit
import httpx
from matching import matches, norm
from sources import OTHER, fetch, read_article, read_wasat, source_for, local, _meta, clean_text
from store import TZ, db, now, save_page, get_keywords, canonical

ENDPOINT = 'https://google.serper.dev/search'
# Login walls: their pages cannot be read, so Google's own title and snippet are used.
UNREADABLE = ('x.com', 'twitter.com', 'instagram.com', 'facebook.com', 'tiktok.com', 'linkedin.com', 'threads.net',
              'threads.com')
TRACKING = ('utm_', 'fbclid', 'gclid', 'igsh', 'mc_', 'ref_src', 'ref_url', 'srsltid', 'ts', 'amp', 'outputType')


def setting(name, default, minimum=0):
    return max(minimum, int(os.getenv(name, default)))


def configured():
    return bool(os.getenv('SERPER_API_KEY'))


# --- duplicate detection ----------------------------------------------------

def normal(url):
    """Same article, however it was linked: no scheme, www/m/amp host, AMP path or tracking."""
    p = urlsplit(url.strip())
    host = re.sub(r'^(www|m|mobile|amp)\.', '', (p.hostname or '').lower())
    path = re.sub(r'/amp$', '', unquote(p.path).rstrip('/'))
    query = sorted((k, v) for k, v in parse_qsl(p.query) if not any(
        k == t or (t.endswith('_') and k.startswith(t)) for t in TRACKING))
    return host + path + ('?' + urlencode(query) if query else '')


def shingles(text):
    words = [w for w in map(norm, text.split()) if w]
    return {' '.join(words[i:i + 4]) for i in range(len(words) - 3)}


def similarity(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


def apart(a, b):
    return abs(datetime.fromisoformat(a[:16]) - datetime.fromisoformat(b[:16]))


class Recent:
    """Stored pages of the last few days, to recognise the same story under another address."""

    def __init__(self):
        since = (datetime.now(TZ) - timedelta(days=4)).strftime('%Y-%m-%d')
        with db() as c:
            rows = c.execute('SELECT key, url, published, title, body FROM pages WHERE published>=? OR found>=?',
                             (since, since)).fetchall()
        self.urls = {normal(url): key for key, url, *_ in rows}
        self.rows = [(key, published, norm(title), shingles(body)) for key, _, published, title, body in rows]

    def add(self, key, url, published, title, body):
        self.urls[normal(url)] = key
        self.rows.append((key, published, norm(title), shingles(body)))

    def same_story(self, published, title, body):
        """Key of a page with the same headline and date, or nearly the same text."""
        headline, words = norm(title), shingles(body)
        for key, day, other, text in self.rows:
            if len(headline) >= 25 and headline == other and apart(published, day) <= timedelta(days=2):
                return key
            if len(words) >= 40 and apart(published, day) <= timedelta(days=3) and similarity(words, text) >= 0.8:
                return key


# --- reading results --------------------------------------------------------

AR_UNITS = (('دقيق', 'minutes'), ('دقائق', 'minutes'), ('ساع', 'hours'), ('يوم', 'days'), ('أيام', 'days'))


def google_date(value, at):
    """Google's "3 hours ago", "قبل ساعتين" or "Dec 28, 2026". None when unreadable."""
    value = (value or '').strip().translate(str.maketrans('٠١٢٣٤٥٦٧٨٩', '0123456789'))
    found = re.match(r'(\d+)\s+(min|hour|day)', value)
    if found:
        unit = {'min': 'minutes', 'hour': 'hours', 'day': 'days'}[found[2]]
        return at - timedelta(**{unit: int(found[1])})
    if value.startswith(('قبل', 'منذ')):
        unit = next((u for word, u in AR_UNITS if word in value), None)
        if unit:
            number = re.search(r'\d+', value)
            two = re.search(r'(دقيقتين|ساعتين|يومين)', value)
            return at - timedelta(**{unit: int(number[0]) if number else 2 if two else 1})
    for form in ('%b %d, %Y', '%d %b %Y'):
        try:
            return datetime.strptime(value, form).replace(tzinfo=TZ)
        except ValueError:
            pass


def unreadable(url):
    host = (urlsplit(url).hostname or '').lower()
    return any(host == d or host.endswith('.' + d) for d in UNREADABLE)


def read_page(url, fetcher):
    """The page's own headline, text, date, image and site name; {} when it cannot be read."""
    if unreadable(url) or not url.startswith('https://') or urlsplit(url).path.lower().endswith('.pdf'):
        return {}
    try:
        data = fetcher(url, 3_000_000, 20)
        article = (read_wasat if source_for(url) == 9 else read_article)(data)
        page = data.decode('utf-8', 'replace')
        image = _meta(page, 'og:image') or _meta(page, 'twitter:image') or ''
        article['image'] = image if image.startswith('https://') else ''
        article['site'] = clean_text(_meta(page, 'og:site_name'))[:60]
        return article
    except Exception:
        return {}


def build(result, at, fetcher):
    """One record from a Google result, preferring what the publisher's page says about itself."""
    url = result['link']
    page = read_page(url, fetcher)
    title = clean_text(result.get('title'))
    # A consent or error page has a headline unrelated to Google's: keep Google's then.
    if page.get('title') and set(map(norm, page['title'].split())) & set(map(norm, title.split())):
        title = page['title']
    else:
        page = {k: v for k, v in page.items() if k in ('image', 'site')}
    stamp = page.get('published') or google_date(result.get('date'), at)
    if stamp and stamp > at + timedelta(days=1):
        stamp = None
    image = page.get('image') or result.get('imageUrl') or ''
    return dict(url=url, title=title[:300], summary=(page.get('summary') or clean_text(result.get('snippet')))[:600],
                body=page.get('body', ''), published=local(stamp or at), undated=not stamp,
                image=image if image.startswith('https://') else '',
                site=page.get('site') or clean_text(result.get('source'))[:60])


def link(c, key, term):
    c.execute('INSERT OR IGNORE INTO web_hits VALUES(?,?)', (key, term))


def remember(c, url, key):
    c.execute('INSERT OR REPLACE INTO agent_seen VALUES(?,?,?,?)', (normal(url), url, key, now()))


def revisit(key, url, fetcher):
    """True when a known article now has a substantially different headline or text."""
    page = read_page(url, fetcher)
    with db() as c:
        row = c.execute('SELECT url, source, published, title, summary, body, origin FROM pages WHERE key=?',
                        (key,)).fetchone()
        remember(c, url, key)
        if not row or not page.get('body') or not page.get('title'):
            return False
        stored_url, source, published, title, summary, body, origin = row
        # A different address for the same story is another publisher's copy, not an update.
        if normal(stored_url) != normal(url) or len(body) < 300 or len(page['body']) < 300:
            return False
        if similarity(shingles(body), shingles(page['body'])) >= 0.6 and similarity(
                set(map(norm, title.split())), set(map(norm, page['title'].split()))) >= 0.5:
            return False
        save_page(c, source, published, page['title'], page['summary'] or summary, stored_url, origin, page['body'])
        c.execute('INSERT INTO agent_meta(key, updated) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET updated=excluded.updated',
                  (key, now()))
    return True


def collect(result, term, keyword, recent, counts, fetcher):
    """Save one Google result, or connect it to the article already held. True if the address is new."""
    url = result.get('link', '')
    if urlsplit(url).scheme not in ('http', 'https'):
        return False
    with db() as c:
        seen = c.execute('SELECT key, checked FROM agent_seen WHERE normal=?', (normal(url),)).fetchone()
    held = seen[0] if seen else recent.urls.get(normal(url))
    if not held:
        with db() as c:
            row = c.execute('SELECT key FROM pages WHERE key=?', (canonical(url),)).fetchone()
        held = row and row[0]
    if held:
        with db() as c:
            link(c, held, term)
        age = timedelta(hours=setting('AGENT_UPDATE_CHECK_HOURS', 6, 1))
        if not seen:
            with db() as c:
                remember(c, url, held)
        elif datetime.now(TZ) - datetime.fromisoformat(seen[1]) >= age and revisit(held, url, fetcher):
            counts['updated'] += 1
        counts['duplicates'] += 1
        return False
    item = build(result, datetime.now(TZ), fetcher)
    source = source_for(url)
    if not item['title'] or not matches(source, item['title'], f"{item['summary']} {item['body']}",
                                        {**keyword, 'mode': 0, 'v': item['title'], 'aliases': '', 'source': -1}):
        return True  # it carries one of the keyword's excluded words
    copy = None if item['undated'] else recent.same_story(item['published'], item['title'], item['body'])
    with db() as c:
        if copy:
            key = copy
            counts['duplicates'] += 1
        else:
            key = save_page(c, source, item['published'], item['title'], item['summary'], url, 'google', item['body'])
            c.execute('INSERT OR REPLACE INTO agent_meta(key, site, image, undated) VALUES(?,?,?,?)',
                      (key, item['site'], item['image'], int(item['undated'])))
            counts['new'] += 1
        link(c, key, term)
        remember(c, url, key)
    if not copy:
        recent.add(key, url, item['published'], item['title'], item['body'])
    return True


# --- searching --------------------------------------------------------------

class Refused(Exception):
    """The provider rejected the request: retrying cannot help (bad key, no credits)."""


def request_body(query, page):
    arabic = re.search('[\u0600-\u06ff]', query)
    return dict(q=query, gl='kw', location='Kuwait', hl='ar' if arabic else 'en', tbs='qdr:d', num=10, page=page)


def reserve(term, page):
    """Count each request before sending it, so no failure or restart can exceed the daily limit."""
    today = datetime.now(TZ).date().isoformat()
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT count(*) FROM agent_searches WHERE day=?', (today,)).fetchone()[0] \
                >= setting('SERPER_DAILY_LIMIT', 1000):
            raise Refused('daily search limit reached')
        return c.execute('INSERT INTO agent_searches(at,day,term,page,status) VALUES(?,?,?,?,?)',
                         (now(), today, term, page, 'started')).lastrowid


def google(client, query, term, page, sleep):
    """One result page, tried three times."""
    for attempt_ in range(3):
        call = reserve(term, page)
        try:
            response = client.post(ENDPOINT, json=request_body(query, page),
                                   headers={'X-API-KEY': os.environ['SERPER_API_KEY']})
            if response.status_code != 200:
                raise RuntimeError(f'HTTP {response.status_code}')  # never log headers
            data = response.json()
        except Exception as exc:
            reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            with db() as c:
                c.execute('UPDATE agent_searches SET status=? WHERE id=?', ('failed ' + reason, call))
            if reason in ('HTTP 400', 'HTTP 401', 'HTTP 402', 'HTTP 403'):
                raise Refused(reason)
            if attempt_ == 2:
                raise RuntimeError(reason)
            sleep(5 * 3 ** attempt_)
            continue
        organic = data.get('organic') or []
        results = [r for r in [*(data.get('topStories') or []), *organic] if r.get('link')]
        with db() as c:
            c.execute("UPDATE agent_searches SET status='ok', results=? WHERE id=?", (len(results), call))
        return results, len(organic)


def search_keyword(client, term, keyword, recent, counts, fetcher, sleep):
    """Follow result pages while they are full and still show something new."""
    for page in range(1, setting('SERPER_MAX_PAGES', 3, 1) + 1):
        results, organic = google(client, keyword['v'].strip(), term, page, sleep)
        counts['searches'] += 1
        new = [collect(r, term, keyword, recent, counts, fetcher) for r in results]
        if organic < 8 or not any(new):
            break


def due_keywords():
    """One search per distinct keyword; disabled, deleted and blank ones are left out."""
    cutoff = (datetime.now(TZ) - timedelta(seconds=setting('AGENT_MIN_INTERVAL_SECONDS', 3000))).isoformat(timespec='seconds')
    with db() as c:
        _, keys = get_keywords(c)
        done = {t for t, in c.execute("SELECT term FROM agent_searches WHERE status='ok' AND page=1 AND at>?", (cutoff,))}
    due = {}
    for k in keys:
        term = norm(k['v'])
        if k['on'] and term and term not in done:
            due.setdefault(term, k)
    return due


def run_once(client=None, fetcher=fetch, sleep=time.sleep, heartbeat=lambda detail: None):
    """One scheduled run. Keywords that fail are tried again, twice, a few minutes later."""
    if not configured():
        logging.warning('Google agent: SERPER_API_KEY is not set, nothing searched')
        return dict(status='no key')
    counts = dict(searches=0, new=0, updated=0, duplicates=0)
    with db() as c:
        run = c.execute("INSERT INTO agent_runs(started,status) VALUES(?, 'running')", (now(),)).lastrowid
    pending = due_keywords()
    total, errors, status = len(pending), {}, 'ok'
    owned = client is None
    client = client or httpx.Client(timeout=30)
    try:
        recent = Recent()
        for round_ in range(3):
            if round_:
                for _ in range(setting('AGENT_RETRY_SECONDS', 300) // 60):
                    heartbeat('waiting to retry')
                    sleep(60)
                # Keywords may have been paused or deleted while waiting.
                current = due_keywords()
                pending = {t: current[t] for t in pending if t in current}
            for n, (term, keyword) in enumerate(list(pending.items())):
                heartbeat(f'keyword {n + 1}/{len(pending)}')
                try:
                    search_keyword(client, term, keyword, recent, counts, fetcher, sleep)
                    del pending[term]
                    errors.pop(term, None)
                except Refused:
                    raise
                except Exception as exc:
                    errors[term] = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
                    logging.warning('Google agent: keyword %s failed: %s', n + 1, errors[term])
            if not pending:
                break
        status = 'partial' if errors else 'ok'
    except Refused as exc:
        status = f'stopped: {exc}'
    except Exception as exc:
        logging.exception('Google agent run failed')
        status = 'failed: ' + type(exc).__name__
    finally:
        if owned:
            client.close()
    with db() as c:
        c.execute('UPDATE agent_runs SET finished=?, status=?, keywords=?, searches=?, added=?, updated=?, '
                  'duplicates=?, errors=? WHERE id=?',
                  (now(), status, total, counts['searches'], counts['new'], counts['updated'], counts['duplicates'],
                   json.dumps(errors, ensure_ascii=False), run))
    result = dict(status=status, keywords=total, **counts)
    print(now(), 'google-agent', json.dumps(result), flush=True)
    return result


def request_run():
    with db() as c:
        c.execute('INSERT OR REPLACE INTO agent_trigger VALUES(1,?)', (now(),))


def take_request():
    with db() as c:
        return bool(c.execute('DELETE FROM agent_trigger').rowcount)


def log(c, limit=48):
    names = ('started', 'finished', 'status', 'keywords', 'searches', 'added', 'updated', 'duplicates', 'errors')
    rows = c.execute(f'SELECT {",".join(names)} FROM agent_runs ORDER BY id DESC LIMIT ?', (limit,))
    return [dict(zip(names, row)) for row in rows]
