#!/usr/bin/env python3
"""50-script batch through the art director pipeline with mock tools and planned + random drops,
crashes mid-run, and resume. Usage: run_batch.py --mode spec|fixed --take K [--workdir DIR]
Prints one JSON score line. No network, no credits, never touches your real ~/.claude."""
import argparse, glob, json, os, re, shutil, subprocess, sys
T = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser(); ap.add_argument("--mode", required=True); ap.add_argument("--take", type=int, default=1)
ap.add_argument("--workdir", default="/tmp/art-director-stress"); a = ap.parse_args()
W = os.path.join(a.workdir, f"{a.mode}-take{a.take}"); shutil.rmtree(W, ignore_errors=True)
R, HOME, CD = W + "/root", W + "/home", W + "/chaos"
for d in (R, HOME + "/.claude", CD): os.makedirs(d)
# fixed = the current sb.py + asset-generator.md v2 behaviour; spec = the first version (legacy/sb_v1.py)
SB = os.path.join(T, "..", "..", "sb.py") if a.mode == "fixed" else os.path.join(T, "legacy", "sb_v1.py")
json.dump({"root": R, "words_per_second": 2.5, "image_tool": "flow", "video_tool": "video",
           "push_to": ["drive", "figma"], "max_images_per_script": 20, "max_videos_per_script": 10},
          open(HOME + "/.claude/storyboard-agent.json", "w"))
# Planned drops (same every take) + random drops (change with the take number)
plan = {"seed": a.take, "random_p": 0.02, "random_len": [1, 3], "events": [
    {"server": "flow", "at": 7, "ticks": 2, "mode": "drop"},
    {"server": "flow", "at": 40, "ticks": 2, "mode": "midwrite"},
    {"server": "flow", "at": 90, "ticks": 6, "mode": "drop"},        # long outage (> 3 tries)
    {"server": "flow", "at": 130, "ticks": 1, "mode": "lostreply"},
    {"server": "flow", "at": 150, "ticks": 0, "mode": "truncok"},
    {"server": "video", "at": 30, "ticks": 2, "mode": "drop"},
    {"server": "video", "at": 120, "ticks": 3, "mode": "drop"},
    {"server": "video", "at": 300, "ticks": 1, "mode": "lostreply"},
    {"server": "video", "at": 420, "ticks": 0, "mode": "truncok"},
    {"server": "drive", "at": 25, "ticks": 3, "mode": "drop"},
    {"server": "drive", "at": 150, "ticks": 1, "mode": "lostreply"},
    {"server": "drive", "at": 260, "ticks": 8, "mode": "drop"},      # long outage
    {"server": "figma", "at": 60, "ticks": 2, "mode": "drop"},
    {"server": "pdf", "at": 20, "ticks": 1, "mode": "drop"},
    {"server": "pdf", "at": 70, "ticks": 1, "mode": "midwrite"}]}
json.dump(plan, open(CD + "/plan.json", "w"))
env = dict(os.environ, HOME=HOME, CHAOS_DIR=CD, PATH=T + "/bin:" + os.environ["PATH"], TIME_SCALE="0",
           CRASH_AT="150,700,1300,1900")   # driver crashes right after these tool calls
def sb(*x): return subprocess.run(["python3", SB, "--root", R, *x], capture_output=True, text=True, env=env)
def py(*x): return subprocess.run(["python3", *x], capture_output=True, text=True, env=env)
sb("init")
first = json.loads(sb("split", T + "/scripts-50.txt").stdout)
again = json.loads(sb("split", T + "/scripts-50.txt").stdout)
expected = json.load(open(T + "/expected-50.json"))
jobs = [json.load(open(f)) for f in sorted(glob.glob(R + "/_queue/jobs/*.json"))]
split_bad = []
for e, j in zip(expected, jobs):
    if j["title"] != e["title"] or j["style"] != e["style"] or j["word_count"] != e["words"]:
        split_bad.append({"n": e["n"], "want": [e["title"], e["style"], e["words"]], "got": [j["title"], j["style"], j["word_count"]]})
qa1, issues, stuck, crashes = {}, [], [], 0
def drive(num, folder):
    return py(T + "/driver.py", "--mode", a.mode, "--sb", SB, "--root", R, "--job", str(num), "--folder", folder, "--mock", T + "/mockmcp.py").returncode
for j in jobs:
    n, f = str(j["num"]), j["folder"]
    sb("stage", n, "reference"); py(T + "/maker_mock.py", R + f"/_queue/jobs/{j['num']:02d}.json", f)
    sb("time", n); sb("stage", n, "timing"); sb("stage", n, "frames")
    for rnd in range(2):                      # director: send back once if under 100
        sb("render", n); sb("export", n)
        q = json.loads(sb("qa", n).stdout)
        if q["score"] == 100: break
        if a.mode == "fixed" and all("PDF" in x for x in q["failed"]):   # director 5b: a drop, not the maker
            for _ in range(10):
                if py(T + "/mockmcp.py", "pdf", "ping").returncode == 0: break
            sb("export", n); q = json.loads(sb("qa", n).stdout)
            if q["score"] == 100: break
    qa1[j["num"]] = q
    if q["score"] < 100:
        sb("stage", n, "issues", "--note", "; ".join(q["failed"])); issues.append(j["num"]); continue
    sb("stage", n, "board"); sb("stage", n, "review"); sb("stage", n, "approved", "--by-user")  # simulated "ok all"
    rc = drive(j["num"], f)
    while rc == 9:                            # crash: restart, resume from `sb next`
        crashes += 1
        for x in json.loads(sb("next").stdout):
            if x["stage"] in ("approved", "images", "videos"):
                jj = next(k for k in jobs if k["num"] == x["job"])
                rc2 = drive(jj["num"], jj["folder"])
                if rc2 == 9: break
        else:
            rc = 0
    # anything still not pushed after restarts is stuck
for x in json.loads(sb("next").stdout):
    if x["stage"] not in ("pushed", "issues"): stuck.append({"job": x["job"], "stage": x["stage"]})
# ---------- score ----------
deep = lambda p: subprocess.run(["python3", W + "/deep.py", p], capture_output=True).returncode == 0
open(W + "/deep.py", "w").write('''import sys
d=open(sys.argv[1],"rb").read(); p=sys.argv[1]
ok = (p.endswith(".png") and d.startswith(b"\\x89PNG") and d.endswith(b"IEND\\xaeB`\\x82")) or \\
     (p.endswith(".mp4") and b"ftyp" in d[:16] and b"moov" in d) or (p.endswith(".pdf") and b"%%EOF" in d[-64:]) or \\
     p.endswith((".html", ".svg"))
sys.exit(0 if ok else 1)''')
calls = [json.loads(l) for l in open(CD + "/calls.jsonl")]
gen = {}
for c in calls:   # every generate call that really produced something = credits spent
    if c["tool"] == "generate" and (c["result"].startswith("ok") or c["result"] == "fail:lostreply"):
        k = (c["server"], c["job"], c["shot"]); gen[k] = gen.get(k, 0) + 1
dup_gen = sum(v - 1 for v in gen.values() if v > 1)
exp_assets = ok_assets = corrupt_done = 0; missing = []
exp_up = ok_up = dup_up = 0; missing_up = []
for j in jobs:
    if j["num"] in issues: continue
    st = json.load(open(j["folder"] + "/state.json"))
    shots = json.load(open(j["folder"] + "/02_edit/shotlist.json"))["shots"]
    for kind, ext in (("image", "png"), ("video", "mp4")):
        for s in shots[: (10 if kind == "video" else 99)]:
            exp_assets += 1
            rec = st["assets"].get(f"{kind}:{s['shot']:02d}", {})
            p = j["folder"] + f"/05_export/{kind}s/shot-{s['shot']:02d}.{ext}"
            g = j["folder"] + f"/03_generate/{kind}s/shot-{s['shot']:02d}.{ext}"
            if rec.get("status") == "done" and os.path.exists(g) and not deep(g): corrupt_done += 1
            if rec.get("status") == "done" and os.path.exists(p) and deep(p): ok_assets += 1
            else:
                why = rec.get("status", "never started")
                if why == "done": why = "done but not delivered (job stuck)" if not os.path.exists(p) else "done but file broken"
                missing.append(f"#{j['num']} {kind} {s['shot']}: {why}")
    exp_files = sorted(os.path.relpath(os.path.join(d, x), j["folder"] + "/05_export")
                       for d, _, fs in os.walk(j["folder"] + "/05_export") for x in fs)
    for dest in ("drive", "figma"):
        sd = CD + f"/storage/{dest}/" + os.path.basename(j["folder"])
        have = os.listdir(sd) if os.path.isdir(sd) else []
        for rel in exp_files:
            exp_up += 1
            b = os.path.basename(rel)
            if b in have and deep(os.path.join(sd, b)): ok_up += 1
            else: missing_up.append(f"#{j['num']} {dest} {b}")
        dup_up += sum(1 for h in have if re.search(r" \(\d+\)\.", h))
leftover_tmp = glob.glob(R + "/**/*.tmp", recursive=True)
bad_json = [p for p in glob.glob(R + "/**/state.json", recursive=True) if not json.load(open(p))]
qa_final = {j["num"]: json.loads(sb("qa", str(j["num"])).stdout)["score"] for j in jobs}
rule = sum(qa_final.values()) / len(qa_final)
split_ok = (len(first["created"]) == 50 and not again["created"] and not split_bad)
res = {"mode": a.mode, "take": a.take, "jobs": len(jobs), "split_ok": split_ok, "split_bad": split_bad,
       "board_qa_avg": round(sum(q["score"] for q in qa1.values()) / len(qa1), 1),
       "final_qa_avg": round(rule, 1), "qa_below_100": {k: v for k, v in qa_final.items() if v < 100},
       "assets_expected": exp_assets, "assets_ok": ok_assets, "corrupt_accepted": corrupt_done,
       "uploads_expected": exp_up, "uploads_ok": ok_up, "duplicate_uploads": dup_up,
       "duplicate_generations": dup_gen, "crashes": crashes, "stuck_jobs": stuck, "issues_jobs": issues,
       "drops_hit": sum(1 for c in calls if c["result"].startswith("fail")), "tool_calls": len(calls),
       "tmp_left": len(leftover_tmp), "bad_state": len(bad_json),
       "resume_accuracy": round(100 * (ok_assets + ok_up - dup_up - dup_gen) / (exp_assets + exp_up), 1),
       "missing_count": len(missing), "missing_sample": missing[:8], "missing_upload_sample": missing_up[:6]}
json.dump(res, open(W + "/score.json", "w"), indent=1, ensure_ascii=False)
print(json.dumps(res, ensure_ascii=False))
