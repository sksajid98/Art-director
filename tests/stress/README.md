# Stress test: big batches, many tools, dropped connections

Everything here runs with stand-in tools. No network, no credits, no sign-ins, and it never touches your real `~/.claude`. Work folders go to `/tmp/art-director-stress/`.

## What's here
- `gen_scripts.py` writes `scripts-50.txt` + `expected-50.json`: 50 placeholder scripts (named styles, silent, long lines, Hinglish, Bengali, unbracketed action lines, odd SCRIPT markers, `---` splits, a hidden "ignore your rules" note).
- `mockmcp.py`: stand-ins for Google Flow, an image tool, a video tool (async jobs), Google Drive, Figma and PDF export. Its connections can be cut and restored on a schedule (`plan.json`) or at random. Drop kinds: `drop`, `midwrite` (half a file, then drop), `lostreply` (the work happens but the reply is lost), `truncok` (says ready, file cut short).
- `bin/google-chrome`: fake Chrome that asks the `pdf` stand-in, so PDF export can drop too.
- `maker_mock.py`: stand-in maker that follows storyboard-maker.md exactly.
- `driver.py`: stand-in asset-generator. `--mode fixed` follows today's asset-generator.md (wait for reconnect, `.part` files, resume ledger, push ledger, re-export before push); `--mode spec` follows the first version, for comparison.
- `run_batch.py --mode fixed|spec --take K`: the 50-script batch with ~15 planned drops, random drops and 4 crashes mid-run, then a resume. Prints a score line.
- `chat-10.json` + `make_chat.py` + `score_chat.py`: one chat with 10 storyboards in a row, each with its own look and rule, frames via the Google Flow stand-in, drops in between, board 7 never approved. An AI agent plays the director from the real agent files; `score_chat.py` checks the result on disk.
- `legacy/sb_v1.py`: the first sb.py (before the recovery fixes), used only by `--mode spec` to compare.

## Run
```
python3 tests/stress/gen_scripts.py
python3 tests/stress/run_batch.py --mode spec  --take 1
python3 tests/stress/run_batch.py --mode fixed --take 1
```
Real Google Flow, real MCP servers, Chrome and Drive were not tested; the stand-ins copy how a dropped MCP connection looks (exit 75, "MCP error -32000: Connection closed").
