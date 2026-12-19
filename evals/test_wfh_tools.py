#!/usr/bin/env python3
"""Offline regression tests for wfh_tools.py and P2 wfhctl commands (no network, no ports)."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'wfh-research/scripts'
WFHCTL = SCRIPTS_DIR / 'wfhctl.py'

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import wfh_core  # noqa: E402
import wfh_tools  # noqa: E402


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
    data = None
    if proc.stdout.strip().startswith('{'):
        data = json.loads(proc.stdout)
    return proc, data


class ProviderSPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wfh-spi-test-')
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name) / 'proj'
        run_wfhctl('init', self.ws, '--mode', 'full')

    def test_clean_workspace_fallback_and_no_fallback_error(self):
        _, res = run_wfhctl('resolve', self.ws, 'analysis.run', '--json')
        self.assertEqual(res['selected']['name'], 'builtin:wfhctl-run')
        self.assertTrue(res['fallback_used'])

        _, cite = run_wfhctl('resolve', self.ws, 'citation.verify', '--json')
        self.assertEqual(cite['selected']['name'], 'builtin:wfhctl-cite-check')
        self.assertIn('全文蕴含', cite['degraded_note'])

        _, draft = run_wfhctl('resolve', self.ws, 'manuscript.draft', '--json')
        self.assertEqual(draft['selected']['name'], 'builtin:wfh-writing')

        _, no_fb = run_wfhctl('resolve', self.ws, 'analysis.run', '--no-fallback', '--json', expect_code=1)
        self.assertEqual(no_fb['error'], 'PROVIDER_UNAVAILABLE')
        self.assertIsNone(no_fb['selected'])

        _, missing = run_wfhctl('resolve', self.ws, 'literature.search', '--json', expect_code=1)
        self.assertEqual(missing['error'], 'PROVIDER_UNAVAILABLE')

    def test_priority_and_unreachable_skip(self):
        linked = [
            {
                'name': 'dead-ars', 'kind': 'ars', 'priority': 1, 'reachable': False,
                'capabilities': ['citation.verify'],
            },
            {
                'name': 'backup-ars', 'kind': 'ars', 'priority': 20, 'reachable': True,
                'capabilities': ['citation.verify'],
            },
        ]
        res = wfh_tools.resolve_provider(linked, 'citation.verify')
        self.assertEqual(res['selected']['name'], 'backup-ars')
        self.assertFalse(res['fallback_used'])
        self.assertEqual(len(res['skipped']), 1)
        self.assertEqual(res['skipped'][0]['reason'], 'unreachable')

    def test_default_capabilities_and_providers_detect(self):
        fake_ars = Path(self.temp.name) / 'fake-ars'
        (fake_ars / '.claude-plugin').mkdir(parents=True)
        (fake_ars / 'MODE_REGISTRY.md').write_text('# registry\n', encoding='utf-8')
        (fake_ars / '.claude-plugin/plugin.json').write_text(
            json.dumps({'name': 'ars', 'version': '3.24.3'}), encoding='utf-8'
        )
        _, linked = run_wfhctl('link-provider', self.ws, '--name', 'ars-main', '--root', fake_ars, '--kind', 'ars')
        self.assertEqual(set(linked['provider']['capabilities']), set(wfh_tools.CAPABILITIES[:6]))

        _, detected = run_wfhctl('providers', self.ws, '--detect', '--json')
        self.assertEqual(len(detected['providers']), 1)
        self.assertIn('python3', detected['local_tools'])
        self.assertEqual(len(detected['builtins']), 3)


class RunTracerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wfh-run-test-')
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name) / 'proj'
        run_wfhctl('init', self.ws, '--mode', 'full')
        (self.ws / 'data').mkdir()
        (self.ws / 'data/raw.csv').write_text('x,y\n1,2\n', encoding='utf-8')

    def test_outputs_sidecars_and_matching_directory_fingerprint(self):
        script = self.ws / 'make_figs.py'
        script.write_text(
            'from pathlib import Path\n'
            'Path("out/figs/sub").mkdir(parents=True, exist_ok=True)\n'
            'Path("out/result.csv").write_text("k,v\\n1,3\\n", encoding="utf-8")\n'
            'Path("out/plot.png").write_bytes(b"\\x89PNG\\r\\n\\x1a\\nfake")\n'
            'Path("out/figs/sub/a.svg").write_text("<svg></svg>", encoding="utf-8")\n',
            encoding='utf-8',
        )
        _, res = run_wfhctl(
            'run', self.ws,
            '--input', 'data/raw.csv',
            '--output', 'out/result.csv',
            '--output', 'out/plot.png',
            '--output', 'out/figs',
            '--name', 'figgen',
            '--', sys.executable, 'make_figs.py',
        )
        self.assertTrue(res['ok'])
        self.assertIn('out/plot.png.meta.json', res['sidecars'])
        self.assertIn('out/figs/sub/a.svg.meta.json', res['sidecars'])
        self.assertTrue((self.ws / 'out/figs/sub/a.svg.meta.json').is_file())
        sidecar = json.loads((self.ws / 'out/plot.png.meta.json').read_text(encoding='utf-8'))
        self.assertEqual(sidecar['run_id'], res['run_id'])
        self.assertEqual(sidecar['manifest'], res['manifest'])

        _, fp = run_wfhctl('fingerprint', self.ws, 'out/figs')
        self.assertEqual(fp['out/figs'], res['outputs']['out/figs'])

    def test_nonzero_exit_still_writes_manifest_and_stderr(self):
        _, res = run_wfhctl(
            'run', self.ws, '--no-env',
            '--', sys.executable, '-c', 'import sys; sys.stderr.write("boom\\n"); sys.exit(7)',
            expect_code=7,
        )
        self.assertFalse(res['ok'])
        self.assertEqual(res['exit_code'], 7)
        manifest = json.loads((self.ws / res['manifest']).read_text(encoding='utf-8'))
        self.assertEqual(manifest['exit_code'], 7)
        stderr = (self.ws / manifest['stderr_log']).read_text(encoding='utf-8')
        self.assertIn('boom', stderr)

    def test_timeout_returns_124_and_marks_timed_out(self):
        _, res = run_wfhctl(
            'run', self.ws, '--timeout', '1', '--no-env',
            '--', sys.executable, '-c', 'import time; time.sleep(5)',
            expect_code=124,
        )
        self.assertEqual(res['exit_code'], 124)
        self.assertTrue(res['timed_out'])
        manifest = json.loads((self.ws / res['manifest']).read_text(encoding='utf-8'))
        self.assertTrue(manifest['timed_out'])

    def test_bind_records_runs_and_evidence_without_marking_done(self):
        run_wfhctl('add-task', self.ws, '--id', 'T01', '--title', '拟合计算', '--outputs', 'out/fit.csv')
        _, res = run_wfhctl(
            'run', self.ws, '--task', 'T01', '--bind',
            '--input', 'data/raw.csv',
            '--output', 'out/fit.csv',
            '--', sys.executable, '-c',
            'from pathlib import Path; Path("out").mkdir(exist_ok=True); Path("out/fit.csv").write_text("a\\n1\\n", encoding="utf-8")',
        )
        self.assertTrue(res['bound'])
        t01 = next((self.ws / 'tasks').glob('T01-*.md'))
        doc = wfh_core.Markdown(t01.read_text(encoding='utf-8'))
        self.assertEqual(doc.frontmatter['status'], 'todo')
        self.assertEqual(len(doc.frontmatter['runs']), 1)
        self.assertIn(res['manifest'], doc.frontmatter['evidence_versions'])
        self.assertIn('data/raw.csv', doc.frontmatter['evidence_versions'])
        manifest = json.loads((self.ws / res['manifest']).read_text(encoding='utf-8'))
        self.assertNotIn('git', manifest)
        self.assertIn('out/fit.csv', doc.frontmatter['evidence_versions'])

        _, closed = run_wfhctl('close', self.ws, '--task', 'T01', '--result', 'complete', '--skip-overview')
        self.assertEqual(closed['status'], 'done')
        self.assertIn(res['manifest'], closed['evidence_versions'])
        self.assertIn('data/raw.csv', closed['evidence_versions'])

        _, doctor = run_wfhctl('doctor', self.ws, '--json')
        self.assertTrue(doctor['ok'], doctor)

    def test_bind_validation_bad_inputs_and_scope_denial(self):
        _, err = run_wfhctl('run', self.ws, '--bind', '--', sys.executable, '-c', 'pass', expect_code=1)
        self.assertEqual(err['error'], 'TASK_ID_INVALID')

        run_wfhctl('run', self.ws, '--input', 'data/missing.csv', '--', sys.executable, '-c', 'pass', expect_code=1)
        run_wfhctl('run', self.ws, '--input', '../escape.csv', '--', sys.executable, '-c', 'pass', expect_code=1)

        run_wfhctl('scope', 'start', self.ws, '--mode', 'readonly')
        _, denied = run_wfhctl('run', self.ws, '--', sys.executable, '-c', 'pass', expect_code=2)
        self.assertEqual(denied['error'], 'SCOPE_DENIED')

        run_wfhctl('scope', 'start', self.ws, '--mode', 'write-scoped', '--deny-read', 'data/raw.csv')
        _, denied2 = run_wfhctl(
            'run', self.ws, '--input', 'data/raw.csv', '--', sys.executable, '-c', 'pass', expect_code=2
        )
        self.assertEqual(denied2['error'], 'SCOPE_DENIED')


class CiteCheckTests(unittest.TestCase):
    def test_normalize_extract_and_parse_bibtex(self):
        self.assertEqual(wfh_tools.normalize_doi('https://doi.org/10.1038/NATURE12345.'), '10.1038/nature12345')
        self.assertEqual(wfh_tools.normalize_doi('doi: 10.1126/science.abc1234;'), '10.1126/science.abc1234')
        self.assertIsNone(wfh_tools.normalize_doi('not-a-doi'))

        dois = wfh_tools.extract_dois_from_text('See 10.1038/s41586-020-0001-1 and https://dx.doi.org/10.1038/S41586-020-0001-1.')
        self.assertEqual(dois, ['10.1038/s41586-020-0001-1'])

        bib = (
            '@comment{ignored note}\n'
            '@string{nat = "Nature"}\n'
            '@preamble{"ignored"}\n'
            '@article{li2024,\n'
            '  title = {Solid Electrolyte {Li$_2$S} Interface Study},\n'
            '  author = "Zhang, Wei and Li, Ming",\n'
            '  year = 2024,\n'
            '  doi = {https://doi.org/10.1000/test.2024},\n'
            '  journal = {Nature Energy}\n'
            '}\n'
        )
        parsed = wfh_tools.parse_bibtex(bib)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]['key'], 'li2024')
        self.assertIn('{Li$_2$S}', parsed[0]['title'])
        self.assertEqual(parsed[0]['year'], '2024')
        self.assertEqual(parsed[0]['doi'], '10.1000/test.2024')

    def test_mixed_benchmark_with_scope_disclaimer(self):
        records = {}
        entries = []
        for idx in range(1, 6):
            doi = f'10.1000/ok.{idx}'
            entries.append({'key': f'ok{idx}', 'title': f'Battery Interface Study {idx}', 'author': 'Wang, Lin', 'year': '2023', 'doi': doi})
            records[doi] = (200, {'message': {
                'DOI': doi, 'title': [f'Battery Interface Study {idx}'],
                'author': [{'family': 'Wang', 'given': 'Lin'}],
                'published-print': {'date-parts': [[2023]]},
            }})
        for idx in range(1, 3):
            doi = f'10.1000/fake.{idx}'
            entries.append({'key': f'fake{idx}', 'title': f'Ghost Paper {idx}', 'doi': doi})
            records[doi] = (404, None)
        entries.append({'key': 'mm_title', 'title': 'Completely Different Chemistry Paper', 'author': 'Chen, Bo', 'year': '2022', 'doi': '10.1000/mm.1'})
        records['10.1000/mm.1'] = (200, {'message': {
            'DOI': '10.1000/mm.1', 'title': ['Catalysis Over Platinum Surfaces'],
            'author': [{'family': 'Chen', 'given': 'Bo'}], 'issued': {'date-parts': [[2022]]},
        }})
        entries.append({'key': 'mm_year', 'title': 'Ion Transport Kinetics', 'author': 'Liu, Yang', 'year': '2018', 'doi': '10.1000/mm.2'})
        records['10.1000/mm.2'] = (200, {'message': {
            'DOI': '10.1000/mm.2', 'title': ['Ion Transport Kinetics'],
            'author': [{'family': 'Liu', 'given': 'Yang'}], 'issued': {'date-parts': [[2024]]},
        }})
        entries.append({'key': 'ret1', 'title': 'Withdrawn Claim Paper', 'author': 'Gao, Fei', 'year': '2021', 'doi': '10.1000/ret.1'})
        records['10.1000/ret.1'] = (200, {'message': {
            'DOI': '10.1000/ret.1', 'title': ['Withdrawn Claim Paper'],
            'author': [{'family': 'Gao', 'given': 'Fei'}], 'issued': {'date-parts': [[2021]]},
            'update-to': [{'type': 'retraction'}],
        }})

        def fake_fetcher(url, headers, timeout):
            for doi, resp in records.items():
                if doi.replace('/', '%2F') in url or doi.replace('/', '%2f') in url:
                    return resp
            return (404, None)

        report = wfh_tools.check_citations(entries, fetcher=fake_fetcher)
        self.assertEqual(report['scope'], wfh_tools.SCOPE_DISCLAIMER)
        self.assertEqual(report['summary']['verified'], 5)
        self.assertEqual(report['summary']['not_found'], 2)
        self.assertEqual(report['summary']['mismatch'], 2)
        self.assertEqual(report['summary']['retracted'], 1)
        self.assertEqual(report['summary']['total'], 10)

    def test_crossref_404_falls_back_to_openalex(self):
        def fake_fetcher(url, headers, timeout):
            if 'api.crossref.org' in url:
                return (404, None)
            if 'api.openalex.org' in url:
                return (200, {
                    'doi': 'https://doi.org/10.1000/oa.only',
                    'title': 'OpenAlex Indexed Study',
                    'authorships': [{'author': {'display_name': 'Mei Zhao'}}],
                    'publication_year': 2024,
                    'primary_location': {'source': {'display_name': 'J. Electrochem.'}},
                    'is_retracted': False,
                })
            return (404, None)

        report = wfh_tools.check_citations(
            [{'key': 'oa1', 'title': 'OpenAlex Indexed Study', 'author': 'Zhao, Mei', 'year': '2024', 'doi': '10.1000/oa.only'}],
            fetcher=fake_fetcher,
        )
        self.assertEqual(report['results'][0]['status'], 'verified')
        self.assertEqual(report['results'][0]['source'], 'openalex')

    def test_missing_doi_default_and_search_title(self):
        entry = [{'key': 'nodoi', 'title': 'Solid State Electrolyte Review', 'author': 'Xu, Hao', 'year': '2023'}]
        default_res = wfh_tools.check_citations(entry, fetcher=lambda *a: (_ for _ in ()).throw(AssertionError('should not fetch')))
        self.assertEqual(default_res['results'][0]['status'], 'missing_doi')

        def search_fetcher(url, headers, timeout):
            self.assertIn('search=', url)
            return (200, {'results': [{
                'doi': 'https://doi.org/10.1000/found.by.title',
                'title': 'Solid State Electrolyte Review',
                'authorships': [{'author': {'display_name': 'Hao Xu'}}],
                'publication_year': 2023,
                'is_retracted': False,
            }]})

        found_res = wfh_tools.check_citations(entry, search_title=True, fetcher=search_fetcher)
        self.assertEqual(found_res['results'][0]['status'], 'verified_by_title_unconfirmed_doi')

    def test_network_error_and_cli_offline_never_fake_verified_or_not_found(self):
        def down_fetcher(url, headers, timeout):
            raise ConnectionError('network down')

        res = wfh_tools.check_citations([{'key': 'k1', 'doi': '10.1000/any'}], fetcher=down_fetcher)
        self.assertEqual(res['results'][0]['status'], 'network_unavailable')
        self.assertEqual(res['summary'].get('verified', 0), 0)
        self.assertEqual(res['summary'].get('not_found', 0), 0)

        with tempfile.TemporaryDirectory(prefix='wfh-cite-cli-') as tmp:
            ws = Path(tmp) / 'proj'
            run_wfhctl('init', ws)
            (ws / 'refs.bib').write_text(
                '@article{r1, title={Test}, author={A, B}, year={2024}, doi={10.1000/off.1}}\n',
                encoding='utf-8',
            )
            _, data = run_wfhctl(
                'cite-check', ws, '--bib', 'refs.bib', '--offline', '--output', 'out/report.json', '--json',
                expect_code=2,
            )
            self.assertEqual(data['results'][0]['status'], 'network_unavailable')
            self.assertTrue((ws / 'out/report.json').is_file())
            saved = json.loads((ws / 'out/report.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['scope'], wfh_tools.SCOPE_DISCLAIMER)


class DraftAndE2ETests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='wfh-draft-test-')
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name) / 'proj'
        run_wfhctl('init', self.ws, '--mode', 'full', '--question', '固态电解质界面稳定性如何受温度影响？')
        (self.ws / 'BRIEF.md').write_text(
            '# 课题简报\n\n'
            '## 研究问题\n\n温度如何影响界面阻抗？\n\n'
            '## 范围\n\n仅讨论 25–60 °C。\n\n'
            '## 主张账本\n\n- C1：阻抗随温度升高下降。\n',
            encoding='utf-8',
        )
        (self.ws / 'TERMS.md').write_text('# 术语表\n\n- SEI：固态电解质界面膜。\n', encoding='utf-8')
        (self.ws / 'refs.bib').write_text(
            '@article{ok1, title={Verified Paper}, author={Li, A}, year={2024}, doi={10.1000/ok.1}}\n'
            '@article{bad1, title={Fake Paper}, author={Wu, B}, year={2024}, doi={10.1000/bad.1}}\n'
            '@article{unv1, title={Offline Paper}, author={Sun, C}, year={2024}, doi={10.1000/unv.1}}\n',
            encoding='utf-8',
        )
        self.verified = {
            'scope': wfh_tools.SCOPE_DISCLAIMER,
            'results': [
                {'key': 'ok1', 'doi': '10.1000/ok.1', 'status': 'verified'},
                {'key': 'bad1', 'doi': '10.1000/bad.1', 'status': 'not_found'},
                {'key': 'unv1', 'doi': '10.1000/unv.1', 'status': 'network_unavailable'},
            ],
        }
        (self.ws / 'verified.json').write_text(json.dumps(self.verified), encoding='utf-8')

    def test_draft_prep_collects_packet_and_warnings(self):
        run_wfhctl('explore', self.ws, '试探低温曲线')
        _, packet = run_wfhctl('draft-prep', self.ws, '--section', 'Results', '--verified', 'verified.json', '--json')
        self.assertEqual(packet['references']['verified_keys'], ['ok1'])
        self.assertEqual(packet['references']['unverified_keys'], ['unv1'])
        self.assertEqual(packet['references']['failed_keys'], ['bad1'])
        self.assertTrue(any('未核验' in w for w in packet['warnings']))
        self.assertTrue(any('未晋升' in w for w in packet['warnings']))

    def test_draft_check_error_codes_and_no_chemistry_false_positives(self):
        draft = self.ws / 'section.md'
        draft.write_text(
            '在 1C 与 2C 倍率下，C2H4 副产物保持稳定 [@ok1; @missing1]。\n'
            '支持主张 C1，但不应编造主张 C9。\n'
            '另见 \\cite{bad1, unv1}，以及 [citation] 和 Smith et al., YYYY。\n',
            encoding='utf-8',
        )
        _, res = run_wfhctl('draft-check', self.ws, 'section.md', '--verified', 'verified.json', '--json', expect_code=1)
        codes = {err['code'] for err in res['errors']}
        self.assertEqual(codes, {
            'CITATION_MISSING_IN_BIB',
            'CITATION_FAILED_VERIFICATION',
            'CITATION_UNVERIFIED',
            'DRAFT_PLACEHOLDER',
            'CLAIM_UNDECLARED',
        })
        undeclared = [err['target'] for err in res['errors'] if err['code'] == 'CLAIM_UNDECLARED']
        self.assertEqual(undeclared, ['C9'])

    def test_full_no_ars_end_to_end_loop(self):
        (self.ws / 'data').mkdir()
        (self.ws / 'data/eis.csv').write_text('T,R\n25,100\n60,40\n', encoding='utf-8')
        run_wfhctl('add-task', self.ws, '--id', 'T01', '--title', 'EIS 拟合', '--claim', 'C1', '--outputs', 'out/summary.csv')
        _, run_res = run_wfhctl(
            'run', self.ws, '--task', 'T01', '--bind',
            '--input', 'data/eis.csv', '--output', 'out/summary.csv',
            '--', sys.executable, '-c',
            'from pathlib import Path; Path("out").mkdir(exist_ok=True); Path("out/summary.csv").write_text("slope,-1.71\\n", encoding="utf-8")',
        )
        self.assertTrue(run_res['bound'])

        report = wfh_tools.check_citations(
            wfh_tools.parse_bibtex((self.ws / 'refs.bib').read_text(encoding='utf-8')),
            fetcher=lambda url, h, t: (
                (200, {'message': {'DOI': '10.1000/ok.1', 'title': ['Verified Paper'], 'author': [{'family': 'Li'}], 'issued': {'date-parts': [[2024]]}}})
                if 'ok.1' in url else (404, None)
            ),
        )
        (self.ws / 'cite-report.json').write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
        run_wfhctl('draft-prep', self.ws, '--section', 'Results', '--verified', 'cite-report.json', '--json')

        draft = self.ws / 'results_draft.md'
        draft.write_text('数据显示 25–60 °C 区间阻抗下降 [@ok1; @bad1]，支持主张 C1。\n', encoding='utf-8')
        _, fail = run_wfhctl('draft-check', self.ws, 'results_draft.md', '--verified', 'cite-report.json', '--json', expect_code=1)
        self.assertTrue(any(e['code'] == 'CITATION_FAILED_VERIFICATION' for e in fail['errors']))

        draft.write_text('数据显示 25–60 °C 区间阻抗下降 [@ok1]，支持主张 C1。\n', encoding='utf-8')
        _, ok = run_wfhctl('draft-check', self.ws, 'results_draft.md', '--verified', 'cite-report.json', '--json')
        self.assertTrue(ok['ok'])

        _, closed = run_wfhctl('close', self.ws, '--task', 'T01', '--result', 'complete', '--skip-overview')
        self.assertEqual(closed['status'], 'done')
        _, doctor = run_wfhctl('doctor', self.ws, '--json')
        self.assertTrue(doctor['ok'], doctor)


if __name__ == '__main__':
    unittest.main(verbosity=2)
