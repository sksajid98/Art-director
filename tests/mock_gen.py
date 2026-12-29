# Stands in for asset-generator + an image MCP. Fails shot 2 once to test retries.
# With CRASH_AFTER=n it stops (like a crash) after n images, to test resume.
import json, os, subprocess, sys
sb, root, num, folder = sys.argv[1:5]
crash_after = int(os.environ.get("CRASH_AFTER", "0"))
def sbr(*a): return subprocess.run(["python3", sb, "--root", root, *a], capture_output=True, text=True)
shots = json.load(open(os.path.join(folder, "02_edit/shotlist.json")))["shots"]
made = 0
for s in shots:
    n = s["shot"]
    while True:
        r = sbr("asset", num, "image", str(n), "start")
        if r.returncode == 3: break            # already done: resume skips it
        if r.returncode in (4, 5): print("stop", r.stdout); break
        flag = os.path.join(os.environ["FLAGDIR"], f"{num}-{n}")
        if n == 2 and not os.path.exists(flag):
            open(flag, "w").close()
            sbr("asset", num, "image", str(n), "failed", "--msg", "mock timeout")
            continue
        out = os.path.join(folder, "03_generate/images", f"shot-{n:02d}.png")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, "wb").write(b"\x89PNG\r\n\x1a\n" + bytes(2000))
        sbr("asset", num, "image", str(n), "done", "--file", out)
        made += 1
        break
    if crash_after and made >= crash_after: sys.exit(9)
