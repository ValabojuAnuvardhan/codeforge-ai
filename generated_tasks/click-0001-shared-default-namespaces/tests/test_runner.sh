#!/bin/bash
set -u
mkdir -p /logs/verifier
cd /app
python -m pytest -q /tests/feature_tests /tests/regression_tests
status=$?
if [ "$status" -eq 0 ]; then
    printf '1.0\n' > /logs/verifier/reward.txt
else
    printf '0.0\n' > /logs/verifier/reward.txt
fi
exit 0
