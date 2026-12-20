#!/bin/bash
# Compile only. Do not launch, pair a device, check permissions or start recording.
set -euo pipefail
cd "$(dirname "$0")"
mode="${1:-full}"
[[ "$mode" = full || "$mode" = --orbit ]] || exit 2
for tool in OrbText OrbGlyph SkyStatus SkydiveCapture SkyWindow; do
    if [[ "$mode" = --orbit && -x "$tool" && ! "$tool.swift" -nt "$tool" ]]; then continue; fi
    case "$tool" in
        SkydiveCapture|SkyWindow) xcrun swiftc -O -parse-as-library "$tool.swift" -o "$tool" ;;
        *) xcrun swiftc -O "$tool.swift" -o "$tool" ;;
    esac
done
bridge="Orbit Voice Bridge.app"
binary="$bridge/Contents/MacOS/Orbit Voice Bridge"
if [[ "$mode" = full || ! -x "$binary" || SkyControl.swift -nt "$binary" || OrbitVoiceBridge.plist -nt "$binary" ]]; then
    mkdir -p "$bridge/Contents/MacOS"
    cp OrbitVoiceBridge.plist "$bridge/Contents/Info.plist"
    xcrun swiftc -O SkyControl.swift -o "$binary"
    codesign --force --sign - "$bridge"
fi
codesign --verify --strict "$bridge"
# Dictation requires newer Speech frameworks than the overlay and caption path.
if [[ "$mode" = full || ! -x VoiceCommands || VoiceCommands.swift -nt VoiceCommands ]]; then
    if ! xcrun swiftc -O -parse-as-library VoiceCommands.swift -o VoiceCommands; then
        [[ "$mode" = --orbit && ! -e VoiceCommands ]] || exit 1
        echo '本地口令组件未能编译，仍可使用悬浮、字幕和按钮。' >&2
    fi
fi
