// The native Metal backend (TTT2_GPU=metal, macOS): renders the command
// processor's work with Metal directly, with no Vulkan and no MoltenVK in
// between. Built up in milestones next
// to the Vulkan renderer (gpu/vulkan/*), whose structure and fixes it ports:
//
//   1. the window, render targets, clears, scan-buffer copies and
//      presentation, paced like gpu/vulkan/metal_present.mm;
//   2. textures from guest memory (gpu/tiling.h detiling) and from render
//      targets, samplers;
//   3. draws: our Latte translator's GLSL -> SPIR-V (shaderc, with the
//      Vulkan renderer's disk cache) -> MSL (SPIRV-Cross, in process) ->
//      MTLLibrary; pipelines and depth-stencil states keyed on the register
//      state. Shaders read guest memory through device addresses (latte/
//      shader_abi.h): guest memory is one MTLBuffer per region here
//      (newBufferWithBytesNoCopy) and its gpuAddress is what they get.
//
// Not yet (the Vulkan renderer's files to port next): surface copies
// (copy_surface, resolve, depth conversion), depth/stencil read as
// textures (shadows), write-backs (exposure), stream-out video-memory
// shadows and the overlay.
//
// Synchronous with the command processor like the Vulkan renderer: work is
// encoded into one command buffer, committed at flush() and waited for at
// sync()/wait_for(), so whatever the guest can observe follows the GPU work
// it depends on.

#include "gpu/backend.h"
#include "gpu/gpu.h"
#include "gpu/latte.h"
#include "gpu/replay_register_filter.h"
#include "gpu/tiling.h"
#include "gpu/vulkan/formats.h" // the GX2 -> format rules, shared with the Vulkan renderer
#include "latte/position_transform.h"
#include "latte/program.h"
#include "latte/shader_abi.h"
#include "latte/translate.h"
#include "os/guest_lock.h"

#include "cafe/layout.h"
#include "cafe/runtime.h"
#include "gx2/internal.h"
#include "gx2/types.h"
#include "host/display_settings.h"
#include "host/window.h"
#include "host/thread_name.h"
#include "nfs_aspect.h"
#include "nfs_graphics.h"

#include <shaderc/shaderc.h>
#include <spirv_cross/spirv_cross_c.h>

extern "C" void* objc_autoreleasePoolPush(void);
extern "C" void objc_autoreleasePoolPop(void*);

namespace cafe::gpu::vk {
uint32_t slice_base(uint32_t base_reg, uint32_t size_reg, uint32_t info_reg, uint32_t slice); // targets.cpp
}

#import <TargetConditionals.h>
#import <Metal/Metal.h>
#import <QuartzCore/CAMetalLayer.h>
#if TARGET_OS_IOS
#include "GpuGate.h"
#define HAVE_METALFX_INTERP 1
#if !__has_include(<MetalFX/MTLFXFrameInterpolator.h>)
#define NFS_METALFX_INTERP_DYNAMIC 1
#endif
#elif __has_include(<MetalFX/MTLFXFrameInterpolator.h>)
#define HAVE_METALFX_INTERP 1
#else
#define HAVE_METALFX_INTERP 0
#endif
#if !TARGET_OS_IOS
static inline bool nfs_gpu_commit(id<MTLCommandBuffer> b) { [b commit]; return true; }
static inline id<CAMetalDrawable> nfs_gpu_drawable(CAMetalLayer *l) { return [l nextDrawable]; }
#endif
#if __has_include(<MetalFX/MetalFX.h>)
#import <MetalFX/MetalFX.h>
#endif
#if HAVE_METALFX_INTERP
#if defined(NFS_METALFX_INTERP_DYNAMIC)
@protocol MTLFXFrameInterpolator <NSObject>
@property (nonatomic, readonly) MTLTextureUsage colorTextureUsage;
@property (nonatomic, readonly) MTLTextureUsage outputTextureUsage;
@property (nonatomic, readonly) MTLTextureUsage depthTextureUsage;
@property (nonatomic, readonly) MTLTextureUsage motionTextureUsage;
@property (nonatomic, readonly) MTLTextureUsage uiTextureUsage;
@property (nonatomic, retain, nullable) id<MTLTexture> colorTexture;
@property (nonatomic, retain, nullable) id<MTLTexture> prevColorTexture;
@property (nonatomic, retain, nullable) id<MTLTexture> depthTexture;
@property (nonatomic, retain, nullable) id<MTLTexture> motionTexture;
@property (nonatomic, retain, nullable) id<MTLTexture> outputTexture;
@property (nonatomic, retain, nullable) id<MTLTexture> uiTexture;
@property (nonatomic) BOOL uiTextureComposited;
@property (nonatomic) float motionVectorScaleX;
@property (nonatomic) float motionVectorScaleY;
@property (nonatomic) float jitterOffsetX;
@property (nonatomic) float jitterOffsetY;
@property (nonatomic) float nearPlane;
@property (nonatomic) float farPlane;
@property (nonatomic) float fieldOfView;
@property (nonatomic) float aspectRatio;
@property (nonatomic) float deltaTime;
@property (nonatomic) BOOL depthReversed;
@property (nonatomic) BOOL shouldResetHistory;
- (void)encodeToCommandBuffer:(id<MTLCommandBuffer>)commandBuffer;
@end

@protocol NFSMTLFXFrameInterpolatorDescriptor <NSObject>
+ (BOOL)supportsDevice:(id<MTLDevice>)device;
@property (nonatomic) MTLPixelFormat colorTextureFormat;
@property (nonatomic) MTLPixelFormat outputTextureFormat;
@property (nonatomic) MTLPixelFormat depthTextureFormat;
@property (nonatomic) MTLPixelFormat motionTextureFormat;
@property (nonatomic) MTLPixelFormat uiTextureFormat;
@property (nonatomic) NSUInteger inputWidth;
@property (nonatomic) NSUInteger inputHeight;
@property (nonatomic) NSUInteger outputWidth;
@property (nonatomic) NSUInteger outputHeight;
- (nullable id<MTLFXFrameInterpolator>)newFrameInterpolatorWithDevice:(id<MTLDevice>)device;
@end
#else
#import <MetalFX/MTLFXFrameInterpolator.h>
#endif
// The spatial-only runtime predates the camera publisher. No symbol is used on that build.
struct NfsCameraSnapshot;
NfsCameraSnapshot nfs_camera_latest();
#endif

#include <algorithm>
#include <dispatch/dispatch.h>
#include <array>
#include <atomic>
#include <cstddef>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <time.h> // (clock_gettime: NFS_REPLAY60 timing)
#include <cstdlib>
#include <cstring>
#include <deque>
#include <filesystem>
#include <fstream>
#include <memory>
#include <mutex>
#include <condition_variable>
#include <thread>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <execinfo.h>
#include <vector>

namespace cafe::gpu {
namespace mtl {
namespace {

using namespace latte;
namespace abi = latte::abi;

#include "metal_sprites.h"
#include "metal_disk_cache.h"
#include "metal_types.h"
#include "metal_shaders.h"
class Renderer final : public Backend {
public:
    Renderer() {
        device_ = MTLCreateSystemDefaultDevice();
        if (device_ == nil) fatal("Metal: no GPU device");
        queue_ = [device_ newCommandQueue];
        queue_.label = @"ttt2 gpu";
        const char* scale_env = std::getenv("TTT2_SCALE");
        if (const float hd = nfs_hd60_scale(scale_env); hd > 0.0f) {
            scale_ = hd;
        } else if (const float sub = nfs_sub1_scale(scale_env); sub > 0.0f) {
            scale_ = sub;
        } else if ((scale_env == nullptr || scale_env[0] == '\0') && nfs_metalfx_preset_scale() > 0.0f) {
            scale_ = nfs_metalfx_preset_scale();
        } else if (const float chosen = host::display::active().scale; chosen > 0) {
            scale_ = chosen;
        } else {
            uint32_t dw = 0, dh = 0;
            host::display_size(dw, dh);
            scale_ = host::display::auto_scale(dh);
        }
        nfs_aspect_scales(scale_, scale_x_, scale_y_);
        compiler_ = shaderc_compiler_initialize();
        init_guest_memory();
        if (gather30_) initGather30();
        if (depth_views_) initDepthViews();
        if (draw_cache_) std::fprintf(stderr, "nfs: draw_cache: NFS_DRAW_CACHE=1 active\n");
        if (n60_present_) std::fprintf(stderr, "nfs: n60_present: NFS_N60_PRESENT=1 active\n");
        if (n60_fast_draw_) std::fprintf(stderr, "nfs: n60_fast_draw: NFS_N60_FAST_DRAW=1 active\n");
        if (hd60_metalfx_) {
            std::fprintf(stderr, "nfs: hd60_metalfx: NFS_HD60_METALFX=1 active (scale=%.2f, spatial=%d)\n",
                         static_cast<double>(scale_), int(spatial_requested_));
        }
        if (hd60_copies_) std::fprintf(stderr, "nfs: hd60_copies: NFS_HD60_COPIES=1 active\n");
        if (hd60_tiles_) std::fprintf(stderr, "nfs: hd60_tiles: NFS_HD60_TILES=1 active\n");
        if (gpu1080_half_fx_) std::fprintf(stderr, "nfs: gpu1080_half_fx: NFS_GPU1080_HALF_FX=1 active (k=0 full scale, k>=1 blurry pyramid at 1x)\n");
        if (gpu1080_fast_cube_) std::fprintf(stderr, "nfs: gpu1080_fast_cube: NFS_GPU1080_FAST_CUBE=1 active (incremental cube/mip slice blits + single mipgen)\n");
#if NFS_IOS
        latch_ios_cube_interval();
        if (gpu1080_half_refl_) std::fprintf(stderr, "nfs: gpu1080_half_refl: cube_interval=%u road_interval=2\n", ios_cube_interval_);
#else
        if (gpu1080_half_refl_) std::fprintf(stderr, "nfs: gpu1080_half_refl: NFS_GPU1080_HALF_REFL=1 active (30 Hz cube + chain + 512x128 road refl; shadows stay 60 Hz)\n");
#endif
        if (gpu1080_blit_present_) std::fprintf(stderr, "nfs: gpu1080_blit_present: NFS_GPU1080_BLIT_PRESENT=1 active (1:1 blit copy to drawable when format/size match)\n");
        if (pres_ded_queue_) {
            present_queue_ = [device_ newCommandQueue];
            present_queue_.label = @"ttt2 present";
            present_event_ = [device_ newEvent];
            std::fprintf(stderr, "nfs: pres_ded_queue: NFS_PRES_DEDICATED_QUEUE=1 active (dedicated present queue + MTLEvent)\n");
        }
        if (pres_pacing_) {
            std::fprintf(stderr, "nfs: pres_pacing: NFS_PRES_PACING=1 active (CP->GPU back-pressure, max_inflight=%d)\n",
                         pres_max_inflight_);
        }
        if (bt_cp_opt_) {
            std::fprintf(stderr, "nfs: bt_cp_opt: NFS_BT_CP_OPT=1 active (zero-ARC Bound + env/alu gen cache + no small write-back)\n");
        } else {
            bt_arc_guard_.reserve(128);
        }
        if (n60_times_) {
            init_n60_gpu_timer();
            n60_gpu_begin_frame();
        }
        init_presentation();
        warm_shader_cache();
        draws_on_ = std::getenv("NFS_METAL_NO_DRAWS") == nullptr;
        std::fprintf(stderr, "ttt2: GPU: native Metal on %s, rendering at %ux%u (milestone 3: draws, textures; no "
                             "surface copies, shadows or write-backs yet)\n",
                     device_.name.UTF8String, scaled(1280, scale_x_), scaled(720, scale_y_));
        window_start_ = now_seconds();
        sampleProcessCpu(window_start_, true);
        if (async24_) reset24();
        if (async24_) streamEvent24_ = [device_ newEvent];
        if (option23("NFS_REPLAY60_ASYNC") == 1) {
            std::fprintf(stderr, "nfs: t24 async %d budget %d POSONLY %u spatial %d async-spatial %d\n",
                         int(async24_), budget23_, position_only_, int(spatial_requested_), int(asyncSpatial28_));
        }
        replay60_frame_start_ = thread_cpu_seconds();
    }

    ~Renderer() override {
#if TARGET_OS_IOS
        // A presenter can be parked inside commit. Wake it before either join.
        nfs_gpu_shutdown();
        stop_async_pipelines();
#endif
        if (async24_) worker24_.stop();
        if (present_thread_.joinable()) {
            {
                std::lock_guard lock(present_mutex_);
                present_stop_ = true;
            }
            present_cv_.notify_all();
            present_thread_.join();
            // Shutdown only. Slot callbacks still use the renderer.
            id<MTLCommandBuffer> drain = [queue_ commandBuffer];
#if TARGET_OS_IOS
            if (nfs_gpu_try_commit(drain, /*teardownDrain=*/true)) [drain waitUntilCompleted];
#else
            nfs_gpu_commit(drain);
            [drain waitUntilCompleted];
#endif
            if (present_queue_ != nil) {
                id<MTLCommandBuffer> pdrain = [present_queue_ commandBuffer];
#if TARGET_OS_IOS
                if (nfs_gpu_try_commit(pdrain, /*teardownDrain=*/true)) [pdrain waitUntilCompleted];
#else
                nfs_gpu_commit(pdrain);
                [pdrain waitUntilCompleted];
#endif
            }
        }
        report_position_coverage();
    }
    const char* name() const override { return "Metal (native)"; }

    // ------------------------------------------------------------------ draws
    void draw(const Registers& regs, const Draw& d) override;

    void clear_color(const Registers&, const gx2::ColorBuffer& buffer, const float rgba[4]) override {
        Target* t = color_target(buffer);
        if (t == nullptr) return;
        if (replaying_ && producer26(t)) return;
        if (gpu1080_skip_refl_target(t)) { ++gpu1080_refl_clears_; return; }
        if (hidden_drc(t) || (t->cube_face && reuse_cube(t))) return;
        materialize_hd60_scan(t);
        if (pass_uses(t)) end_pass("clear");
        t->pending_clear = true;
        if (trace_replay_frame()) trace_op("color-clear", 0, t->address);
        t->clear_color = MTLClearColorMake(rgba[0], rgba[1], rgba[2], rgba[3]);
        t->written = ++events_;
        note_written(t);
        ++clears_;
    }

    void clear_depth_stencil(const Registers&, const gx2::DepthBuffer& buffer, uint32_t flags, float depth,
                             uint32_t stencil) override {
        Target* t = depth_target(buffer);
        if (t == nullptr) return;
        const bool d = (flags & 1) != 0, s = (flags & 2) != 0 && has_stencil(t->texture.pixelFormat);
        if (!d && !s) return;
        if (replaying_ && producer26(t)) return;
        if (gpu1080_skip_refl_target(t)) { ++gpu1080_refl_clears_; return; }
        if (t->cube_depth && !t->shared_depth && reuse_cube(t)) return;
        if (trace_replay_frame()) trace_op("depth-clear", 0, t->address, flags);
        if (pass_uses(t)) end_pass();
        t->pending_clear = true;
        if (d) {
            t->clear_depth = true;
            t->clear_depth_value = std::clamp(depth, 0.0f, 1.0f);
        }
        if (s) {
            t->clear_stencil = true;
            t->clear_stencil_value = stencil & 0xFF;
        }
        t->written = ++events_;
        ++clears_;
    }

    // Target to target (gpu/vulkan/targets.cpp); copies of memory no target holds are not done yet.
    void copy_surface(const gx2::Surface& src, uint32_t src_level, uint32_t src_slice, const gx2::Surface& dst,
                      uint32_t dst_level, uint32_t dst_slice) override {
        ++copies_;
        if (trace_replay_frame()) trace_op("copy-request", view_address(src, src_level), view_address(dst, dst_level));
        uint32_t sb, ss, si, db, ds, di;
        surface_level_registers(src, src_level, sb, ss, si);
        surface_level_registers(dst, dst_level, db, ds, di);
        const bool src_depth = (src.use & gx2::surface_use::kDepthBuffer) != 0;
        Target* from = find_target(strip_swizzle(sb << 8, (si >> 8) & 0xF), src.format, src_depth);
        if (from == nullptr) {
            report_once("surface copy from memory (not done yet), fmt", src.format);
            return;
        }
        if (src_slice != 0 || dst_slice != 0) {
            report_once("surface copy of a slice (not done yet), fmt", src.format);
            return;
        }
        Target* to = src_depth ? depth_target(db, ds, db_format_of(dst.format) | field(gx2::surface_info(dst, dst_level).tile_mode, 15, 4))
                               : color_target(db, ds, di);
        if (to == nullptr) return;
        if (gpu1080_skip_refl_copy(to)) { ++gpu1080_refl_copies_; return; }
        if (src_depth) copy_target_region(*from, *to, from->pitch, from->height, "copy_surface");
        else copy_target_region(*from, *to, std::max(1u, src.width >> src_level), std::max(1u, src.height >> src_level), "copy_surface");
    }
    void resolve_color(const gx2::ColorBuffer& src, const gx2::Surface& dst, uint32_t dst_level, uint32_t) override {
        ++copies_;
        if (trace_replay_frame()) trace_op("resolve-request", view_address(src.surface, src.view_mip), view_address(dst, dst_level));
        Target* from = color_target(src);
        if (from == nullptr) return;
        uint32_t db, ds, di;
        surface_level_registers(dst, dst_level, db, ds, di);
        if (Target* to = color_target(db, ds, di)) {
            if (gpu1080_skip_refl_copy(to)) { ++gpu1080_refl_copies_; return; }
            copy_target_region(*from, *to, src.surface.width, src.surface.height, "resolve_color");
        }
    }
    void expand_depth(const gx2::DepthBuffer& src) override {
        if (trace_replay_frame()) trace_op("expand-noop", view_address(src.surface, src.view_mip), 0);
    }
    void convert_depth(const gx2::DepthBuffer& src, const gx2::Surface& dst, uint32_t dst_level, uint32_t) override {
        ++copies_;
        if (trace_replay_frame()) trace_op("convert-request", view_address(src.surface, src.view_mip), view_address(dst, dst_level));
        Target* from = depth_target(src);
        if (from == nullptr) return;
        const gx2::SurfaceInfo li = gx2::surface_info(dst, dst_level);
        const uint32_t base = view_address(dst, dst_level) >> 8;
        const uint32_t size = field(li.pitch / 8 - 1, 0, 10) | field(li.pitch * li.height / 64 - 1, 10, 20);
        if (Target* to = depth_target(base, size, db_format_of(dst.format) | field(li.tile_mode, 15, 4))) {
            if (gpu1080_skip_refl_copy(to)) { ++gpu1080_refl_copies_; return; }
            copy_target_region(*from, *to, src.surface.width, src.surface.height, "convert_depth");
        }
    }

    void copy_to_scan_buffer(const gx2::ColorBuffer& buffer, uint32_t scan_target) override {
        if (trace_replay_frame()) trace_op("scan-request", view_address(buffer.surface, buffer.view_mip), 0, scan_target);
        if (replaying_) {
            // NFS_REPLAY60: the replay's TV image goes to replay_scan_ (shown before the real frame's);
            // the real frame's scan buffer and its present bookkeeping stay as the real frame left them.
            if (scan_target == gx2::kScanDrc) return;
            const bool keep_new = new_tv_scan_, keep_pre = pre_hud_scan_valid_;
            std::swap(scan_[0], replay_scan_);
            copy_to_scan_now(buffer, scan_target);
            std::swap(scan_[0], replay_scan_);
            new_tv_scan_ = keep_new;
            pre_hud_scan_valid_ = keep_pre;
            replay_scan_valid_ = replay_scan_ != nil;
            return;
        }
        copy_to_scan_now(buffer, scan_target);
    }
    void copy_to_scan_now(const gx2::ColorBuffer& buffer, uint32_t scan_target) {
        const int index = scan_target == gx2::kScanDrc ? 1 : 0;
        Target* t = color_target(buffer);
        if (t == nullptr) return;
        if (index == 1 && skip_drc_) {
            drc_target_ = t;
            if (hidden_drc(t)) return;
        }
        flush_clear(t);
        const uint32_t width = std::min<uint32_t>(scaled(buffer.surface.width, t->scale_x), t->texture.width);
        const uint32_t height = std::min<uint32_t>(scaled(buffer.surface.height, t->scale_y), t->texture.height);
        if (hd60_copies_ && n60_present_ && !replay60_ && !interp_requested_ && !fxaa_ && !pre_hud_wanted() &&
            index == 0 && width == t->texture.width && height == t->texture.height &&
            (display_format(t->texture.pixelFormat) == t->texture.pixelFormat ||
             (t->texture.usage & MTLTextureUsagePixelFormatView))) {
            end_encoders("scan defer");
            tv_targets_.insert(t);
            pre_hud_scan_valid_ = false;
            hd60_scan_target_ = t;
            hd60_scan_tex_ = t->texture;
            new_tv_scan_ = true;
            return;
        }
        __strong id<MTLTexture>& scan = scan_[index];
        if (scan == nil || scan.width != width || scan.height != height || scan.pixelFormat != t->texture.pixelFormat) {
            MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:t->texture.pixelFormat
                                                                                         width:width
                                                                                        height:height
                                                                                     mipmapped:NO];
            d.usage = MTLTextureUsageShaderRead |
                      (index == 0 && fxaa_ && fxaa_writable(t->texture.pixelFormat) ? MTLTextureUsageShaderWrite : 0);
            d.storageMode = MTLStorageModePrivate;
            scan = [device_ newTextureWithDescriptor:d];
        }
        if (index == 0 && fxaa_ && scan && fxaa_writable(scan.pixelFormat) && !(scan.usage & MTLTextureUsageShaderWrite)) {
            scan = nil; // made again with ShaderWrite
            MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:t->texture.pixelFormat
                                                                                         width:width height:height mipmapped:NO];
            d.usage = MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
            d.storageMode = MTLStorageModePrivate;
            if (display_format(d.pixelFormat) != d.pixelFormat) d.usage |= MTLTextureUsagePixelFormatView;
            scan = [device_ newTextureWithDescriptor:d];
        }
        id<MTLBlitCommandEncoder> blit = blit_encoder("scan copy");
        if (index == 0 && scan && blit) new_tv_scan_ = true;
        if (index == 0) {
            tv_targets_.insert(t);
            pre_hud_scan_valid_ = false;
            if (pre_hud_valid_ && t == tv_active_ && pre_hud_ && blit && pre_hud_.width >= width && pre_hud_.height >= height) {
                if (pre_hud_scan_ == nil || pre_hud_scan_.width != width || pre_hud_scan_.height != height ||
                    pre_hud_scan_.pixelFormat != t->texture.pixelFormat) {
                    MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:t->texture.pixelFormat
                                                                                                 width:width height:height mipmapped:NO];
                    d.usage = MTLTextureUsageShaderRead |
                              (fxaa_ && fxaa_writable(t->texture.pixelFormat) ? MTLTextureUsageShaderWrite : 0);
                    d.storageMode = MTLStorageModePrivate;
                    if (display_format(d.pixelFormat) != d.pixelFormat) d.usage |= MTLTextureUsagePixelFormatView;
                    pre_hud_scan_ = [device_ newTextureWithDescriptor:d];
                }
                if (fxaa_copy(pre_hud_, pre_hud_scan_, width, height)) {
                    blit = blit_encoder("scan copy"); // (FXAA ended the blit encoder)
                } else {
                    [blit copyFromTexture:pre_hud_ sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
                               sourceSize:MTLSizeMake(width, height, 1) toTexture:pre_hud_scan_ destinationSlice:0
                         destinationLevel:0 destinationOrigin:MTLOriginMake(0, 0, 0)];
                }
                pre_hud_scan_valid_ = pre_hud_scan_ != nil;
            }
        }
        const bool aa = index == 0 && fxaa_copy(t->texture, scan, width, height);
        if (index == 0 && tape24_) {
            tape24_->copy(Op24::Scan, t->texture, nil, width, height);
            if (aa) {
                tape24_->aa = fxaa_pipeline_;
                tape24_->aaSampler = fxaa_sampler_;
            }
        }
        if (aa) return;
        [blit copyFromTexture:t->texture
                  sourceSlice:0
                  sourceLevel:0
                 sourceOrigin:MTLOriginMake(0, 0, 0)
                   sourceSize:MTLSizeMake(width, height, 1)
                    toTexture:scan
             destinationSlice:0
             destinationLevel:0
            destinationOrigin:MTLOriginMake(0, 0, 0)];
    }

    // The command thread is a plain std::thread with no Cocoa run loop, so every autoreleased Metal object
    // (blit/compute encoders, drawables, descriptors) it creates was never freed: ~11 MB/min growth, measured on M1
    // 2026-12-14 with `heap` (AGXG13GFamilyBlitContext +950/s). Drain a pool once per frame on that thread.
    void* frame_pool_ = nullptr;
    std::thread::id frame_pool_thread_{};
    void cycle_frame_pool() {
        const auto self = std::this_thread::get_id();
        if (frame_pool_ && frame_pool_thread_ == self) objc_autoreleasePoolPop(frame_pool_);
        else if (frame_pool_) return; // (another thread swapped: leave that pool alone)
        frame_pool_thread_ = self;
        frame_pool_ = objc_autoreleasePoolPush();
    }
    void swap() override {
        cycle_frame_pool();
        if (replay60_) {
            real23_ = (thread_cpu_seconds() - replay60_frame_start_) * 1000;
            replay60_real_cpu_ += real23_ * .001;
            if (flare34_ || noStall34_) logFlare34();
            if (measure23_) {
                replay_scan_valid_ = false;
                const double t23 = now_seconds();
                period23_ = (t23 - swap23_) * 1000;
                swap23_ = t23;
                prepared23_ = false;
                planned23_ = 0;
            }
            present_pending_ = true; // (frame_shown: the replay's image first, then this one)
        } else {
            present();
            if (n60_times_) {
                n60_gpu_end_frame();
                n60_gpu_resolve();
                n60_gpu_begin_frame();
            }
        }
        if (!pfv_retired_.empty()) pfv_retired_.clear();
        tv_scene_written_ = false;
        tv_active_ = nullptr;
        pre_hud_valid_ = false;
        previous_growth_.swap(frame_growth_);
        frame_growth_.clear();
        last_logical_ = {};
        ++frames_; ++total_frames_;
        ++frame_number_;
#if NFS_IOS
        latch_ios_cube_interval();
#endif
        const double t = now_seconds();
        if (t - window_start_ >= 10.0) {
            sampleProcessCpu(t, false);
            const double n = std::max<uint64_t>(frames_, 1);
            if (std::getenv("NFS_METAL_PASS_STATS"))
                std::fprintf(stderr, "ttt2: gpu: skipped %.1f cube and %.1f DRC draws/frame, %llu native shader warm hits total\n",
                             cube_skips_ / n, drc_skips_ / n, static_cast<unsigned long long>(warm_hits_.load(std::memory_order_relaxed)));
            cube_skips_ = drc_skips_ = 0;
            if (depth_views_) {
                const uint64_t g_stencils = g_stencil_views_ ? g_stencil_views_->exchange(0, std::memory_order_relaxed) : 0;
                std::fprintf(stderr,
                             "nfs: depth_views: views_used=%llu (depth=%llu ro_depth=%llu stencil=%llu) "
                             "fallbacks=%llu (depth=%llu stencil=%llu) g_stencil_views=%llu\n",
                             static_cast<unsigned long long>(depth_views_used_ + stencil_views_used_),
                             static_cast<unsigned long long>(depth_views_used_),
                             static_cast<unsigned long long>(depth_views_ro_used_),
                             static_cast<unsigned long long>(stencil_views_used_),
                             static_cast<unsigned long long>(depth_views_fallback_ + stencil_views_fallback_),
                             static_cast<unsigned long long>(depth_views_fallback_),
                             static_cast<unsigned long long>(stencil_views_fallback_),
                             static_cast<unsigned long long>(g_stencils));
                depth_views_used_ = depth_views_ro_used_ = depth_views_fallback_ = 0;
                stencil_views_used_ = stencil_views_fallback_ = 0;
            }
            if (draw_cache_) {
                std::fprintf(stderr,
                             "nfs: draw_cache: binds skipped=%llu done=%llu (tex=%llu/%llu const=%llu/%llu) "
                             "lookups_skipped shader=%llu/%llu pipe=%llu/%llu dss=%llu/%llu bytes_saved=%.2f MB\n",
                             static_cast<unsigned long long>(dc_tex_skipped_ + dc_const_skipped_),
                             static_cast<unsigned long long>(dc_tex_done_ + dc_const_done_),
                             static_cast<unsigned long long>(dc_tex_skipped_),
                             static_cast<unsigned long long>(dc_tex_done_),
                             static_cast<unsigned long long>(dc_const_skipped_),
                             static_cast<unsigned long long>(dc_const_done_),
                             static_cast<unsigned long long>(dc_shader_hits_),
                             static_cast<unsigned long long>(dc_shader_hits_ + dc_shader_misses_),
                             static_cast<unsigned long long>(dc_pipe_hits_),
                             static_cast<unsigned long long>(dc_pipe_hits_ + dc_pipe_misses_),
                             static_cast<unsigned long long>(dc_dss_hits_),
                             static_cast<unsigned long long>(dc_dss_hits_ + dc_dss_misses_),
                             static_cast<double>(dc_bytes_saved_) / 1e6);
                dc_tex_skipped_ = dc_tex_done_ = dc_const_skipped_ = dc_const_done_ = 0;
                dc_shader_hits_ = dc_shader_misses_ = dc_pipe_hits_ = dc_pipe_misses_ = 0;
                dc_dss_hits_ = dc_dss_misses_ = dc_bytes_saved_ = 0;
            }
            if (bt_cp_opt_) {
                std::fprintf(stderr,
                             "nfs: bt_cp_opt: env_hits=%llu/%llu alu_gen_hits=%llu wb_suppressed=%llu\n",
                             static_cast<unsigned long long>(bt_env_hits_),
                             static_cast<unsigned long long>(bt_env_hits_ + bt_env_misses_),
                             static_cast<unsigned long long>(bt_alu_gen_hits_),
                             static_cast<unsigned long long>(bt_wb_suppressed_));
                bt_env_hits_ = bt_env_misses_ = bt_alu_gen_hits_ = 0;
            }
            const double win_sec = std::max(t - window_start_, 1e-6);
            const uint64_t shown_real = shown_ ? shown_->real.exchange(0) : 0;
            const uint64_t shown_gen = shown_ ? shown_->generated.exchange(0) : 0;
            const uint64_t pres_gpu_ns = pres_gpu_ns_.exchange(0, std::memory_order_relaxed);
            const uint64_t pres_gpu_n = pres_gpu_samples_.exchange(0, std::memory_order_relaxed);
            const double pres_gpu_ms = pres_gpu_n ? (pres_gpu_ns * 1e-6) / pres_gpu_n : 0.0;
            const uint64_t draw_wait_ns = pres_drawable_wait_ns_.exchange(0, std::memory_order_relaxed);
            const uint64_t draw_wait_n = pres_drawable_calls_.exchange(0, std::memory_order_relaxed);
            const double draw_wait_ms = draw_wait_n ? (draw_wait_ns * 1e-6) / draw_wait_n : 0.0;
            const uint64_t win_n60_queued = n60_present_queued_;
            const uint64_t win_n60_dropped = n60_present_dropped_;
            const uint64_t win_n60_drop_busy = n60_present_dropped_busy_;
            const uint64_t win_n60_drop_evict = n60_present_dropped_evict_;
            if (n60_present_) {
                std::fprintf(stderr,
                             "nfs: n60_present: made=%llu (%.1f/s) shown=%llu (%.1f/s) queued=%llu dropped=%llu "
                             "(busy=%llu evict=%llu) | pres_gpu=%.2f ms drawable_wait=%.2f ms pace_wait=%.2f ms "
                             "(waits=%llu timeouts=%llu reclaimed=%llu)\n",
                             static_cast<unsigned long long>(frames_), frames_ / win_sec,
                             static_cast<unsigned long long>(shown_real), shown_real / win_sec,
                             static_cast<unsigned long long>(win_n60_queued),
                             static_cast<unsigned long long>(win_n60_dropped),
                             static_cast<unsigned long long>(win_n60_drop_busy),
                             static_cast<unsigned long long>(win_n60_drop_evict),
                             pres_gpu_ms, draw_wait_ms, (pres_pace_wait_ns_ * 1e-6) / n,
                             static_cast<unsigned long long>(pres_pace_waits_),
                             static_cast<unsigned long long>(pres_pace_timeouts_),
                             static_cast<unsigned long long>(pres_pace_reclaimed_));
                n60_present_queued_ = n60_present_dropped_ = 0;
                n60_present_dropped_busy_ = n60_present_dropped_evict_ = 0;
                pres_pace_wait_ns_ = pres_pace_waits_ = pres_pace_timeouts_ = pres_pace_reclaimed_ = 0;
            }
            if (pres_ded_queue_) {
                std::fprintf(stderr, "nfs: pres_ded_queue: submitted=%llu\n",
                             static_cast<unsigned long long>(pres_ded_queue_submitted_.exchange(0, std::memory_order_relaxed)));
            }
            if (n60_fast_draw_) {
                std::fprintf(stderr,
                             "nfs: n60_fast_draw: tex_hits=%llu/%llu samp_hits=%llu/%llu tgt_hits=%llu/%llu "
                             "dc_slots_skipped=%llu fast_idx=%llu\n",
                             static_cast<unsigned long long>(n60_tex_hits_),
                             static_cast<unsigned long long>(n60_tex_hits_ + n60_tex_misses_),
                             static_cast<unsigned long long>(n60_samp_hits_),
                             static_cast<unsigned long long>(n60_samp_hits_ + n60_samp_misses_),
                             static_cast<unsigned long long>(n60_tgt_hits_),
                             static_cast<unsigned long long>(n60_tgt_hits_ + n60_tgt_misses_),
                             static_cast<unsigned long long>(n60_dc_slots_skipped_),
                             static_cast<unsigned long long>(n60_fast_idx_));
                n60_tex_hits_ = n60_tex_misses_ = n60_samp_hits_ = n60_samp_misses_ = 0;
                n60_tgt_hits_ = n60_tgt_misses_ = n60_dc_slots_skipped_ = n60_fast_idx_ = 0;
            }
            if (hd60_metalfx_) {
                std::fprintf(stderr, "nfs: hd60_metalfx: spatial_frames=%llu direct_slot=%llu\n",
                             static_cast<unsigned long long>(hd60_fx_frames_),
                             static_cast<unsigned long long>(hd60_fx_direct_));
                hd60_fx_frames_ = hd60_fx_direct_ = 0;
            }
            if (hd60_copies_) {
                std::fprintf(stderr, "nfs: hd60_copies: cow_aliases=%llu clears_before_copy=%llu scan_blits_elided=%llu\n",
                             static_cast<unsigned long long>(hd60_cow_aliases_),
                             static_cast<unsigned long long>(hd60_clears_before_copy_),
                             static_cast<unsigned long long>(hd60_scan_elided_));
                hd60_cow_aliases_ = hd60_clears_before_copy_ = hd60_scan_elided_ = 0;
            }
            if (hd60_tiles_) {
                std::fprintf(stderr, "nfs: hd60_tiles: present_dontcare=%llu predict_kept=%llu predict_candidates=%llu\n",
                             static_cast<unsigned long long>(hd60_present_dontcare_.exchange(0, std::memory_order_relaxed)),
                             static_cast<unsigned long long>(wide_kept_),
                             static_cast<unsigned long long>(prediction_candidates_));
            }
            if (gpu1080_half_fx_) {
                std::fprintf(stderr, "nfs: gpu1080_half_fx: scaled_full=%llu kept_1x=%llu\n",
                             static_cast<unsigned long long>(gpu1080_half_fx_scaled_),
                             static_cast<unsigned long long>(gpu1080_half_fx_kept_1x_));
            }
            if (gpu1080_fast_cube_) {
                std::fprintf(stderr, "nfs: gpu1080_fast_cube: slices_skipped=%llu slices_copied=%llu mipgen_skipped=%llu mipgen_done=%llu\n",
                             static_cast<unsigned long long>(gpu1080_fc_slices_skipped_),
                             static_cast<unsigned long long>(gpu1080_fc_slices_copied_),
                             static_cast<unsigned long long>(gpu1080_fc_mipgen_skipped_),
                             static_cast<unsigned long long>(gpu1080_fc_mipgen_done_));
                gpu1080_fc_slices_skipped_ = gpu1080_fc_slices_copied_ = 0;
                gpu1080_fc_mipgen_skipped_ = gpu1080_fc_mipgen_done_ = 0;
            }
            if (gpu1080_half_refl_) {
#if NFS_IOS
                std::fprintf(stderr, "nfs: gpu1080_half_refl: cube_interval=%u road_interval=2\n", ios_cube_interval_);
#endif
                std::fprintf(stderr, "nfs: gpu1080_half_refl: skipped_draws cube=%llu chain=%llu road=%llu skipped_clears=%llu skipped_copies=%llu\n",
                             static_cast<unsigned long long>(gpu1080_refl_draws_[1]),
                             static_cast<unsigned long long>(gpu1080_refl_draws_[2]),
                             static_cast<unsigned long long>(gpu1080_refl_draws_[3]),
                             static_cast<unsigned long long>(gpu1080_refl_clears_),
                             static_cast<unsigned long long>(gpu1080_refl_copies_));
                gpu1080_refl_draws_[1] = gpu1080_refl_draws_[2] = gpu1080_refl_draws_[3] = 0;
                gpu1080_refl_clears_ = gpu1080_refl_copies_ = 0;
            }
            if (gpu1080_blit_present_) {
                std::fprintf(stderr, "nfs: gpu1080_blit_present: blits=%llu fallbacks=%llu\n",
                             static_cast<unsigned long long>(gpu1080_blit_present_hits_.exchange(0, std::memory_order_relaxed)),
                             static_cast<unsigned long long>(gpu1080_blit_present_fallbacks_.exchange(0, std::memory_order_relaxed)));
            }
            double win_gpu_hw_ms = -1.0;
            if (n60_times_) {
                auto& gt = gpu::n60_times();
                auto& lt = os::glock::n60_glock_times();
                const uint64_t exec_ns = gt.cp_exec_ns.exchange(0, std::memory_order_relaxed);
                const uint64_t flush_ns = gt.cp_flush_ns.exchange(0, std::memory_order_relaxed);
                const uint64_t idle_ns = gt.cp_idle_ns.exchange(0, std::memory_order_relaxed);
                const uint64_t submits = gt.cp_submits.exchange(0, std::memory_order_relaxed);
                const uint64_t flip_ns = gt.flip_wait_ns.exchange(0, std::memory_order_relaxed);
                const uint64_t ts_ns = gt.gpu_ts_wait_ns.exchange(0, std::memory_order_relaxed);
                const uint64_t vsync_ns = gt.vsync_wait_ns.exchange(0, std::memory_order_relaxed);
                const uint64_t c12_ns = lt.hold_ns[0].exchange(0, std::memory_order_relaxed);
                const uint64_t c0_ns = lt.hold_ns[1].exchange(0, std::memory_order_relaxed);
                const uint64_t c2_ns = lt.hold_ns[2].exchange(0, std::memory_order_relaxed);
                const uint64_t gwait_ns = lt.wait_ns.exchange(0, std::memory_order_relaxed);
                const uint64_t draw_ns = n60_draw_ns_;
                const uint64_t pres_ns = n60_present_ns_;
                n60_draw_ns_ = n60_present_ns_ = 0;
                const uint64_t gpu_n = n60_gpu_samples_;
                const double gpu_render_ms = gpu_n ? (n60_gpu_render_ns_ * 1e-6) / gpu_n : -1.0;
                const double gpu_blit_ms = gpu_n ? (n60_gpu_blit_ns_ * 1e-6) / gpu_n : -1.0;
                const double gpu_total_ms = gpu_n ? ((n60_gpu_render_ns_ + n60_gpu_blit_ns_) * 1e-6) / gpu_n : -1.0;
                win_gpu_hw_ms = gpu_total_ms;
                n60_gpu_render_ns_ = n60_gpu_blit_ns_ = n60_gpu_samples_ = 0;
                const double to_ms = 1e-6 / n;
                const double wall_ms = (t - window_start_) * 1000.0 / n;
                const double fps_w = frames_ / (t - window_start_);
                const double pm4_ms = exec_ns > draw_ns + pres_ns ? (exec_ns - draw_ns - pres_ns) * to_ms : 0.0;
                const double cp_ms = (exec_ns + flush_ns) * to_ms;
                char c2_buf[24]{};
                if (c2_ns > 0) std::snprintf(c2_buf, sizeof(c2_buf), " c2=%.2f", c2_ns * to_ms);
                std::fprintf(stderr,
                             "nfs: n60_times: wall=%.2f ms (%.1f fps) | logic c12=%.2f c0=%.2f%s | "
                             "cp=%.2f (pm4=%.2f encode=%.2f flush=%.2f present=%.2f idle=%.2f submits=%.1f) | "
                             "wait flip=%.2f gpu_ts=%.2f vsync=%.2f glock=%.2f | "
                             "gpu_hw=%.2f ms (render=%.2f blit=%.2f, n=%llu)\n",
                             wall_ms, fps_w, c12_ns * to_ms, c0_ns * to_ms, c2_buf, cp_ms, pm4_ms, draw_ns * to_ms,
                             flush_ns * to_ms, pres_ns * to_ms, idle_ns * to_ms, submits / n,
                             flip_ns * to_ms, ts_ns * to_ms, vsync_ns * to_ms, gwait_ns * to_ms,
                             gpu_total_ms, gpu_render_ms, gpu_blit_ms, static_cast<unsigned long long>(gpu_n));
            }
            if (interp_requested_) {
                std::fprintf(stderr, "ttt2: GPU: native present queued %llu real, %llu generated in %.1f s\n",
                             (unsigned long long)real_presents_, (unsigned long long)extra_presents_, t - window_start_);
                if (shown_) std::fprintf(stderr, "ttt2: GPU: native interpolation missing fresh camera %llu, missing scene depth %llu, HUD layer %llu/%llu\n",
                                         (unsigned long long)missing_camera_, (unsigned long long)missing_depth_,
                                         (unsigned long long)hud_frames_, (unsigned long long)(hud_frames_ + nohud_frames_));
            }
            if (shown_) std::fprintf(stderr, "ttt2: GPU: native display %.1f real/s + %.1f generated/s\n",
                                     shown_real / win_sec, shown_gen / win_sec);
            if (shown_) {
                std::lock_guard lock(shown_->m);
                const uint64_t* b = shown_->bins;
                std::fprintf(stderr, "ttt2: GPU: native pacing: <12ms %llu, ~16.7 %llu, 21-29 %llu, ~33 %llu, >38 %llu; max %.1f ms%c",
                             (unsigned long long)b[0], (unsigned long long)b[1], (unsigned long long)b[2],
                             (unsigned long long)b[3], (unsigned long long)b[4], shown_->max_gap, 10);
                std::fill(std::begin(shown_->bins), std::end(shown_->bins), 0);
                shown_->max_gap = 0;
            }
            if (real_presents_) {
                std::fprintf(stderr, "ttt2: GPU: present CPU ms/frame: drawable1 %.2f, interpolate %.2f, drawable2 %.2f, final flush %.2f, total present %.2f%c",
                             present_wait_[0] * 1000 / real_presents_, present_wait_[1] * 1000 / real_presents_,
                             present_wait_[2] * 1000 / real_presents_, present_wait_[3] * 1000 / real_presents_,
                             present_wait_[4] * 1000 / real_presents_, 10);
            }
            for (double& w : present_wait_) w = 0;
            if (replay60_) {
                if (reuse26_) log26();
                if (stats23_) {
                    std::fprintf(stderr, "nfs: replay costs pipelines +%zu compile-ms %.2f max-pipeline-ms %.2f "
                        "capture copies-skipped %llu depth-stores-skipped %llu state-cache %d pm4-log %d\n",
                        pipelines_.size() - prior_pipelines_, (compile_seconds_ - prior_compile_) * 1000,
                        max_pipeline_ * 1000, (unsigned long long)savedCopies_, (unsigned long long)savedStores_,
                        int(async24_ && cacheState_), int(needs_frame_log_data()));
                    prior_pipelines_ = pipelines_.size();
                    prior_compile_ = compile_seconds_;
                    max_pipeline_ = 0;
                    savedCopies_ = savedStores_ = 0;
                }
                if (async24_) log24(t - window_start_);
                if (measure23_) log23(t - window_start_);
                const double f = std::max<uint64_t>(frames_, 1);
                std::fprintf(stderr, "nfs: replay60: command processor per title frame: real %.2f ms CPU, replay %.2f ms CPU "
                                     "(%.2f ms wall); %llu replays, %llu queued with a replay image in %.1f s\n",
                             replay60_real_cpu_ * 1000 / f, replay60_cpu_ * 1000 / f, replay60_wall_ * 1000 / f,
                             (unsigned long long)replay60_count_, (unsigned long long)extra_presents_, t - window_start_);
                if (replay_blend_) {
                    std::fprintf(stderr, "nfs: replay60: blending: %.0f%% of 3D draws paired, %.1f blocks blended/frame, %llu cuts, "
                                         "%llu draw-order mismatches, %llu overflows\n",
                                 rb_scene_ ? 100.0 * rb_matched_ / rb_scene_ : 0.0, rb_blended_ / f,
                                 (unsigned long long)rb_cut_, (unsigned long long)rb_mismatch_, (unsigned long long)rb_overflow_);
                    std::fprintf(stderr, "nfs: replay60: recorded per frame: %.0f 3D draws, %.0f block slots, %.0f register slots; "
                                         "%.1f/frame left unblended (no close pair)\n",
                                 rb_draws3d_ / f, rb_slots_ / f, rb_reg_slots_ / f, rb_far_ / f);
                    if (position_only_) {
                        std::fprintf(stderr, "nfs: replay60 POSONLY: %llu VS analysed total, %llu with mask, %llu unknown, "
                                             "%llu 3D replay draws blended / %llu held this window\n",
                                     (unsigned long long)position_analyzed_, (unsigned long long)position_known_,
                                     (unsigned long long)(position_analyzed_ - position_known_),
                                     (unsigned long long)position_moved_, (unsigned long long)(position_draws_ - position_moved_));
                        if (frame_number_ >= position_report_frame_) report_position_coverage();
                        position_draws_ = position_moved_ = 0;
                    }
                    if (position_only_ == 4) {
                        std::fprintf(stderr, "nfs: replay60 selective: %llu frames, %llu cuts/still-camera skips, %.0f camera draws/frame, "
                                             "%.1f objects blended/frame, %.1f held (not close), %.1f still but for shared rows, "
                                             "%.1f shared rows/frame, %.1f lighting draws/frame, %.1f static props/frame, %.1f wheel draws/frame (%.1f held), %.1f rows made to agree/frame\n",
                                     (unsigned long long)sel_frames_, (unsigned long long)sel_cut_, sel_cam_ / f, sel_obj_ / f,
                                     sel_obj_far_ / f, sel_shared_ / f, sel_shared_rows_ / f, sel_light_ / f, sel_prop_ / f, sel_wheel_ / f, sel_wheel_held_ / f, sel_row_shared_ / f);
                        sel_frames_ = sel_cut_ = sel_cam_ = sel_obj_ = sel_obj_far_ = sel_shared_ = sel_shared_rows_ = 0;
                        sel_light_ = sel_prop_ = sel_wheel_ = sel_wheel_held_ = sel_row_shared_ = 0;
                        if (player_shadow_) {
                            std::fprintf(stderr, "nfs: player shadow casters moved: %.1f/frame\n", player_shadow_draws_ / f);
                            player_shadow_draws_ = 0;
                        }
                        std::fprintf(stderr, "nfs: in-between skipped as cut: no camera/not consecutive %llu, big turn %llu, fov jump %llu; fov drift blended %llu\n",
                                     (unsigned long long)cut_why_[0], (unsigned long long)cut_why_[1], (unsigned long long)cut_why_[2], (unsigned long long)cut_why_[3]);
                        cut_why_[0] = cut_why_[1] = cut_why_[2] = cut_why_[3] = 0;
                        if (glow_cam_) { std::fprintf(stderr, "nfs: light glow draws on half camera: %.1f/frame\n", sel_glow_ / f); sel_glow_ = 0; }
                    }
                    rb_far_ = 0;
                    rb_scene_ = rb_matched_ = rb_blended_ = rb_mismatch_ = rb_cut_ = rb_overflow_ = 0;
                    rb_draws3d_ = rb_slots_ = rb_reg_slots_ = 0;
                }
                replay60_real_cpu_ = replay60_cpu_ = replay60_wall_ = 0;
                replay60_count_ = 0;
            }
            real_presents_ = extra_presents_ = 0;
            missing_camera_ = missing_depth_ = hud_frames_ = nohud_frames_ = 0;
            if ((copy_alias_ || shadow_atlas_on_) && std::getenv("NFS_METAL_PASS_STATS")) {
                std::fprintf(stderr, "ttt2: gpu: target aliases %.1f, preserving detaches %.1f, shadow band passes %.1f, band in/out %.1f/%.1f per frame\n",
                             shared_copies_ / n, preserved_copies_ / n, band_passes_ / n, bands_in_ / n, bands_out_ / n);
            }
            shared_copies_ = preserved_copies_ = band_passes_ = bands_in_ = bands_out_ = 0;
            std::fprintf(stderr,
                         "ttt2: gpu: %.1f frames/s, %.0f draws per frame (%.0f skipped), %.0f clears (+%.0f DMA), %.0f copies, "
                         "%.1f passes, %zu targets, %zu textures, %zu shaders, %zu pipelines; %.1f ms GPU busy per "
                         "frame (native Metal)\n",
                         frames_ / (t - window_start_), draws_ / n, skipped_ / n, clears_ / n, dma_clears_ / n, copies_ / n, passes_ / n,
                         targets_.size(), textures_.size(), shaders_by_glsl_.size(), pipelines_.size(),
                         gpu_busy_seconds_.exchange(0.0) * 1000.0 / n);
            {
                double win_run_ms = 0.0;
                {
                    std::lock_guard l(union_->m);
                    win_run_ms = union_->total * 1000.0 / n;
                    std::fprintf(stderr, "ttt2: gpu: %.1f ms GPU running per frame (overlap counted once)%c", win_run_ms, 10);
                    union_->total = 0;
                }
                if (shown_) {
                    const uint64_t cur_dropped = present_dropped_.load(std::memory_order_relaxed);
                    const uint64_t total_dropped = n60_present_ ? win_n60_dropped : (cur_dropped - prev_present_dropped_);
                    prev_present_dropped_ = cur_dropped;
                    std::fprintf(stderr,
                                 "nfs: honest_fps: made=%.1f/s (%llu) shown=%.1f/s (%llu) dropped=%llu "
                                 "| gpu_hw=%.2f run=%.2f pres_gpu=%.2f ms\n",
                                 frames_ / win_sec, static_cast<unsigned long long>(frames_),
                                 shown_real / win_sec, static_cast<unsigned long long>(shown_real),
                                 static_cast<unsigned long long>(total_dropped),
                                 win_gpu_hw_ms, win_run_ms, pres_gpu_ms);
                }
            }
            if (std::getenv("NFS_METAL_PASS_STATS")) {
                std::string line = "ttt2: gpu: passes end per frame:";
                for (auto& [why, count] : pass_ends_) {
                    char b[96];
                    std::snprintf(b, sizeof(b), " %s %.1f;", why.c_str(), count / n);
                    line += b;
                }
                std::fprintf(stderr, "%s%c", line.c_str(), 10);
            }
            pass_ends_.clear();
            if (std::getenv("NFS_METAL_PASS_STATS")) {
                std::string line = "ttt2: gpu: pass ends MB stored per frame (and >=1024 wide):";
                for (auto& [why, b] : pass_end_bytes_) {
                    char t[112];
                    std::snprintf(t, sizeof(t), " %s %.1f MB (%.1f);", why.c_str(), b / n / 1e6, big_pass_ends_[why] / n);
                    line += t;
                }
                std::fprintf(stderr, "%s%c", line.c_str(), 10);
            }
            pass_end_bytes_.clear();
            big_pass_ends_.clear();
            if (std::getenv("NFS_METAL_PASS_STATS"))
                std::fprintf(stderr, "ttt2: gpu: wide layout subset=%d predict=%d kept %.1f/frame, predicted openings %llu, candidates %llu, PSO fallbacks %llu (%llu frames)\n",
                             subset_on_, predict_on_, wide_kept_ / n, (unsigned long long)wide_predicted_,
                             (unsigned long long)prediction_candidates_, (unsigned long long)prediction_fallbacks_,
                             (unsigned long long)frames_);
            prediction_candidates_ = prediction_fallbacks_ = 0;
            wide_kept_ = wide_predicted_ = 0;
            if (!copytex_counts_.empty()) {
                std::string line = "ttt2: gpu: target copies per frame:";
                for (auto& [a, c] : copytex_counts_) {
                    char b[64];
                    std::snprintf(b, sizeof(b), " %08X %.1f;", a, c / n);
                    line += b;
                }
                std::fprintf(stderr, "%s%c", line.c_str(), 10);
                copytex_counts_.clear();
            }
            window_start_ = t;
            frames_ = draws_ = skipped_ = clears_ = copies_ = passes_ = dma_clears_ = 0;
        }
    }

    void invalidate(uint32_t address, uint32_t size, uint32_t coherency_flags) override {
        if (size == 0 || !(coherency_flags & (1u << 23)) || size >= 0x80000000u) return;
        mark_textures_dirty(address, uint64_t{address} + size);
    }
    void textures_dirty(uint32_t address, uint32_t size) override {
        if (size != 0) mark_textures_dirty(address, uint64_t{address} + size);
    }
    // NFS clears its G-buffer, light buffers and shadow maps with DMA fills, not GX2 clears: the targets a fill
    // covers take its value, in command order (gpu/vulkan/targets.cpp dma_fill).
    void dma_fill(uint32_t address, uint32_t value, uint32_t size) override {
        if (trace_replay_frame()) trace_op("dma-request", 0, address, size);
        if (!replaying_) note_cpu_write(address, size, false); // (a replay's fills change no guest memory)
        static const bool off = std::getenv("NFS_METAL_NO_DMA_CLEAR") != nullptr;
        if (off) return;
        const uint64_t end = uint64_t{address} + size;
        const uint32_t word = __builtin_bswap32(value);
        const auto half = [](uint32_t h) -> double {
            const uint32_t sgn = (h >> 15) & 1, e = (h >> 10) & 0x1F, m = h & 0x3FF;
            const double v = e == 0 ? std::ldexp(static_cast<double>(m), -24)
                             : e == 31 ? (m ? NAN : INFINITY)
                                       : std::ldexp(static_cast<double>(m | 0x400), static_cast<int>(e) - 25);
            return sgn ? -v : v;
        };
        const auto small = [](uint32_t bits, uint32_t mb) -> double {
            const uint32_t e = bits >> mb, m = bits & ((1u << mb) - 1);
            if (e == 0) return std::ldexp(static_cast<double>(m), -14 - static_cast<int>(mb));
            if (e == 31) return m ? double(NAN) : double(INFINITY);
            return std::ldexp(static_cast<double>(m | (1u << mb)), static_cast<int>(e) - 15 - static_cast<int>(mb));
        };
        const auto srgb = [](double c) { return c <= 0.04045 ? c / 12.92 : std::pow((c + 0.055) / 1.055, 2.4); };
        for (auto& tp : targets_) {
            Target* t = tp.get();
            if (t->address < address || t->end > end) continue;
            if (replaying_ && producer26(t)) continue;
            const MTLPixelFormat pf = t->texture.pixelFormat;
            bool ok = true;
            if (t->depth) {
                double depth = 1;
                uint32_t stencil = 0;
                if (pf == MTLPixelFormatDepth16Unorm) depth = (word & 0xFFFF) / 65535.0;
                else if (pf == MTLPixelFormatDepth32Float_Stencil8) {
                    depth = (word >> 8) / 16777215.0;
                    stencil = word & 0xFF;
                } else if (pf == MTLPixelFormatDepth32Float) depth = std::bit_cast<float>(word);
                else ok = false;
                if (!ok) continue;
                if (pass_uses(t)) end_pass("dma fill");
                t->pending_clear = true;
                t->clear_depth = true;
                t->clear_depth_value = std::clamp(depth, 0.0, 1.0);
                t->clear_stencil = has_stencil(pf);
                t->clear_stencil_value = stencil;
            } else {
                double c[4] = {0, 0, 0, 0};
                const auto byte = [&](int i) { return ((word >> (8 * i)) & 0xFF) / 255.0; };
                switch (pf) {
                case MTLPixelFormatRGBA8Unorm: for (int i = 0; i < 4; ++i) c[i] = byte(i); break;
                case MTLPixelFormatRGBA8Unorm_sRGB:
                    for (int i = 0; i < 3; ++i) c[i] = srgb(byte(i));
                    c[3] = byte(3);
                    break;
                case MTLPixelFormatRG11B10Float:
                    c[0] = small(word & 0x7FF, 6);
                    c[1] = small((word >> 11) & 0x7FF, 6);
                    c[2] = small(word >> 22, 5);
                    c[3] = 1;
                    break;
                case MTLPixelFormatRGBA16Float:
                    c[0] = c[2] = half(word & 0xFFFF);
                    c[1] = c[3] = half(word >> 16);
                    break;
                case MTLPixelFormatRG16Float:
                    c[0] = half(word & 0xFFFF);
                    c[1] = half(word >> 16);
                    break;
                case MTLPixelFormatR32Float: c[0] = std::bit_cast<float>(word); break;
                case MTLPixelFormatR32Uint: c[0] = word; break;
                default:
                    ok = word == 0 || word == 0xFFFFFFFFu;
                    if (word == 0xFFFFFFFFu) c[0] = c[1] = c[2] = c[3] = 1;
                    break;
                }
                if (!ok) {
                    report_once("DMA fill over a target of a format not converted, value", value);
                    continue;
                }
                if (pass_uses(t)) end_pass("dma fill");
                t->pending_clear = true;
                t->clear_color = MTLClearColorMake(c[0], c[1], c[2], c[3]);
            }
            t->written = ++events_;
            note_written(t);
            if (trace_replay_frame()) trace_op("dma-target-clear", 0, t->address, value);
            ++dma_clears_;
        }
    }

    void cpu_invalidated(uint32_t address, uint32_t size) override { note_cpu_write(address, size, true); }
    void cpu_wrote(uint32_t address, uint32_t size) override { note_cpu_write(address, size, false); }

    void sync() override { wait_for(flush()); }

    // Write-backs whose copies finished: into guest memory, tiled as the title laid the target out.
    void retired(uint64_t value) override {
        for (;;) {
            WriteBack w;
            {
                std::lock_guard lock(write_back_mutex_);
                if (write_backs_.empty() || write_backs_.front().value > value) return;
                w = write_backs_.front();
                write_backs_.pop_front();
            }
            if (guest_memory_committed(w.address, w.bytes)) {
                TiledLevel level{};
                level.data = guest_pointer(w.address);
                level.base256b = w.base_reg;
                level.tile_mode = w.tile_mode;
                level.bpp = w.bpp;
                level.pitch = w.pitch;
                level.height = w.height;
                level.slices = 1;
                level.samples = 1;
                tile(level, w.pitch, w.height, 0, 1, static_cast<const uint8_t*>(w.buffer.contents));
            }
            std::lock_guard lock(write_back_mutex_);
            write_back_free_.push_back(w.buffer);
        }
    }

    // Uploads to textures the current command buffer has not touched go into a command buffer committed just
    // before it: same result (nothing earlier in this one reads them), and they no longer end its render pass.
    id<MTLCommandBuffer> early_ = nil;
    id<MTLBlitCommandEncoder> early_blit_ = nil;
    uint64_t early_uploads_ = 0;
    id<MTLBlitCommandEncoder> early_blit() {
        if (early_blit_ == nil) {
            if (early_ == nil) early_ = [queue_ commandBuffer];
            early_blit_ = [early_ blitCommandEncoder];
        }
        return early_blit_;
    }
    void commit_early() {
        if (early_ == nil) return;
        [early_blit_ endEncoding];
        early_blit_ = nil;
        std::atomic<double>* busy = &gpu_busy_seconds_;
        UnionBusy* ub = union_.get();
        auto sample23 = gpu23_;
        const unsigned stage23 = stage23_;
        if (sample23) ++sample23->pending;
        [early_ addCompletedHandler:^(id<MTLCommandBuffer> done) {
            const double s = done.GPUEndTime - done.GPUStartTime;
            if (sample23) sample23->finish(stage23, s, done.status == MTLCommandBufferStatusCompleted);
            if (s > 0 && s < 1) {
                double old = busy->load();
                while (!busy->compare_exchange_weak(old, old + s)) {}
            }
            { std::lock_guard l(ub->m); const double a = std::max(done.GPUStartTime, ub->last_end); if (done.GPUEndTime > a && done.GPUEndTime - a < 1) ub->total += done.GPUEndTime - a; ub->last_end = std::max(ub->last_end, done.GPUEndTime); }
        }];
        nfs_gpu_commit(early_);
        early_ = nil;
    }

    uint64_t flush() override {
        if (static const char* tf = std::getenv("NFS_METAL_TRACE_FLUSH"); tf && frame_number_ == uint64_t(std::atoll(tf)) && cmd_ != nil) {
            void* bt[8];
            const int n = backtrace(bt, 8);
            char** names = backtrace_symbols(bt, n);
            std::fprintf(stderr, "flushtrace f%llu draws %llu pass %s:%c", (unsigned long long)frame_number_, (unsigned long long)draws_,
                         pass_ ? "open" : "none", 10);
            for (int i = 1; i < n && names; ++i) std::fprintf(stderr, "   %s%c", names[i], 10);
            std::free(names);
        }
        copy_write_backs();
        end_encoders();
        commit_early();
        if (cmd_ != nil) {
            const uint64_t value = ++submitted_;
            id<MTLCommandBuffer> c = cmd_;
            cmd_ = nil;
            std::atomic<double>* busy = &gpu_busy_seconds_;
            UnionBusy* ub = union_.get();
            std::atomic<uint64_t>* completed = &completed_;
            auto sample23 = gpu23_;
            const unsigned stage23 = stage23_;
            if (sample23) ++sample23->pending;
            [c addCompletedHandler:^(id<MTLCommandBuffer> done) {
                const double s = done.GPUEndTime - done.GPUStartTime;
                if (sample23) sample23->finish(stage23, s, done.status == MTLCommandBufferStatusCompleted);
                if (s > 0 && s < 1) {
                    double old = busy->load();
                    while (!busy->compare_exchange_weak(old, old + s)) {}
                }
                { std::lock_guard l(ub->m); const double a = std::max(done.GPUStartTime, ub->last_end); if (done.GPUEndTime > a && done.GPUEndTime - a < 1) ub->total += done.GPUEndTime - a; ub->last_end = std::max(ub->last_end, done.GPUEndTime); }
                uint64_t prev = completed->load();
                while (prev < value && !completed->compare_exchange_weak(prev, value)) {}
                if (done.status == MTLCommandBufferStatusError) {
                    static int said = 0;
                    if (said++ < 5) {
                        std::fprintf(stderr, "ttt2: gpu: Metal command buffer failed: %s\n",
                                     done.error.localizedDescription.UTF8String);
                    }
                }
            }];
            if (streamDirty24_ && streamEvent24_) {
                [c encodeSignalEvent:streamEvent24_ value:++streamVersion24_];
                streamDirty24_ = false;
            }
            if (!nfs_gpu_commit(c)) return --submitted_;
            std::lock_guard lock(in_flight_mutex_);
            in_flight_.push_back({value, c});
            while (in_flight_.size() > 64) in_flight_.pop_front();
        }
        return submitted_;
    }

    void wait_for(uint64_t value) override {
        if (completed_.load() >= value) return;
        id<MTLCommandBuffer> c = nil;
        {
            std::lock_guard lock(in_flight_mutex_);
            for (auto it = in_flight_.rbegin(); it != in_flight_.rend(); ++it) {
                if (it->first <= value) {
                    c = it->second;
                    break;
                }
            }
        }
        if (c != nil) [c waitUntilCompleted];
    }

private:
    // --------------------------------------------------------------- commands
    id<MTLCommandBuffer> cmd() {
        if (cmd_ == nil) cmd_ = [queue_ commandBuffer];
        return cmd_;
    }
    id<MTLBlitCommandEncoder> blit_encoder(const char* why = "blit") {
        end_pass(why);
        if (blit_ == nil) {
            if (time_buffer_ != nil && total_frames_ == time_frame_req_ && timed_.size() < 1024) {
                MTLBlitPassDescriptor* bd = [MTLBlitPassDescriptor blitPassDescriptor];
                TimedPass tp;
                tp.sample = static_cast<uint32_t>(timed_.size() * 4);
                tp.label = std::string("BLIT ") + why;
                tp.blit = true;
                bd.sampleBufferAttachments[0].sampleBuffer = time_buffer_;
                bd.sampleBufferAttachments[0].startOfEncoderSampleIndex = tp.sample;
                bd.sampleBufferAttachments[0].endOfEncoderSampleIndex = tp.sample + 1;
                timed_.push_back(std::move(tp));
                blit_ = [cmd() blitCommandEncoderWithDescriptor:bd];
            } else if (n60_times_ && !replay60_ && n60_gpu_cur_ >= 0 &&
                       n60_gpu_ring_[n60_gpu_cur_].passes.size() < kN60GpuMaxPasses) {
                auto& slot = n60_gpu_ring_[n60_gpu_cur_];
                const uint32_t sample = static_cast<uint32_t>(slot.passes.size() * 4);
                MTLBlitPassDescriptor* bd = [MTLBlitPassDescriptor blitPassDescriptor];
                bd.sampleBufferAttachments[0].sampleBuffer = slot.buffer;
                bd.sampleBufferAttachments[0].startOfEncoderSampleIndex = sample;
                bd.sampleBufferAttachments[0].endOfEncoderSampleIndex = sample + 1;
                slot.passes.push_back({sample, true});
                blit_ = [cmd() blitCommandEncoderWithDescriptor:bd];
            } else {
                blit_ = [cmd() blitCommandEncoder];
            }
        }
        return blit_;
    }
    void end_blit() {
        if (blit_ != nil) {
            [blit_ endEncoding];
            blit_ = nil;
        }
    }
    std::unordered_map<std::string, uint64_t> pass_ends_;
    std::unordered_map<uint32_t, uint64_t> copytex_counts_;
    uint64_t total_frames_ = 0;
    bool timing_pass_ = false;
    // NFS_METAL_PASS_TIME=<frame>: GPU time of every render pass of that frame (stage-boundary timestamps).
    struct TimedPass {
        std::string label;
        uint32_t sample = 0;
        uint64_t draws_start = 0, draws = 0;
        bool blit = false;
    };
    uint64_t time_frame_req_ = UINT64_MAX;
    uint64_t pass_time_at_ = UINT64_MAX;
    id<MTLCounterSampleBuffer> time_buffer_ = nil;
    std::vector<TimedPass> timed_;
    uint64_t time_frame_ = 0;
    bool time_reported_ = false;
    void report_pass_times() {
        NSData* data = [time_buffer_ resolveCounterRange:NSMakeRange(0, timed_.size() * 4)];
        if (data == nil) {
            std::fprintf(stderr, "ttt2: gpu: pass times: resolve failed%c", 10);
            return;
        }
        const auto* ts = static_cast<const MTLCounterResultTimestamp*>(data.bytes);
        struct Row { double t, v, f0, f1; const TimedPass* p; };
        std::vector<Row> rows;
        double total = 0, vtotal = 0, first = 0, last = 0;
        for (const TimedPass& tp : timed_) {
            auto ok = [](uint64_t v) { return v != MTLCounterErrorValue && v != 0; };
            const uint64_t vs = ts[tp.sample].timestamp, ve = ts[tp.sample + 1].timestamp;
            const uint64_t fs = ts[tp.sample + 2].timestamp, fe = ts[tp.sample + 3].timestamp;
            // Fragment work only (vertex work of later passes runs early, overlapping); vertex if no fragments.
            const double t = tp.blit ? (ok(vs) && ok(ve) && ve > vs ? double(ve - vs) : 0) : ok(fs) && ok(fe) && fe > fs ? double(fe - fs) : ok(vs) && ok(ve) && ve > vs ? double(ve - vs) : 0;
            const double v = !tp.blit && ok(vs) && ok(ve) && ve > vs ? double(ve - vs) : 0;
            const double a = ok(vs) ? double(vs) : ok(fs) ? double(fs) : 0, b = ok(fe) ? double(fe) : ok(ve) ? double(ve) : 0;
            if (a > 0 && (first == 0 || a < first)) first = a;
            if (b > last) last = b;
            rows.push_back({t, v, a, b, &tp});
            total += t;
            vtotal += v;
        }
        std::fprintf(stderr, "ttt2: gpu: pass times, frame %llu: %zu passes, sum %.0f ticks, vertex sum %.3f ms, span first..last %.3f ms%c", (unsigned long long)time_frame_, rows.size(), total, vtotal / 1e6, (last - first) / 1e6, 10);
        for (size_t i = 0; i < rows.size(); ++i) {
            std::fprintf(stderr, "passtime %3zu %5.1f%% %7.3f ms %6llu draws %s | v %.3f at %.3f..%.3f%c", i, total > 0 ? 100 * rows[i].t / total : 0, rows[i].t / 1e6,
                         (unsigned long long)rows[i].p->draws, rows[i].p->label.c_str(), rows[i].v / 1e6,
                         first > 0 && rows[i].f0 > 0 ? (rows[i].f0 - first) / 1e6 : -1.0, first > 0 && rows[i].f1 > 0 ? (rows[i].f1 - first) / 1e6 : -1.0, 10);
        }
    }
    std::unordered_map<std::string, uint64_t> pass_end_bytes_, big_pass_ends_;
    void end_pass(const char* why = "other") {
        if (pass_ != nil) {
            ++pass_ends_[why];
            if (!timed_.empty() && timing_pass_ && !timed_.back().blit) {
                timed_.back().draws = draws_ - timed_.back().draws_start;
                timed_.back().label += std::string(" end:") + why;
                timing_pass_ = false;
            }
            {
                uint64_t bytes = 0; // what the tile memory stores back (and the next pass loads) for this pass
                for (const Target* a : pass_targets_.colors)
                    if (a) bytes += uint64_t{pass_width_} * pass_height_ * vk::color_format(a->format).bytes;
                if (pass_targets_.depth) bytes += uint64_t{pass_width_} * pass_height_ * 4;
                pass_end_bytes_[why] += bytes;
                if (pass_width_ >= 1024) ++big_pass_ends_[why];
            }
            [pass_ endEncoding];
            pass_ = nil;
            atlas_pass_ = false;
            pass_depth_written_ = false;
            pass_depth_sampled_ = false;
            pass_targets_ = {};
            last_logical_ = {};
            predicted_prefix_ = false;
            bound_pipeline_ = nil;
            bound_dss_ = nil;
            state_ = {};
            if (draw_cache_) reset_draw_cache_pass();
        }
    }
    // The encoder's dynamic state, so a draw sets only what changed.
    struct EncoderState {
        bool valid = false;
        MTLViewport viewport{};
        MTLScissorRect scissor{};
        int cull = -1, winding = -1, fill = -1, clip = -1;
        float bias[3] = {NAN, NAN, NAN};
        float blend[4] = {NAN, NAN, NAN, NAN};
        int64_t stencil_ref = -1;
    } state_;
    void end_encoders(const char* why = "flush") {
        end_pass(why);
        end_blit();
    }
    bool pass_uses(const Target* t) const {
        if (pass_ == nil) return false;
        return pass_targets_.depth == t || std::find(pass_targets_.colors.begin(), pass_targets_.colors.end(), t) != pass_targets_.colors.end();
    }

    // Upload memory: 16 MiB shared chunks, reused once the GPU finished the command buffers that used them.
    uint8_t* upload(size_t bytes, size_t align, __strong id<MTLBuffer>& buffer, size_t& offset) {
        if (current_chunk_ < 0 || chunks_[current_chunk_].used + bytes + align > chunks_[current_chunk_].size) {
            current_chunk_ = -1;
            const uint64_t done = completed_.load();
            for (size_t i = 0; i < chunks_.size(); ++i) {
                if (chunks_[i].last_use <= done && chunks_[i].size >= bytes + align &&
                    (!async24_ || chunks_[i].lease.use_count() <= 1)) {
                    current_chunk_ = static_cast<int>(i);
                    chunks_[i].used = 0;
                    break;
                }
            }
            if (current_chunk_ < 0) {
                const size_t size = std::max<size_t>(16u << 20, bytes + align);
                chunks_.push_back({[device_ newBufferWithLength:size options:MTLResourceStorageModeShared |
                                                                              MTLResourceCPUCacheModeWriteCombined],
                                   size, 0, 0});
                current_chunk_ = static_cast<int>(chunks_.size() - 1);
            }
        }
        Chunk& c = chunks_[current_chunk_];
        c.used = (c.used + align - 1) / align * align;
        offset = c.used;
        c.used += bytes;
        c.last_use = submitted_ + 1; // the command buffer being encoded
        buffer = c.buffer;
        return static_cast<uint8_t*>(c.buffer.contents) + offset;
    }
    // Dedicated real-frame DrawConstants ring for NFS_DRAW_CACHE=1, kept separate from
    // chunks_ / current_chunk_ so index uploads and Tape24::leases match NFS_DRAW_CACHE=0.
    struct DcChunk {
        id<MTLBuffer> buffer;
        size_t size, used;
        uint64_t last_use;
    };
    std::vector<DcChunk> dc_chunks_;
    int dc_current_chunk_ = -1;
    uint8_t* upload_dc(size_t bytes, size_t align, __strong id<MTLBuffer>& buffer, size_t& offset) {
        if (dc_current_chunk_ < 0 ||
            dc_chunks_[dc_current_chunk_].used + bytes + align > dc_chunks_[dc_current_chunk_].size) {
            dc_current_chunk_ = -1;
            const uint64_t done = completed_.load();
            for (size_t i = 0; i < dc_chunks_.size(); ++i) {
                if (dc_chunks_[i].last_use <= done && dc_chunks_[i].size >= bytes + align) {
                    dc_current_chunk_ = static_cast<int>(i);
                    dc_chunks_[i].used = 0;
                    break;
                }
            }
            if (dc_current_chunk_ < 0) {
                const size_t size = std::max<size_t>(8u << 20, bytes + align);
                id<MTLBuffer> b = [device_ newBufferWithLength:size
                                                       options:MTLResourceStorageModeShared |
                                                               MTLResourceCPUCacheModeWriteCombined];
                if (b == nil) {
                    buffer = nil;
                    offset = 0;
                    return nullptr;
                }
                dc_chunks_.push_back({b, size, 0, 0});
                dc_current_chunk_ = static_cast<int>(dc_chunks_.size() - 1);
            }
        }
        DcChunk& c = dc_chunks_[dc_current_chunk_];
        c.used = (c.used + align - 1) / align * align;
        offset = c.used;
        c.used += bytes;
        c.last_use = submitted_ + 1;
        buffer = c.buffer;
        return static_cast<uint8_t*>(c.buffer.contents) + offset;
    }
    struct Chunk {
        id<MTLBuffer> buffer;
        size_t size, used;
        uint64_t last_use;
        std::shared_ptr<int> lease{};
    };
    std::vector<Chunk> chunks_;
    int current_chunk_ = -1;

    // ----------------------------------------------------------- guest memory
    void init_guest_memory() {
        struct Range {
            uint32_t base, size;
        };
        const Range ranges[] = {{layout::kMem2Base, layout::kMem2End - layout::kMem2Base},
                                {layout::kMem1Base, layout::kMem1Size}};
        for (const Range& r : ranges) {
            uint32_t size = 0;
            while (size < r.size && guest_memory_committed(r.base + size, 0x10000)) size += 0x10000;
            if (size == 0) continue;
            id<MTLBuffer> b = [device_ newBufferWithBytesNoCopy:guest_pointer(r.base)
                                                         length:size
                                                        options:MTLResourceStorageModeShared |
                                                                MTLResourceHazardTrackingModeUntracked
                                                    deallocator:nil];
            if (b == nil) {
                std::fprintf(stderr, "ttt2: GPU: Metal could not map guest memory 0x%08X (+0x%X)\n", r.base, size);
                continue;
            }
            std::fprintf(stderr, "ttt2: GPU: guest memory 0x%08X-0x%08X mapped for Metal (GPU address 0x%llX)\n",
                         r.base, r.base + size - 1, static_cast<unsigned long long>(b.gpuAddress));
            guest_.push_back({r.base, size, b});
            keep_guest_memory_fast(r.base, size);
        }
    }
    abi::Buffer buffer_descriptor(uint32_t address, uint32_t size, uint32_t stride) const {
        if (address == 0 || size == 0) return {0, 0, 0, stride};
        for (const GuestRegion& g : guest_) {
            if (address >= g.base && address - g.base < g.size) {
                const uint64_t device = g.buffer.gpuAddress + (address - g.base);
                return {static_cast<uint32_t>(device), static_cast<uint32_t>(device >> 32),
                        std::min(size, g.size - (address - g.base)), stride};
            }
        }
        return {0, 0, 0, stride};
    }
    struct GuestRegion {
        uint32_t base, size;
        id<MTLBuffer> buffer;
    };
    std::vector<GuestRegion> guest_;

#include "metal_targets.inl.mm"
#include "metal_textures.inl.mm"
#include "metal_shaders_cache.inl.mm"
#include "metal_interp.inl.mm"
#include "metal_replay60.inl.mm"
#include "metal_present.inl.mm"
    // ------------------------------------------------------------------ state
    id<MTLDevice> device_ = nil;
    id<MTLCommandQueue> queue_ = nil;
    id<MTLCommandBuffer> cmd_ = nil;
    id<MTLRenderCommandEncoder> pass_ = nil;
    id<MTLBlitCommandEncoder> blit_ = nil;
    Attachments pass_targets_{}, last_logical_{};
    struct Growth { Attachments from, to; };
    std::vector<Growth> previous_growth_, frame_growth_;
    uint64_t pass_serial_ = 0, wide_kept_ = 0, wide_predicted_ = 0;
    uint64_t prediction_candidates_ = 0, prediction_fallbacks_ = 0;
    static bool enabled_pass_option(const char* name) {
        const char* v = std::getenv(name);
        return v && std::strcmp(v, "1") == 0;
    }
    const bool subset_on_ = !enabled_pass_option("NFS_METAL_NO_PASS_SUBSET");
    const bool predict_on_ = enabled_pass_option("NFS_METAL_PASS_PREDICT") || option("NFS_HD60_TILES");
    bool predicted_prefix_ = false, pass_mergeable_ = false;
    uint32_t pass_width_ = 0, pass_height_ = 0;
    id<MTLRenderPipelineState> bound_pipeline_ = nil;
    id<MTLDepthStencilState> bound_dss_ = nil;
    bool stream_out_pending_ = false;
    bool pass_writes_guest_ = false;
    uint64_t submitted_ = 0;
    std::atomic<uint64_t> completed_{0};
    std::mutex in_flight_mutex_;
    std::deque<std::pair<uint64_t, id<MTLCommandBuffer>>> in_flight_;
    uint64_t events_ = 1;
    uint64_t frame_number_ = 0;
    bool draws_on_ = true;

    float scale_ = 1, scale_x_ = 1, scale_y_ = 1;
    std::vector<std::unique_ptr<Target>> targets_;
    std::unordered_map<uint32_t, std::vector<Target*>> targets_by_addr_;
    std::unordered_map<uint64_t, std::unique_ptr<Texture>> textures_;
    std::unordered_map<uint32_t, std::vector<Texture*>> texture_pages_;
    std::unordered_map<uint64_t, id<MTLSamplerState>> samplers_;
    id<MTLTexture> null_texture_ = nil;
    id<MTLTexture> scan_[2] = {nil, nil};
    // MetalFX interpolation HUD layer (as the Vulkan path's pre_hud_image_): the TV target copied right before
    // the last run of flat draws (the HUD), cropped like the scan. Kill switch NFS_METALFX_INTERP_HUD=0.
    std::unordered_set<const Target*> tv_targets_;
    const Target* tv_active_ = nullptr;
    bool tv_scene_written_ = false, pre_hud_valid_ = false, pre_hud_scan_valid_ = false;
    id<MTLTexture> pre_hud_ = nil, pre_hud_scan_ = nil;
    bool pre_hud_wanted() const {
        static const bool on = [] { const char* e = std::getenv("NFS_METALFX_INTERP_HUD"); return !(e && e[0] == '0'); }();
        return on && interp_requested_;
    }

    shaderc_compiler_t compiler_ = nullptr;
    struct ProgramEntry {
        uint64_t hash;
        Program program;
        bool ok;
    };
    std::unordered_map<uint64_t, ProgramEntry> programs_;
    std::unordered_map<uint64_t, Shader*> shaders_;
    std::unordered_map<uint64_t, std::unique_ptr<Shader>> shaders_by_glsl_;
    std::unordered_map<uint64_t, id<MTLRenderPipelineState>> pipelines_;
    std::unordered_map<uint64_t, id<MTLDepthStencilState>> dss_;
    double compile_seconds_ = 0;
    const bool compactKeys_ = replay60_ && option23("NFS_REPLAY60_RAW_PSO") != 1;
    double prior_compile_ = 0, max_pipeline_ = 0;
    size_t prior_pipelines_ = 0;
    uint64_t savedCopies_ = 0, savedStores_ = 0;

    CAMetalLayer* layer_ = nil;
    id<MTLRenderPipelineState> present_pipeline_ = nil;
    id<MTLSamplerState> present_sampler_ = nil;
    // NFS_SHARPEN=0..1 (launcher "Sharpening"): RCAS strength in present_fs.
    const float sharpness_ = [] {
        const char* v = std::getenv("NFS_SHARPEN");
        return v && *v ? std::clamp(static_cast<float>(std::atof(v)), 0.0f, 1.0f) : 0.0f;
    }();
    // NFS_AA=fxaa (launcher "Anti-aliasing"): FXAA when the TV image is copied to the scan buffer.
    bool fxaa_ = [] {
        const char* v = std::getenv("NFS_AA");
        return v && std::strcmp(v, "fxaa") == 0;
    }();
    id<MTLComputePipelineState> fxaa_pipeline_ = nil;
    id<MTLSamplerState> fxaa_sampler_ = nil;
    uint64_t fxaa_passes_ = 0;

    // FXAA from `src` (its top-left width x height) into `dst`; false when not done (then copy as before).
    bool fxaa_copy(id<MTLTexture> src, id<MTLTexture> dst, uint32_t width, uint32_t height) {
        if (!fxaa_ || src == nil || dst == nil || src.textureType != MTLTextureType2D ||
            !(dst.usage & MTLTextureUsageShaderWrite)) return false;
        if (fxaa_pipeline_ == nil) {
            NSError* error = nil;
            id<MTLLibrary> lib = [device_ newLibraryWithSource:[NSString stringWithUTF8String:kPresentSource]
                                                       options:nil error:&error];
            id<MTLFunction> fn = lib ? [lib newFunctionWithName:@"fxaa_cs"] : nil;
            fxaa_pipeline_ = fn ? [device_ newComputePipelineStateWithFunction:fn error:&error] : nil;
            if (fxaa_pipeline_ == nil) {
                report_once("FXAA pipeline could not be made (NFS_AA=fxaa ignored), fmt", 0);
                fxaa_ = false;
                return false;
            }
            MTLSamplerDescriptor* sd = [MTLSamplerDescriptor new];
            sd.minFilter = sd.magFilter = MTLSamplerMinMagFilterLinear;
            sd.sAddressMode = sd.tAddressMode = MTLSamplerAddressModeClampToEdge;
            fxaa_sampler_ = [device_ newSamplerStateWithDescriptor:sd];
            std::fprintf(stderr, "ttt2: gpu: FXAA on (Metal)%c", 10);
        }
        end_encoders("fxaa");
        id<MTLComputeCommandEncoder> c = [cmd() computeCommandEncoder];
        [c setComputePipelineState:fxaa_pipeline_];
        [c setTexture:src atIndex:0];
        [c setTexture:dst atIndex:1];
        [c setSamplerState:fxaa_sampler_ atIndex:0];
        const uint32_t size[4] = {width, height, static_cast<uint32_t>(src.width), static_cast<uint32_t>(src.height)};
        [c setBytes:size length:sizeof(size) atIndex:0];
        [c dispatchThreads:MTLSizeMake(width, height, 1) threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
        [c endEncoding];
        ++fxaa_passes_;
        return true;
    }

    // Formats a compute shader may write (FXAA's output): not sRGB, not packed/compressed.
    static bool fxaa_writable(MTLPixelFormat f) {
        switch (f) {
        case MTLPixelFormatRGBA8Unorm: case MTLPixelFormatBGRA8Unorm: case MTLPixelFormatRGB10A2Unorm:
        case MTLPixelFormatRGBA16Float: case MTLPixelFormatRG11B10Float: case MTLPixelFormatRGBA32Float:
            return true;
        default:
            return false;
        }
    }
    double frame_seconds_ = 1.0 / 30;

    static bool reportCpu() {
        static const bool enabled = option23("NFS_METAL_CPU_REPORT") == 1;
        return enabled;
    }
    struct CpuScope {
        explicit CpuScope(const char* name) {
            if (reportCpu()) {
                cafe_set_thread_name(name);
                track_thread_cpu(name);
            }
        }
        ~CpuScope() { if (reportCpu()) untrack_thread_cpu(); }
    };
    double priorProcessCpu_ = -1, priorWallCpu_ = 0;
    void sampleProcessCpu(double now, bool prime) {
        if (!reportCpu()) return;
        timespec ts{};
        const double used = clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts) == 0
                          ? double(ts.tv_sec) + 1e-9 * ts.tv_nsec : -1.;
        const double elapsed = now - priorWallCpu_;
        const double cores = elapsed > 0 && priorProcessCpu_ >= 0 && used >= priorProcessCpu_
                           ? (used - priorProcessCpu_) / elapsed : -1.;
        priorWallCpu_ = now;
        priorProcessCpu_ = used;
        const auto threads = thread_cpu_report();
        if (prime) {
            const char* split = std::getenv("NFS_LOCK_SPLIT");
            const char* lock = std::getenv("NFS_GUEST_LOCK");
            std::fprintf(stderr, "nfs: cpu config lock=%s split=%s async=%d index=%d utility-request=%d\n",
                         lock ? lock : "default", split ? split : "g100(default)", int(async24_),
                         int(thread23_), int(thread23_ && option23("NFS_REPLAY60_INDEX_UTILITY")==1));
            return;
        }
        // CPU seconds per wall second. The thread breakdown is a subset of the process.
        std::fprintf(stderr, "nfs: cpu seconds=%.3f process-cores=%.3f tracked %s\n",
                     elapsed, cores, threads.c_str());
    }
    double window_start_ = 0;
    uint64_t frames_ = 0, draws_ = 0, skipped_ = 0, clears_ = 0, copies_ = 0, passes_ = 0, dma_clears_ = 0;
    std::atomic<double> gpu_busy_seconds_{0.0};
    // GPU time with any command buffer running (overlapping buffers counted once).
    struct UnionBusy { std::mutex m; double last_end = 0, total = 0; };
    std::shared_ptr<UnionBusy> union_ = std::make_shared<UnionBusy>();
};

#include "metal_draw.inl.mm"
} // namespace
} // namespace mtl

std::unique_ptr<Backend> make_metal_backend() { return std::make_unique<mtl::Renderer>(); }

} // namespace cafe::gpu
