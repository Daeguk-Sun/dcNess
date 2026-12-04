"""Synthetic prototype contracts; no external project content."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/design/verify-prototype.mjs'


class PrototypeValidatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.design = self.root / 'docs/design-variants'
        (self.design / 'screens').mkdir(parents=True)
        flow = self.root / 'docs/epics/sample/ux-flow.md'
        flow.parent.mkdir(parents=True)
        flow.write_text('## 화면 흐름\n```mermaid\nstateDiagram-v2\n[*] --> A\nA --> B : 열기\nB --> C : 다음\n```\n')
        self.sources = {}
        for name in ['A', 'B', 'C']:
            html = f'<section data-variant="ready" data-device-frame><button data-node-id="{name}.open">열기</button></section><section data-variant="empty"><button data-node-id="{name}.retry">재시도</button></section>'
            (self.design / 'screens' / f'{name}.html').write_text(html)
            self.sources[f'screens/{name}.html'] = hashlib.sha256(html.encode()).hexdigest()
        self.map = {'start': 'A#ready', 'links': [{'from': 'A#ready', 'node': 'A.open', 'to': 'B#ready'}], 'sources': self.sources}
        self.extra = ''

    def run_check(self):
        (self.design / 'prototype.html').write_text('<iframe src="screens/A.html#only=ready&device=1"></iframe>' + self.extra + '<script type="application/json" id="proto-map">' + json.dumps(self.map) + '</script>')
        return subprocess.run(['node', str(SCRIPT), '--project-root', str(self.root)], capture_output=True, text=True, check=False)

    def test_reports_missing_transitions_and_unreachable_deterministically(self):
        first = self.run_check()
        self.assertEqual(first.returncode, 0, first.stderr)
        report = json.loads(first.stdout)
        self.assertEqual(report['unconnected'], ['B → C'])
        self.assertEqual(report['unreachable'], ['C'])
        self.assertEqual(first.stdout, self.run_check().stdout)

    def test_invalid_node_variant_start_copy_and_visible_internal_text_fail(self):
        for kind in ['node', 'variant', 'start', 'copy', 'text', 'entity', 'input', 'iframe']:
            with self.subTest(kind=kind):
                original = json.loads(json.dumps(self.map))
                self.extra = ''
                if kind == 'node':
                    self.map['links'][0]['node'] = 'A.retry'
                elif kind == 'variant':
                    self.map['links'][0]['to'] = 'B#missing'
                elif kind == 'start':
                    self.map['start'] = 'missing'
                elif kind == 'copy':
                    self.extra = '<button data-node-id="A.open">열기</button>'
                elif kind == 'text':
                    self.extra = '<p>OS_call</p>'
                elif kind == 'entity':
                    self.extra = '<p>&#65;</p>'
                elif kind == 'input':
                    self.extra = '<input value=OS_call>'
                else:
                    self.extra = '<iframe src="screens/B.html#only=ready"></iframe>'
                result = self.run_check()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertTrue(json.loads(result.stdout)['errors'])
                self.map = original

    def test_extended_links_drawn_choices_sequences_autos_and_reset(self):
        self.extra = '<section data-proto-drawn="@phone"><button data-node-id="answer">받기</button></section>'
        self.map.update({'names': {'@phone': '전화'}, 'resetOn': ['C#ready'], 'autos': [{'from': 'B#ready', 'to': 'C#ready', 'after': 100}], 'situations': [{'label': '전화 받기', 'to': '@phone'}]})
        self.map['links'] += [{'from': 'B#ready', 'node': 'B.*', 'to': '@phone>C#ready', 'replace': True, 'choices': [{'label': '돌아가기', 'to': 'back'}, {'label': '취소', 'to': 'undo'}, {'label': '복귀', 'to': 'return'}]}, {'from': '@phone', 'node': 'answer', 'to': 'C#ready'}]
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['drawn'], ['@phone'])
        self.assertEqual(json.loads(result.stdout)['unreachable'], [])

    def test_demo_array_choices_and_parameterized_drawn_sequence(self):
        self.extra = '<section data-proto-drawn="@notice"></section>'
        self.map['links'][0].update({
            'to': ['@notice:message>B#ready', 'back'],
            'choices': ['알림 열기', '돌아가기'],
        })
        self.map['situations'] = [{'name': '새 알림', 'to': '@notice:message'}]
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['unreachable'], ['C'])
        self.assertEqual(json.loads(result.stdout)['unconnected'], ['B → C'])

    def test_variant_reachability_does_not_join_unvisited_variant(self):
        self.map['links'].append({'from': 'B#empty', 'node': 'B.retry', 'to': 'C#ready'})
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['unreachable'], ['C'])
        self.map['links'][-1].update({'from': 'B', 'node': 'B.*'})
        self.assertEqual(json.loads(self.run_check().stdout)['unreachable'], [])

    def test_unknown_drawn_destination_and_invalid_choices_fail(self):
        self.map['links'][0]['to'] = '@missing>B#ready'
        self.assertIn('직접 그린 대상 없음', self.run_check().stderr)
        self.map['links'][0].update({'to': ['B#ready'], 'choices': ['첫째', '둘째']})
        self.assertIn('같은 길이', self.run_check().stderr)

    def test_situations_cover_all_states_independent_of_declaration_order(self):
        self.extra = '<div data-proto-drawn="@notice"></div><div data-proto-drawn="@phone"></div>'
        flow = self.root / 'docs/epics/sample/ux-flow.md'
        flow.write_text('## 화면 흐름\n```mermaid\nstateDiagram-v2\n'
                        'A --> B\nB --> OS_notice\nC --> OS_notice\n'
                        'OS_phone --> OS_notice\nOS_notice --> OS_phone\n```\n')
        situations = [{'label': '알림', 'to': '@notice'},
                      {'label': '전화', 'to': '@phone:incoming>C#ready'}]
        for order in [situations, list(reversed(situations))]:
            with self.subTest(order=order):
                self.map['situations'] = order
                result = self.run_check()
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report['unconnected'], [])
                self.assertEqual(report['unreachable'], [])
                self.assertEqual(result.stdout, self.run_check().stdout)

    def test_special_only_sources_still_receive_situations(self):
        self.extra = '<div data-proto-drawn="@notice"></div>'
        flow = self.root / 'docs/epics/sample/ux-flow.md'
        flow.write_text('## 화면 흐름\n```mermaid\nstateDiagram-v2\nC --> OS_notice\n```\n')
        for special in ['back', 'undo', 'return']:
            with self.subTest(special=special):
                self.map['links'] = [{'from': 'C', 'node': 'C.*', 'to': special}]
                self.map['resetOn'] = ['C']
                self.map['situations'] = [{'label': '알림', 'to': '@notice'}]
                result = self.run_check()
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report['unconnected'], [])
                self.assertEqual(report['unreachable'], ['B', 'C'])

    def test_changed_mockup_requires_rewrite(self):
        with (self.design / 'screens/A.html').open('a') as output:
            output.write('<!-- changed -->')
        result = self.run_check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('재작성', result.stderr)

    def test_descriptive_drawn_parameterized_routes_and_os_aliases(self):
        self.extra = '<div data-proto-drawn="휴대폰 연출"></div><iframe id="dynamic"></iframe>'
        self.map.pop('sources')
        self.map['links'] = [
            {'from': 'A#ready', 'node': 'A.*',
             'to': ['@call:sample|000', '@perm:role,logs>@sys:settings>B#ready',
                    '@toast:안내'], 'choices': ['전화', '허용', '안내']},
            {'from': 'B', 'node': 'B.*', 'choices': [{'label': '열기', 'to': 'C#ready'}]},
        ]
        flow = self.root / 'docs/epics/sample/ux-flow.md'
        flow.write_text('## 화면 흐름\n```mermaid\nstateDiagram-v2\n'
                        'A --> OS_call : 전화\nA --> OS_perm : 허용\n'
                        'A --> B : 다음\nB --> C : 열기\nC --> A : 미연결\n```\n')
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['unconnected'], ['C → A'])
        self.assertEqual(report['unreachable'], [])
        self.assertIn('휴대폰 연출', report['drawn'])
        self.assertTrue(any('해시 미기록' in item for item in report['warnings']))
        self.assertTrue(any('dynamic' in item for item in report['warnings']))

    def test_missing_hash_is_not_a_changed_hash(self):
        del self.map['sources']['screens/A.html']
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['warnings'])

    def test_parameterized_interludes_do_not_join_unrelated_sequences(self):
        self.extra = '<div data-proto-drawn="@perm"></div>'
        self.map['links'] = [
            {'from': 'A#ready', 'node': 'A.open', 'to': '@perm:one>B#ready'},
            {'from': 'B#empty', 'node': 'B.retry', 'to': '@perm:two>C#ready'},
        ]
        report = json.loads(self.run_check().stdout)
        self.assertEqual(report['unreachable'], ['C'])

    def test_drawn_defaults_apply_to_parameterized_states(self):
        self.extra = '<section data-proto-drawn="@phone"><button data-node-id="answer">받기</button></section>'
        for kind in ['link', 'choices', 'auto']:
            with self.subTest(kind=kind):
                self.map['links'] = [{'from': 'A#ready', 'node': 'A.open', 'to': '@phone:incoming'}]
                self.map['autos'] = []
                route = {'from': '@phone', 'to': 'B#ready'}
                if kind == 'auto':
                    self.map['autos'] = [dict(route, after=100)]
                elif kind == 'choices':
                    self.map['links'].append({'from': '@phone', 'node': 'answer',
                                              'choices': [{'label': '받기', 'to': 'B#ready'}]})
                else:
                    self.map['links'].append(dict(route, node='answer'))
                result = self.run_check()
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report['unreachable'], ['C'])
                self.assertEqual(report['unconnected'], ['B → C'])
                self.assertEqual(result.stdout, self.run_check().stdout)

    def test_parameterized_from_uses_drawn_identity_but_keeps_argument_scope(self):
        self.extra = '<section data-proto-drawn="@phone"><button data-node-id="answer">받기</button></section>'
        self.map.update({'names': {'@phone:incoming': '수신 전화'},
                         'resetOn': ['@phone:incoming']})
        self.map['links'] = [
            {'from': 'A#ready', 'node': 'A.open', 'to': '@phone:incoming'},
            {'from': '@phone:incoming', 'node': 'answer', 'to': 'B#ready'},
            {'from': '@phone:outgoing', 'node': 'answer',
             'choices': [{'label': '발신', 'to': 'C#ready'}]},
        ]
        self.map['autos'] = [{'from': '@phone:outgoing', 'after': 1, 'to': 'C#ready'}]
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['unreachable'], ['C'])
        self.assertEqual(report['unconnected'], ['B → C'])
        self.map['links'][1]['node'] = 'missing'
        self.assertIn('node-id 없음', self.run_check().stderr)
        self.map['names'] = {'@missing:incoming': '없는 전화'}
        self.assertIn('직접 그린 대상 없음', self.run_check().stderr)

    def test_bare_drawn_sequence_is_not_a_default_route(self):
        self.extra = '<div data-proto-drawn="@phone"></div>'
        self.map['links'] = [
            {'from': 'A#ready', 'node': 'A.open', 'to': '@phone:incoming>B#ready'},
            {'from': 'B#empty', 'node': 'B.retry', 'to': '@phone>C#ready'},
        ]
        report = json.loads(self.run_check().stdout)
        self.assertEqual(report['unreachable'], ['C'])
        self.assertEqual(report['unconnected'], [])

    def test_iframe_error_has_element_context(self):
        self.extra = '<iframe id="bad" srcdoc="copied"></iframe>'
        result = self.run_check()
        self.assertIn('bad', result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_engine_reports_clicked_node_ids_inner_to_outer(self):
        engine = ROOT / 'templates/design-variants/_lib/only-variant.js'
        program = r"""import vm from 'node:vm';
import fs from 'node:fs';
import assert from 'node:assert/strict';
const handlers = {};
const messages = [];
const document = {readyState:'loading', addEventListener:(name, fn)=>handlers[name]=fn};
const window = {parent:{postMessage: message=>messages.push(message)}, addEventListener:()=>{}};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), {document, window});
const node = (id, parentElement) => ({getAttribute:()=>id, parentElement});
let prevented = 0;
handlers.click({target:node('icon', node('open', node('frame', null))), preventDefault:()=>prevented++});
assert.equal(JSON.stringify(messages), JSON.stringify([{type:'dcness-click', nodes:['icon','open','frame']}]));
assert.equal(prevented, 1);
handlers.click({target:node(null, null), preventDefault:()=>prevented++});
assert.equal(messages.length, 1);
window.parent = window;
handlers.click({target:node('open', null), preventDefault:()=>prevented++});
assert.equal(messages.length, 1);
"""
        result = subprocess.run(['node', '--input-type=module', '-e', program, str(engine)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_console_error_fixture(self):
        program = '''import { inspectPage } from %s;
const handlers = {};
const page = {on: (key, fn) => handlers[key] = fn,
 goto: async () => { handlers.console({type:()=> 'error', text:()=> 'fixture console error'}); handlers.pageerror(new Error('fixture throw')); },
 waitForTimeout: async () => {}, evaluate: async () => ''};
const errors = await inspectPage(page, 'http://fixture', []);
if (!errors.some(x=>x.includes('fixture console error')) || !errors.some(x=>x.includes('fixture throw'))) process.exit(1);
''' % json.dumps(SCRIPT.as_uri())
        result = subprocess.run(['node', '--input-type=module', '-e', program], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)



    def test_flow_inventory_aliases_survive_presentation_parser_removal(self):
        flow = self.root / 'docs/epics/sample/ux-flow.md'
        flow.write_text('| ID | 이름 | 설명 | 목업 |\n| S1 | 시작 | 설명 | screens/A.html |\n'
                        '| S2 | 다음 | 설명 | screens/B.html |\n'
                        '## 다른 제목\n```mermaid\nstateDiagram-v2\n'
                        'state "시작 (S1)" as First\nstate "다음 (S2)" as Next\n'
                        'First --> Next : 이동\n```\n'
                        '```json dcness-journey-contract\n{"journeyHeadingPattern":"["}\n```')
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['unconnected'], [])

if __name__ == '__main__':
    unittest.main()
