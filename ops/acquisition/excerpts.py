"""Deterministic selection of what a model reads. The complete text always stays in the archive."""
import re

from . import connectors


def hits(text, terms):
    folded = text.casefold()
    return sum(1 for t in terms if t.casefold() in folded)


def passages(text, terms, budget, size=800):
    """The windows that mention the most terms, in their original order, with omissions marked."""
    if len(text) <= budget:
        return text
    windows, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = max(text.rfind('. ', start, end), text.rfind('\n', start, end))
            end = cut + 1 if cut > start + size // 2 else end
        windows.append((start, end))
        start = end
    ranked = sorted(range(len(windows)), key=lambda n: (-hits(text[slice(*windows[n])], terms), n))
    chosen, used = set(), 0
    for n in ranked:
        length = windows[n][1] - windows[n][0]
        if used + length <= budget:
            chosen.add(n)
            used += length
    return join(text, [windows[n] for n in sorted(chosen)])


def join(text, spans):
    parts, position = [], 0
    for start, end in spans:
        if start > position:
            parts.append(f'[… omessi {start - position} caratteri …]')
        parts.append(text[start:end])
        position = max(position, end)
    if position < len(text):
        parts.append(f'[… omessi {len(text) - position} caratteri …]')
    return '\n'.join(parts)


def shorten(item, text, terms, budget):
    """A long structured record keeps the connector's essential fields (identifier, title, ...) whole and shortens
    only the descriptive rest. Records of connectors without essential fields fall back to plain windows."""
    entry = connectors.catalog().get(item.get('provenance', {}).get('connector'), {})
    names = list(entry.get('fields', ()))
    wanted = set(entry.get('essential', ()))
    marks = [(m.start(), m.group(1)) for m in re.finditer(
        r'(?:^| \| )(' + '|'.join(re.escape(n) for n in names) + r'): ', text)] if names and wanted else []
    if not marks:
        return passages(text, terms, budget, min(300, budget))
    ends = [m[0] for m in marks[1:]] + [len(text)]
    parts = {name: text[start:end].removeprefix(' | ') for (start, name), end in zip(marks, ends)}
    head = ' | '.join(parts[n][:160] + ('…' if len(parts[n]) > 160 else '') for n in names if n in wanted and n in parts)
    rest = ' | '.join(parts[n] for n in names if n not in wanted and n in parts)
    head = head[:max(0, budget)]
    room = budget - len(head) - 3
    return head if room < 100 or not rest else head + ' | ' + passages(rest, terms, room, min(300, room))


def around(text, quotes, bounds):
    """A short page is sent complete; a long one as windows around every cited passage."""
    if len(text) <= bounds['review_page_chars']:
        return text
    radius, spans = bounds['quote_window_chars'], [(0, 1000)]
    for quote in quotes:
        at = text.find(' '.join(quote.split()))
        if at >= 0:
            spans.append((max(0, at - radius), min(len(text), at + len(quote) + radius)))
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return join(text, merged)


def ledger(coverage):
    """What the models need to know about each query, without the identifiers of excluded records."""
    keys = ('connector', 'source', 'territories', 'params', 'filter_terms', 'method', 'pages', 'total_reported',
            'value_reported', 'records_retrieved', 'duplicates', 'records_kept', 'status', 'stopped_because',
            'gaps', 'caveats', 'note', 'variants')
    data = {k: coverage[k] for k in keys if coverage.get(k) not in (None, [], ())}
    if coverage.get('excluded_by_filter'):
        data['excluded_by_filter'] = len(coverage['excluded_by_filter'])
    return data


RECORD_CHARS = 900  # one long record must not hide dozens of others


def pack(archive, results, terms, budget):
    """Evidence for the researcher: every query gets a share, most relevant items first.

    Returns (items to show, counts). Nothing is dropped from the archive.
    """
    loaded = []
    for result in results:
        items = archive.items(result['items'])
        loaded.append((result, items, {i['id']: archive.text(i) for i in items}))
    # A term found in few records says more than one found in most: rare terms (an identifier) weigh more.
    everything = [text.casefold() for _, _, texts in loaded for text in texts.values()]
    weight = {t: len(everything) / max(1, sum(t.casefold() in text for text in everything)) for t in terms}
    queues = []
    for result, items, texts in loaded:
        summary = result['coverage'].get('summary_item')
        score = lambda text: sum(w for t, w in weight.items() if t.casefold() in text.casefold())
        order = sorted(range(len(items)), key=lambda n: (items[n]['id'] != summary, -score(texts[items[n]['id']]), n))
        queues.append([(items[n], texts[items[n]['id']]) for n in order])
    total = sum(len(q) for q in queues)
    chosen, used, seen = [], 0, set()
    largest = max(1000, budget // 4)
    while any(queues):
        for queue in queues:
            if not queue:
                continue
            item, text = queue.pop(0)
            if item['id'] in seen:
                continue
            room = budget - used
            cap = RECORD_CHARS if 'record_id' in item.get('provenance', {}) else largest
            shown = shorten(item, text, terms, min(cap, room)) if len(text) > min(cap, room) else text
            if len(shown) > room + 200 or room < 200:
                continue
            seen.add(item['id'])
            entry = {'evidence_id': item['id'], 'url': item['url'], 'text': shown, 'complete': shown == text,
                     'chars': item['chars']}
            for key in ('record_id', 'truncated'):
                if item['provenance'].get(key):
                    entry[key] = item['provenance'][key]
            chosen.append(entry)
            used += len(shown)
    return chosen, {'items_archived': total, 'items_shown': len(chosen), 'chars_shown': used}
