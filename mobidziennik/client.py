from urllib.parse import urljoin, urlsplit
from datetime import datetime, timezone

import httpx

from bs4 import BeautifulSoup
from .errors import MobiError
from .models import GradesResponse
from .parser import parse_grades


def request(client, origin, method, url, **kwargs):
    for _ in range(10):
        target = urlsplit(url)
        if (target.scheme, target.netloc) != (urlsplit(origin).scheme, urlsplit(origin).netloc):
            raise MobiError('Przekierowanie poza skonfigurowaną szkołę; przerwano.')
        response = client.request(method, url, **kwargs)
        if response.is_redirect:
            if response.status_code not in (301, 302, 303) or 'location' not in response.headers:
                raise MobiError('Nieobsługiwane przekierowanie.')
            url = urljoin(url, response.headers['location'])
            method, kwargs = 'GET', {}
            continue
        response.raise_for_status()
        return response
    raise MobiError('Zbyt wiele przekierowań.')


def login(client, origin, username, password):
    page = request(client, origin, 'GET', origin + '/')
    soup = BeautifulSoup(page.text, 'html.parser')
    field = soup.select_one('input[name=haslo][type=password]')
    form = field.find_parent('form') if field else None
    if form is None or not form.select_one('input[name=login]'):
        raise MobiError('Nie rozpoznano formularza logowania.')
    if form.get('method', 'get').lower() != 'post':
        raise MobiError('Nieoczekiwana metoda formularza logowania.')
    data = {n['name']: n.get('value', '') for n in form.select('input[type=hidden][name]')}
    data.update(login=username, haslo=password)
    request(client, origin, 'POST', urljoin(str(page.url), form.get('action', '')),
            data=data, headers={'Referer': str(page.url)})


def get_grades(origin: str, username: str, password: str) -> GradesResponse:
    """Fetch current grades; owns and closes its in-memory HTTP session."""
    parts = urlsplit(origin)
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or parts.path or parts.query or parts.fragment:
        raise MobiError('Adres szkoły musi być adresem HTTPS bez ścieżki.')
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        login(client, origin, username, password)
        response = request(client, origin, 'GET', origin + '/mobile/oceny')
        grades = parse_grades(response.text)
    return GradesResponse(source=origin, observed_at=datetime.now(timezone.utc), grades=grades)
