#!/usr/bin/env bash
set -euo pipefail

case "$1" in
  snapshot) snapshot_option=-no-snapshot-load ;;
  validate) snapshot_option=-no-snapshot-save ;;
  *) exit 2 ;;
esac

adb start-server
emulator -avd lumina-validation -port 5554 -no-window -no-audio -no-boot-anim \
  "$snapshot_option" -gpu swiftshader_indirect -partition-size 4096 \
  > "$RUNNER_TEMP/emulator.log" 2>&1 &
pid=$!
trap 'rc=$?; if [ "$rc" -ne 0 ]; then cat "$RUNNER_TEMP/emulator.log" || true; fi; if kill -0 "$pid" 2>/dev/null; then timeout 10 adb emu kill >/dev/null 2>&1 || true; kill "$pid" 2>/dev/null || true; fi; exit "$rc"' EXIT

deadline=$((SECONDS + 300))
while :; do
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "Android Emulator exited before boot completed" >&2
    exit 1
  fi
  if [[ "$(timeout 5 adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then
    break
  fi
  if (( SECONDS >= deadline )); then
    echo "Android boot timed out" >&2
    exit 124
  fi
  sleep 2
done

if [[ "$1" == snapshot ]]; then
  # Let Quick Boot save the initial guest state on a clean shutdown.
  timeout 30 adb emu kill
  deadline=$((SECONDS + 180))
  while kill -0 "$pid" 2>/dev/null; do
    if (( SECONDS >= deadline )); then
      echo "Android snapshot shutdown timed out" >&2
      exit 124
    fi
    sleep 2
  done
  wait "$pid"
  if [[ -s "$ANDROID_AVD_HOME/lumina-validation.avd/snapshots/default_boot/snapshot.pb" ]]; then
    echo "ready=true" >> "$GITHUB_OUTPUT"
  else
    echo "Quick Boot snapshot unavailable; validation will use a cold boot"
    echo "ready=false" >> "$GITHUB_OUTPUT"
  fi
else
  python3 validation/validate.py run
fi
