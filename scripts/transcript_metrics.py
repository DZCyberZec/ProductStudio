#!/usr/bin/env python3
"""Describe what happened in a Claude Code session log (read-only). It measures behavior, NOT quality.

    python3 scripts/transcript_metrics.py SESSION.jsonl [--notes-dir DIR ...]

Reads the main log and, if present, the sibling `<session id>/subagents/*.jsonl`. Reports, for the main thread and for the
subagents separately: models used, tool calls by name, web searches and fetched URLs, agent launches (type, model asked),
engine consultations (`productlab.py consult`, `codex`), files read under the given notes folders, and for the final answer
its length, the URLs it cites, which of them appear in no tool result and no fetch ("never seen") and which were never opened with
WebFetch ("not fetched"). A URL inside a tool result may come from a search listing, a note or a file: it is not proof that the page was read.
`--from-line N` / `--to-line N` limit the main log to a range, to separate two runs held in one session.
There are no thresholds and no score: a count says what happened, never whether it was good. Use docs/evaluation/RUBRIC.md."""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

# A consultation launch: `consult <topic> --brief ...`; `--wait` and `--show` only read the state.
ENGINE_CONSULT = re.compile(r'productlab\.py["\']?\s+consult\s+(?!.*--(?:wait|show)\b).*--brief')
URL = re.compile(r'https?://[^\s)\]>"\'`]+')


def records(path, start=1, end=None):
    for line in Path(path).read_text(errors='replace').splitlines()[start - 1:end]:
        try:
            yield json.loads(line)
        except ValueError:
            continue


def blocks(record):
    message = record.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    return content if isinstance(content, list) else []


def trim(url):
    return url.rstrip('.,;:*)/\\')


def flatten(content):
    """Text of a tool result, whatever its shape (string, list of blocks, nested)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(flatten(c) for c in content)
    if isinstance(content, dict):
        return flatten(content.get('text') or content.get('content') or '')
    return ''


def scan(paths, notes_dirs, start=1, end=None):
    ids, out = set(), {'models': Counter(), 'tools': Counter(), 'searches': 0, 'fetched': [], 'seen_urls': set(), 'agents': [],
           'engine_calls': 0, 'notes_read': [], 'final': None, 'skill_text': ''}
    for path in paths:
        for record in records(path, start, end):
            if record.get('type') == 'assistant':
                message = record['message']
                if message.get('model') and (not message.get('id') or message.get('id') not in ids):  # a message split over records counts once
                    ids.add(message.get('id'))
                    out['models'][message['model']] += 1
                for block in blocks(record):
                    if block.get('type') == 'text' and block.get('text', '').strip():
                        out['final'] = block['text']
                    if block.get('type') != 'tool_use':
                        continue
                    name, data = block.get('name', '?'), block.get('input') or {}
                    out['tools'][name] += 1
                    if name == 'WebSearch':
                        out['searches'] += 1
                    elif name == 'WebFetch' and data.get('url'):
                        out['fetched'].append(data['url'])
                        out['seen_urls'].add(trim(data['url']))
                    elif name == 'Agent':
                        out['agents'].append({'type': data.get('subagent_type') or 'general-purpose', 'model': data.get('model')})
                    elif name == 'Bash' and ENGINE_CONSULT.search(data.get('command', '')):
                        out['engine_calls'] += 1
                    elif name in ('Read', 'Grep', 'Glob') and notes_dirs:
                        target = str(data.get('file_path') or data.get('path') or '')
                        if any(target == d.rstrip('/') or target.startswith(d.rstrip('/') + '/') for d in notes_dirs):
                            out['notes_read'].append(target)
            elif record.get('type') == 'user':
                message = record.get('message')
                raw = message.get('content') if isinstance(message, dict) else None
                for block in (blocks(record) or ([{'type': 'text', 'text': raw}] if isinstance(raw, str) else [])):
                    text = flatten(block.get('content') if block.get('type') == 'tool_result' else block)
                    if block.get('type') == 'tool_result':
                        out['seen_urls'].update(trim(u) for u in URL.findall(text))
                    if '# ProductLab' in text:  # the skill arrives as a tool result or as an injected user text block
                        out['skill_text'] += text
    return out


def summary(main, notes_dirs=(), start=1, end=None):
    main = Path(main)
    subs = sorted((main.with_suffix('') / 'subagents').glob('*.jsonl')) if main.with_suffix('').is_dir() else []
    head, tail = scan([main], notes_dirs, start, end), scan(subs, notes_dirs)
    everything_seen = head['seen_urls'] | tail['seen_urls']
    final = head['final'] or ''
    cited = sorted({trim(u) for u in URL.findall(final)})
    fetched = {trim(u) for u in head['fetched'] + tail['fetched']}
    keys = ('models', 'tools', 'searches', 'fetched', 'engine_calls', 'notes_read')
    skill = head['skill_text']  # which version of the skill the session actually loaded (from the Skill tool result)
    return {'note': 'descriptive only: no thresholds, no score, not a measure of quality',
            'skill_loaded': {'priorities_section': '## Priorities' in skill, 'old_method_section': '## Method and autonomy' in skill},
            'main': {k: (dict(head[k]) if isinstance(head[k], Counter) else head[k]) for k in keys},
            'subagents': {'count': len(subs), 'launches': head['agents'],
                          **{k: (dict(tail[k]) if isinstance(tail[k], Counter) else tail[k]) for k in keys}},
            'final_answer': {'chars': len(final), 'urls_cited': cited,
                             'urls_never_seen': [u for u in cited if u not in everything_seen],
                             'urls_not_fetched': [u for u in cited if u not in fetched]}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('log')
    parser.add_argument('--notes-dir', action='append', default=[])
    parser.add_argument('--from-line', type=int, default=1)
    parser.add_argument('--to-line', type=int)
    args = parser.parse_args(argv)
    result = summary(args.log, tuple(args.notes_dir), args.from_line, args.to_line)
    print(json.dumps(result, indent=2, default=list))
    return 0


if __name__ == '__main__':
    sys.exit(main())
