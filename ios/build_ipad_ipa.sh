#!/bin/bash
# Build NFS-Most-Wanted-iPad-unsigned.ipa locally on an Apple Silicon Mac
# from your own legally obtained US v0 Need for Speed: Most Wanted U (.wua).
#
# Usage:
#   ./ios/build_ipad_ipa.sh /path/to/nfsmwu.wua
#
# Optional environment variables:
#   NFS_WORK=/path/to/build-dir     (default: ./build-ipad)
#   NFS_BUNDLE_ID=local.nfs.ipad.game
#   NFS_JOBS=4                      (default: 2 on 8 GB Macs, half of cores otherwise)
#   NFS_USE_PGO=1                   (default: 1 if zstd is installed and pgo/nfs.profdata.zst exists)

set -euo pipefail
export LC_ALL=C

fail() { printf 'iPad build: %s\n' "$*" >&2; exit 1; }

[[ $(uname -s) == Darwin && $(uname -m) == arm64 ]] || fail 'Requires an Apple Silicon Mac (arm64).'
[[ $# -ge 1 ]] || fail 'Usage: ./ios/build_ipad_ipa.sh /path/to/nfsmwu.wua'

wua="$1"
[[ -f "$wua" && -s "$wua" ]] || fail "Missing .wua file: $wua"
wua="$(cd "$(dirname "$wua")" && pwd -P)/$(basename "$wua")"

here="$(cd "$(dirname "$0")" && pwd -P)"
root="$(cd "$here/.." && pwd -P)"
runtime="$root/runtime"
work="${NFS_WORK:-$root/build-ipad}"
mkdir -p "$work"
work="$(cd "$work" && pwd -P)"

command -v cmake >/dev/null || fail 'CMake 3.24+ is required (brew install cmake).'
command -v xcrun >/dev/null || fail 'Xcode with iPhoneOS SDK is required.'

sdk="$(xcrun --sdk iphoneos --show-sdk-path)" || fail 'iPhoneOS SDK not found. Install Xcode and run xcode-select -s.'
cc="$(xcrun --sdk iphoneos -f clang)"
cxx="$(xcrun --sdk iphoneos -f clang++)"
mac_sdk="$(xcrun --sdk macosx --show-sdk-path)"
mac_cxx="$(xcrun --sdk macosx -f clang++)"

bundle_id="${NFS_BUNDLE_ID:-local.nfs.ipad.game}"
mem_gb=$(( $(sysctl -n hw.memsize) / 1073741824 ))
if [[ -n "${NFS_JOBS:-}" ]]; then
    jobs="$NFS_JOBS"
elif (( mem_gb <= 8 )); then
    jobs=2
else
    jobs=$(( $(sysctl -n hw.ncpu) / 2 ))
    (( jobs < 2 )) && jobs=2
fi

echo "=== [1/5] Static iOS dependencies ==="
prefix="$work/device-deps"
deps_url="https://github.com/Zen-recomp/Need.for.Speed.Most.Wanted.U-Zen-iPad/releases/download/v1.0.0-beta.1/device-deps-full.tar.gz"
deps_sha="2eda87d2a5cb7eed549152ae73fa71ba1378fd84aaeadb1bc5614d6376fd1178"
if [[ ! -f "$prefix/lib/libshaderc_combined.a" || ! -f "$prefix/lib/libzarchive.a" ]]; then
    if [[ "${NFS_BUILD_DEPS_FROM_SOURCE:-0}" != "1" ]] && command -v curl >/dev/null; then
        echo "Downloading pre-built open-source iOS dependencies (7.5 MB)..."
        if curl -fsSL "$deps_url" -o "$work/device-deps-full.tar.gz" && \
           [[ "$(shasum -a 256 "$work/device-deps-full.tar.gz" | awk '{print $1}')" == "$deps_sha" ]]; then
            tar -xzf "$work/device-deps-full.tar.gz" -C "$work"
            rm -f "$work/device-deps-full.tar.gz"
        else
            echo "Download failed or hash mismatch; building dependencies from source..."
            rm -f "$work/device-deps-full.tar.gz"
        fi
    fi
fi
if [[ ! -f "$prefix/lib/libshaderc_combined.a" || ! -f "$prefix/lib/libzarchive.a" ]]; then
    NFS_IOS_DEPS_WORK="$work/deps-build" "$here/build_deps_ios.sh" "$prefix"
fi
for lib in shaderc_combined spirv-cross-c spirv-cross-msl spirv-cross-glsl spirv-cross-core SDL3 zstd zarchive amd_addrlib nfs_h264bsd; do
    [[ -f "$prefix/lib/lib${lib}.a" ]] || fail "Missing static iOS library: $prefix/lib/lib${lib}.a"
done

echo "=== [2/5] Host tools (cafe-recomp + wua_extract) ==="
tools="$work/host-tools"
mkdir -p "$tools"
if [[ ! -x "$tools/cafe-recomp" ]]; then
    src="$runtime/recomp/src"
    "$mac_cxx" -isysroot "$mac_sdk" -arch arm64 -std=c++20 -O2 \
        -I"$runtime/runtime/include" -I"$src" \
        "$src"/{rpx,ppc,function_table,program,codegen,text,recompile_main}.cpp \
        -lz -o "$tools/cafe-recomp"
fi
if [[ ! -x "$tools/wua_extract" ]]; then
    deps_src="$work/deps-build"
    za_dir="$(find "$deps_src" -maxdepth 2 -type d -name 'ZArchive*' 2>/dev/null | head -n 1 || true)"
    zs_dir="$(find "$deps_src" -maxdepth 2 -type d -name 'zstd*' 2>/dev/null | head -n 1 || true)"
    if [[ -n "$za_dir" && -n "$zs_dir" ]]; then
        scratch="$(mktemp -d "$work/wua-host.XXXXXXXX")"
        (
            cd "$scratch"
            xcrun --sdk macosx clang -isysroot "$mac_sdk" -arch arm64 -O2 -DZSTD_DISABLE_ASM=1 \
                -I"$zs_dir/lib" -c "$zs_dir"/lib/common/*.c "$zs_dir"/lib/decompress/*.c "$za_dir/src/sha_256.c"
            "$mac_cxx" -isysroot "$mac_sdk" -arch arm64 -std=c++20 -O2 \
                -I"$za_dir/include" -I"$zs_dir/lib" "$runtime/tools/wua_extract.cpp" \
                "$za_dir/src/zarchivereader.cpp" ./*.o -o "$tools/wua_extract"
        )
        rm -rf "$scratch"
    else
        cmake -S "$runtime" -B "$work/host-cmake" -DCMAKE_BUILD_TYPE=Release
        cmake --build "$work/host-cmake" --target wua_extract -j "$jobs"
        cp "$work/host-cmake/tools/wua_extract" "$tools/wua_extract"
    fi
fi

echo "=== [3/5] Verify .wua and recompile PowerPC -> C++ ==="
analysis="$work/analysis"
rm -rf "$analysis"
mkdir -p "$analysis"
"$tools/wua_extract" extract-analysis "$wua" "$analysis" > "$analysis/inventory.txt"
rpx="$analysis/0005000010128800_v0/code/Hawaii.rpx"
[[ -f "$rpx" ]] || fail "US base game (0005000010128800_v0/code/Hawaii.rpx) not found in $wua."
expected_sha="074e1eef1bc4b3f064a249a2918daa6ea120c43e41aa7b0a3f52620c650dc785"
actual_sha="$(shasum -a 256 "$rpx" | awk '{print $1}')"
[[ "$actual_sha" == "$expected_sha" ]] || fail "Hawaii.rpx SHA-256 mismatch (expected US v0 base game)."

gen="$work/generated"
if [[ ! -f "$gen/sources.cmake" ]]; then
    mkdir -p "$gen"
    "$tools/cafe-recomp" "$rpx" --output "$gen" --direct-calls --fp-lean
fi

echo "=== [4/5] Configure and build iPadOS arm64 binary (-j $jobs) ==="
flags="-O3 -DNDEBUG -mcpu=apple-m1"
prof_zst="$root/pgo/nfs.profdata.zst"
prof="$work/nfs.profdata"
if [[ "${NFS_USE_PGO:-1}" == "1" && -f "$prof_zst" ]] && command -v zstd >/dev/null; then
    [[ -f "$prof" ]] || zstd -d -f "$prof_zst" -o "$prof"
    flags="$flags -fprofile-instr-use=$prof -Wno-profile-instr-out-of-date -Wno-profile-instr-unprofiled -Wno-profile-instr-missing"
    echo "PGO profile enabled: $prof"
fi

out="$work/make-ios"
cmake -G "Unix Makefiles" \
    -S "$runtime" \
    -B "$out" \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_SYSTEM_NAME=iOS \
    -DCMAKE_OSX_ARCHITECTURES=arm64 \
    -DCMAKE_OSX_DEPLOYMENT_TARGET=17.0 \
    -DCMAKE_OSX_SYSROOT="$sdk" \
    -DCMAKE_C_COMPILER="$cc" \
    -DCMAKE_CXX_COMPILER="$cxx" \
    -DCMAKE_OBJCXX_COMPILER="$cxx" \
    -DCMAKE_C_FLAGS_RELEASE="$flags" \
    -DCMAKE_CXX_FLAGS_RELEASE="$flags" \
    -DCMAKE_OBJCXX_FLAGS_RELEASE="$flags" \
    -DNFS_IOS=ON \
    -DNFS_IOS_RUNTIME_OBJECTS=ON \
    -DNFS_IOS_PREFIX="$prefix" \
    -DTTT2_GENERATED_DIR="$gen" \
    -DCMAKE_PREFIX_PATH="$prefix"

caffeinate -is cmake --build "$out" --target ttt2 -j "$jobs"

echo "=== [5/5] Finalize bundle and pack unsigned IPA ==="
app="$out/ipad/ttt2.app"
python3 - "$here/Runtime.plist" "$app/Info.plist" "$bundle_id" << 'PY'
import sys
src, dst, bid = sys.argv[1], sys.argv[2], sys.argv[3]
with open(src, 'r', encoding='utf-8') as f:
    txt = f.read()
for k, v in [
    ('$(EXECUTABLE_NAME)', 'ttt2'),
    ('$(PRODUCT_NAME)', 'ttt2'),
    ('$(PRODUCT_BUNDLE_IDENTIFIER)', bid),
    ('$(NFS_DISPLAY_NAME)', 'Need for Speed™ Most Wanted'),
]:
    txt = txt.replace(k, v)
assert '$(' not in txt, "Unexpanded placeholder in Info.plist"
with open(dst, 'w', encoding='utf-8') as f:
    f.write(txt)
PY
printf 'APPL????' > "$app/PkgInfo"

if [[ -n "${NFS_APP_ICON:-}" && -f "${NFS_APP_ICON}" ]]; then
    icon_tmp="$(mktemp -d "$work/icon.XXXXXXXX")"
    sips -s format png "$NFS_APP_ICON" --out "$icon_tmp/raw.png" >/dev/null
    sips -z 120 120 "$icon_tmp/raw.png" --out "$app/AppIcon60x60@2x.png" >/dev/null
    sips -z 180 180 "$icon_tmp/raw.png" --out "$app/AppIcon60x60@3x.png" >/dev/null
    sips -z 152 152 "$icon_tmp/raw.png" --out "$app/AppIcon76x76@2x~ipad.png" >/dev/null
    sips -z 167 167 "$icon_tmp/raw.png" --out "$app/AppIcon83.5x83.5@2x~ipad.png" >/dev/null
    rm -rf "$icon_tmp"
fi

plutil -lint "$app/Info.plist"
lipo -info "$app/ttt2"
vtool -show-build "$app/ttt2" | grep -E "platform|minos|sdk"

ipa="$work/NFS-Most-Wanted-iPad-unsigned.ipa"
stage="$work/ipa-stage"
rm -rf "$stage" "$ipa"
mkdir -p "$stage/Payload"
cp -R "$app" "$stage/Payload/ttt2.app"
(cd "$stage" && zip -qry "$ipa" Payload)
unzip -tq "$ipa"

echo ""
echo "Done! Unsigned IPA ready to sideload via Sideloadly or Xcode:"
echo "  $ipa"
shasum -a 256 "$ipa"
