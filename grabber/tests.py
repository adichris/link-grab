from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from . import link_grabber as lg


PAGE = '''<html><head><title>Download MP3: Wilderness by Stonebwoy | Blog</title>
<meta property="og:image" content="https://blog.example/wp-content/uploads/2026/05/stone-2.jpg"></head><body>
<a class="hls-ad dl" rel="sponsored nofollow noopener" href="https://omg10.com/4/11616637">AD &#11015; DOWNLOAD MP3</a>
<img src="/wp-content/uploads/2026/05/album-150x150.webp" alt="related">
<img src="/wp-content/themes/x/logo.png"><img src="https://t.example/p.gif" width="1" height="1">
<a href="https://www.facebook.com/blog">Facebook</a>
<p><a href="https://blog.example/wp-content/uploads/2026/05/Stonebwoy-Wilderness.mp3">Wilderness | Blog</a></p>
<a href="/files/setup.exe">Installer</a><a href="/docs/guide.pdf?v=2">Guide</a>
<a href="/get.php?file=pack.zip">Pack</a><a href="/download/12">Download now</a>
<iframe src="https://www.youtube.com/embed/abc"></iframe>
<script>var player={"src":"https:\\/\\/cdn.example\\/media\\/clip.mp4"};</script>
</body></html>'''


class ParseTests(TestCase):
    def test_real_file_first_and_ads_flagged(self):
        title, links = lg.parse_page(PAGE, 'https://blog.example/listen/wilderness/')
        self.assertEqual(title, 'Download MP3: Wilderness by Stonebwoy | Blog')
        self.assertEqual(links[0].filename, 'Stonebwoy-Wilderness.mp3')
        self.assertEqual(links[0].category, 'music')
        by_url = {l.url: l for l in links}
        ad = by_url['https://omg10.com/4/11616637']
        self.assertTrue(ad.ad)
        self.assertEqual(links[-1], ad)
        cats = {l.filename: l.category for l in links}
        self.assertEqual(cats['setup.exe'], 'programme')
        self.assertEqual(cats['guide.pdf'], 'document')
        self.assertEqual(cats['pack.zip'], 'archive')
        self.assertEqual(cats['clip.mp4'], 'video')
        self.assertEqual(cats['stone-2.jpg'], 'image')
        self.assertEqual(cats['12'], 'page')
        self.assertTrue(by_url['https://www.youtube.com/embed/abc'].stream)
        names = set(cats)
        for noise in ('album-150x150.webp', 'logo.png', 'p.gif', 'blog'):
            self.assertNotIn(noise, names)


class SafetyTests(TestCase):
    def test_rejects_non_http_and_private_addresses(self):
        for bad in ('ftp://example.com/a', 'file:///etc/passwd', 'http://user:pw@example.com/'):
            with self.assertRaises(lg.GrabError):
                lg.clean_url(bad)
        for host in ('127.0.0.1', '10.0.0.5', '169.254.169.254', 'localhost', '[::1]'):
            with self.assertRaises(lg.GrabError):
                lg.open_url(f'http://{host}/')

    def test_tokens_are_signed(self):
        token = lg.signing.dumps('https://example.com/a.mp3', salt=lg.TOKEN_SALT, compress=True)
        self.assertEqual(lg.url_from_token(token), 'https://example.com/a.mp3')
        self.assertIsNone(lg.url_from_token(token + 'x'))


class FakeResponse:
    def __init__(self, body=b'', status=200, headers=None):
        self.body, self.status, self.headers_ = body, status, headers or {}
        self.headers = mock.Mock(get_content_charset=lambda: 'utf-8')

    def getheader(self, name, default=None):
        return self.headers_.get(name, default)

    def read(self, n=-1):
        chunk, self.body = (self.body, b'') if n < 0 else (self.body[:n], self.body[n:])
        return chunk


def fake_open(url, method='GET', extra_headers=None, timeout=10):
    if url.endswith('.mp3') or method == 'HEAD':
        return url, FakeResponse(b'ID3audio', headers={'Content-Type': 'audio/mpeg', 'Content-Length': '8'}), mock.Mock()
    return url, FakeResponse(PAGE.encode(), headers={'Content-Type': 'text/html; charset=utf-8'}), mock.Mock()



@mock.patch.object(lg, 'open_url', side_effect=fake_open)
class ViewTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_page_shows_best_download_and_hides_ads(self, _):
        self.assertContains(self.client.get('/'), 'from any page.')
        page = self.client.get('/', {'url': 'blog.example/listen/wilderness/'})
        self.assertContains(page, 'Best match')
        self.assertContains(page, 'Stonebwoy-Wilderness.mp3')
        self.assertContains(page, 'We blocked 1 ad or fake download button')
        best = page.context['result']['best']
        self.assertEqual(best['size'], 8)
        self.assertNotContains(page, 'href="https://omg10.com')

        file = self.client.get(f"/file/{best['token']}/")
        self.assertEqual(file.status_code, 200)
        self.assertEqual(b''.join(file.streaming_content), b'ID3audio')
        self.assertIn('attachment; filename="Stonebwoy-Wilderness.mp3"', file['Content-Disposition'])

    def test_bad_token_and_rate_limit(self, _):
        self.assertEqual(self.client.get('/file/forged/').status_code, 404)
        with self.settings(LINK_GRABBER_RATE=1):
            self.client.get('/', {'url': 'https://blog.example/a/'})
            self.assertContains(self.client.get('/', {'url': 'https://blog.example/b/'}), 'Too many look-ups')

    def test_unreachable_page_shows_error(self, open_url):
        open_url.side_effect = lg.GrabError('That website address could not be found.')
        self.assertContains(self.client.get('/', {'url': 'https://nope.invalid/'}), 'could not be found')


class CreditsTests(TestCase):
    def test_footer_credits_hide_email(self):
        page = self.client.get('/')
        self.assertContains(page, 'Designed &amp; built by <strong>Adi Chris</strong>')
        self.assertContains(page, 'https://github.com/adichris/link-grab')
        self.assertNotContains(page, 'About this project')
        self.assertNotContains(page, 'adichriz@gmail.com')
        import base64
        self.assertContains(page, base64.b64encode('adichriz@gmail.com'[::-1].encode()).decode())


class UnicodeUrlTests(TestCase):
    """Regression: a filename with an en dash crashed http.client ('ascii' codec can't encode '\u2013')."""

    def test_clean_url_percent_encodes_non_ascii(self):
        url = lg.clean_url('https://www.example.com/uploads/Adi Ruler x Ypee – Y3 Guy.mp3?t=é')
        self.assertEqual(url, 'https://www.example.com/uploads/Adi%20Ruler%20x%20Ypee%20%E2%80%93%20Y3%20Guy.mp3?t=%C3%A9')
        url.encode('ascii')
        # Already-encoded links are left alone, and international domains become punycode.
        self.assertEqual(lg.clean_url(url), url)
        self.assertEqual(lg.clean_url('http://bücher.example/a'), 'http://xn--bcher-kva.example/a')

    def test_parsed_links_are_ascii_and_readable(self):
        html = '<a href="/wp-content/uploads/Adi-Ruler-x-Ypee-–-Y3-Guy.mp3">Play</a>'
        _, links = lg.parse_page(html, 'https://blog.example/listen/x/')
        self.assertEqual(links[0].url, 'https://blog.example/wp-content/uploads/Adi-Ruler-x-Ypee-%E2%80%93-Y3-Guy.mp3')
        self.assertEqual(links[0].filename, 'Adi-Ruler-x-Ypee-–-Y3-Guy.mp3')

    @mock.patch.object(lg, 'open_url', side_effect=fake_open)
    def test_download_of_non_ascii_file_name(self, _):
        cache.clear()
        token = lg.signing.dumps(lg.clean_url('https://blog.example/Ypee – Y3.mp3'), salt=lg.TOKEN_SALT, compress=True)
        response = self.client.get(f'/file/{token}/')
        self.assertEqual(response.status_code, 200)
        self.assertIn("filename*=UTF-8''Ypee%20%E2%80%93%20Y3.mp3", response['Content-Disposition'])
