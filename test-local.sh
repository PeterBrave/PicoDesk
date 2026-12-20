#!/bin/bash
# Run after build-mac.sh. The feed suite binds only an OS-assigned loopback port.
set -euo pipefail
cd "$(dirname "$0")"
for suite in inputpipe preview speed validation sky caption caption_lifecycle feed stream video_input; do
    printf '\n%s\n' "$suite"
    python3 -B "tests/${suite}_test.py"
done
node tests/controller_test.cjs
node tests/stream_test.cjs
node tests/cast_test.cjs
node tests/pause_test.cjs
./VoiceCommands --self-test

if python3 -B -c 'import spatialmap; raise SystemExit(not spatialmap.available)'; then python3 -B tests/homography_test.py; fi
