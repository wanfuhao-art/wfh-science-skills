#!/usr/bin/env python3
"""Publish the researcher-facing workbook from saved wfh project records."""

import argparse
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from wfh_core import (  # noqa: E402
    COMMANDS,
    Markdown,
    RESULTS,
    RESULT_FIELD,
    STAGES,
    STATES,
    STEP_FILE,
    STEP_ID,
    STEP_STAGES,
    acceptance_details,
    canonical_cli_path,
    check_completion,
    colored,
    directory_digest,
    entries,
    evidence_digest,
    evidence_path,
    fields,
    file_sha256,
    key,
    load_pending,
    make_steps,
    narrative,
    normalize_rel_path,
    open_reopens_from_docs,
    output_paths,
    pick,
    readable,
    review_dependencies,
    scan_directory,
    sources,
    state,
    strip_link,
    table_cells,
    tables,
)


NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
ET.register_namespace('', NS)
TEMPLATE = Path(__file__).resolve().parents[1] / 'assets/overview-template.xlsx'
WORKBOOK = '课题总览.xlsx'
MARKER = '_WFH_RESEARCH_OVERVIEW'
TABS = ('进度总览', '研究方案', '步骤与产出', '研究决定')
LINE_HEIGHTS = {'title': 30, 'action': 21, 'alertAction': 21, 'question': 20, 'metric': 22}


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
    recorded = pick(data, '命令', '动作', '人工动作').strip('`')
    action = readable(re.sub(r'^/wfh\s+', '', recorded))
    if not action:
        return narrative(flow.section('下一步')) or '下一步尚未记录', data
    targets = set(STEP_ID.findall(action))
    for step in steps:
        if step['id'] in targets and step['title'] not in action:
            action = re.sub(rf'(?<![A-Za-z0-9_]){step["id"]}(?![A-Za-z0-9_])',
                            f'{step["id"]} · {step["title"]}', action)
    return action, data


def pending_rows(sheet, items):
    for item in items:
        badge = re.fullmatch(r'【(待确认|待核验)】\s*(.*)', item)
        if badge and badge[2]:
            sheet.field(badge[1], badge[2], label_style='verify' if badge[1] == '待核验' else 'attention')
        else:
            sheet.wide(item)


def progress_sheet(styles, title, flow, steps, issues, *, single_file=False, open_reopens=()):
    sheet = Sheet(0, title, (13, 13, 13, 13, 13, 13, 13, 13), styles)
    rows = tables(flow.section('阶段'), '阶段', '状态')
    recorded = {pick(row, '#', '序号', 'ID'): readable(pick(row, '状态')) for row in rows}
    review_stages = {step['stage'] for step in steps
                     if step['status'] == 'done' and step['evidence_gaps']}

    def stage_status(number):
        value = recorded.get(str(number), '')
        if value == 'done' and number in review_stages:
            return '证据待复核', 'waiting'
        return state(value)

    phase = pick(flow.meta, 'Current stage', '当前阶段')
    match = re.match(r'[1-8]\b', phase)
    current_number = int(match[0]) if match else None
    if single_file:
        current = '研究记录'
        phase_status = state(readable(pick(flow.meta, '状态', 'Status')))
    else:
        current = STAGES[current_number - 1] if current_number else readable(phase) or '阶段待核对'
        phase_status = stage_status(current_number)
    updated = readable(pick(flow.meta, 'Updated', '更新时间', '更新', '生成', '确认日期')) or '未记录'
    try:
        updated = date.fromisoformat(updated)
    except ValueError:
        pass
    counts = Counter(step['status'] if not (step['conflicts'] or step['evidence_gaps']) else ''
                     for step in steps)
    unit_metrics = (
        ('当前阶段', current, 'metric'),
        ('阶段状态', *phase_status),
        ('已完成 / 步骤总数', f'{counts["done"]} / {len(steps)}' if steps else '尚未安排', 'metric'),
        ('进度记录日期', updated, 'metricDate' if isinstance(updated, date) else 'metric'),
    )
    sheet.row([(i * 2 + 2, i * 2 + 3, label, 'metricLabel')
               for i, (label, value, style) in enumerate(unit_metrics)], 21)
    sheet.row([(i * 2 + 2, i * 2 + 3, value, style)
               for i, (label, value, style) in enumerate(unit_metrics)], 32)

    action, details = next_action(flow, steps)
    affected = {step['id']: f'{step["id"]} · {step["title"]}：{"；".join(step["evidence_gaps"])}'
                for step in steps if step['evidence_gaps']}
    targets = set(STEP_ID.findall(action))
    action_requires_review = bool(affected) and (not targets or bool(targets.intersection(affected)))
    sheet.section('下一步')
    if issues:
        sheet.wide('先核对不一致的步骤记录', 'alertAction', 37)
    elif action_requires_review:
        sheet.wide('先复核影响下一步的证据', 'alertAction', 37)
    elif open_reopens:
        sheet.wide('先裁决未关闭的回环包', 'alertAction', 37)
    else:
        sheet.wide(action, 'action', 37)
    if issues or action_requires_review or open_reopens:
        sheet.field('原记录的下一步', action)
    for label, field_name in (('所需材料', '输入'), ('预期产出', '产出')):
        sheet.field(label, readable(pick(details, field_name)))

    pending = dict.fromkeys(item for item in entries(flow.section('未决问题', '未决项'))
                            if not item.startswith('[已解决]') and item.rstrip('。') != '无')
    if issues or affected or open_reopens or pending:
        sheet.section('待处理事项')
        for item in issues:
            sheet.field('记录待核对', item, label_style='attention')
        for item in affected.values():
            sheet.field('证据待复核', item, label_style='attention')
        for item in open_reopens:
            sheet.field('待裁决回环', item, label_style='attention')
        pending_rows(sheet, pending)

    if not single_file:
        sheet.section('研究阶段')
        sheet.row([(i + 2, i + 2, name, 'stageHere' if i + 1 == current_number else 'stage')
                   for i, name in enumerate(STAGES)], 25)
        sheet.row([(i + 2, i + 2, *stage_status(i + 1)) for i in range(len(STAGES))], 28)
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
    subq = (readable(pick(rq, 'sub_questions', '子问题')).strip('[]')
            or narrative(doc.section('Sub-Questions', '子问题')))
    sheet.field('子问题', subq)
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
        if step['evidence_state'] == 'legacy':
            sheet.field('验收版本', '历史验收未记录文件版本')
        for label, name in (('研究目标', 'objective'), ('所需材料', 'inputs'), ('证据来源', 'evidence'),
                            ('验证方法', 'method'), ('计划产出', 'output'), ('验收标准', 'checks'),
                            ('完成说明', 'completion'), ('风险与未决', 'risks'), ('步骤来源', 'path')):
            content = acceptance_details(step[name]) if name in ('checks', 'completion') else narrative(step[name])
            sheet.field(label, content)
    return sheet


def decision_sheet(styles, ledger, flow, docs):
    sheet = Sheet(3, '研究决定', (9, 19, 13, 26, 24, 14, 17, 14), styles)
    records = ledger.section('研究决定', '决策') or ledger.text
    decision = tables(records, '决策', '选择') or tables(records, '决定', '选择')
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
        rows = []
        for row in decision:
            id_text = readable(pick(row, 'ID', '#'))
            decision_key = readable(pick(row, 'decision_key'))
            id_cell = f'{id_text}\n{decision_key}' if decision_key else id_text
            basis_parts = [readable(pick(row, '来源与判断状态', '来源'))]
            for label in ('类别', '可逆性', '接受推荐'):
                value = readable(pick(row, label))
                if value:
                    basis_parts.append(f'{label} · {value}')
            rows.append([
                id_cell,
                readable(pick(row, '决策', '决定')),
                colored(readable(pick(row, '状态')), {'已确认'}, {'待确认', '草稿'}),
                readable(pick(row, '选择')),
                readable(pick(row, '理由')),
                readable(pick(row, '影响章节', '影响')),
                '\n'.join(filter(None, basis_parts)),
                readable(pick(row, 'MDR', '方法决定')),
            ])
        sheet.table(('编号', '研究决定', '确认状态', '选择', '理由', '影响', '依据', '方法记录'), rows)
    elif not pending:
        sheet.wide('研究决定待记录', 'muted')
    for path, doc in docs.items():
        if path.startswith(('decisions/MDR-', 'decisions/REOPEN-')):
            sheet.section(readable(doc.title) or Path(path).stem)
            sheet.field('记录状态', readable(pick(doc.meta, '状态', 'Status')))
            meta_labels = (
                ('日期', '类别', '影响章节', '关联术语', '关联任务', '替代它的 MDR')
                if path.startswith('decisions/MDR-')
                else ('分类', '来源任务', '日期')
            )
            for label in meta_labels:
                sheet.field(label, readable(pick(doc.meta, label)))
            items = list(doc.sections.items())
            for name, value in (items[1:] if doc.title else items):
                sheet.field(readable(name), narrative(value))
    terms = docs.get('TERMS.md')
    definitions_text = terms.text if terms else docs.get('BRIEF.md', Markdown()).section('术语')
    if definitions_text:
        sheet.section('课题术语')
        definitions = tables(definitions_text, '术语', '操作定义')
        if definitions:
            for row in definitions:
                parts = [readable(pick(row, '操作定义'))]
                for label in ('包含', '排除', '边界案例', '来源 / 依据', '首次确定', '状态'):
                    raw_value = (pick(row, '来源 / 依据', '来源', '依据')
                                 if label == '来源 / 依据' else pick(row, label))
                    if raw_value:
                        parts.append(f'{label} · {readable(raw_value)}')
                sheet.field(readable(pick(row, '术语')), '\n'.join(filter(None, parts)))
        else:
            sheet.wide(narrative('\n'.join(terms.sections.values()) if terms else definitions_text))
    return sheet


def publish(root, snapshot, destination):
    docs = {p: Markdown(data.decode('utf-8-sig')) for p, data in snapshot.items()}
    flow = docs.get('FLOW.md')
    brief = docs.get('BRIEF.md', Markdown())
    single_file = flow is None
    if single_file:
        wfh_pending, legacy_pending = load_pending(root)
        has_active_wfh = bool(wfh_pending.get('active'))
        has_legacy = legacy_pending is not None
        if any(name.startswith('tasks/') for name in docs) or has_active_wfh or has_legacy:
            raise ValueError('已有正式步骤或执行记录，缺少 FLOW.md')
        if not brief.title:
            raise ValueError('缺少可读的课题记录 BRIEF.md 或 FLOW.md')
        progress, steps, issues = brief, [], []
    else:
        if not flow.title:
            raise ValueError('缺少可读的课题进度记录 FLOW.md')
        progress = flow
        steps, issues = make_steps(root, docs, flow)
    open_reopens = open_reopens_from_docs(docs)
    title = re.sub(r'^WFH Research Flow\s*[:：]\s*', '', progress.title, flags=re.I)
    with ZipFile(TEMPLATE) as template:
        swatches = ET.fromstring(template.read('xl/worksheets/sheet1.xml'))
        styles = {cell.findtext(tag('v')): cell.get('s') for cell in swatches.iter(tag('c'))}
        pages = [
            progress_sheet(styles, readable(title), progress, steps, issues,
                           single_file=single_file, open_reopens=open_reopens),
            brief_sheet(styles, brief),
            step_sheet(styles, steps),
            decision_sheet(styles, docs.get('decisions/LEDGER.md', brief), progress, docs),
        ]
        book = ET.fromstring(template.read('xl/workbook.xml'))
        view = ET.Element(tag('bookViews'))
        node(view, 'workbookView', activeTab=0, firstSheet=0)
        sheets_pos = next((i for i, el in enumerate(book) if el.tag == tag('sheets')), 0)
        book.insert(sheets_pos, view)
        defined = ET.Element(tag('definedNames'))
        node(defined, 'definedName', name=MARKER, hidden=1).text = '1'
        calc_pos = next((i for i, el in enumerate(book) if el.tag == tag('calcPr')), len(book))
        book.insert(calc_pos, defined)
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


def refresh(root, *, existing_only=False):
    destination = root / WORKBOOK
    if existing_only and not (destination.exists() or destination.is_symlink()):
        return None
    check_destination(destination)
    with tempfile.NamedTemporaryFile(prefix='.wfh-overview-', suffix='.xlsx', dir=root, delete=False) as handle:
        staging = Path(handle.name)
    try:
        for _ in range(2):
            snapshot = sources(root)
            publish(root, snapshot, staging)
            check_destination(destination)
            if sources(root) == snapshot:
                if existing_only and not destination.is_file():
                    return None
                os.replace(staging, destination)
                return destination
        raise ValueError('课题记录仍在变化，保存完成后可重新打开课题总览')
    finally:
        staging.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path, help='已定位的课题目录')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--refresh-existing', action='store_true', help='只同步既有总览')
    mode.add_argument('--fingerprint', nargs='*', metavar='PATH', help='为声明证据输出 SHA-256 对照 JSON')
    mode.add_argument('--check-evidence', metavar='TASK_PATH', help='核对步骤最近一次验收的证据版本')
    args = parser.parse_args()
    try:
        root = args.project.resolve(strict=True)
        if args.fingerprint is not None:
            digests = {}
            for raw in args.fingerprint:
                norm = canonical_cli_path(root, raw)
                digests[norm] = evidence_digest(root, norm)
            print(json.dumps(digests, ensure_ascii=False, sort_keys=True))
        elif args.check_evidence is not None:
            task = evidence_path(root, args.check_evidence)
            doc = Markdown(task.read_text(encoding='utf-8-sig'))
            status, issues = check_completion(root, doc, args.check_evidence)
            print(json.dumps({'status': status, 'issues': issues}, ensure_ascii=False))
            return 1 if issues else 0
        else:
            outcome = refresh(root, existing_only=args.refresh_existing)
            print(outcome or '此课题尚未采用 Excel 总览')
        return 0
    except (OSError, ValueError, KeyError, ET.ParseError, BadZipFile) as error:
        print(f'课题记录未处理：{error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
