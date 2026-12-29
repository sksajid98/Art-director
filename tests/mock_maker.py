# Stands in for the storyboard-maker agent: writes reference notes, shots.json and SVG frames.
import json, os, re, sys
folder = sys.argv[1]
script = open(os.path.join(folder, "02_edit/script.md")).read()
os.makedirs(os.path.join(folder, "01_reference"), exist_ok=True)
open(os.path.join(folder, "01_reference/reference-notes.md"), "w").write("# Reference notes\n- Hook under 3 s\n- Avg shot 2.5 s\n")
shots = []
labelled = any(re.match(r"^\s*(VO|V\.O\.|CTA|[A-Z][A-Za-z ]{0,20})\s*:", l) for l in script.splitlines()
               if not re.match(r"^\s*(SUPER|SFX|MUSIC)\s*:", l, re.I))
for line in script.splitlines():
    line = line.strip()
    if not line or line.startswith("["): continue
    if labelled and not re.match(r"^(VO|V\.O\.|CTA|[A-Z][A-Za-z ]{0,20})\s*:", line): continue  # action line
    if line.upper().startswith("SUPER:"):
        shots[-1]["supers"] = line.split(":", 1)[1].strip(); continue
    shots.append({"vo": line, "supers": "", "sound": "upbeat music bed", "camera": "MCU",
                  "frame": "cartoon frame " + str(len(shots) + 1), "style": "house"})
json.dump(shots, open(os.path.join(folder, "02_edit/shots.json"), "w"), indent=2)
for i, _ in enumerate(shots, 1):
    open(os.path.join(folder, f"03_generate/shot-{i:02d}.svg"), "w").write(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540"><rect width="960" height="540" fill="#ffe9a8"/><circle cx="480" cy="270" r="{80+i*5}" fill="#c0392b" stroke="#000" stroke-width="8"/><text x="40" y="80" font-size="48">Shot {i}</text></svg>')
