#!/usr/bin/env python3
"""Publish the researcher-facing workbook from saved wfh project records."""

import argparse
from collections import Counter
from datetime import date
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile


NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
ET.register_namespace('', NS)
TEMPLATE = Path(__file__).resolve().parents[1] / 'assets/overview-template.xlsx'
WORKBOOK = '课题总览.xlsx'
MARKER = '_WFH_RESEARCH_OVERVIEW'
TABS = ('进度总览', '研究方案', '步骤与产出', '研究决定')
STAGES = ('研究设计', '研究方案', '步骤安排', '执行步骤', '成稿整合', '审稿', '改稿', '定稿')
LINE_HEIGHTS = {'title': 30, 'action': 21, 'alertAction': 21, 'question': 20, 'metric': 22}
STATES = {
    'done': ('已完成', 'done'), 'todo': ('待开始', 'muted'),
    'doing': ('进行中', 'active'), 'active': ('进行中', 'active'),
    'blocked': ('受阻', 'blocked'), 'waiting-user': ('待你处理', 'waiting'),
    'dropped': ('已取消', 'dropped'),
}
COMMANDS = {
    '/wfh-grill': '继续讨论研究设计', '/wfh-spec': '整理研究方案',
    '/wfh-tickets': '安排研究步骤', '/wfh-next': '准备接续步骤',
    '/wfh-implement-spec': '继续执行步骤', '/wfh-close': '核对产出并验收',
}
RESULTS = {'complete': '记录通过', 'partial': '记录部分通过', 'blocked': '记录受阻'}
STEP_ID = re.compile(r'[TR][0-9]{2,}')
STEP_FILE = re.compile(r'([TR][0-9]{2,})(?:-.+)?\.md')


def readable(text):
    text = re.sub(r'\[([^\]\n]+)\]\(([^\n)]+)\)',
                  lambda m: m[1] if m[1] == m[2] else f'{m[1]}（{m[2]}）', text)
    text = text.replace(chr(96), '').replace('**', '')
    text = text.replace('[UNRESOLVED]', '【待确认】').replace('[待核验]', '【待核验】')
    text = re.sub(r'\bARS:[\w-]+:[\w-]+\b', '使用科研工具', text)
    return re.sub(r'(?<![\w/])/wfh(?:-[a-z-]+)?\b',
                  lambda m: COMMANDS.get(m[0], '继续研究流程'), text).strip()


def key(label):
    return re.sub(r'[\s_-]+', '', label).strip('*').casefold()


def fields(text):
    result = {}
    for line in text.splitlines():
        line = line.strip().removeprefix('- ').replace('**', '')
        match = re.match(r'([^:：|]{1,45})[:：]\s*(.*)$', line)
        if match:
            result.setdefault(key(match[1]), match[2].strip())
    return result


def pick(row, *labels):
    return next((row[key(label)] for label in labels if row.get(key(label))), '')


class Markdown:
    def __init__(self, text=''):
        text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
        text = re.sub(r'(?ms)^ {0,3}(?:\x60{3}|~{3}).*?^ {0,3}(?:\x60{3}|~{3})[ \t]*$', '', text)
        headings = list(re.finditer(r'^#{1,3}[ \t]+(.+?)[ \t]*$', text, flags=re.M))
        self.text = text
        self.title = headings[0][1].strip() if headings and headings[0][0].startswith('# ') else ''
        self.sections = {}
        for heading, end in zip(headings, [m.start() for m in headings[1:]] + [len(text)]):
            name = re.sub(r'^\d+\.\s*', '', heading[1]).strip()
            self.sections[name] = text[heading.end():end].strip()
        if headings:
            rest = headings[1:] if self.title else headings
            self.meta = fields(text[:rest[0].start()] if rest else text)
        else:
            self.meta = fields(text)

    def section(self, *names):
        return next((body for title, body in self.sections.items() for name in names
                     if title == name or title.startswith((name + '（', name + ' (', name + ' /'))), '')


def table_cells(line):
    return [part.replace(r'\|', '|').strip()
            for part in re.split(r'(?<!\\)\|', line.strip().removeprefix('|').removesuffix('|'))]


def tables(text, *required):
    """Find the first GFM table with the requested headers."""
    lines = text.splitlines()
    for index, line in enumerate(lines[:-1]):
        if '|' not in line:
            continue
        header, rule = table_cells(line), table_cells(lines[index + 1])
        if len(header) != len(rule) or not all(re.fullmatch(r':?-{3,}:?', part) for part in rule):
            continue
        header = [key(label) for label in header]
        if not {key(label) for label in required} <= set(header):
            continue
        records = []
        for body in lines[index + 2:]:
            if '|' not in body:
                break
            values = table_cells(body)
            if len(values) != len(header):
                break
            records.append(dict(zip(header, values)))
        return records
    return []


def narrative(text):
    lines = []
    for line in text.splitlines():
        if not line.strip() or line.strip() in ('---', '—'):
            continue
        if line.strip().startswith('|'):
            cells = table_cells(line)
            if all(re.fullmatch(r':?-+:?', part) for part in cells):
                continue
            line = '  ｜  '.join(cells)
        lines.append(readable(line).lstrip('> '))
    return '\n'.join(lines)


def entries(text):
    return [readable(line.strip().removeprefix('- ').removeprefix('* '))
            for line in text.splitlines() if line.strip()]


def acceptance_details(text):
    text = narrative(text)
    text = re.sub(r'\bresult\s*[:：]\s*(complete|partial|blocked)\b',
                  lambda m: RESULTS[m[1]], text)
    return re.sub(r'(?m)^- \[([ xX])\]\s*',
                  lambda m: '已勾选 · ' if m[1].lower() == 'x' else '未勾选 · ', text)


def output_paths(root, declaration):
    quoted = re.findall(r'\x60([^\x60\n]+)\x60', declaration)
    candidates = quoted or re.split(r'[、，,；;\n]', declaration)
    found, missing = [], []
    for name in dict.fromkeys(raw.strip() for raw in candidates):
        relative = Path(name)
        if not name or name in ('—', '-', '无', '不适用') or relative.is_absolute() or '..' in relative.parts:
            continue
        path = root / relative
        if not path.resolve().is_relative_to(root):
            continue
        if path.is_file():
            found.append(name)
        elif quoted or relative.suffix or len(relative.parts) > 1:
            missing.append(name)
    return found, missing


def sources(root):
    paths = [root / name for name in ('FLOW.md', 'BRIEF.md', 'TERMS.md', 'decisions/LEDGER.md')]
    for directory, patterns in (
        ('tasks', ('[TR]*.md',)), ('decisions', ('MDR-*.md', 'REOPEN-*.md')),
    ):
        folder = root / directory
        if folder.exists() and not folder.resolve().is_relative_to(root):
            raise ValueError(f'课题记录目录指向课题之外：{directory}')
        for pattern in patterns:
            paths.extend(path for path in sorted(folder.glob(pattern))
                         if directory != 'tasks' or STEP_FILE.fullmatch(path.name))
    result = {}
    for path in paths:
        if not path.is_file():
            continue
        if not path.resolve().is_relative_to(root):
            raise ValueError(f'课题记录指向课题之外：{path.relative_to(root)}')
        result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result


def state(value):
    return STATES.get(value, (value or '未记录', 'muted'))


def colored(value, good, pending):
    if value in good:
        return value, 'done'
    if value in pending or value.startswith('【待'):
        return value, 'waiting'
    return value or '未记录', 'muted'


def make_steps(root, docs, flow):
    index, tracked, issues = {}, {}, []
    for row in tables(flow.section('任务图', '步骤安排'), '状态'):
        identifier = readable(pick(row, 'Task', 'ID', '步骤', '编号'))
        if not STEP_ID.fullmatch(identifier) or identifier in index:
            issues.append(f'进度记录中的步骤编号需要核对：{identifier or "缺编号"}')
            continue
        index[identifier] = row
    for path, doc in docs.items():
        match = STEP_FILE.fullmatch(Path(path).name)
        if not path.startswith('tasks/') or not match:
            continue
        identifier = match[1]
        if identifier in tracked:
            issues.append(f'{identifier} 有多份步骤记录：{tracked[identifier][0]}、{path}')
            continue
        tracked[identifier] = (path, doc)

    steps = []
    order = sorted(set(index) | set(tracked), key=lambda identifier: (identifier[0], int(identifier[1:])))
    for identifier in order:
        indexed = index.get(identifier, {})
        path, doc = tracked.get(identifier, ('', Markdown()))
        title = re.sub(r'^[TR]\d+\s*(?:[—–:：\-]\s*)?', '', doc.title).strip()
        title = title or pick(indexed, '标题', 'Title') or '步骤标题待补'
        status = readable(pick(doc.meta, '状态', 'Status'))
        indexed_status = readable(pick(indexed, '状态', 'Status'))
        deps = pick(doc.meta, 'Blocked by', '前置依赖', '依赖')
        executor = pick(doc.meta, '执行方式', 'Executor')
        output = pick(doc.meta, '产出', '产出路径', 'Outputs') or doc.section('产出', '产出路径')
        completion = doc.section('完成记录', '验收记录')
        found, missing = output_paths(root, output)
        actual = [name for name in found if name != path]
        conflicts = []
        if not path:
            conflicts.append(f'{identifier} 缺步骤文件，进度记录为「{state(indexed_status)[0]}」')
        elif not indexed:
            conflicts.append(f'{identifier} 尚未登记到进度记录')
        else:
            if status != indexed_status or status not in ('todo', 'doing', 'done', 'blocked', 'dropped'):
                conflicts.append(f'{identifier} 步骤记录为「{state(status)[0]}」，进度记录为「{state(indexed_status)[0]}」')
            if set(STEP_ID.findall(deps)) != set(STEP_ID.findall(pick(indexed, 'Blocked by', '依赖'))):
                conflicts.append(f'{identifier} 的前置依赖在两份记录中不一致')
            for label, recorded_value, indexed_value in (
                ('标题', title, pick(indexed, '标题', 'Title')),
                ('类型', pick(doc.meta, '类型', 'Type'), pick(indexed, '类型', 'Type')),
                ('执行方式', executor, pick(indexed, '执行方式', 'Executor')),
            ):
                if recorded_value and indexed_value and readable(recorded_value) != readable(indexed_value):
                    conflicts.append(f'{identifier} 的{label}在两份记录中不一致')
        invalid_dependencies = {dep for dep in STEP_ID.findall(deps)
                                if dep == identifier or dep not in tracked}
        if invalid_dependencies:
            conflicts.append(f'{identifier} 的前置步骤待核对：{"、".join(sorted(invalid_dependencies))}')
        issues.extend(conflicts)
        result = re.findall(r'\bresult\s*[:：]\s*(complete|partial|blocked)\b', completion)
        acceptance = RESULTS[result[-1]] if result else '尚未验收'
        evidence_gaps = []
        if status == 'done':
            if not result or result[-1] != 'complete':
                evidence_gaps.append('缺少通过的完成记录')
            if missing:
                evidence_gaps.append('声明产出缺失：' + '、'.join(missing))
        steps.append(dict(
            id=identifier, title=title, path=path, status=status, conflicts=conflicts, deps=deps,
            executor=executor, acceptance=acceptance, output=output, actual='；'.join(actual),
            evidence_gaps=evidence_gaps,
            conclusion=doc.section('结论'), checks=doc.section('验收标准'), completion=completion,
            objective=doc.section('主张', '目标'), evidence=doc.section('证据'),
            method=doc.section('分析', '方法', '人工动作'), risks=doc.section('风险与未决'), inputs=doc.section('输入'),
        ))
    return steps, issues


def tag(name):
    return f'{{{NS}}}{name}'


def node(parent, element, **attributes):
    return ET.SubElement(parent, tag(element), {k: str(v) for k, v in attributes.items()})


def col(number):
    return chr(ord('A') + number - 1)


def line_count(value, width):
    def units(line):
        return sum(2 if unicodedata.east_asian_width(c) in 'WFA' else 1 for c in line)

    return sum(max(1, (units(line) + width - 1) // width) for line in value.split('\n'))


class Sheet:
    def __init__(self, page, title, widths, styles):
        self.widths = widths
        self.styles = styles
        self.end = len(widths) + 1
        self.next_row = 1
        self.merges = []
        self.links = []
        self.filter = None
        self.tree = ET.Element(tag('worksheet'))
        tab_color = ('155C56', '557878', '416179', '85673F')[page]
        node(node(self.tree, 'sheetPr'), 'tabColor', rgb='FF' + tab_color)
        self.view = node(node(self.tree, 'sheetViews'), 'sheetView', showGridLines=0,
                         showRowColHeaders=0, zoomScale=95, tabSelected=int(page == 0), workbookViewId=0)
        node(self.tree, 'sheetFormatPr', defaultRowHeight=19)
        columns = node(self.tree, 'cols')
        for index, width in enumerate((4, *widths), 1):
            node(columns, 'col', min=index, max=index, width=width, customWidth=1)
        self.data = node(self.tree, 'sheetData')
        self.space(10)
        self.row([(2, self.end, title, 'title')], 44)
        nav = []
        for i, tab in enumerate(TABS):
            first = 2 + i * 2
            nav.append((first, first + 1, tab, 'navHere' if page == i else 'nav'))
            if page != i:
                self.links.append((f'{col(first)}{self.next_row}', f"'{tab}'!A1"))
        self.row(nav, 26)
        self.space(12)

    def row(self, segments, minimum=25):
        number = self.next_row
        self.next_row += 1
        height = minimum
        row = node(self.data, 'row', r=number)
        for first, last, value, style in segments:
            if isinstance(value, str):
                value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '', value)
                value = value[:32755] + '…（见原记录）' if len(value) > 32767 else value
                line_height = LINE_HEIGHTS.get(style, 15)
                width = sum(self.widths[first - 2:last - 1]) - 3
                safe_width = max(7, width * 15 // line_height)
                height = max(height, 8 + line_height * line_count(value, safe_width))
            for index in range(first, last + 1):
                cell = node(row, 'c', r=f'{col(index)}{number}', s=self.styles[style])
                if index != first:
                    continue
                if isinstance(value, (int, date)):
                    serial = (value - date(1899, 12, 30)).days if isinstance(value, date) else value
                    node(cell, 'v').text = str(serial)
                else:
                    cell.set('t', 'inlineStr')
                    text = node(node(cell, 'is'), 't')
                    text.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                    text.text = value
            if first != last:
                self.merges.append(f'{col(first)}{number}:{col(last)}{number}')
        row.set('ht', str(min(height, 405)))
        row.set('customHeight', '1')

    def space(self, height=8):
        self.row([], height)

    def wide(self, text, style='body', height=25):
        self.row([(2, self.end, text, style)], height)

    def section(self, title):
        self.space(11)
        self.wide(title, 'band', 25)

    def field(self, label, value, style='body', label_style='label'):
        if value:
            self.row([(2, 3, label, label_style), (4, self.end, value, style)])

    def table(self, headers, rows, filterable=False, spans=None):
        spans = spans or [(i, i) for i in range(2, 2 + len(headers))]
        first = self.next_row
        self.row([(left, right, value, 'header') for (left, right), value in zip(spans, headers)])
        for offset, row in enumerate(rows):
            stripe = 'tableAlt' if offset % 2 else 'tableBody'
            self.row([(left, right, *value) if isinstance(value, tuple) else (left, right, value, stripe)
                      for (left, right), value in zip(spans, row)], 27)
        if filterable and rows:
            self.filter = f'B{first}:{col(spans[-1][1])}{self.next_row - 1}'
            node(self.view, 'pane', ySplit=first, topLeftCell=f'A{first + 1}',
                 activePane='bottomLeft', state='frozen')
            node(self.view, 'selection', pane='bottomLeft', activeCell=f'B{first + 1}', sqref=f'B{first + 1}')

    def xml(self):
        if self.filter:
            node(self.tree, 'autoFilter', ref=self.filter)
        if self.merges:
            merges = node(self.tree, 'mergeCells', count=len(self.merges))
            for ref in self.merges:
                node(merges, 'mergeCell', ref=ref)
        if self.links:
            hyperlinks = node(self.tree, 'hyperlinks')
            for ref, location in self.links:
                node(hyperlinks, 'hyperlink', ref=ref, location=location)
        node(self.tree, 'pageMargins', left=.3, right=.3, top=.5, bottom=.5, header=.2, footer=.2)
        return ET.tostring(self.tree, encoding='utf-8', xml_declaration=True)


def next_action(flow, steps):
    data = fields(flow.section('下一步'))
    action = readable(pick(data, '命令', '动作'))
    if not action:
        return narrative(flow.section('下一步')) or '下一步尚未记录', data
    targets = set(STEP_ID.findall(action))
    for step in steps:
        if step['id'] in targets and step['title'] not in action:
            action = re.sub(rf'\b{step["id"]}\b', f'{step["id"]} · {step["title"]}', action)
    return action, data


def pending_rows(sheet, items):
    for item in items:
        badge = re.fullmatch(r'【(待确认|待核验)】\s*(.*)', item)
        if badge and badge[2]:
            sheet.field(badge[1], badge[2], label_style='verify' if badge[1] == '待核验' else 'attention')
        else:
            sheet.wide(item)


def progress_sheet(styles, title, flow, steps, issues):
    sheet = Sheet(0, title, (13, 13, 13, 13, 13, 13, 13, 13), styles)
    rows = tables(flow.section('阶段'), '阶段', '状态')
    recorded = {pick(row, '#', '序号', 'ID'): row for row in rows}
    phase = pick(flow.meta, 'Current stage', '当前阶段')
    match = re.match(r'[1-8]\b', phase)
    current_number = int(match[0]) if match else None
    current = STAGES[current_number - 1] if current_number else readable(phase) or '阶段待核对'
    phase_status = readable(pick(recorded.get(str(current_number), {}), '状态'))
    updated = readable(pick(flow.meta, 'Updated', '更新时间', '更新')) or '未记录'
    try:
        updated = date.fromisoformat(updated)
    except ValueError:
        pass
    counts = Counter(step['status'] if not (step['conflicts'] or step['evidence_gaps']) else ''
                     for step in steps)
    unit_metrics = (
        ('当前阶段', current, 'metric'),
        ('阶段状态', *state(phase_status)),
        ('已完成 / 步骤总数', f'{counts["done"]} / {len(steps)}' if steps else '尚未安排', 'metric'),
        ('进度记录日期', updated, 'metricDate' if isinstance(updated, date) else 'metric'),
    )
    sheet.row([(i * 2 + 2, i * 2 + 3, label, 'metricLabel')
               for i, (label, value, style) in enumerate(unit_metrics)], 21)
    sheet.row([(i * 2 + 2, i * 2 + 3, value, style)
               for i, (label, value, style) in enumerate(unit_metrics)], 32)

    action, details = next_action(flow, steps)
    evidence_gaps = [f'{step["id"]} · {step["title"]}：{"；".join(step["evidence_gaps"])}'
                     for step in steps if step['evidence_gaps']]
    sheet.section('下一步')
    if issues:
        sheet.wide('先核对不一致的步骤记录', 'alertAction', 37)
    elif evidence_gaps:
        sheet.wide('先复核缺少证据的步骤', 'alertAction', 37)
    else:
        sheet.wide(action, 'action', 37)
    if issues or evidence_gaps:
        sheet.field('原记录的下一步', action)
    for label, field_name in (('所需材料', '输入'), ('预期产出', '产出')):
        sheet.field(label, readable(pick(details, field_name)))

    pending = list(dict.fromkeys(entries(flow.section('未决问题', '未决项'))))
    if issues or evidence_gaps or pending:
        sheet.section('待处理事项')
        for item in issues:
            sheet.field('记录待核对', item, label_style='attention')
        for item in evidence_gaps:
            sheet.field('证据待复核', item, label_style='attention')
        pending_rows(sheet, pending)

    sheet.section('研究阶段')
    sheet.row([(i + 2, i + 2, name, 'stageHere' if i + 1 == current_number else 'stage')
               for i, name in enumerate(STAGES)], 25)
    sheet.row([(i + 2, i + 2, *state(readable(pick(recorded.get(str(i + 1), {}), '状态'))))
               for i in range(len(STAGES))], 28)
    if steps:
        sheet.section('步骤记录')
        statuses = ('done', 'doing', 'blocked', 'todo')
        sheet.row([(i * 2 + 2, i * 2 + 3, *state(code)) for i, code in enumerate(statuses)])
        sheet.row([(i * 2 + 2, i * 2 + 3, counts[code], 'metric') for i, code in enumerate(statuses)], 31)
        sheet.field('其他状态', '、'.join(f'{label} {counts[code]}'
                    for code, label in (('dropped', '已取消'), ('', '待核对')) if counts[code]))

    notes = [(label, readable(pick(details, field_name))) for label, field_name
             in (('遇到问题时', '失败时'), ('备注', '备注'))]
    if any(value for label, value in notes):
        sheet.section('补充说明')
        for label, value in notes:
            sheet.field(label, value)
    changes = tables(flow.section('修订记录'), '日期', '变更')
    if changes:
        sheet.section('近期进度变更')
        for item in changes[-5:][::-1]:
            sheet.field(readable(pick(item, '日期')), readable(' ｜ '.join(
                filter(None, [pick(item, '变更'), pick(item, '原因')]))))
    return sheet


def brief_sheet(styles, doc):
    sheet = Sheet(1, '研究方案', (9, 28, 13, 19, 24, 21, 9, 9), styles)
    if not doc.text:
        sheet.wide('方案待整理', 'muted')
        return sheet
    rq = fields(doc.section('RQ Brief', '研究问题'))
    question = narrative(pick(rq, 'research_question', '研究问题') or doc.section('研究问题'))
    if question:
        sheet.wide('研究问题', 'band')
        sheet.wide(question, 'question', 39)
    confirmation = readable(pick(doc.meta, '状态', 'Status'))
    sheet.field('方案状态', confirmation or '确认状态待核对')
    sheet.field('子问题', readable(pick(rq, 'sub_questions', '子问题')).strip('[]'))
    claims = tables(doc.section('主张清单', '研究主张', 'Claim Ledger'), '主张')
    if claims:
        sheet.section('主张与证据路线')
        headers = ('编号', '拟验证的主张', '证据状态', '证据来源', '验证方式', '风险', '溯源')
        keys = (('#', 'ID', '编号'), ('主张',), ('证据状态',), ('证据来源',), ('验证方式',), ('风险',), ('溯源',))
        rows = [[readable(pick(row, *aliases)) for aliases in keys] for row in claims]
        for row in rows:
            row[2] = colored(row[2], {'已验证'}, {'待分析', '推测', '部分支持'})
        sheet.table(headers, rows,
                    spans=[(2, 2), (3, 3), (4, 4), (5, 5), (6, 6), (7, 7), (8, 9)])
    open_questions = [('未决问题', narrative(doc.section('未决问题'))),
                      ('待核验事实', narrative(doc.section('待核验事实')))]
    if any(value for label, value in open_questions):
        sheet.section('待处理事项')
        for label, value in open_questions:
            sheet.field(label, value, label_style='attention')

    scope_fields = [(label, readable(pick(rq, field_name)).strip('[]')) for field_name, label in
                    (('in_scope', '纳入范围'), ('out_of_scope', '排除范围'), ('population', '研究对象'),
                     ('domain', '研究领域'), ('timeframe', '时间范围'), ('geography', '地区或数据来源地'))]
    context = [('问题背景', narrative(doc.section('问题陈述', '研究背景'))),
               ('研究贡献', narrative(doc.section('方案与贡献', '研究贡献'))),
               ('方案来源', readable(pick(doc.meta, '确认来源', '来源')))]
    if any(value for label, value in (*scope_fields, *context)):
        sheet.section('研究范围与背景')
        for label, value in (*scope_fields, *context):
            sheet.field(label, value)
    method = [(name, narrative(doc.section(name))) for name in ('方法决策', '验证与证伪', '材料学扩展')]
    if any(value for label, value in method):
        sheet.section('研究方法')
        for label, value in method:
            sheet.field(label, value)
    return sheet


def step_sheet(styles, steps):
    sheet = Sheet(2, '步骤与产出', (9, 25, 12, 15, 13, 25, 14, 24), styles)
    if not steps:
        sheet.wide('步骤尚未安排', 'muted')
        return sheet
    headers = ('编号', '研究步骤', '记录状态', '负责方', '前置步骤', '已找到的产出', '验收记录', '研究结论')
    data = []
    for step in steps:
        executor = step['executor']
        owner = 'AI 与科研工具' if executor.startswith('ARS:') else {
            'human': '研究者', 'direct': 'AI 本地处理'}.get(executor, '未记录')
        status = state(step['status'])
        acceptance = step['acceptance']
        if step['conflicts']:
            status = ('待核对', 'waiting')
            acceptance = '待核对'
        elif step['evidence_gaps']:
            status = ('证据待复核', 'waiting')
            acceptance = '历史' + acceptance if acceptance != '尚未验收' else acceptance
        data.append(((step['id'], 'stepId'), readable(step['title']), status, owner,
                     readable(step['deps']) or '未记录', step['actual'] or '—',
                     acceptance, narrative(step['conclusion']) or '—'))
    first_entry = sheet.next_row + 1
    sheet.table(headers, data, filterable=True)
    for offset, step in enumerate(steps):
        sheet.space(11)
        detail = sheet.next_row
        sheet.links.append((f'B{first_entry + offset}', f"'步骤与产出'!B{detail}"))
        sheet.links.append((f'H{detail}', f"'步骤与产出'!B{first_entry}"))
        sheet.row([(2, 7, f'{step["id"]} · {readable(step["title"])}', 'band'),
                   (8, 9, '返回步骤表', 'jump')], 26)
        sheet.field('证据待复核', '；'.join(step['evidence_gaps']), label_style='attention')
        for label, name in (('研究目标', 'objective'), ('所需材料', 'inputs'), ('证据来源', 'evidence'),
                            ('验证方法', 'method'), ('计划产出', 'output'), ('验收标准', 'checks'),
                            ('完成说明', 'completion'), ('风险与未决', 'risks'), ('步骤来源', 'path')):
            content = acceptance_details(step[name]) if name in ('checks', 'completion') else narrative(step[name])
            sheet.field(label, content)
    return sheet


def decision_sheet(styles, ledger, flow, docs):
    sheet = Sheet(3, '研究决定', (9, 19, 13, 26, 24, 14, 17, 14), styles)
    decision = tables(ledger.text, '决策', '选择') or tables(ledger.text, '决定', '选择')
    pending = dict.fromkeys([
        *entries(ledger.section('未决项', '未决问题')),
        *entries(ledger.section('待核验事实')),
        *(line for line in entries(flow.section('未决问题', '未决项')) if line.startswith('【')),
    ])
    if pending:
        sheet.section('待确认与待核验')
        pending_rows(sheet, pending)
    if decision:
        sheet.field('台账确认日期', readable(pick(ledger.meta, '确认日期')))
        sheet.section('选择与理由')
        keys = (('ID', '#'), ('决策', '决定'), ('状态',), ('选择',), ('理由',),
                ('影响章节', '影响'), ('来源与判断状态', '来源'), ('MDR', '方法决定'))
        rows = [[readable(pick(row, *aliases)) for aliases in keys] for row in decision]
        for row in rows:
            row[2] = colored(row[2], {'已确认'}, {'待确认', '草稿'})
        sheet.table(('编号', '研究决定', '确认状态', '选择', '理由', '影响', '依据', '方法记录'), rows)
    elif not pending:
        sheet.wide('研究决定待记录', 'muted')
    for path, doc in docs.items():
        if path.startswith(('decisions/MDR-', 'decisions/REOPEN-')):
            sheet.section(readable(doc.title) or Path(path).stem)
            sheet.field('记录状态', readable(pick(doc.meta, '状态', 'Status')))
            for name, value in list(doc.sections.items())[1:]:
                sheet.field(readable(name), narrative(value))
    terms = docs.get('TERMS.md', Markdown())
    if terms.text:
        sheet.section('课题术语')
        definitions = tables(terms.text, '术语', '操作定义')
        if definitions:
            for row in definitions:
                value = '\n'.join(filter(None, [
                    readable(pick(row, '操作定义')),
                    *(f'{label} · {readable(pick(row, label))}' for label in
                      ('包含', '排除', '边界案例', '状态') if pick(row, label)),
                ]))
                sheet.field(readable(pick(row, '术语')), value)
        else:
            sheet.wide(narrative('\n'.join(terms.sections.values())))
    return sheet


def publish(root, snapshot, destination):
    docs = {p: Markdown(data.decode('utf-8-sig')) for p, data in snapshot.items()}
    flow = docs.get('FLOW.md')
    if not flow or not flow.title:
        raise ValueError('缺少可读的课题进度记录 FLOW.md')
    title = re.sub(r'^WFH Research Flow\s*[:：]\s*', '', flow.title, flags=re.I)
    steps, issues = make_steps(root, docs, flow)
    with ZipFile(TEMPLATE) as template:
        swatches = ET.fromstring(template.read('xl/worksheets/sheet1.xml'))
        styles = {cell.findtext(tag('v')): cell.get('s') for cell in swatches.iter(tag('c'))}
        pages = [
            progress_sheet(styles, readable(title), flow, steps, issues),
            brief_sheet(styles, docs.get('BRIEF.md', Markdown())),
            step_sheet(styles, steps),
            decision_sheet(styles, docs.get('decisions/LEDGER.md', Markdown()), flow, docs),
        ]
        book = ET.fromstring(template.read('xl/workbook.xml'))
        view = ET.Element(tag('bookViews'))
        node(view, 'workbookView', activeTab=0, firstSheet=0)
        book.insert(0, view)
        node(node(book, 'definedNames'), 'definedName', name=MARKER, hidden=1).text = '1'
        replacements = {'xl/workbook.xml': ET.tostring(book, encoding='utf-8', xml_declaration=True)}
        replacements.update({f'xl/worksheets/sheet{i}.xml': page.xml() for i, page in enumerate(pages, 1)})
        with ZipFile(destination, 'w', ZIP_DEFLATED) as output:
            for name in template.namelist():
                output.writestr(name, replacements[name] if name in replacements else template.read(name))


def check_destination(path):
    if path.is_symlink():
        raise ValueError('课题总览路径是链接，无法安全更新')
    if not path.exists():
        return
    lock_names = ('~$' + path.name, '.~lock.' + path.name + '#')
    if any(path.with_name(name).exists() for name in lock_names):
        raise ValueError('工作簿正在使用。关闭工作簿后请说“更新课题总览”')
    try:
        with ZipFile(path) as existing:
            workbook = ET.fromstring(existing.read('xl/workbook.xml'))
            if any(n.get('name') == MARKER for n in workbook.iter(tag('definedName'))):
                return
    except (BadZipFile, KeyError, ET.ParseError):
        pass
    raise ValueError('课题目录中已存在同名文件，请先移动该文件以保留其内容')


def refresh(root):
    destination = root / WORKBOOK
    check_destination(destination)
    with tempfile.NamedTemporaryFile(prefix='.wfh-overview-', suffix='.xlsx', dir=root, delete=False) as handle:
        staging = Path(handle.name)
    try:
        for _ in range(2):
            snapshot = sources(root)
            publish(root, snapshot, staging)
            check_destination(destination)
            if sources(root) == snapshot:
                os.replace(staging, destination)
                return destination
        raise ValueError('课题记录仍在变化，保存完成后可重新打开课题总览')
    finally:
        staging.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path, help='已定位的课题目录（含 FLOW.md）')
    args = parser.parse_args()
    try:
        print(refresh(args.project.resolve()))
        return 0
    except (OSError, ValueError, KeyError, ET.ParseError, BadZipFile) as error:
        print(f'课题总览未更新：{error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
