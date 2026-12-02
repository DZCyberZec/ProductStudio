"""Quality profiles, risk from the real change, triage of findings and differential review. Pure functions: no I/O but
reading the two configuration files, no GPT, no Git. productdev.py and product.py call them with data they have read.

The rules here only ever add control: a profile decides how much independent review a change gets, never whether the owner's
authorizations, sandbox, privacy or mandatory requirements apply.
"""
import fnmatch
import json
from pathlib import Path
import re

import core
import safety
from core import GateError

ENGINE = core.ENGINE
RIGOR = ('FAST', 'BALANCED', 'STRICT')
RISK = ('ordinary', 'elevated', 'critical')

# Added lines are searched for what the change actually does; paths only decide when nothing else is known.
NB = r'(?<![A-Za-z0-9])'
NA = r'(?![A-Za-z0-9])'
CRITICAL_TEXT = re.compile(
    NB + r'(?i:password|passwd|check_password|secret|secret_key|api[_ -]?key|private[ _-]?key|credential|bearer|jwt|oauth|csrf|encrypt|decrypt|'
    r'hmac|is_?admin|is_?superuser|permission_required|login_required|authorize|authenticate|stripe|paypal|charge\.create|payment|billing|'
    r'checkout|invoice|iban|swift_code)' + NA)
ELEVATED_TEXT = re.compile(
    r'(?i)(shell\s*=\s*True|\bos\.system\(|\beval\(|\bexec\(|subprocess\.|child_process|rmtree|\bunlink\(|os\.remove|'
    r'\bDROP\s+(TABLE|DATABASE|COLUMN)|\bTRUNCATE\b|\bDELETE\s+FROM\b|pickle\.loads|yaml\.load\(|innerHTML|'
    r'execute\(\s*f?["\'].*(%s|\{)|requests\.(post|put)|urlopen\(|fetch\(|\bcodice\s+fiscale\b|gdpr|personal\s+data|'
    r'getattr\(\s*(subprocess|os|builtins)|__import__|importlib|["\']\s*(delete|drop|truncate)\b[^"\']*["\']\s*\+)')
DESTRUCTIVE_MIGRATION = re.compile(r'(?i)\b(DROP\s+(TABLE|COLUMN|DATABASE)|TRUNCATE|DELETE\s+FROM|UPDATE\s+\S+\s+SET|ALTER\s+TABLE\s+\S+\s+DROP)\b')
PATH_CLASSES = (('critical', re.compile(r'(?i)(auth(?!or)|login|passw|crypt|secret|permission|payment|billing|checkout|stripe|oauth|admin)')),
                ('elevated', re.compile(r'(?i)(migrat|security|session|token)')),
                ('elevated', re.compile(r'(?i)(^|/)(package(-lock)?\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|requirements[^/]*\.txt|'
                                        r'pyproject\.toml|poetry\.lock|uv\.lock|Pipfile(\.lock)?|setup\.(py|cfg)|Gemfile(\.lock)?|go\.(mod|sum)|'
                                        r'Cargo\.(toml|lock)|composer\.(json|lock))$')))
CRITERIA_CRITICAL = re.compile(r'(?i)(autentic|autorizz|pagament|segret|password|crittograf|dati personali|privacy|riservat|integrit|'
                               r'authenti|authoriz|payment|secret|personal data|data integrity|confidential|sicurezza|security)')
CRITERIA_ELEVATED = re.compile(r'(?i)(migrazion|migration|concorren|concurren|cancellazion|delet)')
BLOCKING_WORDS = re.compile(r'(?i)(perdit[ao] di dati|corruzion|sovrascriv|credenzial|segret|inie[zt]ion|injection|sql|xss|csrf|cors|data loss|'
                            r'corrupt|overwrit|leak|esfiltr|race condition|privilege|bypass|non autenticat|unauthenticated|password|token|'
                            r'sicurezz|security|vulnerab|privacy|dati personali|personal data|regression|regressione|riservat|confidential|'
                            r'autentic|autorizz|authoriz|authenti|crittograf|encrypt)')


# ---- configuration -----------------------------------------------------

def load_profiles():
    data = json.loads((ENGINE / 'dev' / 'profiles.json').read_text())
    override = core.state_home() / 'profiles.json'
    if override.is_file():
        extra = json.loads(override.read_text())
        for key in ('default', 'parallel', 'wide_review_patterns'):  # the three profile definitions are fixed
            if key in extra:
                data[key] = extra[key]
    for name, profile in data['profiles'].items():
        if name not in RIGOR:
            raise GateError('Profilo sconosciuto: ' + name)
        if type(profile['corrections']) is not int or not 0 <= profile['corrections'] <= 2:
            raise GateError(f'{name}: correzioni da 0 a 2 (il limite del motore certificato non si alza)')
        if profile['review'] not in ('always', 'elevated_or_critical', 'on_request_or_critical'):
            raise GateError(f'{name}: politica di revisione non valida')
    if data['default'] not in data['profiles']:
        raise GateError('Profilo di default sconosciuto')
    workers = data['parallel']['max_workers']
    if type(workers) is not int or not 1 <= workers <= 4:
        raise GateError('parallel.max_workers da 1 a 4')
    return data


def stronger(a, b):
    """The more rigorous of two profile names: a profile can be raised for a component, never lowered during a run."""
    return a if RIGOR.index(a) >= RIGOR.index(b) else b


def effective_profile(project_profile, spec_profile=None):
    config = load_profiles()
    base = project_profile or config['default']
    chosen = stronger(base, spec_profile) if spec_profile else base
    if chosen not in config['profiles']:
        raise GateError('Profilo sconosciuto: ' + chosen)
    return chosen


def supported_efforts(models_cache=None):
    """The reasoning levels the model really declares; falls back to low/medium/high when the cache is unreadable."""
    path = models_cache or Path.home() / '.codex' / 'models_cache.json'
    try:
        for model in json.loads(Path(path).read_text()).get('models', []):
            if model.get('slug') == core.GPT[1]:
                return [e['effort'] for e in model['supported_reasoning_levels']]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return ['low', 'medium', 'high']


def effort_for(profile, role, complexity='ordinary', override=None, models_cache=None):
    """Reasoning level for a role, validated against what the model supports. Never assumes an unverified level."""
    value = override or load_profiles()['profiles'][profile]['effort'][role]
    if isinstance(value, dict):
        value = value[complexity]
    if value not in supported_efforts(models_cache):
        raise GateError(f'Livello di ragionamento "{value}" non dichiarato dal modello: {", ".join(supported_efforts(models_cache))}')
    return value


# ---- risk from the actual change ---------------------------------------

def classify(files, criteria=(), declared='auto', owner_class=None):
    """files: {path: {'status': A|M|D|R, 'added': [added lines], 'binary': bool}}. Returns the class and WHY.

    The worker that wrote the code does not decide: path, content of the added lines and the criteria text do. Missing
    information (binary or unreadable changes) makes the class `elevated`, the conservative default, never silent."""
    reasons, level = [], 'ordinary'

    def raise_to(new, why):
        nonlocal level
        if RISK.index(new) > RISK.index(level):
            level = new
        reasons.append(f'{new}: {why}')
    determinable = True
    for path, info in files.items():
        if safety.SENSITIVE_NAME.search(path) or any(safety.SECRET.search(line) for line in info.get('added', [])):
            raise_to('critical', f'{path}: file sensibile o segreto nelle righe aggiunte')
        elif safety.risks([path]) and not any(p.search(path) for _, p in PATH_CLASSES):
            raise_to('elevated', f'{path}: area a rischio (manifesto, lock, autenticazione, migrazione...)')
        for label, pattern in PATH_CLASSES:
            if pattern.search(path):
                if 'migrat' in path.lower() and not any(DESTRUCTIVE_MIGRATION.search(line) for line in info.get('added', [])):
                    raise_to('elevated', f'{path}: migrazione senza istruzioni distruttive')
                elif 'migrat' in path.lower():
                    raise_to('critical', f'{path}: migrazione con istruzioni distruttive')
                else:
                    raise_to(label, f'percorso {path}')
        if info.get('binary'):
            determinable = False
            raise_to('elevated', f'{path}: modifica binaria non analizzabile')
        added = '\n'.join(info.get('added', []))
        removed = '\n'.join(info.get('removed', []))
        if CRITICAL_TEXT.search(added):
            raise_to('critical', f'{path}: righe aggiunte su credenziali, autorizzazione, pagamenti o crittografia')
        if CRITICAL_TEXT.search(removed):
            raise_to('critical', f'{path}: righe rimosse su credenziali, autorizzazione, pagamenti o crittografia (un controllo tolto)')
        if ELEVATED_TEXT.search(added):
            raise_to('elevated', f'{path}: righe aggiunte con esecuzione di comandi, cancellazioni, rete o dati personali')
    text = ' '.join(criteria)
    if CRITERIA_CRITICAL.search(text):
        raise_to('critical', 'i criteri del piano riguardano sicurezza, dati o integrità')
    elif CRITERIA_ELEVATED.search(text):
        raise_to('elevated', 'i criteri del piano riguardano migrazioni, sicurezza o concorrenza')
    if declared == 'critical':
        raise_to('critical', 'componente marcato critico nel piano approvato')
    if owner_class == 'ordinary' and level == 'elevated':
        level = 'ordinary'  # the owner may correct a generic class; a critical one is never lowered
        reasons.append('ordinary: classificazione generica corretta dal proprietario')
    return {'level': level, 'reasons': reasons[:12], 'determinable': determinable}


def review_required(profile, risk, requested=False):
    """(required, why). Critical risk always requires an independent review, whatever the profile."""
    policy = load_profiles()['profiles'][profile]['review']
    if risk['level'] == 'critical':
        return True, 'rischio critico: revisione indipendente obbligatoria'
    if policy == 'always':
        return True, 'profilo STRICT'
    if requested:
        return True, 'revisione richiesta'
    if policy == 'elevated_or_critical' and risk['level'] == 'elevated':
        return True, 'rischio elevato in BALANCED'
    if not risk['determinable']:
        return policy != 'on_request_or_critical', 'perimetro non determinabile: default conservativo'
    return False, 'rischio ordinario: bastano i controlli locali'


# ---- triage of findings ------------------------------------------------

def triage(answer, profile, criteria_ids, strict_outcome, risk_level='ordinary', criteria_text=()):
    """Decide a review that the shared rule (`strict_outcome`, from review_accepts) did not accept outright.

    Returns (outcome, blocking, debt). STRICT never makes debt. In FAST and BALANCED a finding becomes debt only when it is
    medium or low, has no blocking reason, is not about the regression/security criterion C0 and its text does not point at
    data loss, secrets, injection or similar. Every criterion must be satisfied: a requirement is never traded for debt."""
    if strict_outcome:
        return strict_outcome, [], []
    if not load_profiles()['profiles'][profile]['debt']:
        return None, answer['findings'], []
    if not all(c['pass'] is True for c in answer['criteria']):
        return None, answer['findings'], []
    if answer['recommendation'] != 'ACCEPT' and not answer['findings']:
        return None, [], []  # REVISE without any stated reason is not turned into an approval
    if risk_level == 'critical':  # a critical change never turns findings into debt
        return None, answer['findings'], []
    sensitive_criteria = bool(CRITERIA_CRITICAL.search(' '.join(criteria_text)))
    blocking, debt = [], []
    for finding in answer['findings']:
        text = f'{finding.get("evidence", "")} {finding.get("remedy", "")}'
        hard = (finding.get('blocking_reason') != 'none' or finding.get('severity') == 'high' or finding.get('criterion_id') == 'C0'
                or BLOCKING_WORDS.search(text) or sensitive_criteria)
        (blocking if hard else debt).append(finding)
    if blocking:
        return None, blocking, debt
    return 'COMPLETED_WITH_NOTES', [], debt


def debt_entries(project, run_id, head, debt, now):
    return [{'at': now, 'run': run_id, 'head': head, 'severity': f['severity'], 'criterion': f['criterion_id'],
             'evidence': f['evidence'][:300], 'remedy': f['remedy'][:500], 'status': 'open'} for f in debt]


# ---- differential review -----------------------------------------------

IMPORT_RE = {
    '.py': re.compile(r'(?m)^\s*(?:from\s+([\w.]+)\s+import\s+([\w, ]+)|import\s+([\w., ]+))'),
    '.js': re.compile(r'''(?m)(?:from\s+|require\()\s*['"](\.{1,2}/[^'"]+)['"]'''),
}
IMPORT_RE['.ts'] = IMPORT_RE['.tsx'] = IMPORT_RE['.jsx'] = IMPORT_RE['.mjs'] = IMPORT_RE['.js']


def is_wide(path, patterns=None):
    patterns = patterns or load_profiles()['wide_review_patterns']
    name = path.rsplit('/', 1)[-1]
    return (any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(path, p) for p in patterns)
            or bool(re.search(r'(^|/)(tests?|spec)(/|_)|_test\.|\.test\.|\.spec\.', path)))


DYNAMIC = re.compile(r'(?:importlib|__import__|\bimport\(|require\(\s*[^\'"\s]|exec\(|eval\()')


def imports_of(path, text, known):
    """Repository files that `path` imports (one hop), resolved by name only. Languages without a resolver return None."""
    suffix = '.' + path.rsplit('.', 1)[-1] if '.' in path else ''
    pattern = IMPORT_RE.get(suffix)
    if pattern is None:
        return None
    found = set()
    for match in pattern.finditer(text):
        if suffix == '.py':
            module, names, plain = match.groups()
            targets = [m.strip() for m in (plain or '').split(',') if m.strip()]
            if module:
                targets += [module] + [f'{module}.{n.strip()}' for n in (names or '').split(',') if n.strip()]
            for target in targets:
                target = target.split(' as ')[0].strip()
                parts = target.split('.')
                for n in range(len(parts), 0, -1):
                    candidate = '/'.join(parts[:n])
                    found |= {k for k in known if k.endswith('.py') and (k[:-3].endswith(candidate) or k.endswith(candidate + '/__init__.py'))}
        else:
            target = next((g for g in match.groups() if g), '')
            base = path.rsplit('/', 1)[0] if '/' in path else ''
            rel = re.sub(r'/+', '/', f'{base}/{target}') if base else target
            norm = []
            for part in rel.split('/'):
                if part == '..' and norm:
                    norm.pop()
                elif part not in ('.', ''):
                    norm.append(part)
            stem = '/'.join(norm)
            found |= {k for k in known if k == stem or re.fullmatch(re.escape(stem) + r'(\.\w+|/index\.\w+)', k)}
    found.discard(path)
    return found


def impact(changed, texts, open_evidence_files=()):
    """Files whose review verdicts may be affected by `changed`: the changed files, what they import (one hop), everything that
    depends on them directly or indirectly, and the files cited by open findings. Returns (set, wide, why); anything that cannot
    be resolved (configuration, tests, dynamic imports, languages without analysis) makes the answer `wide`."""
    known = set(texts)
    for path in changed:
        if is_wide(path):
            return known, True, f'{path}: configurazione, manifesto, migrazione, contratto o test'
        if path in texts and DYNAMIC.search(texts[path]):
            return known, True, f'{path}: import o esecuzione dinamici'
    graph = {}
    for path, text in texts.items():
        forward = imports_of(path, text, known)
        if forward is None:
            if path in changed:
                return known, True, f'{path}: linguaggio senza analisi delle dipendenze'
            forward = set()
        if DYNAMIC.search(text):
            return known, True, f'{path}: import o esecuzione dinamici'
        graph[path] = forward
    affected = set(changed) | set(open_evidence_files)
    for path in changed:
        affected |= graph.get(path, set())
    grew = True
    while grew:  # dependents, transitively
        grew = False
        for path, forward in graph.items():
            if path not in affected and forward & affected:
                affected.add(path)
                grew = True
    return affected & known, False, ''


def carry_plan(previous, criteria, changed_since, texts, previous_artifact_files):
    """Which verdicts of the previous review stay valid. `previous`: its answer. `previous_artifact_files`: {path: text} it saw.

    A passed criterion is carried only when every file that served as its evidence is outside the impact set and the criterion
    text is unchanged; C0 (regression/security of the whole change) is always judged again. Hashes alone are not enough: the
    impact set follows imports in both directions, and anything not resolvable widens the review to the full perimeter."""
    cited = []
    for finding in previous['findings']:
        cited += [p for p, t in previous_artifact_files.items() if finding['evidence'] in t]
    affected, wide, why = impact(changed_since, texts, cited)
    if wide:
        return {'carried': [], 'rejudge': [c['id'] for c in criteria], 'include': set(texts), 'wide': True, 'why': why}
    by_id = {c['id']: c for c in previous['criteria']}
    carried, rejudge = [], []
    for criterion in criteria:
        old = by_id.get(criterion['id'])
        evidence_files = [p for p, t in previous_artifact_files.items() if old and old['quote'] and old['quote'] in t]
        ok = (old and old['pass'] is True and criterion['id'] != 'C0' and evidence_files
              and not (set(evidence_files) & affected) and criterion.get('text') == old.get('text', criterion.get('text')))
        (carried if ok else rejudge).append(criterion['id'])
    include = set(affected)
    for cid in rejudge:  # files that earlier served as evidence for a criterion judged again stay available to quote
        old = by_id.get(cid)
        if old and old['quote']:
            include |= {p for p, t in previous_artifact_files.items() if old['quote'] in t}
    return {'carried': carried, 'rejudge': rejudge, 'include': include & set(texts), 'wide': False, 'why': ''}
