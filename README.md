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

Works on any host that runs a Python web process (alwaysdata, PythonAnywhere, a VPS) or a Docker image (Render, Railway, Fly.io).

### With the scripts (SSH hosts such as alwaysdata or a VPS)

First time, on the server:

```bash
git clone https://github.com/adichris/link-grab.git && cd link-grab
./scripts/setup.sh linkgrab.example.com
```

`setup.sh` creates `.venv`, installs packages, and writes a private `.env` with a new secret key, `DJANGO_DEBUG=0`, allowed hosts, CSRF origin and `SITE_URL`. Then it collects static files. It never overwrites values already in `.env`. Then point the site at the app:

- **alwaysdata**: Web › Sites › Add a site › type *Python WSGI*, application path `/home/<account>/link-grab/linkgrab/wsgi.py`, working directory `/home/<account>/link-grab`, virtualenv `/home/<account>/link-grab/.venv`.
- **Other hosts**: `.venv/bin/gunicorn linkgrab.wsgi --bind 0.0.0.0:8000`.

Every update after that:

```bash
./scripts/deploy.sh               # pull, install if requirements changed, check, test, collect static, restart, smoke-test
./scripts/deploy.sh --no-pull     # deploy what's already checked out
./scripts/deploy.sh --skip-tests  # faster, riskier
```

`deploy.sh` stops before restarting if `DJANGO_SECRET_KEY` is missing, DEBUG is on, the deploy checks fail or a test fails. For an automatic restart, add `ALWAYSDATA_API_KEY`, `ALWAYSDATA_ACCOUNT` and `ALWAYSDATA_SITE_ID` to `.env`. Otherwise it reminds you to restart from the panel. If `SITE_URL` is set, it then checks that the live home page and stylesheet both return 200. All settings are listed in [`.env.example`](.env.example).

### With Docker

```bash
docker build -t linkgrab .
docker run -p 8000:8000 -e DJANGO_SECRET_KEY=change-me -e DJANGO_ALLOWED_HOSTS=your.domain linkgrab
```

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | — (required) | Signs download tokens |
| `DJANGO_DEBUG` | off | Set to `1` only for local development |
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

Only download files you have the right to use. Support artists and creators. To report a problem or ask for a site to be excluded, use **Report a problem** in the app's footer or [open an issue](https://github.com/adichris/link-grab/issues).

## Author

**Adi Chris** · [GitHub @adichris](https://github.com/adichris) · adichriz@gmail.com

The credits in the footer and About section come from settings, so you can change them without editing templates: `DEVELOPER_NAME`, `DEVELOPER_EMAIL`, `DEVELOPER_GITHUB`, `DEVELOPER_LINKEDIN`, `DEVELOPER_WEBSITE` and `PROJECT_REPO`. On the page, the email is stored reversed and base64-encoded. It is decoded only when someone clicks **Contact**, so simple scrapers can't harvest it.
