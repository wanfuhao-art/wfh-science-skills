#!/usr/bin/env python3
"""Exercise the installed-format workbook generator against synthetic records."""

from pathlib import Path
import json
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
PREPARE_CASES = runpy.run_path(str(ROOT / 'evals/prepare_cases.py'))['prepare']
SCRIPT = ROOT / 'scripts/update_overview.py'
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


if __name__ == '__main__':
    unittest.main(verbosity=2)
