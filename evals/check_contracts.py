#!/usr/bin/env python3
"""Offline checks of published wfh documents, hooks, agents, and kernel invariants."""
import argparse
import ast
import json
from pathlib import Path
import re
import runpy
import unittest
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED_SKILLS = frozenset({'wfh', 'wfh-design', 'wfh-experiment', 'wfh-plan', 'wfh-research', 'wfh-writing'})
REMOVED_REFS = (
    'wfh-research/references/ars_internal_chain.md',
    'wfh-research/references/decision_boundary_cases.md',
    'wfh-research/references/flow_details.md',
    'wfh-research/references/grilling_failures.md',
    'wfh-research/references/spec_examples.md',
    'wfh-research/references/tickets_examples.md',
    'wfh-research/references/tickets_types.md',
)


def gfm_slug(heading):
    text = heading.strip().lower()
    text = re.sub(r'[`*_~]', '', text)
    text = re.sub(r'[^\w\s-]', '', text)
    return re.sub(r'\s+', '-', text)


def heading_slugs(path):
    content = path.read_text(encoding='utf-8')
    prose = re.sub(r'^```[^\n]*\n.*?^```[^\n]*$', '', content, flags=re.M | re.S)
    seen = {}
    slugs = set()
    for match in re.finditer(r'^#{1,6}[ \t]+(.+?)[ \t]*#*$', prose, re.M):
        slug = gfm_slug(match[1])
        if slug in seen:
            seen[slug] += 1
            slugs.add(f'{slug}-{seen[slug]}')
        else:
            seen[slug] = 0
            slugs.add(slug)
    return slugs


def parse_simple_frontmatter(text):
    match = re.match(r'\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)', text, re.S)
    return match[1] if match else ''


class ContractChecks(unittest.TestCase):
    def text(self, relative):
        return (ROOT / relative).read_text(encoding='utf-8')

    def ref(self, name):
        return self.text('wfh-research/references/' + name + '.md')

    def size(self, relative):
        return (ROOT / relative).stat().st_size

    def test_manifest_inventory_and_version(self):
        plugin = json.loads(self.text('.claude-plugin/plugin.json'))
        market = json.loads(self.text('.claude-plugin/marketplace.json'))
        entries = [p for p in market['plugins'] if p['name'] == plugin['name']]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['skills'], plugin['skills'])
        self.assertEqual(entries[0]['version'], plugin['version'])
        self.assertEqual(set(plugin['skills']), {
            './' + p.parent.name for p in ROOT.glob('wfh*/SKILL.md')})
        self.assertEqual(set(plugin['skills']), {
            './wfh', './wfh-design', './wfh-experiment', './wfh-plan', './wfh-research', './wfh-writing',
        })
        self.assertNotIn('hooks', plugin)

    def test_invocation_boundaries(self):
        for path in ROOT.glob('wfh*/SKILL.md'):
            text = path.read_text(encoding='utf-8')
            header = parse_simple_frontmatter(text)
            self.assertTrue(header, str(path))
            self.assertRegex(header, rf'(?m)^name: {re.escape(path.parent.name)}$')
            disabled = bool(re.search(r'^disable-model-invocation: true$', header, re.M))
            self.assertEqual(disabled, path.parent.name != 'wfh', str(path))
            if path.parent.name == 'wfh-research':
                self.assertRegex(header, r'(?m)^user-invocable: false$')
            else:
                self.assertNotRegex(header, r'(?m)^user-invocable: false$')

    def test_live_relative_links_and_fences(self):
        runtime_paths = list(ROOT.glob('wfh*/SKILL.md'))
        runtime_paths += list((ROOT / 'wfh-research/references').glob('*.md'))
        anchor_paths = runtime_paths + [
            ROOT / name for name in (
                'README.md', 'MIGRATION.md', 'GLOSSARY.md', 'docs/ARS-INTEGRATION.md',
                'AGENTS.md', 'CLAUDE.md',
            )
        ]
        all_paths = sorted(set(anchor_paths) | set((ROOT / 'docs').glob('*.md')))
        runtime_set = {p.resolve() for p in runtime_paths}
        anchor_set = {p.resolve() for p in anchor_paths}
        skill_roots = [(ROOT / name).resolve() for name in PUBLISHED_SKILLS]
        slug_cache = {}
        for path in all_paths:
            text = path.read_text(encoding='utf-8')
            self.assertEqual(len(re.findall(r'^```', text, re.M)) % 2, 0, str(path))
            prose = re.sub(r'^```[^\n]*\n.*?^```[^\n]*$', '', text, flags=re.M | re.S)
            for raw_target in re.findall(r'\[[^\]\n]+\]\(([^)\n]+)\)', prose):
                clean = unquote(raw_target.strip().strip('<>'))
                if not clean or re.match(r'^[a-zA-Z][\w+.-]*:', clean):
                    continue
                target_part, sep, fragment = clean.partition('#')
                dest = (path.parent / target_part).resolve() if target_part else path.resolve()
                self.assertTrue(dest.is_file(), f'{path.relative_to(ROOT)} -> {raw_target}')
                if path.resolve() in runtime_set:
                    self.assertTrue(
                        any(dest.is_relative_to(root) for root in skill_roots),
                        f'runtime link leaves published skills: {path.relative_to(ROOT)} -> {raw_target}',
                    )
                if sep and fragment and path.resolve() in anchor_set:
                    slugs = slug_cache.setdefault(dest, heading_slugs(dest))
                    self.assertIn(
                        fragment.lower(), slugs,
                        f'missing anchor: {path.relative_to(ROOT)} -> {raw_target}',
                    )

    def test_eval_archives_share_standalone_viewer(self):
        renderer = runpy.run_path(str(Path(__file__).with_name('render_eval_reports.py')))
        template = self.text(renderer['TEMPLATE'])
        self.assertNotRegex(template, r'<script[^>]+\bsrc=|<link[^>]+\brel="stylesheet"')
        stale = renderer['report_updates'](ROOT)
        self.assertFalse(stale, 'Outdated reports: ' + ', '.join(path.name for path in stale))

    def test_failure_translation_codes_are_used(self):
        table = self.ref('failure_translation')
        codes = sorted(set(re.findall(r'\b[A-Z]{2,}(?:_[A-Z0-9]{2,})+\b', table)))
        self.assertTrue(codes)
        corpus_paths = [
            *ROOT.glob('wfh*/SKILL.md'),
            *(p for p in (ROOT / 'wfh-research/references').glob('*.md') if p.name != 'failure_translation.md'),
            *(ROOT / 'wfh-research/scripts').glob('*.py'),
        ]
        corpus = '\n'.join(p.read_text(encoding='utf-8') for p in corpus_paths)
        unused = [code for code in codes if code not in corpus]
        self.assertEqual(unused, [], f'unused failure codes: {unused}')
        self.assertIn('reopen_required', table)
        self.assertIn('reopen_required', corpus)

    def test_python_files_specify_utf8_encoding(self):
        missing = []
        scripts = sorted([
            *(ROOT / 'wfh-research/scripts').glob('*.py'),
            *(ROOT / 'evals').glob('*.py'),
        ])
        self.assertTrue(scripts)
        for path in scripts:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                kws = {kw.arg for kw in node.keywords}
                if isinstance(node.func, ast.Attribute) and node.func.attr in ('read_text', 'write_text'):
                    if 'encoding' not in kws:
                        missing.append(f'{path.relative_to(ROOT)}:{node.lineno} ({node.func.attr})')
                elif isinstance(node.func, ast.Name) and node.func.id == 'open':
                    mode = None
                    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                        mode = node.args[1].value
                    for kw in node.keywords:
                        if kw.arg == 'mode' and isinstance(kw.value, ast.Constant):
                            mode = kw.value.value
                    if (mode is None or 'b' not in str(mode)) and 'encoding' not in kws:
                        missing.append(f'{path.relative_to(ROOT)}:{node.lineno} (open)')
        self.assertEqual(missing, [], f'missing encoding parameter: {missing}')

    def test_runtime_package_excludes_dev_files(self):
        for forbidden in (
            'wfh-research/evals',
            'wfh-research/SPEC.md',
            'wfh-research/scripts/verify_index.py',
            'evals/build_overview_template.mjs',
            *REMOVED_REFS,
        ):
            self.assertFalse((ROOT / forbidden).exists(), f'should not exist: {forbidden}')

    def test_install_commands_match_readme(self):
        ui = self.ref('user_output_protocol')
        self.assertIn('https://github.com/Imbad0202/academic-research-skills.git', ui)
        self.assertIn('academic-research-skills@academic-research-skills', ui)

    def test_authored_protocols_stay_within_size_budget(self):
        authored = [
            p for p in (ROOT / 'wfh-research/references').glob('*.md')
            if p.name != 'skills_index.md'
        ]
        total = sum(p.stat().st_size for p in authored)
        self.assertLessEqual(total, 25600, f'authored protocols too large: {total} B')
        for skill_md in sorted(ROOT.glob('wfh*/SKILL.md')):
            self.assertLessEqual(skill_md.stat().st_size, 2600, f'{skill_md} too large')

    def test_typical_cold_start_stays_under_budget(self):
        status_bytes = self.size('wfh/SKILL.md') + self.size('wfh-research/references/user_output_protocol.md')
        self.assertLessEqual(status_bytes, 4500, f'status cold-start too large: {status_bytes} B')

        grill_bytes = sum(self.size(p) for p in (
            'wfh/SKILL.md',
            'wfh-design/SKILL.md',
            'wfh-research/references/grilling_protocol.md',
            'wfh-research/references/grilling_tree.md',
            'wfh-research/references/decision_classes.md',
        ))
        self.assertLessEqual(grill_bytes, 11000, f'grill cold-start too large: {grill_bytes} B')

        ars_bytes = sum(self.size(p) for p in (
            'wfh/SKILL.md',
            'wfh-research/references/execution_protocol.md',
            'wfh-research/references/ars_intent_map.md',
            'wfh-research/references/ars_handoff_protocol.md',
            'wfh-research/references/routing_protocol.md',
        ))
        self.assertLessEqual(ars_bytes, 11000, f'execute-ars cold-start too large: {ars_bytes} B')

    def test_hooks_and_agents_conform_to_plugin_rules(self):
        hooks_data = json.loads(self.text('hooks/hooks.json'))
        hooks_map = hooks_data.get('hooks', {})
        for event in ('PreToolUse', 'PostToolUse', 'SubagentStop'):
            self.assertIn(event, hooks_map)
            groups = hooks_map[event]
            self.assertTrue(groups)
            for group in groups:
                for handler in group.get('hooks', []):
                    cmd = handler.get('command', '')
                    match = re.search(r'"\$\{CLAUDE_PLUGIN_ROOT\}/([^"]+)"', cmd)
                    self.assertIsNotNone(match, f'command must quote CLAUDE_PLUGIN_ROOT: {cmd}')
                    self.assertTrue((ROOT / match[1]).is_file(), f'missing hook script: {match[1]}')

        verifier_fm = parse_simple_frontmatter(self.text('agents/wfh-verifier.md'))
        reviewer2_fm = parse_simple_frontmatter(self.text('agents/wfh-reviewer2.md'))
        executor_fm = parse_simple_frontmatter(self.text('agents/wfh-executor.md'))
        for name, fm in (
            ('wfh-verifier', verifier_fm),
            ('wfh-reviewer2', reviewer2_fm),
            ('wfh-executor', executor_fm),
        ):
            self.assertTrue(fm, name)
            for forbidden in ('hooks:', 'mcpServers:', 'permissionMode:'):
                self.assertNotIn(forbidden, fm, f'{name} must not set {forbidden}')
        for ro_name, ro_fm in (('wfh-verifier', verifier_fm), ('wfh-reviewer2', reviewer2_fm)):
            for tool in ('Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Bash'):
                self.assertRegex(ro_fm, rf'(?m)^\s*-\s*{tool}\s*$', f'{ro_name} must disallow {tool}')
        self.assertNotIn('isolation:', executor_fm, 'wfh-executor must not require git worktree isolation')

    def test_no_git_dependency_in_research_runtime(self):
        tools_src = self.text('wfh-research/scripts/wfh_tools.py')
        self.assertNotIn('_capture_git_state', tools_src)
        self.assertNotIn("'rev-parse'", tools_src)
        for path in (*ROOT.glob('wfh*/SKILL.md'), ROOT / 'README.md', ROOT / 'agents/wfh-executor.md'):
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('worktree', text.lower(), f'unexpected git worktree mention in {path.relative_to(ROOT)}')

    def test_packs_valid_and_bundled(self):
        packs_mod = runpy.run_path(str(ROOT / 'wfh-research/scripts/wfh_packs.py'))
        for name in ('materials-electrochem', 'empirical-stats'):
            pack_dir = ROOT / 'wfh-research/packs' / name
            self.assertTrue(pack_dir.is_dir(), str(pack_dir))
            errs = packs_mod['validate_pack'](pack_dir)
            self.assertEqual(errs, [], f'pack {name} invalid: {errs}')

    def test_dual_license_and_manifests(self):
        for fname in ('LICENSE', 'LICENSE-MIT', 'LICENSE-DOCS'):
            self.assertTrue((ROOT / fname).is_file(), f'missing {fname}')
        plugin = json.loads(self.text('.claude-plugin/plugin.json'))
        market = json.loads(self.text('.claude-plugin/marketplace.json'))
        self.assertEqual(plugin['license'], 'MIT AND CC-BY-4.0')
        entries = [p for p in market['plugins'] if p['name'] == plugin['name']]
        self.assertEqual(entries[0]['license'], 'MIT AND CC-BY-4.0')

    def test_workbench_is_offline_and_xss_safe(self):
        wb_src = self.text('wfh-research/scripts/wfh_workbench.py')
        self.assertNotRegex(wb_src, r'<script[^>]+\bsrc=|<link[^>]+\brel="stylesheet"')
        self.assertNotIn('innerHTML', wb_src)

    def test_p4_trigger_and_benchmark_datasets(self):
        trig = json.loads(self.text('evals/triggers.json'))
        samples = trig['samples']
        self.assertGreaterEqual(len(samples), 30)
        self.assertTrue({'zh', 'en'}.issubset({s['lang'] for s in samples}))
        self.assertTrue({True, False}.issubset({s['expected_trigger'] for s in samples}))

        bench = json.loads(self.text('evals/benchmark_tasks.json'))
        self.assertEqual(len(bench['cases']), 3)
        for case in bench['cases']:
            prompt_cf = case['prompt'].casefold()
            for assertion in case['sealed_assertions']:
                self.assertNotIn(assertion.casefold(), prompt_cf, f'leak in {case["id"]}')

    def test_no_legacy_placeholder_paths(self):
        targets = [*ROOT.glob('wfh*/SKILL.md'), *(ROOT / 'wfh-research/references').glob('*.md')]
        for path in targets:
            if path.name == 'skills_index.md':
                continue
            content = path.read_text(encoding='utf-8')
            for banned in ('实际技能目录', '共享包绝对路径', '工具绝对路径', 'start_session'):
                self.assertNotIn(banned, content, f'{path.relative_to(ROOT)} contains {banned}')

    def test_epistemology_and_boundaries_preserved(self):
        decision = self.ref('decision_classes')
        self.assertIn('AI 建议', decision)
        self.assertIn('作者已确认', decision)
        self.assertIn('证据已支持', decision)
        self.assertIn('作者接受建议不等于证据成立', decision)
        tree = self.ref('grilling_tree')
        self.assertIn('区分解释', tree)
        self.assertIn('共享样品、数据或模型校准来源', tree)
        self.assertNotIn('派 subagent', tree)
        handoff = self.ref('ars_handoff_protocol')
        self.assertIn('唯一来源', handoff)
        self.assertIn('[SOCRATIC-NON-GENERATION-EXIT: explicit_user_request]', handoff)
        self.assertIn('[SOCRATIC-NON-GENERATION-EXIT: explicit_user_request]', self.ref('grilling_protocol'))
        state = self.ref('state_protocol')
        self.assertIn('交付完成与主张支持分开', state)
        self.assertIn('wfhctl', state)
        execution = self.ref('execution_protocol')
        self.assertIn('wfh-verifier', execution)
        self.assertIn('wfh-executor', execution)
        for relative in ('wfh-design/SKILL.md', 'wfh-research/references/grilling_protocol.md'):
            targets = re.findall(r'\[[^\]\n]+\]\(([^)\n]+)\)', self.text(relative))
            self.assertFalse(any(t.endswith('wfh-plan/SKILL.md') for t in targets), relative)

    def test_provider_spi_and_draft_skill(self):
        draft_skill = self.text('wfh-writing/SKILL.md')
        self.assertLessEqual(self.size('wfh-writing/SKILL.md'), 2200)
        for token in ('draft-prep', 'draft-check', 'cite-check', '全文蕴含'):
            self.assertIn(token, draft_skill, f'wfh-writing/SKILL.md missing {token}')
        intent_map = self.ref('ars_intent_map')
        tools_src = self.text('wfh-research/scripts/wfh_tools.py')
        cap_block = re.search(r'CAPABILITIES\s*=\s*\((.*?)\)', tools_src, re.S)
        self.assertIsNotNone(cap_block, 'CAPABILITIES tuple missing in wfh_tools.py')
        caps = re.findall(r"'([a-z]+\.[a-z]+)'", cap_block[1])
        self.assertEqual(len(caps), 7, f'expected 7 capabilities, got {caps}')
        for cap in caps:
            self.assertIn(cap, intent_map, f'ars_intent_map.md missing SPI capability {cap}')
        self.assertIn('wfhctl.py resolve', intent_map)

    def test_eval_cases_cover_positive_and_negative_boundaries(self):
        data = json.loads(self.text('evals/evals.json'))
        self.assertEqual(data['evaluation_kind'], 'protocol-dry-run-with-mocked-ARS')
        self.assertEqual(len({case['id'] for case in data['evals']}), len(data['evals']))
        self.assertGreaterEqual(len(data['evals']), 4)
        self.assertTrue({
            'explicit-default-spec-versus-standalone-grill',
            'default-discussion-confirmation-only',
            'standalone-grill-preserves-existing-brief',
            'standalone-preparation-without-workspace',
            'blocked-recovery-and-next-step-purpose',
            'cancelled-step-review-and-scope-completion',
            'negative-result-with-persistent-reopen-stop',
            'single-pending-record-and-start-sync',
            'explicit-drafts-preserve-confirmation-boundaries',
            'mixed-branches-have-unambiguous-question-ids',
            'todo-dag-and-dependency-proof-inputs',
            'conditional-revision-and-optional-terms',
            'unknown-installation-is-not-proven-absence',
            'standalone-close-reconciles-matching-pending',
            'narrowed-authorization-survives-task-handoff',
            'bare-continue-does-not-authorize-sibling-tasks',
            'default-resume-checks-existing-execution-before-launch',
            'short-followup-uses-active-context',
            'consolidated-entry-preserves-legacy-action-boundaries',
            'distinguish-explanations-and-align-mixed-evidence',
        }.issubset({case['name'] for case in data['evals']}))
        isolation = next(case for case in data['evals']
                         if case['name'] == 'one-task-one-fresh-execution-context')
        self.assertIn('本轮明确授权', isolation['prompt'])
        for case in data['evals']:
            self.assertTrue(case['prompt'])
            self.assertGreaterEqual(len(case['assertions']), 3)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    ROOT = args.root.resolve()
    unittest.main(argv=['check_contracts'], verbosity=2)
