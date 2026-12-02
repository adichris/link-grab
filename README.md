# LinkGrab

**Get the real download link from any page.**

Music blogs and download sites often show a big "DOWNLOAD" button that only opens an ad, while the real file sits in a plain link further down. LinkGrab reads the page for you. It lists every file the page links to, blocks the ad buttons, and puts the real file first with a one-tap download.

## Features

- **Finds files of every kind**: music, video, images, documents, apps and programmes (APK, EXE, DMG…) and archives. It looks in links, `<audio>`/`<video>`/`<source>` tags, lazy-loaded and `srcset` images, Open Graph tags, `?file=` query strings and JSON media players inside `<script>`.
- **Blocks fake download buttons** marked `rel="sponsored"`, ad-style classes, "AD" labels, or links to known ad and redirect networks.
- **Ranks the best match**: media first, then names that match the page title. Theme assets, tracking pixels and related-post thumbnails are dropped.
- **Checks each file**: HEAD requests fetch the real size and type.
- **One-tap download**: the file streams through the server as an attachment, so phones save it instead of opening a player. There's also an inline audio/video preview, copy-link and open-original.
- **Modern UI**: one search box with Paste, a scanning state, colour-coded file types, filter tabs, an image grid, dark mode, and a mobile-first layout.

## Security design

Fetching URLs that users type in is a classic SSRF risk, so:

- Only `http`/`https` on standard ports. URLs containing credentials are refused.
- Every hostname is resolved and **every IP must be public**: no loopback, private, link-local (cloud metadata), reserved or multicast addresses. The connection is **pinned to the checked IP** (with SNI and certificate checks still on the hostname), so DNS rebinding can't swap the address after the check. Redirects are followed by hand, at most 5, and each hop is checked again.
- Pages are capped at 3 MB with 10-second timeouts. Downloads are capped (default 500 MB); larger files redirect to the original host.
- The download endpoint is **not an open proxy**: it only serves URLs that a look-up returned, through signed tokens that expire after 1 hour.
- Look-ups and downloads are rate-limited per IP.

## Stack

Python 3.12+, Django 5.2, Alpine.js, plain CSS (no build step), WhiteNoise. The parser uses only the standard library (`html.parser`, `http.client`). No database is needed: results and rate limits live in the cache.

## Run locally

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
$env:DJANGO_DEBUG='1'
./.venv/Scripts/python.exe manage.py runserver
```

Open http://127.0.0.1:8000.

Tests (offline; network calls are mocked):

```powershell
$env:DJANGO_DEBUG='1'; ./.venv/Scripts/python.exe manage.py test
```

## Deploy

Works on any host that runs a Docker image or a Python web process (Render, Railway, Fly.io, a VPS).

```bash
docker build -t linkgrab .
docker run -p 8000:8000 -e DJANGO_SECRET_KEY=change-me -e DJANGO_ALLOWED_HOSTS=your.domain linkgrab
```

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | — (required) | Signs download tokens |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated hostnames |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | — | e.g. `https://your.domain` |
| `LINK_GRABBER_RATE` | `20` | Look-ups per IP per 10 minutes |
| `LINK_GRABBER_FILE_RATE` | `30` | Downloads per IP per 10 minutes |
| `LINK_GRABBER_MAX_MB` | `500` | Largest file relayed through the server |
| `LINK_GRABBER_TRUST_PROXY` | off | Set to `1` behind a reverse proxy to rate-limit by `X-Forwarded-For` |

With more than one worker process, set a shared cache (Redis or Memcached) so rate limits and cached results are shared.

## Limits

- Links that a page builds with JavaScript after it loads aren't seen. There's no headless browser.
- Streaming sites (YouTube, Spotify, Boomplay…) are listed as "open" links, not downloaded. LinkGrab doesn't get around DRM or site protections.

## Responsible use

Only download files you have the right to use. Support artists and creators.
