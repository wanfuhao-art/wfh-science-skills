#!/usr/bin/env python3
"""Deterministic CLI kernel for wfh-science-skills workspaces (Python 3.9+ stdlib)."""

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from wfh_core import (  # noqa: E402
    GENERATED_FLOW_MARKER,
    Markdown,
    RESULT_FIELD,
    STAGES,
    STEP_FILE,
    STEP_ID,
    STEP_STAGES,
    VALID_STATUSES,
    atomic_write_json,
    atomic_write_text,
    canonical_cli_path,
    check_completion,
    evaluate_scope,
    evidence_digest,
    evidence_path,
    load_pending,
    make_steps,
    open_reopens_from_docs,
    output_paths,
    pick,
    readable,
    render_frontmatter,
    slugify,
    sources,
    workspace_rev,
)
import wfh_graph  # noqa: E402
import wfh_packs  # noqa: E402
import wfh_tools  # noqa: E402
import wfh_workbench  # noqa: E402


RESULT_TO_STATUS = {
    'complete': 'done',
    'partial': 'doing',
    'blocked': 'blocked',
    'dropped': 'dropped',
}


class KernelError(Exception):
    def __init__(self, code, message, exit_code=1, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.details = details or {}


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _today():
    return date.today().isoformat()


def _split_list(values):
    items = []
    for raw in values or ():
        for part in str(raw).split(','):
            cleaned = part.strip()
            if cleaned and cleaned not in ('—', '-'):
                items.append(cleaned)
    return list(dict.fromkeys(items))


def _lock_path(root, task=None):
    name = f'task-{task}.lock' if task else 'workspace.lock'
    return root / '.wfh/locks' / name


def _read_lock(path):
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {'raw': data}
    except (OSError, ValueError):
        return {'corrupt': True}


def acquire_lock(root, *, task=None, owner='wfhctl', ttl=1800):
    lock_file = _lock_path(root, task)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    now = time.time()
    payload = {
        'owner': owner,
        'pid': os.getpid(),
        'host': socket.gethostname(),
        'task': task,
        'created_at': _now_iso(),
        'expires_at': now + max(1, int(ttl)),
    }
    encoded = (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    for attempt in range(2):
        try:
            fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            existing = _read_lock(lock_file)
            expires = existing.get('expires_at') if isinstance(existing, dict) else None
            if attempt == 0 and isinstance(expires, (int, float)) and now > expires:
                stale = lock_file.with_name(f'{lock_file.name}.stale.{os.getpid()}.{int(now * 1000)}')
                try:
                    os.replace(lock_file, stale)
                    stale.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            raise KernelError('LOCK_HELD', f'锁已被占用：{lock_file.name}', exit_code=2,
                              details={'lock': existing})
        try:
            os.write(fd, encoded)
            os.fsync(fd)
        finally:
            os.close(fd)
        return payload
    raise KernelError('LOCK_HELD', f'锁已被占用：{lock_file.name}', exit_code=2)


def release_lock(root, *, task=None, owner=None):
    lock_file = _lock_path(root, task)
    if not lock_file.exists():
        return {'released': False, 'reason': 'lock not present'}
    if owner is not None:
        existing = _read_lock(lock_file) or {}
        if existing.get('owner') != owner:
            raise KernelError(
                'LOCK_HELD',
                f'锁持有者不匹配（当前：{existing.get("owner")}，请求：{owner}）',
                exit_code=2,
                details={'lock': existing},
            )
    lock_file.unlink(missing_ok=True)
    return {'released': True, 'lock': lock_file.name}


def list_locks(root):
    lock_dir = root / '.wfh/locks'
    if not lock_dir.is_dir():
        return []
    now = time.time()
    result = []
    for path in sorted(lock_dir.glob('*.lock')):
        data = _read_lock(path) or {}
        expires = data.get('expires_at')
        data['file'] = path.name
        data['expired'] = isinstance(expires, (int, float)) and now > expires
        result.append(data)
    return result


@contextmanager
def workspace_guard(root, expected_rev=None, owner=None):
    holder = owner or f'wfhctl:{os.getpid()}:{int(time.time() * 1000)}'
    acquire_lock(root, owner=holder, ttl=120)
    try:
        if expected_rev is not None:
            actual = workspace_rev(root)
            if actual != expected_rev:
                raise KernelError(
                    'STATE_CHANGED',
                    f'工作区版本已变化（期望 {expected_rev[:12]}，当前 {actual[:12]}）',
                    exit_code=2,
                    details={'expected_rev': expected_rev, 'actual_rev': actual},
                )
        yield
    finally:
        release_lock(root, owner=holder)


def _read_json_file(path, default):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def load_scopes(root, *, include_expired=False):
    raw = _read_json_file(root / '.wfh/scope.json', {})
    if not isinstance(raw, dict):
        return {}
    now = time.time()
    result = {}
    for key_name, policy in raw.items():
        if not isinstance(policy, dict):
            continue
        expires = policy.get('expires_at')
        expired = isinstance(expires, (int, float)) and now > expires
        if expired and not include_expired:
            continue
        entry = dict(policy)
        entry['expired'] = expired
        result[key_name] = entry
    return result


def load_providers(root):
    raw = _read_json_file(root / '.wfh/providers.json', {'providers': []})
    entries = raw.get('providers') if isinstance(raw, dict) else []
    result = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        p_root = Path(str(item.get('root') or ''))
        reachable = bool(str(item.get('root') or '')) and p_root.is_dir()
        if reachable and item.get('kind') == 'ars':
            reachable = (p_root / 'MODE_REGISTRY.md').is_file()
        item['reachable'] = reachable
        result.append(item)
    result.sort(key=lambda x: (int(x.get('priority', 100)), str(x.get('name', ''))))
    return result


def _parse_docs(root):
    raw_sources = sources(root)
    docs = {}
    parse_errors = []
    for rel, content in raw_sources.items():
        try:
            docs[rel] = Markdown(content.decode('utf-8-sig'))
        except (UnicodeDecodeError, ValueError) as exc:
            parse_errors.append(f'{rel}: {exc}')
    return docs, parse_errors


def _current_stage(config, steps, flow_doc):
    if flow_doc is not None and not flow_doc.raw_body.startswith(GENERATED_FLOW_MARKER):
        phase = pick(flow_doc.meta, 'Current stage', '当前阶段')
        if phase:
            return phase
    if not steps:
        if config.get('mode') == 'single':
            return '研究记录'
        return '1 — 研究设计'
    statuses = {s['status'] for s in steps}
    if any(s['status'] in ('doing', 'blocked') for s in steps):
        active_stages = [s['stage'] for s in steps if s['status'] in ('doing', 'blocked') and s['stage']]
        num = min(active_stages) if active_stages else 4
        return f'{num} — {STAGES[num - 1]}'
    pending_stages = [s['stage'] for s in steps if s['status'] == 'todo' and s['stage']]
    if pending_stages:
        num = min(pending_stages)
        return f'{num} — {STAGES[num - 1]}'
    if statuses <= {'done', 'dropped'}:
        done_stages = [s['stage'] for s in steps if s['status'] == 'done' and s['stage']]
        num = max(done_stages) if done_stages else 5
        return f'{num} — {STAGES[num - 1]}'
    return '4 — 执行步骤'


def _render_flow_md(root, config, docs, steps, issues, open_reopens, wfh_pending, legacy_pending):
    brief = docs.get('BRIEF.md', Markdown())
    title = (config.get('title')
             or re.sub(r'\s*[—–-]\s*Research Brief$', '', brief.title)
             or root.name)
    stage_str = _current_stage(config, steps, None)
    by_id = {s['id']: s for s in steps}
    frontier = [
        s['id'] for s in steps
        if s['status'] == 'todo'
        and not s['conflicts']
        and not s['evidence_gaps']
        and all(
            dep in by_id and by_id[dep]['status'] == 'done'
            and not by_id[dep]['evidence_gaps'] and not by_id[dep]['conflicts']
            for dep in STEP_ID.findall(s['deps'])
        )
    ]
    doing = [s['id'] for s in steps if s['status'] == 'doing']
    active_stage_num = int(stage_str[0]) if stage_str and stage_str[0].isdigit() else 1
    lines = [
        GENERATED_FLOW_MARKER,
        f'# WFH Research Flow: {title}',
        f'Status: stage-{active_stage_num}-active',
        f'Current stage: {stage_str}',
        f'Current task: {doing[0] if doing else (frontier[0] if frontier else "—")}',
        f'Frontier: {", ".join(frontier) if frontier else "—"}',
        f'Updated: {_today()}',
        '',
        '## 阶段',
        '| # | 阶段 | 状态 |',
        '|---|---|---|',
    ]
    for idx, label in enumerate(STAGES, 1):
        stage_steps = [s for s in steps if s['stage'] == idx]
        if stage_steps:
            if all(s['status'] in ('done', 'dropped') for s in stage_steps):
                st = 'done'
            elif any(s['status'] == 'blocked' for s in stage_steps):
                st = 'blocked'
            elif any(s['status'] in ('doing', 'done') for s in stage_steps):
                st = 'active'
            else:
                st = 'todo'
        elif idx < active_stage_num:
            st = 'done'
        elif idx == active_stage_num:
            st = 'active'
        else:
            st = 'todo'
        lines.append(f'| {idx} | {label} | {st} |')

    lines.extend(['', '## 任务图', '', '| Task | 步骤记录 |', '|---|---|'])
    for step in steps:
        lines.append(f'| {step["id"]} | `{step["path"]}` |')

    lines.extend(['', '## 未决问题'])
    unresolved = list(open_reopens) + list(issues)
    if unresolved:
        lines.extend(f'- [UNRESOLVED] {item}' for item in unresolved)
    else:
        lines.append('无')

    if issues:
        next_cmd = '先运行 wfhctl doctor 核对不一致记录'
    elif open_reopens:
        next_cmd = '先裁决未关闭的回环包'
    elif wfh_pending.get('active'):
        next_cmd = f'等待或验收进行中的 {wfh_pending["active"].get("task_id", "")}'
    elif legacy_pending and legacy_pending.get('status') != 'closed':
        next_cmd = f'先核对旧执行记录 {legacy_pending.get("task_id", "")}'
    elif doing:
        next_cmd = f'继续或验收 {doing[0]}'
    elif frontier:
        next_cmd = f'准备或启动 {frontier[0]}'
    elif steps and all(s['status'] in ('done', 'dropped') for s in steps):
        next_cmd = '范围内步骤均已结束，可整理交付或开展审稿'
    else:
        next_cmd = '按研究方案补充步骤安排'

    lines.extend(['', '## 下一步', f'- 动作：{next_cmd}', ''])
    return '\n'.join(lines)


def _sync_flow(root):
    config = _read_json_file(root / '.wfh/config.json', {})
    docs, parse_errors = _parse_docs(root)
    if parse_errors:
        raise KernelError('TASK_INDEX_INVALID', '存在无法解析的记录文件', details={'errors': parse_errors})
    steps, issues = make_steps(root, docs, flow=None)
    open_reopens = open_reopens_from_docs(docs)
    wfh_pending, legacy_pending = load_pending(root)
    flow_text = _render_flow_md(root, config, docs, steps, issues, open_reopens, wfh_pending, legacy_pending)
    atomic_write_text(root / 'FLOW.md', flow_text)
    return flow_text


def _active_pending_info(wfh_pending, legacy_pending):
    active = wfh_pending.get('active')
    if isinstance(active, dict) and active.get('status') != 'closed':
        return {'source': '.wfh/pending.json', **active}
    if isinstance(legacy_pending, dict) and legacy_pending.get('status') != 'closed':
        return {'source': '.wfh-implement-spec/pending.json', **legacy_pending}
    return None


def analyze_workspace(root):
    config = _read_json_file(root / '.wfh/config.json', {})
    docs, parse_errors = _parse_docs(root)
    flow_doc = docs.get('FLOW.md')
    has_tasks = any(p.startswith('tasks/') for p in docs)
    is_derived_flow = flow_doc is not None and flow_doc.raw_body.lstrip('\ufeff').startswith(GENERATED_FLOW_MARKER)

    if config.get('mode') == 'single' and not has_tasks and flow_doc is None:
        mode = 'single'
    elif flow_doc is not None or has_tasks or config.get('mode') == 'full':
        mode = 'full'
    elif 'BRIEF.md' in docs:
        mode = 'single'
    else:
        mode = 'empty'

    if is_derived_flow or flow_doc is None:
        steps, issues = make_steps(root, docs, flow=None)
    else:
        steps, issues = make_steps(root, docs, flow=flow_doc)

    open_reopens = open_reopens_from_docs(docs)
    wfh_pending, legacy_pending = load_pending(root)
    active_pending = _active_pending_info(wfh_pending, legacy_pending)

    by_id = {s['id']: s for s in steps}
    frontier = [
        s['id'] for s in steps
        if s['status'] == 'todo'
        and not s['conflicts']
        and not s['evidence_gaps']
        and all(
            dep in by_id and by_id[dep]['status'] == 'done'
            and not by_id[dep]['evidence_gaps'] and not by_id[dep]['conflicts']
            for dep in STEP_ID.findall(s['deps'])
        )
    ]
    doing = [s['id'] for s in steps if s['status'] == 'doing']
    blocked = [s['id'] for s in steps if s['status'] == 'blocked']
    stale_steps = [
        {'id': s['id'], 'issues': s['evidence_gaps']}
        for s in steps if s['evidence_gaps']
    ]
    counts = Counter(s['status'] for s in steps)

    flow_drift = False
    if flow_doc is not None:
        if not is_derived_flow:
            flow_drift = 'legacy'
        else:
            expected = _render_flow_md(root, config, docs, steps, issues, open_reopens, wfh_pending, legacy_pending)
            # Ignore Updated date line when comparing structural drift.
            strip_date = lambda txt: re.sub(r'(?m)^Updated: .*$', 'Updated: <DATE>', txt)
            flow_drift = strip_date(expected) != strip_date((root / 'FLOW.md').read_text(encoding='utf-8-sig'))

    graph_valid = not issues and not parse_errors
    locks = list_locks(root)
    scopes = load_scopes(root, include_expired=False)
    providers = load_providers(root)

    if parse_errors or issues:
        recommended = '先运行 wfhctl doctor 修复记录或依赖冲突'
    elif open_reopens:
        recommended = '先裁决未关闭的回环包'
    elif active_pending:
        recommended = f'先核对或验收活跃执行 {active_pending.get("task_id", "")}'
    elif doing:
        recommended = f'继续或验收 {doing[0]}'
    elif frontier:
        recommended = f'可启动 {frontier[0]}'
    elif mode == 'single':
        recommended = '单文件研究记录，可继续讨论或安排步骤'
    elif steps and all(s['status'] in ('done', 'dropped') for s in steps):
        recommended = '步骤已全部结束'
    else:
        recommended = '尚未安排可启动步骤'

    return {
        'workspace': str(root),
        'mode': mode,
        'rev': workspace_rev(root),
        'stage': _current_stage(config, steps, flow_doc),
        'graph_valid': graph_valid,
        'parse_errors': parse_errors,
        'counts': dict(counts),
        'total_steps': len(steps),
        'frontier': frontier,
        'doing': doing,
        'blocked': blocked,
        'stale_steps': stale_steps,
        'conflicts': issues,
        'open_reopens': open_reopens,
        'pending': active_pending,
        'locks': locks,
        'scopes': list(scopes.keys()),
        'providers': providers,
        'flow_drift': flow_drift,
        'recommended_next': recommended,
        '_steps': steps,
        '_docs': docs,
    }


def doctor_check(root):
    """Run read-only workspace integrity checks; return structured report."""
    report = analyze_workspace(root)
    problems = []
    for err in report['parse_errors']:
        problems.append({'code': 'TASK_INDEX_INVALID', 'message': err})
    for issue in report['conflicts']:
        code = 'TASK_GRAPH_CYCLE' if '存在环' in issue else 'FLOW_TASK_CONFLICT'
        problems.append({'code': code, 'message': issue})
    for stale in report['stale_steps']:
        problems.append({
            'code': 'TASK_DONE_UNVERIFIED',
            'task': stale['id'],
            'message': f'{stale["id"]} 证据待复核：{"；".join(stale["issues"])}',
        })
    for reopen in report['open_reopens']:
        problems.append({'code': 'reopen_required', 'message': f'未关闭回环：{reopen}'})
    if report['flow_drift'] is True:
        problems.append({'code': 'FLOW_CACHE_STALE', 'message': '派生 FLOW.md 与当前步骤状态不一致，请运行 wfhctl sync'})
    for lock in report['locks']:
        if lock.get('expired'):
            problems.append({'code': 'LOCK_HELD', 'message': f'存在已过期锁：{lock.get("file")}'})
    all_scopes = load_scopes(root, include_expired=True)
    for name, policy in all_scopes.items():
        if policy.get('expired'):
            problems.append({'code': 'SCOPE_DENIED', 'message': f'存在已过期范围策略：{name}'})
    for prov in report['providers']:
        if not prov.get('reachable'):
            problems.append({
                'code': 'ARS_NOT_AVAILABLE',
                'message': f'已登记 provider 不可达：{prov.get("name")} ({prov.get("root")})',
            })
    return {
        'ok': not problems,
        'workspace': str(root),
        'rev': report['rev'],
        'graph_valid': report['graph_valid'],
        'problems': problems,
    }


def _public_status(report):
    return {k: v for k, v in report.items() if not k.startswith('_')}


def _find_task_file(root, task_id):
    tasks_dir = root / 'tasks'
    if not tasks_dir.is_dir():
        return None
    for path in sorted(tasks_dir.glob(f'{task_id}*.md')):
        match = STEP_FILE.fullmatch(path.name)
        if match and match[1] == task_id:
            return path
    return None


def _next_task_id(root, prefix='T'):
    tasks_dir = root / 'tasks'
    used = []
    if tasks_dir.is_dir():
        for path in tasks_dir.glob(f'{prefix}*.md'):
            match = STEP_FILE.fullmatch(path.name)
            if match and match[1].startswith(prefix):
                used.append(int(match[1][1:]))
    num = (max(used) + 1) if used else 1
    return f'{prefix}{num:02d}'


def _default_brief(title, question='', slug='project'):
    return (
        f'# {title} — Research Brief\n\n'
        f'- 课题 slug：{slug}\n'
        f'- 生成：{_today()}\n'
        f'- 状态：草稿\n\n'
        f'## RQ Brief\n\n'
        f'**Research Question**: {question or "[UNRESOLVED]"}\n\n'
        f'**Sub-Questions**:\n'
        f'1. [UNRESOLVED]\n\n'
        f'## 主张清单\n\n'
        f'| # | 主张 | 证据状态 | 证据来源 | 验证方式 | 风险 | 溯源 |\n'
        f'|---|---|---|---|---|---|---|\n\n'
        f'## 未决问题\n\n'
        f'- [UNRESOLVED] 待研究者确认研究问题与验证标准。\n'
    )


def _append_completion_line(body, line):
    if re.search(r'(?m)^##[ \t]+(?:完成记录|验收记录)\s*$', body):
        return body.rstrip() + '\n' + line + '\n'
    return body.rstrip() + '\n\n## 完成记录\n\n' + line + '\n'


def _emit(payload, *, as_json=True):
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload)


def _refresh_existing_overview(root):
    try:
        import update_overview
        updated = update_overview.refresh(root, existing_only=True)
        return str(updated) if updated else None
    except Exception as exc:  # pragma: no cover - defensive warning path
        return f'WARNING: overview refresh failed: {exc}'


def cmd_lock(args):
    root = args.workspace.resolve()
    root.mkdir(parents=True, exist_ok=True)
    if args.lock_action == 'acquire':
        info = acquire_lock(root, task=args.task, owner=args.owner, ttl=args.ttl)
        _emit({'ok': True, 'lock': info})
        return 0
    if args.lock_action == 'release':
        info = release_lock(root, task=args.task, owner=args.owner)
        _emit({'ok': True, **info})
        return 0
    _emit({'locks': list_locks(root)})
    return 0


def cmd_init(args):
    root = args.workspace.resolve()
    root.mkdir(parents=True, exist_ok=True)
    title = args.title or root.name
    slug = args.slug or slugify(title, fallback='project')
    with workspace_guard(root, expected_rev=args.expected_rev):
        cfg_path = root / '.wfh/config.json'
        config = _read_json_file(cfg_path, {})
        config.update({
            'schema_version': 1,
            'mode': args.mode,
            'title': title,
            'slug': slug,
            'created_at': config.get('created_at') or _now_iso(),
        })
        atomic_write_json(cfg_path, config)
        brief_path = root / 'BRIEF.md'
        if not brief_path.exists():
            atomic_write_text(brief_path, _default_brief(title, args.question or '', slug))
        if args.mode == 'full':
            (root / 'tasks').mkdir(exist_ok=True)
            (root / 'decisions').mkdir(exist_ok=True)
            _sync_flow(root)
    _emit({'ok': True, 'workspace': str(root), 'mode': args.mode, 'rev': workspace_rev(root)})
    return 0


def cmd_explore(args):
    root = args.workspace.resolve()
    root.mkdir(parents=True, exist_ok=True)
    exp_root = root / 'experiments'
    with workspace_guard(root, expected_rev=args.expected_rev):
        exp_root.mkdir(exist_ok=True)
        nums = []
        for child in exp_root.iterdir():
            match = re.match(r'E(\d+)(?:-|$)', child.name)
            if child.is_dir() and match:
                nums.append(int(match[1]))
        exp_id = f'E{(max(nums) + 1) if nums else 1:02d}'
        slug = args.slug or slugify(args.title, fallback='exp')
        exp_dir = exp_root / f'{exp_id}-{slug}'
        exp_dir.mkdir(parents=True, exist_ok=False)
        meta = {
            'id': exp_id,
            'title': args.title,
            'hypothesis': args.hypothesis or '',
            'status': 'exploratory',
            'created_at': _now_iso(),
            'promoted_to': None,
        }
        atomic_write_json(exp_dir / 'meta.json', meta)
        note = (
            f'# {exp_id} — {args.title}\n\n'
            f'- 状态：`exploratory`（探索性记录，晋升前不得作为已确认主张）\n'
            f'- 日期：{_today()}\n'
            f'- 初始假设：{args.hypothesis or "待记录"}\n\n'
            f'## 观察与数据\n\n'
            f'- \n\n'
            f'## 意外现象与下一步\n\n'
            f'- 若值得确证，请运行 `wfhctl promote` 晋升为正式主张与步骤。\n'
        )
        atomic_write_text(exp_dir / 'NOTE.md', note)
    _emit({'ok': True, 'experiment': meta, 'path': str(exp_dir.relative_to(root))})
    return 0


def cmd_promote(args):
    root = args.workspace.resolve(strict=True)
    exp_root = root / 'experiments'
    with workspace_guard(root, expected_rev=args.expected_rev):
        matches = []
        if exp_root.is_dir():
            for child in sorted(exp_root.iterdir()):
                if child.is_dir() and (child.name == args.exp_id or child.name.startswith(args.exp_id + '-')):
                    if (child / 'meta.json').is_file():
                        matches.append(child)
        if len(matches) != 1:
            raise KernelError('INPUT_MISSING', f'找不到唯一探索实验：{args.exp_id}')
        exp_dir = matches[0]
        exp_rel = exp_dir.relative_to(root).as_posix()
        meta = json.loads((exp_dir / 'meta.json').read_text(encoding='utf-8'))
        if meta.get('promoted_to'):
            raise KernelError('STATE_CHANGED', f'实验 {args.exp_id} 已晋升：{meta["promoted_to"]}', exit_code=2)

        task_id = args.task_id or _next_task_id(root, 'T')
        if not STEP_ID.fullmatch(task_id):
            raise KernelError('TASK_ID_INVALID', f'步骤编号无效：{task_id}')
        if _find_task_file(root, task_id):
            raise KernelError('TASK_ID_INVALID', f'步骤编号已存在：{task_id}')

        cfg_path = root / '.wfh/config.json'
        config = _read_json_file(cfg_path, {})
        config.setdefault('schema_version', 1)
        config['mode'] = 'full'
        config.setdefault('title', root.name)
        config.setdefault('slug', slugify(root.name, fallback='project'))
        config.setdefault('created_at', _now_iso())
        atomic_write_json(cfg_path, config)

        brief_path = root / 'BRIEF.md'
        if not brief_path.exists():
            atomic_write_text(brief_path, _default_brief(config['title'], '', config['slug']))
        statement = args.statement or meta.get('hypothesis') or meta.get('title')
        brief_text = brief_path.read_text(encoding='utf-8-sig')
        claim_row = f'| {args.claim} | {statement} | 待验证 | {exp_rel} | 待定验证方式 | 来源于探索记录 | {meta["id"]} |'
        if re.search(r'(?m)^##[ \t]+主张清单', brief_text):
            lines = brief_text.splitlines()
            insert_at = len(lines)
            in_claims = False
            saw_table = False
            for idx, line in enumerate(lines):
                if re.match(r'^##[ \t]+主张清单', line):
                    in_claims = True
                    continue
                if in_claims and re.match(r'^##[ \t]+', line):
                    insert_at = idx
                    break
                if in_claims and line.strip().startswith('|'):
                    saw_table = True
                    insert_at = idx + 1
            if not saw_table:
                lines.insert(insert_at, '|---|---|---|---|---|---|---|')
                lines.insert(insert_at, '| # | 主张 | 证据状态 | 证据来源 | 验证方式 | 风险 | 溯源 |')
                insert_at += 2
            lines.insert(insert_at, claim_row)
            brief_updated = '\n'.join(lines) + '\n'
        else:
            brief_updated = (
                brief_text.rstrip()
                + '\n\n## 主张清单\n\n'
                '| # | 主张 | 证据状态 | 证据来源 | 验证方式 | 风险 | 溯源 |\n'
                '|---|---|---|---|---|---|---|\n'
                + claim_row + '\n'
            )
        atomic_write_text(brief_path, brief_updated)

        task_title = args.title or f'验证 {args.claim}：{meta["title"]}'
        task_slug = slugify(task_title, fallback='verify')
        task_rel = f'tasks/{task_id}-{task_slug}.md'
        task_meta = {
            'id': task_id,
            'title': task_title,
            'kind': 'claim',
            'status': 'todo',
            'stage': 4,
            'deps': [],
            'executor': 'direct',
            'inputs': [exp_rel, 'BRIEF.md'],
            'outputs': [task_rel],
            'claim': args.claim,
            'source_experiment': meta['id'],
        }
        task_body = (
            f'# {task_id} — {task_title}\n\n'
            f'## 目标\n\n'
            f'基于探索记录 `{exp_rel}` 确证主张 {args.claim}：{statement}。\n\n'
            f'## 验收标准\n\n'
            f'- [ ] 复核原始观察与适用边界，给出支持/否定/证据不足结论。\n\n'
            f'## 结论\n\n待验证\n\n'
            f'## 完成记录\n\n- {_today()} | wfhctl promote | 由 {meta["id"]} 晋升为待验证步骤（未自动确证）。\n'
        )
        atomic_write_text(root / task_rel, render_frontmatter(task_meta, task_body))

        meta['promoted_to'] = {'claim': args.claim, 'task': task_id, 'promoted_at': _now_iso()}
        atomic_write_json(exp_dir / 'meta.json', meta)
        (root / 'decisions').mkdir(exist_ok=True)
        _sync_flow(root)
    _emit({'ok': True, 'claim': args.claim, 'task_id': task_id, 'task_path': task_rel, 'experiment': meta['id']})
    return 0


def cmd_add_task(args):
    root = args.workspace.resolve(strict=True)
    if not STEP_ID.fullmatch(args.id):
        raise KernelError('TASK_ID_INVALID', f'步骤编号无效：{args.id}')
    deps = _split_list(args.deps)
    inputs = _split_list(args.inputs)
    outputs = _split_list(args.outputs)
    if args.id in deps:
        raise KernelError('TASK_DEPENDENCY_INVALID', f'步骤不能依赖自身：{args.id}')
    with workspace_guard(root, expected_rev=args.expected_rev):
        if _find_task_file(root, args.id):
            raise KernelError('TASK_ID_INVALID', f'步骤编号已存在：{args.id}')
        missing_deps = [d for d in deps if not STEP_ID.fullmatch(d) or _find_task_file(root, d) is None]
        if missing_deps:
            raise KernelError('TASK_DEPENDENCY_INVALID', f'前置步骤不存在或无效：{", ".join(missing_deps)}')
        (root / 'tasks').mkdir(exist_ok=True)
        slug = args.slug or slugify(args.title, fallback='step')
        task_rel = f'tasks/{args.id}-{slug}.md'
        if not outputs:
            outputs = [task_rel]
        stage = args.stage if args.stage is not None else STEP_STAGES.get(args.kind)
        meta = {
            'id': args.id,
            'title': args.title,
            'kind': args.kind,
            'status': 'todo',
            'deps': deps,
            'executor': args.executor,
            'inputs': inputs,
            'outputs': outputs,
        }
        if stage is not None:
            meta['stage'] = stage
        if args.claim:
            meta['claim'] = args.claim
        criteria = args.criteria or ['按声明产出完成并附可定位证据。']
        criteria_md = '\n'.join(f'- [ ] {item}' for item in criteria)
        body = (
            f'# {args.id} — {args.title}\n\n'
            f'## 目标\n\n{args.claim or args.title}\n\n'
            f'## 验收标准\n\n{criteria_md}\n\n'
            f'## 结论\n\n待执行\n\n'
            f'## 完成记录\n\n- {_today()} | wfhctl add-task | 初始创建。\n'
        )
        atomic_write_text(root / task_rel, render_frontmatter(meta, body))
        _sync_flow(root)
    _emit({'ok': True, 'id': args.id, 'path': task_rel, 'rev': workspace_rev(root)})
    return 0


def cmd_status(args):
    root = args.workspace.resolve(strict=True)
    report = analyze_workspace(root)
    public = _public_status(report)
    if args.json:
        _emit(public)
    else:
        lines = [
            f'工作区：{public["workspace"]}（模式：{public["mode"]}）',
            f'阶段：{public["stage"]} | 步骤：{public["total_steps"]} | 图有效：{public["graph_valid"]}',
            f'状态统计：{public["counts"]}',
            f'可启动：{public["frontier"] or "无"} | 进行中：{public["doing"] or "无"} | 受阻：{public["blocked"] or "无"}',
        ]
        if public['stale_steps']:
            lines.append(f'证据待复核：{[s["id"] for s in public["stale_steps"]]}')
        if public['open_reopens']:
            lines.append(f'待裁决回环：{public["open_reopens"]}')
        if public['conflicts']:
            lines.append(f'冲突：{public["conflicts"]}')
        lines.append(f'建议：{public["recommended_next"]}')
        print('\n'.join(lines))
    return 0


def cmd_next(args):
    root = args.workspace.resolve(strict=True)
    report = analyze_workspace(root)
    if not report['graph_valid']:
        errors = report['parse_errors'] + report['conflicts']
        code = 'TASK_GRAPH_CYCLE' if any('存在环' in e for e in errors) else 'FLOW_TASK_CONFLICT'
        payload = {'ready': False, 'code': code, 'reasons': errors}
        _emit(payload)
        return 0
    if report['open_reopens']:
        payload = {'ready': False, 'code': 'reopen_required', 'reasons': report['open_reopens']}
        _emit(payload)
        return 0
    if report['pending']:
        payload = {'ready': False, 'code': 'TASK_BLOCKED',
                   'reasons': [f'存在未结束执行记录：{report["pending"].get("task_id", "")}'],
                   'pending': report['pending']}
        _emit(payload)
        return 0

    by_id = {s['id']: s for s in report['_steps']}
    target_id = args.task or (report['doing'][0] if report['doing'] else (report['frontier'][0] if report['frontier'] else None))
    if not target_id or target_id not in by_id:
        payload = {'ready': False, 'code': 'TASK_BLOCKED', 'reasons': ['没有可启动或可接续的步骤']}
        _emit(payload)
        return 0
    step = by_id[target_id]
    if step['status'] in ('done', 'dropped', 'blocked'):
        payload = {'ready': False, 'code': 'TASK_BLOCKED', 'task': target_id,
                   'reasons': [f'{target_id} 当前状态为 {step["status"]}']}
        _emit(payload)
        return 0
    deps = STEP_ID.findall(step['deps'])
    pending_deps = [
        d for d in deps
        if d not in by_id or by_id[d]['status'] != 'done'
        or by_id[d]['evidence_gaps'] or by_id[d]['conflicts']
    ]
    if pending_deps:
        payload = {'ready': False, 'code': 'TASK_BLOCKED', 'task': target_id,
                   'reasons': [f'前置未满足或待复核：{", ".join(pending_deps)}']}
        _emit(payload)
        return 0

    doc = report['_docs'].get(step['path'], Markdown())
    raw_inputs = doc.frontmatter.get('inputs') if isinstance(doc.frontmatter.get('inputs'), list) else []
    missing_inputs = []
    for inp in raw_inputs:
        p = (root / inp)
        if not p.exists():
            missing_inputs.append(inp)
    if missing_inputs:
        payload = {'ready': False, 'code': 'INPUT_MISSING', 'task': target_id,
                   'reasons': [f'缺少声明输入：{", ".join(missing_inputs)}']}
        _emit(payload)
        return 0
    if deps and raw_inputs:
        joined = ' '.join(raw_inputs)
        if not any(by_id[d]['path'] in raw_inputs or f'tasks/assets/{d}' in joined for d in deps if d in by_id):
            payload = {'ready': False, 'code': 'INPUT_DECLARATION_INCOMPLETE', 'task': target_id,
                       'reasons': [f'声明输入未包含前置步骤完成证明：{", ".join(deps)}']}
            _emit(payload)
            return 0
    elif deps and not raw_inputs:
        payload = {'ready': False, 'code': 'INPUT_DECLARATION_INCOMPLETE', 'task': target_id,
                   'reasons': [f'有前置依赖但未声明输入：{", ".join(deps)}']}
        _emit(payload)
        return 0

    payload = {
        'ready': True,
        'task': target_id,
        'title': step['title'],
        'path': step['path'],
        'executor': step['executor'],
        'inputs': raw_inputs,
        'outputs': doc.frontmatter.get('outputs', []),
        'deps': deps,
        'workspace': str(root),
        'rev': report['rev'],
    }
    _emit(payload)
    return 0


def cmd_start(args):
    root = args.workspace.resolve(strict=True)
    with workspace_guard(root, expected_rev=args.expected_rev):
        report = analyze_workspace(root)
        if not report['graph_valid']:
            raise KernelError('FLOW_TASK_CONFLICT', '图存在冲突或解析错误，停止启动',
                              details={'errors': report['parse_errors'] + report['conflicts']})
        if report['open_reopens']:
            raise KernelError('reopen_required', '存在未关闭回环包，停止启动',
                              details={'open_reopens': report['open_reopens']})
        if report['pending']:
            raise KernelError('TASK_BLOCKED', '存在未结束执行记录，停止重复启动',
                              details={'pending': report['pending']})
        by_id = {s['id']: s for s in report['_steps']}
        if args.task not in by_id:
            raise KernelError('TASK_ID_INVALID', f'找不到步骤：{args.task}')
        step = by_id[args.task]
        if step['status'] != 'todo':
            raise KernelError('TASK_BLOCKED', f'{args.task} 当前状态为 {step["status"]}，不能启动')
        if args.task not in report['frontier']:
            raise KernelError('TASK_BLOCKED', f'{args.task} 前置依赖未完成或存在待复核证据')

        task_path = root / step['path']
        doc = Markdown(task_path.read_text(encoding='utf-8-sig'))
        if not doc.frontmatter:
            raise KernelError('FLOW_TASK_CONFLICT', f'{step["path"]} 缺少 JSON frontmatter，请先运行 wfhctl migrate')
        fm = dict(doc.frontmatter)
        fm['status'] = 'doing'
        session = args.session or f'subagent:{args.task}:{int(time.time())}'
        body = _append_completion_line(doc.raw_body, f'- {_today()} | {session} | start（owner={args.owner or "wfhctl"}）')
        atomic_write_text(task_path, render_frontmatter(fm, body))

        wfh_pending, _ = load_pending(root)
        wfh_pending['active'] = {
            'task_id': args.task,
            'task_file': step['path'],
            'session_id': session,
            'owner': args.owner or 'wfhctl',
            'started_at': _now_iso(),
            'status': 'waiting',
            'expected_outputs': fm.get('outputs', []),
        }
        atomic_write_json(root / '.wfh/pending.json', wfh_pending)

        if args.create_scope:
            scopes = load_scopes(root, include_expired=False)
            scope_key = args.owner or session
            scopes[scope_key] = {
                'mode': args.scope_mode,
                'task': args.task,
                'deny_read': _split_list(args.deny_read),
                'allow_write': _split_list(args.allow_write),
                'created_at': _now_iso(),
                'expires_at': time.time() + 3600,
            }
            atomic_write_json(root / '.wfh/scope.json', scopes)

        _sync_flow(root)
        overview_note = _refresh_existing_overview(root)
    _emit({'ok': True, 'task': args.task, 'status': 'doing', 'session': session,
           'rev': workspace_rev(root), 'overview': overview_note})
    return 0


def cmd_close(args):
    root = args.workspace.resolve(strict=True)
    with workspace_guard(root, expected_rev=args.expected_rev):
        report = analyze_workspace(root)
        by_id = {s['id']: s for s in report['_steps']}
        if args.task not in by_id:
            raise KernelError('TASK_ID_INVALID', f'找不到步骤：{args.task}')
        step = by_id[args.task]
        task_path = root / step['path']
        doc = Markdown(task_path.read_text(encoding='utf-8-sig'))
        if not doc.frontmatter:
            raise KernelError('FLOW_TASK_CONFLICT', f'{step["path"]} 缺少 JSON frontmatter，请先运行 wfhctl migrate')

        fm = dict(doc.frontmatter)
        fm_outputs = list(fm.get('outputs') or [])
        extra_evidence = _split_list(args.evidence)
        digests = {}

        if args.result == 'complete':
            deps = STEP_ID.findall(step['deps'])
            bad_deps = [
                d for d in deps
                if d not in by_id or by_id[d]['status'] != 'done'
                or by_id[d]['evidence_gaps'] or by_id[d]['conflicts']
            ]
            if bad_deps:
                raise KernelError('TASK_BLOCKED', f'前置步骤未有效完成：{", ".join(bad_deps)}')
            declared = [o for o in fm_outputs if o not in (step['path'], 'FLOW.md')]
            decl_text = '；'.join(f'`{o}`' for o in declared)
            found, missing, invalid = output_paths(root, decl_text)
            if invalid:
                raise KernelError('TASK_DONE_UNVERIFIED', f'声明产出路径越界或无效：{", ".join(invalid)}')
            if missing:
                raise KernelError('EVIDENCE_GAP', f'声明产出缺失或为空：{", ".join(missing)}')
            to_hash = []
            existing_ev = fm.get('evidence_versions') if isinstance(fm.get('evidence_versions'), dict) else {}
            for item in [*found, *extra_evidence, *existing_ev.keys()]:
                if item in (step['path'], 'FLOW.md'):
                    continue
                norm = canonical_cli_path(root, item)
                if norm not in to_hash:
                    to_hash.append(norm)
            for norm in to_hash:
                digests[norm] = evidence_digest(root, norm)
            fm['evidence_versions'] = digests
            fm['result'] = 'complete'
        else:
            fm['result'] = args.result
            if args.result == 'dropped' and args.reason:
                fm['dropped_reason'] = args.reason

        fm['status'] = RESULT_TO_STATUS[args.result]
        session = args.session or 'wfhctl'
        summary_parts = [f'result: {args.result}']
        if args.summary:
            summary_parts.append(args.summary)
        if args.reason:
            summary_parts.append(f'原因：{args.reason}')
        if args.conclusion:
            summary_parts.append(f'结论：{args.conclusion}')
        body = _append_completion_line(doc.raw_body, f'- {_today()} | {session} | {"；".join(summary_parts)}')
        atomic_write_text(task_path, render_frontmatter(fm, body))

        wfh_pending, legacy_pending = load_pending(root)
        active = wfh_pending.get('active')
        if isinstance(active, dict) and active.get('task_id') == args.task:
            closed_entry = dict(active)
            closed_entry['status'] = 'closed'
            closed_entry['closed_at'] = _now_iso()
            closed_entry['result'] = args.result
            wfh_pending['active'] = None
            wfh_pending.setdefault('history', []).append(closed_entry)
            atomic_write_json(root / '.wfh/pending.json', wfh_pending)
        if isinstance(legacy_pending, dict) and legacy_pending.get('task_id') == args.task and legacy_pending.get('status') != 'closed':
            legacy_pending['status'] = 'closed'
            legacy_pending['closed_at'] = _now_iso()
            legacy_pending['result'] = args.result
            atomic_write_json(root / '.wfh-implement-spec/pending.json', legacy_pending)

        _sync_flow(root)
        overview_note = None if args.skip_overview else _refresh_existing_overview(root)
    _emit({
        'ok': True,
        'task': args.task,
        'status': fm['status'],
        'result': args.result,
        'evidence_versions': digests,
        'rev': workspace_rev(root),
        'overview': overview_note,
    })
    return 0


def cmd_reopen(args):
    root = args.workspace.resolve(strict=True)
    with workspace_guard(root, expected_rev=args.expected_rev):
        dec_dir = root / 'decisions'
        dec_dir.mkdir(exist_ok=True)
        nums = []
        for path in dec_dir.glob('REOPEN-*.md'):
            match = re.match(r'REOPEN-(\d+)-', path.name)
            if match:
                nums.append(int(match[1]))
        reopen_id = f'REOPEN-{(max(nums) + 1) if nums else 1:04d}'
        slug = slugify(args.title, fallback='reopen')
        rel = f'decisions/{reopen_id}-{slug}.md'
        ev_lines = '\n'.join(f'  - `{item}`' for item in _split_list(args.evidence)) or '  - 待补'
        affected = _split_list(args.affected)
        affected_rows = '\n'.join(f'| {tid} | — | 待复核 | 重切 / 降级 / 取消 |' for tid in affected) or '| — | — | 待核定 | — |'
        content = (
            f'# {reopen_id}: {args.title}\n\n'
            f'- 日期：{_today()}\n'
            f'- 状态：open\n'
            f'- 来源任务：{args.task}\n'
            f'- 分类：{args.classification}\n\n'
            f'## 触发证据\n\n'
            f'- 说明：{args.reason or "待补"}\n'
            f'- 证据位置：\n{ev_lines}\n\n'
            f'## 受影响的任务\n\n'
            f'| Task | 原状态 | 影响 | 建议动作 |\n'
            f'|---|---|---|---|\n'
            f'{affected_rows}\n\n'
            f'## 处理记录\n\n'
            f'| 日期 | 动作 | 结果 |\n'
            f'|---|---|---|\n'
            f'| {_today()} | wfhctl reopen | open |\n'
        )
        atomic_write_text(root / rel, content)
        _sync_flow(root)
    _emit({'ok': True, 'id': reopen_id, 'path': rel, 'reopen_required': True, 'rev': workspace_rev(root)})
    return 0


def cmd_reopen_close(args):
    root = args.workspace.resolve(strict=True)
    with workspace_guard(root, expected_rev=args.expected_rev):
        dec_dir = root / 'decisions'
        matches = sorted(dec_dir.glob(f'{args.id}*.md')) if dec_dir.is_dir() else []
        if len(matches) != 1:
            raise KernelError('INPUT_MISSING', f'找不到唯一回环包：{args.id}')
        target = matches[0]
        text = target.read_text(encoding='utf-8-sig')
        updated, count = re.subn(
            r'(?m)^(- 状态[:：]\s*).*$',
            rf'\g<1>{args.resolution}',
            text, count=1,
        )
        if not count:
            raise KernelError('FLOW_TASK_CONFLICT', f'回环包缺少状态字段：{target.name}')
        note = args.note or args.resolution
        updated = updated.rstrip() + f'\n| {_today()} | wfhctl reopen-close（{note}） | {args.resolution} |\n'
        atomic_write_text(target, updated)
        _sync_flow(root)
    _emit({'ok': True, 'id': args.id, 'status': args.resolution, 'rev': workspace_rev(root)})
    return 0


def _select_scope_policy(root, *, agent_id=None, agent_type=None):
    scopes = load_scopes(root, include_expired=False)
    for candidate in (agent_id, agent_type, 'default'):
        if candidate and candidate in scopes:
            return scopes[candidate]
    if agent_type:
        short = str(agent_type).split(':')[-1]
        if short in scopes:
            return scopes[short]
    return None


def cmd_scope(args):
    root = args.workspace.resolve(strict=True)
    scope_file = root / '.wfh/scope.json'
    if args.scope_action == 'start':
        with workspace_guard(root, expected_rev=args.expected_rev):
            scopes = load_scopes(root, include_expired=False)
            scopes[args.key] = {
                'mode': args.mode,
                'allow_read': _split_list(args.allow_read),
                'deny_read': _split_list(args.deny_read),
                'allow_write': _split_list(args.allow_write),
                'deny_write': _split_list(args.deny_write),
                'allow_bash': bool(args.allow_bash),
                'agent_type': args.agent_type,
                'task': args.task,
                'created_at': _now_iso(),
                'expires_at': time.time() + max(1, int(args.ttl)),
            }
            atomic_write_json(scope_file, scopes)
        _emit({'ok': True, 'key': args.key, 'scope': scopes[args.key]})
        return 0
    if args.scope_action == 'stop':
        with workspace_guard(root, expected_rev=args.expected_rev):
            if args.all:
                atomic_write_json(scope_file, {})
                _emit({'ok': True, 'cleared': 'all'})
            else:
                scopes = load_scopes(root, include_expired=True)
                removed = scopes.pop(args.key, None) is not None
                atomic_write_json(scope_file, scopes)
                _emit({'ok': True, 'key': args.key, 'removed': removed})
        return 0
    if args.scope_action == 'status':
        _emit({'scopes': load_scopes(root, include_expired=False)})
        return 0
    policy = _select_scope_policy(root, agent_id=args.agent_id, agent_type=args.agent_type)
    tool_input = {}
    if args.path:
        tool_input['file_path'] = args.path
    if args.command:
        tool_input['command'] = args.command
    allowed, reason = evaluate_scope(root, policy, args.tool, tool_input)
    _emit({'allowed': allowed, 'reason': reason})
    return 0 if allowed else 2


def cmd_link_provider(args):
    root = args.workspace.resolve(strict=True)
    provider_root = args.root.expanduser().resolve()
    if not provider_root.is_dir():
        raise KernelError('ARS_NOT_AVAILABLE', f'provider 目录不存在：{provider_root}')
    version = None
    if args.kind == 'ars':
        if not (provider_root / 'MODE_REGISTRY.md').is_file():
            raise KernelError('ARS_NOT_AVAILABLE', f'缺少 MODE_REGISTRY.md：{provider_root}')
        plugin_json = provider_root / '.claude-plugin/plugin.json'
        if not plugin_json.is_file():
            raise KernelError('ARS_NOT_AVAILABLE', f'缺少 .claude-plugin/plugin.json：{provider_root}')
        try:
            manifest = json.loads(plugin_json.read_text(encoding='utf-8'))
            version = manifest.get('version') if isinstance(manifest, dict) else None
        except ValueError as exc:
            raise KernelError('ARS_NOT_AVAILABLE', f'ARS manifest 无法解析：{exc}') from exc
    with workspace_guard(root, expected_rev=args.expected_rev):
        path = root / '.wfh/providers.json'
        data = _read_json_file(path, {'providers': []})
        entries = [e for e in (data.get('providers') or []) if isinstance(e, dict) and e.get('name') != args.name]
        raw_caps = _split_list(args.capabilities)
        if not raw_caps:
            raw_caps = list(wfh_tools.DEFAULT_KIND_CAPABILITIES.get(args.kind, ()))
        entry = {
            'name': args.name,
            'kind': args.kind,
            'root': str(provider_root),
            'version': version,
            'priority': int(args.priority),
            'capabilities': raw_caps,
            'linked_at': _now_iso(),
        }
        entries.append(entry)
        entries.sort(key=lambda x: (int(x.get('priority', 100)), str(x.get('name', ''))))
        atomic_write_json(path, {'providers': entries})
    _emit({'ok': True, 'provider': entry})
    return 0


def cmd_providers(args):
    root = args.workspace.resolve(strict=True)
    providers = load_providers(root)
    if args.detect:
        local_tools = wfh_tools.detect_local_tools()
        builtins = list(wfh_tools.BUILTIN_FALLBACKS)
        if args.json:
            _emit({'providers': providers, 'local_tools': local_tools, 'builtins': builtins})
        else:
            print(f'已登记 provider：{len(providers)}')
            for p in providers:
                print(f'- {p["name"]} ({p["kind"]}, priority={p["priority"]}, reachable={p["reachable"]}): {p["root"]}')
            print(f'本地工具：{", ".join(sorted(local_tools)) or "无"}')
            print(f'内置回退：{", ".join(b["name"] for b in builtins)}')
        return 0
    if args.json:
        _emit({'providers': providers})
    elif not providers:
        print('尚未登记外部 provider')
    else:
        for p in providers:
            print(f'{p["name"]} ({p["kind"]}, priority={p["priority"]}, reachable={p["reachable"]}): {p["root"]}')
    return 0


def cmd_resolve(args):
    root = args.workspace.resolve(strict=True)
    providers = load_providers(root)
    result = wfh_tools.resolve_provider(
        providers,
        args.capability,
        allow_fallback=not args.no_fallback,
    )
    if result['selected'] is None:
        if args.json:
            _emit({'error': 'PROVIDER_UNAVAILABLE', **result})
        else:
            print(f'PROVIDER_UNAVAILABLE: 无可用 provider 支撑能力 {args.capability}')
        return 1
    if args.json:
        _emit(result)
    else:
        sel = result['selected']
        tag = '（fallback）' if result['fallback_used'] else ''
        print(f'{args.capability} -> {sel["name"]}{tag}')
        if result['degraded_note']:
            print(f'说明：{result["degraded_note"]}')
    return 0


def cmd_run(args):
    root = args.workspace.resolve(strict=True)
    if args.bind and not args.task:
        raise KernelError('TASK_ID_INVALID', '--bind 必须同时指定 --task')
    if args.task and not STEP_ID.fullmatch(args.task):
        raise KernelError('TASK_ID_INVALID', f'步骤编号无效：{args.task}')
    if args.bind:
        task_path = _find_task_file(root, args.task)
        if task_path is None:
            raise KernelError('TASK_ID_INVALID', f'找不到步骤：{args.task}')
        task_doc = Markdown(task_path.read_text(encoding='utf-8-sig'))
        if not task_doc.frontmatter:
            raise KernelError('FLOW_TASK_CONFLICT', f'{task_path.relative_to(root).as_posix()} 缺少 JSON frontmatter，请先运行 wfhctl migrate')

    policy = _select_scope_policy(root, agent_id=args.agent_id, agent_type=args.agent_type)
    inputs = _split_list(args.input)
    outputs = _split_list(args.output)
    try:
        manifest, manifest_rel = wfh_tools.execute_run(
            root,
            args.command,
            task=args.task,
            experiment=args.exp,
            inputs=inputs,
            outputs=outputs,
            name=args.name,
            cwd=args.cwd,
            timeout=args.timeout,
            capture_env=not args.no_env,
            scope=policy,
        )
    except wfh_tools.ScopeDeniedError as exc:
        raise KernelError('SCOPE_DENIED', str(exc), exit_code=2) from exc

    bound = False
    rev = None
    if args.bind and manifest['exit_code'] == 0:
        with workspace_guard(root, expected_rev=args.expected_rev):
            task_path = _find_task_file(root, args.task)
            if task_path is None:
                raise KernelError('TASK_ID_INVALID', f'找不到步骤：{args.task}')
            task_rel = task_path.relative_to(root).as_posix()
            doc = Markdown(task_path.read_text(encoding='utf-8-sig'))
            if not doc.frontmatter:
                raise KernelError('FLOW_TASK_CONFLICT', f'{task_rel} 缺少 JSON frontmatter，请先运行 wfhctl migrate')
            fm = dict(doc.frontmatter)
            runs = list(fm.get('runs') or [])
            if not any(isinstance(item, dict) and item.get('run_id') == manifest['run_id'] for item in runs):
                runs.append({'run_id': manifest['run_id'], 'manifest': manifest_rel})
            fm['runs'] = runs
            ev = dict(fm.get('evidence_versions') or {})
            for path_key, digest in (manifest.get('inputs') or {}).items():
                if path_key not in (task_rel, 'FLOW.md'):
                    ev[path_key] = digest
            for path_key, digest in (manifest.get('outputs') or {}).items():
                if path_key not in (task_rel, 'FLOW.md'):
                    ev[path_key] = digest
            ev[manifest_rel] = evidence_digest(root, manifest_rel)
            fm['evidence_versions'] = ev
            body = _append_completion_line(
                doc.raw_body,
                f'- {_today()} | wfhctl run | 绑定运行记录 {manifest["run_id"]}（{manifest_rel}），未改变完成状态。',
            )
            atomic_write_text(task_path, render_frontmatter(fm, body))
            _sync_flow(root)
            bound = True
            rev = workspace_rev(root)

    _emit({
        'ok': manifest['exit_code'] == 0,
        'run_id': manifest['run_id'],
        'manifest': manifest_rel,
        'exit_code': manifest['exit_code'],
        'timed_out': manifest['timed_out'],
        'inputs': manifest['inputs'],
        'outputs': manifest['outputs'],
        'missing_outputs': manifest['missing_outputs'],
        'invalid_outputs': manifest['invalid_outputs'],
        'sidecars': manifest['sidecars'],
        'bound': bound,
        'rev': rev,
    })
    return int(manifest['exit_code'])


def cmd_cite_check(args):
    root = args.workspace.resolve(strict=True)
    entries = []
    for raw_doi in _split_list(args.doi):
        entries.append({'doi': raw_doi})
    for raw_bib in _split_list(args.bib):
        norm = canonical_cli_path(root, raw_bib)
        bib_path = root / norm
        if not bib_path.is_file():
            raise KernelError('EXECUTION_FAILURE', f'BibTeX 文件缺失：{norm}')
        entries.extend(wfh_tools.parse_bibtex(bib_path.read_text(encoding='utf-8-sig')))
    for raw_file in _split_list(args.file):
        norm = canonical_cli_path(root, raw_file)
        file_path = root / norm
        if not file_path.is_file():
            raise KernelError('EXECUTION_FAILURE', f'文本文件缺失：{norm}')
        for doi in wfh_tools.extract_dois_from_text(file_path.read_text(encoding='utf-8-sig')):
            entries.append({'doi': doi})
    if not entries:
        raise KernelError('EXECUTION_FAILURE', '请至少提供一个 --doi、--bib 或 --file')

    src_list = _split_list(args.sources) or ['crossref', 'openalex']
    report = wfh_tools.check_citations(
        entries,
        sources=tuple(src_list),
        timeout=args.timeout,
        mailto=args.mailto,
        offline=args.offline,
        search_title=args.search_title,
    )
    output_rel = None
    if args.output:
        output_rel = canonical_cli_path(root, args.output)
        atomic_write_json(root / output_rel, report)
        report_out = {**report, 'output': output_rel}
    else:
        report_out = report

    if args.json:
        _emit(report_out)
    else:
        print(f'范围声明：{report["scope"]}')
        print(f'汇总：{json.dumps(report["summary"], ensure_ascii=False)}')
        if output_rel:
            print(f'已写入报告：{output_rel}')

    summary = report['summary']
    if any(summary.get(k, 0) > 0 for k in ('not_found', 'mismatch', 'retracted')):
        return 1
    if any(summary.get(k, 0) > 0 for k in ('network_unavailable', 'missing_doi')):
        return 2
    return 0


def cmd_draft_prep(args):
    root = args.workspace.resolve(strict=True)
    packet = wfh_tools.draft_prep(
        root,
        args.section,
        claims=args.claims,
        bib_paths=tuple(_split_list(args.bib)),
        verified_report=args.verified,
    )
    if args.json:
        _emit(packet)
    else:
        print(f'章节：{packet["section"]}')
        print(f'已完成步骤：{len(packet["done_tasks"])} | 运行记录：{len(packet["runs"])}')
        refs = packet['references']
        print(f'文献：已核验 {len(refs["verified_keys"])} / 未核验 {len(refs["unverified_keys"])} / 失败 {len(refs["failed_keys"])}')
        for warn in packet['warnings']:
            print(f'提示：{warn}')
    return 0


def cmd_draft_check(args):
    root = args.workspace.resolve(strict=True)
    result = wfh_tools.draft_check(
        root,
        args.draft_path,
        claims=args.claims,
        bib_paths=tuple(_split_list(args.bib)),
        verified_report=args.verified,
        strict_claims=args.strict_claims,
    )
    if args.json:
        _emit(result)
    else:
        status_label = '通过' if result['ok'] else '未通过'
        print(f'草稿检查：{status_label}（{result["draft"]}）')
        for err in result['errors']:
            print(f'错误 [{err["code"]}]：{err["message"]}')
        for warn in result['warnings']:
            print(f'提示 [{warn["code"]}]：{warn["message"]}')
    return 0 if result['ok'] else 1


def _refresh_existing_workbench(root):
    try:
        updated = wfh_workbench.refresh(root, existing_only=True)
        return str(updated) if updated else None
    except Exception as exc:  # pragma: no cover - defensive warning path
        return f'WARNING: workbench refresh failed: {exc}'


def cmd_graph(args):
    root = args.workspace.resolve(strict=True)
    graph = wfh_graph.build_graph(root)
    if args.mermaid:
        rendered = wfh_graph.export_mermaid(graph)
        if args.output:
            out_rel = canonical_cli_path(root, args.output)
            atomic_write_text(root / out_rel, rendered)
            _emit({'ok': True, 'format': 'mermaid', 'output': out_rel})
        else:
            print(rendered, end='')
        return 0
    payload = wfh_graph.public_graph(graph)
    if args.output:
        out_rel = canonical_cli_path(root, args.output)
        atomic_write_json(root / out_rel, payload)
        payload = {**payload, 'output': out_rel}
    if args.json or not args.output:
        _emit(payload)
    else:
        print(f'已写入图谱：{args.output}（节点 {payload["summary"]["node_count"]}，边 {payload["summary"]["edge_count"]}）')
    return 0


def cmd_impact(args):
    root = args.workspace.resolve(strict=True)
    include_changed = bool(args.changed) or not args.targets
    try:
        result = wfh_graph.compute_impact(root, args.targets, include_changed=include_changed)
    except ValueError as exc:
        raise KernelError('INPUT_MISSING', str(exc), exit_code=1) from exc
    if args.json:
        _emit(result)
    else:
        s = result['summary']
        print(f'影响分析：起点 {s["seed_count"]}，下游 {s["downstream_count"]}，上游 {s["upstream_count"]}，草稿段落 {s["draft_section_count"]}')
        for bucket, items in result['downstream'].items():
            if items:
                print(f'- {bucket}: {", ".join(items)}')
        for sec in result['draft_sections']:
            print(f'- 段落 {sec["draft"]}:{sec["line"]} [{sec["heading"]}]: {sec["snippet"]}')
    return 0


def cmd_loop(args):
    root = args.workspace.resolve(strict=True)
    if args.task and not STEP_ID.fullmatch(args.task):
        raise KernelError('TASK_ID_INVALID', f'步骤编号无效：{args.task}')
    policy = _select_scope_policy(root, agent_id=args.agent_id, agent_type=args.agent_type)
    inputs = _split_list(args.input)
    outputs = _split_list(args.output)
    try:
        manifest, manifest_rel = wfh_tools.execute_loop(
            root,
            args.command,
            max_iter=args.max_iter,
            budget_seconds=args.budget_seconds,
            stop_file=args.stop_file,
            stop_regex=args.stop_regex,
            metric_spec=args.metric_spec,
            metric_mode=args.metric_mode,
            metric_target=args.metric_target,
            task=args.task,
            experiment=args.exp,
            inputs=inputs,
            outputs=outputs,
            name=args.name,
            cwd=args.cwd,
            iter_timeout=args.iter_timeout,
            capture_env=not args.no_env,
            scope=policy,
            stop_on_error=args.stop_on_error,
        )
    except wfh_tools.ScopeDeniedError as exc:
        raise KernelError('SCOPE_DENIED', str(exc), exit_code=2) from exc

    _emit({
        'ok': manifest['stop_reason'] not in ('iteration_error', 'budget_exceeded'),
        'loop_id': manifest['loop_id'],
        'manifest': manifest_rel,
        'completed_iters': manifest['completed_iters'],
        'max_iter': manifest['max_iter'],
        'stop_reason': manifest['stop_reason'],
        'converged': manifest['converged'],
        'best_iter': manifest['best_iter'],
        'best_metric': manifest['best_metric'],
        'iterations': manifest['iterations'],
    })
    if manifest['stop_reason'] == 'budget_exceeded':
        return 124
    if manifest['stop_reason'] == 'iteration_error':
        return 1
    return 0


def cmd_pack(args):
    action = args.pack_action
    if action == 'list':
        packs = wfh_packs.list_packs()
        if args.json:
            _emit({'packs': packs})
        else:
            for p in packs:
                print(f'{p["name"]} ({p["version"]}): {p["title"]} / {p["title_en"]} — {p["summary"]}')
        return 0
    if action == 'show':
        pack = wfh_packs.load_pack(args.name)
        if args.json:
            _emit(pack)
        else:
            print(f'{pack["name"]} — {pack["title"]} ({pack["title_en"]})')
            print(pack['summary'])
            print(f'必需报告字段：{len(pack["required_reporting_fields"])} | 审稿人 2 陷阱：{len(pack["reviewer2_traps"])}')
        return 0
    if action == 'validate':
        base = wfh_packs.PACKS_DIR
        results = {}
        ok = True
        if base.is_dir():
            for child in sorted(base.iterdir()):
                if child.is_dir() and not child.name.startswith('.'):
                    errs = wfh_packs.validate_pack(child)
                    results[child.name] = errs
                    if errs:
                        ok = False
        if args.json:
            _emit({'ok': ok, 'results': results})
        else:
            for name, errs in results.items():
                print(f'{name}: {"OK" if not errs else "; ".join(errs)}')
        return 0 if ok else 1
    root = args.workspace.resolve(strict=True)
    with workspace_guard(root, expected_rev=args.expected_rev):
        res = wfh_packs.apply_pack(
            root,
            args.name,
            include_brief=not args.no_brief,
            include_terms=not args.no_terms,
        )
    _emit({'ok': True, **res, 'rev': workspace_rev(root)})
    return 0


def cmd_review_prep(args):
    root = args.workspace.resolve(strict=True)
    dossier = wfh_graph.build_review_prep(
        root,
        target=args.target,
        pack_names=tuple(_split_list(args.pack)),
        verified_report=args.verified,
    )
    if args.output:
        out_rel = canonical_cli_path(root, args.output)
        atomic_write_json(root / out_rel, dossier)
        dossier_out = {**dossier, 'output': out_rel}
    else:
        dossier_out = dossier
    if args.json:
        _emit(dossier_out)
    else:
        print(f'审查准备包：优先发现 {len(dossier["priority_findings"])} 项')
        for item in dossier['priority_findings']:
            print(f'- {item}')
        if args.output:
            print(f'已写入：{args.output}')
    return 0


def cmd_workbench(args):
    root = args.workspace.resolve(strict=True)
    target = wfh_workbench.refresh(
        root,
        output=args.output,
        existing_only=args.refresh_existing,
    )
    if target is None:
        _emit({'ok': True, 'skipped': True})
        return 0
    rel = target.relative_to(root).as_posix()
    if args.json:
        _emit({'ok': True, 'output': rel, 'path': str(target)})
    else:
        print(f'已生成课题工作台：{rel}')
    return 0


def cmd_sync(args):
    root = args.workspace.resolve(strict=True)
    with workspace_guard(root, expected_rev=args.expected_rev):
        _sync_flow(root)
        overview = None
        if args.with_overview:
            import update_overview
            overview = str(update_overview.refresh(root, existing_only=False))
        else:
            overview = _refresh_existing_overview(root)
        workbench = None
        if args.with_workbench:
            workbench = str(wfh_workbench.refresh(root, existing_only=False))
        else:
            workbench = _refresh_existing_workbench(root)
    _emit({'ok': True, 'flow': 'FLOW.md', 'overview': overview, 'workbench': workbench, 'rev': workspace_rev(root)})
    return 0


def cmd_doctor(args):
    root = args.workspace.resolve(strict=True)
    report = doctor_check(root)
    if args.json:
        _emit(report)
    elif report['ok']:
        print('OK：工作区检查通过')
    else:
        for item in report['problems']:
            print(f'[{item["code"]}] {item["message"]}')
    return 0 if report['ok'] else 1


def _extract_legacy_fm(root, step, doc):
    meta = {
        'id': step['id'],
        'title': step['title'],
        'kind': step['kind'] or 'prep',
        'status': step['status'],
        'deps': STEP_ID.findall(step['deps']),
        'executor': step['executor'] or 'direct',
    }
    if step['stage'] is not None:
        meta['stage'] = step['stage']
    inputs_found, _, _ = output_paths(root, step['inputs'])
    meta['inputs'] = inputs_found
    out_found, out_missing, _ = output_paths(root, step['output'])
    meta['outputs'] = list(dict.fromkeys([*out_found, *out_missing]))
    completion = doc.section('完成记录', '验收记录', include_children=True)
    results = [m.lower() for m in RESULT_FIELD.findall(completion)]
    if results:
        meta['result'] = results[-1]
        last_match = list(RESULT_FIELD.finditer(completion))[-1]
        markers = re.findall(r'(?m)^[ \t]*(?:- )?evidence_versions[ \t]*[:：][ \t]*(.*)$',
                             completion[last_match.end():])
        if len(markers) == 1:
            try:
                parsed = json.loads(markers[0])
                if isinstance(parsed, dict):
                    meta['evidence_versions'] = parsed
            except ValueError:
                pass
    return meta


def cmd_migrate(args):
    root = args.workspace.resolve(strict=True)
    docs, parse_errors = _parse_docs(root)
    if parse_errors:
        raise KernelError('TASK_INDEX_INVALID', '存在无法解析的文件', details={'errors': parse_errors})
    flow_doc = docs.get('FLOW.md')
    if flow_doc is None:
        raise KernelError('FLOW_TASK_CONFLICT', '缺少 FLOW.md，无法执行旧工作区迁移')
    is_derived = flow_doc.raw_body.lstrip('\ufeff').startswith(GENERATED_FLOW_MARKER)
    steps, issues = make_steps(root, docs, flow=None if is_derived else flow_doc)
    structural = [i for i in issues if i]
    if structural and not args.force:
        raise KernelError('FLOW_TASK_CONFLICT', '存在未解决冲突或环，停止迁移（确认原值后可加 --force）',
                          exit_code=2, details={'conflicts': structural})

    plan = []
    for step in steps:
        if not step['path']:
            continue
        doc = docs[step['path']]
        if doc.frontmatter:
            continue
        plan.append({'path': step['path'], 'frontmatter': _extract_legacy_fm(root, step, doc)})

    if args.dry_run:
        _emit({'dry_run': True, 'workspace': str(root), 'to_migrate': plan, 'conflicts': structural})
        return 0

    with workspace_guard(root, expected_rev=args.expected_rev):
        backup_path = root / '.wfh/backups/FLOW.md.pre-migrate'
        if not backup_path.exists():
            atomic_write_text(backup_path, (root / 'FLOW.md').read_text(encoding='utf-8-sig'))
        for item in plan:
            target = root / item['path']
            raw_text = target.read_text(encoding='utf-8-sig')
            atomic_write_text(target, render_frontmatter(item['frontmatter'], raw_text))
        cfg_path = root / '.wfh/config.json'
        config = _read_json_file(cfg_path, {})
        config.setdefault('schema_version', 1)
        config['mode'] = 'full'
        title = re.sub(r'^WFH Research Flow\s*[:：]\s*', '', flow_doc.title, flags=re.I) or root.name
        config.setdefault('title', title)
        config.setdefault('slug', slugify(title, fallback='project'))
        config.setdefault('created_at', _now_iso())
        atomic_write_json(cfg_path, config)
        _sync_flow(root)
    _emit({'ok': True, 'migrated': [p['path'] for p in plan], 'backup': '.wfh/backups/FLOW.md.pre-migrate',
           'rev': workspace_rev(root)})
    return 0


def cmd_fingerprint(args):
    root = args.workspace.resolve(strict=True)
    digests = {}
    for raw in args.paths:
        norm = canonical_cli_path(root, raw)
        digests[norm] = evidence_digest(root, norm)
    print(json.dumps(digests, ensure_ascii=False, sort_keys=True))
    return 0


def cmd_check_evidence(args):
    root = args.workspace.resolve(strict=True)
    task = evidence_path(root, args.task_path)
    doc = Markdown(task.read_text(encoding='utf-8-sig'))
    status, issues = check_completion(root, doc, args.task_path)
    print(json.dumps({'status': status, 'issues': issues}, ensure_ascii=False))
    return 1 if issues else 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_lock = sub.add_parser('lock', help='Manage atomic file locks')
    p_lock.add_argument('lock_action', choices=('acquire', 'release', 'status'))
    p_lock.add_argument('workspace', type=Path)
    p_lock.add_argument('--task')
    p_lock.add_argument('--owner', default='wfhctl')
    p_lock.add_argument('--ttl', type=int, default=1800)
    p_lock.set_defaults(func=cmd_lock)

    p_init = sub.add_parser('init', help='Initialize a wfh workspace')
    p_init.add_argument('workspace', type=Path)
    p_init.add_argument('--title')
    p_init.add_argument('--mode', choices=('single', 'full'), default='full')
    p_init.add_argument('--question')
    p_init.add_argument('--slug')
    p_init.add_argument('--expected-rev')
    p_init.set_defaults(func=cmd_init)

    p_exp = sub.add_parser('explore', help='Create zero-ceremony exploratory note')
    p_exp.add_argument('workspace', type=Path)
    p_exp.add_argument('title')
    p_exp.add_argument('--slug')
    p_exp.add_argument('--hypothesis')
    p_exp.add_argument('--expected-rev')
    p_exp.set_defaults(func=cmd_explore)

    p_pro = sub.add_parser('promote', help='Promote an exploratory experiment to claim + task')
    p_pro.add_argument('workspace', type=Path)
    p_pro.add_argument('exp_id')
    p_pro.add_argument('--claim', required=True)
    p_pro.add_argument('--title')
    p_pro.add_argument('--statement')
    p_pro.add_argument('--task-id')
    p_pro.add_argument('--expected-rev')
    p_pro.set_defaults(func=cmd_promote)

    p_add = sub.add_parser('add-task', help='Add a task with strict JSON frontmatter')
    p_add.add_argument('workspace', type=Path)
    p_add.add_argument('--id', required=True)
    p_add.add_argument('--title', required=True)
    p_add.add_argument('--kind', default='prep')
    p_add.add_argument('--executor', default='direct')
    p_add.add_argument('--stage', type=int)
    p_add.add_argument('--deps', action='append', default=[])
    p_add.add_argument('--inputs', action='append', default=[])
    p_add.add_argument('--outputs', action='append', default=[])
    p_add.add_argument('--slug')
    p_add.add_argument('--claim')
    p_add.add_argument('--criteria', action='append', default=[])
    p_add.add_argument('--expected-rev')
    p_add.set_defaults(func=cmd_add_task)

    p_st = sub.add_parser('status', help='Read-only workspace status')
    p_st.add_argument('workspace', type=Path)
    p_st.add_argument('--json', action='store_true')
    p_st.set_defaults(func=cmd_status)

    p_nx = sub.add_parser('next', help='Read-only next step handoff check')
    p_nx.add_argument('workspace', type=Path)
    p_nx.add_argument('--task')
    p_nx.add_argument('--json', action='store_true')
    p_nx.set_defaults(func=cmd_next)

    p_start = sub.add_parser('start', help='Start a task with pre-launch checks')
    p_start.add_argument('workspace', type=Path)
    p_start.add_argument('--task', required=True)
    p_start.add_argument('--owner')
    p_start.add_argument('--session')
    p_start.add_argument('--create-scope', action='store_true')
    p_start.add_argument('--scope-mode', choices=('write-scoped', 'readonly'), default='write-scoped')
    p_start.add_argument('--deny-read', action='append', default=[])
    p_start.add_argument('--allow-write', action='append', default=[])
    p_start.add_argument('--expected-rev')
    p_start.set_defaults(func=cmd_start)

    p_close = sub.add_parser('close', help='Accept/close a task and bind SHA-256 versions')
    p_close.add_argument('workspace', type=Path)
    p_close.add_argument('--task', required=True)
    p_close.add_argument('--result', choices=('complete', 'partial', 'blocked', 'dropped'), required=True)
    p_close.add_argument('--evidence', action='append', default=[])
    p_close.add_argument('--summary')
    p_close.add_argument('--conclusion')
    p_close.add_argument('--session')
    p_close.add_argument('--reason')
    p_close.add_argument('--skip-overview', action='store_true')
    p_close.add_argument('--expected-rev')
    p_close.set_defaults(func=cmd_close)

    p_re = sub.add_parser('reopen', help='Open a REOPEN decision package')
    p_re.add_argument('workspace', type=Path)
    p_re.add_argument('--task', required=True)
    p_re.add_argument('--classification', choices=('CLAIM_REFUTED', 'DESIGN_INVALID'), required=True)
    p_re.add_argument('--title', required=True)
    p_re.add_argument('--reason')
    p_re.add_argument('--evidence', action='append', default=[])
    p_re.add_argument('--affected', action='append', default=[])
    p_re.add_argument('--expected-rev')
    p_re.set_defaults(func=cmd_reopen)

    p_rc = sub.add_parser('reopen-close', help='Update REOPEN package status')
    p_rc.add_argument('workspace', type=Path)
    p_rc.add_argument('--id', required=True)
    p_rc.add_argument('--resolution', choices=('accepted', 'rejected', 'closed'), required=True)
    p_rc.add_argument('--note')
    p_rc.add_argument('--expected-rev')
    p_rc.set_defaults(func=cmd_reopen_close)

    p_sc = sub.add_parser('scope', help='Manage persisted PreToolUse scope policies')
    p_sc.add_argument('scope_action', choices=('start', 'stop', 'status', 'check'))
    p_sc.add_argument('workspace', type=Path)
    p_sc.add_argument('--key', default='default')
    p_sc.add_argument('--mode', choices=('readonly', 'write-scoped'), default='readonly')
    p_sc.add_argument('--allow-read', action='append', default=[])
    p_sc.add_argument('--deny-read', action='append', default=[])
    p_sc.add_argument('--allow-write', action='append', default=[])
    p_sc.add_argument('--deny-write', action='append', default=[])
    p_sc.add_argument('--allow-bash', action='store_true')
    p_sc.add_argument('--agent-id')
    p_sc.add_argument('--agent-type')
    p_sc.add_argument('--task')
    p_sc.add_argument('--ttl', type=int, default=3600)
    p_sc.add_argument('--all', action='store_true')
    p_sc.add_argument('--tool')
    p_sc.add_argument('--path')
    p_sc.add_argument('--command')
    p_sc.add_argument('--json', action='store_true')
    p_sc.add_argument('--expected-rev')
    p_sc.set_defaults(func=cmd_scope)

    p_lp = sub.add_parser('link-provider', help='Register an explicit external provider root')
    p_lp.add_argument('workspace', type=Path)
    p_lp.add_argument('--name', required=True)
    p_lp.add_argument('--root', type=Path, required=True)
    p_lp.add_argument('--kind', choices=('ars', 'nature', 'mcp', 'local'), default='ars')
    p_lp.add_argument('--priority', type=int, default=10)
    p_lp.add_argument('--capabilities', action='append', default=[])
    p_lp.add_argument('--expected-rev')
    p_lp.set_defaults(func=cmd_link_provider)

    p_pr = sub.add_parser('providers', help='List registered external providers')
    p_pr.add_argument('workspace', type=Path)
    p_pr.add_argument('--detect', action='store_true')
    p_pr.add_argument('--json', action='store_true')
    p_pr.set_defaults(func=cmd_providers)

    p_res = sub.add_parser('resolve', help='Resolve a provider for a capability via SPI')
    p_res.add_argument('workspace', type=Path)
    p_res.add_argument('capability', choices=wfh_tools.CAPABILITIES)
    p_res.add_argument('--no-fallback', action='store_true')
    p_res.add_argument('--json', action='store_true')
    p_res.set_defaults(func=cmd_resolve)

    p_run = sub.add_parser('run', help='Execute a command with reproducible manifest and figure sidecars')
    p_run.add_argument('workspace', type=Path)
    p_run.add_argument('--task')
    p_run.add_argument('--exp')
    p_run.add_argument('--input', action='append', default=[])
    p_run.add_argument('--output', action='append', default=[])
    p_run.add_argument('--name')
    p_run.add_argument('--cwd')
    p_run.add_argument('--timeout', type=int, default=600)
    p_run.add_argument('--no-env', action='store_true')
    p_run.add_argument('--bind', action='store_true')
    p_run.add_argument('--agent-id')
    p_run.add_argument('--agent-type')
    p_run.add_argument('--expected-rev')
    p_run.add_argument('command', nargs='*')
    p_run.set_defaults(func=cmd_run)

    p_cc = sub.add_parser('cite-check', help='Verify DOI/bibliography identity via CrossRef/OpenAlex')
    p_cc.add_argument('workspace', type=Path)
    p_cc.add_argument('--doi', action='append', default=[])
    p_cc.add_argument('--bib', action='append', default=[])
    p_cc.add_argument('--file', action='append', default=[])
    p_cc.add_argument('--timeout', type=int, default=10)
    p_cc.add_argument('--mailto')
    p_cc.add_argument('--sources', action='append', default=[])
    p_cc.add_argument('--offline', action='store_true')
    p_cc.add_argument('--search-title', action='store_true')
    p_cc.add_argument('--output')
    p_cc.add_argument('--json', action='store_true')
    p_cc.set_defaults(func=cmd_cite_check)

    p_dp = sub.add_parser('draft-prep', help='Prepare grounded context packet for single-section drafting')
    p_dp.add_argument('workspace', type=Path)
    p_dp.add_argument('--section', required=True)
    p_dp.add_argument('--claims')
    p_dp.add_argument('--bib', action='append', default=[])
    p_dp.add_argument('--verified')
    p_dp.add_argument('--json', action='store_true')
    p_dp.set_defaults(func=cmd_draft_prep)

    p_dc = sub.add_parser('draft-check', help='Gate drafted section for citations, placeholders, and claims')
    p_dc.add_argument('workspace', type=Path)
    p_dc.add_argument('draft_path')
    p_dc.add_argument('--claims')
    p_dc.add_argument('--bib', action='append', default=[])
    p_dc.add_argument('--verified')
    p_dc.add_argument('--strict-claims', action='store_true')
    p_dc.add_argument('--json', action='store_true')
    p_dc.set_defaults(func=cmd_draft_check)

    p_gr = sub.add_parser('graph', help='Export Explore/Confirm & Claim-Evidence lineage graph')
    p_gr.add_argument('workspace', type=Path)
    p_gr.add_argument('--mermaid', action='store_true')
    p_gr.add_argument('--output')
    p_gr.add_argument('--json', action='store_true')
    p_gr.set_defaults(func=cmd_graph)

    p_im = sub.add_parser('impact', help='Compute downstream blast radius and affected draft paragraphs')
    p_im.add_argument('workspace', type=Path)
    p_im.add_argument('targets', nargs='*')
    p_im.add_argument('--changed', action='store_true')
    p_im.add_argument('--json', action='store_true')
    p_im.set_defaults(func=cmd_impact)

    p_lp2 = sub.add_parser('loop', help='Run a bounded iterative compute loop with stop conditions')
    p_lp2.add_argument('workspace', type=Path)
    p_lp2.add_argument('--max-iter', type=int, default=5)
    p_lp2.add_argument('--budget-seconds', type=float, default=600)
    p_lp2.add_argument('--iter-timeout', type=float, default=300)
    p_lp2.add_argument('--stop-file')
    p_lp2.add_argument('--stop-regex')
    p_lp2.add_argument('--metric-spec')
    p_lp2.add_argument('--metric-mode', choices=('min', 'max'), default='min')
    p_lp2.add_argument('--metric-target', type=float)
    p_lp2.add_argument('--stop-on-error', action='store_true')
    p_lp2.add_argument('--task')
    p_lp2.add_argument('--exp')
    p_lp2.add_argument('--input', action='append', default=[])
    p_lp2.add_argument('--output', action='append', default=[])
    p_lp2.add_argument('--name')
    p_lp2.add_argument('--cwd')
    p_lp2.add_argument('--no-env', action='store_true')
    p_lp2.add_argument('--agent-id')
    p_lp2.add_argument('--agent-type')
    p_lp2.add_argument('command', nargs='*')
    p_lp2.set_defaults(func=cmd_loop)

    p_pk = sub.add_parser('pack', help='Inspect, validate, and apply domain packs')
    pk_sub = p_pk.add_subparsers(dest='pack_action', required=True)
    p_pk_list = pk_sub.add_parser('list', help='List available domain packs')
    p_pk_list.add_argument('--json', action='store_true')
    p_pk_list.set_defaults(func=cmd_pack)
    p_pk_show = pk_sub.add_parser('show', help='Show details for one domain pack')
    p_pk_show.add_argument('name')
    p_pk_show.add_argument('--json', action='store_true')
    p_pk_show.set_defaults(func=cmd_pack)
    p_pk_val = pk_sub.add_parser('validate', help='Validate all bundled domain packs')
    p_pk_val.add_argument('--json', action='store_true')
    p_pk_val.set_defaults(func=cmd_pack)
    p_pk_app = pk_sub.add_parser('apply', help='Idempotently activate a domain pack in a workspace')
    p_pk_app.add_argument('workspace', type=Path)
    p_pk_app.add_argument('name')
    p_pk_app.add_argument('--no-brief', action='store_true')
    p_pk_app.add_argument('--no-terms', action='store_true')
    p_pk_app.add_argument('--expected-rev')
    p_pk_app.add_argument('--json', action='store_true')
    p_pk_app.set_defaults(func=cmd_pack)

    p_rp = sub.add_parser('review-prep', help='Build read-only adversarial dossier for wfh-reviewer2')
    p_rp.add_argument('workspace', type=Path)
    p_rp.add_argument('--target')
    p_rp.add_argument('--pack', action='append', default=[])
    p_rp.add_argument('--verified')
    p_rp.add_argument('--output')
    p_rp.add_argument('--json', action='store_true')
    p_rp.set_defaults(func=cmd_review_prep)

    p_wb = sub.add_parser('workbench', help='Generate offline single-file HTML research workbench')
    p_wb.add_argument('workspace', type=Path)
    p_wb.add_argument('--output', default=wfh_workbench.DEFAULT_FILENAME)
    p_wb.add_argument('--refresh-existing', action='store_true')
    p_wb.add_argument('--json', action='store_true')
    p_wb.set_defaults(func=cmd_workbench)

    p_sy = sub.add_parser('sync', help='Regenerate derived FLOW.md and refresh overview/workbench')
    p_sy.add_argument('workspace', type=Path)
    p_sy.add_argument('--with-overview', action='store_true')
    p_sy.add_argument('--with-workbench', action='store_true')
    p_sy.add_argument('--expected-rev')
    p_sy.set_defaults(func=cmd_sync)

    p_doc = sub.add_parser('doctor', help='Read-only workspace integrity audit')
    p_doc.add_argument('workspace', type=Path)
    p_doc.add_argument('--json', action='store_true')
    p_doc.set_defaults(func=cmd_doctor)

    p_mig = sub.add_parser('migrate', help='Migrate legacy workspace to JSON frontmatter')
    p_mig.add_argument('workspace', type=Path)
    p_mig.add_argument('--dry-run', action='store_true')
    p_mig.add_argument('--force', action='store_true')
    p_mig.add_argument('--expected-rev')
    p_mig.set_defaults(func=cmd_migrate)

    p_fp = sub.add_parser('fingerprint', help='Compute canonical SHA-256 JSON for paths')
    p_fp.add_argument('workspace', type=Path)
    p_fp.add_argument('paths', nargs='+')
    p_fp.set_defaults(func=cmd_fingerprint)

    p_ce = sub.add_parser('check-evidence', help='Check evidence versions for a task')
    p_ce.add_argument('workspace', type=Path)
    p_ce.add_argument('task_path')
    p_ce.set_defaults(func=cmd_check_evidence)

    return parser


def main(argv=None):
    parser = build_parser()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    forced_cmd = None
    if raw_argv and raw_argv[0] in ('run', 'loop') and '--' in raw_argv:
        sep = raw_argv.index('--')
        forced_cmd = raw_argv[sep + 1:]
        raw_argv = raw_argv[:sep]
    args = parser.parse_args(raw_argv)
    if forced_cmd is not None:
        args.command = forced_cmd
    try:
        return args.func(args)
    except KernelError as exc:
        _emit({'error': exc.code, 'message': exc.message, **exc.details})
        return exc.exit_code
    except (OSError, ValueError, KeyError) as exc:
        _emit({'error': 'EXECUTION_FAILURE', 'message': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
