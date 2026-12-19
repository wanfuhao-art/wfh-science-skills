#!/usr/bin/env python3
"""Rebuild the standalone evaluation reports around their existing archive data."""
import argparse
import json
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = Path('docs/templates/eval-review.html')
REPORTS = {
    'ARS-FUSION-EVAL.html': ('wfh · 新旧协议演练（模拟 ARS）', 'time_seconds tokens'),
    'UX-EVAL-REVIEW.html': ('wfh · 技能使用体验评估', ''),
}
EMBEDDED = re.compile(r'^    const EMBEDDED_DATA = (.+);$', re.M)
MARKER = re.compile(r'@@(REPORT_TITLE|UNMEASURED_METRICS|ARCHIVE_DATA)@@')


def archive_data(page, name):
    payloads = EMBEDDED.findall(page)
    if len(payloads) != 1:
        raise ValueError(f'{name} must contain exactly one embedded archive')
    payload = payloads[0]
    if re.search(r'</?script(?=[\s/>])|<!--', payload, re.I):
        raise ValueError(f'{name} contains an unsafe HTML delimiter in the archive')
    document = json.loads(payload)
    runs = document.get('runs') if isinstance(document, dict) else None
    if not isinstance(runs, list) or not runs:
        raise ValueError(f'{name} must contain at least one evaluation output')
    ids = [run.get('id') if isinstance(run, dict) else None for run in runs]
    if not all(isinstance(identifier, str) and identifier for identifier in ids) or len(ids) != len(set(ids)):
        raise ValueError(f'{name} contains missing or duplicate output IDs')
    return payload


def report_updates(root):
    template = (root / TEMPLATE).read_text(encoding='utf-8')
    if sorted(MARKER.findall(template)) != ['ARCHIVE_DATA', 'REPORT_TITLE', 'UNMEASURED_METRICS']:
        raise ValueError('The template must contain one marker for each report field')

    updates = {}
    for name, (title, unmeasured) in REPORTS.items():
        path = root / 'docs' / name
        before = path.read_text(encoding='utf-8')
        values = {
            'REPORT_TITLE': title,
            'UNMEASURED_METRICS': unmeasured,
            'ARCHIVE_DATA': archive_data(before, name),
        }
        after = MARKER.sub(lambda marker: values[marker[1]], template)
        if after != before:
            updates[path] = before, after
    return updates


def replace_page(path, before, after):
    temp = None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as staging:
            temp = Path(staging.name)
            staging.write(after)
        temp.chmod(stat.S_IMODE(path.stat().st_mode))
        if path.read_text(encoding='utf-8') != before:
            raise ValueError(f'{path.name} changed during rendering')
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='report stale files without writing')
    args = parser.parse_args()
    try:
        updates = report_updates(ROOT)
        if args.check and updates:
            print('Outdated reports: ' + ', '.join(path.name for path in updates))
            return 1
        for path, (before, after) in updates.items():
            replace_page(path, before, after)
            print(f'Rendered {path.relative_to(ROOT)}')
        if not updates:
            print('Evaluation reports match the template.')
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
