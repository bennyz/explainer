#!/usr/bin/env sh
# Install the explainer skill by symlinking it (edits here take effect at once).
#
#   ./install.sh                 link into ~/.claude/skills and put `explainer` on PATH
#   ./install.sh --project DIR   link into DIR/.claude/skills instead (one repo only)
#   ./install.sh --uninstall     remove the links this script created
#
# ~/.claude/skills is read by Claude Code and by opencode (>= 1.4), so models
# like GLM or DeepSeek running in opencode get the skill too.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
skill="$here/skills/explainer"
bin_dir="${XDG_BIN_HOME:-$HOME/.local/bin}"
skills_dir="$HOME/.claude/skills"
mode=install

while [ $# -gt 0 ]; do
  case "$1" in
    --uninstall) mode=uninstall ;;
    --project) shift; skills_dir="$(cd "$1" && pwd)/.claude/skills" ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

link() { # link SRC DEST
  if [ -L "$2" ]; then
    [ "$(readlink "$2")" = "$1" ] && { echo "ok      $2"; return; }
    echo "skip    $2 is a symlink to $(readlink "$2"); remove it first" >&2; return
  fi
  if [ -e "$2" ]; then echo "skip    $2 already exists (not a symlink); not touching it" >&2; return; fi
  mkdir -p "$(dirname "$2")"
  ln -s "$1" "$2"
  echo "linked  $2 -> $1"
}

unlink_if_ours() {
  if [ -L "$2" ] && [ "$(readlink "$2")" = "$1" ]; then rm "$2"; echo "removed $2"; fi
}

if [ "$mode" = uninstall ]; then
  unlink_if_ours "$skill" "$skills_dir/explainer"
  unlink_if_ours "$skill/scripts/explainer" "$bin_dir/explainer"
  exit 0
fi

command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
command -v git >/dev/null || { echo "git is required" >&2; exit 1; }
chmod +x "$skill/scripts/explainer"
link "$skill" "$skills_dir/explainer"
link "$skill/scripts/explainer" "$bin_dir/explainer"
case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *) echo "note    $bin_dir is not on PATH; agents will fall back to python3 $skill/scripts/explainer" ;;
esac
echo "done. In a git repo, ask your agent to \"explain this change\" or type /explainer."
