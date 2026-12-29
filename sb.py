#!/usr/bin/env python3
"""sb.py: the fixed, tested half of the storyboard agent team.

The agents do the creative work (shot ideas, frames, prompts, MCP calls).
Everything that must come out the same every run lives here: folders, job state,
timing maths, the board layout, QA scoring, the queue file and resume.

Standard library only. Usage: python3 sb.py <command> [args]   (see --help)
"""
import argparse, hashlib, html, json, os, re, shutil, subprocess, sys, time
from datetime import datetime

STAGES = [  # (name, percent) in order. The head agent may only move forward via `stage`.
    ("waiting", 0), ("split", 10), ("reference", 25), ("timing", 40), ("frames", 55),
    ("board", 65), ("review", 70), ("approved", 72), ("images", 80), ("videos", 90),
    ("pushed", 100),
]
STAGE_PCT = dict(STAGES)
STAGE_LABEL = {
    "waiting": "Waiting", "split": "Split", "reference": "Reference study",
    "timing": "Shot timing", "frames": "Building frames", "board": "Board + PDF",
    "review": "Waiting for your OK", "approved": "Approved", "images": "Generating images",
    "videos": "Generating videos", "pushed": "Pushed", "issues": "Done with issues",
}
SUBDIRS = ["01_reference", "02_edit", "03_generate", "04_download", "05_export"]
CONFIG = os.path.expanduser("~/.claude/storyboard-agent.json")
DEFAULTS = {"words_per_second": 2.5, "min_shot_seconds": 1.5, "silent_shot_seconds": 2.0,
            "max_images_per_script": 20, "max_videos_per_script": 10, "review": "each"}
PLACEHOLDERS = re.compile(r"\b(TBD|TODO|lorem|ipsum|XXX|placeholder)\b", re.I)
MAGIC = {".png": [b"\x89PNG"], ".jpg": [b"\xff\xd8\xff"], ".jpeg": [b"\xff\xd8\xff"],
         ".webp": [b"RIFF"], ".pdf": [b"%PDF"], ".svg": [b"<svg", b"<?xml"],
         ".mp4": [b"ftyp"], ".mov": [b"ftyp"]}


# ---------- small helpers ----------
def load_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(p, data):
    """Atomic write: a crash mid-write never leaves a half file."""
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write("\n")
    os.replace(tmp, p)


def write_text(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, p)


def cfg(root=None):
    c = dict(DEFAULTS)
    c.update(load_json(CONFIG, {}) or {})
    if root:
        c["root"] = root
    if not c.get("root"):
        sys.exit("ERROR: no root folder. Pass --root or set it in " + CONFIG)
    c["root"] = os.path.abspath(os.path.expanduser(c["root"]))
    return c


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(root, msg):
    """Append-only event log. Times live here, never in the outputs."""
    p = os.path.join(root, "_queue", "log.md")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(f"- {now()} {msg}\n")


def words(text):
    # \w alone splits Bengali/Hindi words at vowel signs (সকালে -> 2 words), doubling shot time.
    return re.findall(r"[\w'\u0900-\u0dff]+", text.lower())


LABEL_RE = re.compile(r"^\s*(VO|V\.O\.|CTA|[A-Z][A-Za-z ]{0,20})\s*:\s*")
NONSPEECH_RE = re.compile(r"^\s*(SUPER|SUPERS|SFX|MUSIC|TEXT ON SCREEN|OST)\s*:", re.I)


def spoken(text, drop_action=True):
    """Spoken words of a script: drops [directions], (notes) and LABEL: prefixes.
    If the script has labelled lines (VO:, LIVER:), unlabelled lines are action
    lines (e.g. "Rohan opens the cupboard.") and are not spoken."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", text)
    lines = [l for l in text.splitlines() if not NONSPEECH_RE.match(l)]
    labelled = drop_action and any(LABEL_RE.match(l) for l in lines)
    out = []
    for line in lines:
        if labelled and not LABEL_RE.match(line):
            continue  # action line, not speech
        out.append(LABEL_RE.sub("", line))
    return " ".join(out)


def slugify(s):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return "-".join(s.split("-")[:6]) or "untitled"


def jobs(root):
    d = os.path.join(root, "_queue", "jobs")
    if not os.path.isdir(d):
        return []
    return [load_json(os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".json")]


def job(root, num):
    j = load_json(os.path.join(root, "_queue", "jobs", f"{int(num):02d}.json"))
    if not j:
        sys.exit(f"ERROR: job {num} not found")
    return j


def state_path(j):
    return os.path.join(j["folder"], "state.json")


def state(j):
    return load_json(state_path(j), {"stage": "waiting", "score": None, "assets": {},
                                     "errors": [], "attempts": {}})


# ---------- commands ----------
def c_preflight(a):
    """Check everything the pipeline needs before starting. Never guesses."""
    c = cfg(a.root)
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    chrome = chrome if os.path.exists(chrome) else (shutil.which("google-chrome") or
                                                    shutil.which("chromium") or "")
    checks = {
        "python3": sys.version.split()[0],
        "root_writable": os.access(os.path.dirname(c["root"]) or "/", os.W_OK) or os.access(c["root"], os.W_OK),
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
        "chrome_for_pdf": bool(chrome),
        "config_file": os.path.exists(CONFIG),
        "image_tool": c.get("image_tool") or "not set",
        "video_tool": c.get("video_tool") or "not set",
        "push_to": c.get("push_to") or [],
    }
    print(json.dumps(checks, indent=2))
    hard = [k for k in ("root_writable",) if not checks[k]]
    if hard:
        sys.exit("PREFLIGHT FAILED: " + ", ".join(hard))
    soft = [k for k in ("ffmpeg", "ffprobe", "chrome_for_pdf") if not checks[k]]
    if soft:
        print("WARN missing (some steps will be skipped and reported): " + ", ".join(soft))


def c_init(a):
    c = cfg(a.root)
    for d in ("_queue/jobs", "_memory"):
        os.makedirs(os.path.join(c["root"], d), exist_ok=True)
    mem = os.path.join(c["root"], "_memory", "style-reference.md")
    if not os.path.exists(mem):
        write_text(mem, "# Style reference (learned)\n\nShort notes only. Max 150 lines.\n")
    render_queue(c["root"])
    print("OK root ready: " + c["root"])


SPLIT_RE = re.compile(r"^\s*(?:#+\s*)?(?:script|scr)\s*#?\s*\d+\s*[:.)\-–]?\s*(.*)$", re.I)
FIELD_RE = re.compile(r"^\s*(reference|references|ref|search|sites?|frames?|notes?|length|product|style)\s*:\s*(.*)$", re.I)


def split_batch(text):
    blocks, cur, pre = [], None, []
    has_marker = any(SPLIT_RE.match(l) for l in text.splitlines())
    for line in text.splitlines():
        m = SPLIT_RE.match(line)
        if cur is None and has_marker and not m:
            if line.strip() and line.strip() != "---":
                pre.append(line.strip())   # e.g. "Board 1. Noir look, all wide shots" -> notes
            continue
        if m or line.strip() == "---":
            if cur and "".join(cur["lines"]).strip():
                blocks.append(cur)
            cur = {"title": (m.group(1).strip() if m else ""), "lines": [f"Notes: {p}" for p in pre]}
            pre = []
            continue
        if cur is None:
            cur = {"title": "", "lines": []}
        cur["lines"].append(line)
    if cur and "".join(cur["lines"]).strip():
        blocks.append(cur)
    out = []
    for b in blocks:
        fields = {"references": [], "search_sites": [], "user_frames": [], "notes": [],
                  "length_hint": "", "product": "", "style": "house"}
        body = []
        for line in b["lines"]:
            m = FIELD_RE.match(line)
            if not m:
                body.append(line)
                continue
            k, v = m.group(1).lower(), m.group(2).strip()
            if k.startswith("ref"):
                fields["references"] += [x.strip() for x in v.split(",") if x.strip()]
            elif k.startswith("search") or k.startswith("site"):
                fields["search_sites"] += [x.strip() for x in v.split(",") if x.strip()]
            elif k.startswith("frame"):
                fields["user_frames"] += [x.strip() for x in v.split(",") if x.strip()]
            elif k.startswith("note"):
                fields["notes"].append(v)
            elif k == "length":
                fields["length_hint"] = v
            elif k == "product":
                fields["product"] = v
            elif k == "style":
                fields["style"] = v.lower()
        script = "\n".join(body).strip()
        title = b["title"]
        if not title:
            first = next((l for l in script.splitlines() if l.strip()), "")
            title = first.strip()[:60] or "Untitled"
            # A first line with no label and no [brackets] is the script's title, not speech.
            if first.strip() and not LABEL_RE.match(first) and not NONSPEECH_RE.match(first) \
                    and not first.strip().startswith(("[", "(")):
                rest = script.replace(first, "", 1).strip()
                if any(LABEL_RE.match(l) for l in rest.splitlines()):
                    script = rest
        out.append(dict(fields, title=title, script=script))
    return out


def c_split(a):
    """Idempotent: running it twice on the same batch never makes duplicate jobs."""
    c = cfg(a.root)
    root = c["root"]
    text = open(a.input, encoding="utf-8").read()
    existing = {j["hash"]: j for j in jobs(root)}
    nums = [j["num"] for j in jobs(root)]
    nxt = (max(nums) + 1) if nums else 1
    made, kept = [], []
    for s in split_batch(text):
        h = hashlib.sha1((s["title"] + "\n" + s["script"]).encode()).hexdigest()[:12]
        if h in existing:
            kept.append(existing[h]["num"])
            continue
        num = nxt
        nxt += 1
        prod = s["product"] if s["product"] and s["product"].split()[0].lower() not in s["title"].lower() else ""
        slug = slugify((prod + " " + s["title"]).strip())
        folder = os.path.join(root, f"{num:02d}-{slug}")
        for d in SUBDIRS:
            os.makedirs(os.path.join(folder, d), exist_ok=True)
        j = dict(s, num=num, slug=slug, folder=folder, hash=h,
                 word_count=len(words(spoken(s["script"]))))
        j["est_seconds"] = round(j["word_count"] / c["words_per_second"], 1)
        save_json(os.path.join(root, "_queue", "jobs", f"{num:02d}.json"), j)
        write_text(os.path.join(folder, "02_edit", "script.md"), s["script"] + "\n")
        for r in s["references"] + s["user_frames"]:
            src = os.path.expanduser(r)
            if os.path.isfile(src):
                sub = "user-frames" if r in s["user_frames"] else ""
                dst = os.path.join(folder, "01_reference", sub, os.path.basename(src))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        links = [r for r in s["references"] + s["search_sites"] if not os.path.isfile(os.path.expanduser(r))]
        if links:
            write_text(os.path.join(folder, "01_reference", "links.md"),
                       "# Links to study\n\n" + "\n".join(f"- {l}" for l in links) + "\n")
        st = state(j)
        st["stage"] = "split"
        save_json(state_path(j), st)
        write_status(j)
        log(root, f"#{num:02d} split ({j['word_count']} words)")
        made.append(num)
    render_queue(root)
    print(json.dumps({"created": made, "already_existed": kept}))


def calc_seconds(shot, c):
    n = len(words(shot.get("vo", "")))
    if n == 0:
        return float(shot.get("silent_seconds") or c["silent_shot_seconds"])
    sec = max(c["min_shot_seconds"], n / c["words_per_second"])
    return float((int(sec * 2 + 0.9999)) / 2)  # round UP to 0.5 s


def c_time(a):
    """shots.json (agent-written) -> shotlist.json with fixed timing maths."""
    c = cfg(a.root)
    j = job(c["root"], a.job)
    shots = load_json(os.path.join(j["folder"], "02_edit", "shots.json"))
    if not shots:
        sys.exit("ERROR: 02_edit/shots.json missing or empty")
    out, total = [], 0.0
    for i, s in enumerate(shots, 1):
        s = dict(s, shot=i)
        s["words"] = len(words(s.get("vo", "")))
        s["seconds"] = calc_seconds(s, c)
        total += s["seconds"]
        out.append(s)
    save_json(os.path.join(j["folder"], "02_edit", "shotlist.json"),
              {"shots": out, "total_seconds": total, "words_per_second": c["words_per_second"]})
    print(json.dumps({"shots": len(out), "total_seconds": total}))


def frame_for(j, n):
    for ext in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
        for sub in ("05_export/images", "03_generate/images", "03_generate", "01_reference/user-frames"):
            p = os.path.join(j["folder"], sub, f"shot-{n:02d}{ext}")
            if os.path.exists(p):
                return p
    return None


def c_render(a):
    """Fixed 3-column layout. Same input = same HTML, byte for byte."""
    c = cfg(a.root)
    j = job(c["root"], a.job)
    sl = load_json(os.path.join(j["folder"], "02_edit", "shotlist.json"))
    if not sl:
        sys.exit("ERROR: run `time` first")
    exp = os.path.join(j["folder"], "05_export")
    rows = []
    for s in sl["shots"]:
        f = frame_for(j, s["shot"])
        if f and f.endswith(".svg"):
            img = open(f, encoding="utf-8").read()
            img = re.sub(r"<\?xml[^>]*\?>", "", img)
        elif f:
            img = f'<img src="{html.escape(os.path.relpath(f, exp))}" alt="shot {s["shot"]}">'
        else:
            img = '<div class="missing">NO FRAME</div>'
        e = lambda k: html.escape(str(s.get(k, "") or "")).replace("\n", "<br>")
        rows.append(f"""<tr>
<td class="frame"><div class="art">{img}</div><div class="meta"><b>Shot {s['shot']:02d}</b> · {s['seconds']:.1f}s<br>{e('camera')}<br><i>{e('frame')}</i></div></td>
<td class="script">{e('vo') or '<i>(no VO)</i>'}</td>
<td class="supers"><b>Supers:</b> {e('supers') or '-'}<br><b>Sound:</b> {e('sound') or '-'}</td>
</tr>""")
    title = html.escape(j["title"])
    doc = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>
<style>
@page {{ size: A4 landscape; margin: 10mm; }}
body {{ font-family: -apple-system, Helvetica, Arial, sans-serif; color:#111; margin:0; }}
header {{ display:flex; justify-content:space-between; align-items:baseline; border-bottom:3px solid #111; padding:6px 0; }}
h1 {{ font-size:20px; margin:0; }} .info {{ font-size:12px; }}
table {{ width:100%; border-collapse:collapse; table-layout:fixed; }}
th {{ background:#111; color:#fff; font-size:12px; padding:6px; text-align:left; }}
th:nth-child(1) {{ width:42%; }} th:nth-child(2) {{ width:33%; }} th:nth-child(3) {{ width:25%; }}
td {{ border:1px solid #ccc; vertical-align:top; padding:6px; font-size:13px; }}
.art svg, .art img {{ width:100%; height:auto; aspect-ratio:16/9; display:block; border:1px solid #999; }}
.meta {{ font-size:11px; margin-top:4px; }} .missing {{ aspect-ratio:16/9; background:#fdd; display:flex; align-items:center; justify-content:center; }}
tr {{ break-inside: avoid; page-break-inside: avoid; }}
</style></head><body>
<header><h1>{title}</h1><div class="info">Project #{j['num']:02d} · {len(sl['shots'])} shots · {sl['total_seconds']:.1f}s · {sl['words_per_second']} words/sec</div></header>
<table><thead><tr><th>Frame / Scene</th><th>Script (VO / dialogue)</th><th>Supers / Sound</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody></table></body></html>
"""
    write_text(os.path.join(j["folder"], "02_edit", "storyboard-draft.html"), doc)
    write_text(os.path.join(exp, "storyboard.html"), doc)
    print("OK " + os.path.join(exp, "storyboard.html"))


def c_export(a):
    c = cfg(a.root)
    j = job(c["root"], a.job)
    src = os.path.join(j["folder"], "05_export", "storyboard.html")
    out = os.path.join(j["folder"], "05_export", "storyboard.pdf")
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not os.path.exists(chrome):
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or ""
    if not chrome:
        err(c["root"], j, "export", "Chrome not found; PDF skipped (HTML is ready)")
        sys.exit(2)
    for attempt in range(1, 4):
        try:
            subprocess.run([chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                            f"--print-to-pdf={out}", "file://" + os.path.abspath(src)],
                           capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            pass
        except OSError as e:  # e.g. Chrome not allowed to run: log it, never crash
            err(c["root"], j, "export", f"cannot start Chrome: {e.strerror}")
            sys.exit(1)
        if ok_file(out):
            print("OK " + out)
            return
        time.sleep(2 * attempt)
    err(c["root"], j, "export", "PDF export failed 3 times")
    sys.exit(1)


def ok_file(p, min_bytes=200):
    if not os.path.isfile(p) or os.path.getsize(p) < min_bytes:
        return False
    ext = os.path.splitext(p[:-5] if p.endswith(".part") else p)[1].lower()
    if ext not in MAGIC:
        return True
    data = open(p, "rb").read()
    if not any(m in data[:64] for m in MAGIC[ext]):
        return False
    # A file cut off by a dropped connection keeps its header, so also check its END.
    tail = {".png": lambda d: d.endswith(b"IEND\xaeB`\x82"), ".jpg": lambda d: d.rstrip(b"\x00").endswith(b"\xff\xd9"),
            ".jpeg": lambda d: d.rstrip(b"\x00").endswith(b"\xff\xd9"), ".pdf": lambda d: b"%%EOF" in d[-1024:],
            ".mp4": lambda d: b"moov" in d, ".mov": lambda d: b"moov" in d}.get(ext)
    return tail(data) if tail else True


def c_checkfile(a):
    good = ok_file(a.path, a.min_bytes)
    print("OK" if good else "BAD")
    sys.exit(0 if good else 1)


def c_qa(a):
    """10 fixed checks, 10 points each. The maker never scores itself by eye."""
    c = cfg(a.root)
    j = job(c["root"], a.job)
    f = j["folder"]
    sl = load_json(os.path.join(f, "02_edit", "shotlist.json"), {"shots": [], "total_seconds": 0})
    shots = sl["shots"]
    board = os.path.join(f, "05_export", "storyboard.html")
    htmltxt = open(board, encoding="utf-8").read() if os.path.exists(board) else ""
    want = words(spoken(open(os.path.join(f, "02_edit", "script.md"), encoding="utf-8").read()))
    got = words(spoken("\n".join(s.get("vo", "") for s in shots), drop_action=False))
    timing_bad = [s["shot"] for s in shots if abs(calc_seconds(s, c) - s["seconds"]) > 1e-6]
    no_frame = [s["shot"] for s in shots if not frame_for(j, s["shot"])]
    sup_gap = [s["shot"] for s in shots if not (s.get("supers") or s.get("sound"))]
    styles = {s.get("style", "cartoon") for s in shots}
    ref_notes = os.path.exists(os.path.join(f, "01_reference", "reference-notes.md"))
    stray = [x for x in os.listdir(f) if x not in SUBDIRS + ["STATUS.md", "state.json"]]
    total_ok = abs(sum(s["seconds"] for s in shots) - sl["total_seconds"]) < 1e-6 and shots
    checks = [
        ("Script words all on board, in order, nothing added",
         bool(shots) and want == got and (bool(want) or all(not s.get("vo") for s in shots)),
         "" if want == got else f"script {len(want)} words vs board {len(got)}"),
        ("Shot seconds follow the pace rule", bool(shots) and not timing_bad, f"shots {timing_bad}" if timing_bad else ""),
        ("Exactly 3 columns in order", htmltxt.count("<th>") == 3 and "Frame / Scene" in htmltxt, ""),
        ("Every shot has a frame, one style", not no_frame and len(styles) == 1, f"missing {no_frame}" if no_frame else ""),
        ("Supers or sound on every shot", not sup_gap, f"empty on {sup_gap}" if sup_gap else ""),
        ("Header runtime = sum of shots", bool(total_ok), ""),
        ("Reference notes written", ref_notes, "" if ref_notes else "01_reference/reference-notes.md missing"),
        ("Files only in the right folders", not stray, f"stray: {stray}" if stray else ""),
        ("PDF exists and is valid", ok_file(os.path.join(f, "05_export", "storyboard.pdf"), 2000), ""),
        ("No placeholders or empty cells", bool(htmltxt) and not PLACEHOLDERS.search(htmltxt) and "NO FRAME" not in htmltxt, ""),
    ]
    score = sum(10 for _, ok, _ in checks if ok)
    st = state(j)
    st["score"] = score
    st["qa"] = [{"check": n, "pass": bool(ok), "detail": d} for n, ok, d in checks]
    save_json(state_path(j), st)
    write_status(j)
    render_queue(c["root"])
    log(c["root"], f"#{j['num']:02d} QA {score}/100")
    print(json.dumps({"score": score, "failed": [n + (f" ({d})" if d else "") for n, ok, d in checks if not ok]}, indent=2))


def c_stage(a):
    """Move a job forward. Refuses to skip gates (e.g. images before your OK)."""
    c = cfg(a.root)
    j = job(c["root"], a.job)
    st = state(j)
    if a.to == "issues":
        st["stage"] = "issues"
    else:
        if a.to not in STAGE_PCT:
            sys.exit(f"ERROR: unknown stage {a.to}")
        cur = STAGE_PCT.get(st["stage"], 0)
        if a.to == "approved":
            if st["stage"] != "review":
                sys.exit("REFUSED: the board must be shown first (stage review)")
            if not a.by_user:
                sys.exit("REFUSED: only the user's OK can approve (pass --by-user after he says ok)")
        elif STAGE_PCT[a.to] > STAGE_PCT["approved"] and st["stage"] not in ("approved", "images", "videos", "pushed"):
            sys.exit("REFUSED: no user OK yet; images and videos wait for approval")
        if a.to == "review" and (st.get("score") is None):
            sys.exit("REFUSED: run qa before showing the board")
        if a.to == "review" and st.get("score") != 100:
            sys.exit(f"REFUSED: QA is {st.get('score')}, not 100; fix it or set stage issues")
        if STAGE_PCT[a.to] < cur and not a.redo:
            if not (a.resume and st["stage"] in ("images", "videos")):
                sys.exit(f"REFUSED: {a.to} is behind {st['stage']} (use --redo to go back)")
            print(f"RESUME at {st['stage']}")
            return
        st["stage"] = a.to
    if a.note:
        st.setdefault("notes", []).append(a.note)
    save_json(state_path(j), st)
    write_status(j)
    render_queue(c["root"])
    log(c["root"], f"#{j['num']:02d} -> {STAGE_LABEL.get(st['stage'], st['stage'])}" + (f" ({a.note})" if a.note else ""))
    print("OK " + st["stage"])


def err(root, j, step, msg):
    st = state(j)
    st["errors"].append({"step": step, "error": msg})
    save_json(state_path(j), st)
    write_status(j)
    render_queue(root)
    log(root, f"#{j['num']:02d} ERROR {step}: {msg}")


def c_error(a):
    c = cfg(a.root)
    err(c["root"], job(c["root"], a.job), a.step, a.msg)
    print("logged")


def c_asset(a):
    """Ledger for every image/video call. Resume skips anything already done."""
    c = cfg(a.root)
    j = job(c["root"], a.job)
    st = state(j)
    key = f"push:{a.shot}" if a.kind == "push" else f"{a.kind}:{int(a.shot):02d}"
    rec = st["assets"].get(key, {"tries": 0})
    if a.status == "check":
        print(json.dumps(rec))
        sys.exit(0 if rec.get("status") == "done" else 1)
    cap = {"image": c["max_images_per_script"], "video": c["max_videos_per_script"]}.get(a.kind, 10**9)
    done = sum(1 for k, v in st["assets"].items() if k.startswith(a.kind) and v.get("status") == "done")
    if a.status == "start":
        if rec.get("status") == "done":
            print("SKIP already done")
            sys.exit(3)
        if rec.get("status") == "running":  # we crashed mid-call: not the tool's fault, no try used
            print(json.dumps(dict(rec, resume=True)))
            sys.exit(0)
        if done >= cap:
            print(f"STOP cap reached ({done}/{cap})")
            sys.exit(4)
        if rec["tries"] >= 3:
            print("STOP 3 tries used; mark failed and move on")
            sys.exit(5)
        rec["tries"] += 1
        rec["status"] = "running"
    elif a.status == "done":
        if a.kind == "push":
            rec.update(status="done", file=a.file or "", link=a.msg or "")
        elif not a.file or not ok_file(a.file, 1000):
            rec["status"] = "failed"
            rec["error"] = "file missing or not a valid image/video"
            st["assets"][key] = rec
            save_json(state_path(j), st)
            print("BAD file; recorded as failed")
            sys.exit(1)
        else:
            final = a.file[:-5] if a.file.endswith(".part") else a.file
            if final != a.file:
                os.replace(a.file, final)   # only a complete file ever takes the real name
            rec.update(status="done", file=os.path.relpath(final, j["folder"]))
        rec.pop("error", None)
    elif a.status == "failed":
        rec.update(status="failed", error=a.msg or "unknown")
    elif a.status == "lost":  # connection dropped: wait for it to come back, no try used
        rec["tries"] = max(0, rec["tries"] - 1)
        rec["drops"] = rec.get("drops", 0) + 1
        rec.update(status="pending", error="connection lost: " + (a.msg or ""))
    elif a.status == "jobid":  # async tool (video): keep the job id so a resume polls it, not re-pays
        rec["job_id"] = a.msg
    st["assets"][key] = rec
    save_json(state_path(j), st)
    write_status(j)
    render_queue(c["root"])
    log(c["root"], f"#{j['num']:02d} {key} {rec['status']}" + (f": {a.msg}" if a.msg else ""))
    wait = {1: 10, 2: 30}.get(rec["tries"], 0) if rec["status"] == "failed" else 0  # 0 = no tries left
    print(json.dumps(dict(rec, retry_after_seconds=wait)))


def c_next(a):
    """Resume point: what to do next for every job, read from disk only."""
    c = cfg(a.root)
    todo = {"split": "maker: study reference", "reference": "maker: write shots.json, then sb.py time",
            "timing": "maker: draw frames", "frames": "sb.py render + export + qa",
            "board": "head: show board, set stage review", "review": "wait for user's OK",
            "approved": "asset-generator: images", "images": "asset-generator (resumes images, then videos)",
            "videos": "asset-generator (resumes videos, then push)", "pushed": "done", "issues": "done (see STATUS.md)",
            "waiting": "sb.py split"}
    out = [{"job": j["num"], "slug": j["slug"], "stage": state(j)["stage"],
            "next": todo.get(state(j)["stage"], "?")} for j in jobs(c["root"])]
    print(json.dumps(out, indent=2))


def c_queue(a):
    render_queue(cfg(a.root)["root"])
    print("OK")


def bar(p):
    full = p // 10
    return "█" * full + "░" * (10 - full) + f" {p}%"


def counts(st, kind):
    d = [v for k, v in st["assets"].items() if k.startswith(kind)]
    if not d:
        return "–"
    return f"{sum(1 for v in d if v.get('status') == 'done')}/{len(d)}"


def render_queue(root):
    """No clock time inside: same state = same file. Times are in log.md."""
    lines = ["# Storyboard queue", "",
             "| # | Project | Stage | Progress | Score | Images | Videos | Errors |",
             "|---|---------|-------|----------|-------|--------|--------|--------|"]
    for j in jobs(root):
        st = state(j)
        p = 100 if st["stage"] == "issues" else STAGE_PCT.get(st["stage"], 0)
        lines.append(f"| {j['num']:02d} | {j['slug']} | {STAGE_LABEL.get(st['stage'], st['stage'])} | {bar(p)} | "
                     f"{st['score'] if st['score'] is not None else '–'} | {counts(st, 'image')} | "
                     f"{counts(st, 'video')} | {len(st['errors'])} |")
    write_text(os.path.join(root, "_queue", "QUEUE.md"), "\n".join(lines) + "\n")


def write_status(j):
    st = state(j)
    p = 100 if st["stage"] == "issues" else STAGE_PCT.get(st["stage"], 0)
    L = [f"# {j['title']}", "", f"Stage: {STAGE_LABEL.get(st['stage'], st['stage'])} | Progress: {p}%",
         f"Score: {st['score'] if st['score'] is not None else '–'}", ""]
    if st.get("qa"):
        L += ["## QA", ""] + [f"- [{'x' if q['pass'] else ' '}] {q['check']}" + (f" ({q['detail']})" if q['detail'] else "") for q in st["qa"]] + [""]
    if st["assets"]:
        L += ["## Assets", ""] + [f"- {k}: {v.get('status')} (tries {v.get('tries')})" + (f" {v.get('error')}" if v.get('error') else "") for k, v in sorted(st["assets"].items())] + [""]
    if st["errors"]:
        L += ["## Errors", ""] + [f"- {e['step']}: {e['error']}" for e in st["errors"]] + [""]
    if st.get("notes"):
        L += ["## Notes", ""] + [f"- {n}" for n in st["notes"]] + [""]
    write_text(os.path.join(j["folder"], "STATUS.md"), "\n".join(L))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("preflight").set_defaults(fn=c_preflight)
    sp.add_parser("init").set_defaults(fn=c_init)
    p = sp.add_parser("split"); p.add_argument("input"); p.set_defaults(fn=c_split)
    for name, fn in (("time", c_time), ("render", c_render), ("export", c_export), ("qa", c_qa)):
        p = sp.add_parser(name); p.add_argument("job"); p.set_defaults(fn=fn)
    p = sp.add_parser("stage"); p.add_argument("job"); p.add_argument("to")
    p.add_argument("--note"); p.add_argument("--redo", action="store_true")
    p.add_argument("--by-user", action="store_true")
    p.add_argument("--resume", action="store_true", help="asset-generator restart: OK if already past this stage")
    p.set_defaults(fn=c_stage)
    p = sp.add_parser("error"); p.add_argument("job"); p.add_argument("step"); p.add_argument("msg"); p.set_defaults(fn=c_error)
    p = sp.add_parser("asset"); p.add_argument("job"); p.add_argument("kind", choices=["image", "video", "push"])
    p.add_argument("shot"); p.add_argument("status", choices=["check", "start", "done", "failed", "lost", "jobid"])
    p.add_argument("--file"); p.add_argument("--msg"); p.set_defaults(fn=c_asset)
    p = sp.add_parser("checkfile"); p.add_argument("path"); p.add_argument("--min-bytes", type=int, default=200)
    p.set_defaults(fn=c_checkfile)
    sp.add_parser("next").set_defaults(fn=c_next)
    sp.add_parser("queue").set_defaults(fn=c_queue)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
