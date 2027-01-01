import io, json, os, subprocess, sys, tempfile, unittest, shutil, socket
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
import httpx, fitz
from fastapi.testclient import TestClient
import agent, backend, cron, gdelt, social, sources, store, websearch, workers
from clip import norm as clip_norm, find
from matching import matches, norm
from scan import next_scan, TZ

TOKEN = 'test-token-' + 'x' * 32
# Tests never reach the social platforms with real keys.
os.environ.pop('YOUTUBE_API_KEY', None)
os.environ.pop('X_BEARER_TOKEN', None)
os.environ.pop('INSTAGRAM_ACCESS_TOKEN', None)
os.environ['GDELT_SEARCH_ENABLED'] = 'false'
os.environ.pop('SERPER_API_KEY', None)
AUTH = {'Authorization': 'Bearer ' + TOKEN}
TODAY = datetime.now(TZ).date()


def feed(domain, title):
    stamp = datetime.now(TZ).strftime('%a, %d %b %Y %H:%M:%S +0300')
    return (f'<rss><channel><item><title>{title}</title><link>https://{domain}/a</link>'
            f'<pubDate>{stamp}</pubDate></item></channel></rss>').encode()


def page(title, text, date=True):
    stamp = f'<meta property="article:published_time" content="{TODAY}T08:00:00+03:00">' if date else ''
    return f'<html><head><meta property="og:title" content="{title}">{stamp}</head><body><p>{text}</p></body></html>'.encode()


class Isolated(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        env = {'PULSE_DB': str(self.dir / 'test.db'), 'PULSE_CACHE': str(self.dir / 'cache'), 'ADMIN_TOKEN': TOKEN,
               'OPENAI_SEARCH_ENABLED': 'false', 'OPENAI_API_KEY': '', 'PULSE_DISABLED_SOURCES': ''}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(backend.app)


class Api(Isolated):
    def test_every_api_route_needs_the_key(self):
        for method, path in [('get', '/api/news'), ('get', '/api/keywords'), ('put', '/api/keywords'),
                             ('post', '/api/search'), ('get', '/api/scan'), ('get', '/api/workers')]:
            self.assertEqual(getattr(self.client, method)(path).status_code, 401, path)
            self.assertEqual(getattr(self.client, method)(path, headers={'Authorization': 'Bearer no'}).status_code, 401)
        with mock.patch.dict(os.environ, {'ADMIN_TOKEN': 'short'}):
            self.assertEqual(self.client.get('/api/news', headers={'Authorization': 'Bearer short'}).status_code, 503)

    def test_health_site_and_status(self):
        self.assertEqual(self.client.get('/health').json(), {'status': 'ok', 'workers_alive': False})
        for name in backend.WORKERS:
            store.beat(name, 'idle')
        self.assertTrue(self.client.get('/health').json()['workers_alive'])
        self.assertTrue(self.client.get('/api/workers', headers=AUTH).json()['scanner']['alive'])
        self.assertIn('Kuwait Pulse', self.client.get('/').text)
        self.assertEqual(self.client.get('/desk/').status_code, 200)

    def test_keywords_persist_and_queue_backfill_once(self):
        first = self.client.get('/api/keywords', headers=AUTH).json()
        keys = first['keys'] + [store.keyword('airport')]
        saved = self.client.put('/api/keywords', headers=AUTH, json={'revision': 0, 'keys': keys})
        self.assertEqual(saved.json(), {'revision': 1})
        self.assertEqual(self.client.put('/api/keywords', headers=AUTH, json={'revision': 0, 'keys': []}).status_code, 409)
        with store.db() as c:  # a fresh connection reads what was written
            self.assertEqual(store.get_keywords(c)[1][-1]['v'], 'airport')
            jobs = c.execute('SELECT count(*) FROM jobs').fetchone()[0]
        self.client.put('/api/keywords', headers=AUTH, json={'revision': 1, 'keys': keys})
        with store.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM jobs').fetchone()[0], jobs)

    def test_rss_to_feed_without_duplicates(self):
        data = {url: feed(sources.urlsplit(url).netloc, 'Food security TEST ONLY') for url in [*sources.RSS.values(), *(u for _, u in sources.MORE_RSS)]}
        for _ in range(2):
            workers.poll_rss(data.__getitem__)
        body = self.client.get('/api/news', headers=AUTH).json()
        self.assertEqual(len(body['articles']), len(sources.RSS))  # both Al Anbaa feeds list the same link
        self.assertEqual(body['articles'][0][5], ['Food security'])
        self.assertIn('RSS retrieved', body['health']['0']['status'])
        with self.assertRaises(ValueError):
            sources.parse_rss(1, feed('kuwaittimes.com', 'x'))

    def test_pdf_matches_show_a_short_excerpt(self):
        with store.db() as c:
            body = 'filler ' * 60 + 'new food security plan ' + 'filler ' * 60
            store.save_page(c, 0, '2026-12-28T00:00', 'PDF page 1', '', 'https://kuwaittimes.com/x.pdf#page=1', 'pdf', body)
        text = self.client.get('/api/news', headers=AUTH).json()['articles'][0][3]
        self.assertIn('food security', text)
        self.assertLess(len(text.split()), 35)

    def test_canonical_url_dedup(self):
        with store.db() as c:
            for url in ['https://alseyassah.com/article/1/الأمن/', 'https://www.alseyassah.com/article/1/%D8%A7%D9%84%D8%A3%D9%85%D9%86?utm_source=x']:
                store.save_page(c, 1, '2026-12-28T10:00', 'الأمن الغذائي', '', url, 'rss')
            self.assertEqual(c.execute('SELECT count(*) FROM pages').fetchone()[0], 1)


class Matching(unittest.TestCase):
    def test_variants_and_clip(self):
        self.assertEqual(clip_norm('إلهيئـة_العامّه'), clip_norm('الهيئة العامة'))
        self.assertTrue(list(find([[0] * 4 + [s] for s in ['Food', 'security,']], 'food security')))

    @unittest.skipUnless(shutil.which('node'), 'node not installed')
    def test_python_matches_javascript(self):
        cases = [[text, k] for text in ['الغـذاء_والتغذيه', 'PAFNKWT', 'PAFN.', 'FOOD-security now', 'أمنٌ غذائي', 'sports PAFN', 'x_PAFN']
                 for k in [{'v': 'PAFN'}, {'v': 'PAFN', 'mode': 1}, {'v': 'الغذاء والتغذية'}, {'v': 'Food security'},
                           {'v': 'امن غذائي'}, {'v': 'PAFN', 'exclude': 'sports'}, {'v': 'zz', 'aliases': 'PAFN، x'}]]
        js = json.loads(subprocess.run(['node', 'test.cjs', 'match'], input=json.dumps(cases), capture_output=True,
                                       text=True, check=True).stdout)
        py = [matches(0, '', text, {**store.keyword(''), **k}, norm(' ' + text)) for text, k in cases]
        self.assertEqual(py, js)


class OpenAI(Isolated):
    def mock_client(self, urls, status=200):
        self.requests = []

        def handle(request):
            self.requests.append(request)
            if status != 200:
                return httpx.Response(status, text='Incorrect API key sk-secret-value')
            return httpx.Response(200, json={'output': [
                {'type': 'web_search_call', 'action': {'type': 'search', 'sources': [{'url': u} for u in urls[:-1]]}},
                {'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(
                    {'equivalents': ['الأمن الغذائي'], 'urls': urls})}]}], 'usage': {'input_tokens': 5, 'output_tokens': 2}})
        return httpx.Client(transport=httpx.MockTransport(handle))

    def enabled(self):
        return mock.patch.dict(os.environ, {'OPENAI_SEARCH_ENABLED': 'true', 'OPENAI_API_KEY': 'sk-test-not-real'})

    def test_disabled_until_approved(self):
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-test-not-real'}):
            client = self.mock_client(['https://a.example/x'])
            result = websearch.search(store.keyword('Food security'), 30, 'test', client=client)
            self.assertIn('awaiting approval', result['status'])
            self.assertEqual(self.requests, [])
            self.assertEqual(self.client.post('/api/search', headers=AUTH, json={'term': 'PAFN'}).status_code, 403)

    def test_feed_reports_web_search_status(self):
        def web():
            return self.client.get('/api/news', headers=AUTH).json()['web']['state']
        self.assertEqual(web(), 'off')
        with mock.patch.dict(os.environ, {'GDELT_SEARCH_ENABLED': 'true'}):
            self.assertEqual(web(), 'waiting')
        with self.enabled():
            self.assertEqual(web(), 'waiting')
            websearch.search(store.keyword('PAFN'), 30, 'test',
                             client=self.mock_client(['https://a.example/x'], status=401))
            self.assertEqual(web(), 'failed')

    def test_only_dated_cited_matching_pages_are_stored(self):
        pages = {'https://a.example/ok': page('Arabic title', 'تقرير عن الأمن الغذائي في الكويت'),
                 'https://a.example/undated': page('Food security', 'food security', date=False),
                 'https://a.example/unrelated': page('Football', 'match report'),
                 'https://a.example/invented': page('Food security', 'food security')}
        client = self.mock_client(list(pages))  # the last URL is not among the tool's sources
        with self.enabled():
            result = websearch.search(store.keyword('Food security'), 30, 'test', client=client,
                                      fetcher=lambda url, *a: pages[url])
            body = self.client.get('/api/news', headers=AUTH)
        self.assertEqual((result['stored'], result['undated'], result['rejected']), (1, 1, 1))
        self.assertEqual([a[4] for a in body.json()['articles']], ['https://a.example/ok'])
        self.assertNotIn('sk-test', body.text)
        sent = json.loads(self.requests[0].content)
        self.assertEqual(sent['tools'][0]['type'], 'web_search')
        self.assertEqual((sent['max_tool_calls'], sent['store']), (4, False))

    def test_limits_and_errors_do_not_leak(self):
        with self.enabled(), mock.patch.dict(os.environ, {'OPENAI_DAILY_LIMIT': '1'}):
            client = self.mock_client(['https://a.example/x'], status=401)
            first = websearch.search(store.keyword('PAFN'), 30, 'test', client=client)
            second = websearch.search(store.keyword('PAFN'), 30, 'test', client=client)
        self.assertEqual(first['status'], 'failed: HTTP 401')
        self.assertIn('limit', second['status'])
        self.assertEqual(len(self.requests), 1)
        with store.db() as c:
            self.assertNotIn('sk-', str(c.execute('SELECT * FROM calls').fetchall()))


class Sources(Isolated):
    def test_private_addresses_are_refused(self):
        for url in ['http://example.com', 'https://127.0.0.1/', 'https://10.0.0.1/x', 'https://[::1]/', 'https://169.254.169.254/']:
            with self.assertRaises(ValueError, msg=url):
                sources.public_address(url)

    def test_only_listed_pdf_links_are_returned(self):
        listed = f'<a href="/pdf/{TODAY:%Y/%m/%d}/raimedia-{TODAY:%Y%m%d}-1.pdf?ts=1">today</a>'.encode()
        self.assertEqual(list(sources.pdf_links(4, TODAY - timedelta(days=30), lambda *a: listed)), [TODAY])

    def test_refusing_publisher_is_left_alone(self):
        listing = '<urlset>' + ''.join(f'<url><loc>https://www.aljarida.com/article/{n}</loc><lastmod>{TODAY}T01:00:00+03:00</lastmod></url>'
                                       for n in range(20)) + '</urlset>'
        calls = []

        def fetcher(url, *args):
            calls.append(url)
            if 'sitemaps' in url:
                return listing.encode()
            raise ValueError('HTTP 403')
        self.assertTrue(workers.poll_website(7, TODAY, 60, fetcher, pause=0)['blocked'])
        self.assertEqual(sum('/article/' in u for u in calls), 5)
        count = len(calls)
        self.assertTrue(workers.poll_website(7, TODAY, 60, fetcher, pause=0)['blocked'])
        self.assertEqual(len(calls), count)

    def test_al_wasat_article_is_read_from_its_own_markup(self):
        data = (f'<span id="ctl00_ContentPlaceHolder1_lblTitle" class="x">محليات / الأمن الغذائي</span>'
                f'<span id="ctl00_ContentPlaceHolder1_lblDate"><font>{TODAY:%d/%m/%Y} 01:00</font></span>'
                '<td><div id="cont" class="Articlebody"><div><span>سلامة الغذاء</span></div></div></td>').encode('cp1256')
        article = sources.read_wasat(data)
        self.assertEqual((article['published'].date(), article['body']), (TODAY, 'سلامة الغذاء'))

    def test_backfill_channels_are_independent_and_report_gaps(self):
        article = 'https://alseyassah.com/article/1/x'

        def fetcher(url, *args):
            if 'sitemaps' in url and 'alseyassah' in url:
                return (f'<urlset><url><loc>{article}</loc><lastmod>{TODAY}T01:00:00+03:00</lastmod></url></urlset>').encode()
            if url == article:
                return page('تقرير', 'الأمن الغذائي')
            raise ValueError('HTTP 403')
        keyword = store.keyword('الأمن الغذائي')
        with store.db() as c:
            store.get_keywords(c)
        result = workers.run_backfill(norm(keyword['v']), keyword, {}, fetcher=fetcher, pause=0)
        self.assertIn('searched', result['website']['sources']['Al Seyassah'])
        self.assertIn('unavailable', result['website']['sources']['Arab Times'])
        self.assertIn('unavailable', result['pdf']['sources']['Al Qabas'])
        self.assertIn('failed', result['pdf']['sources']['Al Rai'])
        self.assertIn('awaiting approval', result['openai']['status'])
        self.assertFalse(workers.needs_work(result))
        self.assertTrue(workers.needs_work({**result, 'website': {'status': 'finished'}}))  # sources added since
        self.assertEqual(len(self.client.get('/api/news', headers=AUTH).json()['articles']), 1)


class AlWasatPdf(unittest.TestCase):
    def test_current_issue_is_dated_from_the_page(self):
        page = ('<input type="hidden" id="ctl00_ContentPlaceHolder1_txtDate" value="01/01/2027" />'
                '<a href="Archive/111abc.pdf">العدد</a>').encode('cp1256')
        day = datetime(2027, 1, 1).date()
        self.assertEqual(sources.pdf_links(9, day, lambda *a: page),
                         {day: 'https://alwasat.com.kw/Archive/111abc.pdf?issue=2027-01-01'})
        self.assertEqual(sources.pdf_links(9, day + timedelta(days=1), lambda *a: page), {})
        with self.assertRaises(ValueError):
            sources.pdf_links(9, day, lambda *a: b'<html></html>')


class FeedPdfs(unittest.TestCase):
    def test_the_pdf_inside_each_issue_post_is_read(self):
        day = datetime(2027, 1, 1).date()
        url = 'https://alseyassah.com/article/1/x/'
        rss = (f'<rss><channel><item><title>1و2 يناير 2027</title><link>{url}</link>'
               '<pubDate>Thu, 31 Dec 2026 21:00:00 +0300</pubDate></item></channel></rss>').encode()
        pages = {sources.ISSUE_FEEDS[1]: rss, url: b'<a href="/alseyassah/uploads/images/1.pdf">PDF</a>'}
        self.assertEqual(sources.pdf_links(1, day, lambda u, *a: pages[u]),
                         {day: 'https://alseyassah.com/alseyassah/uploads/images/1.pdf'})
        pages[url] = b"<div data-file='https://alseyassah.com/alseyassah/uploads/images/2.pdf'></div>"
        self.assertEqual(sources.pdf_links(1, day, lambda u, *a: pages[u]),
                         {day: 'https://alseyassah.com/alseyassah/uploads/images/2.pdf'})
        posted = datetime(2026, 12, 31).date()
        self.assertEqual(sources.issue_date('1st Jan', 'https://x/news/1st-jan-2027-epaper/', posted), day)
        self.assertEqual(sources.issue_date('2026-12-30', url, posted), datetime(2026, 12, 30).date())


class Schedule(unittest.TestCase):
    def test_original_schedule(self):
        for hour, minute, expected in [(0, 0, '00:05'), (1, 59, '02:00'), (2, 0, '02:10'), (4, 0, '04:15'),
                                       (6, 0, '06:30'), (12, 0, '13:00'), (23, 55, '00:00')]:
            self.assertEqual(next_scan(datetime(2026, 12, 28, hour, minute, tzinfo=TZ)).strftime('%H:%M'), expected)

    def test_worker_schedule(self):
        at = lambda h, m: datetime(2026, 12, 28, h, m, tzinfo=TZ)
        self.assertEqual(workers.next_run(at(0, 7), False).strftime('%H:%M'), '00:10')
        self.assertEqual(workers.next_run(at(2, 1), False).strftime('%H:%M'), '02:10')
        self.assertEqual(workers.next_run(at(3, 0), True).strftime('%H:%M'), '04:00')
        self.assertEqual(workers.next_run(at(23, 30), True).strftime('%d %H:%M'), '29 00:00')


def scanned_pdf(path, pages):
    """Image-only pages, so any recognised word came from OCR."""
    out = fitz.open()
    for html in pages:
        source = fitz.open()
        p = source.new_page()
        p.insert_htmlbox(fitz.Rect(40, 40, 555, 800), html)
        pix = p.get_pixmap(dpi=170)
        out.new_page().insert_image(out[-1].rect, pixmap=pix)
    out.save(path)


class Editions(Isolated):
    def test_same_issue_is_not_processed_twice(self):
        calls = []

        def fetcher(url, *a):
            calls.append(url)
            return b'%PDF same bytes'

        def fake(path, day, cache):
            calls.append('ocr')
            folder = Path(cache) / 'p'
            folder.mkdir()
            (folder / '1.json').write_text(json.dumps(dict(native=[[0, 0, 0, 0, 'PAFN']], ocr=[])))
            return dict(day=str(day), cache=str(folder), pages=1, passed=1, complete=True, review=[])
        with mock.patch('scan.process', fake):
            for url in ['https://a/1.pdf?ts=1', 'https://a/1.pdf?ts=1', 'https://a/1.pdf?ts=2']:
                self.assertEqual(workers.edition(0, TODAY, url, fetcher), 'complete')
        self.assertEqual(calls.count('ocr'), 1)
        rows = self.client.get('/api/scan', headers=AUTH).json()['editions']
        self.assertEqual({r['status'] for r in rows}, {'complete'})
        self.assertEqual(len(calls), 3)  # two downloads, one OCR run

    def test_cache_cleanup(self):
        root = workers.cache_dir()
        root.mkdir(parents=True)
        old = root / 'old.pdf'
        old.write_bytes(b'x')
        os.utime(old, (0, 0))
        (root / 'new.pdf').write_bytes(b'x')
        workers.cleanup()
        self.assertEqual([p.name for p in root.glob('*.pdf')], ['new.pdf'])


class Uploads(Isolated):
    def pdf(self):
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), 'Annahar reports that PAFN inspected markets ' * 1)
            return doc.tobytes()

    def send(self, data, source=8, day=None, headers=AUTH):
        return self.client.post(f'/api/editions?source={source}&day={day or TODAY}', content=data, headers=headers)

    def test_bad_uploads_are_refused(self):
        self.assertEqual(self.send(self.pdf(), headers={}).status_code, 401)
        self.assertEqual(self.send(b'<html>').status_code, 415)
        self.assertEqual(self.send(self.pdf(), source=2).status_code, 422)
        self.assertEqual(self.send(self.pdf(), day=TODAY + timedelta(days=5)).status_code, 422)
        with mock.patch.object(backend, 'UPLOAD_LIMIT', 10):
            self.assertEqual(self.send(self.pdf()).status_code, 413)
        self.assertEqual(workers.queued_uploads(), [])

    def test_the_waiting_scanner_picks_up_uploads(self):
        class Stop(BaseException):
            pass
        with mock.patch.object(workers, 'scan_once', return_value=True), \
             mock.patch.object(workers, 'read_uploads') as read, \
             mock.patch.object(workers.time, 'sleep', side_effect=[None, Stop]) as sleep:
            with self.assertRaises(Stop):
                workers.run('scanner')
        self.assertEqual(read.call_count, 3)  # once before the scan, then at every wake-up
        self.assertTrue(all(c.args[0] <= 5 for c in sleep.call_args_list))

    @unittest.skipUnless(shutil.which('tesseract'), 'tesseract is not installed')
    def test_an_uploaded_issue_reaches_the_feed(self):
        self.assertEqual(self.send(self.pdf()).status_code, 202)
        workers.read_uploads()
        found = self.client.get('/api/news', headers=AUTH).json()['articles']
        self.assertEqual([(a[0], a[5], a[6]) for a in found], [(8, ['PAFN'], 'pdf')])
        self.assertIn('issue=', found[0][4])
        done = self.client.get('/api/scan', headers=AUTH).json()['uploads']
        self.assertEqual([(u['source'], u['pages']) for u in done], [(8, 1)])
        self.assertEqual(list((self.dir / 'cache' / 'uploads').iterdir()), [])


class Social(Isolated):
    def platforms(self, status=200):
        self.requests = []
        published = datetime.now(TZ).isoformat(timespec='seconds')

        def handle(request):
            self.requests.append(request)
            if status != 200:
                return httpx.Response(status, text='bad key secret-key')
            if request.url.path.endswith('/search') and 'youtube' in request.url.path:
                return httpx.Response(200, json={'items': [{'id': {'videoId': 'v1'}}, {'id': {'videoId': 'v2'}}]})
            if request.url.path.endswith('/videos'):
                return httpx.Response(200, json={'items': [
                    {'id': i, 'snippet': {'title': t, 'description': d, 'channelTitle': 'KTV', 'publishedAt': published}}
                    for i, t, d in [('v1', 'News', 'x' * 700 + ' food security'), ('v2', 'Football', 'match')]]})
            return httpx.Response(200, json={'data': [{'id': '9', 'author_id': '1', 'created_at': published,
                                                       'text': 'Food security plan approved'}],
                                             'includes': {'users': [{'id': '1', 'username': 'kw'}]},
                                             'meta': {'newest_id': '9'}})
        return httpx.Client(transport=httpx.MockTransport(handle))

    def keys(self):
        with store.db() as c:
            store.get_keywords(c)
            store.set_keywords(c, 0, [store.keyword('Food security')])

    def feed(self):
        return self.client.get('/api/news', headers=AUTH)

    def test_no_key_means_no_request(self):
        self.keys()
        social.poll(self.platforms())
        self.assertEqual(self.requests, [])
        self.assertEqual(self.feed().json()['social'], {p: {'state': 'no key'} for p in ('youtube', 'x', 'instagram')})

    def test_matching_posts_reach_the_feed_once_per_interval(self):
        self.keys()
        with mock.patch.dict(os.environ, {'YOUTUBE_API_KEY': 'secret-key', 'X_BEARER_TOKEN': 'secret-token'}):
            client = self.platforms()
            social.poll(client)
            social.poll(client)
            body = self.feed()
            with store.db() as c:
                c.execute('UPDATE social_calls SET at=?', ((datetime.now(TZ) - timedelta(days=1)).isoformat(),))
            social.poll(client)
        self.assertEqual(sorted(a[4] for a in body.json()['articles']),
                         ['https://www.youtube.com/watch?v=v1', 'https://x.com/kw/status/9'])
        self.assertEqual(body.json()['social']['x']['state'], 'ok')
        self.assertNotIn('secret', body.text)
        self.assertEqual(len(self.requests), 6)
        self.assertNotIn('secret', ''.join(str(r.url) for r in self.requests))
        self.assertEqual(self.requests[-1].url.params['since_id'], '9')

    def test_instagram_searches_hashtags(self):
        self.keys()
        seen = []

        def handle(request):
            seen.append(request)
            if request.url.path.endswith('/ig_hashtag_search'):
                return httpx.Response(200, json={'data': [{'id': '17'}]})
            return httpx.Response(200, json={'data': [{'id': '1', 'caption': '#FoodSecurity plan', 'permalink':
                                  'https://www.instagram.com/p/abc/', 'timestamp': '2026-12-28T10:00:00+0000'}]})
        with mock.patch.dict(os.environ, {'INSTAGRAM_ACCESS_TOKEN': 'secret-token', 'INSTAGRAM_USER_ID': '5'}):
            social.poll(httpx.Client(transport=httpx.MockTransport(handle)))
            body = self.feed()
        self.assertEqual(seen[0].url.params['q'], 'Foodsecurity')
        self.assertEqual(body.json()['articles'][0][1], '2026-12-28T13:00')
        self.assertNotIn('secret', body.text + ''.join(str(r.url) for r in seen))
        self.assertEqual(social.hashtags(store.keyword('سلامة الغذاء')), ['سلامة_الغذاء'])

    def test_failures_are_reported_without_secrets(self):
        self.keys()
        with mock.patch.dict(os.environ, {'X_BEARER_TOKEN': 'secret-token'}):
            social.poll(self.platforms(status=401))
            body = self.feed()
        self.assertEqual(body.json()['social']['x']['detail'], 'failed HTTP 401')
        self.assertNotIn('secret', body.text)


class FreeWeb(Isolated):
    def client_for(self, urls, status=200):
        self.requests = []

        def handle(request):
            self.requests.append(request)
            return httpx.Response(status, json={'articles': [{'url': u} for u in urls]})
        return httpx.Client(transport=httpx.MockTransport(handle))

    def test_only_matching_dated_pages_are_stored_one_keyword_per_cycle(self):
        with store.db() as c:
            store.get_keywords(c)
            store.set_keywords(c, 0, [store.keyword('الأمن الغذائي'), store.keyword('Food security'), store.keyword('PAFN')])
        pages = {'https://a.example/ok': page('Plan', 'Kuwait food security plan'),
                 'https://a.example/undated': page('Food security', 'food security', date=False),
                 'https://a.example/other': page('Football', 'match report')}
        client = self.client_for(list(pages))
        with mock.patch.dict(os.environ, {'GDELT_SEARCH_ENABLED': 'true'}):
            for _ in range(3):
                gdelt.poll(client, fetcher=lambda url, *a: pages[url])
            body = self.client.get('/api/news', headers=AUTH).json()
        # The Arabic-only keyword is skipped, and each other keyword is searched once.
        self.assertEqual([r.url.params['query'] for r in self.requests], ['"Food security" kuwait', 'PAFN kuwait'])
        self.assertEqual([a[4] for a in body['articles']], ['https://a.example/ok'])
        self.assertEqual(body['web']['state'], 'ok')

    def test_a_refused_search_is_retried(self):
        client = self.client_for([], status=429)
        with mock.patch.dict(os.environ, {'GDELT_SEARCH_ENABLED': 'true'}):
            gdelt.poll(client)
            self.assertEqual(self.client.get('/api/news', headers=AUTH).json()['web']['state'], 'busy')
            for _ in range(10):
                gdelt.poll(client)
        queries = [r.url.params['query'] for r in self.requests]
        self.assertGreater(len(queries), len(set(queries)))


class Paused(Isolated):
    def test_a_switched_off_keyword_is_not_backfilled(self):
        with store.db() as c:
            store.get_keywords(c)
            store.set_keywords(c, 0, [{**k, 'on': False} for k in store.get_keywords(c)[1]])
        with mock.patch.object(workers, 'run_backfill') as run:
            workers.backfill_once()
            self.assertFalse(workers.new_keyword())
        run.assert_not_called()


class GoogleAgent(Isolated):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {'SERPER_API_KEY': 'k', 'AGENT_TOKEN': 'a' * 32,
                                               'AGENT_MIN_INTERVAL_SECONDS': '0', 'AGENT_UPDATE_CHECK_HOURS': '1'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.text = ' '.join(f'word{n}' for n in range(80)) + ' food security plan for Kuwait'
        self.pages, self.results, self.requests, self.fail = {}, [], [], 0
        self.keys(store.keyword('Food security'), store.keyword('food  security'),
                  {**store.keyword('PAFN'), 'on': False})

    def keys(self, *keys):
        with store.db() as c:
            revision, _ = store.get_keywords(c)
            store.set_keywords(c, revision, list(keys))

    def add(self, url, title, text=None):
        self.pages[url] = page(title, text or self.text)
        self.results.append(dict(link=url, title=title, snippet='snippet', date='2 hours ago'))

    def run_agent(self):
        def handle(request):
            self.requests.append(json.loads(request.content))
            if self.fail:
                self.fail -= 1
                return httpx.Response(503)
            return httpx.Response(200, json={'organic': self.results})
        return agent.run_once(httpx.Client(transport=httpx.MockTransport(handle)),
                              fetcher=lambda url, *a: self.pages[url], sleep=lambda s: None)

    def feed(self):
        return self.client.get('/api/news', headers=AUTH).json()['articles']

    def test_past_hour_once_per_keyword_and_no_duplicates(self):
        self.add('https://a.example/story', 'Kuwait launches a new food security plan')
        self.add('https://www.a.example/story/amp?utm_source=x', 'Kuwait launches a new food security plan')
        self.add('https://b.example/copy', 'Kuwait launches a new food security plan')
        self.assertEqual(self.run_agent()['new'], 1)
        self.assertEqual(self.requests, [dict(q='Food security', gl='kw', location='Kuwait', hl='en', tbs='qdr:h',
                                              num=10, page=1)])
        self.assertEqual(self.run_agent()['new'], 0)
        [article] = self.feed()
        self.assertEqual(article[5], ['Food security', 'food  security'])
        self.assertFalse(article[8]['undated'])

    def test_new_keywords_join_and_disabled_ones_leave(self):
        self.keys(store.keyword('PAFN'), {**store.keyword('Food security'), 'on': False})
        self.run_agent()
        self.assertEqual([r['q'] for r in self.requests], ['PAFN'])

    def test_a_changed_article_is_marked_updated(self):
        self.add('https://a.example/story', 'Kuwait launches a new food security plan', self.text * 2)
        self.run_agent()
        with store.db() as c:
            c.execute("UPDATE agent_seen SET checked='2026-01-01T00:00:00+03:00'")
        self.pages['https://a.example/story'] = page('Kuwait launches a new food security plan',
                                                     'food security ' + ' '.join(f'other{n}' for n in range(90)))
        self.assertEqual(self.run_agent()['updated'], 1)
        self.assertTrue(self.feed()[0][8]['updated'])

    def test_failures_are_retried_and_logged(self):
        self.fail = 4  # three tries, then one more in the second pass
        self.assertEqual(self.run_agent()['status'], 'ok')
        self.assertEqual(len(self.requests), 5)
        self.assertEqual(self.client.get('/api/agent/log', headers=AUTH).json()[0]['status'], 'ok')

    def test_daily_limit_stops_the_run(self):
        with mock.patch.dict(os.environ, {'SERPER_DAILY_LIMIT': '0'}):
            self.assertEqual(self.run_agent()['status'], 'stopped: daily search limit reached')

    def test_the_cron_token_can_only_start_a_run(self):
        token = {'Authorization': 'Bearer ' + 'a' * 32}
        self.assertEqual(self.client.post('/api/agent/run').status_code, 401)
        self.assertEqual(self.client.post('/api/agent/run', headers=token).status_code, 202)
        self.assertEqual(self.client.get('/api/news', headers=token).status_code, 401)
        self.assertTrue(agent.take_request())
        self.assertFalse(agent.take_request())


@unittest.skipUnless(shutil.which('tesseract'), 'tesseract not installed (runs in the Docker image)')
class Ocr(Isolated):
    def test_arabic_and_english_ocr_reach_the_feed_once(self):
        words = 'the ministry said that new plans for the national food security program were approved this week ' * 2
        arabic = 'أعلنت الهيئة العامة للغذاء والتغذية عن خطة جديدة لدعم الأمن الغذائي في الكويت خلال العام الحالي ' * 2
        path = self.dir / 'scan.pdf'
        scanned_pdf(path, [f'<p style="font-size:18px">{words}</p>', f'<p dir="rtl" style="font-size:20px">{arabic}</p>'])
        from scan import read_page
        folder = self.dir / 'pages'
        folder.mkdir()
        for i in range(2):
            read_page((path, i, folder))
        workers.index_edition(7, TODAY, 'https://www.aljarida.com/x.pdf', folder, 2)
        found = {a[4][-7:]: a[5] for a in self.client.get('/api/news', headers=AUTH).json()['articles']}
        self.assertIn('Food security', found['#page=1'])
        self.assertIn('الأمن الغذائي', found['#page=2'])


if __name__ == '__main__':
    unittest.main()
