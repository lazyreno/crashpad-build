#!/usr/bin/env bash
set -euo pipefail
handler=$1
dsym=$2
arch=$3
if [[ "$arch" == x64 ]]; then arch=x86_64; fi

identity() {
  xcrun dwarfdump --uuid "$1" | awk '{print $2, $3}'
}
image=$(identity "$handler")
[[ "$image" =~ ^[A-Fa-f0-9-]{36}" ($arch)"$ && "$image" == "$(identity "$dsym")" ]] || {
  echo "Handler and dSYM must have a matching UUID and architecture" >&2
  exit 1
}
# A UUID alone also matches an empty dSYM. Resolve a known source location.
address=$(xcrun nm -n "$handler" | awk '$3 == "_main" {print "0x" $1}')
[[ -n "$address" ]]
lookup=$(xcrun dwarfdump --lookup "$address" "$dsym")
grep -Eq 'DW_AT_name.*"main"' <<<"$lookup"
grep -Eq "Line info: file '([^']*/)?main.cc', line [1-9]" <<<"$lookup"
echo "${image%% *}"
