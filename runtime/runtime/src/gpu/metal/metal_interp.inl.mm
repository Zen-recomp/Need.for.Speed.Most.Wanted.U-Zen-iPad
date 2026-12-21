    // ----------------------------------------------------------- presentation
#if HAVE_METALFX_INTERP
    bool build_interpolator(uint32_t w, uint32_t h, MTLPixelFormat fmt) API_AVAILABLE(macos(26.0)) {
#if defined(NFS_METALFX_INTERP_DYNAMIC)
        Class descClass = NSClassFromString(@"MTLFXFrameInterpolatorDescriptor");
        if (!descClass || ![descClass respondsToSelector:@selector(supportsDevice:)] ||
            ![(Class<NFSMTLFXFrameInterpolatorDescriptor>)descClass supportsDevice:device_]) {
            std::fprintf(stderr, "ttt2: GPU: MetalFX frame interpolation unavailable on this OS/device\n");
            return false;
        }
#else
        if (![MTLFXFrameInterpolatorDescriptor supportsDevice:device_]) return false;
#endif
        // Optional lower internal interpolation resolution (NFS_INTERP_SCALE=0.5|0.75, default 1.0):
        // keeps real frames at full render scale while running MTLFXFrameInterpolator at fewer pixels.
        static const float interp_scale = [] {
            const char* e = std::getenv("NFS_INTERP_SCALE");
            if (e == nullptr || e[0] == '\0') return 1.0f;
            const float v = static_cast<float>(std::atof(e));
            if (!std::isfinite(v) || v <= 0.0f || v >= 0.99f) return 1.0f;
            return std::clamp(v, 0.5f, 0.95f);
        }();
        uint32_t iw = w;
        uint32_t ih = h;
        if (interp_scale < 0.99f) {
            iw = std::max(320u, static_cast<uint32_t>(std::lround(static_cast<double>(w) * interp_scale)) & ~1u);
            ih = std::max(180u, static_cast<uint32_t>(std::lround(static_cast<double>(h) * interp_scale)) & ~1u);
            if (iw >= w || ih >= h) {
                iw = w;
                ih = h;
            }
        }
        const bool scaled = (iw != w || ih != h);

#if defined(NFS_METALFX_INTERP_DYNAMIC)
        id<NFSMTLFXFrameInterpolatorDescriptor> desc = [descClass new];
#else
        MTLFXFrameInterpolatorDescriptor* desc = [MTLFXFrameInterpolatorDescriptor new];
#endif
        desc.colorTextureFormat = fmt;
        desc.outputTextureFormat = fmt;
        desc.depthTextureFormat = MTLPixelFormatDepth32Float;
        desc.motionTextureFormat = MTLPixelFormatRG16Float;
        const bool want_ui = pre_hud_wanted() && [desc respondsToSelector:@selector(setUiTextureFormat:)];
        if (want_ui) desc.uiTextureFormat = fmt;

        desc.inputWidth = iw;
        desc.inputHeight = ih;
        desc.outputWidth = iw;
        desc.outputHeight = ih;

        id<MTLFXFrameInterpolator> fx = [desc newFrameInterpolatorWithDevice:device_];
        if (fx == nil) {
            std::fprintf(stderr, "ttt2: GPU: MetalFX frame interpolation disabled: newFrameInterpolatorWithDevice failed (%ux%u)\n",
                         iw, ih);
            return false;
        }

        NSError* err = nil;
        id<MTLLibrary> lib = [device_ newLibraryWithSource:[NSString stringWithUTF8String:kInterpShadersMsl]
                                                      options:nil
                                                        error:&err];
        if (lib == nil) {
            std::fprintf(stderr, "ttt2: GPU: MetalFX frame interpolation disabled: MSL compile failed: %s\n",
                         err ? err.localizedDescription.UTF8String : "unknown");
            return false;
        }
        id<MTLFunction> vs_fn = [lib newFunctionWithName:@"nfs_depth_vs"];
        id<MTLFunction> fs_fn = [lib newFunctionWithName:@"nfs_depth_fs"];
        id<MTLFunction> cs_fn = [lib newFunctionWithName:@"nfs_mv_cs"];
        if (vs_fn == nil || fs_fn == nil || cs_fn == nil) {
            std::fprintf(stderr, "ttt2: GPU: MetalFX frame interpolation disabled: shader entry points missing\n");
            return false;
        }

        MTLRenderPipelineDescriptor* rpd = [MTLRenderPipelineDescriptor new];
        rpd.vertexFunction = vs_fn;
        rpd.fragmentFunction = fs_fn;
        rpd.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
        id<MTLRenderPipelineState> depth_pso = [device_ newRenderPipelineStateWithDescriptor:rpd error:&err];
        id<MTLComputePipelineState> mv_pso = [device_ newComputePipelineStateWithFunction:cs_fn error:&err];
        MTLDepthStencilDescriptor* dsd = [MTLDepthStencilDescriptor new];
        dsd.depthCompareFunction = MTLCompareFunctionAlways;
        dsd.depthWriteEnabled = YES;
        id<MTLDepthStencilState> depth_dss = [device_ newDepthStencilStateWithDescriptor:dsd];
        if (depth_pso == nil || mv_pso == nil || depth_dss == nil) {
            std::fprintf(stderr, "ttt2: GPU: MetalFX frame interpolation disabled: pipeline creation failed\n");
            return false;
        }
        id<MTLRenderPipelineState> resample_pso = nil;
        if (scaled) {
            id<MTLFunction> rs_fn = [lib newFunctionWithName:@"nfs_resample_fs"];
            if (rs_fn == nil) {
                std::fprintf(stderr, "ttt2: GPU: MetalFX frame interpolation disabled: resample shader missing\n");
                return false;
            }
            MTLRenderPipelineDescriptor* crpd = [MTLRenderPipelineDescriptor new];
            crpd.vertexFunction = vs_fn;
            crpd.fragmentFunction = rs_fn;
            crpd.colorAttachments[0].pixelFormat = fmt;
            resample_pso = [device_ newRenderPipelineStateWithDescriptor:crpd error:&err];
            if (resample_pso == nil) {
                std::fprintf(stderr, "ttt2: GPU: MetalFX frame interpolation disabled: resample PSO failed\n");
                return false;
            }
        }

        MTLTextureUsage color_usage = fx.colorTextureUsage | MTLTextureUsageShaderRead;
        if (scaled) color_usage |= MTLTextureUsageRenderTarget;
        const MTLTextureUsage out_usage = fx.outputTextureUsage | MTLTextureUsageShaderRead;
        const MTLTextureUsage depth_usage = fx.depthTextureUsage | MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
        const MTLTextureUsage motion_usage = fx.motionTextureUsage | MTLTextureUsageShaderWrite | MTLTextureUsageShaderRead;

        id<MTLTexture> cur_tex = make_private_tex(device_, fmt, iw, ih, color_usage);
        id<MTLTexture> prev_tex = make_private_tex(device_, fmt, iw, ih, color_usage);
        id<MTLTexture> out_tex = make_private_tex(device_, fmt, iw, ih, out_usage);
        id<MTLTexture> depth_tex = make_private_tex(device_, MTLPixelFormatDepth32Float, iw, ih, depth_usage);
        id<MTLTexture> motion_tex = make_private_tex(device_, MTLPixelFormatRG16Float, iw, ih, motion_usage);
        id<MTLTexture> ui_tex = want_ui ? make_private_tex(device_, fmt, iw, ih, fx.uiTextureUsage | MTLTextureUsageShaderRead | (scaled ? MTLTextureUsageRenderTarget : 0)) : nil;
        if (!cur_tex || !prev_tex || !out_tex || !depth_tex || !motion_tex || (want_ui && !ui_tex)) {
            std::fprintf(stderr, "ttt2: GPU: MetalFX frame interpolation disabled: texture allocation failed\n");
            return false;
        }
        id<MTLTexture> display_extra = scaled ? make_private_tex(device_, fmt, w, h, MTLTextureUsageShaderRead | MTLTextureUsageRenderTarget) : out_tex;
        if (!display_extra) return false;
        interp_.fx = fx;
        interp_.depth_pso = depth_pso;
        interp_.depth_dss = depth_dss;
        interp_.mv_pso = mv_pso;
        interp_.resample_pso = resample_pso;
        interp_.current = cur_tex;
        interp_.previous = prev_tex;
        interp_.extra = out_tex;
        interp_.depth = depth_tex;
        interp_.motion = motion_tex;
        interp_.ui = ui_tex;
        interp_.display_extra = display_extra;
        std::fprintf(stderr, "ttt2: GPU: native MetalFX interpolator active (%ux%u, working %ux%u)\n", w, h, iw, ih);
        return true;
    }

    struct InterpState {
        id fx = nil; // typed inside the macOS 26 encode path
        id<MTLRenderPipelineState> depth_pso = nil, resample_pso = nil;
        id<MTLDepthStencilState> depth_dss = nil;
        id<MTLComputePipelineState> mv_pso = nil;
        id<MTLTexture> current = nil, previous = nil, extra = nil, display_extra = nil, depth = nil, motion = nil, ui = nil;
        uint32_t w = 0, h = 0;
        MTLPixelFormat fmt = MTLPixelFormatInvalid;
        uint64_t seq = 0;
        float view[16]{}, vp[16]{};
        bool seeded = false, reset = true, motion_ready = false;
    } interp_;

    template<class Camera>
    id<MTLTexture> interpolate(id<MTLTexture> scan, uint64_t after_event, double dt) API_AVAILABLE(macos(26.0)) {
        if constexpr (requires { sizeof(Camera); }) {
            const Camera cam = static_cast<Camera (*)()>(&::nfs_camera_latest)();
            return interpolate_camera(scan, after_event, dt, cam);
        } else {
            static bool reported = false;
            if (!reported) std::fprintf(stderr, "ttt2: GPU: interpolation unavailable: missing NFS scene camera publisher\n");
            reported = true;
            return nil;
        }
    }

    template<class Camera>
    id<MTLTexture> interpolate_camera(id<MTLTexture> scan, uint64_t after_event, double dt, const Camera& cam)
        API_AVAILABLE(macos(26.0)) {
        if (scan.width != interp_.w || scan.height != interp_.h || scan.pixelFormat != interp_.fmt) {
            interp_ = {};
            interp_.w = static_cast<uint32_t>(scan.width);
            interp_.h = static_cast<uint32_t>(scan.height);
            interp_.fmt = scan.pixelFormat;
            if (!build_interpolator(interp_.w, interp_.h, interp_.fmt)) {
                interp_.fx = nil;
                std::fprintf(stderr, "ttt2: GPU: native MetalFX interpolator unavailable for this device/scan format\n");
            }
        }
        if (!interp_.fx) return nil;
        Target* scene = nullptr;
        for (const auto& p : targets_) {
            const MTLPixelFormat f = p->texture.pixelFormat;
            if (!p->depth || p->written <= after_event || p->written <= p->overwritten || p->pending_clear ||
                p->texture.width != scan.width || std::abs(int(p->texture.height) - int(scan.height)) > 64 ||
                (f != MTLPixelFormatDepth32Float && f != MTLPixelFormatDepth32Float_Stencil8)) continue;
            if (!scene || p->written > scene->written) scene = p.get();
        }
        // nfs_camera_latest() is already filtered by the shared game camera hook (sky and mirrors excluded).
        float dist2 = 0, dot = 0;
        for (int i = 0; i < 3; ++i) {
            const auto pos = [i](const float* v) {
                return -(v[4*i] * v[12] + v[4*i+1] * v[13] + v[4*i+2] * v[14]);
            };
            const float d = pos(cam.view) - pos(interp_.view);
            dist2 += d * d;
            dot += cam.view[4*i+2] * interp_.view[4*i+2];
        }
        static const char* z = std::getenv("NFS_METALFX_INTERP_Z");
        static const float near_damp = [] {
            const char* v = std::getenv("NFS_METALFX_INTERP_NEAR");
            const float distance = v ? float(std::atof(v)) : 0.0f;
            return std::isfinite(distance) ? std::max(0.0f, distance) : 0.0f;
        }();
        MvUniforms u{};
        u.width = static_cast<uint32_t>(interp_.current.width);
        u.height = static_cast<uint32_t>(interp_.current.height);
        u.src_height = interp_.h;
        u.clip_space_dx = z && std::strcmp(z, "dx") == 0;
        u.depth_reversed = z && std::strcmp(z, "rev") == 0;
        u.near_plane = std::max(cam.near_plane, 0.001f);
        u.far_plane = std::max(cam.far_plane, u.near_plane + 1.0f);
        u.near_damp = near_damp;
        const bool fresh = cam.seq && cam.seq != interp_.seq;
        if (static const bool ct = std::getenv("NFS_INTERP_CAM_TRACE") != nullptr; ct) {
            static uint64_t n = 0;
            if (++n % 15 == 0 || n < 40) {
                const auto pos = [](const float* v, int i) { return -(v[4*i] * v[12] + v[4*i+1] * v[13] + v[4*i+2] * v[14]); };
                std::fprintf(stderr, "camtrace %llu seq %llu (+%llu) pos %.2f %.2f %.2f fwd %.3f %.3f %.3f dist2 %.4f dot %.5f fov %.2f asp %.3f near %.3f far %.1f%c",
                             (unsigned long long)n, (unsigned long long)cam.seq, (unsigned long long)(cam.seq - interp_.seq),
                             pos(cam.view, 0), pos(cam.view, 1), pos(cam.view, 2), cam.view[2], cam.view[6], cam.view[10],
                             dist2, dot, cam.fov_y_deg, cam.aspect, cam.near_plane, cam.far_plane, 10);
            }
        }
        if (!scene || !fresh) {
            if (!fresh) ++missing_camera_;
            if (!scene) ++missing_depth_;
            interp_.seq = cam.seq;
            interp_.seeded = false;
            interp_.reset = true;
            return nil;
        }
        static const bool guard = present_option("NFS_INTERP_GUARD");
        static const auto limit = [](const char* name, double fallback, double lo, double hi) {
            const char* v = std::getenv(name);
            return v ? std::clamp(std::atof(v), lo, hi) : fallback;
        };
        static const double max_dt = 0.001 * limit("NFS_INTERP_MAX_DT_MS", 38, 20, 200);
        static const double max_dist = limit("NFS_INTERP_MAX_SPEED", 4.5, 0.5, 50);
        static const double min_dot = std::cos(limit("NFS_INTERP_MAX_ROT_DEG", 12, 2, 90) * 0.0174532925199433);
        const bool skip = guard && (dt > max_dt || dist2 > max_dist * max_dist || dot < min_dot ||
                                    completed_.load() < last_present_submit_);
        const bool make = !skip && scene && fresh && interp_.seeded && dt > 0 && dt < 0.25 && dist2 <= 400 && dot >= 0.7f &&
                          build_reproj_matrix(cam.vp, interp_.vp, u);
        id<MTLCommandBuffer> cb = cmd();
        // With a HUD layer: interpolate the pre-HUD image, hand MetalFX the finished frame as uiTexture
        // (uiTextureComposited=YES): it takes the HUD out and puts it back sharp and unmoved.
        id<MTLTexture> pre = pre_hud_scan_valid_ ? display_values(pre_hud_scan_, pre_hud_values_) : nil;
        const bool hud = interp_.ui != nil && pre && pre.width == scan.width && pre.height == scan.height &&
                         pre.pixelFormat == scan.pixelFormat;
        copy_or_resample_2d(cb, interp_.resample_pso, hud ? pre : scan, interp_.current);
        // (uiTexture must not be nil once uiTextureFormat is set: without a snapshot, ui == color, no HUD diff.)
        if (interp_.ui) copy_or_resample_2d(cb, interp_.resample_pso, scan, interp_.ui);
        if (hud) ++hud_frames_; else ++nohud_frames_;
        if (make) {
            id<MTLTexture> scene_depth = scene->texture;
            id<MTLFXFrameInterpolator> fx = interp_.fx;
            // 2. Normalize scene depth (handles 704-vs-720 crop and D32S8 -> D32Float).
            MTLRenderPassDescriptor* rpd = [MTLRenderPassDescriptor renderPassDescriptor];
            rpd.depthAttachment.texture = interp_.depth;
            rpd.depthAttachment.loadAction = MTLLoadActionDontCare;
            rpd.depthAttachment.storeAction = MTLStoreActionStore;
            id<MTLRenderCommandEncoder> ren = [cb renderCommandEncoderWithDescriptor:rpd];
            [ren setRenderPipelineState:interp_.depth_pso];
            [ren setDepthStencilState:interp_.depth_dss];
            [ren setFragmentTexture:scene_depth atIndex:0];
            [ren setFragmentBytes:&u length:sizeof(u) atIndex:0];
            [ren drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
            [ren endEncoding];

            // 3. Compute per-pixel camera motion vectors (RG16Float, backward pixel offsets). With camera vectors
            // off (default, motionVectorScale 0) only once, so the texture holds finite values (0 * NaN = NaN).
            static const bool camera_mv = [] { const char* c = std::getenv("NFS_METALFX_INTERP_CAMERA_MV"); return c && c[0] == '1'; }();
            if (camera_mv || !interp_.motion_ready) {
            interp_.motion_ready = true;
            id<MTLComputeCommandEncoder> cmp = [cb computeCommandEncoder];
            [cmp setComputePipelineState:interp_.mv_pso];
            [cmp setTexture:interp_.depth atIndex:0];
            [cmp setTexture:interp_.motion atIndex:1];
            [cmp setBytes:&u length:sizeof(u) atIndex:0];
            const MTLSize tg = MTLSizeMake(8, 8, 1);
            const MTLSize grid = MTLSizeMake((u.width + 7u) / 8u, (u.height + 7u) / 8u, 1);
            [cmp dispatchThreadgroups:grid threadsPerThreadgroup:tg];
            [cmp endEncoding];
            }

            // 4. Encode Apple MetalFX frame interpolation (prev_color -> cur_color).
            fx.colorTexture = interp_.current;
            fx.prevColorTexture = interp_.previous;
            fx.depthTexture = interp_.depth;
            fx.motionTexture = interp_.motion;
            fx.outputTexture = interp_.extra;
            if (interp_.ui && [fx respondsToSelector:@selector(setUiTexture:)]) {
                fx.uiTexture = interp_.ui;
                if ([fx respondsToSelector:@selector(setUiTextureComposited:)])
                    fx.uiTextureComposited = YES;
            }
            static const float mv_scale = [] {
                // Camera motion vectors are opt-in (NFS_METALFX_INTERP_CAMERA_MV=1): measured 2026-12-09 on the M1,
                // they never beat MetalFX's own optical flow and made zoomed/inner-rectangle frames in a burnout
                // (gen vs real neighbour 7.0 vs 0.5 with optical flow only). The chase-cam car moves with the camera,
                // so camera-only vectors are wrong on it anyway.
                if (const char* c = std::getenv("NFS_METALFX_INTERP_CAMERA_MV"); c == nullptr || c[0] != '1') {
                    std::fprintf(stderr, "nfs: interp: optical flow only (NFS_METALFX_INTERP_CAMERA_MV=1 for camera vectors)\n");
                    return 0.0f;
                }
                if (const char* z = std::getenv("NFS_METALFX_INTERP_MV_ZERO"); z != nullptr && z[0] == '1') {
                    std::fprintf(stderr, "nfs: interp: NFS_METALFX_INTERP_MV_ZERO=1 (motionVectorScale=0, optical flow only)\n");
                    return 0.0f;
                }
                if (const char* s = std::getenv("NFS_METALFX_INTERP_MV_SIGN"); s != nullptr && std::atoi(s) < 0) {
                    std::fprintf(stderr, "nfs: interp: NFS_METALFX_INTERP_MV_SIGN=-1 (inverted motionVectorScale)\n");
                    return -1.0f;
                }
                return 1.0f;
            }();
            fx.motionVectorScaleX = mv_scale;
            fx.motionVectorScaleY = mv_scale;
            fx.jitterOffsetX = cam.jitter_x;
            fx.jitterOffsetY = cam.jitter_y;
            fx.nearPlane = u.near_plane;
            fx.farPlane = u.far_plane;
            fx.fieldOfView = std::clamp(cam.fov_y_deg, 1.0f, 175.0f);
            fx.aspectRatio = std::clamp((cam.aspect > 0.1f ? cam.aspect : float(scan.width) / scan.height), 0.25f, 6.0f);
            fx.deltaTime = std::clamp(float(dt), 1e-4f, 0.25f);
            fx.depthReversed = u.depth_reversed ? YES : NO;
            fx.shouldResetHistory = interp_.reset ? YES : NO;
            [fx encodeToCommandBuffer:cb];

            if (interp_.display_extra != interp_.extra)
                copy_or_resample_2d(cb, interp_.resample_pso, interp_.extra, interp_.display_extra);
        }
        std::swap(interp_.previous, interp_.current);
        interp_.reset = !make;
        interp_.seeded = true;
        interp_.seq = cam.seq;
        std::memcpy(interp_.view, cam.view, sizeof(interp_.view));
        std::memcpy(interp_.vp, cam.vp, sizeof(interp_.vp));
        return make ? interp_.display_extra : nil;
    }
#endif
    static bool present_option(const char* name) {
        const char* value = std::getenv(name);
        return value && value[0] == '1';
    }
    const bool spatial_requested_ = [] {
        const char* v = std::getenv("NFS_METALFX");
        if (v && *v) return *v == '1';
        const char* hd = std::getenv("NFS_HD60_METALFX");
        if (hd && hd[0] == '1') return true;
        return nfs_metalfx_preset() != NfsMetalFxPreset::kOff;
    }();
    const bool interp_requested_ = present_option("NFS_METALFX_INTERP");
    const int fill_mode_ = [] {
        const char* s = std::getenv("NFS_FILL");
        const int n = s ? std::atoi(s) : 0;
        return n == 1 || n == 2 ? n : 0;
    }();
    const bool stretch_ = fill_mode_ == 1;
    const bool skip_drc_ = present_option("NFS_SKIP_DRC_RENDER");
    const uint32_t cube_interval_ = [] {
        const char* s = std::getenv("NFS_CUBE_THROTTLE");
        return s ? static_cast<uint32_t>(std::max(0, std::atoi(s))) : 0u;
    }();
#if NFS_IOS
    // CP only. Hold one schedule across all clears, draws and copies of a
    // guest frame, including its dependent cube mip and filter targets.
    uint32_t ios_cube_interval_ = cube_interval_;
    void latch_ios_cube_interval() {
        if (cube_interval_ != 3 || replay60_ || !(n60_present_ || interp_requested_)) return;
        const int level = ios_thermal_level();
        if (n60_present_ && !interp_requested_) {
            // Native 60 sheds GPU watts from the start, before iPadOS throttles at Serious.
            ios_cube_interval_ = level >= 2 ? 12u : level == 1 ? 10u : 6u;
        } else {
            ios_cube_interval_ = level >= 2 ? 10u : level == 1 ? 6u : 3u;
        }
    }
#endif
    bool cube_hold_frame() const {
#if NFS_IOS
        const auto interval = ios_cube_interval_;
#else
        const auto interval = cube_interval_;
#endif
        return interval >= 2 && frame_number_ > cube_discovery_frame_ + 1 && frame_number_ % interval;
    }
    Target* drc_target_ = nullptr;
    uint64_t cube_discovery_frame_ = 0, cube_skips_ = 0, drc_skips_ = 0;

    bool hidden_drc(const Target* t) const {
        return skip_drc_ && t && t == drc_target_ && !t->drc_observed && !t->write_back && !tv_targets_.count(t);
    }
    bool reuse_cube(const Target* t) const {
        return cube_hold_frame() && t && t->ever_drawn && t->written > t->overwritten && !t->pending_clear;
    }
    const uint32_t output_cap_ = [] {
        const char* v = std::getenv("NFS_METALFX_OUT");
        const int cap = v && *v >= '0' && *v <= '9' ? std::atoi(v) : 0;
        return cap >= 360 && cap <= 8640 ? uint32_t(cap) : 0u;
    }();
    double present_wait_[5] = {};
    uint64_t last_swap_event_ = 0, real_presents_ = 0, extra_presents_ = 0, last_present_submit_ = 0;
    uint64_t missing_camera_ = 0, missing_depth_ = 0, hud_frames_ = 0, nohud_frames_ = 0;
    struct Shown {
        std::atomic<uint64_t> real{0}, generated{0};
        // On-screen pacing (presentedTime deltas): <12 ms, 12-21 (one refresh), 21-29, 29-38 (two), >38; max.
        std::mutex m;
        double last = 0, max_gap = 0;
        uint64_t bins[5] = {};
        void presented(double t) {
            std::lock_guard lock(m);
            if (last > 0 && t > last) {
                const double ms = (t - last) * 1000.0;
                bins[ms < 12 ? 0 : ms < 21 ? 1 : ms < 29 ? 2 : ms < 38 ? 3 : 4]++;
                max_gap = std::max(max_gap, ms);
            }
            last = std::max(last, t);
        }
    };
    std::shared_ptr<Shown> shown_;
    bool new_tv_scan_ = false;
    double last_swap_time_ = 0, measured_period_ = 1001.0 / 30000.0;
#if __has_include(<MetalFX/MetalFX.h>)
    // One instance per encoding thread. Only the CP chooses output geometry.
    struct Spatial28 {
        id<MTLFXSpatialScaler> scaler = nil;
        id<MTLTexture> stage = nil;
        std::array<NSUInteger, 6> key{};
        bool prepare(id<MTLDevice> device, id<MTLTexture> src, uint32_t ow, uint32_t oh,
                     MTLPixelFormat output = MTLPixelFormatInvalid) {
            if (output == MTLPixelFormatInvalid) output = src.pixelFormat;
            const std::array<NSUInteger, 6> next{src.width, src.height, ow, oh, src.pixelFormat, output};
            if (key == next) return false;
            key = next;
            scaler = nil;
            stage = nil;
            if (@available(iOS 17.0, macOS 13.0, *)) {
                if ([MTLFXSpatialScalerDescriptor supportsDevice:device]) {
                    MTLFXSpatialScalerDescriptor* d = [MTLFXSpatialScalerDescriptor new];
                    d.inputWidth = src.width;
                    d.inputHeight = src.height;
                    d.outputWidth = ow;
                    d.outputHeight = oh;
                    d.colorTextureFormat = src.pixelFormat;
                    d.outputTextureFormat = output;
                    d.colorProcessingMode = MTLFXSpatialScalerColorProcessingModePerceptual;
                    scaler = [d newSpatialScalerWithDevice:device];
                }
            }
            return true;
        }
        bool encode(id<MTLCommandBuffer> cb, id<MTLTexture> src, id<MTLTexture> dst) {
            if (@available(iOS 17.0, macOS 13.0, *)) {
                if (!scaler || !dst || (dst.usage & scaler.outputTextureUsage) != scaler.outputTextureUsage) return false;
                const uint32_t sw = uint32_t(src.width), sh = uint32_t(src.height);
                if ((src.usage & scaler.colorTextureUsage) != scaler.colorTextureUsage) {
                    if (!stage) stage = make_private_tex(src.device, src.pixelFormat, sw, sh,
                                                        scaler.colorTextureUsage | MTLTextureUsageShaderRead);
                    if (!stage || !blit_copy_2d(cb, src, stage, sw, sh)) return false;
                    src = stage;
                }
                scaler.colorTexture = src;
                scaler.outputTexture = dst;
                scaler.inputContentWidth = sw;
                scaler.inputContentHeight = sh;
                [scaler encodeToCommandBuffer:cb];
                return true;
            }
            return false;
        }
    } spatial_;
    id<MTLTexture> scaled_scan_ = nil;
#endif

    id<MTLTexture> upscale(id<MTLTexture> src, uint32_t w, uint32_t h,
                           __strong id<MTLTexture>* slot = nullptr) {
        if (!spatial_requested_ || !src || w < 2 || h < 2) return src;
#if __has_include(<MetalFX/MetalFX.h>)
        if (@available(iOS 17.0, macOS 13.0, *)) {
            const uint32_t sw = static_cast<uint32_t>(src.width), sh = static_cast<uint32_t>(src.height);
            uint32_t ow = w, oh = h;
            if (output_cap_) {
                oh = std::min(h, output_cap_);
                ow = std::max(2u, uint32_t(uint64_t(oh) * (stretch_ ? w : sw) / (stretch_ ? h : sh)) & ~1u);
                if (ow > w) {
                    ow = w & ~1u;
                    if (!stretch_) oh = std::max(2u, uint32_t(uint64_t(ow) * sh / sw) & ~1u);
                }
            } else if (!stretch_) {
                if (uint64_t(w) * sh > uint64_t(h) * sw) ow = std::max(2u, uint32_t(uint64_t(h) * sw / sh) & ~1u);
                else oh = std::max(2u, uint32_t(uint64_t(w) * sh / sw) & ~1u);
            }
            if (ow <= sw || oh <= sh) return src;
            const bool changed = spatial_.prepare(device_, src, ow, oh);
            if (changed) scaled_scan_ = nil;
            if (!spatial_.scaler) {
                if (changed) std::fprintf(stderr, "ttt2: GPU: native MetalFX spatial unavailable; using sampler (%ux%u -> %ux%u)\n",
                                          sw, sh, ow, oh);
                return src;
            }
            // Only the CP touches this acquired slot. Never lend the shared scratch
            // image to a presenter that can outlive this tick.
            auto& dst = slot ? *slot : scaled_scan_;
            const auto usage = spatial_.scaler.outputTextureUsage | MTLTextureUsageShaderRead;
            if (!dst || dst.width != ow || dst.height != oh || dst.pixelFormat != src.pixelFormat ||
                (dst.usage & usage) != usage)
                dst = make_private_tex(device_, src.pixelFormat, ow, oh, usage);
            end_encoders(); // MetalFX and the optional input blit own their encoders.
            const bool measurePanel = panel_times_ && n60_present_ && !replay60_ && !interp_requested_;
            const bool measure30 = (measurePanel || (output30_ && slot)) && dst && total_frames_ % 90 == 31;
            if (measure30) flush(); // isolate direct real spatial + any input stage
            if (!dst || !spatial_.encode(cmd(), src, dst)) {
                spatial_.scaler = nil;
                std::fprintf(stderr, "ttt2: GPU: spatial encode failed; using sampler\n");
                return src;
            }
            if (measure30) {
                timeOutput30(cmd(), measurePanel ? "panel-CP-FX" : "B-FX");
                if (measurePanel) flush(); // omit subsequent slot copies from the probe
            }
            if (changed) std::fprintf(stderr, "ttt2: GPU: native MetalFX spatial active (%ux%u -> %ux%u)\n",
                                      sw, sh, ow, oh);
            return dst;
        }
#endif
        static bool reported = false;
        if (!reported) std::fprintf(stderr, "ttt2: GPU: spatial MetalFX unavailable; using sampler\n");
        reported = true;
        return src;
    }

    static MTLPixelFormat display_format(MTLPixelFormat f) {
        if (f == MTLPixelFormatRGBA8Unorm_sRGB) return MTLPixelFormatRGBA8Unorm;
        if (f == MTLPixelFormatBGRA8Unorm_sRGB) return MTLPixelFormatBGRA8Unorm;
        return f;
    }
    id<MTLTexture> tv_values_ = nil, pre_hud_values_ = nil;

