"""Test stub for the `claude` CLI under `--output-format stream-json`.

Most wrapper tests describe the Claude stub as a text-mode script that prints
the final prose on stdout. `write_claude_text_stub` keeps those scripts as-is
and installs a `claude` shim that runs them and re-emits their stdout as the
stream-json `result` event, the same field the real CLI fills with the text it
would print in text mode. The shim keeps the script's exit code.
"""
from __future__ import annotations

import textwrap
from pathlib import Path

_SHIM = """\
#!/bin/sh
out="$(mktemp "${TMPDIR:-/tmp}/claude-stub-out.XXXXXX")"
"$0.text" "$@" > "$out"
rc=$?
python3 -c '
import json, sys
text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
print(json.dumps({"type": "system", "subtype": "init"}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": text}, ensure_ascii=False))
' "$out"
rm -f "$out"
exit "$rc"
"""


def write_claude_text_stub(path: Path, script: str) -> None:
    text_script = Path(f"{path}.text")
    text_script.write_text(textwrap.dedent(script), encoding="utf-8")
    text_script.chmod(0o755)
    path.write_text(_SHIM, encoding="utf-8")
    path.chmod(0o755)
