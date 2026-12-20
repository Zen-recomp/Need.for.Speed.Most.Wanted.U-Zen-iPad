#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${NFS_WORK:?Set NFS_WORK to the same absolute private SSD directory as build_deps_ios.sh}"
[[ "$NFS_WORK" == /* && "$(uname -s)" == Darwin ]] || exit 2
case "${1:-free}" in
    free) paid=OFF ;;
    paid) paid=ON ;;
    *) echo 'Usage: build_probe.sh free|paid' >&2; exit 2 ;;
esac
out="$NFS_WORK/probe-${1:-free}"
export TMPDIR="$NFS_WORK/tmp" CLANG_MODULE_CACHE_PATH="$NFS_WORK/modules"
mkdir -p "$TMPDIR" "$out"
cmake -S ../runtime -B "$out" -G Xcode -DNFS_IOS=ON -DNFS_IOS_RUNTIME_OBJECTS=OFF \
    -DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_SYSROOT=iphoneos -DCMAKE_OSX_DEPLOYMENT_TARGET=17.0 \
    -DCMAKE_OSX_ARCHITECTURES=arm64 -DNFS_IOS_PREFIX="$NFS_WORK/device-deps" \
    -DNFS_TEAM="${NFS_TEAM:-}" -DNFS_BUNDLE_ID="${NFS_BUNDLE_ID:-local.nfs.ipad.probe}" -DNFS_PAID="$paid"
project="$out/ttt2_recomp_tools.xcodeproj"
args=(CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO)
if [[ -n "${NFS_TEAM:-}" ]]; then args=(-allowProvisioningUpdates); fi
xcodebuild -project "$project" -scheme nfs_ios_probe -configuration Release \
    -destination 'generic/platform=iOS' -derivedDataPath "$out/DerivedData" \
    -jobs "${JOBS:-2}" CONFIGURATION_BUILD_DIR="$out/device" "${args[@]}" build
app="$out/device/nfs_ios_probe.app"
plutil -lint "$app/Info.plist"
xcrun otool -L "$app/nfs_ios_probe" > "$out/link.txt"
if grep -Ei 'vulkan|AppKit|shaderc|spirv-cross' "$out/link.txt"; then exit 1; fi
if [[ -n "${NFS_TEAM:-}" ]]; then
    codesign -d --entitlements :- "$app" > "$out/signed.plist"
    security cms -D -i "$app/embedded.mobileprovision" > "$out/profile.plist"
    plutil -p "$out/signed.plist"
    if [[ "$paid" == ON ]]; then
        for key in extended-virtual-addressing increased-memory-limit; do
            for f in signed profile; do
                root=; if [[ $f == profile ]]; then root=Entitlements:; fi
                [[ "$(/usr/libexec/PlistBuddy -c "Print :${root}com.apple.developer.kernel.$key" "$out/$f.plist")" == true ]] || exit 1
            done
        done
    fi
else
    stage="$out/ipa_stage"
    rm -rf "$stage" "$out/NFS-iPad-Probe-unsigned.ipa"
    mkdir -p "$stage/Payload"
    ditto "$app" "$stage/Payload/nfs_ios_probe.app"
    (cd "$stage" && /usr/bin/zip -qry "$out/NFS-iPad-Probe-unsigned.ipa" Payload)
    echo "Packed unsigned IPA: $out/NFS-iPad-Probe-unsigned.ipa"
fi
echo "Open $project and Run nfs_ios_probe on the paired iPad (or sideload the unsigned IPA)."
