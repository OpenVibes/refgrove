#!/usr/bin/env bash
# Build the Refgrove Android app.
#   ./build.sh test      JVM unit tests
#   ./build.sh debug     debug APK (test hooks on)  -> dist/Refgrove-<ver>-debug.apk
#   ./build.sh release   tests + signed release APK -> dist/Refgrove-<ver>.apk
set -euo pipefail
cd "$(dirname "$0")"
export JAVA_HOME="${JAVA_HOME:-$HOME/.local/opt/jdk-21}"
export PATH="$JAVA_HOME/bin:$PATH"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
export GRADLE_USER_HOME="${GRADLE_USER_HOME:-$PWD/.gradle-home}"
export ANDROID_USER_HOME="$PWD/.android"
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR" "$ANDROID_USER_HOME" "$GRADLE_USER_HOME"
GRADLE="${GRADLE:-$HOME/.local/opt/gradle-8.11.1/bin/gradle}"
[ -x "$GRADLE" ] || GRADLE=./gradlew
VERSION=$(sed -n 's/.*versionName = "\(.*\)"/\1/p' app/build.gradle.kts)
mkdir -p dist
case "${1:-}" in
  test)    "$GRADLE" --no-daemon -q :app:testDebugUnitTest && echo "unit tests passed" ;;
  debug)   "$GRADLE" --no-daemon -q :app:assembleDebug
           cp app/build/outputs/apk/debug/app-debug.apk "dist/Refgrove-$VERSION-debug.apk"
           echo "dist/Refgrove-$VERSION-debug.apk" ;;
  release) [ -f keystore/keystore.properties ] || { echo "missing keystore/keystore.properties"; exit 1; }
           "$GRADLE" --no-daemon -q :app:testDebugUnitTest :app:assembleRelease
           cp app/build/outputs/apk/release/app-release.apk "dist/Refgrove-$VERSION.apk"
           "$ANDROID_HOME/build-tools/35.0.0/apksigner" verify "dist/Refgrove-$VERSION.apk"
           echo "dist/Refgrove-$VERSION.apk" ;;
  *) echo "usage: $0 test|debug|release"; exit 2 ;;
esac
