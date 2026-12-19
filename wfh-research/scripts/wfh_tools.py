#!/usr/bin/env python3
"""First-party deterministic tools and thin provider SPI for wfh-science-skills (stdlib)."""

from datetime import datetime, timezone
from difflib import SequenceMatcher
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from wfh_core import (  # noqa: E402
    Markdown,
    atomic_write_json,
    atomic_write_text,
    canonical_cli_path,
    evaluate_scope,
    evidence_digest,
    file_sha256,
    normalize_rel_path,
    scan_directory,
    slugify,
)


CAPABILITIES = (
    'literature.search',
    'paper.retrieve',
    'citation.verify',
    'manuscript.draft',
    'manuscript.review',
    'manuscript.export',
    'analysis.run',
)

DEFAULT_KIND_CAPABILITIES = {
    'ars': CAPABILITIES[:6],
    'nature': CAPABILITIES[:6],
    'mcp': (),
    'local': (),
}

BUILTIN_FALLBACKS = (
    {
        'name': 'builtin:wfhctl-run',
        'kind': 'builtin',
        'capability': 'analysis.run',
        'priority': 1000,
        'fallback': True,
        'note': '内置零依赖执行追踪（wfhctl run），生成 run-manifest 与图表 sidecar。',
    },
    {
        'name': 'builtin:wfhctl-cite-check',
        'kind': 'builtin',
        'capability': 'citation.verify',
        'priority': 1000,
        'fallback': True,
        'note': '仅核验 DOI 与书目身份，不做全文蕴含',
    },
    {
        'name': 'builtin:wfh-writing',
        'kind': 'builtin',
        'capability': 'manuscript.draft',
        'priority': 1000,
        'fallback': True,
        'note': '内置受约束单节起草（/wfh-writing），强制经 draft-prep/draft-check 门控。',
    },
)

LOCAL_TOOL_NAMES = ('python3', 'Rscript', 'uv', 'pandoc', 'typst', 'xelatex', 'pdflatex')
EXPORT_TOOL_NAMES = ('pandoc', 'typst', 'xelatex', 'pdflatex')
FIGURE_SUFFIXES = frozenset({'.png', '.jpg', '.jpeg', '.svg', '.pdf'})

SCOPE_DISCLAIMER = (
    'identity-only; metadata checked against CrossRef/OpenAlex — '
    'full-text entailment NOT verified'
)

DOI_CORE_RE = re.compile(r'^10\.\d{4,9}/\S+$')
DOI_TEXT_RE = re.compile(r'10\.\d{4,9}/[^\s"\'<>\]}]+')
YEAR_RE = re.compile(r'\b(1[89]\d{2}|20\d{2})\b')
FENCE_RE = re.compile(r'(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$')
INLINE_CODE_RE = re.compile(r'`[^`\n]*`')
PANDOC_BRACKET_RE = re.compile(r'\[[^\[\]]*@[A-Za-z0-9_.:+-]+[^\[\]]*\]')
PANDOC_KEY_RE = re.compile(r'(?<![A-Za-z0-9_])@([A-Za-z0-9_.:+-]+)')
LATEX_CITE_RE = re.compile(r'\\(?:no)?cite[a-zA-Z*]*\s*(?:\[[^\]]*\]\s*)*\{([^}]+)\}')
PLACEHOLDER_RE = re.compile(
    r'\[\s*(?:citation|cite|todo|tbd|ref)\s*\]|\bet\s+al\.,?\s*(?:YYYY|XXXX)\b',
    re.I,
)
CLAIM_REF_RE = re.compile(r'(?:主张\s*|\bclaim\s+|\[)(C\d+)(?![A-Za-z0-9_])')
CLAIM_STRICT_RE = re.compile(r'(?<![A-Za-z0-9_])(C\d+)(?![A-Za-z0-9_])')
CLAIM_ID_RE = re.compile(r'(?<![A-Za-z0-9_])(C\d+)(?![A-Za-z0-9_])')
RUN_DIR_RE = re.compile(r'^RUN-(\d{4,})(?:-|$)')


class ScopeDeniedError(PermissionError):
    """Raised when execute_run violates the active scope policy."""


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


# ---------------------------------------------------------------------------
# 1. Thin Provider SPI
# ---------------------------------------------------------------------------

def detect_local_tools(which_fn=None):
    """Detect available local CLI tools for analysis and manuscript export."""
    locator = which_fn or shutil.which
    detected = {}
    for name in LOCAL_TOOL_NAMES:
        path = locator(name)
        if path:
            detected[name] = path
    return detected


def resolve_provider(linked_providers, capability, *, allow_fallback=True, local_tools=None):
    """Resolve the highest-priority provider for a capability with explicit fallback trace."""
    if capability not in CAPABILITIES:
        raise ValueError(f'未知能力：{capability}（可选：{", ".join(CAPABILITIES)}）')
    candidates = []
    skipped = []
    for raw in linked_providers or ():
        if not isinstance(raw, dict):
            continue
        caps = raw.get('capabilities') or []
        if capability not in caps:
            continue
        item = {
            'name': str(raw.get('name') or 'unnamed'),
            'kind': str(raw.get('kind') or 'local'),
            'root': raw.get('root'),
            'version': raw.get('version'),
            'priority': int(raw.get('priority', 100)),
            'fallback': False,
            'note': raw.get('note'),
        }
        if raw.get('reachable', True):
            candidates.append(item)
        else:
            skipped.append({**item, 'reason': 'unreachable'})

    if capability == 'manuscript.export':
        tools = detect_local_tools() if local_tools is None else dict(local_tools)
        for tool in EXPORT_TOOL_NAMES:
            if tools.get(tool):
                candidates.append({
                    'name': f'local:{tool}',
                    'kind': 'local',
                    'path': tools[tool],
                    'priority': 500,
                    'fallback': True,
                    'note': f'本地导出工具（{tool}），未连接外部写作插件。',
                })

    if allow_fallback:
        for fb in BUILTIN_FALLBACKS:
            if fb['capability'] == capability:
                candidates.append({
                    'name': fb['name'],
                    'kind': fb['kind'],
                    'priority': fb['priority'],
                    'fallback': True,
                    'note': fb['note'],
                })

    candidates.sort(key=lambda entry: (int(entry.get('priority', 1000)), str(entry.get('name', ''))))
    selected = candidates[0] if candidates else None
    fallback_used = bool(selected and selected.get('fallback'))
    degraded_note = selected.get('note') if fallback_used else None
    return {
        'capability': capability,
        'selected': selected,
        'fallback_used': fallback_used,
        'degraded_note': degraded_note,
        'candidates': candidates,
        'skipped': skipped,
    }


# ---------------------------------------------------------------------------
# 2. Experiment Execution Tracer
# ---------------------------------------------------------------------------

def _capture_packages():
    seen = {}
    try:
        for dist in importlib.metadata.distributions():
            name = (dist.metadata.get('Name') if dist.metadata else None) or ''
            version = dist.version or ''
            if name:
                seen[name.lower()] = f'{name}=={version}'
    except Exception:  # pragma: no cover - defensive against broken dist-info
        return []
    return sorted(seen.values(), key=str.lower)


def _allocate_run_dir(root, slug):
    runs_root = root / 'runs'
    runs_root.mkdir(parents=True, exist_ok=True)
    max_num = 0
    for child in runs_root.iterdir():
        match = RUN_DIR_RE.match(child.name)
        if match:
            max_num = max(max_num, int(match[1]))
    for offset in range(1, 1000):
        run_id = f'RUN-{max_num + offset:04d}'
        run_dir = runs_root / f'{run_id}-{slug}'
        try:
            run_dir.mkdir(parents=False, exist_ok=False)
            return run_id, run_dir
        except FileExistsError:
            continue
    raise RuntimeError('无法分配新的 RUN 目录编号')


def _write_figure_sidecar(root, fig_path, *, run_id, manifest_rel, task, experiment, command, input_hashes, created_at):
    root_resolved = root.resolve()
    fig_resolved = fig_path.resolve()
    if not fig_resolved.is_relative_to(root_resolved):
        return None
    if fig_path.name.endswith('.meta.json') or fig_path.suffix.lower() not in FIGURE_SUFFIXES:
        return None
    if not fig_path.is_file() or fig_path.stat().st_size == 0:
        return None
    fig_rel = fig_resolved.relative_to(root_resolved).as_posix()
    sidecar_path = fig_path.with_name(fig_path.name + '.meta.json')
    sidecar_data = {
        'schema_version': 1,
        'figure': fig_rel,
        'run_id': run_id,
        'manifest': manifest_rel,
        'task': task,
        'experiment': experiment,
        'command': list(command),
        'inputs': dict(input_hashes),
        'figure_sha256': file_sha256(fig_path, fig_rel),
        'created_at': created_at,
    }
    atomic_write_json(sidecar_path, sidecar_data)
    return sidecar_path.resolve().relative_to(root_resolved).as_posix()


def execute_run(
    root,
    command,
    *,
    task=None,
    experiment=None,
    inputs=(),
    outputs=(),
    name=None,
    cwd=None,
    timeout=600,
    capture_env=True,
    scope=None,
    extra_env=None,
):
    """Execute a command with shell=False, hash inputs/outputs, and write run-manifest.json."""
    ws = Path(root).resolve()
    cmd = list(command or ())
    if cmd and cmd[0] == '--':
        cmd = cmd[1:]
    if not cmd:
        raise ValueError('run 命令不能为空')
    cmd = [str(part) for part in cmd]

    cwd_rel = '.'
    run_cwd = ws
    if cwd is not None and str(cwd).strip() not in ('', '.'):
        norm_cwd, err, _ = normalize_rel_path(ws, str(cwd))
        if err or not norm_cwd:
            raise ValueError(err or f'cwd 无效：{cwd}')
        candidate_cwd = (ws / norm_cwd).resolve()
        if not candidate_cwd.is_dir() or not candidate_cwd.is_relative_to(ws):
            raise ValueError(f'cwd 不存在或超出工作区：{cwd}')
        cwd_rel = norm_cwd
        run_cwd = candidate_cwd

    if scope is not None:
        allowed, reason = evaluate_scope(ws, scope, 'Bash', {'command': shlex.join(cmd)})
        if not allowed:
            raise ScopeDeniedError(reason)
        for inp in inputs or ():
            allowed, reason = evaluate_scope(ws, scope, 'Read', {'file_path': str(inp)})
            if not allowed:
                raise ScopeDeniedError(reason)
        for out in outputs or ():
            allowed, reason = evaluate_scope(ws, scope, 'Write', {'file_path': str(out)})
            if not allowed:
                raise ScopeDeniedError(reason)

    input_hashes = {}
    for raw_inp in inputs or ():
        norm_inp = canonical_cli_path(ws, str(raw_inp))
        input_hashes[norm_inp] = evidence_digest(ws, norm_inp)

    norm_outputs = []
    for raw_out in outputs or ():
        norm_out = canonical_cli_path(ws, str(raw_out))
        if norm_out not in norm_outputs:
            norm_outputs.append(norm_out)

    slug = slugify(name or task or experiment or Path(cmd[0]).stem, fallback='run')
    run_id, run_dir = _allocate_run_dir(ws, slug)
    run_rel = run_dir.relative_to(ws).as_posix()
    manifest_rel = f'{run_rel}/run-manifest.json'
    stdout_rel = f'{run_rel}/stdout.log'
    stderr_rel = f'{run_rel}/stderr.log'

    packages = _capture_packages() if capture_env else []
    py_info = {
        'version': sys.version.split()[0],
        'executable': sys.executable,
    } if capture_env else None
    plat_info = platform.platform() if capture_env else None

    run_env = None
    if extra_env:
        run_env = dict(os.environ)
        for k, v in extra_env.items():
            run_env[str(k)] = str(v)

    started_at = _now_iso()
    t0 = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(run_cwd),
            shell=False,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            env=run_env,
        )
        exit_code = int(proc.returncode)
        stdout_text = proc.stdout or ''
        stderr_text = proc.stderr or ''
    except subprocess.TimeoutExpired as exc:
        exit_code = 124
        timed_out = True
        raw_out = exc.stdout if exc.stdout is not None else ''
        raw_err = exc.stderr if exc.stderr is not None else ''
        stdout_text = raw_out.decode('utf-8', errors='replace') if isinstance(raw_out, bytes) else str(raw_out)
        stderr_text = raw_err.decode('utf-8', errors='replace') if isinstance(raw_err, bytes) else str(raw_err)
    duration = round(time.monotonic() - t0, 4)
    finished_at = _now_iso()

    atomic_write_text(ws / stdout_rel, stdout_text)
    atomic_write_text(ws / stderr_rel, stderr_text)

    output_hashes = {}
    missing_outputs = []
    invalid_outputs = []
    sidecars = []
    ws_resolved = ws.resolve()

    for norm_out in norm_outputs:
        out_path = ws / norm_out
        if out_path.is_symlink() and not out_path.resolve().is_relative_to(ws_resolved):
            invalid_outputs.append(norm_out)
            continue
        if out_path.is_file():
            if out_path.stat().st_size == 0:
                missing_outputs.append(norm_out)
                continue
            sc = _write_figure_sidecar(
                ws, out_path,
                run_id=run_id, manifest_rel=manifest_rel, task=task,
                experiment=experiment, command=cmd, input_hashes=input_hashes,
                created_at=finished_at,
            )
            if sc:
                sidecars.append(sc)
            output_hashes[norm_out] = evidence_digest(ws, norm_out)
        elif out_path.is_dir():
            nonempty, _, has_escape = scan_directory(ws, out_path)
            if has_escape:
                invalid_outputs.append(norm_out)
                continue
            if nonempty == 0:
                missing_outputs.append(norm_out)
                continue
            # Write figure sidecars BEFORE hashing the directory so subsequent fingerprints match.
            for child in sorted(out_path.rglob('*')):
                if not child.is_file() or child.name.endswith('.meta.json'):
                    continue
                if not child.resolve().is_relative_to(ws_resolved):
                    continue
                sc = _write_figure_sidecar(
                    ws, child,
                    run_id=run_id, manifest_rel=manifest_rel, task=task,
                    experiment=experiment, command=cmd, input_hashes=input_hashes,
                    created_at=finished_at,
                )
                if sc:
                    sidecars.append(sc)
            output_hashes[norm_out] = evidence_digest(ws, norm_out)
        else:
            missing_outputs.append(norm_out)

    manifest = {
        'schema_version': 1,
        'run_id': run_id,
        'task': task,
        'experiment': experiment,
        'command': cmd,
        'cwd': cwd_rel,
        'started_at': started_at,
        'finished_at': finished_at,
        'duration_seconds': duration,
        'exit_code': exit_code,
        'timed_out': timed_out,
        'inputs': input_hashes,
        'outputs': output_hashes,
        'missing_outputs': missing_outputs,
        'invalid_outputs': invalid_outputs,
        'sidecars': sidecars,
        'stdout_log': stdout_rel,
        'stderr_log': stderr_rel,
        'python': py_info,
        'platform': plat_info,
        'packages_count': len(packages),
        'packages': packages,
    }
    atomic_write_json(ws / manifest_rel, manifest)
    return manifest, manifest_rel


LOOP_DIR_RE = re.compile(r'^LOOP-(\d{4,})(?:-|$)')


def _allocate_loop_dir(root, slug):
    runs_root = root / 'runs'
    runs_root.mkdir(parents=True, exist_ok=True)
    max_num = 0
    for child in runs_root.iterdir():
        match = LOOP_DIR_RE.match(child.name)
        if match:
            max_num = max(max_num, int(match[1]))
    for offset in range(1, 1000):
        loop_id = f'LOOP-{max_num + offset:04d}'
        loop_dir = runs_root / f'{loop_id}-{slug}'
        try:
            loop_dir.mkdir(parents=False, exist_ok=False)
            return loop_id, loop_dir
        except FileExistsError:
            continue
    raise RuntimeError('无法分配新的 LOOP 目录编号')


def _read_metric_value(ws, metric_spec):
    if not metric_spec or ':' not in str(metric_spec):
        return None
    raw_rel, dotted = str(metric_spec).split(':', 1)
    try:
        norm = canonical_cli_path(ws, raw_rel.strip())
    except ValueError:
        return None
    path = ws / norm
    if not path.is_file():
        return None
    try:
        cur = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    for part in dotted.strip().split('.'):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    if isinstance(cur, bool) or not isinstance(cur, (int, float)):
        return None
    return float(cur)


def execute_loop(
    root,
    command,
    *,
    max_iter=5,
    budget_seconds=600,
    stop_file=None,
    stop_regex=None,
    metric_spec=None,
    metric_mode='min',
    metric_target=None,
    task=None,
    experiment=None,
    inputs=(),
    outputs=(),
    name=None,
    cwd=None,
    iter_timeout=300,
    capture_env=True,
    scope=None,
    stop_on_error=False,
):
    """Run a bounded iterative compute loop with explicit stop conditions and loop-manifest.json."""
    ws = Path(root).resolve()
    try:
        max_iter_int = int(max_iter)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'max_iter 无效：{max_iter}') from exc
    if max_iter_int < 1 or max_iter_int > 50:
        raise ValueError(f'max_iter 须在 1–50 之间：{max_iter_int}')
    try:
        budget_val = float(budget_seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'budget_seconds 无效：{budget_seconds}') from exc
    if budget_val < 1:
        raise ValueError(f'budget_seconds 须 ≥ 1：{budget_val}')
    if metric_mode not in ('min', 'max'):
        raise ValueError(f'metric_mode 须为 min 或 max：{metric_mode}')

    cmd_template = list(command or ())
    if cmd_template and cmd_template[0] == '--':
        cmd_template = cmd_template[1:]
    if not cmd_template:
        raise ValueError('loop 命令不能为空')
    cmd_template = [str(part) for part in cmd_template]

    compiled_re = re.compile(stop_regex) if stop_regex else None
    norm_stop_file = canonical_cli_path(ws, stop_file) if stop_file else None
    if metric_spec and ':' not in str(metric_spec):
        raise ValueError(f'metric_spec 须为 path:dotted.key 格式：{metric_spec}')

    # Pre-check scope before allocating loop directory
    if scope is not None:
        first_cmd = [tok.replace('{iter}', '1') for tok in cmd_template]
        allowed, reason = evaluate_scope(ws, scope, 'Bash', {'command': shlex.join(first_cmd)})
        if not allowed:
            raise ScopeDeniedError(reason)
        for inp in inputs or ():
            allowed, reason = evaluate_scope(ws, scope, 'Read', {'file_path': str(inp)})
            if not allowed:
                raise ScopeDeniedError(reason)
        for out in outputs or ():
            allowed, reason = evaluate_scope(ws, scope, 'Write', {'file_path': str(out)})
            if not allowed:
                raise ScopeDeniedError(reason)

    slug = slugify(name or task or experiment or Path(cmd_template[0]).stem, fallback='loop')
    loop_id, loop_dir = _allocate_loop_dir(ws, slug)
    loop_manifest_rel = f'{loop_dir.relative_to(ws).as_posix()}/loop-manifest.json'

    t_start = time.monotonic()
    started_at = _now_iso()
    iterations = []
    best_iter = None
    best_metric = None
    stop_reason = 'max_iter'

    for idx in range(1, max_iter_int + 1):
        elapsed = time.monotonic() - t_start
        remaining = budget_val - elapsed
        if idx > 1 and remaining <= 0:
            stop_reason = 'budget_exceeded'
            break

        iter_cmd = [tok.replace('{iter}', str(idx)) for tok in cmd_template]
        effective_timeout = min(float(iter_timeout), max(1.0, remaining))
        run_manifest, run_rel = execute_run(
            ws,
            iter_cmd,
            task=task,
            experiment=experiment,
            inputs=inputs,
            outputs=outputs,
            name=f'{slug}-i{idx}',
            cwd=cwd,
            timeout=effective_timeout,
            capture_env=capture_env,
            scope=scope,
            extra_env={'WFH_LOOP_ID': loop_id, 'WFH_LOOP_ITER': str(idx)},
        )
        metric_val = _read_metric_value(ws, metric_spec) if metric_spec else None
        if metric_val is not None:
            is_better = (
                best_metric is None
                or (metric_mode == 'min' and metric_val < best_metric)
                or (metric_mode == 'max' and metric_val > best_metric)
            )
            if is_better:
                best_metric = metric_val
                best_iter = idx

        iterations.append({
            'iter': idx,
            'run_id': run_manifest['run_id'],
            'manifest': run_rel,
            'exit_code': run_manifest['exit_code'],
            'timed_out': run_manifest['timed_out'],
            'duration_seconds': run_manifest['duration_seconds'],
            'metric': metric_val,
        })

        if norm_stop_file:
            sf = ws / norm_stop_file
            if sf.is_file() and sf.stat().st_size > 0:
                stop_reason = 'stop_file'
                break
        if compiled_re is not None and run_manifest['exit_code'] == 0:
            stdout_txt = (ws / run_manifest['stdout_log']).read_text(encoding='utf-8', errors='replace')
            stderr_txt = (ws / run_manifest['stderr_log']).read_text(encoding='utf-8', errors='replace')
            if compiled_re.search(stdout_txt) or compiled_re.search(stderr_txt):
                stop_reason = 'stop_regex'
                break
        if metric_target is not None and metric_val is not None and run_manifest['exit_code'] == 0:
            target_f = float(metric_target)
            if (metric_mode == 'min' and metric_val <= target_f) or (
                metric_mode == 'max' and metric_val >= target_f
            ):
                stop_reason = 'metric_target'
                break
        if stop_on_error and run_manifest['exit_code'] != 0:
            stop_reason = 'iteration_error'
            break
        if run_manifest['timed_out'] and (time.monotonic() - t_start) >= budget_val:
            stop_reason = 'budget_exceeded'
            break

    converged = stop_reason in ('stop_file', 'stop_regex', 'metric_target')
    manifest = {
        'schema_version': 1,
        'loop_id': loop_id,
        'task': task,
        'experiment': experiment,
        'command_template': cmd_template,
        'max_iter': max_iter_int,
        'budget_seconds': budget_val,
        'completed_iters': len(iterations),
        'stop_reason': stop_reason,
        'converged': converged,
        'metric_spec': metric_spec,
        'metric_mode': metric_mode if metric_spec else None,
        'metric_target': metric_target,
        'best_iter': best_iter,
        'best_metric': best_metric,
        'started_at': started_at,
        'finished_at': _now_iso(),
        'elapsed_seconds': round(time.monotonic() - t_start, 4),
        'iterations': iterations,
    }
    atomic_write_json(ws / loop_manifest_rel, manifest)
    return manifest, loop_manifest_rel


# ---------------------------------------------------------------------------
# 3. Zero-dependency DOI / Bibliography Verifier
# ---------------------------------------------------------------------------

def normalize_doi(raw):
    """Normalize a DOI string and validate its basic CrossRef/ISO prefix shape."""
    if not raw:
        return None
    cleaned = str(raw).strip()
    cleaned = re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', cleaned, flags=re.I)
    cleaned = cleaned.strip().rstrip('.,;)]}>')
    cleaned = cleaned.lower()
    if not DOI_CORE_RE.fullmatch(cleaned):
        return None
    return cleaned


def extract_dois_from_text(text):
    """Extract unique normalized DOIs from free text in order of appearance."""
    seen = set()
    dois = []
    for match in DOI_TEXT_RE.findall(str(text or '')):
        doi = normalize_doi(match)
        if doi and doi not in seen:
            seen.add(doi)
            dois.append(doi)
    return dois


def _clean_bib_value(value):
    text = re.sub(r'\s+', ' ', str(value or '').strip())
    while len(text) >= 2 and ((text[0] == '{' and text[-1] == '}') or (text[0] == '"' and text[-1] == '"')):
        if text[0] == '{':
            depth = 0
            balanced = True
            for idx, ch in enumerate(text):
                if ch == '{':
                    depth += 1
                elif ch == '}':
                    depth -= 1
                    if depth == 0 and idx != len(text) - 1:
                        balanced = False
                        break
            if not balanced or depth != 0:
                break
        text = text[1:-1].strip()
    return text


def _read_balanced_braces(text, start):
    depth = 0
    idx = start
    while idx < len(text):
        ch = text[idx]
        if ch == '\\' and idx + 1 < len(text):
            idx += 2
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return text[start + 1:idx], idx + 1
        idx += 1
    return text[start + 1:], len(text)


def _read_quoted(text, start):
    idx = start + 1
    while idx < len(text):
        ch = text[idx]
        if ch == '\\' and idx + 1 < len(text):
            idx += 2
            continue
        if ch == '"':
            return text[start + 1:idx], idx + 1
        idx += 1
    return text[start + 1:], len(text)


def _parse_bib_fields(body):
    parsed = {}
    idx = 0
    n = len(body)
    while idx < n:
        while idx < n and body[idx] in ' \t\r\n,':
            idx += 1
        if idx >= n:
            break
        name_match = re.match(r'[A-Za-z][A-Za-z0-9_:-]*', body[idx:])
        if not name_match:
            idx += 1
            continue
        field_name = name_match[0].lower()
        idx += name_match.end()
        while idx < n and body[idx] in ' \t\r\n':
            idx += 1
        if idx >= n or body[idx] != '=':
            continue
        idx += 1
        while idx < n and body[idx] in ' \t\r\n':
            idx += 1
        if idx >= n:
            break
        if body[idx] == '{':
            val, idx = _read_balanced_braces(body, idx)
        elif body[idx] == '"':
            val, idx = _read_quoted(body, idx)
        else:
            start = idx
            while idx < n and body[idx] not in ',\r\n':
                idx += 1
            val = body[start:idx]
        parsed[field_name] = _clean_bib_value(val)
    return parsed


def parse_bibtex(text):
    """Parse BibTeX entries with balanced-brace support, skipping @comment/@preamble/@string."""
    entries = []
    idx = 0
    src = str(text or '')
    n = len(src)
    while idx < n:
        at = src.find('@', idx)
        if at == -1:
            break
        type_match = re.match(r'@([A-Za-z]+)\s*([{(])', src[at:])
        if not type_match:
            idx = at + 1
            continue
        entry_type = type_match[1].lower()
        open_ch = type_match[2]
        close_ch = '}' if open_ch == '{' else ')'
        start = at + type_match.end() - 1
        depth = 0
        pos = start
        while pos < n:
            ch = src[pos]
            if ch == '\\' and pos + 1 < n:
                pos += 2
                continue
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    break
            pos += 1
        raw_inner = src[start + 1:pos]
        idx = pos + 1
        if entry_type in ('comment', 'preamble', 'string'):
            continue
        comma = raw_inner.find(',')
        if comma == -1:
            continue
        key = raw_inner[:comma].strip()
        if not key:
            continue
        field_map = _parse_bib_fields(raw_inner[comma + 1:])
        raw_doi = field_map.get('doi', '')
        entries.append({
            'key': key,
            'entry_type': entry_type,
            'title': field_map.get('title', ''),
            'author': field_map.get('author', ''),
            'year': field_map.get('year', ''),
            'doi': normalize_doi(raw_doi) or '',
            'journal': field_map.get('journal') or field_map.get('booktitle') or '',
        })
    return entries


def _default_fetcher(url, headers, timeout):
    req = urllib.request.Request(url, headers=dict(headers or {}))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, 'status', 200)
            body = resp.read().decode('utf-8', errors='replace')
            data = json.loads(body) if body.strip() else None
            return status, data
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
        raise ConnectionError(str(exc)) from exc
    except ValueError as exc:
        raise ConnectionError(f'响应 JSON 无法解析：{exc}') from exc


def _headers(mailto=None):
    agent = 'wfh-science-skills/4.0'
    if mailto:
        agent = f'{agent} (mailto:{mailto})'
    return {'User-Agent': agent, 'Accept': 'application/json'}


def _extract_year(val):
    match = YEAR_RE.search(str(val or ''))
    return int(match[1]) if match else None


def _normalize_text_for_match(text):
    cleaned = re.sub(r'[{}]', '', str(text or ''))
    cleaned = re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]+', ' ', cleaned).strip().lower()
    return cleaned


def _first_author_surname(author_str):
    if not author_str:
        return ''
    first = re.split(r'\s+and\s+', str(author_str).strip(), maxsplit=1)[0].strip()
    first = re.sub(r'[{}]', '', first)
    if ',' in first:
        surname = first.split(',', 1)[0].strip()
    else:
        parts = first.split()
        surname = parts[-1] if parts else ''
    return re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]+', '', surname).lower()


def _query_crossref(doi, *, fetcher, timeout, mailto):
    url = f'https://api.crossref.org/works/{urllib.parse.quote(doi, safe="")}'
    if mailto:
        url = f'{url}?mailto={urllib.parse.quote(mailto, safe="")}'
    status, payload = fetcher(url, _headers(mailto), timeout)
    if status == 404:
        return 'not_found', None
    if status != 200 or not isinstance(payload, dict):
        raise ConnectionError(f'CrossRef HTTP {status}')
    msg = payload.get('message') if isinstance(payload.get('message'), dict) else {}
    titles = msg.get('title') or []
    title = str(titles[0]) if titles else ''
    authors = msg.get('author') or []
    author = ''
    if authors and isinstance(authors[0], dict):
        family = str(authors[0].get('family') or '')
        given = str(authors[0].get('given') or '')
        author = f'{family}, {given}'.strip(', ') if family else given
    year = None
    for date_key in ('published-print', 'published-online', 'issued', 'created'):
        part = msg.get(date_key)
        if isinstance(part, dict):
            date_parts = part.get('date-parts') or []
            if date_parts and date_parts[0]:
                year = _extract_year(date_parts[0][0])
                if year:
                    break
    journals = msg.get('container-title') or []
    journal = str(journals[0]) if journals else ''
    retracted = False
    for upd in msg.get('update-to') or []:
        if isinstance(upd, dict) and str(upd.get('type') or '').lower() == 'retraction':
            retracted = True
            break
    relation = msg.get('relation')
    if isinstance(relation, dict) and relation.get('is-retracted-by'):
        retracted = True
    return 'found', {
        'doi': normalize_doi(msg.get('DOI') or doi) or doi,
        'title': title,
        'author': author,
        'year': str(year) if year else '',
        'journal': journal,
        'retracted': retracted,
        'source': 'crossref',
    }


def _parse_openalex_work(work, fallback_doi=''):
    title = str(work.get('title') or '')
    authorships = work.get('authorships') or []
    author = ''
    if authorships and isinstance(authorships[0], dict):
        auth_obj = authorships[0].get('author')
        if isinstance(auth_obj, dict):
            author = str(auth_obj.get('display_name') or '')
    year = _extract_year(work.get('publication_year'))
    journal = ''
    primary = work.get('primary_location')
    if isinstance(primary, dict) and isinstance(primary.get('source'), dict):
        journal = str(primary['source'].get('display_name') or '')
    return {
        'doi': normalize_doi(work.get('doi') or fallback_doi) or fallback_doi,
        'title': title,
        'author': author,
        'year': str(year) if year else '',
        'journal': journal,
        'retracted': bool(work.get('is_retracted', False)),
        'source': 'openalex',
    }


def _query_openalex(doi, *, fetcher, timeout, mailto):
    encoded = urllib.parse.quote(f'https://doi.org/{doi}', safe='')
    url = f'https://api.openalex.org/works/{encoded}'
    if mailto:
        url = f'{url}?mailto={urllib.parse.quote(mailto, safe="")}'
    status, payload = fetcher(url, _headers(mailto), timeout)
    if status == 404:
        return 'not_found', None
    if status != 200 or not isinstance(payload, dict):
        raise ConnectionError(f'OpenAlex HTTP {status}')
    return 'found', _parse_openalex_work(payload, fallback_doi=doi)


def _search_openalex_title(title, *, fetcher, timeout, mailto):
    if not title:
        return None
    query = urllib.parse.quote(title, safe='')
    url = f'https://api.openalex.org/works?search={query}&per-page=3'
    if mailto:
        url = f'{url}&mailto={urllib.parse.quote(mailto, safe="")}'
    status, payload = fetcher(url, _headers(mailto), timeout)
    if status != 200 or not isinstance(payload, dict):
        raise ConnectionError(f'OpenAlex search HTTP {status}')
    norm_target = _normalize_text_for_match(title)
    best_ratio = 0.0
    best_work = None
    for work in payload.get('results') or []:
        if not isinstance(work, dict):
            continue
        cand_norm = _normalize_text_for_match(work.get('title') or '')
        if not cand_norm:
            continue
        ratio = SequenceMatcher(None, norm_target, cand_norm).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_work = work
    if best_work is not None and best_ratio >= 0.85:
        record = _parse_openalex_work(best_work)
        record['title_similarity'] = round(best_ratio, 4)
        return record
    return None


def _compare_metadata(entry, remote):
    mismatches = []
    local_title = _normalize_text_for_match(entry.get('title') or '')
    remote_title = _normalize_text_for_match(remote.get('title') or '')
    if local_title and remote_title:
        ratio = SequenceMatcher(None, local_title, remote_title).ratio()
        if ratio < 0.85:
            mismatches.append({'field': 'title_mismatch', 'expected': entry.get('title'), 'actual': remote.get('title'), 'similarity': round(ratio, 4)})
    local_year = _extract_year(entry.get('year'))
    remote_year = _extract_year(remote.get('year'))
    if local_year and remote_year and abs(local_year - remote_year) > 1:
        mismatches.append({'field': 'year_mismatch', 'expected': str(local_year), 'actual': str(remote_year)})
    local_author = _first_author_surname(entry.get('author') or '')
    remote_author = _first_author_surname(remote.get('author') or '')
    if local_author and remote_author and local_author != remote_author:
        mismatches.append({'field': 'author_mismatch', 'expected': local_author, 'actual': remote_author})
    return mismatches


def check_citations(
    entries,
    *,
    sources=('crossref', 'openalex'),
    timeout=10,
    mailto=None,
    offline=False,
    search_title=False,
    fetcher=None,
):
    """Verify DOI/bibliography identity via CrossRef and OpenAlex (no full-text entailment)."""
    active_fetcher = fetcher or _default_fetcher
    src_list = tuple(str(s).strip().lower() for s in sources if str(s).strip())
    results = []
    summary = {}

    for raw in entries or ():
        entry = dict(raw) if isinstance(raw, dict) else {'doi': str(raw)}
        doi = normalize_doi(entry.get('doi'))
        key = entry.get('key')
        base = {
            'key': key,
            'doi': doi or '',
            'title': entry.get('title', ''),
            'source': None,
            'mismatches': [],
            'errors': [],
            'remote': None,
        }

        if not doi:
            if search_title and 'openalex' in src_list:
                if offline:
                    status = 'network_unavailable'
                    base['errors'].append('offline')
                else:
                    try:
                        record = _search_openalex_title(
                            entry.get('title', ''),
                            fetcher=active_fetcher,
                            timeout=timeout,
                            mailto=mailto,
                        )
                    except ConnectionError as exc:
                        status = 'network_unavailable'
                        base['errors'].append(f'openalex: {exc}')
                    else:
                        if record is None:
                            status = 'missing_doi'
                        elif record.get('retracted'):
                            status = 'retracted'
                            base['source'] = 'openalex'
                            base['remote'] = record
                        else:
                            mismatches = _compare_metadata(entry, record)
                            base['source'] = 'openalex'
                            base['remote'] = record
                            base['mismatches'] = mismatches
                            status = 'mismatch' if mismatches else 'verified_by_title_unconfirmed_doi'
            else:
                status = 'missing_doi'
        elif offline:
            status = 'network_unavailable'
            base['errors'].append('offline')
        else:
            had_response = False
            found_record = None
            for src in src_list:
                try:
                    if src == 'crossref':
                        state, record = _query_crossref(doi, fetcher=active_fetcher, timeout=timeout, mailto=mailto)
                    elif src == 'openalex':
                        state, record = _query_openalex(doi, fetcher=active_fetcher, timeout=timeout, mailto=mailto)
                    else:
                        continue
                except ConnectionError as exc:
                    base['errors'].append(f'{src}: {exc}')
                    continue
                had_response = True
                if state == 'found' and record is not None:
                    found_record = record
                    break
            if found_record is not None:
                base['source'] = found_record.get('source')
                base['remote'] = found_record
                if found_record.get('retracted'):
                    status = 'retracted'
                else:
                    mismatches = _compare_metadata(entry, found_record)
                    base['mismatches'] = mismatches
                    status = 'mismatch' if mismatches else 'verified'
            elif not had_response:
                status = 'network_unavailable'
            else:
                status = 'not_found'

        base['status'] = status
        summary[status] = summary.get(status, 0) + 1
        results.append(base)

    summary['total'] = len(results)
    return {
        'scope': SCOPE_DISCLAIMER,
        'offline': bool(offline),
        'sources': list(src_list),
        'summary': summary,
        'results': results,
    }


# ---------------------------------------------------------------------------
# 4. Constrained Single-Section Drafting Helpers
# ---------------------------------------------------------------------------

def _strip_code(text):
    cleaned = FENCE_RE.sub('', str(text or ''))
    cleaned = INLINE_CODE_RE.sub('', cleaned)
    return cleaned


def extract_citation_keys(text):
    """Extract unique Pandoc [@key] and LaTeX \\cite{k1,k2} keys outside code blocks."""
    cleaned = _strip_code(text)
    keys = []
    seen = set()
    for block in PANDOC_BRACKET_RE.findall(cleaned):
        for key in PANDOC_KEY_RE.findall(block):
            if key not in seen:
                seen.add(key)
                keys.append(key)
    for group in LATEX_CITE_RE.findall(cleaned):
        for part in group.split(','):
            key = part.strip()
            if key and key not in seen:
                seen.add(key)
                keys.append(key)
    return keys


def _load_bib_entries(ws, bib_paths=()):
    entries = []
    paths = []
    if bib_paths:
        for raw in bib_paths:
            norm = canonical_cli_path(ws, str(raw))
            p = ws / norm
            if not p.is_file():
                raise ValueError(f'BibTeX 文件缺失：{norm}')
            paths.append((norm, p))
    else:
        for p in sorted(ws.rglob('*.bib')):
            rel = p.relative_to(ws).as_posix()
            if rel.startswith(('.wfh/', '.git/', 'runs/')):
                continue
            paths.append((rel, p))
    for _, path in paths:
        entries.extend(parse_bibtex(path.read_text(encoding='utf-8-sig')))
    return entries, [rel for rel, _ in paths]


def _load_verified_map(ws, verified_report):
    if not verified_report:
        return None
    if isinstance(verified_report, dict):
        data = verified_report
    else:
        norm = canonical_cli_path(ws, str(verified_report))
        path = ws / norm
        if not path.is_file():
            raise ValueError(f'核验报告缺失：{norm}')
        data = json.loads(path.read_text(encoding='utf-8'))
    by_key = {}
    by_doi = {}
    for row in data.get('results') or []:
        if not isinstance(row, dict):
            continue
        status = row.get('status')
        if row.get('key'):
            by_key[str(row['key'])] = status
        doi = normalize_doi(row.get('doi'))
        if doi:
            by_doi[doi] = status
    return {'by_key': by_key, 'by_doi': by_doi}


def _extract_declared_claims(ws, claims_path=None):
    declared = {}
    if claims_path:
        norm = canonical_cli_path(ws, str(claims_path))
        path = ws / norm
        if not path.is_file():
            raise ValueError(f'主张文件缺失：{norm}')
        raw = path.read_text(encoding='utf-8-sig')
        if path.suffix.lower() == '.json':
            data = json.loads(raw)
            items = data.get('claims', data) if isinstance(data, dict) else data
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and item.get('id'):
                        declared[str(item['id'])] = {
                            'id': str(item['id']),
                            'status': str(item.get('status') or 'declared'),
                            'statement': str(item.get('statement') or ''),
                        }
                    elif isinstance(item, str):
                        declared[item] = {'id': item, 'status': 'declared', 'statement': ''}
        else:
            for cid in CLAIM_ID_RE.findall(raw):
                declared.setdefault(cid, {'id': cid, 'status': 'declared', 'statement': ''})

    brief_path = ws / 'BRIEF.md'
    if brief_path.is_file():
        brief_text = brief_path.read_text(encoding='utf-8-sig')
        doc = Markdown(brief_text)
        ledger = doc.section('Claim Ledger', '主张账本', '主张清单') or brief_text
        for line in ledger.splitlines():
            for cid in CLAIM_ID_RE.findall(line):
                if cid not in declared:
                    declared[cid] = {'id': cid, 'status': 'declared', 'statement': line.strip()[:160]}

    tasks_dir = ws / 'tasks'
    if tasks_dir.is_dir():
        for tf in sorted(tasks_dir.glob('*.md')):
            try:
                doc = Markdown(tf.read_text(encoding='utf-8-sig'))
            except ValueError:
                continue
            claim_field = str(doc.frontmatter.get('claim') or '')
            for cid in CLAIM_ID_RE.findall(claim_field):
                declared.setdefault(cid, {
                    'id': cid,
                    'status': str(doc.frontmatter.get('status') or 'todo'),
                    'statement': str(doc.frontmatter.get('title') or ''),
                })
    return declared


def _collect_run_summaries(ws):
    runs_dir = ws / 'runs'
    if not runs_dir.is_dir():
        return []
    summaries = []
    for manifest_path in sorted(runs_dir.glob('RUN-*/run-manifest.json')):
        try:
            data = json.loads(manifest_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        summaries.append({
            'run_id': data.get('run_id'),
            'task': data.get('task'),
            'experiment': data.get('experiment'),
            'exit_code': data.get('exit_code'),
            'outputs': sorted((data.get('outputs') or {}).keys()),
            'manifest': manifest_path.relative_to(ws).as_posix(),
        })
    return summaries


def _collect_unpromoted_experiments(ws):
    exp_dir = ws / 'experiments'
    if not exp_dir.is_dir():
        return []
    items = []
    for meta_path in sorted(exp_dir.glob('E*/meta.json')):
        try:
            data = json.loads(meta_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not data.get('promoted_to'):
            items.append({'id': data.get('id') or meta_path.parent.name, 'title': data.get('title', '')})
    return items


def draft_prep(root, section, *, claims=None, bib_paths=(), verified_report=None):
    """Assemble grounded context packet for drafting a single manuscript section."""
    ws = Path(root).resolve()
    brief_info = {}
    brief_path = ws / 'BRIEF.md'
    if brief_path.is_file():
        bdoc = Markdown(brief_path.read_text(encoding='utf-8-sig'))
        brief_info = {
            'title': bdoc.title,
            'research_question': bdoc.section('Research Question', '研究问题'),
            'scope': bdoc.section('Scope', '范围'),
            'claim_ledger': bdoc.section('Claim Ledger', '主张账本', '主张清单'),
        }

    terms_text = ''
    terms_path = ws / 'TERMS.md'
    if terms_path.is_file():
        terms_text = terms_path.read_text(encoding='utf-8-sig')[:4000]

    done_tasks = []
    tasks_dir = ws / 'tasks'
    if tasks_dir.is_dir():
        for tf in sorted(tasks_dir.glob('*.md')):
            try:
                doc = Markdown(tf.read_text(encoding='utf-8-sig'))
            except ValueError:
                continue
            if doc.frontmatter.get('status') == 'done':
                done_tasks.append({
                    'id': doc.frontmatter.get('id'),
                    'title': doc.frontmatter.get('title'),
                    'claim': doc.frontmatter.get('claim'),
                    'evidence_versions': doc.frontmatter.get('evidence_versions') or {},
                })

    declared_claims = _extract_declared_claims(ws, claims)
    runs = _collect_run_summaries(ws)
    exploratory = _collect_unpromoted_experiments(ws)
    bib_entries, bib_files = _load_bib_entries(ws, bib_paths)
    verified_map = _load_verified_map(ws, verified_report)

    verified_keys = []
    unverified_keys = []
    failed_keys = []
    ok_statuses = frozenset({'verified', 'verified_by_title_unconfirmed_doi'})
    bad_statuses = frozenset({'not_found', 'mismatch', 'retracted'})
    for entry in bib_entries:
        key = entry['key']
        if verified_map is None:
            unverified_keys.append(key)
            continue
        status = verified_map['by_key'].get(key)
        if status is None and entry.get('doi'):
            status = verified_map['by_doi'].get(entry['doi'])
        if status in ok_statuses:
            verified_keys.append(key)
        elif status in bad_statuses:
            failed_keys.append(key)
        else:
            unverified_keys.append(key)

    warnings = []
    if verified_map is None and bib_entries:
        warnings.append('未提供核验报告（--verified），全部文献均标记为未核验。')
    if unverified_keys:
        warnings.append(f'存在未核验参考文献：{", ".join(unverified_keys)}')
    if failed_keys:
        warnings.append(f'存在核验未通过参考文献：{", ".join(failed_keys)}')
    unverified_claims = [cid for cid, info in sorted(declared_claims.items()) if info.get('status') != 'done']
    if unverified_claims:
        warnings.append(f'存在尚未 done 的声明主张（写作须标明边界）：{", ".join(unverified_claims)}')
    if exploratory:
        exp_ids = ', '.join(item['id'] for item in exploratory)
        warnings.append(f'存在未晋升探索记录（不得直接作为正式主张）：{exp_ids}')

    return {
        'section': section,
        'scope_note': SCOPE_DISCLAIMER,
        'brief': brief_info,
        'terms': terms_text,
        'declared_claims': declared_claims,
        'done_tasks': done_tasks,
        'runs': runs,
        'exploratory_unpromoted': exploratory,
        'references': {
            'bib_files': bib_files,
            'verified_keys': verified_keys,
            'unverified_keys': unverified_keys,
            'failed_keys': failed_keys,
        },
        'warnings': warnings,
    }


def draft_check(root, draft_path, *, claims=None, bib_paths=(), verified_report=None, strict_claims=False):
    """Gate a drafted section for citation integrity, placeholders, and undeclared claims."""
    ws = Path(root).resolve()
    norm_draft = canonical_cli_path(ws, str(draft_path))
    target = ws / norm_draft
    if not target.is_file():
        raise ValueError(f'草稿文件缺失：{norm_draft}')
    raw_text = target.read_text(encoding='utf-8-sig')
    cleaned = _strip_code(raw_text)

    bib_entries, _ = _load_bib_entries(ws, bib_paths)
    bib_by_key = {entry['key']: entry for entry in bib_entries}
    verified_map = _load_verified_map(ws, verified_report)
    declared_claims = _extract_declared_claims(ws, claims)

    cited_keys = extract_citation_keys(raw_text)
    errors = []
    warnings = []
    ok_statuses = frozenset({'verified', 'verified_by_title_unconfirmed_doi'})
    bad_statuses = frozenset({'not_found', 'mismatch', 'retracted'})

    for key in cited_keys:
        if key not in bib_by_key:
            errors.append({'code': 'CITATION_MISSING_IN_BIB', 'target': key, 'message': f'引用键不在 BibTeX 中：{key}'})
            continue
        if verified_map is None:
            warnings.append({'code': 'CITATION_REPORT_MISSING', 'target': key, 'message': f'未提供核验报告，无法确认引用：{key}'})
            continue
        entry = bib_by_key[key]
        status = verified_map['by_key'].get(key)
        if status is None and entry.get('doi'):
            status = verified_map['by_doi'].get(entry['doi'])
        if status in bad_statuses:
            errors.append({'code': 'CITATION_FAILED_VERIFICATION', 'target': key, 'status': status, 'message': f'引用核验未通过（{status}）：{key}'})
        elif status not in ok_statuses:
            errors.append({'code': 'CITATION_UNVERIFIED', 'target': key, 'status': status or 'missing', 'message': f'引用尚未核验（{status or "missing"}）：{key}'})
        elif status == 'verified_by_title_unconfirmed_doi':
            warnings.append({'code': 'CITATION_DOI_UNCONFIRMED', 'target': key, 'message': f'引用仅按标题匹配，DOI 未确认：{key}'})

    for match in PLACEHOLDER_RE.finditer(cleaned):
        errors.append({'code': 'DRAFT_PLACEHOLDER', 'target': match[0], 'message': f'草稿残留占位符：{match[0]}'})

    claim_regex = CLAIM_STRICT_RE if strict_claims else CLAIM_REF_RE
    seen_bad_claims = set()
    for match in claim_regex.finditer(cleaned):
        cid = match[1]
        if cid not in declared_claims and cid not in seen_bad_claims:
            seen_bad_claims.add(cid)
            errors.append({'code': 'CLAIM_UNDECLARED', 'target': cid, 'message': f'草稿引用了未声明的主张：{cid}'})

    return {
        'ok': not errors,
        'draft': norm_draft,
        'cited_keys': cited_keys,
        'errors': errors,
        'warnings': warnings,
        'stats': {
            'cited_count': len(cited_keys),
            'error_count': len(errors),
            'warning_count': len(warnings),
            'declared_claims': sorted(declared_claims),
        },
    }
