#!/usr/bin/env python3
"""Generate wfh-research/assets/overview-template.xlsx using only Python stdlib."""

import argparse
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

SS_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG_REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
CT_NS = 'http://schemas.openxmlformats.org/package/2006/content-types'

INK = '#19323A'
TEAL = '#155C56'
SLATE = '#53686F'
MIST = '#EDF4F3'
WHITE = '#FFFFFF'
DEFAULT_FONT = 'Microsoft YaHei'
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / 'wfh-research/assets/overview-template.xlsx'
TABS = ('进度总览', '研究方案', '步骤与产出', '研究决定')
DATE_FMT_ID = 200
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)

STYLES = (
    ('title', {'color': INK, 'size': 22, 'bold': True}),
    ('nav', {'color': TEAL, 'fill': MIST, 'bold': True, 'center': True}),
    ('navHere', {'color': WHITE, 'fill': TEAL, 'bold': True, 'center': True}),
    ('band', {'color': TEAL, 'fill': MIST, 'bold': True, 'bottom': '#D5E4E1'}),
    ('label', {'color': SLATE, 'fill': '#F3F6F6', 'bold': True}),
    ('metricLabel', {'color': SLATE, 'fill': '#F3F7F6', 'center': True, 'size': 10}),
    ('metric', {'color': INK, 'fill': '#F3F7F6', 'center': True, 'size': 16, 'bold': True}),
    ('metricDate', {'color': INK, 'fill': '#F3F7F6', 'center': True, 'size': 14, 'date': True}),
    ('action', {'color': '#114640', 'fill': '#DCF0EB', 'size': 15, 'bold': True}),
    ('question', {'color': INK, 'fill': '#E7F3F0', 'size': 14, 'bold': True}),
    ('alertAction', {'color': '#813A2B', 'fill': '#FBECE5', 'size': 15, 'bold': True}),
    ('attention', {'color': '#854711', 'fill': '#FAEDD6', 'bold': True, 'center': True}),
    ('verify', {'color': '#3E5D70', 'fill': '#E7EFF4', 'bold': True, 'center': True}),
    ('header', {'color': INK, 'fill': '#DCE9E7', 'bold': True, 'center': True,
                'bottom': '#B8CECA', 'right': '#CADDD9'}),
    ('stage', {'color': SLATE, 'fill': '#F1F5F5', 'bold': True, 'center': True}),
    ('stageHere', {'color': WHITE, 'fill': TEAL, 'bold': True, 'center': True}),
    ('body', {'color': INK, 'fill': WHITE}),
    ('tableBody', {'color': INK, 'fill': WHITE, 'right': '#DDE7E5'}),
    ('tableAlt', {'color': INK, 'fill': '#F4F7F6', 'right': '#DDE7E5'}),
    ('muted', {'color': SLATE, 'fill': '#F1F5F5', 'center': True}),
    ('done', {'color': '#145C44', 'fill': '#DEF0E6', 'bold': True, 'center': True}),
    ('active', {'color': '#204E77', 'fill': '#E4EFF9', 'bold': True, 'center': True}),
    ('waiting', {'color': '#78480E', 'fill': '#FAEDCF', 'bold': True, 'center': True}),
    ('blocked', {'color': '#872F35', 'fill': '#F9E7E8', 'bold': True, 'center': True}),
    ('dropped', {'color': '#535D67', 'fill': '#EDF0F1', 'center': True}),
    ('stepId', {'color': TEAL, 'bold': True, 'center': True}),
    ('jump', {'color': TEAL, 'fill': '#E1EFEC', 'bold': True, 'center': True}),
)


def argb(hex_color):
    cleaned = hex_color.lstrip('#').upper()
    if len(cleaned) != 6:
        raise ValueError(f'Expected 6-digit RGB hex color, got: {hex_color}')
    return 'FF' + cleaned


def xml_bytes(element, default_ns=SS_NS):
    ET.register_namespace('', default_ns)
    if default_ns == SS_NS:
        ET.register_namespace('r', REL_NS)
    return ET.tostring(element, encoding='utf-8', xml_declaration=True)


def build_styles(font_name):
    fonts = [(False, 11, None)]
    font_index = {fonts[0]: 0}
    fills = [None, 'gray125']
    fill_index = {None: 0, 'gray125': 1}
    borders = [(None, None)]
    border_index = {borders[0]: 0}
    cell_xfs = [(0, 0, 0, 0, 'left')]
    xf_index = {cell_xfs[0]: 0}
    style_ids = []

    for name, spec in STYLES:
        font_key = (bool(spec.get('bold', False)), int(spec.get('size', 11)), argb(spec['color']))
        if font_key not in font_index:
            font_index[font_key] = len(fonts)
            fonts.append(font_key)

        fill_key = argb(spec['fill']) if spec.get('fill') else None
        if fill_key not in fill_index:
            fill_index[fill_key] = len(fills)
            fills.append(fill_key)

        border_key = (
            argb(spec['right']) if spec.get('right') else None,
            argb(spec['bottom']) if spec.get('bottom') else None,
        )
        if border_key not in border_index:
            border_index[border_key] = len(borders)
            borders.append(border_key)

        num_fmt_id = DATE_FMT_ID if spec.get('date') else 0
        horizontal = 'center' if spec.get('center') else 'left'
        xf_key = (num_fmt_id, font_index[font_key], fill_index[fill_key], border_index[border_key], horizontal)
        if xf_key not in xf_index:
            xf_index[xf_key] = len(cell_xfs)
            cell_xfs.append(xf_key)
        style_ids.append((name, xf_index[xf_key]))

    root = ET.Element(f'{{{SS_NS}}}styleSheet')

    num_fmts = ET.SubElement(root, f'{{{SS_NS}}}numFmts', count='1')
    ET.SubElement(num_fmts, f'{{{SS_NS}}}numFmt', numFmtId=str(DATE_FMT_ID), formatCode='yyyy-mm-dd')

    fonts_el = ET.SubElement(root, f'{{{SS_NS}}}fonts', count=str(len(fonts)))
    for bold, size, color in fonts:
        font_el = ET.SubElement(fonts_el, f'{{{SS_NS}}}font')
        if bold:
            ET.SubElement(font_el, f'{{{SS_NS}}}b')
        ET.SubElement(font_el, f'{{{SS_NS}}}sz', val=str(size))
        if color:
            ET.SubElement(font_el, f'{{{SS_NS}}}color', rgb=color)
        ET.SubElement(font_el, f'{{{SS_NS}}}name', val=font_name)
        ET.SubElement(font_el, f'{{{SS_NS}}}family', val='2')
        ET.SubElement(font_el, f'{{{SS_NS}}}charset', val='134')

    fills_el = ET.SubElement(root, f'{{{SS_NS}}}fills', count=str(len(fills)))
    for entry in fills:
        fill_el = ET.SubElement(fills_el, f'{{{SS_NS}}}fill')
        if entry is None:
            ET.SubElement(fill_el, f'{{{SS_NS}}}patternFill', patternType='none')
        elif entry == 'gray125':
            ET.SubElement(fill_el, f'{{{SS_NS}}}patternFill', patternType='gray125')
        else:
            pattern = ET.SubElement(fill_el, f'{{{SS_NS}}}patternFill', patternType='solid')
            ET.SubElement(pattern, f'{{{SS_NS}}}fgColor', rgb=entry)

    borders_el = ET.SubElement(root, f'{{{SS_NS}}}borders', count=str(len(borders)))
    for right_color, bottom_color in borders:
        border_el = ET.SubElement(borders_el, f'{{{SS_NS}}}border')
        ET.SubElement(border_el, f'{{{SS_NS}}}left')
        if right_color:
            right_el = ET.SubElement(border_el, f'{{{SS_NS}}}right', style='thin')
            ET.SubElement(right_el, f'{{{SS_NS}}}color', rgb=right_color)
        else:
            ET.SubElement(border_el, f'{{{SS_NS}}}right')
        ET.SubElement(border_el, f'{{{SS_NS}}}top')
        if bottom_color:
            bottom_el = ET.SubElement(border_el, f'{{{SS_NS}}}bottom', style='thin')
            ET.SubElement(bottom_el, f'{{{SS_NS}}}color', rgb=bottom_color)
        else:
            ET.SubElement(border_el, f'{{{SS_NS}}}bottom')
        ET.SubElement(border_el, f'{{{SS_NS}}}diagonal')

    style_xfs = ET.SubElement(root, f'{{{SS_NS}}}cellStyleXfs', count='1')
    ET.SubElement(style_xfs, f'{{{SS_NS}}}xf', numFmtId='0', fontId='0', fillId='0', borderId='0')

    xfs_el = ET.SubElement(root, f'{{{SS_NS}}}cellXfs', count=str(len(cell_xfs)))
    for idx, (num_fmt_id, f_id, fl_id, b_id, horizontal) in enumerate(cell_xfs):
        if idx == 0:
            ET.SubElement(xfs_el, f'{{{SS_NS}}}xf', numFmtId='0', fontId='0',
                          fillId='0', borderId='0', xfId='0')
            continue
        xf_el = ET.SubElement(
            xfs_el, f'{{{SS_NS}}}xf',
            numFmtId=str(num_fmt_id), fontId=str(f_id), fillId=str(fl_id),
            borderId=str(b_id), xfId='0',
            applyNumberFormat='1', applyFont='1', applyFill='1',
            applyBorder='1', applyAlignment='1',
        )
        ET.SubElement(xf_el, f'{{{SS_NS}}}alignment',
                      horizontal=horizontal, vertical='center', wrapText='1')

    cell_styles = ET.SubElement(root, f'{{{SS_NS}}}cellStyles', count='1')
    ET.SubElement(cell_styles, f'{{{SS_NS}}}cellStyle', name='Normal', xfId='0', builtinId='0')
    return xml_bytes(root), style_ids


def build_sheet(style_ids=None):
    root = ET.Element(f'{{{SS_NS}}}worksheet')
    views = ET.SubElement(root, f'{{{SS_NS}}}sheetViews')
    ET.SubElement(views, f'{{{SS_NS}}}sheetView', showGridLines='0', workbookViewId='0')
    ET.SubElement(root, f'{{{SS_NS}}}sheetFormatPr', defaultRowHeight='15')
    data = ET.SubElement(root, f'{{{SS_NS}}}sheetData')
    if style_ids:
        for row_num, (name, xf_id) in enumerate(style_ids, 1):
            row = ET.SubElement(data, f'{{{SS_NS}}}row', r=str(row_num))
            cell = ET.SubElement(row, f'{{{SS_NS}}}c', r=f'A{row_num}', s=str(xf_id), t='str')
            ET.SubElement(cell, f'{{{SS_NS}}}v').text = name
    ET.SubElement(root, f'{{{SS_NS}}}pageMargins',
                  left='0.7', right='0.7', top='0.75', bottom='0.75',
                  header='0.3', footer='0.3')
    return xml_bytes(root)


def build_workbook():
    root = ET.Element(f'{{{SS_NS}}}workbook')
    sheets = ET.SubElement(root, f'{{{SS_NS}}}sheets')
    for idx, tab in enumerate(TABS, 1):
        ET.SubElement(sheets, f'{{{SS_NS}}}sheet', name=tab, sheetId=str(idx),
                      attrib={f'{{{REL_NS}}}id': f'rId{idx}'})
    return xml_bytes(root)


def build_workbook_rels():
    root = ET.Element(f'{{{PKG_REL_NS}}}Relationships')
    for idx in range(1, len(TABS) + 1):
        ET.SubElement(
            root, f'{{{PKG_REL_NS}}}Relationship',
            Id=f'rId{idx}',
            Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet',
            Target=f'worksheets/sheet{idx}.xml',
        )
    ET.SubElement(
        root, f'{{{PKG_REL_NS}}}Relationship',
        Id=f'rId{len(TABS) + 1}',
        Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles',
        Target='styles.xml',
    )
    return xml_bytes(root, PKG_REL_NS)


def build_root_rels():
    root = ET.Element(f'{{{PKG_REL_NS}}}Relationships')
    ET.SubElement(
        root, f'{{{PKG_REL_NS}}}Relationship',
        Id='rId1',
        Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument',
        Target='xl/workbook.xml',
    )
    return xml_bytes(root, PKG_REL_NS)


def build_content_types():
    root = ET.Element(f'{{{CT_NS}}}Types')
    ET.SubElement(root, f'{{{CT_NS}}}Default', Extension='rels',
                  ContentType='application/vnd.openxmlformats-package.relationships+xml')
    ET.SubElement(root, f'{{{CT_NS}}}Default', Extension='xml',
                  ContentType='application/xml')
    ET.SubElement(
        root, f'{{{CT_NS}}}Override', PartName='/xl/workbook.xml',
        ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml',
    )
    ET.SubElement(
        root, f'{{{CT_NS}}}Override', PartName='/xl/styles.xml',
        ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml',
    )
    for idx in range(1, len(TABS) + 1):
        ET.SubElement(
            root, f'{{{CT_NS}}}Override', PartName=f'/xl/worksheets/sheet{idx}.xml',
            ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml',
        )
    return xml_bytes(root, CT_NS)


def generate(output_path, font_name=DEFAULT_FONT):
    styles_xml, style_ids = build_styles(font_name)
    parts = [
        ('[Content_Types].xml', build_content_types()),
        ('_rels/.rels', build_root_rels()),
        ('xl/workbook.xml', build_workbook()),
        ('xl/_rels/workbook.xml.rels', build_workbook_rels()),
        ('xl/styles.xml', styles_xml),
        ('xl/worksheets/sheet1.xml', build_sheet(style_ids)),
        *(('xl/worksheets/sheet{}.xml'.format(idx), build_sheet()) for idx in range(2, len(TABS) + 1)),
    ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output_path, 'w') as archive:
        for name, payload in parts:
            info = ZipInfo(name, date_time=FIXED_ZIP_TIME)
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', nargs='?', type=Path, default=DEFAULT_OUTPUT,
                        help='Output path for overview-template.xlsx')
    parser.add_argument('--font', default=DEFAULT_FONT,
                        help=f'Font family name (default: {DEFAULT_FONT})')
    args = parser.parse_args()
    generate(args.output.expanduser().resolve(), args.font)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
