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

    def test_report_leaves_flow_comparison_to_author_and_is_deterministic(self):
        first = self.run_check()
        self.assertEqual(first.returncode, 0, first.stderr)
        # Unlinked ux-flow pairs and unreachable screens are reported by the author, not the script.
        self.assertEqual(set(json.loads(first.stdout)), {'errors', 'warnings', 'drawn', 'browser', 'browser_checks'})
        self.assertEqual(first.stdout, self.run_check().stdout)
        legacy = subprocess.run(['node', str(SCRIPT), '--project-root', str(self.root), '--ux-flow', 'docs/epics/missing/ux-flow.md'], capture_output=True, text=True, check=False)
        self.assertEqual((legacy.returncode, legacy.stdout), (first.returncode, first.stdout), legacy.stderr)

    def test_invalid_node_variant_start_identity_copy_and_iframe_fail(self):
        for kind in ['node', 'variant', 'start', 'copy', 'iframe']:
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

    def test_contract_link_reset_same_state_and_back_sequence_need_no_validator_change(self):
        # 이력 비우기·변화 없음·뒤로 뒤 순차 연결의 의미는 LLM 이 작성하는 실행 코드가 소유한다.
        self.extra = '<section data-proto-drawn="@toast"></section>'
        self.map['links'] += [
            {'from': 'B#ready', 'node': 'B.open', 'to': 'A#ready>C#ready', 'reset': True},
            {'from': 'C#ready', 'node': 'C.open', 'to': 'C#ready'},
            {'from': 'C#empty', 'node': 'C.retry', 'to': 'back>@toast:저장됨'},
        ]
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['errors'], [])

    def test_demo_array_choices_and_parameterized_drawn_sequence(self):
        self.extra = '<section data-proto-drawn="@notice"></section>'
        self.map['links'][0].update({
            'to': ['@notice:message>B#ready', 'back'],
            'choices': ['알림 열기', '돌아가기'],
        })
        self.map['situations'] = [{'name': '새 알림', 'to': '@notice:message'}]
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_human_text_and_markup_copy_are_author_checks(self):
        # 화면 ID 와 같은 일반 단어·OS_ 별칭·긴 동일 문구는 작성자가 확인하고 보고한다.
        long_text = '계좌 확인 ' * 30
        self.write_screen('home', f'<section data-variant="ready" data-device-frame><p>home OS_call</p></section><div class="account"><button>{long_text}</button></div>')
        self.extra = f'<p>home</p><p>&#65;</p><input value=OS_call><div class="account"><button>{long_text}</button></div>'
        self.map['names'] = {'A': 'home'}
        self.map['links'][0]['label'] = 'OS_call'
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['warnings'], [])
        self.run_module('''import { inspectPage } from %s;
const page = {on: () => {}, goto: async () => {}, waitForTimeout: async () => {}, evaluate: async () => 'home OS_call'};
const errors = await inspectPage(page, 'http://fixture');
if (errors.length) { console.log(errors); process.exit(1); }
''')

    def test_drawn_destination_result_does_not_depend_on_descriptive_elements(self):
        # @이름 목적지의 표시 요소 확인은 작성자 보고와 브라우저 여정이 맡는다.
        self.map['links'][0]['to'] = '@missing>B#ready'
        self.map['names'] = {'@missing:incoming': '없는 전화'}
        reports = []
        for extra in ['', '<div data-proto-drawn="휴대폰 연출"></div>']:
            self.extra = extra
            result = self.run_check()
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            reports.append((report['errors'], report['warnings']))
        self.assertEqual(reports, [([], []), ([], [])])
        # 정적 iframe 은 실제 파일을 열므로 @ 로 시작해도 화면 실존을 대조한다.
        for src, message in [('screens/@missing.html#only=ready&device=1', '화면 없음 @missing'),
                             ('screens/ A.html#only=ready&device=1', '화면 없음  A'),
                             ('screens/A.html#only=ready%3EB%23ready&device=1', '변형 없음 A#ready>B#ready')]:
            self.extra = f'<iframe src="{src}"></iframe>'
            self.assertIn(message, self.run_check().stderr)

    def test_invalid_choices_fail(self):
        self.map['links'][0].update({'to': ['B#ready'], 'choices': ['첫째', '둘째']})
        self.assertIn('같은 길이', self.run_check().stderr)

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
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertIn('휴대폰 연출', report['drawn'])
        self.assertTrue(any('해시 미기록' in item for item in report['warnings']))
        self.assertTrue(any('dynamic' in item for item in report['warnings']))

    def test_missing_hash_is_not_a_changed_hash(self):
        del self.map['sources']['screens/A.html']
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['warnings'])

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
        self.map['links'][1]['node'] = 'missing'
        self.assertIn('node-id 없음', self.run_check().stderr)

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
const errors = await inspectPage(page, 'http://fixture');
if (!errors.some(x=>x.includes('fixture console error')) || !errors.some(x=>x.includes('fixture throw'))) process.exit(1);
''' % json.dumps(SCRIPT.as_uri())
        result = subprocess.run(['node', '--input-type=module', '-e', program], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def write_screen(self, name, html):
        (self.design / 'screens' / f'{name}.html').write_text(html)
        self.map['sources'][f'screens/{name}.html'] = hashlib.sha256(html.encode()).hexdigest()

    def test_duplicate_ids_fail(self):
        self.write_screen('B', '<section data-variant="ready" data-device-frame><svg><linearGradient id="g"></linearGradient></svg><svg><linearGradient id="g"></linearGradient></svg></section>')
        result = self.run_check()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(any('중복 id' in e for e in json.loads(result.stdout)['errors']))

    def run_module(self, program):
        result = subprocess.run(['node', '--input-type=module', '-e', program % json.dumps(SCRIPT.as_uri())], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)

    def test_journey_back_mismatch_fixture(self):
        self.run_module("""import { journeyCheck } from %s;
// Runtime: A.open -> B, B.open -> C, back pops. Options break one behavior each.
function fakePage({staleFrame = false, backMoves = true, wrongTarget = false} = {}) {
  const path = ['A#ready']; let state = 'A#ready'; let frame = 'A#ready';
  return {
    waitForTimeout: async () => {},
    goBack: async () => { if (!backMoves) return; path.pop(); state = path.at(-1); if (!staleFrame) frame = state; },
    evaluate: async () => { const [id, variant] = frame.split('#'); return {state, frames: [{visible: true, path: `/docs/design-variants/screens/${id}.html`, variant}]}; },
    press: async nodeId => {
      let next = {'A.open': 'B#ready', 'B.open': 'C#ready'}[nodeId]; if (!next) return '보이는 요소 없음';
      if (wrongTarget && nodeId === 'A.open') next = 'C#ready';
      path.push(next); state = next; frame = next; return null;
    },
  };
}
const run = (page, steps) => journeyCheck(page, steps, (target, nodeId) => target.press(nodeId));
const journey = [{node: 'A.open', expect: 'B#ready'}, {node: 'B.open', expect: 'C#ready'}, {back: 'B#ready'}, {back: 'A#ready'}];
const check = async (options, expectText) => {
  const errors = await run(fakePage(options), journey);
  if (expectText ? !errors.some(e => expectText.every(t => e.includes(t))) : errors.length) { console.log(JSON.stringify(options), errors); process.exit(1); }
};
await check({}, null);
await check({staleFrame: true}, ['뒤로', 'iframe=']);
await check({backMoves: false}, ['뒤로', '기대 상태 B#ready']);
await check({wrongTarget: true}, ['A.open', '기대 상태 B#ready']);
const drawnProbe = visible => ({waitForTimeout: async () => {}, evaluate: async () => ({state: '@perm:x', frames: [], drawn: [{name: '@perm', visible}, {name: '배너', visible: true}]})});
if ((await journeyCheck(drawnProbe(true), [])).length) process.exit(1);
const hidden = await journeyCheck(drawnProbe(false), []);
if (!hidden.some(e => e.includes('직접 그린 화면 표시 없음 @perm'))) { console.log('hidden', hidden); process.exit(1); }
const missing = await run(fakePage(), [{node: 'nothing', expect: 'B#ready'}]);
if (!missing.some(e => e.includes('nothing'))) { console.log('missing', missing); process.exit(1); }
""")

    def test_journey_declaration_is_validated(self):
        for journey, ok in [([{'node': 'A.open', 'expect': 'B#ready'}, {'back': 'A#ready'}], True), ([{'node': 'A.open', 'expect': 'B'}], False), (['A.open'], False), ([{'node': 'A.open', 'expect': 'B#missing'}], False), ([{'back': 'back'}], False)]:
            with self.subTest(journey=journey):
                self.map['journey'] = journey
                self.assertEqual(self.run_check().returncode == 0, ok)

    def test_browser_checks_report_only_executed_back_steps(self):
        # 뒤로 단계가 없는 여정은 뒤로 검사를 했다고 표시하지 않는다.
        # 여정 미선언과 브라우저 미실행은 서로 다른 값으로 남는다.
        self.run_module("""import { journeyCheck, browserCoverage } from %s;
const fail = (label, value) => { console.log(label, JSON.stringify(value)); process.exit(1); };
const page = () => { let state = 'A#ready'; return {
  waitForTimeout: async () => {}, goBack: async () => { state = 'A#ready'; },
  evaluate: async () => { const [id, variant] = state.split('#'); return {state, frames: [{visible: true, path: `/docs/design-variants/screens/${id}.html`, variant}]}; },
  press: async nodeId => { if (nodeId !== 'A.open') return '보이는 요소 없음'; state = 'B#ready'; return null; },
}; };
const press = (target, nodeId) => target.press(nodeId);
const clickOnly = [{node: 'A.open', expect: 'B#ready'}];
const progress = {};
if ((await journeyCheck(page(), clickOnly, press, progress)).length) fail('clickOnly errors', progress);
let checks = browserCoverage(clickOnly, {progress});
if (checks.back.startsWith('실행') || !checks.back.includes('뒤로 단계 없음') || checks.journey !== '실행 1/1단계') fail('no-back', checks);
const withBack = [...clickOnly, {back: 'A#ready'}];
const backProgress = {};
await journeyCheck(page(), withBack, press, backProgress);
checks = browserCoverage(withBack, {progress: backProgress});
if (checks.back !== '실행 1/1회') fail('with-back', checks);
const stopped = {};
await journeyCheck(page(), [{node: 'missing', expect: 'B#ready'}, {back: 'A#ready'}], press, stopped);
checks = browserCoverage([{node: 'missing', expect: 'B#ready'}, {back: 'A#ready'}], {progress: stopped});
if (checks.back !== '실행 0/1회' || checks.journey !== '실행 0/2단계') fail('stopped', checks);
const undeclared = browserCoverage(null, {progress: {}});
if (undeclared.journey !== '미선언' || undeclared.back !== '미선언' || undeclared.load !== '실행') fail('undeclared', undeclared);
const notRun = browserCoverage(withBack, {notRun: 'Playwright 없음'});
if (!notRun.load.startsWith('미실행') || !notRun.journey.startsWith('미실행') || !notRun.back.startsWith('미실행')) fail('notRun', notRun);
const notRunUndeclared = browserCoverage(null, {notRun: 'Playwright 없음'});
if (notRunUndeclared.journey !== '미선언') fail('notRunUndeclared', notRunUndeclared);
""")

    def test_static_report_marks_browser_checks_not_run(self):
        self.map['journey'] = [{'node': 'A.open', 'expect': 'B#ready'}]
        report = json.loads(self.run_check().stdout)
        self.assertTrue(report['browser_checks']['journey'].startswith('미실행'))
        self.assertEqual(report['browser_checks']['back'], '미검사: 여정에 뒤로 단계 없음')

if __name__ == '__main__':
    unittest.main()
