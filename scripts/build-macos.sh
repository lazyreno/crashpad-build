#!/usr/bin/env bash
set -euo pipefail
: "${SDK_ARCH:?SDK_ARCH is required}"
: "${CRASHPAD_SRC:?CRASHPAD_SRC is required}"
: "${SDK_MINIMUM_SYSTEM_VERSION:?SDK_MINIMUM_SYSTEM_VERSION is required}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
patch_file="$ROOT/patches/crashpad-macos-11-iokit-default-port.patch"
git -C "$CRASHPAD_SRC" apply --check "$patch_file"
git -C "$CRASHPAD_SRC" apply "$patch_file"
if [[ "${SDK_VARIANT:-standard}" == macos-sandbox ]]; then
  for sandbox_patch in "$ROOT/patches/crashpad-macos-sandbox.patch" \
                       "$ROOT/patches/crashpad-macos-page-bounded-cstring.patch"; do
    git -C "$CRASHPAD_SRC" apply --check "$sandbox_patch"
    git -C "$CRASHPAD_SRC" apply "$sandbox_patch"
  done
fi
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
  if [[ "${SDK_VARIANT:-standard}" == macos-sandbox ]]; then
    # Stage only production libraries even if the subsequent tests add archives.
    (cd "$out" && find obj -type f -name '*.a' | LC_ALL=C sort > sdk-libraries.txt)
    # Keep debug objects out of the public static libraries.
    symbols="$CRASHPAD_SRC/out/Symbols-$SDK_ARCH"
    generate_build "$symbols" 'extra_cflags="-g"'
    autoninja -C "$symbols" crashpad_handler
    dsym="$RUNNER_TEMP/crashpad_handler.dSYM"
    xcrun dsymutil "$symbols/crashpad_handler" -o "$dsym"
    xcrun strip -S -o "$out/crashpad_handler" "$symbols/crashpad_handler"
    bash "$ROOT/scripts/check-handler-symbols.sh" "$out/crashpad_handler" "$dsym" "$SDK_ARCH"
    SANDBOX_HANDLER="$out/crashpad_handler" python3 "$ROOT/scripts/test_macos_sandbox.py"
    if [[ "${CRASHPAD_RUN_UPSTREAM_TESTS:-false}" != "true" ]]; then
      autoninja -C "$out" crashpad_util_test
      CRASHPAD_TEST_DATA_ROOT="$CRASHPAD_SRC" "$out/crashpad_util_test" \
        --gtest_filter='ProcessMemoryMac.ReadCString*'
    fi
  elif [[ "${CRASHPAD_RUN_UPSTREAM_TESTS:-false}" == "true" ]]; then
    (cd "$out" && find . -type f -name '*.a' | sed 's|^\./||' | LC_ALL=C sort > sdk-libraries.txt)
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
