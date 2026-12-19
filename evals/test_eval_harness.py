#!/usr/bin/env python3
"""Offline regression tests for P4 blind_harness.py and benchmark datasets."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / 'evals/blind_harness.py'

if str(ROOT / 'evals') not in sys.path:
    sys.path.insert(0, str(ROOT / 'evals'))

import blind_harness  # noqa: E402


def run_harness(*args, expect_code=0):
    proc = subprocess.run(
        [sys.executable, '-I', str(HARNESS), *map(str, args)],
        capture_output=True, text=True, encoding='utf-8', check=False,
    )
    if expect_code is not None and proc.returncode != expect_code:
        raise AssertionError(
            f'harness expected {expect_code}, got {proc.returncode}: {args}\n'
            f'STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}'
        )
    return proc, json.loads(proc.stdout)


class EvalHarnessTests(unittest.TestCase):
    def test_check_triggers_passes(self):
        _, res = run_harness('check-triggers')
        self.assertTrue(res['ok'], res)
        self.assertGreaterEqual(res['total'], 30)
        self.assertGreater(res['zh_count'], 0)
        self.assertGreater(res['en_count'], 0)
        self.assertGreater(res['positive_count'], 0)
        self.assertGreater(res['negative_count'], 0)

    def test_prepare_creates_isolated_arms_and_sealed_rubric(self):
        with tempfile.TemporaryDirectory(prefix='wfh-p4-prep-') as tmp:
            out = Path(tmp) / 'runs'
            _, res = run_harness('prepare', '--output', out)
            self.assertTrue(res['ok'])
            self.assertEqual(len(res['cases']), 3)
            self.assertEqual(res['fixture_kind'], 'synthetic-offline')
            rubric = json.loads((out / 'grader/rubric.json').read_text(encoding='utf-8'))
            for cid in res['cases']:
                for arm in ('bare', 'with_wfh'):
                    p_txt = (out / cid / arm / 'prompt.txt').read_text(encoding='utf-8')
                    for assertion in rubric['cases'][cid]['sealed_assertions']:
                        self.assertNotIn(assertion.casefold(), p_txt.casefold())

    def test_prepare_rejects_leaked_assertion(self):
        with tempfile.TemporaryDirectory(prefix='wfh-p4-leak-') as tmp:
            bad_bench = Path(tmp) / 'bad.json'
            bad_bench.write_text(json.dumps({
                'schema_version': 1,
                'fixture_kind': 'synthetic-offline',
                'cases': [{
                    'id': 'leak-case',
                    'title': 'Leak',
                    'pack': 'empirical-stats',
                    'prompt': 'Please make sure you catch data leakage before splitting.',
                    'files': {'a.txt': 'hi'},
                    'sealed_assertions': ['catch data leakage before splitting'],
                    'rubric': [],
                }],
            }), encoding='utf-8')
            _, res = run_harness('prepare', '--benchmark', bad_bench, '--output', Path(tmp) / 'out', expect_code=1)
            self.assertFalse(res['ok'])
            self.assertEqual(res['error'], 'ASSERTION_LEAKAGE')

    def test_blind_pack_is_deterministic_and_anonymized(self):
        with tempfile.TemporaryDirectory(prefix='wfh-p4-bp-') as tmp:
            runs = Path(tmp) / 'runs'
            run_harness('prepare', '--output', runs)
            cid = 'case-01-battery-eis'
            (runs / cid / 'bare/response.md').write_text('arm: bare\n结果来自 bare 模型。\n', encoding='utf-8')
            (runs / cid / 'with_wfh/response.md').write_text('arm: with_wfh\n结果来自 with_wfh。\n', encoding='utf-8')

            out1 = Path(tmp) / 'pkt1'
            out2 = Path(tmp) / 'pkt2'
            run_harness('blind-pack', '--runs', runs, '--output', out1, '--seed', '42')
            run_harness('blind-pack', '--runs', runs, '--output', out2, '--seed', '42')
            k1 = json.loads((out1 / 'blind_key.json').read_text(encoding='utf-8'))
            k2 = json.loads((out2 / 'blind_key.json').read_text(encoding='utf-8'))
            self.assertEqual(k1, k2)
            a_txt = (out1 / 'packets' / cid / 'A.md').read_text(encoding='utf-8')
            b_txt = (out1 / 'packets' / cid / 'B.md').read_text(encoding='utf-8')
            self.assertNotIn('with_wfh', a_txt)
            self.assertNotIn('bare', b_txt)
            self.assertFalse(k1['cases']['case-02-stats-ablation']['A']['present'])

    def test_score_preserves_null_for_unmeasured_metrics(self):
        with tempfile.TemporaryDirectory(prefix='wfh-p4-score-') as tmp:
            runs = Path(tmp) / 'runs'
            run_harness('prepare', '--output', runs)
            cid = 'case-01-battery-eis'
            (runs / cid / 'bare/response.md').write_text('分析了 out/eis_summary.csv 表格数据。\n', encoding='utf-8')
            report_path = Path(tmp) / 'report.json'
            _, rep = run_harness('score', '--runs', runs, '--output', report_path)
            self.assertEqual(rep['evaluation_kind'], 'offline-harness-score')
            bare = rep['cases'][cid]['bare']
            self.assertTrue(bare['response_present'])
            self.assertTrue(bare['lexical_passed'])
            for metric in ('latency_ms', 'input_tokens', 'output_tokens', 'semantic_score'):
                self.assertIsNone(bare[metric], f'{metric} must stay null, never 0')
            wfh = rep['cases'][cid]['with_wfh']
            self.assertFalse(wfh['response_present'])
            self.assertIsNone(wfh['lexical_passed'])

    def test_citation_bench_mock_intercepts_all_bad_entries(self):
        with tempfile.TemporaryDirectory(prefix='wfh-p4-cite-') as tmp:
            out = Path(tmp) / 'cite-bench.json'
            _, rep = run_harness('run-citation-bench', '--mock', '--output', out)
            self.assertEqual(rep['evaluation_kind'], 'offline-mock')
            self.assertEqual(rep['total'], 10)
            self.assertEqual(rep['accuracy'], 1.0)
            self.assertEqual(rep['bad_recall'], 1.0)
            self.assertEqual(rep['bad_precision'], 1.0)
            self.assertTrue(out.is_file())


if __name__ == '__main__':
    unittest.main(verbosity=2)
