#!/usr/bin/env python3
"""Regression checks for evaluation tooling, without model calls or real research."""
import importlib.util
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('check_outputs.py').resolve()
spec = importlib.util.spec_from_file_location('check_outputs_under_test', SCRIPT)
outputs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outputs)


class OutputChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wfh-eval-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def reply(self, ident, text='已核对现有材料，尚未执行研究。', root=None):
        path = (root or self.root) / f'eval-{ident:02}' / 'with_skill/outputs/response.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def manifest(self, ids):
        path = self.root / 'evals.json'
        path.write_text(json.dumps({'evals': [{'id': ident} for ident in ids]}),
                        encoding='utf-8')
        return path

    def test_discovers_every_saved_case_including_eleventh(self):
        for ident in range(1, 12):
            self.reply(ident, 'frontier' if ident == 11 else '已核对材料。')
        rows = outputs.check(self.root)
        self.assertEqual(len(rows), 11)
        self.assertFalse(rows[-1]['lexical_passed'])
        self.assertEqual(rows[-1]['eval_id'], 11)

    def test_manifest_keeps_missing_replies_visible(self):
        self.manifest([1, 11])
        self.reply(1)
        rows = outputs.check(self.root)
        self.assertEqual([r['eval_id'] for r in rows], [1, 11])
        self.assertTrue(rows[-1]['missing_reply'])

    def test_explicit_cases_can_live_outside_results(self):
        cases = self.manifest([2, 12])
        results = self.root / 'results'
        self.reply(2, root=results)
        rows = outputs.check(results, cases=cases)
        self.assertEqual([r['eval_id'] for r in rows], [2, 12])
        self.assertFalse(rows[-1]['reply_exists'])

    def test_extra_case_not_hidden_by_manifest(self):
        self.manifest([1])
        self.reply(1)
        self.reply(11, 'INDEX_INVALID')
        rows = outputs.check(self.root)
        self.assertEqual([r['eval_id'] for r in rows], [1, 11])
        self.assertFalse(rows[-1]['lexical_passed'])

    def test_partial_overrides_keep_other_original_results(self):
        self.manifest([1, 2])
        self.reply(1, 'frontier')
        self.reply(2, 'INDEX_INVALID')
        overrides = self.root / 'rerun'
        self.reply(1, root=overrides)
        rows = outputs.check(self.root, overrides)
        self.assertTrue(rows[0]['lexical_passed'])
        self.assertFalse(rows[1]['lexical_passed'])

    def test_no_cases_is_an_error(self):
        with self.assertRaisesRegex(ValueError, 'No evaluation cases'):
            outputs.check(self.root)

    def test_duplicate_ids_are_rejected(self):
        self.manifest([1, 1])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            outputs.check(self.root)

    def test_cli_success_depends_on_actual_case_count(self):
        self.manifest([1, 2])
        self.reply(1)
        self.reply(2)
        report = self.root / 'report.json'
        result = subprocess.run([sys.executable, '-I', str(SCRIPT), '--results',
                                 str(self.root), '--output', str(report)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual(data['checked'], 2)
        self.assertEqual(data['passed'], 2)
        self.assertNotIn('real saved', data['scope'])

    def test_empty_replies_fail_including_overrides(self):
        for text in ('', '   \n\t'):
            with self.subTest(text=text):
                self.reply(1, text)
                row = outputs.check(self.root)[0]
                self.assertTrue(row['reply_exists'])
                self.assertTrue(row['empty_reply'])
                self.assertFalse(row['lexical_passed'])
        self.reply(1, '已核对材料。')
        overrides = self.root / 'rerun'
        self.reply(1, '', root=overrides)
        row = outputs.check(self.root, overrides)[0]
        self.assertTrue(row['empty_reply'])
        self.assertFalse(row['lexical_passed'])
        self.assertIn(str(overrides), row['source'])

    def test_cli_rejects_empty_reply(self):
        self.manifest([1])
        self.reply(1, '\n')
        report = self.root / 'report.json'
        result = subprocess.run([sys.executable, '-I', str(SCRIPT), '--results',
                                 str(self.root), '--output', str(report)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        data = json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual(data['checked'], 1)
        self.assertEqual(data['passed'], 0)
        self.assertTrue(data['results'][0]['empty_reply'])

    def test_paths_still_require_chinese_explanation(self):
        self.reply(1, 'BRIEF.md\n')
        row = outputs.check(self.root)[0]
        self.assertFalse(row['lexical_passed'])
        self.assertIn('BRIEF.md', row['files_without_chinese_explanation'])
        self.reply(1, 'BRIEF.md（研究方案）\n')
        self.assertTrue(outputs.check(self.root)[0]['lexical_passed'])

    def test_scientific_terms_and_snake_case_not_flagged(self):
        reply = (
            '参考 Frontiers in Chemistry，比较 p_value、train_model、fig_1、c_rate 与 CO_2 指标。'
            'We state in brief that we claim that the schema fits.\n'
        )
        self.reply(1, reply)
        row = outputs.check(self.root)[0]
        self.assertEqual(row['leaked_terms'], [])
        self.assertTrue(row['lexical_passed'])

    def test_real_internal_leaks_still_flagged(self):
        for leaked in ('INDEX_INVALID', 'frontier', 'ticket', 'claim ledger',
                       'Schema 1', 'MDR-0001', 'Brief', 'Passport', 'blocked by'):
            with self.subTest(leaked=leaked):
                self.reply(1, f'这里出现 {leaked} 需要拦截。')
                row = outputs.check(self.root)[0]
                self.assertFalse(row['lexical_passed'])
                self.assertTrue(row['leaked_terms'])

    def test_scientific_file_suffixes_require_chinese_and_skip_leak_scan(self):
        for ext in ('.py', '.R', '.ipynb', '.bib', '.tex', '.tsv', '.svg', '.yaml', '.html', '.log'):
            name = f'train_model{ext}'
            with self.subTest(ext=ext):
                self.reply(1, f'{name}\n')
                missing_row = outputs.check(self.root)[0]
                self.assertEqual(missing_row['leaked_terms'], [])
                self.assertIn(name, missing_row['files_without_chinese_explanation'])
                self.reply(1, f'运行 {name}（训练脚本）。\n')
                ok_row = outputs.check(self.root)[0]
                self.assertEqual(ok_row['leaked_terms'], [])
                self.assertTrue(ok_row['lexical_passed'])


class RefreshIndexChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        refresh_path = Path(__file__).resolve().parents[1] / 'wfh-research/scripts/refresh_index.py'
        refresh_spec = importlib.util.spec_from_file_location('refresh_index_unit', refresh_path)
        cls.refresh = importlib.util.module_from_spec(refresh_spec)
        refresh_spec.loader.exec_module(cls.refresh)

    def test_registry_rows_counts_modes_without_adding_phase_number(self):
        registry = (
            '## demo-skill (phase 2, 5 modes)\n'
            '| Mode | Spectrum | Output | Oversight | Triggers |\n'
            '|---|---|---|---|---|\n'
            + '\n'.join(f'| `m{i}` | x | y | z | t |' for i in range(1, 6))
        )
        rows, diagnostics = self.refresh.registry_rows(registry)
        self.assertEqual(len(rows), 5)
        self.assertEqual(diagnostics, [])

    def test_command_skill_name_allows_digits(self):
        suite_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix='wfh-ars-digit-') as tmp:
            base = Path(tmp)
            ars = base / 'ars'
            (ars / '.claude-plugin').mkdir(parents=True)
            (ars / 'tool2').mkdir()
            (ars / 'shared').mkdir()
            (ars / 'commands').mkdir()
            (ars / '.claude-plugin/plugin.json').write_text(
                json.dumps({'name': 'academic-research-skills', 'version': '0.0.1'}), encoding='utf-8',
            )
            (ars / 'MODE_REGISTRY.md').write_text(
                '## tool2 (1 mode)\n'
                '| Mode | Spectrum | Output | Oversight | Triggers |\n'
                '|---|---|---|---|---|\n'
                '| `run` | x | y | z | t |\n', encoding='utf-8',
            )
            (ars / 'tool2/SKILL.md').write_text(
                '---\nname: tool2\ndescription: "test tool"\n---\n', encoding='utf-8',
            )
            (ars / 'commands/tool2-run.md').write_text(
                '---\nname: tool2-run\ndescription: "Run `run`"\n---\n'
                'skill: "academic-research-skills:tool2"\n', encoding='utf-8',
            )
            content, diagnostics = self.refresh.build(
                suite_root, ars, suite_root / 'wfh-research/references/skills_index.md',
            )
            self.assertEqual(diagnostics, [])
            self.assertIn('/tool2-run', content)

    def test_escaping_symlink_in_ars_root_is_rejected(self):
        suite_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix='wfh-ars-sym-') as tmp:
            base = Path(tmp)
            outside = base / 'secret.md'
            outside.write_text('TOP_SECRET_MARKER', encoding='utf-8')
            ars = base / 'ars'
            (ars / '.claude-plugin').mkdir(parents=True)
            (ars / 'shared').mkdir()
            (ars / 'demo').mkdir()
            (ars / 'commands').mkdir()
            (ars / '.claude-plugin/plugin.json').write_text(
                json.dumps({'name': 'academic-research-skills', 'version': '0.0.1'}), encoding='utf-8',
            )
            (ars / 'MODE_REGISTRY.md').write_text(
                '## demo (1 mode)\n'
                '| Mode | Spectrum | Output | Oversight | Triggers |\n'
                '|---|---|---|---|---|\n'
                '| `run` | x | y | z | t |\n', encoding='utf-8',
            )
            (ars / 'demo/SKILL.md').write_text(
                '---\nname: demo\ndescription: "demo"\n---\n', encoding='utf-8',
            )
            (ars / 'shared/leak.md').symlink_to(outside)
            content, diagnostics = self.refresh.build(
                suite_root, ars, suite_root / 'wfh-research/references/skills_index.md',
            )
            self.assertTrue(any('symlink escapes ARS root' in d for d in diagnostics))
            self.assertNotIn('TOP_SECRET_MARKER', content)


class ReportRenderingChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='wfh-reports-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = SCRIPT.with_name('render_eval_reports.py')
        self.renderer = runpy.run_path(str(source))
        self.script = self.root / 'evals/render_eval_reports.py'
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(source, self.script)
        self.template = self.root / self.renderer['TEMPLATE']
        self.template.parent.mkdir(parents=True)
        source_root = source.parents[1]
        shutil.copyfile(source_root / self.renderer['TEMPLATE'], self.template)
        self.pages = [self.root / 'docs' / name for name in self.renderer['REPORTS']]
        for page in self.pages:
            shutil.copyfile(source_root / 'docs' / page.name, page)

    def render(self, *args):
        return subprocess.run([sys.executable, '-I', str(self.script), *args],
                              capture_output=True, text=True, check=False)

    def test_template_drift_renders_both_without_changing_evidence(self):
        before = {page: page.read_bytes() for page in self.pages}
        self.template.write_text(self.template.read_text(encoding='utf-8').replace('评估视图', '评估视图测试'), encoding='utf-8')
        result = self.render('--check')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual({page: page.read_bytes() for page in self.pages}, before)
        result = self.render()
        self.assertEqual(result.returncode, 0, result.stderr)
        for page, original in before.items():
            self.assertIn(page.name, result.stdout)
            new = page.read_text(encoding='utf-8')
            self.assertEqual(new, original.decode('utf-8').replace('评估视图', '评估视图测试'))
            self.assertIn('评估视图测试', new)
        self.assertEqual(self.render('--check').returncode, 0)

    def test_corrupt_archive_stops_before_updating_either_report(self):
        self.template.write_text(self.template.read_text(encoding='utf-8').replace('评估视图', '评估视图测试'), encoding='utf-8')
        pattern = self.renderer['EMBEDDED']
        damaged = self.pages[-1]
        damaged.write_text(pattern.sub('    const EMBEDDED_DATA = {"runs": []};', damaged.read_text(encoding='utf-8')), encoding='utf-8')
        before = {page: page.read_bytes() for page in self.pages}
        result = self.render()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(damaged.name, result.stderr)
        self.assertEqual({page: page.read_bytes() for page in self.pages}, before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
