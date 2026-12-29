#!/usr/bin/env python3
"""Stand-in for asset-generator on ONE approved job, talking to mockmcp.py.
  --mode spec : follows asset-generator.md as written today (a drop is just a failed try)
  --mode fixed: asset-generator.md v2 (wait for reconnect, .part files, resume ledger, push ledger)
Exit 9 = simulated crash (CRASH_AT global call numbers). Usage:
  driver.py --mode spec|fixed --sb SB --root R --job N --folder F --mock MOCK"""
import argparse, json, os, shutil, subprocess, sys, time
ap = argparse.ArgumentParser()
for k in ("mode", "sb", "root", "job", "folder", "mock"): ap.add_argument("--" + k, required=True)
a = ap.parse_args()
SCALE = float(os.environ.get("TIME_SCALE", "0"))       # 0 = don't really sleep in tests
CRASH_AT = {int(x) for x in os.environ.get("CRASH_AT", "").split(",") if x}
CD = os.environ["CHAOS_DIR"]
CFG = json.load(open(os.path.join(os.environ["HOME"], ".claude/storyboard-agent.json")))
LOG = open(os.path.join(a.root, "_queue", "driver.log"), "a")
def say(m): LOG.write(f"#{a.job} {m}\n"); LOG.flush()
def sb(*x): return subprocess.run(["python3", a.sb, "--root", a.root, *x], capture_output=True, text=True)
def sleep(s): time.sleep(s * SCALE)
def mock(*x):
    r = subprocess.run(["python3", a.mock, *x], capture_output=True, text=True)
    g = json.load(open(os.path.join(CD, "state.json")))["global"]
    for x in sorted(CRASH_AT):                          # crash right after the call, before the ledger
        mark = os.path.join(CD, f"crashed-{x}")
        if g >= x and not os.path.exists(mark):
            open(mark, "w").close(); say(f"CRASH after call {g}"); os._exit(9)
    return r
def ok_deep(p):
    return subprocess.run(["python3", FIXED_SB if a.mode == "fixed" else a.sb, "--root", a.root,
                           "checkfile", p, "--min-bytes", "1000"], capture_output=True).returncode == 0
FIXED_SB = a.sb
DOWN = 75
def wait_reconnect(server):
    """Fixed mode: ping with backoff until the server answers (up to 30 min), then resume."""
    waited = 0
    for d in [5, 10, 20, 30] + [60] * 40:
        sleep(d); waited += d
        if mock(server, "ping").returncode == 0:
            say(f"{server} restored after ~{waited}s"); return True
    sb("error", a.job, "connection", f"{server} down 30+ min; job paused, will resume from ledger")
    return False

shots = json.load(open(os.path.join(a.folder, "02_edit/shotlist.json")))["shots"]
# 0. preflight
r = sb("stage", a.job, "images", *(["--resume"] if a.mode == "fixed" else []))
if "REFUSED" in r.stdout + r.stderr:
    say("preflight REFUSED: " + (r.stdout + r.stderr).strip()); sys.exit(3)

def run_kind(kind, server):
    for s in shots:
        n = s["shot"]
        if kind == "video" and n > CFG["max_videos_per_script"]: break
        out = os.path.join(a.folder, "03_generate", kind + "s", f"shot-{n:02d}." + ("png" if kind == "image" else "mp4"))
        while True:
            r = sb("asset", a.job, kind, str(n), "start")
            if r.returncode in (3, 4, 5): break
            rec = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
            landed = [p for p in (out, out + ".part") if a.mode == "fixed" and os.path.exists(p) and ok_deep(p)]
            if landed:
                sb("asset", a.job, kind, str(n), "done", "--file", landed[0]); say(f"{kind} {n}: kept file made before a drop/crash"); break
            tgt = out + ".part" if a.mode == "fixed" else out
            if kind == "image":
                c = mock(server, "generate", "--prompt", f"STYLE[{s.get('style')}] {s.get('frame')}", "--out", tgt,
                         "--job", a.job, "--shot", str(n))
            else:
                jid = rec.get("job_id") if a.mode == "fixed" else None
                c = None
                if a.mode == "fixed" and not jid and (rec.get("drops") or rec.get("tries", 1) > 1 or rec.get("resume")):
                    h = mock(server, "jobs", "--job", a.job, "--shot", str(n))   # did a lost call start a job?
                    if h.returncode == 0 and json.loads(h.stdout)["jobs"]:
                        jid = json.loads(h.stdout)["jobs"][-1]; sb("asset", a.job, kind, str(n), "jobid", "--msg", jid)
                if not jid:
                    c = mock(server, "generate", "--image", out.replace("videos", "images").replace(".mp4", ".png"),
                             "--seconds", str(s["seconds"]), "--job", a.job, "--shot", str(n))
                    if c.returncode == 0:
                        jid = json.loads(c.stdout)["job_id"]
                        if a.mode == "fixed": sb("asset", a.job, kind, str(n), "jobid", "--msg", jid)
                if jid:
                    for _ in range(20):                        # poll every 15 s, up to 5 min
                        c = mock(server, "poll", "--id", jid, "--out", tgt)
                        if c.returncode != 0 or json.loads(c.stdout).get("status") == "ready": break
                        sleep(15)
            if c.returncode == 0:
                d = sb("asset", a.job, kind, str(n), "done", "--file", tgt)
                if d.returncode == 0: break
                rec = json.loads(sb("asset", a.job, kind, str(n), "check").stdout or "{}")
                sleep({1: 10, 2: 30}.get(rec.get("tries", 0), 0)); continue
            if c.returncode == DOWN and a.mode == "fixed":
                sb("asset", a.job, kind, str(n), "lost", "--msg", server)
                if not wait_reconnect(server): sys.exit(4)
                continue
            f = sb("asset", a.job, kind, str(n), "failed", "--msg", (c.stderr.strip() or "error")[:80])
            sleep(json.loads(f.stdout).get("retry_after_seconds", 0) if f.stdout.strip().startswith("{") else 0)

run_kind("image", CFG["image_tool"])
sb("stage", a.job, "videos", *(["--resume"] if a.mode == "fixed" else []))
run_kind("video", CFG["video_tool"])
# 4. package and push
for kind in ("images", "videos"):
    src = os.path.join(a.folder, "03_generate", kind)
    if os.path.isdir(src):
        os.makedirs(os.path.join(a.folder, "05_export", kind), exist_ok=True)
        for f in sorted(os.listdir(src)):
            n = int(f[5:7]); k = kind[:-1]
            if json.loads(sb("asset", a.job, k, str(n), "check").stdout or "{}").get("status") == "done":
                shutil.copy2(os.path.join(src, f), os.path.join(a.folder, "05_export", kind, f))
sb("render", a.job); sb("export", a.job)
if a.mode == "fixed":   # never push a board that fails QA (e.g. PDF cut off by a drop): re-export first
    for _ in range(5):
        q = json.loads(sb("qa", a.job).stdout)
        if q["score"] == 100: break
        if any("PDF" in x for x in q["failed"]):
            wait_reconnect("pdf"); sb("export", a.job)
        else: break
exp = os.path.join(a.folder, "05_export")
files = sorted(os.path.relpath(os.path.join(d, f), exp) for d, _, fs in os.walk(exp) for f in fs)
proj = os.path.basename(a.folder)
for dest in CFG["push_to"]:
    listed = None
    for rel in files:
        key = f"{dest}:{rel}"
        if a.mode == "fixed":
            if sb("asset", a.job, "push", key, "check").returncode == 0: continue
            if listed is None:
                while True:
                    l = mock(dest, "list", "--folder", proj)
                    if l.returncode == 0: listed = set(json.loads(l.stdout)["files"]); break
                    if not wait_reconnect(dest): sys.exit(4)
            if os.path.basename(rel) in listed:   # uploaded before a drop/crash: don't upload twice
                sb("asset", a.job, "push", key, "done", "--file", rel); continue
            while True:
                u = mock(dest, "upload", "--file", os.path.join(exp, rel), "--folder", proj)
                if u.returncode == 0:
                    sb("asset", a.job, "push", key, "done", "--file", rel); break
                if u.returncode == DOWN:
                    if not wait_reconnect(dest): sys.exit(4)
                    l = mock(dest, "list", "--folder", proj)   # did the lost call land anyway?
                    if l.returncode == 0 and os.path.basename(rel) in json.loads(l.stdout)["files"]:
                        sb("asset", a.job, "push", key, "done", "--file", rel); break
        else:   # spec: "same call loop rules (retry twice, then log)", no ledger for pushes
            for t in range(3):
                u = mock(dest, "upload", "--file", os.path.join(exp, rel), "--folder", proj)
                if u.returncode == 0: break
                sleep([10, 30, 0][t])
            else:
                sb("error", a.job, "push", f"{dest} {rel}: {u.stderr.strip()[:60]}")
sb("stage", a.job, "pushed", "--note", "pushed")
say("done")
