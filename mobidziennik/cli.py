import argparse
import os
import sys

import httpx
from pydantic import ValidationError

from .client import get_grades
from .errors import MobiError
from .formatting import format_grades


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
        result = get_grades(origin, username, password)
        print(result.model_dump_json(indent=2) if args.json else format_grades(result.grades))
        return 0
    except MobiError as exc:
        print(str(exc), file=sys.stderr)
    except ValidationError:
        print('Nieprawidłowy format danych ocen.', file=sys.stderr)
    except httpx.HTTPError:
        print('Błąd HTTP lub sieci. Nie pobrano ocen.', file=sys.stderr)
    return 1


