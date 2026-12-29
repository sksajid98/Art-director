#!/usr/bin/env python3
"""Stand-in for several MCP servers/plugins, with connections you can cut and restore.
No network, no credits. Servers: flow (Google Flow stand-in), image, video (async jobs),
drive, figma (file storage), pdf (used by the fake Chrome). Usage:
  mockmcp.py <server> ping
  mockmcp.py flow|image generate --prompt P --out FILE [--job N --shot S]
  mockmcp.py video generate --image FILE --seconds S [--job N --shot S]   -> {"job_id": ..}
  mockmcp.py video poll --id ID --out FILE        mockmcp.py video jobs --job N --shot S
  mockmcp.py drive|figma upload --file F --folder D      mockmcp.py drive|figma list --folder D
  mockmcp.py pdf render --out FILE
  mockmcp.py ctl down <server> <ticks> | ctl up <server>     (chaos control, not a tool call)
Chaos plan: $CHAOS_DIR/plan.json  {"seed":1,"random_p":0.03,"random_len":[1,4],
  "events":[{"server":"flow","at":5,"ticks":2,"mode":"drop|midwrite|lostreply"}]}
A dropped server fails every call (exit 75, 'not connected') until its down ticks run out;
each call to it while down uses one tick. 'midwrite' writes half a file, then drops.
'truncok' says ready but the file is cut short.
'lostreply' does the work (file written / upload stored) but the reply is lost in the drop."""
import fcntl, json, os, random, shutil, sys, time
CD = os.environ.get("CHAOS_DIR") or sys.exit("CHAOS_DIR not set")
os.makedirs(CD, exist_ok=True)
args = sys.argv[1:]
def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default

def png(n=4000, seed=0):  # complete PNG-shaped file: signature ... IEND
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + bytes([(seed + i) % 251 for i in range(n)]) + b"\x00\x00\x00\x00IEND\xaeB`\x82"
def mp4(n=6000):
    return b"\x00\x00\x00\x18ftypmp42" + bytes(n) + b"\x00\x00\x00\x08moov"
def pdf():
    return b"%PDF-1.4\n" + b"%" * 3000 + b"\n%%EOF\n"

with open(os.path.join(CD, ".lock"), "w") as lk:
    fcntl.flock(lk, fcntl.LOCK_EX)
    sp, pp = os.path.join(CD, "state.json"), os.path.join(CD, "plan.json")
    st = json.load(open(sp)) if os.path.exists(sp) else {"calls": {}, "down": {}, "jobs": {}, "global": 0}
    plan = json.load(open(pp)) if os.path.exists(pp) else {}
    def save(): json.dump(st, open(sp, "w"))
    if args[0] == "ctl":
        if args[1] == "down": st["down"][args[2]] = int(args[3])
        else: st["down"][args[2]] = 0
        save(); print("ok"); sys.exit(0)
    server, tool = args[0], args[1]
    n = st["calls"].get(server, 0) + 1
    st["calls"][server] = n
    st["global"] += 1
    rng = random.Random(f"{plan.get('seed', 0)}-{server}-{n}")
    rec = {"g": st["global"], "server": server, "n": n, "tool": tool, "job": opt("--job"), "shot": opt("--shot"),
           "prompt": opt("--prompt"), "out": opt("--out"), "file": opt("--file"), "folder": opt("--folder")}
    fail, partial = None, False
    if st["down"].get(server, 0) > 0:
        st["down"][server] -= 1; fail = "down"
    else:
        for e in plan.get("events", []):
            if e["server"] == server and e["at"] == n:
                if e.get("mode") == "truncok":      # download cut short, but the tool says "ready"
                    partial = True; continue
                st["down"][server] = e["ticks"] - 1; fail = e.get("mode", "drop")
                partial = fail == "midwrite"
        if not fail and tool != "ping" and rng.random() < plan.get("random_p", 0):
            lo, hi = plan.get("random_len", [1, 3]); t = rng.randint(lo, hi)
            st["down"][server] = t - 1; fail = "random"
    lostreply = fail == "lostreply"   # the work happens, but the reply is lost in the drop
    rec["result"] = "fail:" + fail if fail else ("ok:truncated" if partial else "ok")
    # do the work (or the half-work for midwrite) while holding the lock: one call at a time
    result = {}
    if (not fail or partial or lostreply) and tool in ("generate", "render", "poll") and opt("--out"):
        o = opt("--out"); os.makedirs(os.path.dirname(os.path.abspath(o)), exist_ok=True)
        data = {"flow": png, "image": png, "pdf": lambda: pdf(), "video": lambda: mp4()}[server]() \
            if server != "flow" else png(seed=n)
        if partial: data = data[: len(data) // 2]
        if server == "video" and tool == "poll" and not (partial and fail):
            j = st["jobs"].get(opt("--id"))
            if not j: rec["result"] = fail = "unknown_job"
            elif j["polls"] < 1: j["polls"] += 1; result = {"status": "running"}; data = None
        if data is not None and fail != "unknown_job":
            with open(o, "wb") as f: f.write(data)
            result = result or {"status": "ready", "file": o, "bytes": len(data)}
    if not fail or lostreply:
        if server == "video" and tool == "generate":
            jid = f"vid-{st['global']}"; st["jobs"][jid] = {"polls": 0, "job": opt("--job"), "shot": opt("--shot")}
            result = {"job_id": jid}; rec["job_id"] = jid
        elif tool == "upload":
            d = os.path.join(CD, "storage", server, opt("--folder")); os.makedirs(d, exist_ok=True)
            base, ext = os.path.splitext(os.path.basename(opt("--file"))); name, k = base + ext, 1
            while os.path.exists(os.path.join(d, name)):   # like Drive: same name twice = two files
                name = f"{base} ({k}){ext}"; k += 1
            shutil.copy2(opt("--file"), os.path.join(d, name)); result = {"uploaded": name}
        elif tool == "list":
            d = os.path.join(CD, "storage", server, opt("--folder"))
            result = {"files": sorted(os.listdir(d)) if os.path.isdir(d) else []}
        elif tool == "jobs":   # list jobs already started for a shot (like a tool's history page)
            result = {"jobs": [k for k, v in st["jobs"].items() if v["job"] == opt("--job") and v["shot"] == opt("--shot")]}
        elif tool == "ping":
            result = {"status": "connected"}
    with open(os.path.join(CD, "calls.jsonl"), "a") as f: f.write(json.dumps(rec) + "\n")
    save()
if fail:
    print(f"MCP error -32000: Connection closed: server '{server}' not connected", file=sys.stderr); sys.exit(75)
print(json.dumps(result))
