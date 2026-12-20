// Compile twice (ipad_formats.sh). Only the desktop TU sees Vulkan headers.
#include <array>
#include <cstdio>
#include "gpu/vulkan/formats.cpp"

using Row = std::array<uint32_t, 8>;
static Row row(uint32_t id, bool depth) {
    auto f = depth ? cafe::gpu::vk::depth_format(id) : cafe::gpu::vk::color_format(id);
    return {uint32_t(f.format), f.bytes, f.compressed ? 4u : 1u, uint32_t(f.swizzle.r),
            uint32_t(f.swizzle.g), uint32_t(f.swizzle.b), uint32_t(f.swizzle.a), f.aspect};
}
#if NFS_IOS
Row desktop(uint32_t, bool);
int main() {
    unsigned checked = 0;
    for (unsigned type : {0, 1, 2, 3, 4, 8}) {
        for (unsigned hw=0; hw<64; ++hw) {
            uint32_t id = (type << 8) | hw;
            for (bool depth : {false, true}) {
                if (row(id, depth) != desktop(id, depth)) {
                    std::fprintf(stderr, "Mismatch format=%x depth=%d\n", id, depth);
                    return 1;
                }
                ++checked;
            }
        }
    }
    for (unsigned info=0; info<0x8000; info+=4) {
        auto bytes = desktop(cafe::gpu::vk::color_buffer_surface_format(info), false)[1];
        if (cafe::gpu::vk::slice_base(17, 15u << 10, info, 3) != 17 + 12 * bytes) return 2;
    }
    std::printf("PASS %u color/depth rows (including float), 8192 slice offsets\n", checked);
}
#else
// Desktop Metal leaves init_formats uncalled. Fail hard on any driver query.
#include <cstdlib>
extern "C" VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceFormatProperties(
    VkPhysicalDevice, VkFormat, VkFormatProperties*) { std::abort(); }
Row desktop(uint32_t id, bool depth) { return row(id, depth); }
#endif
