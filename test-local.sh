#!/bin/bash
# Run after build-mac.sh. The feed suite binds only an OS-assigned loopback port.
set -euo pipefail
cd "$(dirname "$0")"
for suite in inputpipe preview speed sky caption feed; do
    printf '\n%s\n' "$suite"
    python3 -B "tests/${suite}_test.py"
done
node tests/controller_test.cjs
node tests/cast_test.cjs
./VoiceCommands --self-test
