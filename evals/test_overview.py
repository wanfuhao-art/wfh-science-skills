#!/usr/bin/env python3
"""Exercise the installed-format workbook generator against synthetic records."""

import importlib.util
from pathlib import Path
import json
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
PREPARE_CASES = runpy.run_path(str(Path(__file__).with_name('prepare_cases.py')))['prepare']
SCRIPT = ROOT / 'wfh-research/scripts/update_overview.py'
BUILDER = ROOT / 'evals/build_overview_template.py'
spec = importlib.util.spec_from_file_location('update_overview_under_test', SCRIPT)
OVERVIEW = importlib.util.module_from_spec(spec)
spec.loader.exec_module(OVERVIEW)
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
NAME = '课题总览.xlsx'


class OverviewChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.cases = Path(cls.temp.name) / 'cases'
        PREPARE_CASES(cls.cases)

    def setUp(self):
        self.project = Path(self.temp.name) / self._testMethodName
        shutil.copytree(self.cases / 'eval-04/research', self.project)
        self.output = self.project / NAME

    def generate(self, success=True):
        response = subprocess.run([sys.executable, '-I', str(SCRIPT), str(self.project)],
                                  capture_output=True, text=True, check=False)
        self.assertEqual(response.returncode, 0 if success else 1, response.stderr)
        if success:
            self.assertEqual(Path(response.stdout.strip()), self.output.resolve())
        return response

    def xml(self, entry):
        with ZipFile(self.output) as workbook:
            return ET.fromstring(workbook.read(f'xl/{entry}.xml'))

    def sheet(self, number):
        return self.xml(f'worksheets/sheet{number}')

    def text(self, number):
        return ' '.join(el.text or '' for el in self.sheet(number).findall('.//m:t', NS))

    def cell(self, number, address):
        return self.sheet(number).findtext(f'.//m:c[@r="{address}"]/m:is/m:t', namespaces=NS)

    def test_backfill_four_sheets_and_native_navigation(self):
        records = {p: p.read_bytes() for p in self.project.rglob('*.md')}
        self.generate()
        tabs = [n.get('name') for n in self.xml('workbook').findall('m:sheets/m:sheet', NS)]
        self.assertEqual(tabs, ['进度总览', '研究方案', '步骤与产出', '研究决定'])
        self.assertEqual(self.sheet(3).find('m:autoFilter', NS).get('ref'), 'B5:I11')
        self.assertEqual(self.sheet(3).find('.//m:pane', NS).get('state'), 'frozen')
        links = {item.get('location') for item in self.sheet(1).findall('.//m:hyperlink', NS)}
        self.assertIn("'研究方案'!A1", links)
        progress = self.text(1)
        self.assertIn('只准备 T01', progress)
        self.assertNotIn('继续研究流程 只准备', progress)
        self.assertLess(progress.index('下一步'), progress.index('待处理事项'))
        self.assertLess(progress.index('待处理事项'), progress.index('研究阶段'))
        self.assertEqual(self.cell(1, 'D6'), '进行中')
        self.assertIn('模拟界面测量记录', self.text(2))
        self.assertIn('合成角色', self.text(2))
        brief = self.text(2)
        self.assertLess(brief.index('主张与证据路线'), brief.index('研究范围与背景'))
        self.assertEqual(self.cell(3, 'G6'), 'tasks/assets/T01/check.md')
        self.assertEqual(self.cell(3, 'G7'), '—')
        step_links = {item.get('ref'): item.get('location')
                      for item in self.sheet(3).findall('.//m:hyperlink', NS)}
        detail_cell = step_links['B6'].split('!')[1]
        self.assertTrue(self.cell(3, detail_cell).startswith('T01 ·'))
        self.assertEqual(step_links['H' + detail_cell[1:]], "'步骤与产出'!B6")
        self.assertIn('三条模拟记录的完整性与均值', self.text(4))
        self.assertEqual(records, {p: p.read_bytes() for p in self.project.rglob('*.md')})

    def test_saved_progress_updates_only_same_workbook(self):
        self.generate()
        self.assertEqual(self.cell(1, 'F6'), '0 / 6')
        self.assertIn('进行中', self.text(3))
        self.assertNotIn('记录通过', self.text(3))
        final = self.cases / 'eval-10/research'
        for name in ('FLOW.md', 'tasks/T01-check.md'):
            shutil.copyfile(final / name, self.project / name)
        self.generate()
        self.assertEqual(self.cell(1, 'F6'), '1 / 6')
        self.assertIn('已完成', self.text(3))
        self.assertIn('记录通过', self.text(3))
        self.assertEqual(list(self.project.glob('*.xlsx')), [self.output])

    def test_early_project_has_readable_missing_sections(self):
        shutil.rmtree(self.project / 'tasks')
        (self.project / 'BRIEF.md').unlink()
        (self.project / 'FLOW.md').write_text(
            '# WFH Research Flow: 尚在讨论\nCurrent stage: 1 — 研究设计\n'
            '## 未决问题\n- [UNRESOLVED] 对照组由作者确认。\n'
            '## 下一步\n- 命令：请作者确认对照组\n', encoding='utf-8')
        self.generate()
        self.assertIn('方案待整理', self.text(2))
        self.assertIn('步骤尚未安排', self.text(3))
        self.assertIn('对照组由作者确认', self.text(4))

    def test_resolved_planning_item_stays_in_flow_but_leaves_pending_view(self):
        flow = self.project / 'FLOW.md'
        source = flow.read_text(encoding='utf-8')
        resolved = '[已解决] 待安排效应比较；已登记 T02，依据为配对表和作者确认。'
        pending = '[UNRESOLVED] 还缺外部验证组。'
        updated = source.replace('无影响当前一步的未决项。', f'- {resolved}\n- {pending}')
        self.assertNotEqual(updated, source)
        flow.write_text(updated, encoding='utf-8')
        self.generate()
        for sheet in (1, 4):
            self.assertNotIn('待安排效应比较', self.text(sheet))
            self.assertIn('还缺外部验证组', self.text(sheet))
        self.assertIn(resolved, flow.read_text(encoding='utf-8'))

    def test_conflict_is_visible_and_does_not_rewrite_markdown(self):
        path = self.project / 'tasks/T01-check.md'
        content = path.read_text(encoding='utf-8').replace('状态：doing', '状态：done')
        path.write_text(content, encoding='utf-8')
        self.generate()
        self.assertIn('先核对不一致的步骤记录', self.text(1))
        self.assertIn('待核对', self.text(3))
        self.assertEqual(path.read_text(encoding='utf-8'), content)

    def test_done_step_with_missing_output_requires_review_until_restored(self):
        completed = self.cases / 'eval-10/research'
        for name in ('FLOW.md', 'tasks/T01-check.md'):
            shutil.copyfile(completed / name, self.project / name)
        evidence = self.project / 'tasks/assets/T01/check.md'
        original = evidence.read_bytes()
        evidence.unlink()
        records = {p: p.read_bytes() for p in self.project.rglob('*.md')}

        self.generate()
        self.assertEqual(self.cell(1, 'F6'), '0 / 6')
        self.assertIn('先复核影响下一步的证据', self.text(1))
        self.assertIn('声明产出缺失或为空：tasks/assets/T01/check.md', self.text(1))
        self.assertEqual(self.cell(3, 'D6'), '证据待复核')
        self.assertEqual(self.cell(3, 'H6'), '历史记录通过')
        self.assertEqual(records, {p: p.read_bytes() for p in self.project.rglob('*.md')})

        evidence.write_bytes(original)
        self.generate()
        self.assertEqual(self.cell(1, 'F6'), '1 / 6')
        self.assertNotIn('证据待复核', self.text(1))
        self.assertEqual(self.cell(3, 'D6'), '已完成')
        self.assertEqual(self.cell(3, 'H6'), '记录通过')

    def test_evidence_version_detects_replacement_at_same_path(self):
        completed = self.cases / 'eval-10/research'
        task_name = 'tasks/T01-check.md'
        for name in ('FLOW.md', task_name):
            shutil.copyfile(completed / name, self.project / name)
        evidence = 'tasks/assets/T01/check.md'
        evidence_path = self.project / evidence
        original = evidence_path.read_bytes()
        task = self.project / task_name

        versions = subprocess.check_output(
            [sys.executable, '-I', str(SCRIPT), str(self.project), '--fingerprint', evidence, 'data.csv'],
            text=True).strip()
        self.assertEqual(set(json.loads(versions)), {evidence, 'data.csv'})
        with task.open('a', encoding='utf-8') as output:
            output.write(f'\n### 复验\n- result: complete\n- evidence_versions: {versions}\n')

        def check(expected):
            proc = subprocess.run([sys.executable, '-I', str(SCRIPT), str(self.project),
                                   '--check-evidence', task_name], capture_output=True, text=True)
            self.assertEqual(json.loads(proc.stdout)['status'], expected)
            self.assertEqual(proc.returncode, int(expected != 'current'))

        check('current')
        for content in (b'', b'# Same path, different evidence\n'):
            with self.subTest(content=content):
                evidence_path.write_bytes(content)
                check('unverified')
                self.generate()
                self.assertEqual(self.cell(1, 'F6'), '0 / 6')
                self.assertEqual(self.cell(3, 'D6'), '证据待复核')
        evidence_path.write_bytes(original)
        check('current')
        data = self.project / 'data.csv'
        data.write_bytes(data.read_bytes() + b'D,99\n')
        check('unverified')
        self.generate()
        self.assertIn('证据与验收版本不一致：data.csv', self.text(1))

    def test_single_file_overview_uses_brief_without_creating_project_records(self):
        self.project = self.project.with_name('single-file')
        self.project.mkdir()
        self.output = self.project / NAME
        brief = self.project / 'BRIEF.md'
        content = ('# 合成单文件课题\n\n- 状态：已确认\n\n'
                   '## RQ Brief\n- research_question: 对照是否可比？\n\n'
                   '## 下一步\n- 动作：先核对对照批次\n\n'
                   '## 研究决定\n| ID | 决策 | 选择 | 理由 | 状态 |\n'
                   '|---|---|---|---|---|\n| D01 | 对照范围 | 同一批次 | 控制批次差异 | 已确认 |\n')
        brief.write_text(content, encoding='utf-8')
        self.generate()
        self.assertIn('先核对对照批次', self.text(1))
        self.assertIn('对照是否可比？', self.text(2))
        self.assertIn('控制批次差异', self.text(4))
        self.assertEqual(brief.read_text(encoding='utf-8'), content)
        self.assertEqual({path.name for path in self.project.iterdir()}, {'BRIEF.md', NAME})

    def test_automatic_refresh_does_not_create_first_workbook(self):
        command = [sys.executable, '-I', str(SCRIPT), str(self.project), '--refresh-existing']
        skipped = subprocess.check_output(command, text=True)
        self.assertIn('尚未采用 Excel 总览', skipped)
        self.assertFalse(self.output.exists())
        self.generate()
        flow = self.project / 'FLOW.md'
        flow.write_text(flow.read_text(encoding='utf-8').replace('2026-11-13', '2026-11-20'),
                        encoding='utf-8')
        saved = subprocess.check_output(command, text=True)
        self.assertEqual(Path(saved.strip()), self.output.resolve())
        self.assertEqual(list(self.project.glob('*.xlsx')), [self.output])

    def test_compact_index_reads_status_from_task_and_validates_path(self):
        flow = self.project / 'FLOW.md'
        head, rest = flow.read_text(encoding='utf-8').split('## 任务图\n', 1)
        _, tail = rest.split('## 决策台账', 1)
        rows = [f'| {path.name.split("-", 1)[0]} | `tasks/{path.name}` |'
                for path in sorted((self.project / 'tasks').glob('T*.md'))]
        compact = head + '## 任务图\n\n| Task | 步骤记录 |\n|---|---|\n' + '\n'.join(rows) + '\n\n## 决策台账' + tail
        flow.write_text(compact, encoding='utf-8')
        self.generate()
        self.assertEqual(self.cell(3, 'D6'), '进行中')
        task = self.project / 'tasks/T01-check.md'
        task.write_text(task.read_text(encoding='utf-8').replace('状态：doing', '状态：blocked'), encoding='utf-8')
        self.generate()
        self.assertEqual(self.cell(3, 'D6'), '受阻')
        self.assertEqual(flow.read_text(encoding='utf-8'), compact)
        flow.write_text(compact.replace('| T01 | `tasks/T01-check.md` |', '| T01 | `tasks/T01-wrong.md` |'),
                        encoding='utf-8')
        self.generate()
        self.assertEqual(self.cell(3, 'D6'), '待核对')
        self.assertIn('T01-wrong.md', self.text(1))

    def test_stale_evidence_taints_consumers_without_hiding_independent_next_step(self):
        completed = self.cases / 'eval-10/research'
        for name in ('FLOW.md', 'tasks/T01-check.md'):
            shutil.copyfile(completed / name, self.project / name)
        flow = self.project / 'FLOW.md'
        flow.write_text(flow.read_text(encoding='utf-8')
                        .replace('| T02 | 后续核对2 | prep | todo |', '| T02 | 后续核对2 | prep | done |')
                        .replace('| T06 | 后续核对6 | prep | todo | T02 |', '| T06 | 后续核对6 | prep | todo | — |')
                        .replace('- 命令：`/wfh 只准备 T01 的接手说明`',
                                 '- 人工动作：只准备 T06 的接手说明'), encoding='utf-8')
        task2 = self.project / 'tasks/T02-later.md'
        task2.write_text(task2.read_text(encoding='utf-8').replace('状态：todo', '状态：done')
                         + '\n- result: complete\n', encoding='utf-8')
        task6 = self.project / 'tasks/T06-later.md'
        task6.write_text(task6.read_text(encoding='utf-8').replace('Blocked by：T02', 'Blocked by：—'),
                         encoding='utf-8')
        self.generate()
        self.assertEqual(self.cell(1, 'F6'), '2 / 6')
        (self.project / 'tasks/assets/T01/check.md').write_bytes(b'')
        self.generate()
        self.assertEqual(self.cell(1, 'F6'), '0 / 6')
        self.assertEqual(self.cell(3, 'D7'), '证据待复核')
        self.assertIn('前置步骤待复核：T01', self.text(1))
        self.assertIn('只准备 T06', self.text(1))
        self.assertNotIn('先复核影响下一步的证据', self.text(1))

    def test_overview_reports_dependency_cycle(self):
        task = self.project / 'tasks/T01-check.md'
        task.write_text(task.read_text(encoding='utf-8').replace('Blocked by：—', 'Blocked by：T03'),
                        encoding='utf-8')
        flow = self.project / 'FLOW.md'
        flow.write_text(flow.read_text(encoding='utf-8').replace('| prep | doing | — | direct |',
                                                               '| prep | doing | T03 | direct |'),
                        encoding='utf-8')
        self.generate()
        self.assertIn('步骤依赖存在环', self.text(1))
        self.assertEqual(self.cell(3, 'D6'), '待核对')

    def test_completed_phase_displays_evidence_review_without_changing_history(self):
        completed = self.cases / 'eval-10/research'
        shutil.copyfile(completed / 'tasks/T01-check.md', self.project / 'tasks/T01-check.md')
        flow = self.project / 'FLOW.md'
        content = (completed / 'FLOW.md').read_text(encoding='utf-8')
        content = content.replace('| 4 | 执行 | active |', '| 4 | 执行 | done |')
        flow.write_text(content, encoding='utf-8')
        self.generate()
        self.assertEqual(self.cell(1, 'D6'), '已完成')

        (self.project / 'tasks/assets/T01/check.md').write_bytes(b'')
        self.generate()
        self.assertEqual(self.cell(1, 'D6'), '证据待复核')
        stages = next(row for row in self.sheet(1).findall('.//m:row', NS)
                      if [t.text for t in row.findall('.//m:t', NS)][-2:] == ['改稿', '定稿'])
        status_row = int(stages.get('r')) + 1
        self.assertEqual(self.cell(1, f'E{status_row}'), '证据待复核')
        self.assertEqual(self.cell(1, f'D{status_row}'), '已完成')
        self.assertEqual(self.cell(1, f'F{status_row}'), '待开始')
        self.assertEqual(flow.read_text(encoding='utf-8'), content)

    def test_lock_conflict_and_invalid_source_preserve_previous_file(self):
        self.output.write_bytes(b'reserving this name')
        self.assertIn('同名', self.generate(success=False).stderr)
        self.assertEqual(self.output.read_bytes(), b'reserving this name')
        self.output.unlink()
        self.generate()
        before = self.output.read_bytes()
        lock = self.project / ('~$' + NAME)
        lock.touch()
        self.assertIn('正在使用', self.generate(success=False).stderr)
        lock.unlink()
        (self.project / 'FLOW.md').unlink()
        self.assertIn('FLOW.md', self.generate(success=False).stderr)
        self.assertEqual(self.output.read_bytes(), before)

    def test_markdown_formula_like_values_are_excel_text(self):
        path = self.project / 'BRIEF.md'
        path.write_text('# 课题方案\n## RQ Brief\n- research_question: =1+2\n', encoding='utf-8')
        self.generate()
        self.assertIn('=1+2', self.text(2))
        self.assertFalse(self.sheet(2).findall('.//m:f', NS))

    def _mark_t01_done(self, completion_body):
        task = self.project / 'tasks/T01-check.md'
        text = task.read_text(encoding='utf-8').replace('状态：doing', '状态：done')
        text = re.sub(r'## 完成记录\n.*\Z', '## 完成记录\n' + completion_body + '\n', text, flags=re.S)
        task.write_text(text, encoding='utf-8')
        return task

    def _fingerprint(self, *paths):
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), str(self.project), '--fingerprint', *paths],
            capture_output=True, text=True, check=False,
        )

    def _check_evidence(self, task_rel):
        return subprocess.run(
            [sys.executable, '-I', str(SCRIPT), str(self.project), '--check-evidence', task_rel],
            capture_output=True, text=True, check=False,
        )

    def test_directory_output_empty_nonempty_mutation_and_escape(self):
        out_dir = self.project / 'tasks/assets/T01/results'
        out_dir.mkdir(parents=True)
        task = self.project / 'tasks/T01-check.md'
        text = task.read_text(encoding='utf-8').replace(
            '`tasks/assets/T01/check.md`', '`tasks/assets/T01/results/`',
        ).replace('状态：doing', '状态：done')
        task.write_text(text, encoding='utf-8')
        found, missing, invalid = OVERVIEW.output_paths(
            self.project.resolve(), '`tasks/assets/T01/results/`',
        )
        self.assertEqual((found, missing, invalid), ([], ['tasks/assets/T01/results'], []))
        self.assertNotEqual(self._fingerprint('tasks/assets/T01/results/').returncode, 0)

        sample = out_dir / 'a.csv'
        sample.write_text('x,y\n1,2\n', encoding='utf-8')
        fp = self._fingerprint('tasks/assets/T01/results/')
        self.assertEqual(fp.returncode, 0, fp.stderr)
        versions = json.loads(fp.stdout)
        self.assertEqual(list(versions), ['tasks/assets/T01/results'])
        self._mark_t01_done(f'- result: complete\n- evidence_versions: {json.dumps(versions)}')
        self.assertEqual(json.loads(self._check_evidence('tasks/T01-check.md').stdout)['status'], 'current')

        (out_dir / 'b.csv').write_text('extra\n1\n', encoding='utf-8')
        self.assertEqual(self._check_evidence('tasks/T01-check.md').returncode, 1)
        (out_dir / 'b.csv').unlink()
        sample.write_text('x,y\n1,9\n', encoding='utf-8')
        self.assertEqual(self._check_evidence('tasks/T01-check.md').returncode, 1)
        sample.unlink()
        self.assertEqual(self._check_evidence('tasks/T01-check.md').returncode, 1)

        outside = Path(self.temp.name) / 'outside_dir_secret.txt'
        outside.write_text('secret', encoding='utf-8')
        escape_link = out_dir / 'escape.txt'
        escape_link.symlink_to(outside)
        found, missing, invalid = OVERVIEW.output_paths(
            self.project.resolve(), '`tasks/assets/T01/results/`',
        )
        self.assertEqual(invalid, ['tasks/assets/T01/results'])
        self.assertIn('越界', self._fingerprint('tasks/assets/T01/results').stderr)

    def test_dot_slash_relative_path_no_deadlock(self):
        task = self.project / 'tasks/T01-check.md'
        text = task.read_text(encoding='utf-8').replace(
            '`tasks/T01-check.md`；`tasks/assets/T01/check.md`', '`./data.csv`',
        )
        task.write_text(text, encoding='utf-8')
        fp = self._fingerprint('./data.csv')
        self.assertEqual(fp.returncode, 0, fp.stderr)
        versions = json.loads(fp.stdout)
        self.assertEqual(list(versions), ['data.csv'])
        self._mark_t01_done(f'- result: complete\n- evidence_versions: {json.dumps(versions)}')
        checked = self._check_evidence('tasks/T01-check.md')
        self.assertEqual(json.loads(checked.stdout)['status'], 'current')
        self.assertEqual(checked.returncode, 0)

        bad_versions = {'./data.csv': versions['data.csv']}
        self._mark_t01_done(f'- result: complete\n- evidence_versions: {json.dumps(bad_versions)}')
        bad = self._check_evidence('tasks/T01-check.md')
        self.assertEqual(bad.returncode, 1)
        self.assertIn('data.csv', bad.stdout)

    def test_out_of_root_output_declarations_are_unverified(self):
        outside = Path(self.temp.name) / 'escape.csv'
        outside.write_text('secret', encoding='utf-8')
        link = self.project / 'escape_link.csv'
        link.symlink_to(outside)
        for decl in ('`../escape.csv`', f'`{outside}`', '`escape_link.csv`'):
            with self.subTest(decl=decl):
                task = self.project / 'tasks/T01-check.md'
                base = re.sub(r'- 产出：.*', f'- 产出：{decl}', task.read_text(encoding='utf-8'))
                task.write_text(base, encoding='utf-8')
                self._mark_t01_done('- result: complete\n- evidence_versions: {}')
                checked = self._check_evidence('tasks/T01-check.md')
                payload = json.loads(checked.stdout)
                self.assertEqual(payload['status'], 'unverified')
                self.assertTrue(any('越界或无效' in issue for issue in payload['issues']))

    def test_non_path_backtick_tokens_not_flagged_missing(self):
        found, missing, invalid = OVERVIEW.output_paths(
            self.project.resolve(), '`data.csv`（采用 `UTF-8` 编码，对应 `R01`）',
        )
        self.assertEqual(found, ['data.csv'])
        self.assertEqual(missing, [])
        self.assertEqual(invalid, [])

    def test_step_id_word_boundaries(self):
        sample = 'CR2032 扣电采用 BERT01 与 FT01 基线，T01_bak 不算；准备T01说明。'
        self.assertEqual(OVERVIEW.STEP_ID.findall(sample), ['T01'])
        flow = OVERVIEW.Markdown('## 下一步\n- 动作：准备CR2032与T01说明\n')
        action, _ = OVERVIEW.next_action(flow, [{'id': 'T01', 'title': '核对记录'}])
        self.assertIn('CR2032', action)
        self.assertIn('T01 · 核对记录', action)

    def test_result_field_anchors_and_formatting(self):
        for body in ('- **result**: complete', '- result: COMPLETE', '2026-11-20 | run | result: complete；ok'):
            with self.subTest(body=body):
                self._mark_t01_done(body)
                status, issues = OVERVIEW.check_completion(
                    self.project.resolve(),
                    OVERVIEW.Markdown((self.project / 'tasks/T01-check.md').read_text(encoding='utf-8')),
                    'tasks/T01-check.md',
                )
                self.assertIn(status, ('legacy', 'current', 'unverified'))
                self.assertNotIn('缺少通过的完成记录', issues)
        self._mark_t01_done('- result: blocked\n- 备注：下次补数据后争取 result: complete')
        status, issues = OVERVIEW.check_completion(
            self.project.resolve(),
            OVERVIEW.Markdown((self.project / 'tasks/T01-check.md').read_text(encoding='utf-8')),
            'tasks/T01-check.md',
        )
        self.assertEqual(status, 'unverified')
        self.assertIn('缺少通过的完成记录', issues)

    def test_backtick_kind_and_executor_preserved(self):
        task = self.project / 'tasks/T01-check.md'
        text = task.read_text(encoding='utf-8').replace(
            '- 类型：prep', '- 类型：`claim`',
        ).replace(
            '- 执行方式：direct', '- 执行方式：`ARS:deep-research:quick`',
        )
        task.write_text(text, encoding='utf-8')
        docs = {'tasks/T01-check.md': OVERVIEW.Markdown(text)}
        flow = OVERVIEW.Markdown('## 任务图\n| Task | 步骤记录 |\n|---|---|\n| T01 | `tasks/T01-check.md` |\n')
        steps, issues = OVERVIEW.make_steps(self.project.resolve(), docs, flow)
        self.assertEqual(issues, [])
        self.assertEqual(steps[0]['stage'], 4)
        self.assertEqual(steps[0]['executor'], 'ARS:deep-research:quick')
        self.generate()
        self.assertEqual(self.cell(3, 'E6'), 'AI 与科研工具')

    def test_compact_flow_markdown_link_path(self):
        flow = self.project / 'FLOW.md'
        head, rest = flow.read_text(encoding='utf-8').split('## 任务图\n', 1)
        _, tail = rest.split('## 决策台账', 1)
        rows = [f'| {path.name.split("-", 1)[0]} | [{path.name}](tasks/{path.name}) |'
                for path in sorted((self.project / 'tasks').glob('T*.md'))]
        flow.write_text(
            head + '## 任务图\n\n| Task | 步骤记录 |\n|---|---|\n' + '\n'.join(rows) + '\n\n## 决策台账' + tail,
            encoding='utf-8',
        )
        self.generate()
        self.assertEqual(self.cell(3, 'D6'), '进行中')
        self.assertNotIn('步骤索引为', self.text(1))

    def test_dropped_step_not_tainted_by_stale_dependency(self):
        flow = self.project / 'FLOW.md'
        flow.write_text(
            flow.read_text(encoding='utf-8').replace(
                '| T02 | 后续核对2 | prep | todo |', '| T02 | 后续核对2 | prep | dropped |',
            ),
            encoding='utf-8',
        )
        task1 = self.project / 'tasks/T01-check.md'
        task1.write_text(task1.read_text(encoding='utf-8').replace('状态：doing', '状态：done'), encoding='utf-8')
        task2 = self.project / 'tasks/T02-later.md'
        task2.write_text(task2.read_text(encoding='utf-8').replace('状态：todo', '状态：dropped'), encoding='utf-8')
        self.generate()
        self.assertEqual(self.cell(3, 'D7'), '已取消')

    def test_explicit_stage_mapping_and_review_finalize_kinds(self):
        cases = [
            ('prep', '6 — 审稿', 6),
            ('integrate', '`5`', 5),
            ('integrate', '5 — 成稿整合', 5),
            ('review', '', 6),
            ('finalize', '', 8),
        ]
        for idx, (kind, explicit, expected) in enumerate(cases, 10):
            stage_line = f'- 阶段：{explicit}\n' if explicit else ''
            doc = OVERVIEW.Markdown(f'# T{idx} — 示例\n- 类型：{kind}\n{stage_line}- 状态：todo\n')
            flow = OVERVIEW.Markdown(f'## 任务图\n| Task | 步骤记录 |\n|---|---|\n| T{idx} | tasks/T{idx}.md |\n')
            steps, _ = OVERVIEW.make_steps(self.project.resolve(), {f'tasks/T{idx}.md': doc}, flow)
            self.assertEqual(steps[0]['stage'], expected, (kind, explicit))

    def test_spec_template_self_parse_multiline_subq_and_date(self):
        template_md = (ROOT / 'wfh-research/references/spec_template.md').read_text(encoding='utf-8')
        match = re.search(r'## 3\. 模板\s+```markdown\n(.*?)\n```', template_md, re.S)
        self.assertIsNotNone(match)
        sample = (match[1]
                  .replace('YYYY-MM-DD', '2026-11-20')
                  .replace('<一句疑问句；或 [UNRESOLVED]>', '界面电阻是否随温度下降？')
                  .replace('<子问题 1>', '低温区是否成立？')
                  .replace('<子问题 2>', '高温区是否偏移？'))
        single = Path(self.temp.name) / 'spec-single'
        single.mkdir()
        (single / 'BRIEF.md').write_text(sample, encoding='utf-8')
        proc = subprocess.run([sys.executable, '-I', str(SCRIPT), str(single)],
                              capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with ZipFile(single / NAME) as zf:
            s1 = ET.fromstring(zf.read('xl/worksheets/sheet1.xml'))
            s2 = ET.fromstring(zf.read('xl/worksheets/sheet2.xml'))
        p_values = [el.text or '' for el in s1.findall('.//m:t', NS)]
        p_text = ' '.join(p_values)
        b_text = ' '.join(el.text or '' for el in s2.findall('.//m:t', NS))
        date_cell = s1.find('.//m:c[@r="H6"]/m:v', NS)
        self.assertIsNotNone(date_cell)
        self.assertNotIn('未记录', p_values)
        self.assertNotIn('研究阶段', p_text)
        self.assertIn('低温区是否成立？', b_text)
        self.assertIn('高温区是否偏移？', b_text)

    def test_decision_sheet_preserves_ledger_mdr_reopen_terms_metadata(self):
        (self.project / 'decisions/LEDGER.md').write_text(
            '# 决策台账\n- 确认日期：2026-11-20\n\n## 决策\n'
            '| ID | decision_key | 决策 | 类别 | 选择 | 理由 | 来源与判断状态 | 可逆性 | 影响章节 | 接受推荐 | MDR | 状态 |\n'
            '|---|---|---|---|---|---|---|---|---|---|---|---|\n'
            '| D01 | research_design | 对照方式 | 实质性 | 同批次 | 控变量 | 作者已确认 | 难逆转 | Method | 是 | MDR-0001 | 已确认 |\n',
            encoding='utf-8',
        )
        (self.project / 'decisions/MDR-0001-batch.md').write_text(
            '- 日期：2026-11-18\n- 状态：已废弃\n- 类别：实质性\n- 影响章节：Method\n'
            '- 关联术语：模拟记录\n- 关联任务：T01\n- 替代它的 MDR：MDR-0002\n\n'
            '## 背景\n首节无标题保护测试。\n',
            encoding='utf-8',
        )
        (self.project / 'decisions/REOPEN-0001-check.md').write_text(
            '# REOPEN-0001: 复核对照\n- 课题 slug：demo\n- 日期：2026-11-19\n- 状态：closed\n'
            '- 来源任务：T01\n- 分类：CLAIM_REFUTED\n\n## 触发证据\n反例路径。\n',
            encoding='utf-8',
        )
        (self.project / 'TERMS.md').write_text(
            '# 术语\n| 术语 | 操作定义 | 包含 | 排除 | 边界案例 | 来源 / 依据 | 首次确定 | 状态 |\n'
            '|---|---|---|---|---|---|---|---|\n'
            '| 模拟记录 | 构造值 | 三行 | 真实实验 | 缺值不算 | [待核验] 合成脚本 | 2026-11-13 | 已确认 |\n',
            encoding='utf-8',
        )
        self.generate()
        d_text = self.text(4)
        for token in ('research_design', '实质性', '难逆转', '接受推荐 · 是',
                      '2026-11-18', 'Method', '模拟记录', 'MDR-0002', '首节无标题保护测试',
                      'CLAIM_REFUTED', 'T01', '2026-11-19',
                      '【待核验】 合成脚本', '首次确定 · 2026-11-13'):
            self.assertIn(token, d_text)

    def test_open_reopen_alerts_next_action_until_closed(self):
        reopen = self.project / 'decisions/REOPEN-0001-alert.md'
        reopen.write_text(
            '# REOPEN-0001: 解释受阻\n- 日期：2026-11-20\n- 状态：open\n'
            '- 来源任务：T01\n- 分类：CLAIM_REFUTED\n\n## 触发证据\n发现反例。\n',
            encoding='utf-8',
        )
        self.generate()
        p_text = self.text(1)
        self.assertIn('先裁决未关闭的回环包', p_text)
        self.assertIn('待裁决回环', p_text)
        self.assertIn('CLAIM_REFUTED', p_text)
        reopen.write_text(reopen.read_text(encoding='utf-8').replace('状态：open', '状态：closed'), encoding='utf-8')
        self.generate()
        p_text_after = self.text(1)
        self.assertNotIn('先裁决未关闭的回环包', p_text_after)
        self.assertNotIn('待裁决回环', p_text_after)

    def test_markdown_fences_duplicate_headings_and_short_table_rules(self):
        doc = OVERVIEW.Markdown(
            '# 标题\n## 方法\n保留内容\n```\n~~~\n代码内假闭合\n```\n### 方法\n子级同名不应覆盖\n\n'
            '| 列一 | 列二 |\n| - | -- |\n| A | B |\n'
        )
        self.assertEqual(doc.section('方法'), '保留内容')
        self.assertEqual(OVERVIEW.tables(doc.text, '列一', '列二'), [{'列一': 'A', '列二': 'B'}])

    def test_template_builder_deterministic_and_matches_packaged_asset(self):
        first = Path(self.temp.name) / 'tpl1.xlsx'
        second = Path(self.temp.name) / 'tpl2.xlsx'
        for out in (first, second):
            proc = subprocess.run([sys.executable, '-I', str(BUILDER), str(out)],
                                  capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        packaged = ROOT / 'wfh-research/assets/overview-template.xlsx'
        self.assertEqual(first.read_bytes(), packaged.read_bytes())
        with ZipFile(packaged) as zf:
            styles_xml = zf.read('xl/styles.xml').decode('utf-8')
            sheet1 = ET.fromstring(zf.read('xl/worksheets/sheet1.xml'))
            self.assertNotIn('PingFang SC', styles_xml)
            names = [el.text for el in sheet1.findall('.//m:v', NS)]
            self.assertEqual(len(names), 27)


if __name__ == '__main__':
    unittest.main(verbosity=2)
