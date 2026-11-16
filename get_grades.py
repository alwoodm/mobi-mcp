"""Read-only grades PoC. Credentials stay in memory; supports readable text and JSON output."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup


class MobiError(Exception):
    pass


def text(node):
    return node.get_text(' ', strip=True, types=None) if node else ''


def parse_grades(html):
    soup = BeautifulSoup(html, 'html.parser')
    # Template content is inert to CSS selection; expose it for offline parsing.
    for template in soup.find_all('template'):
        template.name = 'section'
        template['data-grade-template'] = 'true'
    if soup.select_one('input[type=password]'):
        raise MobiError('Brak zalogowanej sesji lub wymagany dodatkowy krok logowania.')
    subjects = soup.select('tr.subject')
    if not subjects:
        raise MobiError('Nie rozpoznano widoku ocen; nie można potwierdzić pustej listy.')
    grades = {}
    for subject in subjects:
        name = text(subject.find('td'))
        for mark in subject.select('.page-marks-prt-subj-mrk[data-id]'):
            row = mark.find_parent('tr')
            marks = row.select('.page-marks-prt-subj-mrk[data-id]')
            detail = row.find_next_sibling('tr')
            if detail is None or 'rowRolling' not in detail.get('class', []):
                raise MobiError('Brak szczegółów oceny; struktura strony mogła się zmienić.')
            groups = []
            for p in detail.select('p'):
                value = text(p)
                if value.startswith(('Ocena:', 'Ocena anulowana:', 'Opis oceny:')):
                    groups.append([])
                if groups:
                    groups[-1].append(value)
            if len(groups) != len(marks):
                raise MobiError('Nie można jednoznacznie powiązać ocen ze szczegółami.')
            template = mark.find_parent('section', attrs={'data-grade-template': 'true'})
            heading = text(template.select_one('.panel-head-title')) if template else ''
            display = BeautifulSoup(str(mark), 'html.parser')
            for sup in display.select('sup'):
                sup.decompose()
            category = mark.find_parent(class_='acc-elm')
            description_cell = row.find('td', recursive=False)
            description = text(description_cell) if description_cell and not description_cell.select_one('.page-marks-prt-subj-mrk') else ''
            record = {
                'source_id': mark['data-id'], 'subject': name,
                'display_value': text(display),
                'description': description or None,
                'category': text(category.select_one('.acc-elm-head-left')) or None if category else None,
                'is_struck_through': 'text-line-through' in mark.get('class', []),
                'context': heading,
                'details': groups[marks.index(mark)],
            }
            key = record['source_id']
            if key in grades and grades[key] != record:
                raise MobiError('Sprzeczne reprezentacje tego samego ID oceny.')
            grades[key] = record
    # A summary tile without a detailed record indicates an incomplete HTML response.
    summary_ids = {n['data-id'] for n in soup.select('.page-marks-prt-mrk[data-id]')}
    if summary_ids - grades.keys():
        raise MobiError('Nie pobrano szczegółów wszystkich widocznych ocen.')
    return list(grades.values())


def format_grades(grades):
    """Present source details without inventing missing descriptions."""
    subjects = {}
    for grade in grades:
        subjects.setdefault(grade['subject'], {}).setdefault(grade['context'], []).append(grade)
    if not subjects:
        return 'Brak ocen w pobranym widoku.'
    lines = []
    for subject, contexts in subjects.items():
        lines.extend([subject.upper(), '─' * len(subject)])
        for context, records in contexts.items():
            if context:
                lines.extend([context, ''])
            for grade in records:
                fields = {}
                for detail in grade['details']:
                    key, separator, value = detail.partition(':')
                    if separator:
                        fields[key.strip()] = value.strip()
                status = ' (anulowana / przekreślona)' if grade['is_struck_through'] else ''
                description = grade.get('description') or fields.get('Opis')
                # "Opis oceny" can be the grade symbol itself, e.g. ++++.
                if not description and fields.get('Opis oceny') != grade['display_value']:
                    description = fields.get('Opis oceny')
                lines.extend([
                    f"  Ocena: {grade['display_value']}{status}",
                    f"  Waga: {fields.get('Waga', 'brak danych')}",
                    f"  Opis: {description or 'brak opisu'}",
                    '',
                ])
                if grade.get('category'):
                    lines.insert(len(lines) - 1, f"  Kategoria: {grade['category']}")
                if fields.get('Komentarz'):
                    lines.insert(len(lines) - 1, f"  Komentarz: {fields['Komentarz']}")
        lines.append('')
    return '\n'.join(lines).rstrip()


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


def main():
    parser = argparse.ArgumentParser(description='Pobierz oceny pogrupowane według przedmiotów.')
    parser.add_argument('--json', action='store_true', help='Zwróć pełne dane jako JSON.')
    args = parser.parse_args()
    try:
        origin = os.environ.get('MOBI_BASE_URL', '').rstrip('/')
        username = os.environ.get('MOBI_LOGIN')
        password = os.environ.get('MOBI_PASSWORD')
        if not origin or not username or not password:
            raise MobiError('Ustaw MOBI_BASE_URL, MOBI_LOGIN i MOBI_PASSWORD.')
        parts = urlsplit(origin)
        if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or parts.path or parts.query or parts.fragment:
            raise MobiError('MOBI_BASE_URL musi być adresem HTTPS szkoły bez ścieżki.')
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            login(client, origin, username, password)
            response = request(client, origin, 'GET', origin + '/mobile/oceny')
            grades = parse_grades(response.text)
        result = {'source': origin, 'observed_at': datetime.now(timezone.utc).isoformat(),
                          'scope': 'Oceny cząstkowe obecne w widoku /mobile/oceny',
                          'grades': grades}
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else format_grades(grades))
        return 0
    except MobiError as exc:
        print(str(exc), file=sys.stderr)
    except httpx.HTTPError:
        print('Błąd HTTP lub sieci. Nie pobrano ocen.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
