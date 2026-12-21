    // ---------------------------------------------------------------- targets
    bool upscaled_size_limit(uint32_t width, uint32_t height, uint32_t max_k) const {
        if (scale_x_ == scale_y_ && scale_ >= 1.0f) {
            if (scale_ <= 1 || width < 64) return false;
            for (uint32_t k = 0; k < max_k; ++k) {
                if (height == ((720u >> k) + 15) / 16 * 16 ||
                    ((hd60_metalfx_ || gpu1080_half_fx_) && height == ((704u >> k) + 15) / 16 * 16)) return true;
            }
            return false;
        }
        if ((scale_x_ == 1.0f && scale_y_ == 1.0f) || width < 64 || width <= height) return false;
        for (uint32_t k = 0; k < max_k; ++k) {
            if (height == ((720u >> k) + 15) / 16 * 16 || height == ((704u >> k) + 15) / 16 * 16) return true;
        }
        return false;
    }
    bool upscaled_size(uint32_t width, uint32_t height) const {
        return upscaled_size_limit(width, height, (gpu1080_half_fx_ && scale_ > 1.0f) ? 1u : 4u);
    }

    Target* find_or_make(uint32_t address, uint32_t format, uint32_t pitch, uint32_t height, uint32_t tile_mode,
                         uint32_t base_reg, bool depth) {
        if (const auto it = targets_by_addr_.find(address); it != targets_by_addr_.end()) {
            for (Target* t : it->second) {
                if (t->depth == depth && t->format == format && t->pitch == pitch && t->height == height) {
                    if (!depth) t->base_reg = base_reg;
                    return t;
                }
            }
        }
        const vk::FormatInfo f = depth ? vk::depth_format(format) : vk::color_format(format);
        const MTLPixelFormat pf = metal_format(f.format);
        if (pf == MTLPixelFormatInvalid || f.compressed) {
            report_once(depth ? "unsupported depth buffer format" : "unsupported color buffer format", format);
            return nullptr;
        }
        auto t = std::make_unique<Target>();
        t->address = address;
        t->format = format;
        t->pitch = pitch;
        t->height = height;
        t->tile_mode = tile_mode;
        t->base_reg = base_reg;
        t->depth = depth;
        const bool up = upscaled_size(pitch, height);
        if (gpu1080_half_fx_ && scale_ > 1.0f) {
            if (up) ++gpu1080_half_fx_scaled_;
            else if (upscaled_size_limit(pitch, height, 4u)) ++gpu1080_half_fx_kept_1x_;
        }
        t->scale_x = up ? scale_x_ : 1.0f;
        t->scale_y = up ? scale_y_ : 1.0f;
        const uint32_t bytes = depth ? (f.format == VK_FORMAT_D16_UNORM ? 2u : 4u) : std::max(1u, f.bytes);
        t->end = static_cast<uint32_t>(std::min<uint64_t>(uint64_t{address} + uint64_t{pitch} * height * bytes, 0xFFFFFFFFu));
        MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:pf
                                                                                     width:scaled(pitch, t->scale_x)
                                                                                    height:scaled(height, t->scale_y)
                                                                                 mipmapped:NO];
        // Render targets without PixelFormatView usage keep Apple GPUs' lossless compression (measured 2026-12-09:
        // ~0.35 ms/frame on the M1, pixels within noise, Metal validation clean). A target that ever needs a view in
        // another format is upgraded then (with_pfv) and created with the flag from then on. NFS_METAL_PFV=1: always.
        static const bool always_pfv = std::getenv("NFS_METAL_PFV") != nullptr;
        const bool pfv = always_pfv || pfv_addresses_.count(address);
        d.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead | (pfv ? MTLTextureUsagePixelFormatView : 0);
        d.storageMode = MTLStorageModePrivate;
        t->texture = [device_ newTextureWithDescriptor:d];
        if (t->texture == nil) return nullptr;
        {
            const auto same = [](VkComponentSwizzle c) { return c == VK_COMPONENT_SWIZZLE_IDENTITY; };
            const uint64_t wb_bytes = uint64_t{pitch} * height * f.bytes;
            const bool want_wb = !depth && !up && wb_bytes <= kWriteBackBytes && same(f.swizzle.r) && same(f.swizzle.g) &&
                                 same(f.swizzle.b) && same(f.swizzle.a) && std::getenv("NFS_METAL_NO_WRITE_BACK") == nullptr;
            // Keep small GPU->CPU write-backs (HDR auto-exposure luminance readback) enabled under
            // NFS_BT_CP_OPT=1; suppressing them causes blown-out white exposure in Fairhaven.
            static const bool suppress_wb = [] {
                const char* v = std::getenv("NFS_BT_NO_WRITE_BACK");
                return v != nullptr && v[0] == '1';
            }();
            if (bt_cp_opt_ && suppress_wb && want_wb) {
                t->write_back = false;
                ++bt_wb_suppressed_;
            } else {
                t->write_back = want_wb;
            }
            if (!t->write_back && t->end > t->address && (t->end - t->address) >= 65536u) {
                gpu::register_gpu_only_target_range(t->address, t->end - t->address);
            }
        }
        t->written = ++events_;
        if (std::getenv("TTT2_TRACE_TARGETS")) {
            std::fprintf(stderr, "ttt2: gpu: new %s target 0x%08X fmt 0x%03X %ux%u tile %u scale %gx%g (Metal)\n",
                         depth ? "depth" : "color", address, format, pitch, height, tile_mode,
                         static_cast<double>(t->scale_x), static_cast<double>(t->scale_y));
        }
        targets_.push_back(std::move(t));
        targets_by_addr_[address].push_back(targets_.back().get());
        ++target_epoch_;
        return targets_.back().get();
    }

    Target* color_target(uint32_t base_reg, uint32_t size_reg, uint32_t info_reg) {
        const uint32_t tile_mode = (info_reg >> 8) & 0xF;
        const uint32_t pitch = ((size_reg & 0x3FF) + 1) * 8;
        return find_or_make(strip_swizzle(base_reg << 8, tile_mode), vk::color_buffer_surface_format(info_reg), pitch,
                            (((size_reg >> 10) & 0xFFFFF) + 1) * 64 / pitch, tile_mode, base_reg, false);
    }
    Target* color_target(const gx2::ColorBuffer& b) {
        return color_target(vk::slice_base(view_address(b.surface, b.view_mip) >> 8, b.cb_color_size, b.cb_color_info,
                                           b.view_first_slice),
                            b.cb_color_size, b.cb_color_info);
    }
    Target* depth_target(uint32_t base_reg, uint32_t size_reg, uint32_t info_reg) {
        const uint32_t tile_mode = (info_reg >> 15) & 0xF;
        const uint32_t pitch = ((size_reg & 0x3FF) + 1) * 8;
        return find_or_make(strip_swizzle(base_reg << 8, tile_mode), vk::depth_buffer_surface_format(info_reg), pitch,
                            (((size_reg >> 10) & 0xFFFFF) + 1) * 64 / pitch, tile_mode, base_reg, true);
    }
    Target* depth_target(const gx2::DepthBuffer& b) {
        return depth_target(view_address(b.surface, b.view_mip) >> 8, b.db_depth_size, b.db_depth_info);
    }
    Target* find_target(uint32_t address, uint32_t format, bool depth) {
        const auto it = targets_by_addr_.find(address);
        if (it == targets_by_addr_.end()) return nullptr;
        Target* best = nullptr;
        for (Target* t : it->second) {
            if (t->depth != depth) continue;
            if (format != 0 && (t->format & 0x3F) != (format & 0x3F)) continue;
            if (best == nullptr || t->written > best->written) best = t;
        }
        return best;
    }

    static constexpr uint64_t kWriteBackBytes = 64u << 10;
    struct WriteBack {
        uint64_t value;
        uint32_t address, base_reg, tile_mode, bpp, pitch, height, bytes;
        id<MTLBuffer> buffer;
    };
    std::mutex write_back_mutex_;
    std::deque<WriteBack> write_backs_;
    std::vector<id<MTLBuffer>> write_back_free_;
    std::vector<Target*> write_back_queue_;
    uint64_t write_back_count_ = 0;

    void note_written(Target* t) {
        if (replaying_) return; // (NFS_REPLAY60: the game sees the real frame's results only)
        if (t->write_back && !t->write_back_queued) {
            t->write_back_queued = true;
            write_back_queue_.push_back(t);
        }
    }
    void copy_write_backs() {
        if (write_back_queue_.empty()) return;
        for (Target* t : write_back_queue_) flush_clear(t);
        id<MTLBlitCommandEncoder> blit = blit_encoder("write-back");
        const uint64_t value = submitted_ + 1; // this command buffer's
        for (Target* t : write_back_queue_) {
            t->write_back_queued = false;
            const uint32_t bytes = std::max(1u, vk::color_format(t->format).bytes);
            const uint32_t size = t->pitch * t->height * bytes;
            id<MTLBuffer> buffer = nil;
            {
                std::lock_guard lock(write_back_mutex_);
                if (!write_back_free_.empty()) {
                    buffer = write_back_free_.back();
                    write_back_free_.pop_back();
                }
            }
            if (buffer == nil) buffer = [device_ newBufferWithLength:kWriteBackBytes options:MTLResourceStorageModeShared];
            [blit copyFromTexture:t->texture
                             sourceSlice:0
                             sourceLevel:0
                            sourceOrigin:MTLOriginMake(0, 0, 0)
                              sourceSize:MTLSizeMake(t->pitch, t->height, 1)
                                toBuffer:buffer
                       destinationOffset:0
                  destinationBytesPerRow:t->pitch * bytes
                destinationBytesPerImage:size];
            const uint32_t tile_mode = t->tile_mode;
            std::lock_guard lock(write_back_mutex_);
            write_backs_.push_back({value, t->address, t->base_reg, tile_mode, bytes * 8, t->pitch, t->height, size, buffer});
            ++write_back_count_;
        }
        write_back_queue_.clear();
    }

    // Gives `t` PixelFormatView usage (see target creation) before a view in another format: a new texture with
    // the flag and the old content copied in (the blit ends the open pass, so no pass keeps the old one).
    std::unordered_set<uint32_t> pfv_addresses_;
    uint64_t pfv_upgrades_ = 0;
    void with_pfv(Target& t, MTLPixelFormat want) {
        if (t.texture == nil || want == t.texture.pixelFormat || (t.texture.usage & MTLTextureUsagePixelFormatView)) return;
        pfv_addresses_.insert(t.address);
        MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:t.texture.pixelFormat
                                                                                     width:t.texture.width
                                                                                    height:t.texture.height
                                                                                 mipmapped:NO];
        d.usage = t.texture.usage | MTLTextureUsagePixelFormatView;
        d.storageMode = MTLStorageModePrivate;
        id<MTLTexture> fresh = [device_ newTextureWithDescriptor:d];
        if (fresh == nil) return;
        if (tape24_ && !producer26(&t)) tape24_->copy(Op24::All, t.texture, fresh);
        if (id<MTLBlitCommandEncoder> blit = blit_encoder("pfv upgrade")) [blit copyFromTexture:t.texture toTexture:fresh];
        if (bt_cp_opt_) pfv_retired_.push_back(t.texture);
        t.texture = fresh;
        t.views.clear();
        ++pfv_upgrades_;
        if (pfv_upgrades_ <= 8 && std::getenv("NFS_METAL_PASS_STATS"))
            std::fprintf(stderr, "ttt2: gpu: target %08X fmt %u gets PixelFormatView (view as %u)%c", t.address,
                         (unsigned)t.texture.pixelFormat, (unsigned)want, 10);
    }

    // `t`'s image as `format` (same size per pixel), or nil.
    id<MTLTexture> view_as(Target& t, MTLPixelFormat format) {
        if (t.texture.pixelFormat == format) return t.texture;
        if (t.depth || has_stencil(format)) return nil;
        with_pfv(t, format);
        auto& v = t.views[static_cast<uint32_t>(format)];
        if (v == nil) v = [t.texture newTextureViewWithPixelFormat:format];
        return v;
    }

    static bool option(const char* key) {
        const char* value = std::getenv(key);
        return value && std::strcmp(value, "1") == 0;
    }
    const bool copy_alias_ = option("NFS_METAL_TARGET_COW");
    const bool shadow_atlas_on_ = !option("NFS_METAL_NO_SHADOW_ATLAS"); // (Codex patch 3: -0.3 ms, pixel-clean)
    const bool depth_views_ = option("NFS_DEPTH_VIEWS");
    const bool draw_cache_ = option("NFS_DRAW_CACHE");
    const bool n60_times_ = gpu::n60_times_enabled();
    const bool n60_present_ = option("NFS_N60_PRESENT");
    const bool panel_requested_ = option("NFS_N60_PANEL");
    const bool panel_ab_ = option("NFS_N60_PANEL_AB");
    const bool panel_times_ = option("NFS_N60_PANEL_TIMES");
    const bool panel_direct_requested_ = option("NFS_N60_PANEL_DIRECT");
    const bool n60_fast_draw_ = option("NFS_N60_FAST_DRAW");
    const bool hd60_metalfx_ = option("NFS_HD60_METALFX");
    const bool hd60_copies_ = option("NFS_HD60_COPIES");
    const bool hd60_tiles_ = option("NFS_HD60_TILES");
    const bool gpu1080_half_fx_ = option("NFS_GPU1080_HALF_FX");
    const bool gpu1080_fast_cube_ = option("NFS_GPU1080_FAST_CUBE");
    const bool gpu1080_half_refl_ = option("NFS_GPU1080_HALF_REFL");
    const bool gpu1080_blit_present_ = option("NFS_GPU1080_BLIT_PRESENT");
    const bool pres_ded_queue_ = option("NFS_PRES_DEDICATED_QUEUE");
    const bool pres_pacing_ = option("NFS_PRES_PACING");
    const int pres_max_inflight_ = [] {
        const char* v = std::getenv("NFS_PRES_MAX_INFLIGHT");
        if (!v || !*v) return 1;
        return std::clamp(std::atoi(v), 0, 2);
    }();
    id<MTLCommandQueue> present_queue_ = nil;
    id<MTLEvent> present_event_ = nil;
    uint64_t present_event_val_ = 0;
    std::atomic<uint64_t> pres_ded_queue_submitted_{0};
    std::atomic<uint64_t> pres_gpu_ns_{0}, pres_gpu_samples_{0};
    std::atomic<uint64_t> pres_drawable_wait_ns_{0}, pres_drawable_calls_{0};
    uint64_t pres_pace_wait_ns_ = 0, pres_pace_waits_ = 0, pres_pace_timeouts_ = 0, pres_pace_reclaimed_ = 0;
    uint64_t n60_present_dropped_busy_ = 0, n60_present_dropped_evict_ = 0;
    uint64_t prev_present_dropped_ = 0;
    uint64_t gpu1080_half_fx_scaled_ = 0, gpu1080_half_fx_kept_1x_ = 0;
    uint64_t gpu1080_fc_slices_skipped_ = 0, gpu1080_fc_slices_copied_ = 0;
    uint64_t gpu1080_fc_mipgen_skipped_ = 0, gpu1080_fc_mipgen_done_ = 0;
    uint64_t gpu1080_refl_draws_[4]{}, gpu1080_refl_clears_ = 0, gpu1080_refl_copies_ = 0;
    std::atomic<uint64_t> gpu1080_blit_present_hits_{0}, gpu1080_blit_present_fallbacks_{0};
    const bool bt_cp_opt_ = cafe_bt_option("NFS_BT_CP_OPT");
    std::vector<id<MTLTexture>> pfv_retired_;
    std::vector<id> bt_arc_guard_;
    const Registers* cached_env_regs_ = nullptr;
    uint64_t cached_vs_env_gen_ = 0, cached_ps_env_gen_ = 0;
    uint64_t cached_vs_alu_gen_ = 0, cached_ps_alu_gen_ = 0;
    ShaderEnvironment cached_vs_env_{}, cached_ps_env_{};
    uint64_t cached_vs_env_key_ = 0, cached_ps_env_key_ = 0;
    uint64_t bt_env_hits_ = 0, bt_env_misses_ = 0, bt_alu_gen_hits_ = 0, bt_wb_suppressed_ = 0;
    uint64_t hd60_fx_frames_ = 0, hd60_fx_direct_ = 0;
    uint64_t hd60_cow_aliases_ = 0, hd60_clears_before_copy_ = 0, hd60_scan_elided_ = 0;
    std::atomic<uint64_t> hd60_present_dontcare_{0};
    Target* hd60_scan_target_ = nullptr;
    id<MTLTexture> hd60_scan_tex_ = nil;
    void materialize_hd60_scan(const Target* written = nullptr) {
        if (hd60_scan_target_ == nullptr) return;
        if (written != nullptr && written != hd60_scan_target_) return;
        id<MTLTexture> src = hd60_scan_tex_;
        hd60_scan_target_ = nullptr;
        hd60_scan_tex_ = nil;
        if (src == nil) return;
        const uint32_t width = static_cast<uint32_t>(src.width);
        const uint32_t height = static_cast<uint32_t>(src.height);
        __strong id<MTLTexture>& scan = scan_[0];
        if (scan == nil || scan.width != width || scan.height != height || scan.pixelFormat != src.pixelFormat) {
            MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:src.pixelFormat
                                                                                         width:width
                                                                                        height:height
                                                                                     mipmapped:NO];
            d.usage = MTLTextureUsageShaderRead;
            d.storageMode = MTLStorageModePrivate;
            if (display_format(d.pixelFormat) != d.pixelFormat) d.usage |= MTLTextureUsagePixelFormatView;
            scan = [device_ newTextureWithDescriptor:d];
        }
        if (scan == nil) return;
        id<MTLBlitCommandEncoder> blit = blit_encoder("scan materialize");
        if (blit == nil) return;
        [blit copyFromTexture:src
                  sourceSlice:0
                  sourceLevel:0
                 sourceOrigin:MTLOriginMake(0, 0, 0)
                   sourceSize:MTLSizeMake(width, height, 1)
                    toTexture:scan
             destinationSlice:0
             destinationLevel:0
            destinationOrigin:MTLOriginMake(0, 0, 0)];
    }
    // NFS_GPU1080_HALF_REFL=1: 30 Hz Wii-U-rate environment reflections (cubemap + 36-pass
    // derivative chain + 512x128 planar road reflection) while keeping ALL shadow cascades at 60 Hz.
    unsigned gpu1080_refl_target(const Target* t) const {
        if (!gpu1080_half_refl_ || replay60_ || !t) return 0;
        const uint32_t a = t->address, w = t->pitch, h = t->height;
        // Group 1: 256x256 reflection cubemap (6 faces + private cube depth F5F6C000; never TV depth F58E0000).
        if (w == 256 && h == 256) {
            if (t->depth) return a == 0xf5f6c000u ? 1u : 0u;
            if (a >= 0xf5cc0000u && a <= 0xf5e00000u && ((a - 0xf5cc0000u) % 0x40000u) == 0) return 1u;
        }
        // Group 2: 36-pass cube mips/filters/irradiance (never 32x32 lens-flare target F5F68000).
        if (!t->depth && w == h) {
            const auto in_six = [&](uint32_t base, uint32_t step) {
                return a >= base && (a - base) < step * 6u && ((a - base) % step) == 0;
            };
            if (w == 128 && (in_six(0xf5e40000u, 0x10000u) || in_six(0xf5c60000u, 0x10000u))) return 2u;
            if (w == 64 && in_six(0xf5ec0000u, 0x4000u)) return 2u;
            if (w == 32 && (in_six(0xf5ee0000u, 0x1000u) || in_six(0x120d4000u, 0x1000u) ||
                            in_six(0x120dc000u, 0x1000u))) return 2u;
        }
        // Group 3: 512x128 planar road reflection chain + its 5 mips (sole external consumer: 121E4000 at TV slot 12).
        if (w == 512 && h == 128) {
            if (t->depth) return (a == 0x12164000u || a == 0x121a4000u) ? 3u : 0u;
            if (a == 0xf5ee8000u || a == 0xf5f28000u || a == 0x120e4000u || a == 0x12124000u ||
                a == 0x121e4000u) return 3u;
        }
        if (!t->depth) {
            if ((a == 0x12224000u && w == 256 && h == 64) ||
                (a == 0x12234000u && w == 128 && h == 32) ||
                (a == 0x12238000u && w <= 64 && h <= 32) ||
                ((a == 0x12239000u || a == 0x12239400u) && w <= 64 && h <= 32)) return 3u;
        }
        return 0;
    }
    bool gpu1080_hold_refl_frame(const Target* t) const {
        const unsigned group = gpu1080_refl_target(t);
        if (!group) return false;
#if NFS_IOS
        // Combining odd-frame skips with modulo 3 would only refresh every
        // sixth frame. Keep planar road reflections on their own cadence.
        if (group <= 2 && cube_interval_ == 3 && (n60_present_ || interp_requested_))
            return cube_hold_frame();
#endif
        return (frame_number_ & 1) != 0;
    }
    bool gpu1080_skip_refl_target(const Target* t) const {
        return gpu1080_hold_refl_frame(t) && t->ever_drawn && t->written > t->overwritten && !t->pending_clear;
    }
    bool gpu1080_skip_refl_copy(const Target* to) const {
        return gpu1080_hold_refl_frame(to) && frame_number_ > 2 && to->written > to->overwritten && !to->pending_clear;
    }
    unsigned gpu1080_skip_refl_pass(const std::array<Target*, 8>& colors, uint32_t color_count,
                                    const Target* depth) const {
        if (!gpu1080_half_refl_ || replay60_) return 0;
#if !NFS_IOS
        if (!(frame_number_ & 1)) return 0;
#endif
        if (color_count == 0) return gpu1080_skip_refl_target(depth) ? gpu1080_refl_target(depth) : 0;
        if (color_count == 1) {
            if (!colors[0]) return 0;
            const unsigned k = gpu1080_refl_target(colors[0]);
            if (!k || !gpu1080_skip_refl_target(colors[0])) return 0;
            if (k == 1) {
                if (depth && depth->address != 0xf58e0000u && depth->address != 0xf5f6c000u) return 0;
            } else if (k == 2) {
                if (depth != nullptr) return 0;
            } else if (k == 3) {
                if (depth && gpu1080_refl_target(depth) != 3u) return 0;
            }
            return k;
        }
        bool any = false;
        for (uint32_t i = 0; i < color_count; ++i) {
            if (!colors[i]) continue;
            if (gpu1080_refl_target(colors[i]) != 3u || !gpu1080_skip_refl_target(colors[i])) return 0;
            any = true;
        }
        if (!any) return 0;
        if (depth && (gpu1080_refl_target(depth) != 3u || !gpu1080_skip_refl_target(depth))) return 0;
        return 3u;
    }
    // 4-slot stage-boundary GPU hardware timestamp ring for NFS_N60_TIMES=1 (actual GPU ticks, not CB duration).
    static constexpr size_t kN60GpuMaxPasses = 512;
    struct N60GpuPass {
        uint32_t sample = 0;
        bool blit = false;
    };
    struct N60GpuSlot {
        id<MTLCounterSampleBuffer> buffer = nil;
        std::vector<N60GpuPass> passes;
        uint64_t fence = 0;
        bool submitted = false;
    };
    N60GpuSlot n60_gpu_ring_[4]{};
    bool n60_gpu_avail_ = false;
    int n60_gpu_cur_ = -1;
    uint64_t n60_gpu_render_ns_ = 0, n60_gpu_blit_ns_ = 0, n60_gpu_samples_ = 0;
    void init_n60_gpu_timer() {
        id<MTLCounterSet> set = nil;
        for (id<MTLCounterSet> c in device_.counterSets) {
            if ([c.name isEqualToString:MTLCommonCounterSetTimestamp]) set = c;
        }
        if (set == nil || ![device_ supportsCounterSampling:MTLCounterSamplingPointAtStageBoundary]) return;
        for (auto& slot : n60_gpu_ring_) {
            MTLCounterSampleBufferDescriptor* cd = [MTLCounterSampleBufferDescriptor new];
            cd.counterSet = set;
            cd.storageMode = MTLStorageModeShared;
            cd.sampleCount = kN60GpuMaxPasses * 4;
            NSError* err = nil;
            slot.buffer = [device_ newCounterSampleBufferWithDescriptor:cd error:&err];
            if (slot.buffer == nil) return;
            slot.passes.reserve(192);
        }
        n60_gpu_avail_ = true;
    }
    void n60_gpu_begin_frame() {
        if (!n60_gpu_avail_ || replay60_) return;
        if (n60_gpu_cur_ >= 0) return;
        for (int i = 0; i < 4; ++i) {
            if (!n60_gpu_ring_[i].submitted) {
                n60_gpu_ring_[i].passes.clear();
                n60_gpu_cur_ = i;
                return;
            }
        }
    }
    void n60_gpu_end_frame() {
        if (!n60_gpu_avail_ || n60_gpu_cur_ < 0) return;
        auto& slot = n60_gpu_ring_[n60_gpu_cur_];
        if (slot.passes.empty()) return;
        slot.fence = cmd_ != nil ? submitted_ + 1 : submitted_;
        slot.submitted = true;
        n60_gpu_cur_ = -1;
    }
    void n60_gpu_resolve() {
        if (!n60_gpu_avail_) return;
        const uint64_t done = completed_.load();
        const auto ok = [](uint64_t v) { return v != MTLCounterErrorValue && v != 0; };
        for (auto& slot : n60_gpu_ring_) {
            if (!slot.submitted || done < slot.fence) continue;
            const size_t n = slot.passes.size();
            if (n > 0) {
                NSData* data = [slot.buffer resolveCounterRange:NSMakeRange(0, n * 4)];
                if (data != nil && data.length >= n * 4 * sizeof(MTLCounterResultTimestamp)) {
                    const auto* ts = static_cast<const MTLCounterResultTimestamp*>(data.bytes);
                    uint64_t render_ticks = 0, blit_ticks = 0;
                    for (const auto& p : slot.passes) {
                        const uint64_t vs = ts[p.sample].timestamp, ve = ts[p.sample + 1].timestamp;
                        if (p.blit) {
                            if (ok(vs) && ok(ve) && ve > vs) blit_ticks += (ve - vs);
                        } else {
                            const uint64_t fs = ts[p.sample + 2].timestamp, fe = ts[p.sample + 3].timestamp;
                            if (ok(fs) && ok(fe) && fe > fs) render_ticks += (fe - fs);
                            else if (ok(vs) && ok(ve) && ve > vs) render_ticks += (ve - vs);
                        }
                    }
                    n60_gpu_render_ns_ += render_ticks;
                    n60_gpu_blit_ns_ += blit_ticks;
                    ++n60_gpu_samples_;
                }
            }
            slot.passes.clear();
            slot.submitted = false;
        }
    }
    uint64_t target_epoch_ = 0;
    uint64_t n60_draw_ns_ = 0, n60_present_ns_ = 0;
    uint64_t n60_present_queued_ = 0, n60_present_dropped_ = 0;
    uint64_t n60_tex_hits_ = 0, n60_tex_misses_ = 0;
    uint64_t n60_samp_hits_ = 0, n60_samp_misses_ = 0;
    uint64_t n60_tgt_hits_ = 0, n60_tgt_misses_ = 0;
    uint64_t n60_dc_slots_skipped_ = 0, n60_fast_idx_ = 0;
    struct N60ColorTargetMru {
        uint64_t epoch = UINT64_MAX;
        uint32_t base = 0, size = 0, info = 0, slice = 0, base_reg = 0;
        Target* target = nullptr;
    } n60_ct_mru_[8]{};
    struct N60DepthTargetMru {
        uint64_t epoch = UINT64_MAX;
        uint32_t base = 0, size = 0, info = 0;
        Target* target = nullptr;
    } n60_dt_mru_{};
    struct N60TexSlotMru {
        uint64_t target_epoch = UINT64_MAX;
        uint32_t words[7]{};
        Texture* tex = nullptr;
    } n60_tex_mru_[2][abi::kTextureSlots]{};
    struct N60SampSlotMru {
        uint32_t words[3]{};
        bool compare = false;
        id<MTLSamplerState> state = nil;
    } n60_samp_mru_[2][abi::kTextureSlots]{};
    // Per-pass real-frame draw cache (NFS_DRAW_CACHE=1): cleared on end_pass().
    std::array<id<MTLTexture>, abi::kTextureSlots> bound_vs_tex_{}, bound_ps_tex_{};
    std::array<id<MTLSamplerState>, abi::kTextureSlots> bound_vs_samp_{}, bound_ps_samp_{};
    id<MTLBuffer> bound_vs_buf0_ = nil, bound_ps_buf0_ = nil;
    id<MTLBuffer> cached_dc_buf_ = nil;
    size_t cached_dc_off_ = 0;
    abi::DrawConstants cached_dc_{};
    bool cached_dc_valid_ = false, cached_vs_dc_valid_ = false, cached_ps_dc_valid_ = false;
    uint8_t cached_vs_regs_[4096]{}, cached_ps_regs_[4096]{};
    uint32_t cached_vs_regs_len_ = 0, cached_ps_regs_len_ = 0;
    // Cross-pass MRU lookup caches (keyed by exact canonical inputs + shader_epoch_).
    uint64_t shader_epoch_ = 0;
    struct ShaderMru {
        uint64_t epoch = UINT64_MAX, env_key = 0;
        uint32_t addr = 0, size = 0, fetch_addr = 0, fetch_size = 0;
        Shader* shader = nullptr;
    } last_vs_, last_ps_;
    bool last_pipe_valid_ = false;
    PipelineKey last_pipe_key_{};
    id<MTLRenderPipelineState> last_pipe_ = nil;
    bool last_dss_valid_ = false;
    uint32_t last_dss_words_[5]{};
    id<MTLDepthStencilState> last_dss_ = nil;
    uint64_t dc_tex_skipped_ = 0, dc_tex_done_ = 0, dc_const_skipped_ = 0, dc_const_done_ = 0;
    uint64_t dc_shader_hits_ = 0, dc_shader_misses_ = 0;
    uint64_t dc_pipe_hits_ = 0, dc_pipe_misses_ = 0;
    uint64_t dc_dss_hits_ = 0, dc_dss_misses_ = 0;
    uint64_t dc_bytes_saved_ = 0;
    void reset_draw_cache_pass() {
        bound_vs_tex_.fill(nil);
        bound_vs_samp_.fill(nil);
        bound_ps_tex_.fill(nil);
        bound_ps_samp_.fill(nil);
        bound_vs_buf0_ = nil;
        bound_ps_buf0_ = nil;
        cached_dc_buf_ = nil;
        cached_dc_off_ = 0;
        cached_dc_valid_ = false;
        cached_vs_dc_valid_ = false;
        cached_ps_dc_valid_ = false;
        cached_vs_regs_len_ = 0;
        cached_ps_regs_len_ = 0;
        cached_vs_alu_gen_ = 0;
        cached_ps_alu_gen_ = 0;
    }
    id<MTLComputePipelineState> stencil_view_pso_ = nil;
    std::shared_ptr<std::atomic<uint64_t>> g_stencil_views_ = std::make_shared<std::atomic<uint64_t>>(0);
    uint64_t depth_views_used_ = 0, depth_views_ro_used_ = 0, depth_views_fallback_ = 0;
    uint64_t stencil_views_used_ = 0, stencil_views_fallback_ = 0;
    bool draw_depth_writes_ = false;
    bool pass_depth_written_ = false, pass_depth_sampled_ = false;
    static bool stencil_ops_modify(uint32_t depth_control, uint32_t shift_ops, uint32_t ref) {
        if (((ref >> 16) & 0xFF) == 0) return false;
        const uint32_t fail = (depth_control >> shift_ops) & 7;
        const uint32_t zpass = (depth_control >> (shift_ops + 3)) & 7;
        const uint32_t zfail = (depth_control >> (shift_ops + 6)) & 7;
        return fail != 0 || zpass != 0 || zfail != 0;
    }
    static bool draw_writes_depth_stencil(const Target* depth, uint32_t depth_control, uint32_t ref, uint32_t ref_bf) {
        if (!depth) return false;
        if ((depth_control >> 2) & 1) return true; // Z_WRITE_ENABLE
        if (has_stencil(depth->texture.pixelFormat) && (depth_control & 1)) {
            if (stencil_ops_modify(depth_control, 11, ref)) return true;
            if (((depth_control >> 7) & 1) && stencil_ops_modify(depth_control, 23, ref_bf)) return true;
        }
        return false;
    }
    void initDepthViews() {
        static const char* source = R"msl(
#include <metal_stdlib>
using namespace metal;
kernel void unpack_stencil_view(texture2d<uint, access::read> src [[texture(0)]],
                                texture2d<float, access::write> dst [[texture(1)]],
                                uint2 gid [[thread_position_in_grid]]) {
    if (gid.x >= dst.get_width() || gid.y >= dst.get_height()) return;
    uint s = (gid.x < src.get_width() && gid.y < src.get_height()) ? src.read(gid).x : 0u;
    dst.write(float4(float(s) * (1.0f / 255.0f), 0.0f, 0.0f, 1.0f), gid);
}
)msl";
        NSError* err = nil;
        id<MTLLibrary> lib = [device_ newLibraryWithSource:[NSString stringWithUTF8String:source] options:nil error:&err];
        id<MTLFunction> fn = [lib newFunctionWithName:@"unpack_stencil_view"];
        if (fn) stencil_view_pso_ = [device_ newComputePipelineStateWithFunction:fn error:&err];
        std::fprintf(stderr, "nfs: depth_views: NFS_DEPTH_VIEWS=1 active (stencil_pso %s)\n",
                     stencil_view_pso_ ? "ready" : "unavailable, using staging copy");
    }
    id<MTLTexture> shadow_atlas_ = nil;
    bool atlas_pass_ = false;
    uint64_t shared_copies_ = 0, preserved_copies_ = 0, band_passes_ = 0, bands_in_ = 0, bands_out_ = 0;

    void copy_rectangle(id<MTLTexture> src, NSUInteger sy, id<MTLTexture> dst, NSUInteger dy,
                        NSUInteger w, NSUInteger h, const char* why, bool record = true) {
        if (tape24_ && record) tape24_->copy(Op24::Rect, src, dst, w, h, sy, dy);
        [blit_encoder(why) copyFromTexture:src sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, sy, 0)
                                sourceSize:MTLSizeMake(w, h, 1) toTexture:dst destinationSlice:0 destinationLevel:0
                         destinationOrigin:MTLOriginMake(0, dy, 0)];
    }

    void detach_copy(Target& t, bool preserve) {
        Target* peer = t.copy_peer;
        if (!peer) return;
        materialize_hd60_scan(&t);
        id<MTLTexture> spare = t.copy_spare ? t.copy_spare : peer->copy_spare;
        if (preserve) {
            copy_rectangle(t.texture, 0, spare, 0, spare.width, spare.height, "target COW detach", !producer26(&t));
            ++preserved_copies_;
        }
        t.texture = spare;
        t.views.clear();
        t.copy_peer = peer->copy_peer = nullptr;
        t.copy_spare = peer->copy_spare = nil;
    }

    static bool fully_cleared(const Target& t) {
        return t.pending_clear && (!t.depth || (t.clear_depth && (!has_stencil(t.texture.pixelFormat) || t.clear_stencil)));
    }

    // Each target keeps a band-sized allocation for ordinary reads, mixed framebuffer draws and hardware clears.
    // Exactly one backing is authoritative. Changing backing preserves the logical target and its guest address.
    void move_band(Target& t, bool to_atlas) {
        if (t.shadow_band < 0 || t.band_live == to_atlas) return;
        const NSUInteger y = t.shadow_band * t.texture.height;
        if (to_atlas) {
            copy_rectangle(t.texture, 0, shadow_atlas_, y, t.texture.width, t.texture.height, "shadow band in", !producer26(&t));
            ++bands_in_;
        } else {
            copy_rectangle(shadow_atlas_, y, t.texture, 0, t.texture.width, t.texture.height, "shadow band out", !producer26(&t));
            ++bands_out_;
        }
        t.band_live = to_atlas;
    }

    void copy_target_region(Target& src, Target& dst, uint32_t width, uint32_t height, const char* op) {
        if (skip_drc_) src.drc_observed = true;
        if (replaying_ && producer26(&dst)) return;
        if (&src == &dst) return;
        if (src.scale_x != dst.scale_x || src.scale_y != dst.scale_y) {
            report_once("copy between targets of other scales (not done yet), fmt", src.format);
            return;
        }
        id<MTLTexture> from = view_as(src, dst.texture.pixelFormat);
        if (from == nil) {
            report_once("copy between targets of other formats (not done yet), fmt", src.format);
            return;
        }
        materialize_hd60_scan(&dst);
        flush_clear(&src);
        const uint32_t w = std::min<uint32_t>({scaled(width, dst.scale_x), static_cast<uint32_t>(src.texture.width),
                                               static_cast<uint32_t>(dst.texture.width)});
        const uint32_t h = std::min<uint32_t>({scaled(height, dst.scale_y), static_cast<uint32_t>(src.texture.height),
                                               static_cast<uint32_t>(dst.texture.height)});
        const bool full = w == dst.texture.width && h == dst.texture.height;
        if (hd60_copies_ && full && dst.pending_clear) {
            dst.pending_clear = dst.clear_depth = dst.clear_stencil = false;
            ++hd60_clears_before_copy_;
        } else {
            flush_clear(&dst);
        }
        from = view_as(src, dst.texture.pixelFormat); // a pending clear may have detached the source
        if (from == nil) return;
        const bool share = (copy_alias_ || hd60_copies_) && full && w >= 1024 && w == src.texture.width && h == src.texture.height &&
                           src.depth == dst.depth && src.texture.pixelFormat == dst.texture.pixelFormat &&
                           src.shadow_band < 0 && dst.shadow_band < 0 &&
                           ((!src.copy_peer && !dst.copy_peer) || src.copy_peer == &dst);
        static const bool trace = option("NFS_METAL_TRACE_TARGET_COPY");
        if (trace && total_frames_ >= 3000 && total_frames_ < 3002) {
            std::fprintf(stderr, "targetcopy f%llu %s %08X/%03X pf%u %ux%u -> %08X/%03X pf%u %ux%u rect %ux%u full=%d share=%d\n",
                         (unsigned long long)total_frames_, op, src.address, src.format, (unsigned)src.texture.pixelFormat,
                         (unsigned)src.texture.width, (unsigned)src.texture.height, dst.address, dst.format,
                         (unsigned)dst.texture.pixelFormat, (unsigned)dst.texture.width, (unsigned)dst.texture.height,
                         w, h, full, share);
        }
        if (share) {
            ++shared_copies_;
            if (hd60_copies_) ++hd60_cow_aliases_;
            end_pass("target copy alias");
            if (!dst.copy_peer) {
                dst.copy_spare = dst.texture;
                dst.texture = src.texture;
                dst.views.clear();
                src.copy_peer = &dst;
                dst.copy_peer = &src;
            }
        } else {
            move_band(src, false);
            if (full) dst.band_live = false;
            else move_band(dst, false);
            detach_copy(dst, !full);
            copy_rectangle(from, 0, dst.texture, 0, w, h, "target copy", !producer26(&dst));
        }
        dst.written = ++events_;
        if (trace_replay_frame()) trace_op(op, src.address, dst.address, share);
        note_written(&dst);
    }

    // A clear not yet folded into a pass's load action: done now with an empty pass.
    void flush_clear(Target* t) {
        if (t == nullptr || !t->pending_clear) return;
        detach_copy(*t, !fully_cleared(*t));
        t->band_live = false; // atlas members are D16; this standalone load clear replaces every depth value
        end_encoders("pending clear");
        MTLRenderPassDescriptor* rp = [MTLRenderPassDescriptor renderPassDescriptor];
        apply_clear(rp, t);
        if (n60_times_ && !replay60_ && n60_gpu_cur_ >= 0 &&
            !(time_buffer_ != nil && total_frames_ == time_frame_req_) &&
            n60_gpu_ring_[n60_gpu_cur_].passes.size() < kN60GpuMaxPasses) {
            auto& slot = n60_gpu_ring_[n60_gpu_cur_];
            const uint32_t sample = static_cast<uint32_t>(slot.passes.size() * 4);
            auto* sa = rp.sampleBufferAttachments[0];
            sa.sampleBuffer = slot.buffer;
            sa.startOfVertexSampleIndex = sample;
            sa.endOfVertexSampleIndex = sample + 1;
            sa.startOfFragmentSampleIndex = sample + 2;
            sa.endOfFragmentSampleIndex = sample + 3;
            slot.passes.push_back({sample, false});
        }
        if (tape24_ && !producer26(t)) tape24_->pass(rp, t->address);
        [[cmd() renderCommandEncoderWithDescriptor:rp] endEncoding];
    }
    // Sets `t` (with its pending clear, if any) as an attachment of `rp`; color index `i`.
    void apply_clear(MTLRenderPassDescriptor* rp, Target* t, uint32_t i = 0) {
        if (!t->depth) {
            rp.colorAttachments[i].texture = t->texture;
            rp.colorAttachments[i].loadAction = t->pending_clear ? MTLLoadActionClear : MTLLoadActionLoad;
            rp.colorAttachments[i].clearColor = t->clear_color;
            rp.colorAttachments[i].storeAction = MTLStoreActionStore;
        } else {
            rp.depthAttachment.texture = t->texture;
            rp.depthAttachment.loadAction = t->pending_clear && t->clear_depth ? MTLLoadActionClear : MTLLoadActionLoad;
            rp.depthAttachment.clearDepth = t->clear_depth_value;
            rp.depthAttachment.storeAction = MTLStoreActionStore;
            if (has_stencil(t->texture.pixelFormat)) {
                rp.stencilAttachment.texture = t->texture;
                rp.stencilAttachment.loadAction =
                    t->pending_clear && t->clear_stencil ? MTLLoadActionClear : MTLLoadActionLoad;
                rp.stencilAttachment.clearStencil = t->clear_stencil_value;
                rp.stencilAttachment.storeAction = MTLStoreActionStore;
            }
        }
        t->pending_clear = t->clear_depth = t->clear_stencil = false;
    }

    void note_cpu_write(uint32_t address, uint32_t size, bool invalidate_only) {
        if (size == 0) return;
        const uint64_t end = uint64_t{address} + size;
        mark_textures_dirty(address, end);
        if (size < 0x10000000) {
            uint64_t now = 0;
            for (auto& t : targets_) {
                if (t->address < end && t->end > address) {
                    if (invalidate_only && t->written + 4096 > events_) continue; // (drawn lately: content kept)
                    t->ever_drawn = t->cube_face = t->cube_depth = false;
                    t->overwritten = now ? now : (now = ++events_);
                }
            }
        }
        if (end - address > (64u << 20)) {
            programs_.clear();
            ++shader_epoch_;
            return;
        }
        bool erased_prog = false;
        for (auto it = programs_.begin(); it != programs_.end();) {
            const uint32_t a = static_cast<uint32_t>(it->first >> 32), s = static_cast<uint32_t>(it->first);
            if (a < end && uint64_t{a} + s > address) {
                it = programs_.erase(it);
                erased_prog = true;
            } else ++it;
        }
        if (erased_prog) ++shader_epoch_;
    }

