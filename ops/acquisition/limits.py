"""Acquisition limits: configurable in limits.json, never above the ceilings written here."""
import json
from pathlib import Path

CEILINGS = {'bytes_per_response': 33554432, 'research_total_bytes': 536870912, 'research_requests': 2000,
            'research_records': 50000, 'pages_per_query': 100, 'pdf_pages': 1000, 'text_chars': 16000000,
            'evidence_chars': 200000, 'review_page_chars': 200000, 'quote_window_chars': 20000,
            'http_seconds': 180, 'query_calls': 200, 'query_chars': 1000000,
            'query_chars_per_call': 100000}


def load(path=None):
    data = json.loads((path or Path(__file__).with_name('limits.json')).read_text())
    if set(data) != set(CEILINGS):
        raise ValueError('Limiti di acquisizione incompleti o sconosciuti')
    for key, value in data.items():
        values = value.values() if key == 'bytes_per_response' else [value]
        if any(type(v) is not int or not 0 < v <= CEILINGS[key] for v in values):
            raise ValueError('Limite di acquisizione non valido: ' + key)
    return data
