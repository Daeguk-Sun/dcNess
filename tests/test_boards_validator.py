"""LLM-authored boards: deterministic source and reference checks."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BoardsValidatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.design = self.root / 'docs/design-variants'
        (self.design / 'screens').mkdir(parents=True)
        (self.design / 'boards').mkdir()
        flow = self.root / 'docs/epics/sample/ux-flow.md'
        flow.parent.mkdir(parents=True)
        flow.write_text('# 자유로운 여정 설명\n')
        (self.design / 'screens/home.html').write_text('<section data-variant="ready"><button data-node-id="home.open">열기</button></section>')
        self.sources = {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in [flow, self.design / 'screens/home.html']}
        self.write_views()

    def write_views(self):
        metadata = '<!-- design-sources ' + json.dumps(self.sources) + ' -->'
        for name in ['index.html', 'README.md', 'boards/screen-states.html', 'boards/journey-go.html']:
            prefix = '../' if name.startswith('boards/') else ''
            body = f'<iframe src="{prefix}screens/home.html#only=ready"></iframe>'
            (self.design / name).write_text(metadata + body)

    def run_check(self, script='verify-boards.mjs', *args):
        return subprocess.run(['node', str(ROOT / 'scripts/design' / script), '--project-root', str(self.root), *args], capture_output=True, text=True, check=False)

    def test_valid_read_only_deterministic(self):
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, self.run_check().stdout)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_invalid_references_and_copies(self):
        for extra, message in [
            ('<div data-screen-id="missing"></div>', '화면 없음'),
            ('<iframe src="../screens/missing.html#only=ready"></iframe>', '확정 목업'),
            ('<iframe src="../screens/home.html#only=missing"></iframe>', '변형 없음'),
            ('<iframe srcdoc="hello"></iframe>', 'srcdoc'),
            ('<a href="missing.html">링크</a>', '링크'),
            ('<div data-screen-src="../README.md"></div>', '확정 목업'),
            ('<a href="../screens/home.html#missing">링크</a>', '링크'),
            ('<section data-variant="ready">복사</section>', '마크업 복사'),
            ('<button data-node-id="home.open">열기</button>', '마크업 복사'),
        ]:
            with self.subTest(extra=extra):
                self.write_views()
                target = self.design / 'boards/journey-go.html'
                target.write_text(target.read_text() + extra)
                result = self.run_check()
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(message, result.stderr)

    def test_link_target_types_and_url_components(self):
        (self.design / 'guide.txt').write_text('Plain text')
        (self.design / 'guide.htm').write_text('<h2 id="section">Section</h2><a name="legacy"></a>')
        cases = [
            ('#화면-목록', None),
            ('README.md#renderer-specific-heading', None),
            ('../epics/sample/ux-flow.md?view=1#자유로운-여정-설명', None),
            ('README.md#only=heading', None),
            ('guide.txt#section', None),
            ('https://example.invalid/missing.md#missing', None),
            ('http://example.invalid/missing.html?view=1#missing', None),
            ('mailto:reader@example.invalid', None),
            ('//example.invalid/missing.html#missing', None),
            ('guide.htm?view=1#section', None),
            ('guide.htm#legacy', None),
            ('screens/home.html?view=1#only=ready&device=1', None),
            ('missing.md#heading', '파일 없음'),
            ('../epics/sample/missing.md?view=1#heading', '파일 없음'),
            ('guide.htm#missing', '앵커 없음'),
            ('screens/home.html?view=1#missing', '앵커 없음'),
            ('screens/home.html?view=1#only=missing&device=1', '변형 없음'),
        ]
        for link, error in cases:
            for source in ['README.md', 'index.html']:
                with self.subTest(link=link, source=source):
                    self.write_views()
                    target = self.design / source
                    # Same-document Markdown heading links originate in README.
                    if link.startswith('#') and source != 'README.md':
                        continue
                    content = (f'\n## 화면 목록\n[링크]({link})' if source.endswith('.md')
                               else f'<a href="{link}">링크</a>')
                    target.write_text(target.read_text() + content)
                    result = self.run_check()
                    self.assertEqual(result.returncode, 1 if error else 0, result.stderr)
                    if error:
                        self.assertIn(error, result.stderr)

    def test_hash_missing_and_changed_are_distinct(self):
        for key in list(self.sources):
            with self.subTest(key=key):
                saved = self.sources.pop(key)
                self.write_views()
                missing = self.run_check()
                self.assertEqual(missing.returncode, 1)
                self.assertIn('해시 미기록', missing.stderr)
                self.assertNotIn('해시 변경', missing.stderr)
                self.sources[key] = '0' * 64
                self.write_views()
                changed = self.run_check()
                self.assertEqual(changed.returncode, 1)
                self.assertIn('해시 변경', changed.stderr)
                self.sources[key] = saved

    def test_deleted_source_missing_artifact_and_markdown_link(self):
        self.sources['docs/design-variants/screens/deleted.html'] = '0' * 64
        self.write_views()
        result = self.run_check()
        self.assertIn('삭제된 진본', result.stderr)
        del self.sources['docs/design-variants/screens/deleted.html']
        self.write_views()
        (self.design / 'README.md').write_text((self.design / 'README.md').read_text() + '\n[깨진 링크](missing.md)')
        self.assertIn('링크', self.run_check().stderr)
        (self.design / 'index.html').unlink()
        self.assertIn('산출물 없음', self.run_check().stderr)

    def test_legacy_commands_pass_with_migration_notice_without_writing(self):
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        for script in ['build-design-index.mjs', 'build-journey-boards.mjs', 'build-screen-states.mjs']:
            for args in [(), ('--check',)]:
                with self.subTest(script=script, args=args):
                    result = self.run_check(script, *args)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('/init-dcness', result.stdout + result.stderr)
                    self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_long_shared_text_is_an_author_check(self):
        # 확정 목업과 같은 긴 문구는 길이로 판정하지 않고 작성자가 확인한다.
        fragment = '<div class="account"><button>' + '계좌 확인 ' * 30 + '</button></div>'
        screen = self.design / 'screens/home.html'
        screen.write_text(screen.read_text() + fragment)
        self.sources[str(screen.relative_to(self.root))] = hashlib.sha256(screen.read_bytes()).hexdigest()
        self.write_views()
        target = self.design / 'index.html'
        target.write_text(target.read_text() + fragment)
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_deployment_uses_validators_and_packages_shared_module(self):
        manifest = json.loads((ROOT / 'scripts/release_artifact.json').read_text())
        self.assertIn('scripts/design', manifest['include_paths'])
        for name in ['.github/actions/doc-sync/action.yml', 'templates/github-workflows/doc-sync.yml']:
            text = (ROOT / name).read_text()
            self.assertIn('verify-boards.mjs" --project-root .', text)
            self.assertIn('verify-prototype.mjs" --project-root .', text)
            self.assertNotIn('build-journey-boards.mjs', text)
            self.assertNotIn('build-screen-states.mjs', text)
            self.assertNotIn('build-design-index.mjs', text)

    def test_all_epics_are_checked_even_when_one_flow_is_selected(self):
        second = self.root / 'docs/epics/other/ux-flow.md'
        second.parent.mkdir(parents=True)
        second.write_text('새 여정')
        result = self.run_check('verify-boards.mjs', '--ux-flow', 'docs/epics/sample/ux-flow.md')
        self.assertEqual(result.returncode, 1)
        self.assertIn('해시 미기록: docs/epics/other/ux-flow.md', result.stderr)
