#!/usr/bin/env bash
set -euo pipefail
: "${SDK_ARCH:?SDK_ARCH is required}"
: "${CRASHPAD_SRC:?CRASHPAD_SRC is required}"
: "${SDK_MINIMUM_SYSTEM_VERSION:?SDK_MINIMUM_SYSTEM_VERSION is required}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
patches=(crashpad-report-database crashpad-macos-11-iokit-default-port crashpad-macos-page-bounded-cstring crashpad-macos-handler)
if [[ "${SDK_VARIANT:-standard}" == macos-sandbox ]]; then
  patches+=(crashpad-macos-sandbox)
fi
for patch in "${patches[@]}"; do
  git -C "$CRASHPAD_SRC" apply --check "$ROOT/patches/$patch.patch"
  git -C "$CRASHPAD_SRC" apply "$ROOT/patches/$patch.patch"
done
cd "$CRASHPAD_SRC"
out="$CRASHPAD_SRC/out/Release-$SDK_ARCH"
mkdir -p "$out"
if command -v gn >/dev/null 2>&1 && command -v autoninja >/dev/null 2>&1; then
  # Apple Clang on hosted macOS runners spells the C++23 mode c++2b.
  while IFS= read -r file; do
    sed -i '' 's/-std=c++23/-std=c++2b/g' "$file"
  done < <(rg -l -- '-std=c\+\+23' "$CRASHPAD_SRC" "$RUNNER_TEMP/buildtools" 2>/dev/null || true)
  generate_build() {
    gn gen "$1" --args="target_os=\"mac\" target_cpu=\"$SDK_ARCH\" is_debug=false mac_deployment_target=\"$SDK_MINIMUM_SYSTEM_VERSION\" ${2:-}"
    find "$1" -type f -name '*.ninja' -exec sed -i '' 's/-std=c++23/-std=c++2b/g' {} +
  }
  generate_build "$out"
  autoninja -C "$out" crashpad_handler client client:common
  # Snapshot production libraries before any test targets add archives.
  (cd "$out" && find obj -type f -name '*.a' | LC_ALL=C sort > sdk-libraries.txt)
  if [[ "${SDK_VARIANT:-standard}" == macos-sandbox ]]; then
    # Keep debug objects out of the public static libraries.
    symbols="$CRASHPAD_SRC/out/Symbols-$SDK_ARCH"
    generate_build "$symbols" 'extra_cflags="-g"'
    autoninja -C "$symbols" crashpad_handler
    dsym="$RUNNER_TEMP/crashpad_handler.dSYM"
    xcrun dsymutil "$symbols/crashpad_handler" -o "$dsym"
    xcrun strip -S -o "$out/crashpad_handler" "$symbols/crashpad_handler"
    bash "$ROOT/scripts/check-handler-symbols.sh" "$out/crashpad_handler" "$dsym" "$SDK_ARCH"
    SANDBOX_HANDLER="$out/crashpad_handler" python3 "$ROOT/scripts/test_macos_sandbox.py"
  fi
  if [[ "${CRASHPAD_RUN_UPSTREAM_TESTS:-false}" != "true" ]]; then
    autoninja -C "$out" crashpad_util_test crashpad_client_test
    CRASHPAD_TEST_DATA_ROOT="$CRASHPAD_SRC" "$out/crashpad_util_test" \
      --gtest_filter='ProcessMemoryMac.ReadCString*'
    CRASHPAD_TEST_DATA_ROOT="$CRASHPAD_SRC" "$out/crashpad_client_test" \
      --gtest_filter='CrashReportDatabaseTest.ReadOnlyRecovery'
  fi
  if [[ "${CRASHPAD_RUN_UPSTREAM_TESTS:-false}" == "true" ]]; then
    test_targets=(
      crashpad_client_test
      crashpad_handler_test
      crashpad_minidump_test
      crashpad_snapshot_test
      crashpad_test_test
      crashpad_util_test
    )
    autoninja -C "$out" "${test_targets[@]}"
    test_args=(--gtest_filter=-ExcClientVariants.UniversalExceptionRaise)
    for test_target in "${test_targets[@]}"; do
      CRASHPAD_TEST_DATA_ROOT="$CRASHPAD_SRC" "$out/$test_target" "${test_args[@]}"
    done
  fi
else
  echo 'gn/autoninja unavailable; CI must provision depot_tools' >&2; exit 2
fi
