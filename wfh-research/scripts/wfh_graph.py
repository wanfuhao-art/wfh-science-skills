#!/usr/bin/env python3
"""Live Explore/Confirm & Claim-Evidence lineage graph, impact analysis, and review-prep dossier."""

from collections import deque
import json
from pathlib import Path
import re
import sys

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from wfh_core import (  # noqa: E402
    Markdown,
    STEP_ID,
    evidence_digest,
    make_steps,
    normalize_rel_path,
    open_reopens_from_docs,
    pick,
    readable,
    sources,
    tables,
)
import wfh_tools  # noqa: E402

TABLE_SUFFIXES = frozenset({'.csv', '.tsv', '.xlsx'})
EXCLUDED_ROOT_MD = frozenset({'BRIEF.md', 'FLOW.md', 'TERMS.md', 'README.md'})
SKIP_DRAFT_PREFIXES = ('.wfh/', '.git/', 'runs/', 'experiments/', 'tasks/', 'decisions/')
HEADING_RE = re.compile(r'^(#{1,4})[ \t]+(.+?)[ \t]*$')
MD_LINK_RE = re.compile(r'!?\[[^\]\n]*\]\(([^)\n]+)\)')
BACKTICK_RE = re.compile(r'`([^`\n]+)`')
FENCE_LINE_RE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
REOPEN_ID_RE = re.compile(r'REOPEN-\d+')
MDR_ID_RE = re.compile(r'MDR-\d+')
DECISION_D_RE = re.compile(r'(?<![A-Za-z0-9_])(D\d+)(?![A-Za-z0-9_])')


def _read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _file_kind(rel_posix, draft_set):
    if rel_posix in draft_set:
        return 'draft'
    suffix = Path(rel_posix).suffix.lower()
    if suffix in wfh_tools.FIGURE_SUFFIXES:
        return 'figure'
    if suffix in TABLE_SUFFIXES:
        return 'table'
    return 'file'


def _discover_drafts(ws):
    ws_resolved = ws.resolve()
    drafts = []
    for sub in ('drafts', 'manuscript'):
        folder = ws / sub
        if not folder.is_dir() or not folder.resolve().is_relative_to(ws_resolved):
            continue
        for md in sorted(folder.rglob('*.md')):
            if not md.is_file() or not md.resolve().is_relative_to(ws_resolved):
                continue
            rel = md.relative_to(ws).as_posix()
            if not rel.startswith(SKIP_DRAFT_PREFIXES):
                drafts.append(rel)
    for md in sorted(ws.glob('*.md')):
        if not md.is_file() or not md.resolve().is_relative_to(ws_resolved):
            continue
        if md.name in EXCLUDED_ROOT_MD:
            continue
        drafts.append(md.relative_to(ws).as_posix())
    return sorted(set(drafts))


def _ensure_file_node(ws, nodes, rel, draft_set, *, track='confirm', extra=None):
    nid = f'file:{rel}'
    target_path = ws / rel
    exists = target_path.exists()
    is_dir = target_path.is_dir()
    kind = _file_kind(rel, draft_set)
    has_sidecar = False
    if kind == 'figure' and exists and target_path.is_file():
        has_sidecar = target_path.with_name(target_path.name + '.meta.json').is_file()
    if nid not in nodes:
        nodes[nid] = {
            'id': nid,
            'kind': kind,
            'label': rel,
            'path': rel,
            'track': track,
            'exists': exists,
            'is_dir': is_dir,
            'stale': False,
            'stale_reasons': [],
            'has_sidecar': has_sidecar if kind == 'figure' else None,
        }
    elif track == 'confirm':
        nodes[nid]['track'] = 'confirm'
    if extra:
        nodes[nid].update(extra)
    return nid


def _add_edge(edge_set, source, target, relation):
    if source and target and source != target:
        edge_set.add((source, target, relation))


def _check_digest(ws, rel, expected_hex, expected_by, changed_seen, changed_files, nodes, draft_set):
    nid = _ensure_file_node(ws, nodes, rel, draft_set)
    reason = None
    if not isinstance(expected_hex, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_hex):
        reason = 'invalid_digest'
    else:
        try:
            current = evidence_digest(ws, rel)
        except (OSError, ValueError) as exc:
            reason = str(exc)
        else:
            if current != expected_hex:
                reason = 'sha256_mismatch'
    if reason:
        nodes[nid]['stale'] = True
        msg = f'{expected_by}: {reason}'
        if msg not in nodes[nid]['stale_reasons']:
            nodes[nid]['stale_reasons'].append(msg)
        sig = (rel, expected_by, reason)
        if sig not in changed_seen:
            changed_seen.add(sig)
            changed_files.append({
                'path': rel,
                'node_id': nid,
                'expected_by': expected_by,
                'reason': reason,
            })


def _parse_ledger_claims(brief_doc):
    claims = {}
    if brief_doc is None:
        return claims
    section = brief_doc.section('主张清单', 'Claim Ledger', '主张账本')
    rows = tables(section, '主张') or tables(section, '证据状态') or tables(section, '#') or tables(section, 'ID')
    for row in rows:
        raw_id = readable(pick(row, '#', 'ID', '编号'))
        match = wfh_tools.CLAIM_ID_RE.search(raw_id)
        if not match:
            continue
        cid = match[1]
        claims[cid] = {
            'id': cid,
            'statement': readable(pick(row, '主张', 'Claim', '表述')),
            'evidence_state': readable(pick(row, '证据状态', '状态', 'Status')),
            'evidence_source': pick(row, '证据来源', '来源', 'Source'),
            'trace': pick(row, '溯源', 'Trace', '来源决定'),
        }
    if not claims and section:
        for line in section.splitlines():
            match = wfh_tools.CLAIM_ID_RE.search(line)
            if match:
                cid = match[1]
                claims.setdefault(cid, {
                    'id': cid,
                    'statement': line.strip().lstrip('-* ').strip()[:200],
                    'evidence_state': '',
                    'evidence_source': '',
                    'trace': '',
                })
    return claims


def _scan_draft(ws, rel, known_files, nodes, edge_set, draft_index, draft_set):
    draft_nid = _ensure_file_node(ws, nodes, rel, draft_set, track='confirm')
    path = ws / rel
    try:
        text = path.read_text(encoding='utf-8-sig')
    except (OSError, UnicodeDecodeError):
        return
    basename_map = {}
    for f_rel in known_files:
        basename_map.setdefault(Path(f_rel).name, []).append(f_rel)

    current_heading = ''
    in_fence = False
    fence_char = ''
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        fm = FENCE_LINE_RE.match(line)
        if fm:
            marker = fm[1]
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
            elif marker[0] == fence_char:
                in_fence = False
            continue
        if in_fence or not stripped:
            continue
        hm = HEADING_RE.match(line)
        if hm:
            current_heading = hm[2].strip()
            continue

        targets = []
        seen_t = set()

        def note(tid, edge_rel=None):
            if tid == draft_nid:
                return
            if tid not in seen_t:
                seen_t.add(tid)
                targets.append(tid)
            if edge_rel:
                _add_edge(edge_set, tid, draft_nid, edge_rel)

        # Claims referenced in prose
        for cm in wfh_tools.CLAIM_REF_RE.finditer(line):
            cid = cm[1]
            cnid = f'claim:{cid}'
            if cnid not in nodes:
                nodes[cnid] = {
                    'id': cnid, 'kind': 'claim', 'label': cid,
                    'track': 'confirm', 'status': 'undeclared', 'statement': '',
                }
            note(cnid, 'referenced_in')

        # Citations
        for key in wfh_tools.extract_citation_keys(line):
            cit_nid = f'citation:{key}'
            if cit_nid not in nodes:
                nodes[cit_nid] = {
                    'id': cit_nid, 'kind': 'citation', 'label': f'@{key}',
                    'key': key, 'track': 'confirm',
                }
            note(cit_nid, 'cited_in')

        # Explicit Markdown links/images
        for raw_target in MD_LINK_RE.findall(line):
            target_part = raw_target.strip().strip('<>').partition('#')[0]
            if not target_part or re.match(r'^[a-zA-Z][\w+.-]*:', target_part):
                continue
            norm, err, _ = normalize_rel_path(ws, target_part)
            if not err and norm and (norm in known_files or (ws / norm).is_file()):
                fnid = _ensure_file_node(ws, nodes, norm, draft_set)
                note(fnid, 'embedded_in')

        # Backtick tokens referencing known files
        for tok in BACKTICK_RE.findall(line):
            norm, err, _ = normalize_rel_path(ws, tok)
            if not err and norm and norm in known_files:
                fnid = _ensure_file_node(ws, nodes, norm, draft_set)
                note(fnid, 'embedded_in')

        # Plain mentions of known relative paths or unique basenames
        for f_rel in known_files:
            if f_rel == rel:
                continue
            if f_rel in line:
                fnid = _ensure_file_node(ws, nodes, f_rel, draft_set)
                note(fnid, 'embedded_in')
        for bname, rels in basename_map.items():
            if len(rels) == 1 and rels[0] != rel and len(bname) >= 5 and bname in line:
                fnid = _ensure_file_node(ws, nodes, rels[0], draft_set)
                note(fnid, 'embedded_in')

        if targets:
            draft_index.append({
                'draft': rel,
                'node_id': draft_nid,
                'heading': current_heading,
                'line': lineno,
                'targets': targets,
                'snippet': stripped[:160],
            })


def _discover_figures(ws):
    ws_resolved = ws.resolve()
    skip_dirs = {'.wfh', '.git', 'runs', '__pycache__', 'node_modules'}
    figures = []
    for path in sorted(ws.rglob('*')):
        if not path.is_file():
            continue
        if path.suffix.lower() not in wfh_tools.FIGURE_SUFFIXES:
            continue
        if not path.resolve().is_relative_to(ws_resolved):
            continue
        rel_parts = path.relative_to(ws).parts
        if any(part in skip_dirs for part in rel_parts[:-1]):
            continue
        figures.append(path.relative_to(ws).as_posix())
    return figures


def build_graph(root):
    """Build deterministic Explore/Confirm & Claim-Evidence lineage graph."""
    ws = Path(root).resolve()
    nodes = {}
    edge_set = set()
    changed_files = []
    changed_seen = set()
    draft_index = []

    draft_list = _discover_drafts(ws)
    draft_set = set(draft_list)
    for rel in draft_list:
        _ensure_file_node(ws, nodes, rel, draft_set, track='confirm')
    for fig_rel in _discover_figures(ws):
        _ensure_file_node(ws, nodes, fig_rel, draft_set, track='explore')

    raw_sources = sources(ws)
    docs = {}
    for rel, content in raw_sources.items():
        try:
            docs[rel] = Markdown(content.decode('utf-8-sig'))
        except (UnicodeDecodeError, ValueError):
            continue

    flow_doc = docs.get('FLOW.md')
    is_derived = False
    if flow_doc is not None:
        from wfh_core import GENERATED_FLOW_MARKER
        is_derived = flow_doc.raw_body.lstrip('\ufeff').startswith(GENERATED_FLOW_MARKER)
    steps, _ = make_steps(ws, docs, flow=None if (is_derived or flow_doc is None) else flow_doc)

    # 1. Experiments (Explore track)
    exp_dir = ws / 'experiments'
    if exp_dir.is_dir():
        for meta_path in sorted(exp_dir.glob('E*/meta.json')):
            meta = _read_json(meta_path)
            if not isinstance(meta, dict):
                continue
            eid = str(meta.get('id') or meta_path.parent.name.split('-', 1)[0])
            promoted = meta.get('promoted_to') if isinstance(meta.get('promoted_to'), dict) else None
            enid = f'exp:{eid}'
            nodes[enid] = {
                'id': enid,
                'kind': 'experiment',
                'label': f'{eid} {meta.get("title") or ""}'.strip(),
                'exp_id': eid,
                'title': str(meta.get('title') or ''),
                'hypothesis': str(meta.get('hypothesis') or ''),
                'track': 'explore',
                'status': 'promoted' if promoted else 'exploratory',
                'promoted_to': promoted,
                'path': meta_path.parent.relative_to(ws).as_posix(),
            }
            if promoted:
                if promoted.get('task'):
                    _add_edge(edge_set, enid, f'task:{promoted["task"]}', 'promoted_to_task')
                if promoted.get('claim'):
                    cid = str(promoted['claim'])
                    cnid = f'claim:{cid}'
                    nodes.setdefault(cnid, {
                        'id': cnid, 'kind': 'claim', 'label': cid,
                        'track': 'confirm', 'status': 'declared', 'statement': '',
                    })
                    _add_edge(edge_set, enid, cnid, 'promoted_to_claim')

    # 2. Runs and Loops
    output_dirs = set()
    input_dirs = set()
    runs_dir = ws / 'runs'
    if runs_dir.is_dir():
        for manifest_path in sorted(runs_dir.glob('RUN-*/run-manifest.json')):
            data = _read_json(manifest_path)
            if not isinstance(data, dict):
                continue
            rid = str(data.get('run_id') or manifest_path.parent.name.split('-', 2)[0])
            task_id = data.get('task') or None
            exp_id = data.get('experiment') or None
            track = 'confirm' if task_id else 'explore'
            rnid = f'run:{rid}'
            manifest_rel = manifest_path.relative_to(ws).as_posix()
            nodes[rnid] = {
                'id': rnid,
                'kind': 'run',
                'label': f'{rid} (exit={data.get("exit_code")})',
                'run_id': rid,
                'task': task_id,
                'experiment': exp_id,
                'exit_code': data.get('exit_code'),
                'timed_out': bool(data.get('timed_out', False)),
                'duration_seconds': data.get('duration_seconds'),
                'track': track,
                'manifest': manifest_rel,
            }
            if exp_id:
                _add_edge(edge_set, f'exp:{exp_id}', rnid, 'ran_in')
            if task_id:
                _add_edge(edge_set, rnid, f'task:{task_id}', 'recorded_for')
            for inp, digest in (data.get('inputs') or {}).items():
                fnid = _ensure_file_node(ws, nodes, inp, draft_set, track=track)
                if (ws / inp).is_dir():
                    input_dirs.add(inp)
                _add_edge(edge_set, fnid, rnid, 'consumes')
                _check_digest(ws, inp, digest, rnid, changed_seen, changed_files, nodes, draft_set)
            for out, digest in (data.get('outputs') or {}).items():
                fnid = _ensure_file_node(ws, nodes, out, draft_set, track=track)
                if (ws / out).is_dir():
                    output_dirs.add(out)
                _add_edge(edge_set, rnid, fnid, 'produces')
                _check_digest(ws, out, digest, rnid, changed_seen, changed_files, nodes, draft_set)

        for loop_path in sorted(runs_dir.glob('LOOP-*/loop-manifest.json')):
            data = _read_json(loop_path)
            if not isinstance(data, dict):
                continue
            lid = str(data.get('loop_id') or loop_path.parent.name)
            task_id = data.get('task') or None
            exp_id = data.get('experiment') or None
            track = 'confirm' if task_id else 'explore'
            lnid = f'loop:{lid}'
            nodes[lnid] = {
                'id': lnid,
                'kind': 'loop',
                'label': f'{lid} ({data.get("stop_reason") or "running"})',
                'loop_id': lid,
                'task': task_id,
                'experiment': exp_id,
                'completed_iters': data.get('completed_iters'),
                'max_iter': data.get('max_iter'),
                'stop_reason': data.get('stop_reason'),
                'converged': bool(data.get('converged', False)),
                'best_iter': data.get('best_iter'),
                'best_metric': data.get('best_metric'),
                'track': track,
                'manifest': loop_path.relative_to(ws).as_posix(),
            }
            if exp_id:
                _add_edge(edge_set, f'exp:{exp_id}', lnid, 'ran_in')
            if task_id:
                _add_edge(edge_set, lnid, f'task:{task_id}', 'recorded_for')
            for item in data.get('iterations') or []:
                if isinstance(item, dict) and item.get('run_id'):
                    _add_edge(edge_set, lnid, f'run:{item["run_id"]}', 'iteration')

    # 3. Tasks (Confirm track)
    for step in steps:
        tid = step['id']
        tnid = f'task:{tid}'
        path = step['path']
        doc = docs.get(path) if path else None
        fm = doc.frontmatter if doc is not None else {}
        nodes[tnid] = {
            'id': tnid,
            'kind': 'task',
            'label': f'{tid} {step["title"]}',
            'task_id': tid,
            'title': step['title'],
            'status': step['status'],
            'stage': step['stage'],
            'task_kind': step['kind'],
            'path': path,
            'track': 'confirm',
            'evidence_state': step['evidence_state'],
            'evidence_gaps': list(step['evidence_gaps']),
        }
        for dep in STEP_ID.findall(step['deps']):
            if dep != tid:
                _add_edge(edge_set, f'task:{dep}', tnid, 'blocks')
        fm_inputs = fm.get('inputs') if isinstance(fm.get('inputs'), list) else []
        for raw_inp in fm_inputs:
            norm, err, _ = normalize_rel_path(ws, str(raw_inp))
            if not err and norm:
                fnid = _ensure_file_node(ws, nodes, norm, draft_set, track='confirm')
                if (ws / norm).is_dir():
                    input_dirs.add(norm)
                _add_edge(edge_set, fnid, tnid, 'input_to')
        fm_outputs = fm.get('outputs') if isinstance(fm.get('outputs'), list) else []
        for raw_out in fm_outputs:
            norm, err, _ = normalize_rel_path(ws, str(raw_out))
            if not err and norm and norm != path:
                fnid = _ensure_file_node(ws, nodes, norm, draft_set, track='confirm')
                if (ws / norm).is_dir():
                    output_dirs.add(norm)
                _add_edge(edge_set, tnid, fnid, 'produces')
        for run_ref in (fm.get('runs') or []):
            if isinstance(run_ref, dict) and run_ref.get('run_id'):
                _add_edge(edge_set, f'run:{run_ref["run_id"]}', tnid, 'recorded_for')
        claim_val = str(fm.get('claim') or '')
        for cid in wfh_tools.CLAIM_ID_RE.findall(claim_val):
            cnid = f'claim:{cid}'
            nodes.setdefault(cnid, {
                'id': cnid, 'kind': 'claim', 'label': cid,
                'track': 'confirm', 'status': step['status'], 'statement': step['title'],
            })
            _add_edge(edge_set, tnid, cnid, 'tests_claim')
        ev = fm.get('evidence_versions')
        if isinstance(ev, dict):
            for ev_rel, digest in ev.items():
                _check_digest(ws, ev_rel, digest, tnid, changed_seen, changed_files, nodes, draft_set)

    # 4. Claims from BRIEF.md
    ledger_claims = _parse_ledger_claims(docs.get('BRIEF.md'))
    for cid, info in ledger_claims.items():
        cnid = f'claim:{cid}'
        if cnid not in nodes:
            nodes[cnid] = {
                'id': cnid, 'kind': 'claim', 'label': f'{cid} {info["statement"][:40]}'.strip(),
                'claim_id': cid, 'track': 'confirm',
                'status': info['evidence_state'] or 'declared',
                'statement': info['statement'],
            }
        else:
            nodes[cnid]['claim_id'] = cid
            if info['statement']:
                nodes[cnid]['statement'] = info['statement']
                nodes[cnid]['label'] = f'{cid} {info["statement"][:40]}'.strip()
            if info['evidence_state']:
                nodes[cnid]['status'] = info['evidence_state']
        src_text = info.get('evidence_source') or ''
        tokens = re.findall(r'`([^`\n]+)`', src_text) or re.split(r'[、，,；;\s]+', src_text)
        for tok in tokens:
            norm, err, _ = normalize_rel_path(ws, tok)
            if not err and norm and ((ws / norm).exists() or f'file:{norm}' in nodes):
                fnid = _ensure_file_node(ws, nodes, norm, draft_set, track='confirm')
                _add_edge(edge_set, fnid, cnid, 'claim_evidence')
        trace_text = info.get('trace') or ''
        for did in DECISION_D_RE.findall(trace_text):
            dnid = f'decision:{did}'
            if dnid in nodes:
                _add_edge(edge_set, dnid, cnid, 'governs')
        for mid in MDR_ID_RE.findall(trace_text):
            _add_edge(edge_set, f'decision:{mid}', cnid, 'governs')
        for eid in re.findall(r'\bE\d{2,}\b', trace_text):
            if f'exp:{eid}' in nodes:
                _add_edge(edge_set, f'exp:{eid}', cnid, 'promoted_to_claim')

    # 5. Decisions (MDR, REOPEN, LEDGER)
    for rel, doc in sorted(docs.items()):
        if rel.startswith('decisions/MDR-'):
            match = MDR_ID_RE.search(Path(rel).name)
            did = match[0] if match else Path(rel).stem
            dnid = f'decision:{did}'
            nodes[dnid] = {
                'id': dnid, 'kind': 'decision', 'label': readable(doc.title) or did,
                'decision_id': did, 'decision_type': 'MDR',
                'status': readable(pick(doc.meta, '状态', 'Status')) or 'recorded',
                'path': rel, 'track': 'confirm',
            }
        elif rel.startswith('decisions/REOPEN-'):
            match = REOPEN_ID_RE.search(Path(rel).name)
            did = match[0] if match else Path(rel).stem
            dnid = f'decision:{did}'
            st = readable(pick(doc.meta, '状态', 'Status')).casefold() or 'open'
            nodes[dnid] = {
                'id': dnid, 'kind': 'decision', 'label': readable(doc.title) or did,
                'decision_id': did, 'decision_type': 'REOPEN',
                'status': st, 'classification': readable(pick(doc.meta, '分类')),
                'path': rel, 'track': 'confirm',
            }
            src_task = pick(doc.meta, '来源任务', 'Source task')
            for tid in STEP_ID.findall(src_task):
                _add_edge(edge_set, dnid, f'task:{tid}', 'reopens')
            affected_text = pick(doc.meta, '受影响', 'Affected') + '\n' + doc.section('受影响范围', '受影响')
            for tid in STEP_ID.findall(affected_text):
                _add_edge(edge_set, dnid, f'task:{tid}', 'reopens')
            for cid in wfh_tools.CLAIM_ID_RE.findall(affected_text):
                _add_edge(edge_set, dnid, f'claim:{cid}', 'reopens')
        elif rel == 'decisions/LEDGER.md':
            for row in tables(doc.text, '决策') or tables(doc.text, 'ID') or tables(doc.text, '编号'):
                raw_id = readable(pick(row, 'ID', '编号', '#'))
                dm = DECISION_D_RE.search(raw_id)
                if not dm:
                    continue
                did = dm[1]
                dnid = f'decision:{did}'
                nodes.setdefault(dnid, {
                    'id': dnid, 'kind': 'decision',
                    'label': f'{did} {readable(pick(row, "决策", "标题", "决定"))}'.strip(),
                    'decision_id': did, 'decision_type': 'LEDGER',
                    'status': readable(pick(row, '状态', 'Status')) or 'recorded',
                    'path': rel, 'track': 'confirm',
                })

    # Re-link claim traces now that all decision nodes are loaded
    for cid, info in ledger_claims.items():
        cnid = f'claim:{cid}'
        trace_text = info.get('trace') or ''
        for did in DECISION_D_RE.findall(trace_text):
            if f'decision:{did}' in nodes:
                _add_edge(edge_set, f'decision:{did}', cnid, 'governs')
        for mid in MDR_ID_RE.findall(trace_text):
            if f'decision:{mid}' in nodes:
                _add_edge(edge_set, f'decision:{mid}', cnid, 'governs')

    # Directory containment edges
    file_rels = [n['path'] for n in nodes.values() if n['kind'] in ('file', 'figure', 'table', 'draft') and n.get('path')]
    for d_rel in sorted(output_dirs):
        prefix = d_rel.rstrip('/') + '/'
        for child_rel in file_rels:
            if child_rel.startswith(prefix):
                _add_edge(edge_set, f'file:{d_rel}', f'file:{child_rel}', 'contains')
    for d_rel in sorted(input_dirs):
        prefix = d_rel.rstrip('/') + '/'
        for child_rel in file_rels:
            if child_rel.startswith(prefix):
                _add_edge(edge_set, f'file:{child_rel}', f'file:{d_rel}', 'member_of')

    # 6. Scan drafts for citations, claims, and embedded files
    known_files = sorted(set(file_rels))
    for d_rel in draft_list:
        _scan_draft(ws, d_rel, known_files, nodes, edge_set, draft_index, draft_set)

    # Ensure every edge endpoint exists minimally (in case a task references an absent decision/run/task)
    for src, dst, _ in list(edge_set):
        for nid in (src, dst):
            if nid not in nodes:
                prefix, _, rest = nid.partition(':')
                nodes[nid] = {
                    'id': nid,
                    'kind': prefix if prefix in ('task', 'claim', 'run', 'loop', 'experiment', 'decision', 'citation') else 'file',
                    'label': rest or nid,
                    'track': 'explore' if prefix == 'exp' else 'confirm',
                }

    sorted_nodes = [nodes[k] for k in sorted(nodes)]
    sorted_edges = [
        {'source': s, 'target': t, 'relation': r}
        for s, t, r in sorted(edge_set)
    ]
    kind_counts = {}
    for node in sorted_nodes:
        k = node['kind']
        kind_counts[k] = kind_counts.get(k, 0) + 1

    return {
        'schema_version': 1,
        'workspace': str(ws),
        'nodes': sorted_nodes,
        'edges': sorted_edges,
        'changed_files': changed_files,
        'draft_index': draft_index,
        'summary': {
            'node_count': len(sorted_nodes),
            'edge_count': len(sorted_edges),
            'changed_count': len(changed_files),
            'kinds': kind_counts,
        },
        '_open_reopens': open_reopens_from_docs(docs),
    }


def resolve_node_id(graph, raw):
    """Resolve canonical ID or shorthand (path, T01, C1, RUN-0001, E01, etc.) to node ID."""
    target = str(raw or '').strip()
    if not target:
        raise ValueError('目标节点为空')
    node_map = {n['id']: n for n in graph.get('nodes') or []}
    if target in node_map:
        return target
    cleaned = target.replace('\\', '/')
    if cleaned.startswith('./'):
        cleaned = cleaned[2:]
    if cleaned.startswith('draft:'):
        cand = 'file:' + cleaned[len('draft:'):].lstrip('./')
        if cand in node_map:
            return cand
    if cleaned.startswith('experiment:'):
        cand = 'exp:' + cleaned[len('experiment:'):]
        if cand in node_map:
            return cand
    for prefix in ('file:', 'task:', 'claim:', 'run:', 'loop:', 'exp:', 'decision:', 'citation:'):
        cand = prefix + cleaned
        if cand in node_map:
            return cand
    # Unique basename match for files/drafts/figures/tables
    matches = [
        n['id'] for n in node_map.values()
        if n.get('path') and Path(n['path']).name == cleaned
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(f'目标名称不唯一：{raw}（匹配：{", ".join(sorted(matches))}）')
    # Case-insensitive citation or ID match
    lower = cleaned.lstrip('@').casefold()
    ci_matches = [
        nid for nid, n in node_map.items()
        if nid.casefold() == lower
        or str(n.get('key') or '').casefold() == lower
        or str(n.get('task_id') or '').casefold() == lower
        or str(n.get('claim_id') or '').casefold() == lower
        or str(n.get('run_id') or '').casefold() == lower
        or str(n.get('loop_id') or '').casefold() == lower
        or str(n.get('exp_id') or '').casefold() == lower
        or str(n.get('decision_id') or '').casefold() == lower
    ]
    if len(ci_matches) == 1:
        return ci_matches[0]
    raise ValueError(f'图谱中找不到目标节点：{raw}')


def compute_impact(root, targets=(), *, include_changed=False, graph=None):
    """Compute cycle-safe forward/backward blast radius and affected draft paragraphs."""
    g = graph if graph is not None else build_graph(root)
    node_map = {n['id']: n for n in g['nodes']}
    fwd = {nid: [] for nid in node_map}
    bwd = {nid: [] for nid in node_map}
    for edge in g['edges']:
        s, t = edge['source'], edge['target']
        if s in fwd and t in bwd:
            fwd[s].append(t)
            bwd[t].append(s)
    for adj in (fwd, bwd):
        for nid in adj:
            adj[nid].sort()

    seeds = []
    seed_set = set()
    for raw in targets or ():
        nid = resolve_node_id(g, raw)
        if nid not in seed_set:
            seed_set.add(nid)
            seeds.append(nid)
    if include_changed:
        for ch in g.get('changed_files') or []:
            nid = ch['node_id']
            if nid not in seed_set and nid in node_map:
                seed_set.add(nid)
                seeds.append(nid)

    paths = {}
    queue = deque()
    for seed in seeds:
        paths[seed] = [seed]
        queue.append(seed)
    while queue:
        curr = queue.popleft()
        for nxt in fwd.get(curr, ()):
            if nxt not in paths:
                paths[nxt] = paths[curr] + [nxt]
                queue.append(nxt)
    downstream_ids = sorted(nid for nid in paths if nid not in seed_set)

    up_visited = set(seeds)
    up_queue = deque(seeds)
    while up_queue:
        curr = up_queue.popleft()
        for prev in bwd.get(curr, ()):
            if prev not in up_visited:
                up_visited.add(prev)
                up_queue.append(prev)
    upstream_ids = sorted(nid for nid in up_visited if nid not in seed_set)

    buckets = {
        'files': [],
        'figures': [],
        'tables': [],
        'runs': [],
        'loops': [],
        'experiments': [],
        'tasks': [],
        'claims': [],
        'drafts': [],
        'decisions': [],
    }
    kind_to_bucket = {
        'file': 'files',
        'figure': 'figures',
        'table': 'tables',
        'run': 'runs',
        'loop': 'loops',
        'experiment': 'experiments',
        'task': 'tasks',
        'claim': 'claims',
        'draft': 'drafts',
        'decision': 'decisions',
    }
    for nid in downstream_ids:
        node = node_map[nid]
        bucket = kind_to_bucket.get(node.get('kind'))
        if bucket:
            buckets[bucket].append(nid)

    impacted_set = seed_set | set(downstream_ids)
    draft_sections = []
    for entry in g.get('draft_index') or []:
        matched = [t for t in entry['targets'] if t in impacted_set]
        if matched:
            draft_sections.append({
                'draft': entry['draft'],
                'heading': entry['heading'],
                'line': entry['line'],
                'matched': matched,
                'snippet': entry['snippet'],
            })

    return {
        'seeds': seeds,
        'changed_files': list(g.get('changed_files') or []),
        'downstream': buckets,
        'upstream': upstream_ids,
        'paths': {k: paths[k] for k in sorted(paths) if k not in seed_set},
        'draft_sections': draft_sections,
        'summary': {
            'seed_count': len(seeds),
            'downstream_count': len(downstream_ids),
            'upstream_count': len(upstream_ids),
            'draft_section_count': len(draft_sections),
        },
    }


def _mermaid_label(text):
    cleaned = re.sub(r'[<>"\r\n]+', ' ', str(text or '')).strip()
    return cleaned[:70]


def export_mermaid(graph):
    """Render lineage graph as a Mermaid flowchart LR grouped into Explore and Confirm subgraphs."""
    id_map = {}
    for idx, node in enumerate(graph.get('nodes') or []):
        id_map[node['id']] = f'N{idx}'
    explore_lines = []
    confirm_lines = []
    for node in graph.get('nodes') or []:
        mid = id_map[node['id']]
        label = _mermaid_label(f'{node["kind"]}: {node["label"]}')
        line = f'    {mid}["{label}"]'
        if node.get('track') == 'explore':
            explore_lines.append(line)
        else:
            confirm_lines.append(line)

    lines = ['flowchart LR']
    if explore_lines:
        lines.append('  subgraph Explore["Explore (探索轨)"]')
        lines.extend(explore_lines)
        lines.append('  end')
    if confirm_lines:
        lines.append('  subgraph Confirm["Confirm (确证轨)"]')
        lines.extend(confirm_lines)
        lines.append('  end')
    for edge in graph.get('edges') or []:
        src = id_map.get(edge['source'])
        dst = id_map.get(edge['target'])
        if src and dst:
            rel = _mermaid_label(edge['relation'])
            lines.append(f'  {src} -->|{rel}| {dst}')
    return '\n'.join(lines) + '\n'


def public_graph(graph):
    return {k: v for k, v in graph.items() if not k.startswith('_')}


def build_review_prep(root, *, target=None, pack_names=(), verified_report=None, doctor_report=None):
    """Assemble read-only adversarial dossier for wfh-reviewer2."""
    import wfh_packs

    ws = Path(root).resolve()
    graph = build_graph(ws)
    impact = compute_impact(ws, include_changed=True, graph=graph)

    if doctor_report is None:
        import wfhctl
        doctor_report = wfhctl.doctor_check(ws)

    config = _read_json(ws / '.wfh/config.json', {}) or {}
    active_pack_names = sorted(set((config.get('packs') or []) + list(pack_names or ())))
    loaded_packs = []
    for pname in active_pack_names:
        try:
            pdata = wfh_packs.load_pack(pname)
        except (OSError, ValueError):
            continue
        loaded_packs.append({
            'name': pdata['name'],
            'title': pdata['title'],
            'required_reporting_fields': pdata['required_reporting_fields'],
            'reviewer2_traps': pdata['reviewer2_traps'],
        })

    unpromoted = [
        {
            'id': n['exp_id'],
            'title': n['title'],
            'hypothesis': n['hypothesis'],
            'path': n['path'],
        }
        for n in graph['nodes']
        if n['kind'] == 'experiment' and n.get('status') == 'exploratory'
    ]
    missing_sidecars = [
        n['path'] for n in graph['nodes']
        if n['kind'] == 'figure' and n.get('exists') and not n.get('has_sidecar')
    ]
    target_draft_check = None
    if target:
        target_draft_check = wfh_tools.draft_check(
            ws,
            target,
            verified_report=verified_report,
        )

    priority_findings = []
    if graph['changed_files']:
        priority_findings.append(f'发现 {len(graph["changed_files"])} 处输入或证据版本已变更/缺失，影响下游 {impact["summary"]["downstream_count"]} 个节点。')
    if missing_sidecars:
        priority_findings.append(f'发现 {len(missing_sidecars)} 张图缺少 .meta.json 溯源 sidecar：{", ".join(missing_sidecars[:5])}')
    if unpromoted:
        priority_findings.append(f'存在 {len(unpromoted)} 条未晋升探索记录（exploratory），不得作为正式确证主张引用。')
    if graph.get('_open_reopens'):
        priority_findings.append(f'存在 {len(graph["_open_reopens"])} 个未关闭回环包（REOPEN）。')
    if target_draft_check and not target_draft_check['ok']:
        priority_findings.append(f'目标草稿 {target_draft_check["draft"]} 有 {len(target_draft_check["errors"])} 项门控错误。')

    return {
        'workspace': str(ws),
        'scope_note': wfh_tools.SCOPE_DISCLAIMER,
        'doctor': doctor_report,
        'graph_summary': graph['summary'],
        'changed_files': graph['changed_files'],
        'impact': impact,
        'unpromoted_experiments': unpromoted,
        'missing_figure_sidecars': missing_sidecars,
        'open_reopens': list(graph.get('_open_reopens') or []),
        'packs': loaded_packs,
        'target_draft_check': target_draft_check,
        'priority_findings': priority_findings,
    }
