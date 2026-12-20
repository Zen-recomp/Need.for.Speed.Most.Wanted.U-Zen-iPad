set(NFS_IOS_PREFIX "" CACHE PATH "Static device libraries")
set(NFS_TEAM "" CACHE STRING "Apple team identifier")
set(NFS_BUNDLE_ID "local.nfs.ipad.probe" CACHE STRING "Unique probe bundle identifier")
option(NFS_PAID "Request restricted memory capabilities" OFF)
add_library(nfs_ios_platform INTERFACE)
target_include_directories(nfs_ios_platform INTERFACE "${NFS_IOS_PREFIX}/include")
foreach(name shaderc_combined spirv-cross-c spirv-cross-msl spirv-cross-glsl spirv-cross-core)
    set(lib "${NFS_IOS_PREFIX}/lib/lib${name}.a")
    if(NOT EXISTS "${lib}")
        message(FATAL_ERROR "Missing ${lib}. Run build_deps_ios.sh first")
    endif()
    target_link_libraries(nfs_ios_platform INTERFACE "${lib}")
endforeach()
foreach(f UIKit Foundation CoreGraphics Metal MetalFX QuartzCore CoreMotion GameController AVFoundation)
    target_link_libraries(nfs_ios_platform INTERFACE "-framework ${f}")
endforeach()

add_executable(nfs_ios_probe MACOSX_BUNDLE Probe.mm Hardware.mm GpuGate.mm Controls.mm Settings.mm HUDArt.mm HUDArt.h HUDLayout.h)
target_link_libraries(nfs_ios_probe PRIVATE nfs_ios_platform)
target_compile_definitions(nfs_ios_probe PRIVATE NFS_IOS=1 NFS_STANDALONE_PROBE=1)
target_compile_options(nfs_ios_probe PRIVATE -fobjc-arc -Wall)
target_include_directories(nfs_ios_probe PRIVATE "${CMAKE_SOURCE_DIR}/runtime/include")
set(profile Free)
if(NFS_PAID)
    set(profile Paid)
endif()
set_target_properties(nfs_ios_probe PROPERTIES
    OBJCXX_STANDARD 20 OBJCXX_STANDARD_REQUIRED YES XCODE_ATTRIBUTE_CLANG_ENABLE_OBJC_ARC YES
    MACOSX_BUNDLE_INFO_PLIST "${CMAKE_CURRENT_SOURCE_DIR}/Info.plist"
    MACOSX_BUNDLE_GUI_IDENTIFIER "${NFS_BUNDLE_ID}"
    XCODE_ATTRIBUTE_PRODUCT_BUNDLE_IDENTIFIER "${NFS_BUNDLE_ID}"
    XCODE_ATTRIBUTE_TARGETED_DEVICE_FAMILY 2
    XCODE_ATTRIBUTE_DEVELOPMENT_TEAM "${NFS_TEAM}"
    XCODE_ATTRIBUTE_CODE_SIGN_STYLE Automatic
    XCODE_ATTRIBUTE_CODE_SIGN_ENTITLEMENTS "${CMAKE_CURRENT_SOURCE_DIR}/${profile}.entitlements"
    XCODE_ATTRIBUTE_SUPPORTS_MACCATALYST NO
    XCODE_GENERATE_SCHEME TRUE)

if(NOT NFS_IOS_RUNTIME_OBJECTS)
    return()
endif()
if(CMAKE_VERSION VERSION_LESS 3.24)
    message(FATAL_ERROR "The full iOS runtime requires CMake 3.24+ for WHOLE_ARCHIVE")
endif()
foreach(dep amd_addrlib zarchive zstd nfs_h264bsd)
    add_library(${dep} STATIC IMPORTED GLOBAL)
    set_target_properties(${dep} PROPERTIES IMPORTED_LOCATION "${NFS_IOS_PREFIX}/lib/lib${dep}.a"
        INTERFACE_INCLUDE_DIRECTORIES "${NFS_IOS_PREFIX}/include")
endforeach()
target_link_libraries(zarchive INTERFACE zstd)
add_library(ZArchive::zarchive ALIAS zarchive)
target_include_directories(nfs_h264bsd INTERFACE "${NFS_IOS_PREFIX}/include/h264bsd")
find_package(ZLIB REQUIRED)
add_subdirectory("${CMAKE_SOURCE_DIR}/recomp" rpx)
add_subdirectory("${CMAKE_SOURCE_DIR}/runtime" cafe)

set(NFS_RUNTIME_SRC "${CMAKE_SOURCE_DIR}/runtime/src")
file(GLOB hooks CONFIGURE_DEPENDS "${NFS_RUNTIME_SRC}/nfs_*.cpp")
list(REMOVE_ITEM hooks "${NFS_RUNTIME_SRC}/nfs_probe_stubs.cpp")
set(NFS_GAME_ID "local.nfs.ipad.game" CACHE STRING "Private game bundle identifier")
function(nfs_app target bundle title)
    add_executable(${target} MACOSX_BUNDLE App.mm LauncherView.mm Settings.mm AudioSession.mm HUDArt.mm HUDArt.h HUDLayout.h
        "${NFS_RUNTIME_SRC}/main.cpp" ${hooks})
    target_link_libraries(${target} PRIVATE "$<LINK_LIBRARY:WHOLE_ARCHIVE,cafe_runtime>" cafe_title cafe_latte cafe_rpx
        nfs_h264bsd ZLIB::ZLIB nfs_ios_platform "-framework UniformTypeIdentifiers" "-framework AVFAudio")
    target_include_directories(${target} PRIVATE "${NFS_RUNTIME_SRC}" "${CMAKE_CURRENT_SOURCE_DIR}")
    target_compile_options(${target} PRIVATE $<$<COMPILE_LANGUAGE:OBJCXX>:-fobjc-arc>)
    set_target_properties(${target} PROPERTIES
        OBJCXX_STANDARD 20 OBJCXX_STANDARD_REQUIRED YES XCODE_ATTRIBUTE_CLANG_ENABLE_OBJC_ARC YES
        MACOSX_BUNDLE_INFO_PLIST "${CMAKE_CURRENT_SOURCE_DIR}/Runtime.plist"
        MACOSX_BUNDLE_GUI_IDENTIFIER "${bundle}"
        XCODE_ATTRIBUTE_PRODUCT_BUNDLE_IDENTIFIER "${bundle}"
        XCODE_ATTRIBUTE_NFS_DISPLAY_NAME "${title}"
        XCODE_ATTRIBUTE_TARGETED_DEVICE_FAMILY 2
        XCODE_ATTRIBUTE_DEVELOPMENT_TEAM "${NFS_TEAM}"
        XCODE_ATTRIBUTE_CODE_SIGN_STYLE Automatic
        XCODE_ATTRIBUTE_CODE_SIGN_ENTITLEMENTS "${CMAKE_CURRENT_SOURCE_DIR}/${profile}.entitlements"
        XCODE_ATTRIBUTE_SUPPORTS_MACCATALYST NO
        XCODE_GENERATE_SCHEME TRUE)
endfunction()

nfs_app(nfs_ios_shell local.nfs.ipad.shell "NFS iPad Shell")
target_sources(nfs_ios_shell PRIVATE ShellStub.cpp)
target_compile_definitions(nfs_ios_shell PRIVATE NFS_IOS_SHELL=1)
# Do not hide missing symbols in guest-only paths during the SDK audit.
set_target_properties(nfs_ios_shell PROPERTIES XCODE_ATTRIBUTE_DEAD_CODE_STRIPPING NO)

set(TTT2_GENERATED_DIR "" CACHE PATH "Local private recompiler output (never in CI)")
if(TTT2_GENERATED_DIR)
    include("${TTT2_GENERATED_DIR}/sources.cmake")
    add_library(ttt2_generated OBJECT ${CAFE_GENERATED_SOURCES})
    target_include_directories(ttt2_generated PRIVATE "${CMAKE_SOURCE_DIR}/runtime/include")
    target_compile_features(ttt2_generated PRIVATE cxx_std_20)
    target_compile_options(ttt2_generated PRIVATE -O2 -fno-exceptions -Wno-unused-label)
    nfs_app(ttt2 "${NFS_GAME_ID}" "Most Wanted U")
    target_sources(ttt2 PRIVATE "${NFS_RUNTIME_SRC}/nfs_probe_stubs.cpp")
    target_link_libraries(ttt2 PRIVATE ttt2_generated)
    foreach(t ttt2_generated ttt2 cafe_runtime)
        target_compile_definitions(${t} PRIVATE NFS_IOS=1 NFS_PROBE=1 NFS_DIRECT_CALLS=1 NFS_FP_LEAN=1)
    endforeach()
endif()
