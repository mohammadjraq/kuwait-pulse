"""Background workers: `python workers.py monitor|scanner|backfill|agent`."""
import fcntl, hashlib, json, logging, os, sys, time
from datetime import datetime, timedelta
from pathlib import Path
import agent
import gdelt
import social
import websearch
from clip import find
from matching import matches, norm, variants
from sources import (RSS, MORE_RSS, SITEMAPS, WEBSITES, BLOCKED, listing_urls, read_wasat, PDF_INDEX, ISSUE_FEEDS, UNAVAILABLE, LIMITED, NAMES, disabled, fetch, parse_rss, sitemap_urls,
                     read_article, pdf_links, local)
from store import TZ, db, beat, attempt, save_page, get_keywords, now, canonical

BACKFILL_DAYS = 30


def seconds(name, default, minimum):
    return max(minimum, int(os.getenv(name, default)))


def cache_dir():
    return Path(os.getenv('PULSE_CACHE', 'cache'))


def poll_rss(fetcher=fetch):
    for i, url in [*RSS.items(), *MORE_RSS]:
        if i in disabled():
            continue
        try:
            rows = parse_rss(i, fetcher(url))
            with db() as c:
                for source, published, title, summary, link in rows:
                    save_page(c, source, published, title, summary, link, 'rss')
            attempt(i, 'rss', 'RSS retrieved', len(rows))
        except Exception as exc:
            logging.warning('RSS %s: %s', i, type(exc).__name__)
            attempt(i, 'rss', 'RSS failed: ' + type(exc).__name__)


def recently_blocked(i):
    """A publisher that turned us away is left alone for a day."""
    with db() as c:
        row = c.execute("SELECT status, checked FROM attempts WHERE source=? AND channel='website' ORDER BY id DESC LIMIT 1",
                        (i,)).fetchone()
    return bool(row and row[0] == BLOCKED
                and datetime.fromisoformat(row[1]) > datetime.now(TZ) - timedelta(days=1))


def poll_website(i, since, limit, fetcher=fetch, pause=1.0, worker='monitor'):
    """Fetch full text of listed articles not seen yet. Each article is fetched once.

    Five refusals in a row (403 or 429) mean the publisher does not want this reader: stop and report it.
    """
    stopped = dict(listed=0, failed=0, pending=0, blocked=True)
    if recently_blocked(i):
        return stopped
    try:
        listed = sitemap_urls(i, since, fetcher) if i in SITEMAPS else listing_urls(i, fetcher)
    except ValueError as exc:
        if str(exc) not in ('HTTP 403', 'HTTP 429'):
            raise
        attempt(i, 'website', BLOCKED)
        return stopped
    with db() as c:
        have = {k for k, in c.execute('SELECT key FROM pages WHERE source=? AND body!=""', (i,))}
    todo = [(u, m) for u, m in listed if canonical(u) not in have]
    failed = refused = 0
    for n, (url, _) in enumerate(todo[:limit]):
        try:
            a = (read_wasat if i == 9 else read_article)(fetcher(url, 3_000_000, 30))
            refused = 0
            if not a['published'] or not a['title']:
                raise ValueError('undated')
            if a['published'].astimezone(TZ).date() >= since:
                with db() as c:
                    save_page(c, i, local(a['published']), a['title'], a['summary'], url, 'website', a['body'] or a['summary'])
        except Exception as exc:
            failed += 1
            refused = refused + 1 if str(exc) in ('HTTP 403', 'HTTP 429') else 0
            if refused == 5:
                attempt(i, 'website', BLOCKED)
                return stopped
        if n % 20 == 0:
            beat(worker, 'running', f'{NAMES[i]} article {n + 1}/{min(len(todo), limit)}')
        time.sleep(pause)
    remaining = max(0, len(todo) - limit)
    attempt(i, 'website', f'Website: {len(listed)} listed, {failed} unreadable, {remaining} pending',
            min(len(todo), limit) - failed)
    return dict(listed=len(listed), failed=failed, pending=remaining, blocked=False)


def monitor_once(fetcher=fetch):
    beat('monitor', 'running', 'RSS')
    poll_rss(fetcher)
    beat('monitor', 'running', 'social media')
    social.poll()
    beat('monitor', 'running', 'free web search')
    gdelt.poll()
    since = datetime.now(TZ).date() - timedelta(days=1)
    for i in WEBSITES:
        if i not in disabled():
            try:
                poll_website(i, since, seconds('SITEMAP_BATCH', 60, 0), fetcher)
            except Exception as exc:
                attempt(i, 'website', 'Website failed: ' + type(exc).__name__)
    if websearch.state() == 'enabled':
        interval = seconds('OPENAI_INTERVAL_SECONDS', 86400, 3600)
        cutoff = (datetime.now(TZ) - timedelta(seconds=interval)).isoformat(timespec='seconds')
        with db() as c:
            _, keys = get_keywords(c)
            recent = {t for t, in c.execute('SELECT term FROM calls WHERE at>?', (cutoff,))}
        for k in keys:
            if k['on'] and websearch.norm(k['v']) not in recent:
                beat('monitor', 'running', 'web search')
                websearch.search(k, 2, 'monitor', fetcher=fetcher)


# --- PDF editions -----------------------------------------------------------

def edition(source, day, url, fetcher=fetch):
    """Download and read one issue once. A new ?ts= revision is a new URL; identical bytes reuse the result.

    The lock stops the scanner and backfill from reading the same issue twice and bounds OCR memory.
    """
    cache_dir().mkdir(parents=True, exist_ok=True)
    with open(cache_dir() / '.ocr.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _edition(source, day, url, fetcher)


def _edition(source, day, url, fetcher):
    from scan import process
    with db() as c:
        row = c.execute('SELECT status, attempts FROM editions WHERE url=?', (url,)).fetchone()
    attempts = row[1] if row else 0
    if row and (row[0] in ('complete', 'review') or attempts >= seconds('OCR_MAX_ATTEMPTS', 3, 1)):
        return row[0]
    digest, report = None, {}
    try:
        payload = fetcher(url, 80_000_000, 300)
        digest = hashlib.sha256(payload).hexdigest()
        with db() as c:
            done = c.execute("SELECT status, report FROM editions WHERE digest=? AND status IN('complete','review')",
                             (digest,)).fetchone()
        if done:
            status, report = done[0], json.loads(done[1])
        else:
            path = cache_dir() / (digest + '.pdf')
            path.write_bytes(payload)
            # Feed issues are dated by the publisher's own post; their covers have no text date to check.
            report = process(path, day, cache=cache_dir(), **({'verify': False} if source in ISSUE_FEEDS else {}))
            index_edition(source, day, url, Path(report.pop('cache')), report['pages'])
            status = 'complete' if report['complete'] else 'review'
    except Exception as exc:
        logging.warning('Edition %s %s: %s', source, day, exc)
        status, report = 'failed', dict(error=str(exc)[:200] if isinstance(exc, ValueError) else type(exc).__name__)
    with db() as c:
        c.execute('INSERT OR REPLACE INTO editions VALUES(?,?,?,?,?,?,?,?)',
                  (url, source, str(day), digest, status, attempts + 1, json.dumps(report), now()))
    return status


def index_edition(source, day, url, folder, pages):
    """One searchable record per page, so keywords added later still match stored issues."""
    for n in range(1, pages + 1):
        data = json.loads((folder / f'{n}.json').read_text())
        body = ' '.join(' '.join(w[4] for w in data[layer]) for layer in ('native', 'ocr'))
        with db() as c:
            save_page(c, source, f'{day}T00:00', f'{NAMES[source]} · PDF {day} · page {n}', '',
                      f'{url}#page={n}', 'pdf', body)


# --- Uploaded issues --------------------------------------------------------

def upload_path(digest):
    return cache_dir() / 'uploads' / (digest + '.pdf')


def queued_uploads():
    with db() as c:
        return c.execute("SELECT url, source, day, digest, attempts, report FROM editions WHERE status='queued' "
                         'ORDER BY updated').fetchall()


def read_uploads():
    """PDFs a person added, for publishers this app may not fetch itself."""
    from scan import process
    cache_dir().mkdir(parents=True, exist_ok=True)
    for url, source, day, digest, attempts, report in queued_uploads():
        report = json.loads(report)
        path = upload_path(digest)
        beat('scanner', 'running', f'uploaded {NAMES[source]} PDF {day}')
        with open(cache_dir() / '.ocr.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            # Counted before reading, so a file that crashes the reader is not retried forever.
            with db() as c:
                c.execute('UPDATE editions SET attempts=? WHERE url=?', (attempts + 1, url))
            try:
                if attempts >= seconds('OCR_MAX_ATTEMPTS', 3, 1):
                    raise ValueError('The file could not be read')
                result = process(path, datetime.fromisoformat(day).date(), cache=cache_dir(), verify=False)
                index_edition(source, day, url, Path(result.pop('cache')), result['pages'])
                status = 'complete' if result['complete'] else 'review'
                report.update(result)
            except Exception as exc:
                logging.warning('Upload %s %s: %s', source, day, exc)
                status = 'failed'
                report['error'] = str(exc)[:200] if isinstance(exc, ValueError) else type(exc).__name__
        with db() as c:
            c.execute('UPDATE editions SET status=?, report=?, updated=? WHERE url=?',
                      (status, json.dumps(report), now(), url))
        path.unlink(missing_ok=True)


def scan_day(source, links, day, fetcher=fetch):
    if day not in links:
        return 'not listed'
    return edition(source, day, links[day], fetcher)


def scan_once(fetcher=fetch):
    """True when every enabled PDF source has today's issue processed."""
    today = datetime.now(TZ).date()
    done = True
    for i in PDF_INDEX:
        if i in disabled():
            continue
        beat('scanner', 'running', NAMES[i])
        try:
            links = pdf_links(i, today - timedelta(days=1), fetcher)
            results = {d: edition(i, d, u, fetcher) for d, u in sorted(links.items())}
            attempt(i, 'pdf', f'PDF {today}: {results.get(today, "not listed yet")}', len(links))
            done = done and results.get(today) in ('complete', 'review')
        except Exception as exc:
            attempt(i, 'pdf', 'PDF discovery failed: ' + type(exc).__name__)
            done = False
    cleanup()
    return done


def cleanup():
    """Delete old PDFs and OCR output, then the oldest PDFs until under the size cap. Matches stay in SQLite."""
    root = cache_dir()
    if not root.exists():
        return
    old_pdf = time.time() - seconds('PDF_RETENTION_DAYS', 3, 0) * 86400
    old_json = time.time() - seconds('OCR_RETENTION_DAYS', 40, 0) * 86400
    for path in root.rglob('*'):
        if path.is_file() and path.name != '.ocr.lock' and path.stat().st_mtime < (old_pdf if path.suffix == '.pdf' else old_json):
            path.unlink()
    cap = seconds('PDF_CACHE_MAX_MB', 1000, 0) * 1_000_000
    pdfs = sorted(root.glob('*.pdf'), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in pdfs)
    while pdfs and total > cap:
        total -= pdfs[0].stat().st_size
        pdfs.pop(0).unlink()
    for folder in root.iterdir():
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()


def next_run(now_, done):
    """Minutes-resolution schedule: frequent after Kuwait midnight, hourly once today's issues are in.

    SCAN_SCHEDULE is "fromHour:everyMinutes,..." in Asia/Kuwait time.
    """
    steps = [tuple(map(int, s.split(':'))) for s in os.getenv('SCAN_SCHEDULE', '0:5,2:10,4:15,6:30,12:60').split(',')]
    step = next((m for h, m in sorted(steps, reverse=True) if now_.hour >= h), 60)
    step = max(5, 60 if done else step)
    target = now_.replace(second=0, microsecond=0) + timedelta(minutes=step - now_.minute % step)
    midnight = (now_ + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    return min(target, midnight)


# --- 30-day backfill --------------------------------------------------------

def run_backfill(job_term, keyword, coverage, fetcher=fetch, client=None, pause=1.0):
    """Website, PDF and web-search channels run independently; one failing never blocks another."""
    today = datetime.now(TZ).date()
    since = today - timedelta(days=BACKFILL_DAYS)

    def save():
        with db() as c:
            c.execute('UPDATE jobs SET coverage=?, updated=? WHERE term=?',
                      (json.dumps(coverage, ensure_ascii=False), now(), job_term))

    def unfinished(channel):
        return coverage.get(channel, {}).get('status') not in ('finished', 'searched')

    def started(channel):
        coverage[channel] = {**coverage.get(channel, {}), 'status': 'in progress'}
        save()

    if unfinished('website') or coverage['website'].get('covered') != WEBSITES:
        started('website')
        sources = {NAMES[i]: 'unavailable: ' + why for i, why in UNAVAILABLE['website'].items()}
        pending = False
        for i in sorted(set(RSS) | set(WEBSITES)):
            if i in disabled():
                sources[NAMES[i]] = 'disabled'
            elif i not in WEBSITES:
                sources[NAMES[i]] = 'partial: ' + LIMITED['website'][i]
            else:
                try:
                    r = poll_website(i, since, seconds('BACKFILL_BATCH', 400, 1), fetcher, pause, 'backfill')
                    pending = pending or r['pending'] > 0
                    if r['blocked']:
                        sources[NAMES[i]] = 'unavailable: ' + BLOCKED
                        continue
                    complete = not r['pending'] and not r['failed'] and i not in LIMITED['website']
                    sources[NAMES[i]] = (f"{'searched' if complete else 'partial'}: {r['listed']} listed, "
                                         f"{r['failed']} unreadable, {r['pending']} pending"
                                         + (f"; {LIMITED['website'][i]}" if i in LIMITED['website'] else ''))
                except Exception as exc:
                    sources[NAMES[i]] = 'failed: ' + type(exc).__name__
        coverage['website'] = dict(status='in progress' if pending else 'finished', sources=sources, covered=WEBSITES)
        save()

    if unfinished('pdf'):
        started('pdf')
        sources = {NAMES[i]: 'unavailable: ' + why for i, why in UNAVAILABLE['pdf'].items()}
        for i in PDF_INDEX:
            if i in disabled():
                sources[NAMES[i]] = 'disabled'
                continue
            try:
                links = pdf_links(i, since, fetcher)
                results = []
                for day, url in sorted(links.items(), reverse=True):
                    beat('backfill', 'running', f'{NAMES[i]} PDF {day}')
                    results.append(edition(i, day, url, fetcher))
                    cleanup()
                ok = results.count('complete')
                note = '; ' + LIMITED['pdf'][i] if i in LIMITED['pdf'] else ''
                sources[NAMES[i]] = (f'partial: {ok} of {BACKFILL_DAYS} days complete, {results.count("review")} need review, '
                                     f'{results.count("failed")} failed, {BACKFILL_DAYS - len(results)} not listed{note}')
            except Exception as exc:
                sources[NAMES[i]] = 'failed: ' + type(exc).__name__
        coverage['pdf'] = dict(status='finished', sources=sources)
        save()

    if unfinished('openai'):
        result = websearch.search(keyword, BACKFILL_DAYS, 'backfill', client=client, fetcher=fetcher)
        if result['status'].startswith('searched'):
            result = {**result, 'status': 'searched', 'note': result['status']}
        coverage['openai'] = result
        save()
    return coverage


def needs_work(coverage):
    openai = coverage.get('openai', {}).get('status', '')
    waiting = openai.startswith(('disabled', 'unavailable', 'paused'))
    return (coverage.get('pdf', {}).get('status') != 'finished' or 'openai' not in coverage
            or coverage.get('website', {}).get('status') != 'finished'
            or coverage['website'].get('covered') != WEBSITES
            or waiting and websearch.state() == 'enabled')


def searching(term):
    """False once the keyword is switched off or deleted. Read each time: it can change mid-run."""
    with db() as c:
        _, keys = get_keywords(c)
    return any(k['on'] and norm(k['v']) == term for k in keys)


def backfill_once(**kwargs):
    with db() as c:
        get_keywords(c)
        # A newly added keyword goes ahead of older jobs that are only being retried.
        jobs = c.execute("SELECT term, keyword, coverage FROM jobs ORDER BY coverage!='{}', created").fetchall()
    for term, keyword, coverage in jobs:
        coverage = json.loads(coverage)
        if needs_work(coverage) and searching(term):
            beat('backfill', 'running', 'keyword backfill')
            run_backfill(term, json.loads(keyword), coverage, **kwargs)


def new_keyword():
    with db() as c:
        jobs = [t for t, in c.execute("SELECT term FROM jobs WHERE coverage='{}'")]
    return any(map(searching, jobs))


def run_agent():
    """Sleeps until the cron job asks for a run, so searches happen exactly on its schedule."""
    state, detail = 'idle', 'waiting for the hourly trigger'
    while True:
        try:
            if agent.take_request():
                result = agent.run_once(heartbeat=lambda d: beat('agent', 'running', d))
                state, detail = 'idle', f"last run: {result['status']}"
        except Exception as exc:
            logging.exception('agent cycle failed')
            state, detail = 'error', type(exc).__name__
        beat('agent', state, detail)
        time.sleep(5)


def run(name):
    if name == 'agent':
        run_agent()
    while True:
        try:
            if name == 'monitor':
                monitor_once()
                wait = seconds('PULSE_SECONDS', 300, 300)
            elif name == 'scanner':
                read_uploads()
                done = scan_once()
                t = datetime.now(TZ)
                wait = max(30, (next_run(t, done) - t).total_seconds())
            else:
                backfill_once()
                wait = seconds('BACKFILL_SECONDS', 120, 30)
            state, detail = 'idle', ''
        except Exception as exc:
            logging.exception('%s cycle failed', name)
            wait, state, detail = 300, 'error', type(exc).__name__
        until = datetime.now(TZ) + timedelta(seconds=wait)
        while (left := (until - datetime.now(TZ)).total_seconds()) > 0:
            beat(name, state, detail or 'next run ' + until.strftime('%H:%M'))
            if name == 'scanner' and state != 'error':
                # An uploaded issue is read within seconds, without waiting for the next scan.
                try:
                    read_uploads()
                except Exception:
                    logging.exception('reading uploads failed')
                time.sleep(min(5, left))
                continue
            if name != 'backfill' or state == 'error':
                time.sleep(min(60, left))
                continue
            # A keyword added while waiting is searched within seconds, not at the next cycle.
            if new_keyword():
                break
            time.sleep(min(5, left))


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    if len(sys.argv) != 2 or sys.argv[1] not in ('monitor', 'scanner', 'backfill', 'agent'):
        sys.exit('usage: python workers.py monitor|scanner|backfill|agent')
    run(sys.argv[1])
