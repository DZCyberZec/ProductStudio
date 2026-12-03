"""Append-only evidence archive: original bytes, extracted text, provenance. Nothing is ever replaced."""
from datetime import datetime, timezone
import hashlib
import json
import os


class ArchiveError(ValueError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


class Archive:
    def __init__(self, folder):
        self.folder = folder
        for name in ('raw', 'text', 'items', 'requests', 'records', 'queries'):
            (folder / name).mkdir(parents=True, exist_ok=True)

    def _write(self, path, data):
        try:
            with path.open('xb') as stream:
                stream.write(data)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ArchiveError('Prova archiviata diversa da quella attesa: ' + path.name)
        return path

    def raw(self, body):
        return self._write(self.folder / 'raw' / digest(body), body).name

    def response(self, key):
        """A previously archived response for the same request, with its bytes checked."""
        path = self.folder / 'requests' / (key + '.json')
        if not path.is_file():
            return None
        meta = json.loads(path.read_text())
        body = (self.folder / 'raw' / meta['raw_sha256']).read_bytes()
        if digest(body) != meta['raw_sha256']:
            raise ArchiveError('Risposta archiviata alterata')
        return dict(meta, body=body)

    def usage(self):
        """Budget already spent in this archive, derived from what is on disk: a restart cannot reset it."""
        requests = sorted((self.folder / 'requests').glob('*.json'))
        raws = {json.loads(p.read_text())['raw_sha256'] for p in requests}
        return {'requests': len(requests),
                'bytes': sum((self.folder / 'raw' / name).stat().st_size for name in raws),
                'records': sum(json.loads(p.read_text())['n'] for p in (self.folder / 'records').glob('*.json'))}

    def note_records(self, count):
        self._write(self.folder / 'records' / (now().replace(':', '') + '-' + digest(os.urandom(8))[:8] + '.json'),
                    json.dumps({'n': count}).encode())

    def remember(self, key, response):
        meta = {k: v for k, v in response.items() if k not in ('body', 'text')}
        meta['raw_sha256'] = self.raw(response['body'])
        self._write(self.folder / 'requests' / (key + '.json'),
                    json.dumps(meta, ensure_ascii=False, sort_keys=True).encode())
        return meta['raw_sha256']

    def add(self, url, text, raw_sha256, provenance, title=''):
        """One citable item. The same content from the same URL is stored once."""
        encoded = text.encode()
        text_sha = digest(encoded)
        identity = digest((url + '\n' + text_sha).encode())[:24]
        self._write(self.folder / 'text' / text_sha, encoded)
        path = self.folder / 'items' / (identity + '.json')
        if not path.exists():
            item = {'id': identity, 'url': url, 'title': title, 'chars': len(text), 'text_sha256': text_sha,
                    'raw_sha256': raw_sha256, 'archived_at': now(), 'provenance': provenance}
            self._write(path, json.dumps(item, ensure_ascii=False, indent=2).encode())
        return identity

    def items(self, identities=None):
        paths = (sorted((self.folder / 'items').glob('*.json')) if identities is None
                 else [self.folder / 'items' / (i + '.json') for i in identities])
        found = [json.loads(p.read_text()) for p in paths]
        for path, item in zip(paths, found):
            # The identity binds URL and text: an edited item no longer matches its name.
            if digest((item['url'] + '\n' + item['text_sha256']).encode())[:24] != path.stem or item['id'] != path.stem:
                raise ArchiveError('Prova archiviata alterata')
        return found

    def paths(self, item):
        return {'item': self.folder / 'items' / (item['id'] + '.json'),
                'text': self.folder / 'text' / item['text_sha256'],
                'body': self.folder / 'raw' / item['raw_sha256']}

    def text(self, item):
        data = self.paths(item)['text'].read_bytes()
        if digest(data) != item['text_sha256'] or digest(self.paths(item)['body'].read_bytes()) != item['raw_sha256']:
            raise ArchiveError('Prova archiviata alterata')
        return data.decode()
