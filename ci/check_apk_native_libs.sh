#!/usr/bin/env bash
# Checks an APK's native libraries for devices with 16 KB pages:
#
#   - lib/<abi>/<library> exists for each ABI given
#   - every .so is stored uncompressed and 16 KB aligned in the zip (zipalign -c -P 16)
#   - every 64-bit .so's ELF LOAD segments are 16 KB (0x4000) aligned (Play requires 16 KB
#     page support of arm64-v8a and x86_64 libraries; 32-bit devices use 4 KB pages)
#
#   ci/check_apk_native_libs.sh <apk> <library> <abi>...
#   ci/check_apk_native_libs.sh bazel-bin/app/app.apk libnativehash.so arm64-v8a x86_64
#
# Needs $ANDROID_HOME (zipalign, build-tools 37.0.0) and $ANDROID_NDK_HOME (llvm-readelf).
set -euo pipefail

if [[ $# -lt 3 ]]; then
  echo "usage: $0 <apk> <library> <abi>..." >&2
  exit 2
fi
apk=$1
library=$2
shift 2

zipalign="$ANDROID_HOME/build-tools/37.0.0/zipalign"
readelf=$(find "$ANDROID_NDK_HOME/toolchains/llvm/prebuilt" -path '*/bin/llvm-readelf' | head -n 1)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

echo "Native libraries in $apk:"
unzip -v "$apk" 'lib/*' | awk 'NR > 3 && $NF ~ /^lib\// { print "  " $2 "\t" $1 "\t" $NF }'

status=0
for abi in "$@"; do
  if ! unzip -l "$apk" "lib/$abi/$library" > /dev/null 2>&1; then
    echo "FAIL: lib/$abi/$library is missing" >&2
    status=1
  fi
done

# -P 16: uncompressed .so entries must start on a 16 KB boundary.
if ! "$zipalign" -c -P 16 -v 4 "$apk" > "$work/zipalign.txt"; then
  grep -v ' (OK' "$work/zipalign.txt" >&2 || true
  echo "FAIL: zipalign -c -P 16 -v 4" >&2
  status=1
else
  echo "zipalign -c -P 16 -v 4: OK"
fi

while read -r method entry; do
  if [[ "$method" != "Stored" ]]; then
    echo "FAIL: $entry is compressed ($method); it must be stored to load from the APK" >&2
    status=1
  fi
done < <(unzip -v "$apk" 'lib/*.so' | awk 'NR > 3 && $NF ~ /\.so$/ { print $2, $NF }')

unzip -q "$apk" 'lib/*.so' -d "$work" || true
while IFS= read -r so; do
  entry=${so#"$work/"}
  # The alignment is the last column of each LOAD program header.
  alignments=$("$readelf" -lW "$so" | awk '$1 == "LOAD" { print $NF }' | sort -u | tr '\n' ' ')
  if [[ "$alignments" != "0x4000 " ]]; then
    echo "FAIL: $entry LOAD segments aligned to ${alignments}(want 0x4000)" >&2
    status=1
  else
    echo "$entry: LOAD segments aligned to 0x4000"
  fi
done < <(find "$work/lib/arm64-v8a" "$work/lib/x86_64" -name '*.so' 2> /dev/null | sort)

exit "$status"
