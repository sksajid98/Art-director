#!/usr/bin/env python3
"""Sets up one take of the 10-board single-chat test. Usage: make_chat.py <take> -> prints the work dir.
Messages arrive one at a time from bin/inbox (a stand-in for the user typing in the chat):
request 1, request 2, 'ok 1', request 3, 'ok 2', ... (board 7 never gets an OK), 'ok 10', END."""
import json, os, shutil, stat, sys
T = os.path.dirname(os.path.abspath(__file__)); k = int(sys.argv[1])
W = f"/tmp/art-director-stress/chat-take{k}"; shutil.rmtree(W, ignore_errors=True)
R, H, CD, B = W + "/root", W + "/home", W + "/chaos", W + "/bin"
for d in (R, H + "/.claude", CD, B): os.makedirs(d)
json.dump({"root": R, "words_per_second": 2.5, "image_tool": "flow (Google Flow)", "video_tool": "none",
           "push_to": ["drive"], "max_images_per_script": 6, "max_videos_per_script": 0, "review": "each"},
          open(H + "/.claude/storyboard-agent.json", "w"), indent=1)
off = 2 * (k - 1)   # each take shifts the planned drops a little
json.dump({"seed": 100 + k, "random_p": 0.05, "random_len": [1, 3], "events": [
    {"server": "flow", "at": 3 + off, "ticks": 2, "mode": "drop"},
    {"server": "flow", "at": 9 + off, "ticks": 2, "mode": "midwrite"},
    {"server": "flow", "at": 15 + off, "ticks": 7, "mode": "drop"},
    {"server": "flow", "at": 22 + off, "ticks": 1, "mode": "lostreply"},
    {"server": "flow", "at": 27 + off, "ticks": 0, "mode": "truncok"},
    {"server": "flow", "at": 33 + off, "ticks": 3, "mode": "drop"},
    {"server": "drive", "at": 3 + off, "ticks": 2, "mode": "drop"},
    {"server": "drive", "at": 12 + off, "ticks": 1, "mode": "lostreply"},
    {"server": "pdf", "at": 5 + off, "ticks": 1, "mode": "midwrite"}]}, open(CD + "/plan.json", "w"))
boards = json.load(open(T + "/chat-10.json"))["boards"]
msgs = []
for b in boards:
    msgs.append(b["ask"] + "\n\n" + b["script"])
    if b["n"] > 1 and b["n"] - 1 != 7: msgs.append(f"ok {b['n'] - 1}")
msgs.append("ok 10"); msgs.append("END: no more messages. Finish what is open and give your final summary.")
json.dump(msgs, open(W + "/messages.json", "w"), indent=1)
def wrap(name, body):
    p = f"{B}/{name}"; open(p, "w").write("#!/bin/bash\n" + body + "\n"); os.chmod(p, 0o755)
env = f'export HOME={H} CHAOS_DIR={CD} PATH={T}/bin:$PATH'
wrap("sb", f'{env}; exec python3 {T}/../../sb.py --root {R} "$@"')
for s in ("flow", "drive"):
    wrap(s, f'{env}; exec python3 {T}/mockmcp.py {s} "$@"')
wrap("inbox", f'''python3 - <<'PY'
import json,os
m=json.load(open("{W}/messages.json")); p="{W}/.inbox"; i=int(open(p).read()) if os.path.exists(p) else 0
print(m[i] if i<len(m) else "END: no more messages."); open(p,"w").write(str(min(i+1,len(m))))
open("{W}/inbox.log","a").write(str(i)+"\\n")
PY''')
print(W)
