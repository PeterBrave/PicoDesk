#!/bin/bash
# Android overlay build. No Gradle or PICO runtime libraries.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
case "${1:-}" in
  "") sign=yes ;;
  --unsigned) sign=no ;;
  *) echo 'Usage: bash OrbitAndroid/build.sh [--unsigned]' >&2; exit 2 ;;
esac
: "${JAVA_HOME:?Set JAVA_HOME to a JDK 21 installation}"
export PATH="$JAVA_HOME/bin:$PATH"
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}"
tools="$sdk/build-tools/35.0.0"
platform="$sdk/platforms/android-35/android.jar"
[[ -r "$platform" && -x "$tools/d8" ]] || {
  echo 'Install Android SDK Platform 35 and Build Tools 35.0.0.' >&2; exit 1;
}
shared=../OrbitSpatial/app/src/main
src="$shared/java/local/picodesk/orb"
mkdir -p build
out="$(mktemp -d "$PWD/build/temp.XXXXXXXX")"
trap 'rm -rf "$out"' EXIT
export TMPDIR="$out"
mkdir -p "$out"/{classes,gen,tests}
javac --release 11 -encoding UTF-8 -d "$out/tests" "$src/OrbLink.java" ../OrbitSpatial/tests/OrbLinkTest.java
java -ea -cp "$out/tests" local.picodesk.orb.OrbLinkTest
"$tools/aapt2" compile --dir "$shared/res" -o "$out/res.zip"
"$tools/aapt2" link -I "$platform" --manifest AndroidManifest.xml --java "$out/gen" -o "$out/app.apk" "$out/res.zip"
javac --release 11 -g:none -encoding UTF-8 -cp "$platform" -d "$out/classes" \
  "$out/gen/local/picodesk/orb/R.java" LaunchActivity.java \
  "$src"/{AimPreview,OrbFeed,OrbLink,OrbView,PicoMic,PinService}.java
jar cf "$out/classes.jar" -C "$out/classes" .
# Build Tools 35.0.0's D8 supports bytecode targets through 34.
# The manifest still requires API 35 for installation on a device.
"$tools/d8" --release --min-api 34 --lib "$platform" --output "$out" "$out/classes.jar"
(cd "$out" && zip -q -0 app.apk classes.dex)
"$tools/zipalign" -f 4 "$out/app.apk" "$out/aligned.apk"
if [[ "$sign" = no ]]; then
  mv "$out/aligned.apk" build/Orbit-unsigned.apk
  echo 'Built OrbitAndroid/build/Orbit-unsigned.apk (sign before installing)'
  exit 0
fi
# Reuse a private, local identity across developer builds. Never use release keys here.
identity="${ORBIT_ANDROID_HOME:-$HOME/Library/Application Support/PicoDesk/OrbitAndroid}/.private"
[[ "$identity" = /* && ! -L "$identity" ]] || exit 1
if [[ ! -e "$identity" ]]; then
  mkdir -p "$identity"
  openssl rand -hex 32 > "$identity/pass"
  keytool -genkeypair -storetype PKCS12 -keyalg RSA -keysize 3072 -validity 11000 \
    -dname 'CN=PicoDesk Orbit Local Build' -alias orbit -keystore "$identity/local.p12" \
    -storepass:file "$identity/pass" -keypass:file "$identity/pass"
fi
"$tools/apksigner" sign --ks "$identity/local.p12" --ks-key-alias orbit --ks-pass "file:$identity/pass" \
  --v4-signing-enabled false --out "$out/Orbit.apk" "$out/aligned.apk"
"$tools/apksigner" verify --verbose "$out/Orbit.apk"
mv "$out/Orbit.apk" build/Orbit.apk
echo 'Built OrbitAndroid/build/Orbit.apk'
