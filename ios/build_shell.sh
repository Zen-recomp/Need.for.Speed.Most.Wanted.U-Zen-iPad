#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${NFS_WORK:?Set NFS_WORK to an absolute directory}"
[[ "$NFS_WORK" == /* && "$(uname -s)" == Darwin ]] || exit 2
out="$NFS_WORK/shell"
mkdir -p "$out" "$NFS_WORK/tmp"
export TMPDIR="$NFS_WORK/tmp" CLANG_MODULE_CACHE_PATH="$NFS_WORK/modules"
cmake -S ../runtime -B "$out" -G Xcode -DNFS_IOS=ON -DNFS_IOS_RUNTIME_OBJECTS=ON \
    -DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_SYSROOT=iphoneos -DCMAKE_OSX_DEPLOYMENT_TARGET=17.0 \
    -DCMAKE_OSX_ARCHITECTURES=arm64 -DNFS_IOS_PREFIX="$NFS_WORK/device-deps" -DTTT2_GENERATED_DIR=
# Check both branches of the UI even though CI has no game objects to link.
xcrun --sdk iphoneos clang++ -target arm64-apple-ios17.0 -isysroot "$(xcrun --sdk iphoneos --show-sdk-path)" \
    -std=c++20 -fobjc-arc -fsyntax-only -DNFS_IOS=1 -DNFS_PROBE=1 -DNFS_IOS_SHELL=0 \
    -DNFS_DIRECT_CALLS=1 -DNFS_FP_LEAN=1 -I../runtime/runtime/include -I../runtime/runtime/src \
    -I"$NFS_WORK/device-deps/include" App.mm LauncherView.mm
echo "Private entry and launcher SDK syntax check passed"
for target in nfs_ios_shell nfs_ios_probe; do
    xcodebuild -project "$out/ttt2_recomp_tools.xcodeproj" -scheme "$target" -configuration Release \
        -destination 'generic/platform=iOS' -derivedDataPath "$out/DerivedData" \
        -jobs "${JOBS:-4}" \
        CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build
done
app="$out/ipad/Release-iphoneos/nfs_ios_shell.app"
bin="$app/nfs_ios_shell"
plutil -lint "$app/Info.plist"
test "$(plutil -extract UIApplicationSceneManifest.UISceneConfigurations.UIWindowSceneSessionRoleApplication.0.UISceneDelegateClassName raw -o - "$app/Info.plist")" = NFSScene
test "$(xcrun lipo -archs "$bin")" = arm64
xcrun vtool -show-build "$bin"
xcrun otool -L "$bin" | tee "$out/link.txt"
awk 'NR>1 && $1 !~ /^\/(System\/Library\/Frameworks\/|usr\/lib\/)/ {exit 1}' "$out/link.txt"
if grep -Ei 'vulkan|AppKit|shaderc|spirv-cross' "$out/link.txt"; then exit 1; fi
if find "$app" -iname '*.dylib' -o -iname '*.wua' -o -iname '*.rpx' | grep -q .; then exit 1; fi
temp=$(mktemp -d "$out/package.XXXXXX")
mkdir "$temp/Payload"
ditto "$app" "$temp/Payload/nfs_ios_shell.app"
ipa="$out/NFS-iPad-Shell-unsigned.ipa"
(cd "$temp" && /usr/bin/zip -qry shell.ipa Payload)
mv "$temp/shell.ipa" "$ipa"
shasum -a 256 "$ipa"
