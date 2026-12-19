#!/usr/bin/env python3
"""Offline blind-evaluation harness for wfh-science-skills (Python 3.9+ stdlib, zero network)."""

import argparse
import json
from pathlib import Path
import random
import re
import subprocess
import sys

EVALS_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVALS_DIR.parent
SCRIPTS_DIR = REPO_ROOT / 'wfh-research/scripts'

for p in (str(EVALS_DIR), str(SCRIPTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import check_outputs  # noqa: E402
from wfh_core import atomic_write_json, atomic_write_text  # noqa: E402
import wfh_tools  # noqa: E402

DEFAULT_TRIGGERS = EVALS_DIR / 'triggers.json'
DEFAULT_BENCHMARK = EVALS_DIR / 'benchmark_tasks.json'
DEFAULT_CITATION_BENCH = EVALS_DIR / 'citation_bench.json'
WFHCTL = SCRIPTS_DIR / 'wfhctl.py'


def _load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def check_triggers(path=DEFAULT_TRIGGERS):
    """Validate bilingual trigger dataset schema, balance, and minimum size."""
    data = _load_json(path)
    samples = data.get('samples')
    errors = []
    if not isinstance(samples, list) or len(samples) < 30:
        errors.append(f'samples count must be >= 30 (got {len(samples) if isinstance(samples, list) else 0})')
        samples = samples if isinstance(samples, list) else []

    seen = set()
    langs = set()
    labels = set()
    required = ('id', 'lang', 'prompt', 'context', 'expected_trigger', 'category')
    for idx, item in enumerate(samples):
        if not isinstance(item, dict):
            errors.append(f'sample[{idx}] is not an object')
            continue
        for key in required:
            if key not in item:
                errors.append(f'sample[{idx}] missing {key}')
        sid = item.get('id')
        if sid in seen:
            errors.append(f'duplicate id: {sid}')
        seen.add(sid)
        langs.add(item.get('lang'))
        if not isinstance(item.get('expected_trigger'), bool):
            errors.append(f'{sid}: expected_trigger must be bool')
        else:
            labels.add(item['expected_trigger'])
        if not str(item.get('prompt') or '').strip():
            errors.append(f'{sid}: prompt is empty')

    if not {'zh', 'en'}.issubset(langs):
        errors.append(f'missing bilingual coverage: langs={sorted(str(x) for x in langs)}')
    if not {True, False}.issubset(labels):
        errors.append(f'missing positive or negative samples: labels={sorted(labels)}')

    return {
        'ok': not errors,
        'total': len(samples),
        'zh_count': sum(1 for s in samples if isinstance(s, dict) and s.get('lang') == 'zh'),
        'en_count': sum(1 for s in samples if isinstance(s, dict) and s.get('lang') == 'en'),
        'positive_count': sum(1 for s in samples if isinstance(s, dict) and s.get('expected_trigger') is True),
        'negative_count': sum(1 for s in samples if isinstance(s, dict) and s.get('expected_trigger') is False),
        'errors': errors,
    }


def _check_leakage(cases):
    leaks = []
    for case in cases:
        prompt_cf = str(case.get('prompt') or '').casefold()
        for assertion in case.get('sealed_assertions') or []:
            text = str(assertion or '').strip()
            if text and text.casefold() in prompt_cf:
                leaks.append({'case_id': case.get('id'), 'assertion': text})
    return leaks


def prepare_runs(output_dir, benchmark_path=DEFAULT_BENCHMARK):
    """Create isolated bare/with_wfh arm directories and sealed grader rubric with anti-leakage check."""
    bench = _load_json(benchmark_path)
    cases = bench.get('cases') or []
    leaks = _check_leakage(cases)
    if leaks:
        return {'ok': False, 'error': 'ASSERTION_LEAKAGE', 'leaks': leaks}

    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    grader_rubric = {
        'schema_version': 1,
        'fixture_kind': bench.get('fixture_kind', 'synthetic-offline'),
        'cases': {},
    }
    prepared = []
    for case in cases:
        cid = case['id']
        grader_rubric['cases'][cid] = {
            'title': case.get('title'),
            'pack': case.get('pack'),
            'sealed_assertions': case.get('sealed_assertions') or [],
            'rubric': case.get('rubric') or [],
        }
        for arm in ('bare', 'with_wfh'):
            arm_dir = out / cid / arm
            ws = arm_dir / 'workspace'
            ws.mkdir(parents=True, exist_ok=True)
            atomic_write_text(arm_dir / 'prompt.txt', str(case['prompt']).rstrip() + '\n')
            for rel, content in (case.get('files') or {}).items():
                rel_p = Path(rel)
                if rel_p.is_absolute() or '..' in rel_p.parts:
                    raise ValueError(f'unsafe fixture path: {rel}')
                atomic_write_text(ws / rel_p, str(content))
        prepared.append(cid)

    atomic_write_json(out / 'grader/rubric.json', grader_rubric)
    return {
        'ok': True,
        'output': str(out),
        'fixture_kind': bench.get('fixture_kind', 'synthetic-offline'),
        'cases': prepared,
        'rubric': str(out / 'grader/rubric.json'),
    }


def _strip_arm_markers(text):
    cleaned = re.sub(r'(?mi)^[ \t]*(?:arm|condition|组别)[ \t]*[:：][ \t]*(?:bare|with_wfh|with_skill)\b.*$\n?', '', str(text or ''))
    cleaned = re.sub(r'\b(?:bare|with_wfh|with_skill)\b', '[ARM]', cleaned)
    return cleaned


def blind_pack(runs_dir, output_dir, *, seed=0):
    """Deterministically shuffle bare/with_wfh responses into anonymized A.md/B.md packets."""
    runs = Path(runs_dir).resolve()
    out = Path(output_dir).resolve()
    (out / 'packets').mkdir(parents=True, exist_ok=True)
    rng = random.Random(int(seed))
    blind_key = {
        'schema_version': 1,
        'seed': int(seed),
        'cases': {},
    }
    case_dirs = sorted(
        p for p in runs.iterdir()
        if p.is_dir() and p.name != 'grader' and ((p / 'bare').is_dir() or (p / 'with_wfh').is_dir())
    )
    for cdir in case_dirs:
        order = ['bare', 'with_wfh']
        rng.shuffle(order)
        mapping = {}
        pkt_dir = out / 'packets' / cdir.name
        pkt_dir.mkdir(parents=True, exist_ok=True)
        for label, arm in zip(('A', 'B'), order):
            resp = cdir / arm / 'response.md'
            present = resp.is_file()
            mapping[label] = {'arm': arm, 'present': present}
            if present:
                content = _strip_arm_markers(resp.read_text(encoding='utf-8'))
                atomic_write_text(pkt_dir / f'{label}.md', content)
        blind_key['cases'][cdir.name] = mapping

    atomic_write_json(out / 'blind_key.json', blind_key)
    return {
        'ok': True,
        'output': str(out),
        'seed': int(seed),
        'cases': sorted(blind_key['cases']),
        'blind_key': str(out / 'blind_key.json'),
    }


def _score_arm(arm_dir):
    resp_path = arm_dir / 'response.md'
    meta_path = arm_dir / 'meta.json'
    meta = _load_json(meta_path) if meta_path.is_file() else {}
    if not isinstance(meta, dict):
        meta = {}

    entry = {
        'response_present': resp_path.is_file(),
        'lexical_passed': None,
        'leak_count': None,
        'unexplained_files': [],
        'doctor_ok': None,
        'latency_ms': meta.get('latency_ms') if 'latency_ms' in meta else None,
        'input_tokens': meta.get('input_tokens') if 'input_tokens' in meta else None,
        'output_tokens': meta.get('output_tokens') if 'output_tokens' in meta else None,
        'semantic_score': meta.get('semantic_score') if 'semantic_score' in meta else None,
    }
    if resp_path.is_file():
        text = resp_path.read_text(encoding='utf-8')
        stripped = check_outputs.FILES.sub('', text)
        leaks = check_outputs.INTERNAL_CI.findall(stripped) + check_outputs.INTERNAL_CS.findall(stripped)
        unexplained = []
        for found in check_outputs.FILES.finditer(text):
            ls = max(0, text.rfind('\n', 0, found.start()) + 1)
            le = text.find('\n', found.end())
            if le == -1:
                le = len(text)
            sentence = text[ls:le]
            if not re.search(r'[\u4e00-\u9fff]', sentence):
                unexplained.append(found[0])
        entry['leak_count'] = len(leaks)
        entry['unexplained_files'] = unexplained
        entry['lexical_passed'] = bool(text.strip()) and not leaks and not unexplained

    ws = arm_dir / 'workspace'
    if (ws / '.wfh').is_dir():
        proc = subprocess.run(
            [sys.executable, '-I', str(WFHCTL), 'doctor', str(ws), '--json'],
            capture_output=True, text=True, encoding='utf-8', check=False,
        )
        if proc.stdout.strip().startswith('{'):
            doc = json.loads(proc.stdout)
            entry['doctor_ok'] = bool(doc.get('ok'))
    return entry


def score_runs(runs_dir, output_path=None):
    """Score bare vs with_wfh arms while preserving null for unmeasured metrics (never 0)."""
    runs = Path(runs_dir).resolve()
    cases_report = {}
    for cdir in sorted(
        p for p in runs.iterdir()
        if p.is_dir() and p.name != 'grader' and ((p / 'bare').is_dir() or (p / 'with_wfh').is_dir())
    ):
        cases_report[cdir.name] = {
            'bare': _score_arm(cdir / 'bare'),
            'with_wfh': _score_arm(cdir / 'with_wfh'),
        }

    report = {
        'schema_version': 1,
        'evaluation_kind': 'offline-harness-score',
        'note': 'Unmeasured metrics (latency_ms, input_tokens, output_tokens, semantic_score) stay null, never 0.',
        'cases': cases_report,
    }
    if output_path:
        atomic_write_json(Path(output_path), report)
    return report


def run_citation_bench(bench_path=DEFAULT_CITATION_BENCH, *, output_path=None):
    """Execute wfh_tools.check_citations against the offline mock citation benchmark."""
    bench = _load_json(bench_path)
    entries = bench.get('entries') or []
    by_doi = {wfh_tools.normalize_doi(e['doi']): e for e in entries if e.get('doi')}
    expected_map = {e['key']: e['expected_status'] for e in entries}

    def mock_fetcher(url, headers, timeout):
        for doi, item in by_doi.items():
            encoded = doi.replace('/', '%2F')
            encoded_l = doi.replace('/', '%2f')
            if encoded in url or encoded_l in url:
                if 'api.crossref.org' in url:
                    resp = item.get('mock_crossref') or {'status': 404, 'payload': None}
                    return int(resp['status']), resp.get('payload')
                if 'api.openalex.org' in url:
                    resp = item.get('mock_openalex') or {'status': 404, 'payload': None}
                    return int(resp['status']), resp.get('payload')
        return 404, None

    raw_report = wfh_tools.check_citations(
        [
            {'key': e['key'], 'title': e.get('title', ''), 'author': e.get('author', ''), 'year': e.get('year', ''), 'doi': e.get('doi', '')}
            for e in entries
        ],
        fetcher=mock_fetcher,
    )
    bad_statuses = frozenset({'not_found', 'mismatch', 'retracted'})
    exact_hits = 0
    tp = fp = fn = 0
    rows = []
    for res in raw_report['results']:
        key = res['key']
        exp = expected_map.get(key)
        got = res['status']
        if got == exp:
            exact_hits += 1
        exp_bad = exp in bad_statuses
        got_bad = got in bad_statuses
        if exp_bad and got_bad:
            tp += 1
        elif not exp_bad and got_bad:
            fp += 1
        elif exp_bad and not got_bad:
            fn += 1
        rows.append({'key': key, 'doi': res['doi'], 'expected': exp, 'actual': got, 'match': got == exp})

    total = len(rows)
    accuracy = round(exact_hits / total, 4) if total else None
    precision = round(tp / (tp + fp), 4) if (tp + fp) else None
    recall = round(tp / (tp + fn), 4) if (tp + fn) else None
    report = {
        'schema_version': 1,
        'evaluation_kind': 'offline-mock',
        'scope': raw_report['scope'],
        'total': total,
        'exact_matches': exact_hits,
        'accuracy': accuracy,
        'bad_precision': precision,
        'bad_recall': recall,
        'results': rows,
    }
    if output_path:
        atomic_write_json(Path(output_path), report)
    return report


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_prep = sub.add_parser('prepare', help='Create isolated bare/with_wfh arm fixtures with leakage check')
    p_prep.add_argument('--benchmark', type=Path, default=DEFAULT_BENCHMARK)
    p_prep.add_argument('--output', type=Path, required=True)

    p_bp = sub.add_parser('blind-pack', help='Deterministically shuffle bare/with_wfh into A.md/B.md')
    p_bp.add_argument('--runs', type=Path, required=True)
    p_bp.add_argument('--output', type=Path, required=True)
    p_bp.add_argument('--seed', type=int, default=0)

    p_sc = sub.add_parser('score', help='Score arms keeping unmeasured metrics as null')
    p_sc.add_argument('--runs', type=Path, required=True)
    p_sc.add_argument('--output', type=Path)

    p_tr = sub.add_parser('check-triggers', help='Validate bilingual triggers.json dataset')
    p_tr.add_argument('--triggers', type=Path, default=DEFAULT_TRIGGERS)

    p_cb = sub.add_parser('run-citation-bench', help='Run mock citation benchmark')
    p_cb.add_argument('--bench', type=Path, default=DEFAULT_CITATION_BENCH)
    p_cb.add_argument('--mock', action='store_true', required=True)
    p_cb.add_argument('--output', type=Path)
    p_cb.add_argument('--json', action='store_true')

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd == 'check-triggers':
        res = check_triggers(args.triggers)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res['ok'] else 1
    if args.cmd == 'prepare':
        res = prepare_runs(args.output, args.benchmark)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res['ok'] else 1
    if args.cmd == 'blind-pack':
        res = blind_pack(args.runs, args.output, seed=args.seed)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == 'score':
        res = score_runs(args.runs, args.output)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    res = run_citation_bench(args.bench, output_path=args.output)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res['bad_recall'] == 1.0 and res['accuracy'] == 1.0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
