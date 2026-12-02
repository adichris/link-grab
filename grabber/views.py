"""Paste a page address, get its real download links, and download them in one tap."""
import re
import urllib.parse

from django.conf import settings
from django.core.cache import cache
from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from . import link_grabber as lg


GRABS_PER_WINDOW = 20
WINDOW = 10 * 60


def _client(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded and getattr(settings, 'LINK_GRABBER_TRUST_PROXY', False):
        return forwarded.split(',')[-1].strip()  # the address our own proxy saw
    return request.META.get('REMOTE_ADDR', 'unknown')


def _allowed(request, bucket, limit):
    key = f'linkgrab-rate:{bucket}:{_client(request)}'
    count = cache.get(key, 0)
    if count >= limit:
        return False
    cache.set(key, count + 1, WINDOW)
    return True


def _decorate(item):
    item['size_label'] = lg.human_size(item.get('size'))
    return item


@require_GET
def index(request):
    url = request.GET.get('url', '').strip()
    result, error = None, ''
    if url:
        if not _allowed(request, 'grab', getattr(settings, 'LINK_GRABBER_RATE', GRABS_PER_WINDOW)):
            error = 'Too many look-ups. Wait a few minutes and try again.'
        else:
            try:
                result = lg.grab(url)
            except lg.GrabError as exc:
                error = str(exc)
        if result:
            for group in result['groups']:
                for item in group['items']:
                    _decorate(item)
            if result['best']:
                _decorate(result['best'])
    return render(request, 'grabber/index.html', {'url': url, 'result': result, 'error': error})


@require_GET
def download_file(request, token):
    """Stream a file that a grab returned, as an attachment, so one tap saves it."""
    target = lg.url_from_token(token)
    if not target:
        raise Http404('This download link has expired. Look the page up again.')
    if not _allowed(request, 'file', getattr(settings, 'LINK_GRABBER_FILE_RATE', 30)):
        return HttpResponse('Too many downloads. Wait a few minutes and try again.', status=429,
                            content_type='text/plain')
    try:
        final, resp, conn = lg.open_url(target)
    except lg.GrabError as exc:
        return HttpResponse(str(exc), status=502, content_type='text/plain')
    if resp.status >= 400:
        conn.close()
        return HttpResponse(f'The file host answered with an error ({resp.status}).', status=502,
                            content_type='text/plain')
    content_type = (resp.getheader('Content-Type') or 'application/octet-stream').split(';')[0].strip()
    if 'html' in content_type:
        # Not a file after all (a landing page or ad); send the visitor there instead.
        conn.close()
        response = HttpResponse(status=302)
        response['Location'] = final
        return response
    limit = getattr(settings, 'LINK_GRABBER_MAX_MB', 500) * 1024 * 1024
    length = resp.getheader('Content-Length')
    if length and length.isdigit() and int(length) > limit:
        conn.close()
        response = HttpResponse(status=302)
        response['Location'] = final  # too big to relay: download straight from the host
        return response

    def stream():
        sent = 0
        try:
            while sent < limit:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                sent += len(chunk)
                yield chunk
        finally:
            conn.close()

    name = lg._extension(urllib.parse.urlsplit(final).path)[0] or 'download'
    name = re.sub(r'[\r\n"\\]', '', name)[:150]
    response = StreamingHttpResponse(stream(), content_type=content_type)
    response['Content-Disposition'] = (f'attachment; filename="{name.encode("ascii", "ignore").decode() or "download"}"; '
                                       f"filename*=UTF-8''{urllib.parse.quote(name)}")
    if length and length.isdigit():
        response['Content-Length'] = length
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'no-store'
    return response
