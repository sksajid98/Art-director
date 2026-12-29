#!/usr/bin/env python3
"""Stand-in for storyboard-maker that follows storyboard-maker.md exactly (so any QA miss is
the engine's, not the maker's). Usage: maker_mock.py <job.json> <folder>"""
import json, os, re, sys
jf, folder = sys.argv[1:3]
job = json.load(open(jf))
style = job.get("style") or "house"
LABEL = re.compile(r"^\s*(VO|V\.O\.|CTA|[A-Z][A-Za-z ]{0,20})\s*:\s*(.*)$")
NONSPEECH = re.compile(r"^\s*(SUPER|SUPERS|SFX|MUSIC|TEXT ON SCREEN|OST)\s*:\s*(.*)$", re.I)
lines = [l.strip() for l in open(os.path.join(folder, "02_edit/script.md"), encoding="utf-8") if l.strip()]
shots, pending_frame = [], []
def new_shot(vo=""):
    shots.append({"vo": vo, "supers": "", "sound": "", "camera": "MCU", "style": style,
                  "frame": " ".join(pending_frame) or "product hero frame"})
    pending_frame.clear()
for l in lines:
    m = NONSPEECH.match(l)
    if m:
        kind, txt = m.group(1).upper(), m.group(2)
        if not shots: new_shot("")
        key = "supers" if kind.startswith(("SUPER", "TEXT", "OST")) else "sound"
        shots[-1][key] = (shots[-1][key] + "; " if shots[-1][key] else "") + txt
        continue
    if l.startswith("[") or l.startswith("(") or not LABEL.match(l):
        pending_frame.append(l.strip("[]()")); continue        # action line -> next frame
    new_shot(LABEL.match(l).group(2))
for s in shots:
    if not (s["supers"] or s["sound"]): s["sound"] = "music bed"
json.dump(shots, open(os.path.join(folder, "02_edit/shots.json"), "w"), indent=1, ensure_ascii=False)
open(os.path.join(folder, "01_reference/reference-notes.md"), "w").write(
    f"Style: {style}\n- Hook in first shot\n- Shot length from pace rule\n")
block = f"STYLE BLOCK [{style}]: same character design, bold outline, 16:9"
open(os.path.join(folder, "03_generate/prompts.md"), "w").write(
    "\n".join(f"Shot {i:02d}: {block}. {s['frame']}" for i, s in enumerate(shots, 1)) + "\n")
for i, s in enumerate(shots, 1):
    open(os.path.join(folder, f"03_generate/shot-{i:02d}.svg"), "w").write(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><rect width="960" height="540" fill="#fde"/>'
        f'<text x="40" y="80" font-size="40">Shot {i} ({style})</text></svg>')
print(json.dumps({"shots": len(shots), "style": style}))
