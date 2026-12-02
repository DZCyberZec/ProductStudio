"""Offline, read-only replay of recorded ProductDev review packets.

Measures what the optimized packet builder would have sent against what was really sent, and whether the evidence behind
every recorded finding is still quotable in the new packet. Never writes inside the state folder.

Usage: python3 replay.py <state_home> <project> [--json]
"""
import argparse
import contextlib
import json
import os
import re
import statistics
import sys
from pathlib import Path

import policy
import productdev as pd

SECTION_RE = re.compile(r'(?m)^(=== [^\n]+ ===)$')
NO_BENEFIT = 20.0  # a differential saving less than this percentage is reported as "full"
METHOD = ('Caratteri letti dai file registrati (len del testo, misurati). Token stimati come caratteri // 3 '
          '(approx_tokens_new: STIMA, non misura); i token misurati sono solo usage.input_tokens dallo state.json '
          '(old_tokens_recorded). saved_percent = (old_chars - new_chars) / old_chars, calcolato. '
          'Differenziale "full" se risparmia meno del 20% rispetto al pacchetto trasformato intero. '
          'Duplicati: caratteri di sezioni (titolo+corpo identici) gia presenti in un pacchetto precedente del progetto.')


def split_sections(text):
    """[(title, body)]; the first item is the preamble with title ''. ''.join(t + b) rebuilds the text exactly."""
    parts = SECTION_RE.split(text)
    return [('', parts[0])] + [(parts[i], parts[i + 1]) for i in range(1, len(parts), 2)]


def join_sections(sections):
    return ''.join(t + b for t, b in sections)


def file_of(title):
    m = re.fullmatch(r'=== FILE FINALE (.+) ===', title)
    return m.group(1) if m else None


def is_quotable(title):
    return file_of(title) is not None or title.startswith('=== LOG TEST') or title.startswith('=== PROVE BROWSER')


def artifact(sections):
    return '\n'.join(b for t, b in sections if is_quotable(t))


def diff_blocks(body):
    """(preamble, [(path, block)])"""
    parts = re.split(r'(?m)^(?=diff --git )', body)
    blocks = []
    for p in parts[1:]:
        m = re.match(r'diff --git a/.+ b/(.+)', p)
        blocks.append((m.group(1) if m else '', p))
    return parts[0], blocks


def new_file_stub(path, block):
    added = sum(1 for l in block.splitlines() if l.startswith('+') and not l.startswith('+++'))
    return f'[file nuovo {path}: {added} righe aggiunte; testo completo in FILE FINALE]\n'


def transform(sections, settings):
    """Transforms 1-3: new-file diff stubs, plan extract, capped green logs."""
    out = []
    for title, body in sections:
        if title == '=== DIFF ===':
            pre, blocks = diff_blocks(body)
            body = pre + ''.join(new_file_stub(p, b) if re.search(r'(?m)^new file mode', b) else b for p, b in blocks)
        elif title == '=== PIANO GPT ===':
            with contextlib.suppress(ValueError, TypeError):
                body = '\n' + pd.plan_extract(body.strip()) + '\n'
        elif title.startswith('=== LOG TEST'):
            m = re.search(r'\(exit (\d+)\)', title)
            core = body.strip('\n')
            if m and m.group(1) == '0':
                capped = pd.log_text(core, 0, settings)
                if capped != core:
                    body = '\n' + capped + '\n'
        out.append((title, body))
    return out


def criteria_of(sections):
    body = next((b for t, b in sections if t == '=== CRITERI ==='), '')
    return [{'id': m.group(1), 'text': m.group(2).strip()} for m in re.finditer(r'(?m)^(C\d+):\s*(.*)$', body)]


def files_of(sections):
    return {file_of(t): b.strip('\n') for t, b in sections if file_of(t)}


def differential(sections, prev_sections, prev_answer):
    """(sections, label, carried): label is carried/wide before the no-benefit check."""
    texts, prev_files = files_of(sections), files_of(prev_sections)
    changed = [p for p, t in texts.items() if prev_files.get(p) != t]
    if set(prev_files) - set(texts):
        return sections, 'wide', []  # a file that used to be there is gone: the perimeter changed, review in full
    prev_text = {c['id']: c['text'] for c in criteria_of(prev_sections)}
    previous = dict(prev_answer, criteria=[dict(c, text=prev_text[c['id']]) if c.get('id') in prev_text else c
                                           for c in prev_answer.get('criteria', [])])
    plan = policy.carry_plan(previous, criteria_of(sections), changed, texts, prev_files)
    if plan['wide']:
        return sections, 'wide', []
    dropped = set(texts) - set(plan['include'])
    out = []
    for title, body in sections:
        path = file_of(title)
        if path in dropped:
            out.append((f'[file invariato dalla review precedente, non reinviato: {path}]\n', ''))
        elif title == '=== DIFF ===':
            pre, blocks = diff_blocks(body)
            out.append((title, pre + ''.join(b for p, b in blocks if p not in dropped)))
        else:
            out.append((title, body))
    return out, 'carried', list(plan['carried'])


def duplicated_chars(sections, seen):
    total = sum(len(t) + len(b) for t, b in sections if (t, b) in seen)
    seen.update(sections)
    return total


def parse_answer(text):
    try:
        return json.loads(text)
    except ValueError:
        return json.loads(text[text.index('{'):text.rindex('}') + 1])


def load_call(call_dir):
    """(old_text, answer) or (None, reason)."""
    try:
        old = (call_dir / 'review.input.txt').read_text(encoding='utf-8')
    except OSError:
        return None, 'review.input.txt mancante'
    try:
        raw = (call_dir / 'review.txt').read_text(encoding='utf-8')
    except OSError:
        return None, 'review.txt mancante (chiamata senza risposta)'
    try:
        answer = parse_answer(raw)
        answer.setdefault('criteria', [])
        answer.setdefault('findings', [])
        return (old, answer), None
    except (ValueError, AttributeError):
        return None, 'review.txt non e JSON valido'


def evidence_check(answer, old_sections, new_sections):
    old_art, new_art = artifact(old_sections), artifact(new_sections)
    found, missing, not_in_old = 0, [], []
    for i, f in enumerate(answer['findings']):
        ev = f.get('evidence') or ''
        in_old = bool(ev) and ev in old_art
        if ev and ev in new_art:
            found += 1
        elif in_old:
            where = next((t.strip('= ') for t, b in old_sections if is_quotable(t) and ev in b), None)
            missing.append({'finding': i, 'criterion_id': f.get('criterion_id'), 'severity': f.get('severity'),
                            'evidence_head': ev[:80], 'where_it_was': where})
        if not in_old:
            not_in_old.append(i)
    return found, missing, not_in_old


def pct(old, new):
    return round(100 * (old - new) / old, 1) if old else None


def replay_project(state_home, project):
    root = Path(state_home) / 'ops' / 'runtime' / project
    with env_state(state_home):
        settings = pd.review_config()
    calls, skipped, seen_old, seen_new = [], [], set(), set()
    for run_dir in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        usage = {}
        with contextlib.suppress(OSError, ValueError, AttributeError):
            usage = {c['n']: c.get('usage') or {} for c in json.loads((run_dir / 'state.json').read_text()).get('calls', [])}
        prev = None  # (sections, answer) of the previous loaded review in this run
        for call_dir in sorted(p for p in (run_dir / 'calls').glob('*') if p.is_dir()):
            loaded, reason = load_call(call_dir)
            if loaded is None:
                skipped.append({'run': run_dir.name, 'call': call_dir.name, 'reason': reason})
                continue
            old_text, answer = loaded
            old_sections = split_sections(old_text)
            full = transform(old_sections, settings)
            label, carried, new_sections = 'first', [], full
            if prev:
                diff, label, carried = differential(full, prev[0], prev[1])
                if label == 'carried' and pct(len(join_sections(full)), len(join_sections(diff))) >= NO_BENEFIT:
                    new_sections = diff
                elif label == 'carried':
                    label, carried = 'full', []
            old_chars, new_chars = len(old_text), len(join_sections(new_sections))
            found, missing, not_in_old = evidence_check(answer, old_sections, new_sections)
            tokens = usage.get(int(call_dir.name) if call_dir.name.isdigit() else -1, {}).get('input_tokens')
            calls.append({
                'project': project, 'run': run_dir.name, 'call': call_dir.name,
                'old_chars': old_chars, 'new_chars': new_chars, 'saved_percent': pct(old_chars, new_chars),
                'duplicated_old_chars': duplicated_chars(old_sections, seen_old),
                'duplicated_new_chars': duplicated_chars(new_sections, seen_new),
                'differential': label, 'carried_criteria': carried,
                'old_tokens_recorded': tokens, 'approx_tokens_new': new_chars // 3,
                'recorded_findings': len(answer['findings']), 'evidence_found_in_new_artifact': found,
                'evidence_missing': missing, 'evidence_not_in_old_packet': not_in_old})
            prev = (old_sections, answer)
    return {'project': project, 'calls': calls, 'skipped': skipped, 'summary': summarize(calls, skipped)}


@contextlib.contextmanager
def env_state(state_home):
    """review_config reads <state>/review.json through PRODUCTDEV_STATE; restore it afterwards."""
    old = os.environ.get('PRODUCTDEV_STATE')
    os.environ['PRODUCTDEV_STATE'] = str(state_home)
    try:
        yield
    finally:
        if old is None:
            os.environ.pop('PRODUCTDEV_STATE', None)
        else:
            os.environ['PRODUCTDEV_STATE'] = old


def summarize(calls, skipped):
    old, new = sum(c['old_chars'] for c in calls), sum(c['new_chars'] for c in calls)
    saved = [c['saved_percent'] for c in calls if c['saved_percent'] is not None]
    modes = {}
    for c in calls:
        modes[c['differential']] = modes.get(c['differential'], 0) + 1
    return {'calls': len(calls), 'skipped': len(skipped), 'old_chars': old, 'new_chars': new, 'saved_percent': pct(old, new),
            'median_saved_percent': round(statistics.median(saved), 1) if saved else None,
            'median_old_chars': statistics.median([c['old_chars'] for c in calls]) if calls else None,
            'median_new_chars': statistics.median([c['new_chars'] for c in calls]) if calls else None,
            'duplicated_old_chars': sum(c['duplicated_old_chars'] for c in calls),
            'duplicated_new_chars': sum(c['duplicated_new_chars'] for c in calls),
            'old_tokens_recorded': sum(c['old_tokens_recorded'] or 0 for c in calls),
            'approx_tokens_new': sum(c['approx_tokens_new'] for c in calls),
            'differential': modes,
            'recorded_findings': sum(c['recorded_findings'] for c in calls),
            'evidence_found_in_new_artifact': sum(c['evidence_found_in_new_artifact'] for c in calls),
            'evidence_missing': sum(len(c['evidence_missing']) for c in calls),
            'method': METHOD}


def render_table(result):
    head = ['run', 'call', 'old', 'new', 'saved%', 'dup_old', 'dup_new', 'diff', 'tok_rec', '~tok_new', 'find', 'ev_ok', 'ev_miss']
    rows = [[c['run'], c['call'], c['old_chars'], c['new_chars'], c['saved_percent'], c['duplicated_old_chars'],
             c['duplicated_new_chars'], c['differential'], c['old_tokens_recorded'], c['approx_tokens_new'],
             c['recorded_findings'], c['evidence_found_in_new_artifact'], len(c['evidence_missing'])]
            for c in result['calls']]
    cells = [head] + [['-' if v is None else str(v) for v in r] for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(head))]
    lines = ['  '.join(v.ljust(w) for v, w in zip(r, widths)) for r in cells]
    s = result['summary']
    lines.append(f'totale: {s["calls"]} chiamate, {s["old_chars"]} -> {s["new_chars"]} caratteri, risparmio {s["saved_percent"]}% '
                 f'(mediana {s["median_saved_percent"]}%), prove perse {s["evidence_missing"]}/{s["recorded_findings"]}, '
                 f'saltate {s["skipped"]}; token: stima chars//3, misurati solo da usage')
    lines += [f'saltata {k["run"]}/{k["call"]}: {k["reason"]}' for k in result['skipped']]
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('state_home')
    ap.add_argument('project')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    result = replay_project(args.state_home, args.project)
    print(json.dumps(result, ensure_ascii=False, indent=1) if args.json else render_table(result))


if __name__ == '__main__':
    sys.exit(main())
