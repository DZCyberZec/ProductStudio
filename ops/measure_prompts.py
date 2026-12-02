#!/usr/bin/env python3
"""Offline comparison: prompts R1 really sent vs prompts the current builders make from the same material.

Reads an archived ProductLab folder, writes nothing there, calls no model. Sizes are characters;
token savings are not claimed. Usage: measure_prompts.py --source <archived root> [--out file.json]
"""
import argparse
import copy
import json
from pathlib import Path
import re
from unittest.mock import patch

import research
import runner

RUN = 'projects/project-alpha/runs/R1-project-alpha'


def measure(source):
    source = Path(source)
    folder = source / RUN
    read = lambda name: (folder / name).read_text()
    obj = lambda name: json.loads(read(name))
    task, work = obj('task.json'), obj('strategy.json')['work']
    policy = {k: v for k, v in json.loads((runner.ROOT / 'studio/policy.json').read_text()).items()
              if k not in ('project_order', 'install_scope')}
    packet = {'original_request': task['original_request'], 'criteria': task['criteria'], 'policy': policy,
              'authorizations': task['limits'],
              'original_brief': (source / 'projects/project-alpha/BRIEF.md').read_text()}
    proofs = obj('sources-proof.json')
    pages = {p['url']: (source / p['files']['text']).read_text() for p in proofs}
    excluded = obj('excluded-sources.json')
    result = {}

    def row(name, before_file, after, note):
        before = len(read(before_file))
        result[name] = {'before_chars': before, 'after_chars': len(after), 'saved_chars': before - len(after),
                        'saved_percent': round(100 * (before - len(after)) / before, 1), 'note': note}

    # Last review: same research, same sources, same full pages.
    final = research.review_prompt(packet, work, research.documents_of(obj('attempt-2-1/execution.txt')),
                                   proofs, pages, excluded)
    assert all(text in json.loads(final.split(research.UNTRUSTED)[1])['verified_pages'].values()
               for text in pages.values())
    row('last_review', 'attempt-2-1/review.input.txt', final, 'all verified pages complete, each once')

    # First correction (source gate).
    first = obj('source-feedback-attempt-0-1.json')
    feedback = {'cause': 'Il gate fonti ha rifiutato l’output precedente.', 'review': None, 'pages': None,
                'excluded': first['excluded'], 'unsupported_references': first['unsupported_references'],
                'pool': first['pool'], 'previous_output': obj('attempt-0-1/execution.txt')}
    after = research.research_prompt(packet, work, 15) + research.correction_block(1, feedback)
    row('source_correction', 'attempt-1-1/execution.input.txt', after, 'previous output without duplicated sources')

    # Last correction (review findings).
    state = obj('source-feedback-attempt-1-1.json')
    review = obj('attempt-1-1/review.txt')
    failed = [c for c in review['criteria'] if not c['pass']]

    def last(findings):
        chosen = research.pages_for_correction(state['pool'], {'findings': findings, 'failed_criteria': failed})
        data = {'cause': 'La revisione indipendente ha chiesto modifiche.', 'excluded': state['excluded'],
                'unsupported_references': [], 'pool': state['pool'],
                'previous_output': obj('attempt-1-1/execution.txt'),
                'review': {'findings': findings, 'failed_criteria': failed},
                'pages': [{'url': p['url'], 'page_text': (source / p['files']['text']).read_text()}
                          for p in state['pool'] if p['url'] in chosen]}
        return research.research_prompt(packet, work, 15) + research.correction_block(2, data), len(chosen)

    text, count = last(review['findings'])
    row('last_correction_without_links', 'attempt-2-1/execution.input.txt', text,
        f'historical findings have no source_urls: safe fallback sends {count} pages')
    linked = copy.deepcopy(review['findings'])
    sources = obj('attempt-1-1/execution.txt')['sources']
    for finding in linked:
        numbers = {int(n) for n in re.findall(r'\bF(\d{1,2})\b', finding['evidence'] + ' ' + finding['remedy'])}
        finding['source_urls'] = [sources[n - 1]['url'] for n in sorted(numbers) if n <= len(sources)]
        finding['blocking_reason'] = 'insufficient_evidence' if numbers else 'mandatory_requirement'
    text, count = last(linked)
    row('last_correction_with_links_simulated', 'attempt-2-1/execution.input.txt', text,
        f'SIMULATION: links derived from the F numbers each historical finding cites; {count} complete pages')
    result['pages_total_chars'] = sum(map(len, pages.values()))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    parser.add_argument('--out')
    args = parser.parse_args()
    text = json.dumps(measure(args.source), ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + '\n')
    print(text)


if __name__ == '__main__':
    main()
