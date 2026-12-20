#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
d=$(mktemp -d)
trap 'rm -f "$d/desktop.o" "$d/test"; rmdir "$d"' EXIT
cxx=("${CXX:-c++}" -std=c++20 -Iruntime/src -Iruntime/include)
"${cxx[@]}" -I"${VK_HEADERS:?set to Vulkan-Headers/include}" -Dvk=desktop_vk -c tests/ipad_formats.cpp -o "$d/desktop.o"
"${cxx[@]}" -DNFS_IOS=1 tests/ipad_formats.cpp "$d/desktop.o" -o "$d/test"
"$d/test"
