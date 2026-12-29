# Storyboard agent team for Claude Code

[![Watch the 37-second explainer](media/art-director-explainer-poster.png)](media/art-director-explainer.mp4)

▶ [Watch the 37-second explainer (MP4)](media/art-director-explainer.mp4)

![How Art Director works](media/art-director-workflow.png)

## Workflow
```mermaid
flowchart TD
    A[You paste up to 10 scripts] --> H{{HEAD: storyboard-director}}
    H -->|preflight + resume| N[sb.py next]
    H --> S[script-splitter<br/>sb.py split: 1 job + folder per script]
    S --> M[storyboard-maker<br/>reference study, shots.json, cartoon frames]
    M --> F[sb.py time / render / export<br/>fixed timing maths, 3-column board, PDF]
    F --> Q{sb.py qa<br/>10 checks}
    Q -->|under 100: fix, max 2 rounds| M
    Q -->|100| R[Show board to you<br/>stage: review]
    R -->|head starts next board, no waiting| M
    R -->|you say ok N| G[asset-generator]
    R -->|you ask for changes| M
    G --> P{Tool preflight<br/>connected? approved? under cap?}
    P -->|no| E[Log error, stop that job, tell you]
    P -->|yes| L[Each shot: start, call MCP, check file, done<br/>fail: retry after 10 s, 30 s, then mark failed]
    L --> X[Copy to 05_export, rebuild board with real images]
    X --> U[Upload to your chosen tools]
    U --> D[stage: pushed 100%]
    D --> Y[Head adds max 5 style lines<br/>to _memory/style-reference.md]
```

## Why it gives the same result every run
Ideas from public Claude Code orchestrator projects (for example cc10x): keep state on disk, let only the head move a job forward, check with a separate checker, and resume from the state file after a crash. Here that is `sb.py`:
- **Fixed half in code:** folders, shot timing (2.5 words/sec, rounded up to 0.5 s, minimum 1.5 s), the 3-column board, PDF export, the 10-point score and the progress file are all code. Same input gives the same files, byte for byte.
- **Gates it refuses to skip:** no images before your OK, no OK before QA, no going backwards without `--redo`.
- **Resume:** every job has `state.json`. Close the terminal or crash mid-run and `sb.py next` shows where each job stopped; finished shots are skipped, never paid for twice.
- **Every MCP call is logged:** start, done (file checked to be a real image or video) or failed with the error. Retries after 10 s and 30 s, then marked failed. Credits, payment, sign-in or "not allowed" errors are never retried. No silent skips.
- **Caps:** max images and videos per script, from the config.

## Tested here (Dec 29)
Dry run with 3 sample scripts, mock image tool and a fake PDF exporter, 3 separate runs:
- All 3 boards scored 100/100; all 53 output files identical across the 3 runs.
- Crash after 2 images, then resume: no duplicates, picked up at shot 3.
- Forced tool failure on shot 2: retried and finished (2 tries logged).
- 3 failures in a row: stopped and marked failed. Fake image file: rejected. Cap: enforced.
- Images before your OK: refused. Approve without your word: refused.
- Fixed 4 bugs the runs found (super lines counted as speech, a gate that let images through, duplicate product name in folder names, a crash instead of a logged error when PDF export can't start).

**Not tested here:** real image/video MCPs, real Chrome PDF export, ffmpeg on your reference videos, and the agents' own creative steps. Run `bash tests/dryrun.sh 1` on your Mac to repeat the test there (sandboxed, doesn't touch your real setup), then do one real script before a batch of 10.

## Agents
- **storyboard-director (head):** setup questions once, runs the loop, checks every result with `sb.py qa`, asks for your OK, never waits idle.
- **script-splitter:** saves your batch word for word, runs `sb.py split`, checks nothing was merged or dropped.
- **storyboard-maker:** reference study (ffmpeg frames), `shots.json`, cartoon SVG frames, image prompts. Uses your own frames when you give them.
- **asset-generator:** only the image/video tools you picked; one call loop with retries and the ledger; uploads to your chosen tools.

## Folders
```
~/Storyboards/
  _queue/QUEUE.md  _queue/log.md  _queue/jobs/  _queue/inbox/  _memory/style-reference.md
  01-<project>/ 01_reference  02_edit  03_generate  04_download  05_export  STATUS.md  state.json
```

## Install (once)
1. Terminal in this folder: `bash install.sh` (copies 4 agents, sb.py, config; does not touch your settings).
2. Optional, for reference videos: `brew install ffmpeg`
3. `cd ~/Storyboards && claude --agent storyboard-director`. First run: pick your image, video and storage tools; it prints their permission lines.
4. Open `permissions-snippet.json`, fill in YOURNAME and those server names, paste into `~/.claude/settings.json`. That is the one-time access.

Script format:
```
SCRIPT 1: Liver's Resignation Letter
Product: Liver Care Juice
Reference: ~/Downloads/ref1.mp4
Frames: ~/Desktop/shot-01.png
Style: clay motion        (optional; leave out for your house style)
LIVER: Dear Boss, I quit.
SUPER: 30 ml, twice a day
VO: Give your liver a reason to stay.
```

## Style rule
Every board uses your house format (3 columns, cartoon look, saved style notes) without asking. It only changes the frame style when a script names one, like clay motion. It does not search online unless you name sites.

## What still asks you (on purpose)
- Your OK on each board before images and videos, because that spends credits.
- Credits used up, or a job going past the caps in `~/.claude/storyboard-agent.json`.
- Website sign-ins, payments, terms, "I am human" checks.
- Deleting or moving files, installing software.

## Never touched
Your skills, CLAUDE.md, the agent files and settings.json (denied in the permissions). Only short style notes go to `_memory/style-reference.md`.

## Honest note
Code-checked steps come out the same every time. The creative steps (frames, image quality) can still vary; QA catches missing words, wrong timing, missing frames and empty cells, but not whether a drawing is good. That part is your OK step.
