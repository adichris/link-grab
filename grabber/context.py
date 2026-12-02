"""Developer credits shown on every page."""
import base64

from django.conf import settings


def _hide(value):
    """Reverse and base64-encode an email so simple scrapers can't read it from the HTML."""
    return base64.b64encode(value[::-1].encode()).decode() if value else ''


def developer(request):
    github = settings.DEVELOPER_GITHUB.rstrip('/')
    return {'developer': {
        'name': settings.DEVELOPER_NAME,
        'github': github,
        'github_user': github.rsplit('/', 1)[-1] if github else '',
        'repo': settings.PROJECT_REPO,
        'linkedin': settings.DEVELOPER_LINKEDIN,
        'website': settings.DEVELOPER_WEBSITE,
        'email_hidden': _hide(settings.DEVELOPER_EMAIL),
    }}
