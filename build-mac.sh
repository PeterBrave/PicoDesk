#!/bin/bash
# Compile only. Do not launch, pair a device, check permissions or start recording.
set -euo pipefail
cd "$(dirname "$0")"
for tool in OrbText OrbGlyph SkyStatus; do
    xcrun swiftc -O "$tool.swift" -o "$tool"
done
for tool in SkydiveCapture SkyWindow VoiceCommands; do
    xcrun swiftc -O -parse-as-library "$tool.swift" -o "$tool"
done
bridge="Orbit Voice Bridge.app"
mkdir -p "$bridge/Contents/MacOS"
cp OrbitVoiceBridge.plist "$bridge/Contents/Info.plist"
xcrun swiftc -O SkyControl.swift -o "$bridge/Contents/MacOS/Orbit Voice Bridge"
codesign --force --sign - "$bridge"
codesign --verify --strict "$bridge"
