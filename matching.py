"""Keyword matching. Mirrors norm()/matches() in dist/app.js; tests compare the two."""
import re, unicodedata as ud

_MARKS = re.compile('[\u0640\u064b-\u065f\u0670]')
_FOLD = str.maketrans('أإآٱىئةؤ', 'اااايي' 'هو')


def norm(value):
    value = _MARKS.sub('', ud.normalize('NFKC', value).lower()).translate(_FOLD)
    return ''.join(c for c in value if ud.category(c)[0] in 'LN')


def variants(keyword):
    return [v.strip() for v in [keyword['v'], *re.split('[,،]', keyword.get('aliases', ''))] if v.strip()]


def matches(source, title, body, keyword, clean=None):
    """clean is norm(title + ' ' + body), passed in when already stored."""
    if not keyword.get('on') or not keyword['v'].strip():
        return False
    if int(keyword.get('source', -1)) >= 0 and source != int(keyword['source']):
        return False
    text = title + ' ' + body
    clean = norm(text) if clean is None else clean
    if any(norm(v) and norm(v) in clean for v in re.split('[,،]', keyword.get('exclude', ''))):
        return False
    if int(keyword.get('mode', 0)) == 1:
        return bool(re.search(r'(?<![^\W_])' + re.escape(keyword['v'].strip()) + r'(?![^\W_])', text, re.I))
    return any(norm(v) and norm(v) in clean for v in variants(keyword))
