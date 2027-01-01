"""Publisher registry, safe fetching, and discovery of articles and PDF editions.

Only links a publisher lists are followed; filenames are never guessed.
"""
import html, ipaddress, os, re, socket, subprocess, tempfile, time, json
import xml.etree.ElementTree as XML
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote, unquote, urljoin, urlsplit
from store import TZ

# Index = position in dist/data.js `sources`. 10 is any other website found by web search.
NAMES = ['Kuwait Times', 'Al Seyassah', 'KUNA', 'Arab Times', 'Al Rai', 'Al Qabas', 'Al Anbaa', 'Al Jarida',
         'Al Nahar', 'Al Wasat', 'Web']
OTHER = 10
DOMAINS = {'kuwaittimes.com': 0, 'alseyassah.com': 1, 'kuna.net.kw': 2, 'arabtimesonline.com': 3, 'alraimedia.com': 4,
           'alqabas.com': 5, 'alanba.com.kw': 6, 'aljarida.com': 7, 'annaharkw.com': 8, 'alwasat.com.kw': 9}
RSS = {0: 'https://kuwaittimes.com/rssFeed/0', 1: 'https://alseyassah.com/rssFeed/0/',
       3: 'https://www.arabtimesonline.com/rssFeed/0/', 6: 'https://www.alanba.com.kw/rss/kuwait-news'}
MORE_RSS = [(6, 'https://www.alanba.com.kw/rss/economy-news')]
# Publishers with monthly sitemaps, which make real 30-day website backfill possible.
SITEMAPS = {0: 'https://kuwaittimes.com/sitemaps/{y}/{m}/sitemap_0.xml',
            1: 'https://alseyassah.com/sitemaps/{y}/{m}/sitemap_0.xml',
            3: 'https://www.arabtimesonline.com/sitemaps/{y}/{m}/sitemap_0.xml',
            4: 'https://www.alraimedia.com/sitemaps/{y}/{m}/sitemap_0.xml',
            7: 'https://www.aljarida.com/sitemaps/{y}/{m}/sitemap_0.xml'}
# No sitemap of articles: read what the front and section pages currently link to.
LISTINGS = {9: 'https://alwasat.com.kw/'}
WEBSITES = sorted(set(SITEMAPS) | set(LISTINGS))
BLOCKED = 'Publisher blocks automated access'
# These post each issue as an article that carries the PDF; the feed lists those articles.
ISSUE_FEEDS = {1: 'https://alseyassah.com/rssFeed/100/', 3: 'https://www.arabtimesonline.com/rssFeed/89/'}
PDF_INDEX = {**ISSUE_FEEDS, 0: 'https://kuwaittimes.com/archive-pdf', 4: 'https://www.alraimedia.com/newspaper/pdf',
             7: 'https://www.aljarida.com/', 9: 'https://alwasat.com.kw/newspdf.aspx'}
UNAVAILABLE = {
    'website': {2: 'News loads only through an interface its robots.txt disallows',
                5: 'Article text is not in the page without an account', 8: BLOCKED},
    'pdf': {2: 'Wire service, no newspaper',
            5: 'Subscription required', 6: 'Publisher blocks automated access', 8: 'Publisher blocks automated access'},
}
LIMITED = {'website': {6: 'RSS holds only recent items', 9: 'Only articles currently linked from its pages; no 30-day archive'},
           'pdf': {4: 'Only the current issue is listed', 7: 'Only the current issue is listed (past-issues page blocks bots)',
                   9: 'Only the current issue is read',
                   1: 'Only issues still in the feed', 3: 'Only issues still in the feed'}}
AGENT = 'KuwaitPulsePilot/0.2'


def disabled():
    return {int(x) for x in os.getenv('PULSE_DISABLED_SOURCES', '').split(',') if x.strip().isdigit()}


def source_for(url):
    host = (urlsplit(url).hostname or '').lower()
    return next((i for d, i in DOMAINS.items() if host == d or host.endswith('.' + d)), OTHER)


def public_address(url):
    """Reject anything but https on a public IP; return the address to pin."""
    p = urlsplit(url)
    if p.scheme != 'https' or not p.hostname or p.username or p.port not in (None, 443):
        raise ValueError('Unsupported URL')
    addresses = [a[4][0] for a in socket.getaddrinfo(p.hostname, 443, type=socket.SOCK_STREAM)]
    if not addresses or not all(ipaddress.ip_address(a).is_global for a in addresses):
        raise ValueError('Non-public address')
    return p.hostname, addresses[0]


def fetch(url, limit=4_000_000, timeout=60):
    """curl with every redirect hop re-validated (URLs may come from web search)."""
    url = quote(url, safe=":/?&=#%+,;@!$'()*~-._")
    for _ in range(4):
        host, ip = public_address(url)
        with tempfile.NamedTemporaryFile() as body:
            out = subprocess.run(
                ['curl', '-sS', '--proto', '=https', '--max-time', str(timeout), '--max-filesize', str(limit), '-A', AGENT,
                 '--resolve', f'{host}:443:{f"[{ip}]" if ":" in ip else ip}', '-o', body.name,
                 '-w', '%{http_code}\n%{redirect_url}', url],
                check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={'PATH': os.environ.get('PATH', '')}
            ).stdout.decode().split('\n')
            code = int(out[0])
            if 300 <= code < 400 and len(out) > 1 and out[1]:
                url = out[1]
                continue
            if code != 200:
                raise ValueError(f'HTTP {code}')
            data = open(body.name, 'rb').read(limit + 1)
            if len(data) > limit:
                raise ValueError('Response too large')
            return data
    raise ValueError('Too many redirects')


def local(stamp):
    return stamp.astimezone(TZ).strftime('%Y-%m-%dT%H:%M')


def clean_text(value):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', value or '')).split())


def parse_xml(data):
    if b'<!DOCTYPE' in data.upper():
        raise ValueError('Unsupported XML')
    return XML.fromstring(data)


def parse_rss(i, data):
    records = []
    for item in parse_xml(data).findall('./channel/item'):
        url = (item.findtext('link') or '').strip()
        if urlsplit(url).scheme != 'https' or source_for(url) != i:
            continue
        title = clean_text(item.findtext('title'))
        if not title:
            continue
        stamp = parsedate_to_datetime(item.findtext('pubDate'))
        if not stamp.tzinfo:
            raise ValueError('Unknown publication timezone')
        records.append((i, local(stamp), title, clean_text(item.findtext('description'))[:600], url))
    if not records:
        raise ValueError('Empty or changed RSS format')
    return records


def parse_date(value):
    stamp = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=TZ)


def sitemap_urls(i, since, fetcher=fetch):
    """(url, lastmod) for articles modified on or after `since` (a date), newest first."""
    found, month = {}, datetime.now(TZ).date().replace(day=1)
    while month >= since.replace(day=1):
        root = parse_xml(fetcher(SITEMAPS[i].format(y=month.year, m=month.month), 8_000_000))
        for node in root.findall('{*}url'):
            url, mod = (node.findtext('{*}loc') or '').strip(), node.findtext('{*}lastmod')
            if url and mod and source_for(url) == i and parse_date(mod).astimezone(TZ).date() >= since:
                found[url] = parse_date(mod)
        month = (month - timedelta(days=1)).replace(day=1)
    return sorted(found.items(), key=lambda x: x[1], reverse=True)


def _meta(page, name):
    for tag in re.findall(r'<meta\b[^>]*>', page, re.I):
        if re.search(rf'(?:property|name|itemprop)\s*=\s*["\']{re.escape(name)}["\']', tag, re.I):
            m = re.search(r'content\s*=\s*"([^"]*)"|content\s*=\s*\'([^\']*)\'', tag, re.I)
            if m:
                return html.unescape(m[1] or m[2] or '')


def read_article(data):
    """Title, description, visible paragraphs and the publisher's own publication date."""
    page = data.decode('utf-8', 'replace')
    stamp = None
    ld = re.search(r'"datePublished"\s*(?::|content=)\s*"([^"]+)"', page)
    for value in (ld and ld[1], _meta(page, 'article:published_time'), _meta(page, 'datePublished')):
        try:
            stamp = stamp or (parse_date(value) if value else None)
        except ValueError:
            pass
    title = clean_text(_meta(page, 'og:title') or (re.search(r'<title[^>]*>(.*?)</title>', page, re.S | re.I) or ['', ''])[1])
    title = re.sub(r'\s+[-|]\s+[^-|]{2,40}$', '', title)
    summary = clean_text(_meta(page, 'og:description') or _meta(page, 'description'))[:600]
    stripped = re.sub(r'<(script|style|nav|header|footer|aside)\b.*?</\1>', ' ', page, flags=re.S | re.I)
    body = ' '.join(filter(None, map(clean_text, re.findall(r'<p\b[^>]*>(.*?)</p>', stripped, re.S | re.I))))
    return dict(title=title, summary=summary, body=body[:40_000], published=stamp)


def listing_urls(i, fetcher=fetch):
    """(url, None) for articles linked from Al Wasat's front page and its section pages, newest id first."""
    def read(url):
        return fetcher(url, 3_000_000, 30).decode('cp1256', 'replace')
    front = read(LISTINGS[i])
    pages = [front]
    for section in sorted(set(re.findall(r'href="(Category\.aspx\?catid=\d+)"', front)))[:25]:
        try:
            pages.append(read(urljoin(LISTINGS[i], section)))
        except Exception:
            pass  # one section failing must not hide the others
    ids = {int(n) for page in pages for n in re.findall(r'ArticleDetail\.aspx\?id=(\d+)', page)}
    if not ids:
        raise ValueError('Empty or changed page format')
    return [(urljoin(LISTINGS[i], f'ArticleDetail.aspx?id={n}'), None) for n in sorted(ids, reverse=True)]


def read_wasat(data):
    page = data.decode('cp1256', 'replace')

    def label(name):
        m = re.search(rf'id="ctl00_ContentPlaceHolder1_{name}"[^>]*>(.*?)</span>', page, re.S)
        return clean_text(m[1]) if m else ''
    when = re.search(r'(\d{1,2}/\d{1,2}/\d{4})(?:\s+(\d{1,2}:\d{2}))?', label('lblDate'))
    stamp = datetime.strptime(f'{when[1]} {when[2] or "00:00"}', '%d/%m/%Y %H:%M').replace(tzinfo=TZ) if when else None
    text = re.search(r'<div id="cont" class="Articlebody"[^>]*>(.*?)</td>', page, re.S)
    body = clean_text(re.sub(r'<(script|style)\b.*?</\1>', ' ', text[1], flags=re.S | re.I)) if text else ''
    return dict(title=label('lblTitle'), summary=body[:600], body=body[:40_000], published=stamp)


MONTHS_AR = 'يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر'.split()


def issue_date(title, url, posted):
    """The issue date the publisher names; issues are posted the evening before."""
    text = f'{title} {unquote(url)}'.lower()
    try:
        if m := re.search(r'(\d{1,2})(?:st|nd|rd|th)[- ]([a-z]{3})[a-z]*[- ](\d{4})', text):
            return datetime.strptime(f'{m[1]} {m[2]} {m[3]}', '%d %b %Y').date()
        if m := re.search(rf'(\d{{1,2}})(?:\s*و\s*\d{{1,2}})?[ -]*({"|".join(MONTHS_AR)})[ -]*(\d{{4}})', text):
            return datetime(int(m[3]), MONTHS_AR.index(m[2]) + 1, int(m[1])).date()
        if m := re.search(r'\d{4}-\d{2}-\d{2}', title):
            return datetime.fromisoformat(m[0]).date()
    except ValueError:
        pass
    return posted


def feed_pdfs(i, since, fetcher=fetch):
    found = {}
    for _, stamp, title, _, article in parse_rss(i, fetcher(ISSUE_FEEDS[i], 2_000_000)):
        day = issue_date(title, article, datetime.fromisoformat(stamp).date())
        if day < since or day in found:
            continue
        text = html.unescape(fetcher(article, 3_000_000).decode('utf-8', 'replace'))
        link = re.search(r'[^"\'\s<>()=]*/uploads/[^"\'\s<>()]+?\.pdf', text)
        url = urljoin(article, link[0]) if link else ''
        if link and source_for(url) == i:
            found[day] = url
    return found


def wasat_pdf(since, fetcher=fetch):
    """Al Wasat shows one issue: its date is in the date picker and its file has an opaque name."""
    text = fetcher(PDF_INDEX[9], 8_000_000).decode('cp1256', 'replace')
    when = re.search(r'id="ctl00_ContentPlaceHolder1_txtDate" value="(\d{2}/\d{2}/\d{4})"', text)
    link = re.search(r'href="(Archive/[^"]+\.pdf)"', text)
    if not when or not link:
        raise ValueError('Empty or changed page format')
    day = datetime.strptime(when[1], '%d/%m/%Y').date()
    # The date keeps issues apart even if the publisher reuses a file name.
    url = f'{urljoin(PDF_INDEX[9], link[1])}?issue={day}'
    return {day: url} if day >= since and source_for(url) == 9 else {}


def pdf_links(i, since, fetcher=fetch):
    """{issue date: url} listed by the publisher, from `since` onwards."""
    if i == 9:
        return wasat_pdf(since, fetcher)
    if i in ISSUE_FEEDS:
        return feed_pdfs(i, since, fetcher)
    found = {}
    for n in range(1, 8):
        page = PDF_INDEX[i] + (f'?pgno={n}' if i == 0 and n > 1 else '')
        text = html.unescape(fetcher(page, 8_000_000).decode('utf-8', 'replace'))
        dates = []
        for link in re.findall(r'[^"\'\s<>()=]*/pdf/\d{4}/\d{2}/\d{2}/[^"\'\s<>()]+?\.pdf(?:\?ts=\d+)?', text):
            url = urljoin(page, link)
            y, m, d = map(int, re.search(r'/pdf/(\d{4})/(\d{2})/(\d{2})/', url).groups())
            day = datetime(y, m, d).date()
            dates.append(day)
            if source_for(url) == i and day >= since and (day not in found or '?ts=' in url):
                found[day] = url
        if i != 0 or not dates or min(dates) < since:
            break
        time.sleep(1)
    return found
