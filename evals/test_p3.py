#!/usr/bin/env python3
"""Offline regression tests for P3: graph, impact, loop, packs, review-prep, and workbench."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'wfh-research/scripts'
WFHCTL = SCRIPTS_DIR / 'wfhctl.py'
HOOK = SCRIPTS_DIR / 'wfh_hook.py'

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import wfh_graph  # noqa: E402
import wfh_packs  # noqa: E402
import wfh_workbench  # noqa: E402


def run_wfhctl(*args, expect_code=0):
    proc = subprocess.run(
        [sys.executable, '-I', str(WFHCTL), *map(str, args)],
        capture_output=True, text=True, encoding='utf-8', check=False,
    )
    if expect_code is not None and proc.returncode != expect_code:
        raise AssertionError(
            f'wfhctl expected exit {expect_code}, got {proc.returncode}: {args}\n'
            f'STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}'
        )
    data = json.loads(proc.stdout) if proc.stdout.strip().startswith('{') else None
    return proc, data


def run_hook(mode, payload):
    return subprocess.run(
        [sys.executable, '-I', str(HOOK), mode],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True, text=True, encoding='utf-8', check=False,
    )


class GraphAndImpactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wfh-p3-graph-')
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name) / 'proj'
        run_wfhctl('init', self.ws, '--mode', 'full', '--title', '固态界面研究')
        (self.ws / 'data').mkdir()
        (self.ws / 'data/raw.csv').write_text('T,R\n25,100\n60,40\n', encoding='utf-8')
        (self.ws / 'drafts').mkdir()

        run_wfhctl('explore', self.ws, '低温阻抗试探', '--hypothesis', '阻抗随温度上升下降')
        run_wfhctl(
            'run', self.ws, '--exp', 'E01',
            '--input', 'data/raw.csv',
            '--', sys.executable, '-c', 'print("explore ok")',
        )
        run_wfhctl('promote', self.ws, 'E01', '--claim', 'C1', '--statement', '温度升高阻抗下降', '--task-id', 'T01')
        run_wfhctl(
            'run', self.ws, '--task', 'T01', '--bind',
            '--input', 'data/raw.csv',
            '--output', 'out/summary.csv',
            '--output', 'out/plot.png',
            '--', sys.executable, '-c',
            'from pathlib import Path\n'
            'Path("out").mkdir(exist_ok=True)\n'
            'Path("out/summary.csv").write_text("T,R\\n25,100\\n", encoding="utf-8")\n'
            'Path("out/plot.png").write_bytes(b"\\x89PNG\\r\\n\\x1a\\nfig")\n',
        )
        (self.ws / 'drafts/results.md').write_text(
            '# Results\n\n'
            '## Temperature Effect\n\n'
            '如图 out/plot.png 所示，实验结果支持主张 C1 [@ok1]。\n',
            encoding='utf-8',
        )

    def test_graph_json_and_mermaid_export(self):
        _, g = run_wfhctl('graph', self.ws, '--json')
        ids = {n['id'] for n in g['nodes']}
        for expected in (
            'exp:E01', 'task:T01', 'claim:C1', 'file:data/raw.csv',
            'file:out/summary.csv', 'file:out/plot.png', 'file:drafts/results.md', 'citation:ok1',
        ):
            self.assertIn(expected, ids)
        exp_node = next(n for n in g['nodes'] if n['id'] == 'exp:E01')
        self.assertEqual(exp_node['track'], 'explore')
        self.assertEqual(exp_node['status'], 'promoted')
        task_node = next(n for n in g['nodes'] if n['id'] == 'task:T01')
        self.assertEqual(task_node['track'], 'confirm')

        proc, _ = run_wfhctl('graph', self.ws, '--mermaid')
        self.assertIn('flowchart LR', proc.stdout)
        self.assertIn('subgraph Explore', proc.stdout)
        self.assertIn('subgraph Confirm', proc.stdout)

    def test_impact_detects_changed_csv_and_draft_line(self):
        (self.ws / 'data/raw.csv').write_text('T,R\n25,150\n60,40\n', encoding='utf-8')
        _, imp_direct = run_wfhctl('impact', self.ws, 'data/raw.csv', '--json')
        _, imp_changed = run_wfhctl('impact', self.ws, '--changed', '--json')

        for imp in (imp_direct, imp_changed):
            dn = imp['downstream']
            self.assertTrue(dn['runs'])
            self.assertIn('file:out/summary.csv', dn['tables'])
            self.assertIn('file:out/plot.png', dn['figures'])
            self.assertIn('task:T01', dn['tasks'])
            self.assertIn('claim:C1', dn['claims'])
            self.assertIn('file:drafts/results.md', dn['drafts'])
            self.assertTrue(imp['draft_sections'])
            sec = imp['draft_sections'][0]
            self.assertEqual(sec['draft'], 'drafts/results.md')
            self.assertEqual(sec['heading'], 'Temperature Effect')
            self.assertEqual(sec['line'], 5)

        _, missing = run_wfhctl('impact', self.ws, 'does/not/exist.csv', '--json', expect_code=1)
        self.assertEqual(missing['error'], 'INPUT_MISSING')

    def test_cycle_safe_impact(self):
        fake_graph = {
            'nodes': [
                {'id': 'task:T01', 'kind': 'task', 'label': 'T01', 'track': 'confirm'},
                {'id': 'task:T02', 'kind': 'task', 'label': 'T02', 'track': 'confirm'},
                {'id': 'claim:C1', 'kind': 'claim', 'label': 'C1', 'track': 'confirm'},
            ],
            'edges': [
                {'source': 'task:T01', 'target': 'task:T02', 'relation': 'blocks'},
                {'source': 'task:T02', 'target': 'task:T01', 'relation': 'blocks'},
                {'source': 'task:T02', 'target': 'claim:C1', 'relation': 'tests_claim'},
            ],
            'changed_files': [],
            'draft_index': [],
        }
        res = wfh_graph.compute_impact(self.ws, ['T01'], graph=fake_graph)
        self.assertIn('task:T02', res['downstream']['tasks'])
        self.assertIn('claim:C1', res['downstream']['claims'])


class LoopRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wfh-p3-loop-')
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name) / 'proj'
        run_wfhctl('init', self.ws, '--mode', 'full')

    def test_stop_file(self):
        _, res = run_wfhctl(
            'loop', self.ws, '--max-iter', '5', '--stop-file', 'done.flag', '--no-env',
            '--', sys.executable, '-c',
            'import os\nfrom pathlib import Path\n'
            'if int(os.environ["WFH_LOOP_ITER"]) >= 2:\n'
            '    Path("done.flag").write_text("ok", encoding="utf-8")\n',
        )
        self.assertEqual(res['stop_reason'], 'stop_file')
        self.assertTrue(res['converged'])
        self.assertEqual(res['completed_iters'], 2)

    def test_stop_regex(self):
        _, res = run_wfhctl(
            'loop', self.ws, '--max-iter', '5', '--stop-regex', r'CONVERGED\s+iter=3', '--no-env',
            '--', sys.executable, '-c',
            'import os; it = os.environ["WFH_LOOP_ITER"]; print(f"CONVERGED iter={it}")',
        )
        self.assertEqual(res['stop_reason'], 'stop_regex')
        self.assertTrue(res['converged'])
        self.assertEqual(res['completed_iters'], 3)

    def test_metric_target_min_and_max(self):
        _, min_res = run_wfhctl(
            'loop', self.ws, '--max-iter', '5', '--metric-spec', 'metrics.json:loss',
            '--metric-mode', 'min', '--metric-target', '0.2', '--no-env',
            '--', sys.executable, '-c',
            'import json, os\nfrom pathlib import Path\n'
            'it = int(os.environ["WFH_LOOP_ITER"])\n'
            'Path("metrics.json").write_text(json.dumps({"loss": round(0.5 - 0.15 * it, 3)}), encoding="utf-8")\n',
        )
        self.assertEqual(min_res['stop_reason'], 'metric_target')
        self.assertEqual(min_res['completed_iters'], 2)
        self.assertEqual(min_res['best_iter'], 2)
        self.assertLessEqual(min_res['best_metric'], 0.2)

        _, max_res = run_wfhctl(
            'loop', self.ws, '--max-iter', '5', '--metric-spec', 'score.json:nested.acc',
            '--metric-mode', 'max', '--metric-target', '0.9', '--no-env',
            '--', sys.executable, '-c',
            'import json, os\nfrom pathlib import Path\n'
            'it = int(os.environ["WFH_LOOP_ITER"])\n'
            'Path("score.json").write_text(json.dumps({"nested": {"acc": round(0.6 + 0.15 * it, 3)}}), encoding="utf-8")\n',
        )
        self.assertEqual(max_res['stop_reason'], 'metric_target')
        self.assertEqual(max_res['completed_iters'], 2)
        self.assertEqual(max_res['best_iter'], 2)
        self.assertGreaterEqual(max_res['best_metric'], 0.9)

    def test_max_iter_limit_validation_and_scope_denial(self):
        _, mx = run_wfhctl(
            'loop', self.ws, '--max-iter', '3', '--no-env',
            '--', sys.executable, '-c', 'print("{iter}")',
        )
        self.assertEqual(mx['stop_reason'], 'max_iter')
        self.assertFalse(mx['converged'])
        self.assertEqual(mx['completed_iters'], 3)

        run_wfhctl('loop', self.ws, '--max-iter', '51', '--no-env', '--', sys.executable, '-c', 'pass', expect_code=1)

        run_wfhctl('scope', 'start', self.ws, '--mode', 'readonly')
        _, denied = run_wfhctl('loop', self.ws, '--max-iter', '2', '--', sys.executable, '-c', 'pass', expect_code=2)
        self.assertEqual(denied['error'], 'SCOPE_DENIED')


class PackReviewAndWorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wfh-p3-suite-')
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name) / 'proj'
        run_wfhctl('init', self.ws, '--mode', 'full', '--title', '电池研究')

    def test_pack_list_show_validate_and_idempotent_apply(self):
        _, listed = run_wfhctl('pack', 'list', '--json')
        names = {p['name'] for p in listed['packs']}
        self.assertEqual(names, {'materials-electrochem', 'empirical-stats'})

        _, shown = run_wfhctl('pack', 'show', 'materials-electrochem', '--json')
        self.assertGreaterEqual(len(shown['reviewer2_traps']), 6)

        _, validated = run_wfhctl('pack', 'validate', '--json')
        self.assertTrue(validated['ok'])

        for pname in ('materials-electrochem', 'empirical-stats'):
            _, first = run_wfhctl('pack', 'apply', self.ws, pname, '--json')
            self.assertTrue(first['added_to_config'])
            self.assertTrue(first['brief_updated'])
            self.assertTrue(first['terms_updated'])
            brief_once = (self.ws / 'BRIEF.md').read_text(encoding='utf-8')
            terms_once = (self.ws / 'TERMS.md').read_text(encoding='utf-8')

            _, second = run_wfhctl('pack', 'apply', self.ws, pname, '--json')
            self.assertFalse(second['added_to_config'])
            self.assertFalse(second['brief_updated'])
            self.assertFalse(second['terms_updated'])
            self.assertEqual((self.ws / 'BRIEF.md').read_text(encoding='utf-8'), brief_once)
            self.assertEqual((self.ws / 'TERMS.md').read_text(encoding='utf-8'), terms_once)

        with self.assertRaises(ValueError):
            wfh_packs.load_pack('../escape')

    def test_review_prep_flags_traps_sidecars_and_draft_errors(self):
        run_wfhctl('pack', 'apply', self.ws, 'materials-electrochem')
        run_wfhctl('explore', self.ws, '未晋升试算')
        (self.ws / 'figs').mkdir()
        (self.ws / 'figs/orphan.png').write_bytes(b'\x89PNG\r\n\x1a\nraw')
        (self.ws / 'drafts').mkdir()
        (self.ws / 'drafts/intro.md').write_text(
            '详见 figs/orphan.png 与 [citation]，主张 C9 成立。\n', encoding='utf-8'
        )
        run_wfhctl('add-task', self.ws, '--id', 'T01', '--title', '基线')
        run_wfhctl('reopen', self.ws, '--task', 'T01', '--classification', 'DESIGN_INVALID', '--title', '重议')

        _, dossier = run_wfhctl('review-prep', self.ws, '--target', 'drafts/intro.md', '--json')
        self.assertIn('figs/orphan.png', dossier['missing_figure_sidecars'])
        self.assertEqual(len(dossier['unpromoted_experiments']), 1)
        self.assertTrue(dossier['open_reopens'])
        self.assertEqual(dossier['packs'][0]['name'], 'materials-electrochem')
        self.assertGreaterEqual(len(dossier['packs'][0]['reviewer2_traps']), 6)
        self.assertFalse(dossier['target_draft_check']['ok'])
        self.assertTrue(dossier['priority_findings'])

    def test_workbench_offline_xss_safe_post_tool_use_and_sync(self):
        evil_title = '实验 </script><img src=x onerror=alert(1)> <!-- comment -->'
        run_wfhctl('add-task', self.ws, '--id', 'T01', '--title', evil_title)

        # PostToolUse should NOT create workbench when absent
        t01 = next((self.ws / 'tasks').glob('T01-*.md'))
        wb_path = self.ws / wfh_workbench.DEFAULT_FILENAME
        self.assertFalse(wb_path.exists())
        run_hook('post-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Edit', 'tool_input': {'file_path': str(t01)},
        })
        self.assertFalse(wb_path.exists())

        # sync --with-workbench creates it safely
        run_wfhctl('sync', self.ws, '--with-workbench')
        self.assertTrue(wb_path.is_file())
        html = wb_path.read_text(encoding='utf-8')
        self.assertNotIn('<script src=', html)
        self.assertNotIn('<link rel="stylesheet"', html)
        self.assertNotIn('</script><img src=x onerror=alert(1)>', html)
        self.assertIn('<\\/script><img src=x onerror=alert(1)>', html)

        # PostToolUse refreshes existing workbench
        old_mtime = wb_path.stat().st_mtime_ns
        time.sleep(0.02)
        run_hook('post-tool-use', {
            'cwd': str(self.ws), 'tool_name': 'Edit', 'tool_input': {'file_path': str(t01)},
        })
        self.assertGreater(wb_path.stat().st_mtime_ns, old_mtime)

        # Standalone script CLI works
        proc = subprocess.run(
            [sys.executable, '-I', str(SCRIPTS_DIR / 'wfh_workbench.py'), str(self.ws), '--refresh-existing'],
            capture_output=True, text=True, encoding='utf-8', check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
