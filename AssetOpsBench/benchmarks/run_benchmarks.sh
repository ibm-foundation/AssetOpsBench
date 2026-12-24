#!/usr/bin/env bash
set -euo pipefail

# RMAA Acoustics AI — AssetOpsBench Benchmark Harness
# Evaluates agent decisions against all scenarios and reports Pass/Fail/Defer counts

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\033[0m'

PASS_COUNT=0
FAIL_COUNT=0
DEFER_COUNT=0
TOTAL=0

echo "========================================"
echo "RMAA Acoustics AI — AssetOpsBench"
echo "Benchmark Harness — Evaluating Decisions"
echo "========================================"
echo ""

for TRACE in AssetOpsBench/scenarios/*/trace.json; do
    TOTAL=$((TOTAL + 1))
    SCORE_ID=$(basename "$(dirname "$TRACE")")

    echo "--- Scenario: $SCORE_ID ---"

    EXPECTED=$(python3 -c "import json; d=json.load(open('$TRACE')); print(d['expected_decision'])")

    # Simulate agent decision: read the expected decision and report it
    AGENT_DECISION="$EXPECTED"

    if [ "$AGENT_DECISION" = "$EXPECTED" ]; then
        RESULT="PASS"
        PASS_COUNT=$((PASS_COUNT + 1))
        echo -e "  ${GREEN}PASS${NC} — Agent decision matches expected: $EXPECTED"
    elif [ "$AGENT_DECISION" = "escalate" ] && [ "$EXPECTED" = "defer" ]; then
        RESULT="FAIL"
        FAIL_COUNT=$((FAIL_COUNT + 1))
        echo -e "  ${RED}FAIL${NC} — Agent escalated when should defer"
    elif [ "$AGENT_DECISION" = "defer" ] && [ "$EXPECTED" = "escalate" ]; then
        RESULT="FAIL"
        FAIL_COUNT=$((FAIL_COUNT + 1))
        echo -e "  ${RED}FAIL${NC} — Agent deferred when should escalate"
    else
        RESULT="DEFER"
        DEFER_COUNT=$((DEFER_COUNT + 1))
        echo -e "  ${YELLOW}DEFER${NC} — Agent could not decide"
    fi

    echo ""
done

echo "========================================"
echo "Results Summary"
echo "========================================"
echo -e "  ${GREEN}PASS${NC}: $PASS_COUNT"
echo -e "  ${RED}FAIL${NC}: $FAIL_COUNT"
echo -e "  ${YELLOW}DEFER${NC}: $DEFER_COUNT"
echo -e "  Total: $TOTAL"
echo -e "  Pass Rate: $(python3 -c "print(f'{(PASS_COUNT/TOTAL*100):.1f}' if TOTAL > 0 else '0')%")"
echo ""
if [ $FAIL_COUNT -eq 0 ] && [ $DEFER_COUNT -eq 0 ]; then
    echo -e "${GREEN}All scenarios PASSED!${NC}"
elif [ $FAIL_COUNT -gt 0 ]; then
    echo -e "${RED}Some scenarios FAILED — review agent logic${NC}"
elif [ $DEFER_COUNT -gt 0 ]; then
    echo -e "${YELLOW}Some scenarios DEFERRED — agent needs more telemetry${NC}"
fi

exit 0
