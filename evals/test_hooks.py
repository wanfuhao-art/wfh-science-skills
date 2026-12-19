#!/usr/bin/env python3
"""Regression tests for wfh_hook.py PreToolUse, PostToolUse, and SubagentStop handlers."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
WFHCTL = ROOT / 'wfh-research/scripts/wfhctl.py'
HOOK = ROOT / 'wfh-research/scripts/wfh_hook.py'
OVERVIEW = ROOT / 'wfh-research/scripts/update_overview.py'


def run_wfhctl(*args):
    proc = subprocess.run(
        [sys.executable, '-I', str(WFHCTL), *map(str, args)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f'wfhctl failed: {args}\n{proc.stdout}\n{proc.stderr}')
    return json.loads(proc.stdout)


def run_hook(mode, payload):
    raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    proc = subprocess.run(
        [sys.executable, '-I', str(HOOK), mode],
        input=raw, capture_output=True, text=True, check=False,
    )
    return proc


class HookChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wfh-hook-test-')
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name) / 'proj'
        run_wfhctl('init', self.ws, '--mode', 'full')

    def assert_denied(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data['hookSpecificOutput']['hookEventName'], 'PreToolUse')
        self.assertEqual(data['hookSpecificOutput']['permissionDecision'], 'deny')

    def assert_allowed(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), '')

    def test_verifier_blocked_on_write_and_bash_even_outside_workspace(self):
        outside = Path(self.temp.name) / 'plain'
        outside.mkdir()
        for agent_name in ('wfh-verifier', 'wfh-science-skills:wfh-verifier', 'wfh-reviewer2', 'wfh-science-skills:wfh-reviewer2'):
            for tool in ('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash'):
                with self.subTest(agent=agent_name, tool=tool):
                    self.assert_denied(run_hook('pre-tool-use', {
                        'cwd': str(outside), 'agent_type': agent_name,
                        'tool_name': tool, 'tool_input': {'file_path': 'x.md', 'command': 'ls'},
                    }))
            for tool in ('Read', 'Glob', 'Grep'):
                with self.subTest(agent=agent_name, tool=tool):
                    self.assert_allowed(run_hook('pre-tool-use', {
                        'cwd': str(outside), 'agent_type': agent_name,
                        'tool_name': tool, 'tool_input': {'file_path': 'x.md'},
                    }))

    def test_executor_cannot_mutate_control_files_or_call_mutating_wfhctl(self):
        for target in ('FLOW.md', 'BRIEF.md', '.wfh/pending.json', '课题总览.xlsx', '课题工作台.html'):
            with self.subTest(target=target):
                self.assert_denied(run_hook('pre-tool-use', {
                    'cwd': str(self.ws), 'agent_type': 'wfh-executor',
                    'tool_name': 'Write', 'tool_input': {'file_path': str(self.ws / target)},
                }))
        for cmd in (
            'echo hi > FLOW.md',
            'echo x > 课题工作台.html',
            'python3 -I wfhctl.py close proj --task T01 --result complete',
            'python3 -I wfhctl.py run proj --task T01 --bind -- python3 a.py',
            'python3 -I wfhctl.py loop proj --task T01 --bind -- python3 a.py',
            'python3 -I wfhctl.py workbench proj',
            'python3 -I wfhctl.py pack apply proj materials-electrochem',
        ):
            with self.subTest(cmd=cmd):
                self.assert_denied(run_hook('pre-tool-use', {
                    'cwd': str(self.ws), 'agent_type': 'wfh-executor',
                    'tool_name': 'Bash', 'tool_input': {'command': cmd},
                }))
        for allowed_cmd in (
            'python3 -I wfhctl.py run proj -- python3 a.py',
            'python3 -I wfhctl.py run proj -- python3 a.py --bind',
            'python3 -I wfhctl.py loop proj --max-iter 2 -- python3 a.py',
            'python3 -I wfhctl.py impact proj data/raw.csv --json',
            'python3 -I wfhctl.py graph proj --json',
            'python3 -I wfhctl.py pack list --json',
        ):
            with self.subTest(allowed_cmd=allowed_cmd):
                self.assert_allowed(run_hook('pre-tool-use', {
                    'cwd': str(self.ws), 'agent_type': 'wfh-executor',
                    'tool_name': 'Bash', 'tool_input': {'command': allowed_cmd},
                }))
        self.assert_allowed(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'agent_type': 'wfh-executor',
            'tool_name': 'Write', 'tool_input': {'file_path': str(self.ws / 'tasks/assets/T01/out.csv')},
        }))

    def test_readonly_scope_blocks_write_and_bash_bypass(self):
        run_wfhctl('scope', 'start', self.ws, '--mode', 'readonly')
        self.assert_denied(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Write',
            'tool_input': {'file_path': str(self.ws / 'a.csv')},
        }))
        for cmd in ('cat > x', 'python3 -c "print(1)"', 'sed -i s/a/b/ f', 'ls'):
            self.assert_denied(run_hook('pre-tool-use', {
                'cwd': str(self.ws), 'tool_name': 'Bash', 'tool_input': {'command': cmd},
            }))

        # With --allow-bash, mutating commands remain blocked while read-only ls passes.
        run_wfhctl('scope', 'start', self.ws, '--mode', 'readonly', '--allow-bash')
        for cmd in ('cat > x', 'python3 -c "print(1)"', 'sed -i s/a/b/ f'):
            self.assert_denied(run_hook('pre-tool-use', {
                'cwd': str(self.ws), 'tool_name': 'Bash', 'tool_input': {'command': cmd},
            }))
        self.assert_allowed(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Bash', 'tool_input': {'command': 'ls'},
        }))

    def test_deny_read_blocks_read_grep_symlink_and_bash(self):
        (self.ws / 'A.csv').write_text('a\n1\n', encoding='utf-8')
        (self.ws / 'B.csv').write_text('b\n2\n', encoding='utf-8')
        link = self.ws / 'alias.csv'
        link.symlink_to(self.ws / 'B.csv')
        run_wfhctl('scope', 'start', self.ws, '--mode', 'readonly', '--deny-read', 'B.csv')

        self.assert_denied(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Read', 'tool_input': {'file_path': str(self.ws / 'B.csv')},
        }))
        self.assert_denied(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Grep', 'tool_input': {'path': str(self.ws / 'B.csv')},
        }))
        self.assert_denied(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Read', 'tool_input': {'file_path': str(link)},
        }))
        self.assert_denied(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Bash', 'tool_input': {'command': 'cat B.csv'},
        }))
        self.assert_allowed(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Read', 'tool_input': {'file_path': str(self.ws / 'A.csv')},
        }))

    def test_write_scoped_allows_target_and_blocks_sibling_and_escape(self):
        run_wfhctl('scope', 'start', self.ws, '--mode', 'write-scoped', '--allow-write', 'tasks/assets/T01/')
        self.assert_allowed(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Write',
            'tool_input': {'file_path': str(self.ws / 'tasks/assets/T01/a.csv')},
        }))
        self.assert_denied(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Write',
            'tool_input': {'file_path': str(self.ws / 'tasks/assets/T02/a.csv')},
        }))
        self.assert_denied(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Write',
            'tool_input': {'file_path': str(self.ws / '../escape.csv')},
        }))

    def test_expired_scope_plain_dir_and_malformed_stdin_passthrough(self):
        (self.ws / '.wfh/scope.json').write_text(json.dumps({
            'default': {'mode': 'readonly', 'expires_at': time.time() - 5}
        }), encoding='utf-8')
        self.assert_allowed(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Write',
            'tool_input': {'file_path': str(self.ws / 'ok.csv')},
        }))
        plain = Path(self.temp.name) / 'no-wfh'
        plain.mkdir()
        self.assert_allowed(run_hook('pre-tool-use', {
            'cwd': str(plain), 'tool_name': 'Write', 'tool_input': {'file_path': str(plain / 'x.txt')},
        }))
        self.assert_allowed(run_hook('pre-tool-use', ''))
        self.assert_allowed(run_hook('pre-tool-use', '{bad json'))

    def test_agent_id_scope_overrides_default(self):
        run_wfhctl('scope', 'start', self.ws, '--key', 'default', '--mode', 'readonly')
        run_wfhctl('scope', 'start', self.ws, '--key', 'agent-42', '--mode', 'write-scoped',
                   '--allow-write', 'tasks/assets/T01/')
        self.assert_allowed(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'agent_id': 'agent-42', 'tool_name': 'Write',
            'tool_input': {'file_path': str(self.ws / 'tasks/assets/T01/ok.csv')},
        }))
        self.assert_denied(run_hook('pre-tool-use', {
            'cwd': str(self.ws), 'agent_id': 'agent-99', 'tool_name': 'Write',
            'tool_input': {'file_path': str(self.ws / 'tasks/assets/T01/ok.csv')},
        }))

    def test_post_tool_use_refreshes_overview_and_reports_doctor_issues(self):
        run_wfhctl('add-task', self.ws, '--id', 'T01', '--title', '步骤一')
        ov = subprocess.run([sys.executable, '-I', str(OVERVIEW), str(self.ws)],
                            capture_output=True, text=True, check=False)
        self.assertEqual(ov.returncode, 0, ov.stderr)
        wb = self.ws / '课题总览.xlsx'
        old_mtime = wb.stat().st_mtime_ns
        time.sleep(0.02)
        t01 = self.ws / 'tasks/T01-步骤一.md'
        ok_proc = run_hook('post-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Edit', 'tool_input': {'file_path': str(t01)},
        })
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
        self.assertGreaterEqual(wb.stat().st_mtime_ns, old_mtime)

        t01.write_text('---\n{corrupt json\n---\n# T01\n', encoding='utf-8')
        bad_proc = run_hook('post-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Write', 'tool_input': {'file_path': str(t01)},
        })
        self.assertEqual(bad_proc.returncode, 0, bad_proc.stderr)
        data = json.loads(bad_proc.stdout)
        self.assertIn('additionalContext', data['hookSpecificOutput'])
        self.assertIn('TASK_INDEX_INVALID', data['hookSpecificOutput']['additionalContext'])

    def test_subagent_stop_warns_on_missing_output_and_passes_when_complete(self):
        out_path = 'tasks/assets/T01/report.md'
        run_wfhctl('add-task', self.ws, '--id', 'T01', '--title', '产出检查', '--outputs', out_path)
        started = run_wfhctl('start', self.ws, '--task', 'T01', '--session', 'exec-sess-1')

        missing = run_hook('subagent-stop', {
            'cwd': str(self.ws), 'session_id': started['session'], 'agent_type': 'wfh-executor',
        })
        self.assertEqual(missing.returncode, 0, missing.stderr)
        payload = json.loads(missing.stdout)
        self.assertIn('产出缺失或为空', payload['hookSpecificOutput']['additionalContext'])

        (self.ws / out_path).parent.mkdir(parents=True, exist_ok=True)
        (self.ws / out_path).write_text('# 完成\n', encoding='utf-8')
        complete = run_hook('subagent-stop', {
            'cwd': str(self.ws), 'session_id': started['session'], 'agent_type': 'wfh-executor',
        })
        self.assert_allowed(complete)


if __name__ == '__main__':
    unittest.main(verbosity=2)
