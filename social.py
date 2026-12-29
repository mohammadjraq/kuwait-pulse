"""Keyword search on social platforms through their official APIs: YouTube, X and Instagram.

A platform is searched only when its keys are set. Posts are stored like any other page,
so they reach the feed only when the text they carry matches a keyword.
"""
import html, json, logging, os, re
from datetime import datetime, timedelta, timezone
import httpx
from matching import norm, variants
from sources import OTHER, local
from store import db, now, save_page, get_keywords, TZ

YOUTUBE = 'https://www.googleapis.com/youtube/v3/'
X_SEARCH = 'https://api.x.com/2/tweets/search/recent'
INSTAGRAM = 'https://graph.facebook.com/'
# name: (key variable, default seconds between searches per keyword, default requests per Kuwait day, lookback days)
# YouTube's free quota covers about 100 searches a day. X bills per post read, and only reaches back 7 days.
PLATFORMS = {'youtube': ('YOUTUBE_API_KEY', 7200, 90, 30), 'x': ('X_BEARER_TOKEN', 21600, 30, 7),
             # Instagram only searches hashtags, over the last 24 hours, up to 30 different ones a week.
             'instagram': ('INSTAGRAM_ACCESS_TOKEN', 21600, 100, 1)}
# Settings a platform needs besides its key.
ALSO = {'instagram': ('INSTAGRAM_USER_ID',)}


def setting(name, default, minimum=0):
    return max(minimum, int(os.getenv(name, default)))


def interval(platform):
    return setting(f'{platform.upper()}_INTERVAL_SECONDS', PLATFORMS[platform][1], 900)


def configured(platform):
    return all(os.getenv(name) for name in (PLATFORMS[platform][0], *ALSO.get(platform, ())))


def phrases(keyword):
    return [p for p in (' '.join(v.replace('"', ' ').split()) for v in variants(keyword)) if p]


def get(client, url, **kwargs):
    response = client.get(url, **kwargs)
    if response.status_code != 200:
        raise RuntimeError(f'HTTP {response.status_code}')  # never log the response or headers
    return response.json()


def stamp(value):
    return local(datetime.fromisoformat(value.replace('Z', '+00:00')))


def youtube(client, keyword, since, newest):
    """(rows, newest). The search result cuts descriptions short, so full ones are fetched for matching."""
    headers = {'X-Goog-Api-Key': os.environ['YOUTUBE_API_KEY']}
    found = get(client, YOUTUBE + 'search', headers=headers, params=dict(
        part='id', type='video', order='date', maxResults=25, q='|'.join(f'"{p}"' for p in phrases(keyword)),
        publishedAfter=since.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')))
    ids = [i['id']['videoId'] for i in found.get('items', [])]
    if not ids:
        return [], None
    videos = get(client, YOUTUBE + 'videos', headers=headers, params=dict(part='snippet', id=','.join(ids)))
    rows = []
    for video in videos.get('items', []):
        s = video['snippet']
        description = s.get('description', '')
        channel = s.get('channelTitle', '')
        rows.append((stamp(s['publishedAt']), html.unescape(s['title']), f'{channel} · {description}'[:600],
                     f"https://www.youtube.com/watch?v={video['id']}", description[:40_000]))
    return rows, None


def x(client, keyword, since, newest):
    """(rows, newest post id). since_id avoids paying to read the same posts again."""
    query = '(' + ' OR '.join(f'"{p}"' for p in phrases(keyword)) + ') -is:retweet'
    params = {'query': query[:512], 'max_results': 25, 'tweet.fields': 'created_at',
              'expansions': 'author_id', 'user.fields': 'username'}
    # An id older than the 7-day window is rejected, so only recent searches pass it on.
    if newest:
        params['since_id'] = newest
    else:
        params['start_time'] = since.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    data = get(client, X_SEARCH, params=params, headers={'Authorization': 'Bearer ' + os.environ['X_BEARER_TOKEN']})
    users = {u['id']: u['username'] for u in data.get('includes', {}).get('users', [])}
    rows = []
    for post in data.get('data', []):
        user = users.get(post.get('author_id'))
        text = html.unescape(post['text'])
        rows.append((stamp(post['created_at']), f"@{user or 'unknown'}: {' '.join(text.split())}"[:200], text[:600],
                     f"https://x.com/{user or 'i'}/status/{post['id']}", text))
    return rows, data.get('meta', {}).get('newest_id')


def hashtags(keyword):
    """Arabic tags join words with an underscore, English ones run them together."""
    tags = (('_' if re.search('[\u0600-\u06ff]', p) else '').join(re.findall(r'\w+', p)) for p in phrases(keyword))
    return list(dict.fromkeys(t for t in tags if t))


def instagram(client, keyword, since, newest):
    """(rows, None). Public posts carrying the keyword as a hashtag; Instagram has no free-text search."""
    headers = {'Authorization': 'Bearer ' + os.environ['INSTAGRAM_ACCESS_TOKEN']}
    user = os.environ['INSTAGRAM_USER_ID']
    rows, errors, tags = [], [], hashtags(keyword)
    for tag in tags:
        try:
            found = get(client, INSTAGRAM + 'ig_hashtag_search', headers=headers, params=dict(user_id=user, q=tag))
            for hit in found.get('data', [])[:1]:
                media = get(client, f"{INSTAGRAM}{hit['id']}/recent_media", headers=headers,
                            params=dict(user_id=user, fields='id,caption,permalink,timestamp', limit=50))
                for post in media.get('data', []):
                    text = post.get('caption', '')
                    if text and post.get('permalink') and post.get('timestamp'):
                        rows.append((stamp(post['timestamp']), ' '.join(text.split())[:200], text[:600],
                                     post['permalink'], text))
        except RuntimeError as exc:
            errors.append(exc)  # one refused hashtag must not hide the others
    if errors and len(errors) == len(tags):
        raise errors[0]
    return rows, None


SEARCH = {'youtube': youtube, 'x': x, 'instagram': instagram}


def reserve(platform, term):
    """Returns (call id, previous success) or None when not due. Counted before sending."""
    current = datetime.now(TZ)
    _, _, limit, _ = PLATFORMS[platform]
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        last = c.execute('SELECT at FROM social_calls WHERE platform=? AND term=? ORDER BY id DESC LIMIT 1',
                         (platform, term)).fetchone()
        if last and datetime.fromisoformat(last[0]) > current - timedelta(seconds=interval(platform)):
            return None
        used = c.execute('SELECT count(*) FROM social_calls WHERE platform=? AND at>=?',
                         (platform, current.date().isoformat())).fetchone()[0]
        if used >= setting(f'{platform.upper()}_DAILY_LIMIT', limit):
            return None
        previous = c.execute("SELECT at, newest FROM social_calls WHERE platform=? AND term=? AND status='ok' "
                             'ORDER BY id DESC LIMIT 1', (platform, term)).fetchone()
        call = c.execute('INSERT INTO social_calls(platform,term,at,status) VALUES(?,?,?,?)',
                         (platform, term, now(), 'started')).lastrowid
    return call, previous


def search(platform, keyword, client):
    term = norm(keyword['v'])
    reserved = reserve(platform, term)
    if not reserved:
        return
    call, previous = reserved
    current = datetime.now(TZ)
    since = current - timedelta(days=PLATFORMS[platform][3]) + timedelta(minutes=5)
    newest = None
    if previous:
        # Overlap by a day: platforms index some posts late.
        since = max(since, datetime.fromisoformat(previous[0]) - timedelta(days=1))
        if datetime.fromisoformat(previous[0]) > current - timedelta(days=6):
            newest = previous[1]
    try:
        rows, latest = SEARCH[platform](client, keyword, since, newest)
        with db() as c:
            for published, title, summary, url, body in rows:
                save_page(c, OTHER, published, title, summary, url, platform, body)
            c.execute("UPDATE social_calls SET status='ok', items=?, newest=? WHERE id=?",
                      (len(rows), latest or newest, call))
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        logging.warning('%s search: %s', platform, reason)
        with db() as c:
            c.execute('UPDATE social_calls SET status=? WHERE id=?', ('failed ' + reason, call))


def poll(client=None):
    """Search every enabled keyword on every connected platform that is due."""
    connected = [p for p in PLATFORMS if configured(p)]
    if not connected:
        return
    with db() as c:
        _, keys = get_keywords(c)
    owned = client is None
    client = client or httpx.Client(timeout=30)
    try:
        for platform in connected:
            for k in keys:
                if k['on'] and len(norm(k['v'])) >= 3 and int(k.get('source', -1)) in (-1, OTHER):
                    search(platform, k, client)
    finally:
        if owned:
            client.close()


def status(c):
    """What the feed shows for each platform."""
    out = {}
    for platform in PLATFORMS:
        last = c.execute('SELECT status, at FROM social_calls WHERE platform=? ORDER BY id DESC LIMIT 1',
                         (platform,)).fetchone()
        if not configured(platform):
            out[platform] = dict(state='no key')
        elif not last or last[0] == 'started':
            out[platform] = dict(state='waiting')
        else:
            out[platform] = dict(state='ok' if last[0] == 'ok' else 'failed', detail=last[0], checked=last[1])
    return out
