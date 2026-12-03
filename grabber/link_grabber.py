"""Download link grabber: fetch a public web page and list the files it links to.

Pages like music blogs often put a big "DOWNLOAD" button that is really an ad
redirect, while the real file is a plain link further down. This module finds
every file link (music, video, images, documents, programmes, archives), flags
ads and redirects, and ranks the real files first.

Server-side fetches are guarded against SSRF: only http(s), only public IP
addresses (checked again on every redirect), capped size and short timeouts.
Downloads through this site go only to URLs that a grab returned, via a signed
short-lived token, so the endpoint is not an open proxy.
"""
import http.client
import ipaddress
import re
import socket
import ssl
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from html import unescape
from html.parser import HTMLParser

from django.conf import settings
from django.core import signing
from django.core.cache import cache

USER_AGENT = 'Mozilla/5.0 (compatible; LinkGrab/1.0)'
PAGE_LIMIT = 3 * 1024 * 1024
TIMEOUT = 10
MAX_REDIRECTS = 5
TOKEN_SALT = 'grabber.link_grabber'
TOKEN_AGE = 60 * 60

CATEGORIES = {
    'music': ('Music', 'fa-music', {'mp3', 'm4a', 'aac', 'wav', 'flac', 'ogg', 'oga', 'opus', 'wma', 'amr', 'mid', 'midi'}),
    'video': ('Video', 'fa-film', {'mp4', 'mkv', 'webm', 'mov', 'avi', 'm4v', '3gp', 'flv', 'wmv', 'mpg', 'mpeg', 'ts', 'm3u8'}),
    'image': ('Images', 'fa-image', {'jpg', 'jpeg', 'png', 'gif', 'webp', 'avif', 'bmp', 'svg', 'tif', 'tiff', 'heic'}),
    'document': ('Documents', 'fa-file-lines', {'pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'odt', 'ods', 'odp',
                                               'rtf', 'txt', 'csv', 'epub', 'mobi'}),
    'programme': ('Programmes', 'fa-download', {'exe', 'msi', 'apk', 'xapk', 'apks', 'aab', 'dmg', 'pkg', 'deb', 'rpm',
                                               'appimage', 'jar', 'ipa', 'msix', 'appx', 'run'}),
    'archive': ('Archives', 'fa-file-zipper', {'zip', 'rar', '7z', 'tar', 'gz', 'tgz', 'bz2', 'xz', 'iso', 'img'}),
    'page': ('Possible download pages', 'fa-link', set()),
}
EXTENSIONS = {ext: key for key, (_, _, exts) in CATEGORIES.items() for ext in exts}
CONTENT_TYPES = (('audio/', 'music'), ('video/', 'video'), ('image/', 'image'), ('application/pdf', 'document'),
                 ('application/zip', 'archive'), ('application/x-rar', 'archive'), ('application/x-7z', 'archive'),
                 ('application/vnd.android.package-archive', 'programme'), ('application/x-msdownload', 'programme'),
                 ('application/x-msi', 'programme'), ('application/vnd.openxmlformats', 'document'),
                 ('application/msword', 'document'), ('application/octet-stream', 'file'))
# Ad/redirect networks commonly wrapped around "Download" buttons.
AD_HOSTS = ('omg10.com', 'doubleclick.net', 'googlesyndication.com', 'adsterra', 'propellerads', 'popads.net',
            'popcash.net', 'monetag', 'highperformanceformat', 'profitablecpmrate', 'effectivegatecpm', 'adcash',
            'exoclick', 'juicyads', 'clickadu', 'hilltopads', 'a-ads.com', 'adf.ly', 'shorte.st', 'ouo.io',
            'linkvertise', 'bc.vc', 'shrinkme', 'onclickads', 'revenuehits', 'trafficjunky', 'taboola', 'outbrain',
            'mgid.com', 'galaksion', 'pushground', 'richpush', 'adskeeper', 'tsyndicate', 'mobiletrafficexchange')
AD_CLASS = re.compile(r'(^|[\s_-])(ads?|advert\w*|sponsor\w*|promo)([\s_-]|$)', re.I)
DOWNLOAD_WORDS = re.compile(r'\b(download|dl|get file|mirror|direct link)\b', re.I)
NOISE_PATH = re.compile(r'/(wp-content/(themes|plugins)|wp-includes|emoji|gravatar|avatar|favicon|sprite|pixel|'
                        r'tracking|spacer|blank)\b|/(logo|icon)[^/]*\.(png|svg|ico)$', re.I)
URL_IN_TEXT = re.compile(r'''https?:\\?/\\?/(?:\\/|[^\s"'<>()\\])+?\.(?:%s)(?:\?[^\s"'<>()\\]*)?(?=[\s"'<>()\\]|$)'''
                         % '|'.join(sorted(EXTENSIONS, key=len, reverse=True)), re.I)
STREAM_HOSTS = ('youtube.com', 'youtu.be', 'vimeo.com', 'soundcloud.com', 'audiomack.com', 'boomplay.com',
                'spotify.com', 'tiktok.com', 'facebook.com', 'instagram.com', 'dailymotion.com', 'mixcloud.com')


class GrabError(Exception):
    """A user-facing reason the page could not be read."""


# ---------------------------------------------------------------- safe fetching

def _public_address(host):
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise GrabError('That website address could not be found.')
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split('%')[0])
        if not ip.is_global or ip.is_multicast:
            raise GrabError('That address points to a private network and cannot be fetched.')
    return infos[0][4][0]


# Characters that may stay as they are in a URL path / query; everything else (spaces, "–", "é"…) is
# percent-encoded. "%" is kept so links that are already encoded are not encoded twice.
PATH_SAFE = "/%:@!$&'()*+,;=-._~"
QUERY_SAFE = PATH_SAFE + '?'


def clean_url(raw):
    """Validate a user or page URL and return it in plain ASCII, ready to send over HTTP."""
    raw = (raw or '').strip()
    if raw and '://' not in raw:
        raw = 'https://' + raw
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme.lower() not in ('http', 'https') or not parts.hostname:
        raise GrabError('Enter a web address starting with http:// or https://.')
    if parts.username or parts.password:
        raise GrabError('Addresses with a username or password are not supported.')
    try:
        port = parts.port
    except ValueError:
        raise GrabError('That web address has an invalid port.')
    if port not in (None, 80, 443, 8080, 8443):
        raise GrabError('Only standard web ports are supported.')
    try:  # international domain names, e.g. bücher.de -> xn--bcher-kva.de
        host = parts.hostname.encode('idna').decode('ascii').lower()
    except UnicodeError:
        raise GrabError('That website address is not valid.')
    netloc = f'[{host}]' if ':' in host else host
    if port:
        netloc += f':{port}'
    path = urllib.parse.quote(parts.path or '/', safe=PATH_SAFE)
    query = urllib.parse.quote(parts.query, safe=QUERY_SAFE)
    return urllib.parse.urlunsplit((parts.scheme.lower(), netloc, path, query, ''))


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connects to a pre-checked IP while keeping SNI and certificate checks on the hostname."""

    def __init__(self, host, ip, **kw):
        super().__init__(host, context=ssl.create_default_context(), **kw)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, ip, **kw):
        super().__init__(host, **kw)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


def open_url(url, method='GET', extra_headers=None, timeout=TIMEOUT):
    """Open a public http(s) URL, following redirects safely. Returns (final_url, response, connection)."""
    for _ in range(MAX_REDIRECTS + 1):
        url = clean_url(url)
        parts = urllib.parse.urlsplit(url)
        ip = _public_address(parts.hostname)
        cls = _PinnedHTTPSConnection if parts.scheme == 'https' else _PinnedHTTPConnection
        conn = cls(parts.hostname, ip, port=parts.port, timeout=timeout)
        path = parts.path + ('?' + parts.query if parts.query else '')
        headers = {'User-Agent': USER_AGENT, 'Accept': '*/*', 'Accept-Language': 'en', **(extra_headers or {})}
        try:
            conn.request(method, path, headers=headers)
            resp = conn.getresponse()
        except (OSError, http.client.HTTPException) as exc:
            conn.close()
            raise GrabError('The website did not respond. Check the address and try again.') from exc
        if resp.status in (301, 302, 303, 307, 308) and resp.getheader('Location'):
            location = urllib.parse.urljoin(url, resp.getheader('Location'))
            conn.close()
            url = location
            continue
        return url, resp, conn
    raise GrabError('The page redirected too many times.')


def _category_for_type(content_type):
    content_type = (content_type or '').lower()
    for prefix, key in CONTENT_TYPES:
        if content_type.startswith(prefix):
            return key
    return None


# ---------------------------------------------------------------- parsing

@dataclass
class Link:
    url: str
    category: str
    filename: str
    ext: str
    label: str = ''
    source: str = ''
    host: str = ''
    ad: bool = False
    stream: bool = False
    featured: bool = False
    size: int | None = None
    content_type: str = ''
    score: int = 0
    token: str = ''
    reasons: list = field(default_factory=list)


class _Collector(HTMLParser):
    """Collects candidate URLs with the attributes needed to classify them."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.base = None
        self.title = ''
        self.meta = {}
        self.scripts = []
        self._in_title = False
        self._in_script = False
        self._anchor = None

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or '') for k, v in attrs}
        add = self.items.append
        if tag == 'script':
            self._in_script = True
        elif tag == 'base' and a.get('href') and not self.base:
            self.base = a['href']
        elif tag == 'title':
            self._in_title = True
        elif tag == 'meta':
            key = (a.get('property') or a.get('name') or '').lower()
            if key and a.get('content'):
                self.meta.setdefault(key, a['content'])
                if key in ('og:image', 'twitter:image', 'og:video', 'og:video:url', 'og:audio', 'og:audio:url',
                           'twitter:player:stream'):
                    add({'url': a['content'], 'source': key, 'featured': True})
        elif tag == 'a':
            self._anchor = {'url': a.get('href', ''), 'source': 'a', 'rel': a.get('rel', ''),
                            'cls': a.get('class', '') + ' ' + a.get('id', ''), 'download': 'download' in a,
                            'label': a.get('title') or a.get('aria-label') or '', 'text': []}
            for k in ('data-href', 'data-url', 'data-download', 'data-file', 'data-src'):
                if a.get(k):
                    add({'url': a[k], 'source': 'a', 'label': a.get('title', '')})
        elif tag in ('img', 'source', 'video', 'audio', 'embed', 'iframe', 'track', 'input', 'object', 'link'):
            label = a.get('alt') or a.get('title') or ''
            if tag == 'link' and not re.search(r'image_src|preload|enclosure|alternate', a.get('rel', ''), re.I):
                return
            for k in ('src', 'data-src', 'data-lazy-src', 'data-original', 'poster', 'data', 'href'):
                if a.get(k):
                    add({'url': a[k], 'source': tag if k != 'poster' else 'poster', 'label': label,
                         'tiny': a.get('width') in ('1', '0') or a.get('height') in ('1', '0'),
                         'mime': a.get('type', '')})
            for k in ('srcset', 'data-srcset'):
                if a.get(k):
                    best = max((c.strip().split() for c in a[k].split(',') if c.strip()),
                               key=lambda c: _srcset_weight(c[1] if len(c) > 1 else '1x'), default=None)
                    if best:
                        add({'url': best[0], 'source': tag, 'label': label})

    def handle_data(self, data):
        if self._in_script:
            self.scripts.append(data)
            return
        if self._in_title:
            self.title += data
        if self._anchor is not None:
            self._anchor['text'].append(data)

    def handle_endtag(self, tag):
        if tag == 'script':
            self._in_script = False
        elif tag == 'title':
            self._in_title = False
        elif tag == 'a' and self._anchor is not None:
            anchor, self._anchor = self._anchor, None
            text = ' '.join(' '.join(anchor.pop('text')).split())
            anchor['label'] = (anchor['label'] or text)[:160]
            anchor['text'] = text
            self.items.append(anchor)


def _srcset_weight(descriptor):
    try:
        return float(descriptor[:-1])
    except ValueError:
        return 0


def _host_matches(host, needles):
    return any(n in host for n in needles)


def _extension(path):
    name = urllib.parse.unquote(path.rstrip('/').rsplit('/', 1)[-1])
    return name, (name.rsplit('.', 1)[-1].lower() if '.' in name else '')


def parse_page(html, page_url):
    """Return (title, [Link]) for every file-like link on the page, best first."""
    collector = _Collector()
    try:
        collector.feed(html)
        collector.close()
    except Exception:  # malformed markup still yields what was parsed
        pass
    base = urllib.parse.urljoin(page_url, collector.base) if collector.base else page_url
    page_host = urllib.parse.urlsplit(page_url).hostname or ''
    title = ' '.join(unescape(collector.meta.get('og:title') or collector.title).split())
    raw = list(collector.items)
    for match in URL_IN_TEXT.finditer('\n'.join(collector.scripts)):  # files referenced by JS/JSON players
        raw.append({'url': match.group(0).replace('\\/', '/'), 'source': 'script'})

    found = {}
    for item in raw:
        link = _classify(item, base, page_host)
        if not link:
            continue
        key = link.url.split('#')[0]
        prior = found.get(key)
        if prior:
            prior.featured = prior.featured or link.featured
            prior.ad = prior.ad and link.ad
            if not prior.label and link.label:
                prior.label = link.label
            continue
        found[key] = link
    links = list(found.values())
    _score(links, title)
    links.sort(key=lambda l: (-l.score, l.category, l.filename.lower()))
    return title, links


def _classify(item, base, page_host):
    url = unescape((item.get('url') or '').strip())
    if not url or url.startswith(('#', 'javascript:', 'mailto:', 'tel:', 'data:', 'blob:', 'about:', 'whatsapp:')):
        return None
    url = urllib.parse.urljoin(base, url)
    if urllib.parse.urlsplit(url).scheme.lower() not in ('http', 'https'):
        return None
    try:
        url = clean_url(url)  # ASCII-safe, so "Song – Artist.mp3" works for preview, copy and download
    except GrabError:
        return None
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname.lower()
    filename, ext = _extension(parts.path)
    if ext not in EXTENSIONS:  # e.g. ?file=song.mp3 or download.php?f=x.zip
        for value in urllib.parse.parse_qs(parts.query).values():
            qname, qext = _extension(urllib.parse.urlsplit(value[0]).path)
            if qext in EXTENSIONS:
                filename, ext = qname, qext
                break
    category = EXTENSIONS.get(ext) or _category_for_type(item.get('mime'))
    rel = item.get('rel', '').lower()
    cls = item.get('cls', '')
    text = item.get('text', '')
    ad = ('sponsored' in rel or bool(AD_CLASS.search(cls)) or _host_matches(host, AD_HOSTS)
          or bool(re.match(r'^\s*ad\b', text, re.I)))
    stream = _host_matches(host, STREAM_HOSTS) and item.get('source') in ('iframe', 'embed', 'link', 'og:video',
                                                                          'og:video:url')
    if stream and not category:
        category = 'video'
    if not category:
        # Links that say "download" but have no file extension may lead to the file (or an ad).
        if item.get('source') == 'a' and (item.get('download') or DOWNLOAD_WORDS.search(text + ' ' + parts.path)):
            category = 'page'
        else:
            return None
    if category == 'image' and (item.get('tiny') or NOISE_PATH.search(parts.path) or ext == 'ico'
                                or _small_thumbnail(filename)):
        return None
    reasons = []
    if ad:
        reasons.append('Ad or sponsored redirect')
    if stream:
        reasons.append('Streaming page — play it on the site; it is not a direct file')
    if host != page_host and not host.endswith('.' + page_host.removeprefix('www.')):
        reasons.append(f'Hosted on {host}')
    return Link(url=url, category=category, filename=filename or host, ext=ext, label=item.get('label', ''),
                source=item.get('source', ''), host=host, ad=ad, stream=stream,
                featured=bool(item.get('featured')), reasons=reasons)


def _small_thumbnail(filename):
    """WordPress-style resized copies such as photo-150x150.jpg are related-post thumbnails, not content."""
    match = re.search(r'-(\d{2,4})x(\d{2,4})\.[a-z0-9]+$', filename, re.I)
    return bool(match) and int(match.group(1)) <= 300 and int(match.group(2)) <= 300


def _score(links, title):
    words = {w for w in re.findall(r'[a-z0-9]{3,}', title.lower())} - {'download', 'mp3', 'the', 'and', 'by', 'com'}
    weight = {'music': 60, 'video': 55, 'programme': 55, 'archive': 50, 'document': 45, 'image': 20, 'page': 5}
    for link in links:
        s = weight.get(link.category, 10)
        name = (link.filename + ' ' + link.label).lower()
        s += 6 * sum(1 for w in words if w in name)
        if link.featured:
            s += 8
        if link.source in ('audio', 'video', 'source'):
            s += 10
        if link.ad:
            s -= 200
        if link.stream:
            s -= 30
        link.score = s


# ---------------------------------------------------------------- public API

def _probe(link):
    """HEAD a file to learn its size and real type. Failures are ignored."""
    try:
        _, resp, conn = open_url(link.url, method='HEAD', timeout=5)
        try:
            if resp.status < 400:
                length = resp.getheader('Content-Length')
                link.size = int(length) if length and length.isdigit() else None
                link.content_type = (resp.getheader('Content-Type') or '').split(';')[0].strip()
        finally:
            conn.close()
    except (GrabError, ValueError):
        pass


def grab(url):
    """Fetch a page and return a dict with its title and grouped download links."""
    url = clean_url(url)
    key = 'linkgrab:' + signing.base64_hmac(TOKEN_SALT, url, settings.SECRET_KEY)
    cached = cache.get(key)
    if cached:
        return cached
    final, resp, conn = open_url(url)
    try:
        if resp.status >= 400:
            raise GrabError(f'The website answered with an error ({resp.status}).')
        content_type = (resp.getheader('Content-Type') or '').lower()
        if 'html' not in content_type and 'xml' not in content_type and content_type:
            # The address is itself a file: offer it directly.
            name, ext = _extension(urllib.parse.urlsplit(final).path)
            length = resp.getheader('Content-Length')
            link = Link(url=final, category=EXTENSIONS.get(ext) or _category_for_type(content_type) or 'document',
                        filename=name or final, ext=ext, host=urllib.parse.urlsplit(final).hostname or '',
                        size=int(length) if length and length.isdigit() else None,
                        content_type=content_type.split(';')[0], featured=True, score=100)
            title, links = name, [link]
        else:
            body = resp.read(PAGE_LIMIT + 1)
            charset = resp.headers.get_content_charset() or 'utf-8'
            title, links = parse_page(body[:PAGE_LIMIT].decode(charset, errors='replace'), final)
    finally:
        conn.close()

    to_probe = [l for l in links if not l.ad and not l.stream and l.size is None
                and l.category in ('music', 'video', 'programme', 'archive', 'document')][:8]
    if to_probe:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(_probe, to_probe))
    for link in links:
        if link.category == 'page' and link.content_type:
            better = _category_for_type(link.content_type)
            if better and better != 'file':
                link.category = better
        if not link.stream:
            link.token = signing.dumps(link.url, salt=TOKEN_SALT, compress=True)

    real = [l for l in links if not l.ad]
    groups = []
    for key_, (label, icon, _) in CATEGORIES.items():
        items = [asdict(l) for l in real if l.category == key_]
        if items:
            groups.append({'key': key_, 'label': label, 'icon': icon, 'items': items})
    best = next((l for l in real if not l.stream and l.category not in ('image', 'page')), None)
    result = {'url': final, 'title': title or urllib.parse.urlsplit(final).hostname, 'groups': groups,
              'best': asdict(best) if best else None, 'ads': [asdict(l) for l in links if l.ad],
              'count': len(real)}
    cache.set(key, result, 600)
    return result


def url_from_token(token):
    try:
        return signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_AGE)
    except signing.BadSignature:
        return None


def human_size(value):
    if not value:
        return ''
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024 or unit == 'GB':
            return f'{value:.0f} {unit}' if unit == 'B' else f'{value:.1f} {unit}'
        value /= 1024
