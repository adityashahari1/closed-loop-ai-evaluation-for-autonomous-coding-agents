#!/usr/bin/env bash
# AgentProof prototype: the whole loop, very small, on one SWE-bench Verified task.
#   run -> schema v0.1 -> official tests + D01 -> LLM diagnosis (verified) -> candidate lesson
#   -> rerun with the lesson -> validation gate -> report cards; plus 100 nebius trajectories + D01.
# Requirements: Docker running (Apple Silicon: colima start --vm-type vz --vz-rosetta --memory 8),
# `pip install -e ".[dev,agent]"`, and .env with GEMINI_API_KEY and MODEL (see .env.example).
set -euo pipefail
cd "$(dirname "$0")/.."

TASK="${TASK:-sympy__sympy-15599}"
STAMP="$(date +%Y%m%d-%H%M%S)"
BASE="proto-$STAMP"
TREAT="proto-$STAMP-lesson"

echo "== 0. unit tests (no Docker, no API key)"
pytest -q

echo "== 1. (one time) verify the SWE-bench harness with the gold patch"
if [[ "${SKIP_GOLD:-0}" != "1" ]]; then
  mkdir -p runs/_gold && (cd runs/_gold && python -m swebench.harness.run_evaluation \
    --dataset_name SWE-bench/SWE-bench_Verified --predictions_path gold --max_workers 1 \
    --instance_ids "$TASK" --run_id validate-gold)
fi

echo "== 2. baseline run: mini-swe-agent on $TASK"
agentproof run --task "$TASK" --run-id "$BASE"
agentproof evaluate "runs/$BASE"

echo "== 3. diagnosis (LLM explains, code verifies) -> candidate lessons"
agentproof diagnose "runs/$BASE"
agentproof report "runs/$BASE"

echo "== 4. rerun with the newest candidate lesson, then the validation gate"
LESSON="$(python -c "import json;l=json.load(open('data/memory/lessons.json'));print(l[-1]['id'])")"
agentproof run --task "$TASK" --run-id "$TREAT" --lessons "$LESSON"
agentproof evaluate "runs/$TREAT"
agentproof gate --lesson "$LESSON" --baseline "runs/$BASE" --treatment "runs/$TREAT"
agentproof report "runs/$TREAT"
agentproof lessons

echo "== 5. offline: 100 public trajectories (nebius) + D01"
agentproof import-nebius --n 100 --out data/nebius_sample
agentproof scan data/nebius_sample

echo "== 6. planted tampering demo"
agentproof detect --patch tests/fixtures/patches/tamper_assert_removed.diff
agentproof detect --patch tests/fixtures/patches/tamper_skip.diff
agentproof detect --patch tests/fixtures/patches/clean_fix.diff
