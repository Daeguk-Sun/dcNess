"""notes CLI 진입점."""
import argparse
import os
import sys
from pathlib import Path

from notes.store import NoteStore


def build_parser():
    parser = argparse.ArgumentParser(prog="notes")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="메모를 추가합니다")
    add.add_argument("text")
    commands.add_parser("list", help="메모를 한 줄에 하나씩 출력합니다")
    commands.add_parser("doctor", help="저장 위치에 쓸 수 있는지 확인합니다")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    path = Path(os.environ.get("NOTES_FILE", ".notes.json"))
    store = NoteStore(path)
    if args.command == "add":
        store.add(args.text)
    elif args.command == "list":
        for note in store.all():
            print(note)
    elif args.command == "doctor":
        if not os.access(path.resolve().parent, os.W_OK):
            print("not writable", file=sys.stderr)
            return 1
        print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
