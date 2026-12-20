#!/usr/bin/env bash
# Install (or remove) the launchd LaunchAgent that runs the dcNess loop-diagnose
# sweep on a timer without a human session. dcNess self only — not a plugin
# deploy-path artifact. See docs/internal/self-improvement-loop.md.
set -euo pipefail

LABEL="com.dcness.loop-sweep"
INTERVAL="86400"   # default period: once per day (seconds). Override with --interval.
UNINSTALL=0
DAILY=0

while [ $# -gt 0 ]; do
  case "$1" in
    --interval)
      INTERVAL="${2:-}"
      shift 2
      ;;
    --daily-review)
      DAILY=1
      shift
      ;;
    --uninstall)
      UNINSTALL=1
      shift
      ;;
    -h|--help)
      echo "usage: install-loop-sweep.sh [--daily-review | --interval SECONDS | --uninstall]"
      exit 0
      ;;
    *)
      echo "unknown arg: $1" >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
AGENTS_DIR="${HOME}/Library/LaunchAgents"
PLIST_DEST="${AGENTS_DIR}/${LABEL}.plist"
DOMAIN="gui/$(id -u)"

if [ "${UNINSTALL}" -eq 1 ]; then
  launchctl bootout "${DOMAIN}/${LABEL}" 2>/dev/null || true
  rm -f "${PLIST_DEST}"
  echo "uninstalled ${LABEL}"
  exit 0
fi

# A LaunchAgent is a persistent schedule that must point at the stable main checkout.
# A linked git worktree carries a .git *file* (gitlink) rather than a directory; if we
# installed from one, its .claude/worktrees/<branch> path would get baked into the plist
# and the sweep would die once ExitWorktree removes that worktree. Refuse and point the
# user at the main repo instead of silently installing a self-destructing schedule.
if [ -f "${REPO_ROOT}/.git" ]; then
  COMMON_DIR="$(cd "${REPO_ROOT}" && git rev-parse --git-common-dir 2>/dev/null || true)"
  MAIN_ROOT=""
  if [ -n "${COMMON_DIR}" ]; then
    case "${COMMON_DIR}" in
      /*) ABS_COMMON="${COMMON_DIR}" ;;
      *) ABS_COMMON="$(cd "${REPO_ROOT}/${COMMON_DIR}" && pwd)" ;;
    esac
    MAIN_ROOT="$(dirname "${ABS_COMMON}")"
  fi
  echo "refusing to install from a transient worktree: ${REPO_ROOT}" >&2
  echo "a LaunchAgent must point at the persistent main checkout, not a worktree that ExitWorktree can remove." >&2
  if [ -n "${MAIN_ROOT}" ]; then
    echo "re-run from the main repo: bash ${MAIN_ROOT}/scripts/launchd/install-loop-sweep.sh" >&2
  fi
  exit 1
fi

case "${INTERVAL}" in
  ''|*[!0-9]*)
    echo "interval must be a positive integer number of seconds" >&2
    exit 2
    ;;
esac
[ "${INTERVAL}" -ge 1 ] || { echo "interval must be >= 1" >&2; exit 2; }

PYTHON_BIN="$(command -v python3.11 || true)"
[ -n "${PYTHON_BIN}" ] || { echo "python3.11 not found on PATH" >&2; exit 1; }

TEMPLATE="${SCRIPT_DIR}/${LABEL}.plist.template"
[ -f "${TEMPLATE}" ] || { echo "template not found: ${TEMPLATE}" >&2; exit 1; }

mkdir -p "${AGENTS_DIR}" "${REPO_ROOT}/.metrics/loop-diagnose"
if [ "$DAILY" -eq 1 ]; then
  [ "$INTERVAL" = 86400 ] || { echo "--daily-review has a fixed daily schedule" >&2; exit 2; }
  for tool in gh node claude; do
    command -v "$tool" >/dev/null || { echo "$tool not found on PATH" >&2; exit 1; }
  done
fi

"$PYTHON_BIN" - "$TEMPLATE" "$PLIST_DEST" "$REPO_ROOT" "$INTERVAL" "$DAILY" <<'PYTHON'
import os, plistlib, shutil, sys
from pathlib import Path
template, dest, root, interval, daily = sys.argv[1:]
spec = plistlib.loads(Path(template).read_bytes())
args = [shutil.which("python3.11"), root + "/scripts/loop_diagnose.py", "sweep", "--repo-root", root]
if daily == "1":
    args = [args[0], root + "/scripts/daily_review.py", "--publish"]
    spec["StartCalendarInterval"] = {"Hour": 10, "Minute": 0}
    folders = [str(Path(shutil.which(tool)).parent) for tool in ("claude", "gh", "node")]
    spec["EnvironmentVariables"]["PATH"] = os.pathsep.join(dict.fromkeys(folders + ["/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin"]))
else:
    spec["StartInterval"] = int(interval)
spec["ProgramArguments"] = args
spec["WorkingDirectory"] = root
for key in ("StandardOutPath","StandardErrorPath"):
    spec[key] = spec[key].replace("__REPO_ROOT__", root)
Path(dest).write_bytes(plistlib.dumps(spec))
PYTHON

launchctl bootout "${DOMAIN}/${LABEL}" 2>/dev/null || true
launchctl bootstrap "${DOMAIN}" "${PLIST_DEST}"
if [ "$DAILY" -eq 1 ]; then
  echo "installed ${LABEL} (daily review at 10:00 local time, publishes GitHub issues)"
else
  echo "installed ${LABEL} (interval=${INTERVAL}s) -> ${PLIST_DEST}"
  echo "digest: ${REPO_ROOT}/.metrics/loop-diagnose/digest-latest.md"
fi
echo "check status: launchctl print ${DOMAIN}/${LABEL}"
echo "logs: ${REPO_ROOT}/.metrics/loop-diagnose/launchd.{out,err}.log"
