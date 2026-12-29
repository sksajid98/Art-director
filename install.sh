#!/bin/bash
# Copies the storyboard agents into Claude Code (Mac). Does NOT change your settings.json.
# Run from the folder that holds these files:  bash install.sh
# Optional: bash install.sh ~/Some/Other/Root   (default root: ~/Storyboards)
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${1:-$HOME/Storyboards}"
ROOT="${ROOT/#\~/$HOME}"

mkdir -p "$HOME/.claude/agents" "$HOME/.claude/storyboard-tools" "$ROOT/_queue/jobs" "$ROOT/_memory"
cp "$HERE/storyboard-director.md" "$HERE/script-splitter.md" "$HERE/storyboard-maker.md" "$HERE/asset-generator.md" "$HOME/.claude/agents/"
cp "$HERE/export-pdf.sh" "$HERE/sb.py" "$HOME/.claude/storyboard-tools/"
chmod +x "$HOME/.claude/storyboard-tools/export-pdf.sh" "$HOME/.claude/storyboard-tools/sb.py"
python3 "$HOME/.claude/storyboard-tools/sb.py" --root "$ROOT" init
echo "✓ Agents copied to ~/.claude/agents"

CFG="$HOME/.claude/storyboard-agent.json"
if [ ! -f "$CFG" ]; then
cat > "$CFG" <<EOF
{
  "root": "$ROOT",
  "words_per_second": 2.5,
  "min_shot_seconds": 1.5,
  "style": "cartoon",
  "columns": ["Frame / Scene", "Script (VO / dialogue)", "Supers / Sound"],
  "export": ["html", "pdf"],
  "review": "each",
  "max_images_per_script": 20,
  "max_videos_per_script": 10
}
EOF
echo "✓ Config saved: $CFG (root: $ROOT). Image/video tools and push destinations are asked on first run."
fi

command -v ffmpeg >/dev/null || echo "! ffmpeg not found. For reference-video study run: brew install ffmpeg"
[ -x "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" ] || echo "! Google Chrome not found: PDF export needs it"
echo ""
echo "Next: review permissions-snippet.json and add the rules you agree with to ~/.claude/settings.json"
echo "Then start:   cd \"$ROOT\" && claude --agent storyboard-director"
