"""Bytes to verifiable text: HTML, JSON, CSV, PDF and plain text. No network, no model."""
import csv
from html.parser import HTMLParser
import io
import json
import subprocess

from . import limits

KINDS = {'text/html': 'html', 'application/xhtml+xml': 'html', 'text/plain': 'text',
         'application/json': 'json', 'text/json': 'json', 'text/javascript': 'json',
         'application/javascript': 'json', 'text/csv': 'csv', 'application/csv': 'csv',
         'application/pdf': 'pdf'}
ACCEPT = ','.join(KINDS)


class ParseError(ValueError):
    pass


def normalized(text):
    return ' '.join(text.split())


def kind_of(content_type):
    """The declared type decides; JSON served as JavaScript is still parsed strictly as JSON."""
    kind = KINDS.get(content_type) or ('json' if content_type.endswith('+json') else None)
    if kind is None:
        raise ParseError('Formato fonte non supportato: ' + content_type)
    return kind


class PageText(HTMLParser):
    BLOCKS = ('p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'tr', 'section', 'td', 'th')

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0
        self.scripts = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript'):
            self.hidden += 1
            self.scripts += tag == 'script'
        if not self.hidden and tag in self.BLOCKS:
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript') and self.hidden:
            self.hidden -= 1
        if not self.hidden and tag in self.BLOCKS:
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_page(markup):
    parser = PageText()
    parser.feed(markup)
    return normalized(''.join(parser.parts)), parser.scripts


def needs_browser(markup):
    """A page that answered normally but only ships an empty JavaScript shell."""
    text, scripts = html_page(markup)
    return bool(scripts) and len(text) < 400


def flatten(value, path=''):
    """One 'path: value' line per leaf, so any value can be cited literally."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield from flatten(child, f'{path}.{key}' if path else str(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from flatten(child, f'{path}[{index}]')
    elif value is not None and value != '':
        yield f'{path}: {normalized(str(value))}'


def load_json(body, charset='utf-8'):
    try:
        return json.loads(body.decode(charset or 'utf-8').lstrip('﻿'))
    except (UnicodeError, ValueError, LookupError, RecursionError) as error:
        raise ParseError('JSON non valido') from error


def csv_rows(body, charset='utf-8'):
    try:
        content = body.decode(charset or 'utf-8').lstrip('﻿')
        sample = content[:8192]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
        except csv.Error:
            dialect = csv.excel
        return list(csv.DictReader(io.StringIO(content, newline=''), dialect=dialect))
    except (UnicodeError, LookupError, csv.Error) as error:
        raise ParseError('CSV non valido') from error


def pdf_text(body, bounds, notes=None):
    """Poppler in its own process: a hostile file can be killed and cannot grow this one."""
    if not body.startswith(b'%PDF-'):
        raise ParseError('PDF non valido')
    try:
        done = subprocess.run(['pdftotext', '-enc', 'UTF-8', '-l', str(bounds['pdf_pages'] + 1), '-', '-'],
                              input=body, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ParseError('Estrazione PDF non riuscita') from error
    if done.returncode:
        raise ParseError('Estrazione PDF non riuscita')
    text = done.stdout.decode('utf-8', errors='replace')
    pages = text.split('\f')
    if len(pages) > bounds['pdf_pages'] + 1 or (len(pages) == bounds['pdf_pages'] + 1 and pages[-1].strip()):
        text = '\f'.join(pages[:bounds['pdf_pages']])
        if notes is not None:
            notes.append(f'PDF letto solo fino a pagina {bounds["pdf_pages"]}: le pagine successive non sono nel testo')
    return text


def to_text(kind, body, charset='utf-8', bounds=None, notes=None):
    """Normalized text used both to cite and to verify. Fails rather than truncating silently:
    a cut that cannot be avoided is appended to notes, which the caller must record."""
    bounds = bounds or limits.load()
    if kind == 'pdf':
        text = normalized(pdf_text(body, bounds, notes))
    elif kind == 'json':
        try:
            text = '\n'.join(flatten(load_json(body, charset)))
        except RecursionError as error:
            raise ParseError('JSON troppo annidato') from error
    elif kind == 'csv':
        text = '\n'.join(record_line(row) for row in csv_rows(body, charset))
    else:
        try:
            decoded = body.decode(charset or 'utf-8', errors='replace')
        except LookupError as error:
            raise ParseError('Codifica sconosciuta') from error
        text = html_page(decoded)[0] if kind == 'html' else normalized(decoded)
    if not text:
        raise ParseError('Fonte vuota dopo l’estrazione del testo')
    if len(text) > bounds['text_chars']:
        raise ParseError('Testo estratto oltre il limite')
    return text


def record_line(record):
    return ' | '.join(f'{key}: {value}' for key, value in
                      ((k, compact_value(v)) for k, v in record.items()) if value)


def compact_value(value):
    """A readable single-line value; multilingual maps and lists are kept, duplicates removed."""
    if isinstance(value, dict):
        value = [f'{k}={compact_value(v)}' for k, v in value.items()]
    if isinstance(value, list):
        return '; '.join(dict.fromkeys(filter(None, map(compact_value, value))))
    return '' if value is None else normalized(str(value))
