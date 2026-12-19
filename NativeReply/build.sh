#!/bin/bash
# Build with the Android SDK + JDK only. A private local signing key is generated per build.
set -euo pipefail
cd "$(dirname "$0")"
: "${JAVA_HOME:?Set JAVA_HOME to a JDK 21 installation}"
export PATH="$JAVA_HOME/bin:$PATH"
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
platform="$sdk/platforms/android-35/android.jar"
tools="$sdk/build-tools/35.0.0"
out="$(mktemp -d "$PWD/.build.XXXXXXXX")"
trap 'rm -rf "$out"' EXIT
export TMPDIR="$out"
mkdir -p "$out/classes"
"$tools/aapt2" compile --dir res -o "$out/resources.zip"
"$tools/aapt2" link -I "$platform" --manifest AndroidManifest.xml -o "$out/app.apk" "$out/resources.zip"
javac --release 8 -encoding UTF-8 -classpath "$platform" -d "$out/classes" MainActivity.java
jar cf "$out/classes.jar" -C "$out/classes" .
"$tools/d8" --release --min-api 28 --lib "$platform" --output "$out" "$out/classes.jar"
(cd "$out" && zip -q -0 app.apk classes.dex)
"$tools/zipalign" -f 4 "$out/app.apk" "$out/aligned.apk"
export SIGNPW="$(openssl rand -hex 25)"
keytool -genkeypair -keyalg RSA -keysize 2048 -validity 3650 -dname 'CN=Native Reply Local' -alias local -keystore "$out/only-this-build.p12" -storepass:env SIGNPW -keypass:env SIGNPW
"$tools/apksigner" sign --ks "$out/only-this-build.p12" --ks-pass env:SIGNPW --v4-signing-enabled false --out "$out/NativeReply.apk" "$out/aligned.apk"
"$tools/apksigner" verify --verbose "$out/NativeReply.apk"
"$tools/aapt2" dump badging "$out/NativeReply.apk" | grep -E 'package:|application-label:|launchable-activity:|uses-permission:'
cp "$out/NativeReply.apk" NativeReply.apk
