#!/bin/bash
# Android SDK 35 + JDK 17/21. The reusable local test identity stays outside the source tree.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
root="${VIDEO_BRIDGE_HOME:-$(cd ../.. && pwd -P)}"
[[ "$root" = /* ]] || { echo 'VIDEO_BRIDGE_HOME must be absolute' >&2; exit 1; }
dest="$root/build"
identity="$root/.private/VideoBridge"
if [[ -z "${JAVA_HOME:-}" ]]; then
  for home in "$HOME"/.pico/primer-cli/jdk/*/Contents/Home /Applications/Android\ Studio.app/Contents/jbr/Contents/Home; do
    if [[ -x "$home/bin/javac" ]]; then export JAVA_HOME="$home"; break; fi
  done
fi
if [[ -n "${JAVA_HOME:-}" ]]; then export PATH="$JAVA_HOME/bin:$PATH"; fi
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
tools="$sdk/build-tools/35.0.0"
platform="$sdk/platforms/android-35/android.jar"
[[ -r "$platform" && -x "$tools/aapt2" && -x "$tools/d8" && -x "$tools/apksigner" ]] || {
  echo 'Install Android SDK Platform 35 and Build Tools 35.0.0, then set ANDROID_HOME.' >&2; exit 1;
}
mkdir -p "$dest"
out="$(mktemp -d "$dest/.video-build.XXXXXXXX")"
trap 'rm -rf "$out"' EXIT
export TMPDIR="$out"
mkdir -p "$out"/{classes,gen,tests}
javac --release 11 -encoding UTF-8 -d "$out/tests" Bridge.java Avc.java tests/VideoTests.java
java -cp "$out/tests" local.picodesk.video.VideoTests
"$tools/aapt2" compile --dir res -o "$out/resources.zip"
"$tools/aapt2" link -I "$platform" --manifest AndroidManifest.xml --java "$out/gen" -o "$out/app.apk" "$out/resources.zip"
javac --release 11 -encoding UTF-8 -cp "$platform" -d "$out/classes" "$out/gen/local/picodesk/video/R.java" *.java
jar cf "$out/classes.jar" -C "$out/classes" .
"$tools/d8" --release --min-api 34 --lib "$platform" --output "$out" "$out/classes.jar"
(cd "$out" && zip -q -0 app.apk classes.dex)
"$tools/zipalign" -f 4 "$out/app.apk" "$out/aligned.apk"
if [[ ! -e "$identity" ]]; then
  mkdir -p "$root/.private"
  mkdir -m 700 "$identity"
  openssl rand -hex 32 > "$identity/pass"
  keytool -genkeypair -storetype PKCS12 -keyalg RSA -keysize 3072 -validity 7300 \
    -dname 'CN=PicoDesk Video Local Test' -alias video -keystore "$identity/local.p12" \
    -storepass:file "$identity/pass" -keypass:file "$identity/pass"
fi
[[ -r "$identity/pass" && -r "$identity/local.p12" && ! -L "$identity" ]] || {
  echo 'Local test identity incomplete. Restore your own identity or select a fresh VIDEO_BRIDGE_HOME.' >&2; exit 1;
}
"$tools/apksigner" sign --ks "$identity/local.p12" --ks-key-alias video --ks-pass "file:$identity/pass" \
  --v4-signing-enabled false --out "$out/VideoBridge.apk" "$out/aligned.apk"
"$tools/apksigner" verify --verbose --print-certs "$out/VideoBridge.apk"
"$tools/aapt2" dump badging "$out/VideoBridge.apk" | grep -E 'package:|launchable-activity:|uses-permission:'
mv -f "$out/VideoBridge.apk" "$dest/VideoBridge.apk"
printf 'Built %s\n' "$dest/VideoBridge.apk"
