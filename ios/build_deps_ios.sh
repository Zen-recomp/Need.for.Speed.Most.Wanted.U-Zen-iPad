#!/usr/bin/env bash
# Public, pinned upstream dependencies only. No inputs from a title build.
set -euo pipefail
: "${NFS_WORK:?Set NFS_WORK to an absolute private directory on the SSD}"
[[ "$NFS_WORK" == /* && "$(uname -s)" == Darwin ]] || exit 2
here=$(cd "$(dirname "$0")" && pwd)
jobs=${JOBS:-2}
src="$NFS_WORK/src"
prefix="$NFS_WORK/device-deps"
export TMPDIR="$NFS_WORK/tmp" CLANG_MODULE_CACHE_PATH="$NFS_WORK/modules"
mkdir -p "$TMPDIR" "$src" "$prefix/lib" "$prefix/include"
sdk=$(xcrun --sdk iphoneos --show-sdk-path)
fetch() {
    local dir=$1 repo=$2 rev=$3
    if [[ ! -d "$dir/.git" ]]; then
        git init -q "$dir"
    fi
    if ! git -C "$dir" cat-file -e "$rev^{commit}" 2>/dev/null; then
        git -C "$dir" fetch --depth=1 "https://github.com/$repo.git" "$rev"
    fi
    git -C "$dir" diff --quiet HEAD -- 2>/dev/null || ! git -C "$dir" rev-parse --verify HEAD >/dev/null 2>&1 || {
        echo "Modified dependency $dir" >&2; exit 1;
    }
    git -C "$dir" checkout -q --detach "$rev"
    [[ "$(git -C "$dir" rev-parse HEAD)" == "$rev" ]]
}
fetch "$src/shaderc" google/shaderc 8c2e602ce440b7739c95ff3d69cecb1adf6becda
# Exact revisions in shaderc v2025.3 DEPS. No test, glslc or sample binaries.
fetch "$src/shaderc/third_party/spirv-headers" KhronosGroup/SPIRV-Headers 2a611a970fdbc41ac2e3e328802aed9985352dca
fetch "$src/shaderc/third_party/spirv-tools" KhronosGroup/SPIRV-Tools 33e02568181e3312f49a3cf33df470bf96ef293a
fetch "$src/shaderc/third_party/glslang" KhronosGroup/glslang efd24d75bcbc55620e759f6bf42c45a32abac5f8
fetch "$src/cross" KhronosGroup/SPIRV-Cross d8e3e2b141b8c8a167b2e3984736a6baacff316c
flags=(-G "Unix Makefiles" -DCMAKE_BUILD_TYPE=Release -DCMAKE_SYSTEM_NAME=iOS
    -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_OSX_SYSROOT="$sdk" -DCMAKE_OSX_DEPLOYMENT_TARGET=17.0
    -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_POLICY_VERSION_MINIMUM=3.5
    -DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY -DCMAKE_FIND_ROOT_PATH_MODE_PROGRAM=NEVER
    -DCMAKE_CXX_STANDARD=17 -DBUILD_SHARED_LIBS=OFF -DPython3_EXECUTABLE="$(command -v python3)" -DPython_EXECUTABLE="$(command -v python3)")
# Only shaderc_combined is copied out. Avoid incomplete glslang export sets
# when shaderc disables SPIRV-Tools installation but still builds its optimizer.
cmake -S "$src/shaderc" -B "$NFS_WORK/sc" -DCMAKE_SKIP_INSTALL_RULES=ON "${flags[@]}" -DSHADERC_SKIP_TESTS=ON \
    -DSHADERC_SKIP_EXECUTABLES=ON -DSHADERC_SKIP_EXAMPLES=ON -DSHADERC_SKIP_INSTALL=ON \
    -DSHADERC_SKIP_COPYRIGHT_CHECK=ON -DSHADERC_ENABLE_WERROR_COMPILE=OFF -DSPIRV_WERROR=OFF \
    -DSPIRV_SKIP_EXECUTABLES=ON -DENABLE_GLSLANG_BINARIES=OFF
cmake --build "$NFS_WORK/sc" --target shaderc_combined -j "$jobs"
cp "$NFS_WORK/sc/libshaderc/libshaderc_combined.a" "$prefix/lib/"
cp -R "$src/shaderc/libshaderc/include/shaderc" "$prefix/include/"
cmake -S "$src/cross" -B "$NFS_WORK/cross" "${flags[@]}" -DSPIRV_CROSS_CLI=OFF \
    -DSPIRV_CROSS_ENABLE_TESTS=OFF -DSPIRV_CROSS_STATIC=ON -DSPIRV_CROSS_SHARED=OFF \
    -DSPIRV_CROSS_ENABLE_HLSL=OFF -DSPIRV_CROSS_ENABLE_CPP=OFF -DSPIRV_CROSS_ENABLE_REFLECT=OFF \
    -DSPIRV_CROSS_ENABLE_UTIL=OFF -DSPIRV_CROSS_ENABLE_MSL=ON -DSPIRV_CROSS_ENABLE_C_API=ON
cmake --build "$NFS_WORK/cross" --target install -j "$jobs"
# Use the runtime lock rather than a moving branch. Exclude all desktop tools.
revision() {
    python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]]["revision"])' "$here/../runtime/dependencies.lock.json" "$1"
}
fetch "$src/zstd" facebook/zstd f8745da6ff1ad1e7bab384bd1f9d742439278e99
fetch "$src/SDL" libsdl-org/SDL 683181b47cfabd293e3ea409f838915b8297a4fd
fetch "$src/addrlib" decaf-emu/addrlib "$(revision addrlib)"
fetch "$src/ZArchive" Exzap/ZArchive "$(revision ZArchive)"
fetch "$src/h264bsd" oneam/h264bsd "$(tr -d '[:space:]' < "$here/h264bsd_commit.txt")"
cmake -S "$src/zstd/build/cmake" -B "$NFS_WORK/zstd" "${flags[@]}" -DZSTD_BUILD_PROGRAMS=OFF \
    -DZSTD_BUILD_TESTS=OFF -DZSTD_BUILD_SHARED=OFF -DZSTD_BUILD_STATIC=ON -DZSTD_BUILD_CONTRIB=OFF
cmake --build "$NFS_WORK/zstd" --target install -j "$jobs"
cmake -S "$src/SDL" -B "$NFS_WORK/sdl" "${flags[@]}" -DSDL_SHARED=OFF -DSDL_STATIC=ON \
    -DSDL_VULKAN=OFF -DSDL_METAL=ON -DSDL_TEST_LIBRARY=OFF -DSDL_TESTS=OFF -DSDL_EXAMPLES=OFF
cmake --build "$NFS_WORK/sdl" --target install -j "$jobs"
cmake -S "$here/deps" -B "$NFS_WORK/native" "${flags[@]}" -DNFS_SRC="$src"
cmake --build "$NFS_WORK/native" --target install -j "$jobs"
for name in shaderc_combined spirv-cross-{c,msl,glsl,core} SDL3 zstd zarchive amd_addrlib nfs_h264bsd; do
    archive="$prefix/lib/lib$name.a"
    xcrun lipo "$archive" -verify_arch arm64
    xcrun otool -l "$archive" | awk '$1=="platform"{n++; if ($2!="IOS" && $2!="2" && $2!="iOS") bad++} END{exit (n==0 || bad>0)}'
done
echo "Static iPhoneOS dependencies ready in $prefix"
