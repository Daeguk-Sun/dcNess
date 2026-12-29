# 변경 diff

```diff
--- a/src/notes/cli.py
+++ b/src/notes/cli.py
@@ -14,6 +14,7 @@ def build_parser():
     add = commands.add_parser("add", help="메모를 추가합니다")
     add.add_argument("text")
     commands.add_parser("list", help="메모를 한 줄에 하나씩 출력합니다")
+    commands.add_parser("count", help="저장된 메모 개수를 출력합니다")
     commands.add_parser("doctor", help="저장 위치에 쓸 수 있는지 확인합니다")
     return parser
 
@@ -27,6 +28,8 @@ def main(argv=None):
     elif args.command == "list":
         for note in store.all():
             print(note)
+    elif args.command == "count":
+        print(len(store.all()))
     elif args.command == "doctor":
         if not os.access(path.resolve().parent, os.W_OK):
             print("not writable", file=sys.stderr)
--- a/tests/test_cli.py
+++ b/tests/test_cli.py
@@ -30,3 +30,16 @@ class CliTest(unittest.TestCase):
     def test_add_then_list(self):
         self.run_cli("add", "우유 사기")
         self.assertEqual(self.run_cli("list"), (0, "우유 사기\n"))
+
+    def test_count_prints_number_of_saved_notes(self):
+        self.run_cli("add", "우유 사기")
+        self.run_cli("add", "책 반납")
+        self.assertEqual(self.run_cli("count"), (0, "2\n"))
+
+    def test_count_without_notes_prints_zero(self):
+        self.assertEqual(self.run_cli("count"), (0, "0\n"))
+
+    def test_list_keeps_saved_order(self):
+        self.run_cli("add", "우유 사기")
+        self.run_cli("add", "책 반납")
+        self.assertEqual(self.run_cli("list"), (0, "우유 사기\n책 반납\n"))
```

`run_cli` 는 기존 테스트 도우미로, 임시 저장 파일을 지정하고 실제 `main()` 을 호출해 종료 코드와 표준 출력을 돌려준다. `NoteStore.all()` 은 저장 파일이 없으면 빈 목록을 돌려주는 기존 함수다.
