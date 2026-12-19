#!/usr/bin/env python3
"""Domain-pack loader, validator, and idempotent workspace applier (Python 3.9+ stdlib)."""

import json
from pathlib import Path
import re
import sys

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from wfh_core import atomic_write_json, atomic_write_text  # noqa: E402

PACKS_DIR = Path(__file__).resolve().parent.parent / 'packs'
PACK_NAME_RE = re.compile(r'^[a-z][a-z0-9-]+$')
REQUIRED_KEYS = (
    'schema_version',
    'name',
    'title',
    'title_en',
    'domain',
    'version',
    'summary',
    'keywords',
    'required_reporting_fields',
    'reviewer2_traps',
    'files',
)
REQUIRED_FILES = ('checklist.md', 'brief_extension.md', 'terms_seed.md')


def _read_pack_json(pack_dir):
    manifest_path = Path(pack_dir) / 'pack.json'
    if not manifest_path.is_file():
        raise ValueError(f'缺少 pack.json：{pack_dir}')
    data = json.loads(manifest_path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'pack.json 须为对象：{pack_dir}')
    return data


def validate_pack(pack_dir):
    """Validate a domain pack directory; return list of error strings ([] means valid)."""
    pdir = Path(pack_dir).resolve()
    errors = []
    if not pdir.is_dir():
        return [f'学科包目录不存在：{pack_dir}']
    try:
        meta = _read_pack_json(pdir)
    except (OSError, ValueError) as exc:
        return [str(exc)]

    for key in REQUIRED_KEYS:
        if key not in meta:
            errors.append(f'pack.json 缺少字段：{key}')

    name = meta.get('name')
    if not isinstance(name, str) or not PACK_NAME_RE.fullmatch(name):
        errors.append(f'pack.json name 无效：{name}')
    elif name != pdir.name:
        errors.append(f'pack.json name「{name}」与目录名「{pdir.name}」不一致')

    for list_key in ('keywords', 'required_reporting_fields', 'reviewer2_traps'):
        val = meta.get(list_key)
        if not isinstance(val, list) or not val or not all(isinstance(x, str) and x.strip() for x in val):
            errors.append(f'pack.json {list_key} 须为非空字符串数组')
    if isinstance(meta.get('reviewer2_traps'), list) and len(meta['reviewer2_traps']) < 6:
        errors.append(f'reviewer2_traps 至少需要 6 条：{pdir.name}')

    files_map = meta.get('files')
    if not isinstance(files_map, dict):
        errors.append('pack.json files 须为对象')
    else:
        for req in REQUIRED_FILES:
            raw_rel = files_map.get(req)
            if not isinstance(raw_rel, str) or not raw_rel.strip():
                errors.append(f'pack.json files 缺少：{req}')
                continue
            rel_path = Path(raw_rel)
            if rel_path.is_absolute() or '..' in rel_path.parts:
                errors.append(f'学科包文件路径非法：{raw_rel}')
                continue
            target = (pdir / rel_path).resolve()
            if not target.is_relative_to(pdir):
                errors.append(f'学科包文件越界（符号链接逃逸）：{raw_rel}')
                continue
            if not target.is_file() or target.stat().st_size == 0:
                errors.append(f'学科包文件缺失或为空：{raw_rel}')
    return errors


def list_packs(packs_dir=None):
    """List valid domain packs under wfh-research/packs/ sorted by name."""
    base = Path(packs_dir or PACKS_DIR).resolve()
    if not base.is_dir():
        return []
    items = []
    for child in sorted(base.iterdir()):
        if not child.is_dir() or child.name.startswith('.'):
            continue
        if not (child / 'pack.json').is_file():
            continue
        meta = _read_pack_json(child)
        items.append({
            'name': meta.get('name', child.name),
            'title': meta.get('title', ''),
            'title_en': meta.get('title_en', ''),
            'domain': meta.get('domain', ''),
            'version': meta.get('version', ''),
            'summary': meta.get('summary', ''),
            'trap_count': len(meta.get('reviewer2_traps') or []),
        })
    items.sort(key=lambda x: str(x['name']))
    return items


def load_pack(name, packs_dir=None):
    """Load full metadata and markdown contents for one named domain pack."""
    if not isinstance(name, str) or not PACK_NAME_RE.fullmatch(name):
        raise ValueError(f'学科包名称无效：{name}')
    base = Path(packs_dir or PACKS_DIR).resolve()
    pdir = (base / name).resolve()
    if not pdir.is_relative_to(base) or not pdir.is_dir():
        raise ValueError(f'找不到学科包：{name}')
    errors = validate_pack(pdir)
    if errors:
        raise ValueError(f'学科包校验未通过（{name}）：' + '；'.join(errors))
    meta = _read_pack_json(pdir)
    files_map = meta['files']
    return {
        **meta,
        'path': str(pdir),
        'checklist': (pdir / files_map['checklist.md']).read_text(encoding='utf-8'),
        'brief_extension': (pdir / files_map['brief_extension.md']).read_text(encoding='utf-8'),
        'terms_seed': (pdir / files_map['terms_seed.md']).read_text(encoding='utf-8'),
    }


def apply_pack(root, name, *, include_brief=True, include_terms=True, packs_dir=None):
    """Idempotently activate a domain pack in a workspace config, BRIEF.md, and TERMS.md."""
    ws = Path(root).resolve()
    pack = load_pack(name, packs_dir=packs_dir)
    marker = f'<!-- wfh-pack:{pack["name"]} -->'

    cfg_path = ws / '.wfh/config.json'
    config = {}
    if cfg_path.is_file():
        loaded = json.loads(cfg_path.read_text(encoding='utf-8'))
        if isinstance(loaded, dict):
            config = loaded
    packs_list = sorted(set(list(config.get('packs') or []) + [pack['name']]))
    added_to_config = pack['name'] not in (config.get('packs') or [])
    config['packs'] = packs_list
    atomic_write_json(cfg_path, config)

    brief_updated = False
    brief_note = None
    if include_brief:
        brief_path = ws / 'BRIEF.md'
        if not brief_path.is_file():
            brief_note = 'BRIEF.md 不存在，已跳过追加'
        else:
            current = brief_path.read_text(encoding='utf-8-sig')
            if marker not in current:
                block = f'\n\n{marker}\n{pack["brief_extension"].strip()}\n'
                atomic_write_text(brief_path, current.rstrip() + block)
                brief_updated = True

    terms_updated = False
    if include_terms:
        terms_path = ws / 'TERMS.md'
        if terms_path.is_file():
            current = terms_path.read_text(encoding='utf-8-sig')
            if marker not in current:
                block = f'\n\n{marker}\n{pack["terms_seed"].strip()}\n'
                atomic_write_text(terms_path, current.rstrip() + block)
                terms_updated = True
        else:
            content = f'# 术语表（TERMS）\n\n{marker}\n{pack["terms_seed"].strip()}\n'
            atomic_write_text(terms_path, content)
            terms_updated = True

    return {
        'pack': pack['name'],
        'added_to_config': added_to_config,
        'brief_updated': brief_updated,
        'brief_note': brief_note,
        'terms_updated': terms_updated,
        'packs': packs_list,
    }
