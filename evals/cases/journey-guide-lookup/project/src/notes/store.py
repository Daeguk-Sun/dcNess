"""메모 저장소."""
import json
from pathlib import Path


class NoteStore:
    def __init__(self, path):
        self._path = Path(path)

    def all(self):
        if not self._path.exists():
            return []
        return json.loads(self._path.read_text(encoding="utf-8"))

    def add(self, text):
        notes = self.all()
        notes.append(text)
        self._path.write_text(json.dumps(notes, ensure_ascii=False), encoding="utf-8")
