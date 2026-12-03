"""Progressive search, deterministic part: broad query, language and terminology variants, local filter.

A variant is another query of the same connector. Its contribution is measured against what the broad query
already returned, and a silent source is reported with the primary sources of the sector not yet queried.
"""
from . import connectors

MAX_VARIANTS = 6


def merge(coverage, items, variant, extra, more):
    """Fold one variant into the coverage of its task; returns nothing, mutates both arguments."""
    new = [i for i in more if i not in items and i != extra.get('summary_item')]
    coverage.setdefault('variants', []).append(
        {'label': variant['label'], 'params': variant['params'], 'status': extra['status'],
         'total_reported': extra['total_reported'], 'records_retrieved': extra['records_retrieved'],
         'records_kept': extra['records_kept'], 'new_records': len(new)})
    coverage['gaps'] += [f'variante {variant["label"]}: {gap}' for gap in extra['gaps']]
    coverage['records_kept'] += len(new)
    items.extend(i for i in more if i not in items)
    if extra['status'] != 'complete' and coverage['status'] == 'complete':
        coverage['status'] = 'partial'


def silent(results):
    """Tasks that kept nothing even after their variants. Not evidence that demand is absent."""
    return [{'task': r['task']['id'], 'variants_tried': len(r['coverage'].get('variants', ())),
             'note': connectors.NO_DEMAND} for r in results
            if r['coverage'].get('status') != 'not_queried' and not r['coverage'].get('records_kept')]


def unqueried(results):
    """Catalog sources of the same sectors (tags) and territories that no task of this plan queried."""
    used = {r['coverage']['connector'] for r in results}
    catalog = connectors.catalog()
    tags = set().union(*(catalog[c]['tags'] for c in used if c in catalog)) if used else set()
    return [{'id': name, 'title': entry['title'], 'method': entry['method']}
            for name, entry in catalog.items() if name not in used and tags & set(entry['tags'])]
