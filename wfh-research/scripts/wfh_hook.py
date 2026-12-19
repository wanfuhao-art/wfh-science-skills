#!/usr/bin/env python3
"""Claude Code lifecycle hook handler for wfh-science-skills (Python 3.9+ stdlib)."""

import json
from pathlib import Path
import re
import sys

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from wfh_core import (  # noqa: E402
    BASH_MUTATION_RE,
    WRITE_TOOLS,
    evaluate_scope,
    find_workspace,
    load_pending,
    output_paths,
)
import wfhctl  # noqa: E402

PROTECTED_EXACT = frozenset({'FLOW.md', 'BRIEF.md', '课题总览.xlsx', '课题工作台.html'})
PROTECTED_PREFIXES = ('.wfh/', '.wfh-implement-spec/')
EXECUTOR_BLOCKED_WFHCTL_RE = re.compile(
    r'\bwfhctl(?:\.py)?\b[^\n;|&]*(?:'
    r'\b(?:close|start|migrate|reopen|reopen-close|init|promote|sync|add-task|scope|link-provider|workbench)\b'
    r'|\bpack\s+apply\b'
    r'|\b(?:run|loop)\b(?:(?!\s--\s)[^\n;|&])*--bind\b'
    r')'
)
PROTECTED_TOKEN_RE = re.compile(
    r'(?:^|[\s/"\'=><|;&])(?:FLOW\.md|BRIEF\.md|课题总览\.xlsx|课题工作台\.html|\.wfh(?:/|$|\s)|\.wfh-implement-spec(?:/|$|\s))'
)


def _read_event():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return None
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _is_agent(agent_type, target):
    value = str(agent_type or '')
    return value == target or value.endswith(':' + target)


def _deny(reason):
    print(json.dumps({
        'hookSpecificOutput': {
            'hookEventName': 'PreToolUse',
            'permissionDecision': 'deny',
            'permissionDecisionReason': reason,
        }
    }, ensure_ascii=False))
    return 0


def _context(event_name, text):
    print(json.dumps({
        'hookSpecificOutput': {
            'hookEventName': event_name,
            'additionalContext': text,
        }
    }, ensure_ascii=False))
    return 0


def _is_protected_path(workspace, raw_path):
    if not raw_path:
        return False
    ws = workspace.resolve()
    p = Path(str(raw_path))
    resolved = p.resolve() if p.is_absolute() else (ws / p).resolve()
    if not resolved.is_relative_to(ws):
        return False
    rel = resolved.relative_to(ws).as_posix()
    return rel in PROTECTED_EXACT or rel.startswith(PROTECTED_PREFIXES)


def _select_scope(workspace, event):
    scopes = wfhctl.load_scopes(workspace, include_expired=False)
    agent_id = event.get('agent_id')
    agent_type = str(event.get('agent_type') or '')
    short_type = agent_type.split(':')[-1] if agent_type else ''
    for candidate in (agent_id, agent_type, short_type, 'default'):
        if candidate and candidate in scopes:
            return scopes[candidate]
    return None


def handle_pre_tool_use(event):
    tool_name = str(event.get('tool_name') or '')
    tool_input = event.get('tool_input') if isinstance(event.get('tool_input'), dict) else {}
    agent_type = event.get('agent_type')

    # Defense in depth 1: wfh-verifier and wfh-reviewer2 are strictly read-only everywhere.
    if (_is_agent(agent_type, 'wfh-verifier') or _is_agent(agent_type, 'wfh-reviewer2')) and tool_name in (WRITE_TOOLS | {'Bash'}):
        return _deny('SCOPE_DENIED: 只读核查/审稿助手不能修改文件或运行程序。')

    workspace = find_workspace(event.get('cwd') or Path.cwd())
    if workspace is None:
        return 0

    # Defense in depth 2: wfh-executor cannot mutate orchestration state or control files.
    if _is_agent(agent_type, 'wfh-executor'):
        if tool_name in WRITE_TOOLS:
            target = tool_input.get('file_path') or tool_input.get('path') or tool_input.get('notebook_path') or ''
            if _is_protected_path(workspace, target):
                return _deny(f'SCOPE_DENIED: 执行助手不能修改课题进度或方案文件：{target}')
        elif tool_name == 'Bash':
            command = str(tool_input.get('command') or '')
            if EXECUTOR_BLOCKED_WFHCTL_RE.search(command):
                return _deny('SCOPE_DENIED: 执行助手不能更改步骤状态，请交回主会话验收。')
            if BASH_MUTATION_RE.search(command) and PROTECTED_TOKEN_RE.search(command):
                return _deny('SCOPE_DENIED: 执行助手不能修改课题进度或方案文件。')

    scope = _select_scope(workspace, event)
    if scope is not None:
        allowed, reason = evaluate_scope(workspace, scope, tool_name, tool_input)
        if not allowed:
            return _deny(reason)
    return 0


def handle_post_tool_use(event):
    tool_name = str(event.get('tool_name') or '')
    if tool_name not in {'Write', 'Edit', 'MultiEdit'}:
        return 0
    workspace = find_workspace(event.get('cwd') or Path.cwd())
    if workspace is None:
        return 0
    tool_input = event.get('tool_input') if isinstance(event.get('tool_input'), dict) else {}
    raw_target = tool_input.get('file_path') or tool_input.get('path') or ''
    if not raw_target:
        return 0
    ws = workspace.resolve()
    p = Path(str(raw_target))
    resolved = p.resolve() if p.is_absolute() else (ws / p).resolve()
    if not resolved.is_relative_to(ws):
        return 0
    rel = resolved.relative_to(ws).as_posix()
    if not (rel == 'BRIEF.md' or rel.startswith(('tasks/', 'decisions/'))):
        return 0

    report = wfhctl.doctor_check(workspace)
    messages = []
    if report['problems']:
        messages.extend(f'[{item["code"]}] {item["message"]}' for item in report['problems'])
    has_parse_error = any(item['code'] == 'TASK_INDEX_INVALID' for item in report['problems'])
    if (workspace / '课题总览.xlsx').exists() and not has_parse_error:
        try:
            import update_overview
            update_overview.refresh(workspace, existing_only=True)
        except (OSError, ValueError) as exc:
            messages.append(f'课题总览自动刷新未完成：{exc}')
    if (workspace / '课题工作台.html').exists() and not has_parse_error:
        try:
            import wfh_workbench
            wfh_workbench.refresh(workspace, existing_only=True)
        except (OSError, ValueError) as exc:
            messages.append(f'课题工作台自动刷新未完成：{exc}')
    if messages:
        return _context('PostToolUse', '课题记录自检提醒（请用中文向研究者说明，不展示代码）：\n' + '\n'.join(messages))
    return 0


def handle_subagent_stop(event):
    workspace = find_workspace(event.get('cwd') or Path.cwd())
    if workspace is None:
        return 0
    wfh_pending, legacy_pending = load_pending(workspace)
    active = wfh_pending.get('active')
    if not (isinstance(active, dict) and active.get('status') != 'closed'):
        active = legacy_pending if (isinstance(legacy_pending, dict) and legacy_pending.get('status') != 'closed') else None
    if not active:
        return 0
    event_agent_id = str(event.get('agent_id') or '')
    event_session = str(event.get('session_id') or '')
    active_session = str(active.get('session_id') or '')
    active_agent = str(active.get('agent_id') or '')
    matched = (
        (event_agent_id and event_agent_id in (active_agent, active_session))
        or (event_session and event_session == active_session)
        or _is_agent(event.get('agent_type'), 'wfh-executor')
    )
    if not matched:
        return 0
    expected = active.get('expected_outputs') or []
    if not isinstance(expected, list) or not expected:
        return 0
    decl = '；'.join(f'`{item}`' for item in expected if isinstance(item, str))
    _, missing, invalid = output_paths(workspace, decl)
    issues = ([f'产出越界或无效：{p}' for p in invalid] + [f'产出缺失或为空：{p}' for p in missing])
    if issues:
        task_id = active.get('task_id', '')
        return _context(
            'SubagentStop',
            f'步骤 {task_id} 执行结束，但声明产出未齐：' + '；'.join(issues),
        )
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in ('pre-tool-use', 'post-tool-use', 'subagent-stop'):
        return 0
    event = _read_event()
    if event is None:
        return 0
    mode = args[0]
    if mode == 'pre-tool-use':
        return handle_pre_tool_use(event)
    if mode == 'post-tool-use':
        return handle_post_tool_use(event)
    return handle_subagent_stop(event)


if __name__ == '__main__':
    raise SystemExit(main())
