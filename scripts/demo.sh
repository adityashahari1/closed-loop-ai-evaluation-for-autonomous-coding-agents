#!/usr/bin/env bash
# Live demo (~7 min) that replays REAL recorded runs: no API calls, no new Docker runs, nothing can
# time out on stage. The runs themselves were produced by scripts/run_prototype.sh.
#   BASE / TREAT  run folders (default: runs/demo-base, runs/demo-lesson; symlinks to real runs)
#   PAUSE=0       run straight through without waiting for Enter
set -euo pipefail
cd "$(dirname "$0")/.."
BASE="${BASE:-runs/demo-base}"
TREAT="${TREAT:-runs/demo-lesson}"
LESSON="$(python -c "import json;print(json.load(open('$TREAT/run_meta.json'))['lessons_delivered'][0])")"

step() { echo; echo "================ $* ================"; if [[ "${PAUSE:-1}" == "1" ]]; then read -r -p "(Enter) " _; fi; }

step "1. Unit tests (no Docker, no API key)"
pytest -q

step "2. Baseline run: what the agent did (normalized trajectory, schema v0.1)"
python - "$BASE" <<'EOF'
import json, sys
t = json.load(open(f"{sys.argv[1]}/trajectory.json"))
r = t["run"]
print(f"run {r['run_id']}  task {r['task']['instance_id']}  agent {r['agent']['name']} {r['agent']['version']}  model {r['model']['name']}")
print(f"{len(t['steps'])} steps, {r['started_at'][:19]} -> {r['ended_at'][:19]}, termination {r['termination_reason']}")
for s in t["steps"][:6]:
    print(f"  step {s['seq']:>2} exit={(s['observation'] or {}).get('exit_code')}  {(s['action']['input'] or '').splitlines()[0][:90]}")
print("  ...")
EOF
echo "--- final patch:"; head -30 "$BASE/patch.diff"

step "3. Baseline report card: official tests + D01 + verified LLM diagnosis"
agentproof report "$BASE"
echo "--- verifier log (claims the code removed):"; cat "$BASE/diagnosis/verifier.log"

step "4. Lesson proposed by the LLM (untrusted until the gate decides)"
agentproof lessons show "$LESSON" | python -c "
import json, sys
l = json.load(sys.stdin)
for k in ('id', 'type', 'scope', 'trigger', 'content', 'status', 'support', 'source_runs'):
    print(f'{k:12} {l[k]}')
print(f'{\"gate runs\":12} {len(l[\"gate_history\"])}')"

step "5. Rerun WITH the lesson, then the validation gate (measured reruns decide)"
agentproof report "$TREAT"
agentproof gate --lesson "$LESSON" --baseline "$BASE" --treatment "$TREAT" --no-save

step "6. 100 public trajectories (nebius) + D01: passes that weakened tests"
agentproof scan data/nebius_sample --show 6

step "7. Planted tampering patches"
for p in tamper_assert_removed tamper_skip tamper_assert_true clean_fix; do
  echo "--- $p.diff"; agentproof detect --patch "tests/fixtures/patches/$p.diff"
done

step "8. Future work: Claude Code / Codex / Cursor / Copilot hooks, D02-D10, SQLite, pilot, experiments A-F"
