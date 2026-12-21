private:
    static id<MTLTexture> display_values(id<MTLTexture> src, __strong id<MTLTexture>& view) {
        if (!src || display_format(src.pixelFormat) == src.pixelFormat) {
            view = nil;
            return src;
        }
        if (view.parentTexture != src) view = [src newTextureViewWithPixelFormat:display_format(src.pixelFormat)];
        return view ? view : src;
    }

    bool panel_enabled() const {
        return panel_requested_ && n60_present_ && !replay60_ && !interp_requested_ && !async24_ && !budget23_;
    }
    bool panel_direct() const {
#if __has_include(<MetalFX/MetalFX.h>)
        if (@available(iOS 17.0, macOS 13.0, *)) {
            return panel_enabled() && panel_direct_requested_ && spatial_requested_ &&
                   sharpness_ == 0 && fill_mode_ != 2 && !std::getenv("NFS_METAL_DUMP");
        }
#endif
        return false;
    }

    // Use the same dimensions for both resize checks. Keep the window and
    // its logical bounds unchanged. Only the drawable has fewer pixels.
    static void fit_panel(uint32_t& w, uint32_t& h) {
        if (w < 2 || h < 2 || (w <= 1920 && h <= 1200)) return;
        if (uint64_t(w) * 1200 >= uint64_t(h) * 1920) {
            h = std::max(2u, uint32_t(uint64_t(h) * 1920 / w) & ~1u);
            w = 1920;
        } else {
            w = std::max(2u, uint32_t(uint64_t(w) * 1200 / h) & ~1u);
            h = 1200;
        }
    }
    // CP only. Optional contiguous A/B/B/A blocks, 5400 title frames each.
    // Keep drawable usage and the CP/guest build identical across arms.
    bool panel_active() const {
        if (!panel_enabled()) return false;
        const uint64_t arm = (total_frames_ / 5400) % 4;
        return !panel_ab_ || arm == 1 || arm == 2;
    }
    void presentation_size(uint32_t& w, uint32_t& h) {
        host::drawable_size(w, h);
        if (!panel_enabled()) return;
        const uint32_t ww = w, wh = h;
        const bool active = panel_active();
        if (active) fit_panel(w, h);
        if (ww != panel_window_w_ || wh != panel_window_h_ || active != panel_last_) {
            panel_last_ = active;
            panel_window_w_ = ww;
            panel_window_h_ = wh;
            std::fprintf(stderr, "nfs: n60_panel: frame=%llu active=%d window=%ux%u drawable=%ux%u\n",
                         (unsigned long long)total_frames_, int(active), ww, wh, w, h);
        }
    }
    bool panel_last_ = false;
    uint32_t panel_window_w_ = 0, panel_window_h_ = 0; // CP only

#if TARGET_OS_IOS
    bool ios_vsync_pace_ = false;
    double ios_min_duration(double hz) const {
        const double target = frame_seconds_;
        return hz > 20.0 ? std::max(0.0, target - 0.5 / hz) : target * 0.75;
    }
#endif

    void init_presentation() {
        layer_ = (__bridge CAMetalLayer*)host::create_metal_layer();
        layer_.device = device_;
        layer_.pixelFormat = MTLPixelFormatBGRA8Unorm;
        // Only the direct MetalFX / blit-present paths need non-framebufferOnly drawables.
        layer_.framebufferOnly = !(panel_direct() || gpu1080_blit_present_);
        if (panel_direct() || gpu1080_blit_present_) layer_.opaque = YES; // present_fs would have forced alpha to one
        if (panel_enabled())
            std::fprintf(stderr, "nfs: n60_panel: box=1920x1200 directRequested=%d armed=%d sharpen=%.2f\n",
                         int(panel_direct_requested_), int(panel_direct()), double(sharpness_));
        layer_.maximumDrawableCount = 3;
        // The frame-generation presenter uses successive display refreshes for the pair.
#if !TARGET_OS_IOS
        const char* vsync = std::getenv("NFS_VSYNC");
        const bool sync = interp_requested_ || !vsync || *vsync != '0';
        layer_.displaySyncEnabled = sync && !std::getenv("NFS_METAL_NO_VSYNC");
        std::fprintf(stderr, "ttt2: gpu: Metal display sync %s\n", layer_.displaySyncEnabled ? "on" : "off");
#endif
        if (async24_ || stats23_ || n60_present_ || (interp_requested_ && present_option("NFS_METALFX_INTERP_TRACE"))) shown_ = std::make_shared<Shown>();
        NSError* error = nil;
        id<MTLLibrary> lib = [device_ newLibraryWithSource:[NSString stringWithUTF8String:kPresentSource]
                                                   options:nil
                                                     error:&error];
        if (lib == nil) fatal("Metal: present shader: %s", error.localizedDescription.UTF8String);
        MTLRenderPipelineDescriptor* pd = [MTLRenderPipelineDescriptor new];
        pd.vertexFunction = [lib newFunctionWithName:@"present_vs"];
        pd.fragmentFunction = [lib newFunctionWithName:@"present_fs"];
        pd.colorAttachments[0].pixelFormat = layer_.pixelFormat;
        present_pipeline_ = [device_ newRenderPipelineStateWithDescriptor:pd error:&error];
        if (present_pipeline_ == nil) fatal("Metal: present pipeline: %s", error.localizedDescription.UTF8String);
        MTLSamplerDescriptor* sd = [MTLSamplerDescriptor new];
        sd.minFilter = sd.magFilter = MTLSamplerMinMagFilterLinear;
        present_sampler_ = [device_ newSamplerStateWithDescriptor:sd];
        const uint32_t fps = host::display::active().fps;
        frame_seconds_ = 1.0 / (fps >= 15 && fps <= 60 ? fps : 30);
        if (const char* v = std::getenv("NFS_METAL_FRAME_MS")) frame_seconds_ = std::atof(v) / 1000.0;
#if TARGET_OS_IOS
        if (n60_present_ && !interp_requested_ && !replay60_) {
            const char* pace = std::getenv("NFS_IOS_VSYNC_PACE");
            ios_vsync_pace_ = !pace || *pace == '1';
            const double hz = host::window_refresh_rate();
            if (ios_vsync_pace_)
                std::fprintf(stderr, "nfs: ios_vsync: active (display=%.0f Hz, target=%.2f ms, minDur=%.2f ms)\n",
                             hz, frame_seconds_ * 1000, ios_min_duration(hz) * 1000);
            else std::fprintf(stderr, "nfs: ios_vsync: off\n");
        }
#endif
    }

    MTLViewport picture_viewport(uint32_t w, uint32_t h, id<MTLTexture> image) const {
        const int32_t iw = static_cast<int32_t>(image.width), ih = static_cast<int32_t>(image.height);
        bool one_to_one = false;
        host::touch::Rect rect = host::touch::letterbox(w, h, iw, ih, &one_to_one);
        if (stretch_ || (fill_mode_ == 2 && !one_to_one)) {
            static const int lines = [] {
                const char* s = std::getenv("NFS_FILL_CROP");
                return s ? std::clamp(std::atoi(s), 0, 180) : 8;
            }();
            const int crop = static_cast<int>(int64_t{ih} * lines / 720);
            const int active = ih - (4 * crop < ih ? 2 * crop : 0);
            const double scale = std::max(double(w) / iw, double(h) / active);
            rect.w = stretch_ ? int(w) : int(std::lround(iw * scale));
            rect.h = stretch_ ? int(int64_t{h} * ih / active) : int(std::lround(ih * scale));
            rect.x = (int(w) - rect.w) / 2;
            rect.y = (int(h) - rect.h) / 2;
        }
        host::note_picture(rect, w, h);
        return {double(rect.x), double(rect.y), double(rect.w), double(rect.h), 0, 1};
    }

    void draw_drawable(id<CAMetalDrawable> drawable, id<MTLTexture> scan) {
        const uint32_t w = static_cast<uint32_t>(drawable.texture.width), h = static_cast<uint32_t>(drawable.texture.height);
        id<MTLTexture> raw_scan = scan;
        scan = upscale(scan, w, h);
        if (hd60_metalfx_ && scan != raw_scan) ++hd60_fx_frames_;
        const MTLViewport vp = scan ? picture_viewport(w, h, scan) : MTLViewport{};
        const bool cover = hd60_tiles_ && scan && w && h && vp.originX <= 0 && vp.originY <= 0 &&
                           vp.originX + vp.width >= w && vp.originY + vp.height >= h;
        MTLRenderPassDescriptor* rp = [MTLRenderPassDescriptor renderPassDescriptor];
        rp.colorAttachments[0].texture = drawable.texture;
        rp.colorAttachments[0].loadAction = cover ? MTLLoadActionDontCare : MTLLoadActionClear;
        if (cover) hd60_present_dontcare_.fetch_add(1, std::memory_order_relaxed);
        rp.colorAttachments[0].storeAction = MTLStoreActionStore;
        rp.colorAttachments[0].clearColor = MTLClearColorMake(0, 0, 0, 1);
        id<MTLRenderCommandEncoder> e = [cmd() renderCommandEncoderWithDescriptor:rp];
        if (scan) {
            [e setViewport:vp];
            [e setRenderPipelineState:present_pipeline_];
            [e setFragmentTexture:scan atIndex:0];
            [e setFragmentSamplerState:present_sampler_ atIndex:0];
            [e setFragmentBytes:&sharpness_ length:sizeof(sharpness_) atIndex:0];
            [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
        }
        [e endEncoding];
    }

    void queue_drawable(id<CAMetalDrawable> drawable, double interval, double hz, bool generated) {
        if (shown_) {
            auto counts = shown_;
            [drawable addPresentedHandler:^(id<MTLDrawable> d) {
                if (d.presentedTime > 0) {
                    (generated ? counts->generated : counts->real).fetch_add(1);
                    counts->presented(d.presentedTime);
                }
            }];
        }
#if TARGET_OS_IOS
        // Non-threaded fallback (e.g. a repeated scan without fresh TV data).
        if (n60_present_ && !interp_requested_ && !replay60_) {
            if (ios_vsync_pace_) [cmd() presentDrawable:drawable afterMinimumDuration:ios_min_duration(hz)];
            else [cmd() presentDrawable:drawable];
            return;
        }
        // Preserve the pre-existing 60 Hz fallback for 30 fps and interpolation.
        hz = 60.0;
#endif
        static const bool no_pace = std::getenv("NFS_INTERP_NOPACE") != nullptr; // (diagnosis: plain presents)
        if (no_pace) {
            [cmd() presentDrawable:drawable];
            return;
        }
        const double minimum = hz > 20 ? interval - 0.5 / hz : interval * 0.75;
        [cmd() presentDrawable:drawable afterMinimumDuration:std::max(0.0, minimum)];
    }

    // NFS_METAL_PRESENT_THREAD=1 (with interpolation): the title thread prepares each frame's images (real and
    // generated, already upscaled) in a ring and returns; this thread shows them one display refresh apart, so
    // waiting for drawables no longer holds up the title.
    struct PresentSlot {
        id<MTLTexture> real = nil, extra = nil;
        bool busy = false, hasExtra = false;
        bool cb_committed = false;
        uint32_t panel_w = 0, panel_h = 0; // nonzero only for immutable, unscaled input
        uint64_t ready_event = 0; // MTLEvent value on queue_ before present_queue_ reads slot
        uint64_t gen = 0;         // monotonic generation; prevents stale callbacks clearing a reused slot
        uint64_t render_submit = 0; // queue_ submission stamp for idle-GPU watchdog
        double busy_since = 0.0;
        id<MTLCommandBuffer> pres_cb = nil;
        id<MTLTexture> scan24 = nil, view24 = nil;
        id<MTLBuffer> heap24 = nil, scratch24 = nil;
        std::shared_ptr<Result24> ticket24;
    };
    id<MTLEvent> streamEvent24_ = nil;
    bool streamDirty24_ = false;
    uint64_t streamVersion24_ = 0;
    double snapshot24_ = 1.3; // initial 13 MB at 10 GB/s effective copy rate
    // The worker will see this exact sequence, including selected-out producers.
    // Never infer death from the end of G: B of the next tick can still read it.
    static const void* root30(id<MTLTexture> t) {
        while (t.parentTexture) t = t.parentTexture;
        return (__bridge const void*)t;
    }
    static bool single30(id<MTLTexture> t) {
        return t && !t.parentTexture && t.textureType == MTLTextureType2D && t.sampleCount == 1 &&
               t.mipmapLevelCount == 1 && t.storageMode == MTLStorageModePrivate;
    }
    // Only one full-sized level, no resolves. Treat packed depth and stencil
    // as one lifetime. A depth-only clear must preserve any live stencil.
    struct Slot30 {
        MTLRenderPassAttachmentDescriptor* a = nil;
        MTLRenderPassAttachmentDescriptor* b = nil;
        bool clear = false;
    };
    static Slot30 slot30(MTLRenderPassDescriptor* rp, MTLRenderPassAttachmentDescriptor* a, bool depth) {
        auto t = a.texture;
        if (!single30(t) || a.slice || a.level || a.resolveTexture) return {};
        if (!rp.renderTargetWidth && !rp.renderTargetHeight) {
            // flush_clear uses a single attachment with implicit full extent.
            if (depth ? rp.colorAttachments[0].texture != nil :
                (rp.depthAttachment.texture || rp.stencilAttachment.texture || a != rp.colorAttachments[0])) return {};
            for (unsigned j = 1; j < 8; ++j) if (rp.colorAttachments[j].texture) return {};
        } else if (rp.renderTargetWidth != t.width || rp.renderTargetHeight != t.height) return {};
        MTLRenderPassAttachmentDescriptor* b = depth && has_stencil(t.pixelFormat) ? rp.stencilAttachment : nil;
        if (b && (b.texture != t || b.slice || b.level || b.resolveTexture)) return {};
        return {a, b, a.loadAction == MTLLoadActionClear && (!b || b.loadAction == MTLLoadActionClear)};
    }
    void discard30(const Slot30& s, Counts30& out) {
        if (!s.a || s.a.storeAction != MTLStoreActionStore ||
            (s.b && s.b.storeAction != MTLStoreActionStore)) return;
        bool replace = false;
        if (transient30_ && s.clear) {
            if (@available(iOS 17.0, macOS 11.0, *)) {
                if ([device_ supportsFamily:MTLGPUFamilyApple1]) {
                    auto t = s.a.texture;
                    auto* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:t.pixelFormat
                                     width:t.width height:t.height mipmapped:NO];
                    d.usage = MTLTextureUsageRenderTarget;
                    d.storageMode = MTLStorageModeMemoryless;
                    auto tmp = [device_ newTextureWithDescriptor:d];
                    if (tmp) {
                        s.a.texture = tmp;
                        if (s.b) s.b.texture = tmp;
                        ++out.transient;
                        replace = true;
                    }
                }
            }
        }
        if (!replace && !stores30_) return;
        s.a.storeAction = MTLStoreActionDontCare;
        if (s.b) s.b.storeAction = MTLStoreActionDontCare;
        if (!replace) ++out.stores;
    }
    // Signatures from matched G trials. Never match by size alone: F4E90000
    // is also a depth buffer and a smaller bloom target. No visibility pass.
    static unsigned effect30(uint32_t a, uint32_t w, uint32_t h) {
        if (a == 0xf4e90000 && w == 640 && h == 352) return 31;
        if (w != h) return 0;
        auto six = [&](uint32_t base, uint32_t step, unsigned first) {
            return a >= base && a-base < step*6 && (a-base)%step == 0 ? first+(a-base)/step : 0u;
        };
        if (w == 128) return six(0xf5e40000, 65536, 1);
        if (w == 64) return six(0xf5ec0000, 16384, 7);
        if (w != 32) return 0;
        return six(0xf5ee0000, 4096, 13) + six(0x120d4000, 4096, 19) + six(0x120dc000, 4096, 25);
    }
    static bool shader30(unsigned id30, const Draw24& d) {
        if (!id30 || d.discard || (d.count != 4 && d.count != 6) || d.instances != 1 || d.depthAddr) return false;
        auto v = d.shader[0], f = d.shader[1];
        if (id30 <= 18) return v == 0xf88c64c8402c917eULL && f == 0xefdd8c63f0a3e817ULL;
        if (id30 <= 30) return v == 0x92caf84599322889ULL &&
            f == (id30 <= 24 ? 0x387b8ca3942d5db9ULL : 0x7a8f6a2653f958fbULL);
        return v == 0x9bd44272fb72ded1ULL && f == 0xdbfbe4a1884ebfa4ULL;
    }
    // Run after select24. Keep record numbering and every downstream copy.
    // A must-have condition for reusing B is that no other op in G can
    // overwrite that physical result, including via a view or pending clear.
    void reuse30(Tape24& p) {
        std::unordered_map<const void*, unsigned> writers;
        for (auto* rp : p.passes) {
            auto track = [&](MTLRenderPassAttachmentDescriptor* a) {
                if (a.texture) ++writers[root30(a.texture)];
                if (a.resolveTexture) ++writers[root30(a.resolveTexture)];
            };
            for (unsigned j = 0; j < 8; ++j) track(rp.colorAttachments[j]);
            track(rp.depthAttachment);
            track(rp.stencilAttachment);
        }
        for (const auto& [op,i] : p.ops) {
            if (op == Op24::Pass || op == Op24::Draw || op == Op24::Scan) continue;
            const auto& c = p.copies[i];
            ++writers[root30(op == Op24::Mips ? c.from : c.to)];
        }
        std::array<size_t,32> pos{};
        uint32_t seen = 0, duplicate = 0;
        for (size_t n = 0; n+1 < p.ops.size(); ++n) {
            if (p.ops[n].first != Op24::Pass || p.ops[n+1].first != Op24::Draw ||
                (n+2 < p.ops.size() && p.ops[n+2].first == Op24::Draw)) continue;
            const auto& d = p.draws[p.ops[n+1].second];
            unsigned k = d.effect30;
            if (!shader30(k,d)) continue;
            auto* rp = p.passes[p.ops[n].second];
            auto a = rp.colorAttachments[0];
            if (!slot30(rp,a,false).a || a.storeAction != MTLStoreActionStore ||
                rp.depthAttachment.texture || rp.stencilAttachment.texture || writers[root30(a.texture)] != 1)
                continue;
            bool single = true;
            for (unsigned j = 1; j < 8; ++j) if (rp.colorAttachments[j].texture) single = false;
            if (!single) continue;
            uint32_t bit = 1u << k;
            duplicate |= seen & bit;
            seen |= bit;
            pos[k] = n;
        }
        seen &= ~duplicate;
        std::vector<uint8_t> skip(p.passes.size());
        auto group = [&](bool enabled, unsigned first, unsigned last, uint64_t& counter) {
            if (!enabled) return;
            for (unsigned k = first; k <= last; ++k) if (!(seen & (1u << k))) return;
            for (unsigned k = first; k <= last; ++k) skip[p.ops[pos[k]].second] = 1;
            counter += last-first+1;
        };
        auto& x = p.changes30;
        group(mips30_ && probes26_,1,18,x.mips);
        group(filters30_ && probes26_,19,30,x.filters);
        group(mask30_,31,31,x.mask);
        if (!x.mips && !x.filters && !x.mask) return;
        size_t out = 0;
        for (size_t n = 0; n < p.ops.size(); ++n) {
            const auto entry = p.ops[n];
            if (entry.first == Op24::Pass && skip[entry.second]) { ++n; continue; }
            p.ops[out++] = entry;
        }
        p.ops.resize(out);
    }
    void optimize30(Tape24& p) {
        // Copies are reads of the source. Pass loads, partial writes and mip
        // regeneration break the chain. Look through draw bindings only when
        // an overwrite is found. All texture slots used by VS/PS are on tape.
        struct Last {
            size_t stamp = 0;
            Slot30 slot;
            bool copy = false, read = false;
        };
        std::unordered_map<const void*, Last> history;
        history.reserve(128);
        std::vector<uint8_t> remove(p.copies.size());
        auto& out = p.changes30;
        const auto kill = [&](const void* k, const Last& prev, size_t end) {
            if (!prev.stamp || prev.read || (prev.copy ? !blits30_ : !prev.slot.a)) return;
            for (size_t j = prev.stamp; j < end; ++j) {
                auto [op,i] = p.ops[j];
                if (op != Op24::Draw) continue;
                const auto& d = p.draws[i];
                for (unsigned a = d.tex; a < d.endTex; ++a)
                    if (root30(p.textures[a].texture) == k) return;
            }
            if (prev.copy) {
                remove[p.ops[prev.stamp-1].second] = 1;
                ++out.dead;
            } else discard30(prev.slot, out);
        };
        for (size_t n = 0; n < p.ops.size(); ++n) {
            auto [op,i] = p.ops[n];
            if (op == Op24::Draw) continue;
            if (op == Op24::Pass) {
                auto* rp = p.passes[i];
                auto write = [&](MTLRenderPassAttachmentDescriptor* a, bool depth) {
                    if (!a.texture) return;
                    auto key = root30(a.texture);
                    auto& prev = history[key];
                    auto slot = slot30(rp, a, depth);
                    if (slot.clear) kill(key, prev, n);
                    prev = {n+1, slot, false, false};
                    if (a.resolveTexture) history[root30(a.resolveTexture)] = {n+1, {}, false, false};
                };
                for (unsigned j = 0; j < 8; ++j) write(rp.colorAttachments[j], false);
                write(rp.depthAttachment, true);
                if (rp.stencilAttachment.texture != rp.depthAttachment.texture) write(rp.stencilAttachment, false);
                continue;
            }
            const auto& c = p.copies[i];
            auto src = root30(c.from);
            auto& source = history[src];
            source.read = true;
            if (op == Op24::Scan) continue; // private slot, never a guest texture
            if (op == Op24::Mips) { source = {n+1, {}, false, true}; continue; }
            auto dst = root30(c.to);
            auto& prev = history[dst];
            if (!dst || dst == src || !single30(c.to)) {
                prev = {n+1, {}, false, true};
                continue;
            }
            // A read of dst is fine for equality, but forbids deleting the
            // earlier write. Any write to either endpoint defeats equality.
            if (blits30_ && prev.copy && source.stamp < prev.stamp) {
                auto [before,j] = p.ops[prev.stamp-1];
                const auto& b = p.copies[j];
                if (before == op && b.from == c.from && b.to == c.to && b.w == c.w && b.h == c.h &&
                    b.sy == c.sy && b.dy == c.dy && b.slice == c.slice && b.level == c.level && b.pitch == c.pitch) {
                    remove[i] = 1;
                    ++out.repeated;
                    continue;
                }
            }
            if (op == Op24::All || (!c.dy && !c.slice && !c.level && c.w == c.to.width && c.h == c.to.height))
                kill(dst, prev, n);
            prev = {n+1, {}, true, false};
        }
        if (out.dead || out.repeated) std::erase_if(p.ops, [&](const auto& item) {
            return item.first != Op24::Pass && item.first != Op24::Draw && remove[item.second];
        });
    }
    const bool lights33_=Sprites4::enabled("NFS_REPLAY60_T10_LIGHTS");
    unsigned orphan33_=0;
    unsigned lightFrames33_=0,lightCars33_=0,lightLayers33_=0,lightVolume33_=0,lightStatic33_=0,lightProps33_=0;
    // Only an unambiguous emitter within a matched body's oriented bounds.
    // Do not require the same RGB or an active light at A for a new flash.
    bool vehicleLight33(Sprites4::V p,Sprites4::V& mid)const{
        const Vehicles27::Anchor* hit=nullptr;
        for(const auto& q:vehicles27_.anchors){
            if(q.wheel)continue;
            Center delta{p.x-q.from[0],p.y-q.from[1],p.z-q.from[2]};
            if(!(Vehicles27::sq(delta)<13.f &&
                 std::abs(Vehicles27::dot(q.axes[0],delta))<1.45f &&
                 std::abs(Vehicles27::dot(q.axes[1],delta))<2.15f &&
                 std::abs(Vehicles27::dot(q.axes[2],delta))<3.1f))continue;
            if(hit)return false;
            hit=&q;
        }
        if(!hit)return false;
        auto step=Vehicles27::sub(hit->to,hit->from);
        mid=p+Sprites4::V{step[0],step[1],step[2]};
        return true;
    }
    void planLights33(){
        using V=Sprites4::V;
        using Batch=Sprites4::Batch;
        auto& s=sprites4_;
        auto& b=s.frames[epoch30_&1];
        auto& a=s.frames[(epoch30_^1)&1];
        Sprites4::Camera ca,cb;
        if(!blend_frame_ || b.tick!=epoch30_ || a.tick+1!=b.tick ||
           !ca.load(cam_prev_.data()) || !cb.load(cam_cur_.data()))return;
        Batch* probe=nullptr;
        for(auto& q:b.draws)if(q.kind==Sprites4::Probe){
            if(probe)return;
            probe=&q;
        }
        if(!probe)return;
        auto center=[](const uint8_t* v){
            return (Sprites4::xyz(v)+Sprites4::xyz(v+28)+Sprites4::xyz(v+56)+Sprites4::xyz(v+84))*.25f;
        };
        auto world=[](const auto& cam,const Batch& d,V p){
            return cam.world({p.x*d.sx,p.y*d.sy,p.z});
        };
        std::vector<V> old;
        for(const auto& q:a.draws)if(q.kind==Sprites4::Glow)
            for(unsigned k=0;k+3<q.count && old.size()<1024;k+=4)
                old.push_back(world(ca,q,center(a.bytes.data()+q.offset+28*k)));
        struct Pair { V from,to; };
        std::vector<Pair> matched;
        auto shift=[&](Batch& q,unsigned k,V delta){
            const auto* src=b.bytes.data()+q.offset+28*k;
            auto* dst=s.edit(b,q)+28*k;
            for(unsigned i=0;i<112;i+=28)Sprites4::put(dst+i,Sprites4::xyz(src+i)+delta);
        };
        for(auto& q:b.draws)if(q.kind==Sprites4::Glow && q.sx==probe->sx && q.sy==probe->sy){
            for(unsigned k=0;k+3<q.count && matched.size()<1024;k+=4){
                const auto* v=b.bytes.data()+q.offset+28*k;
                const unsigned u=Sprites4::word(v+24),t=Sprites4::word(v+26);
                if(u%128!=64 || t%128!=64 || u>=4096 || t>=4096)continue;
                const unsigned slot=t/128*32+u/128;
                if(slot>=probe->count)continue;
                V p=center(v);
                if(!(p.z>1.f && p.z<500.f))continue;
                const V saved=Sprites4::xyz(b.bytes.data()+probe->offset+16*slot);
                if(!((p*(1.f-.5f/std::sqrt(p.len2()))-saved).len2()<.0004f))continue;
                V now=world(cb,q,p),mid{};
                const bool car=vehicleLight33(now,mid);
                bool prop=false;
                if(!car){
                    const auto nearOld=[&](V pos,float limit){
                        return std::any_of(old.begin(),old.end(),[&](V x){return (x-pos).len2()<limit;});
                    };
                    if(nearOld(now,.0004f))mid=now;
                    else if(props29_.falling && props29_.last==recs_[rec_cur_].frame){
                        // Require a real A light at the rigidly back-projected point.
                        for(const auto& body:props29_.links33){
                            const auto& y=body.second;
                            Center d{now.x-y[3][0],now.y-y[3][1],now.z-y[3][2]};
                            if(!(Props29::dot(d,d)<144.f))continue;
                            auto map=[&](const auto& pose){
                                Center pt=pose[3];
                                for(int j=0;j<3;++j){
                                    float c=Props29::dot(d,y[j]);
                                    for(int m=0;m<3;++m)pt[m]+=c*pose[j][m];
                                }
                                return V{pt[0],pt[1],pt[2]};
                            };
                            if(!nearOld(map(body.first),.01f))continue;
                            V candidate=map(Props29::rigidHalf(body.first,y));
                            if(prop && (candidate-mid).len2()>.0004f){prop=false;break;}
                            prop=true;mid=candidate;
                        }
                        if(!prop)continue;
                    }else continue;
                }
                V clip=(ca.project(mid)+cb.project(mid))*.5f;
                V g{clip.x/q.sx,clip.y/q.sy,clip.z};
                if(!(g.z>1.f && (g-p).len2()<900.f))continue;
                Sprites4::put(s.edit(b,*probe)+slot*16,g*(1.f-.5f/std::sqrt(g.len2())));
                shift(q,k,g-p);
                matched.push_back({p,g});
                if(car)++lightCars33_;else if(prop)++lightProps33_;else ++lightStatic33_;
            }
        }
        for(auto& q:b.draws)if(q.kind==Sprites4::Layer && q.sx==probe->sx && q.sy==probe->sy){
            for(unsigned k=0;k+3<q.count;k+=4){
                V p=center(b.bytes.data()+q.offset+28*k);
                auto it=std::find_if(matched.begin(),matched.end(),[&](const Pair& m){
                    return (m.from-p).len2()<.000025f;
                });
                if(it!=matched.end()){
                    shift(q,k,it->to-it->from);++lightLayers33_;
                }else if(p.z>1.f && p.z<120.f){
                    // A flash may only own a halo, without a probe sprite.
                    // Restrict to flat emitter quads inside a single matched car.
                    const auto* src=b.bytes.data()+q.offset+28*k;
                    bool flat=true;
                    for(unsigned i=0;i<112;i+=28)
                        if(!(std::abs(Sprites4::xyz(src+i).z-p.z)<.01f))flat=false;
                    V mid{};
                    if(!flat || !vehicleLight33(world(cb,q,p),mid))continue;
                    V clip=(ca.project(mid)+cb.project(mid))*.5f;
                    V g{clip.x/q.sx,clip.y/q.sy,clip.z};
                    if(!(g.z>1.f && (g-p).len2()<100.f))continue;
                    shift(q,k,g-p);++orphan33_;
                }
            }
        }
    }
    // Both the colour and depth strip must consume the same edited bytes.
    // A strip can grow or rotate in the VB ring. Never pair by vertex ordinal across ticks.
    void planStrips33(Tape24& p){
        if(stripTick33_!=epoch30_ || !blend_frame_)return;
        for(auto& a:strips33data_){
            if(a.draw>=p.draws.size() || !p.draws[a.draw].strip33 ||
               !colorStrip33(p.draws[a.draw].shader[0],p.draws[a.draw].shader[1]))continue;
            for(const auto& b:strips33data_){
                if(b.draw>=p.draws.size() || !p.draws[b.draw].strip33 ||
                   !depthStrip33(p.draws[b.draw].shader[0],p.draws[b.draw].shader[1]) ||
                   a.base!=b.base || a.bytes!=b.bytes)continue;
                ++stripPairs33_;
                unsigned tips=0;
                for(size_t at=0;at<a.bytes.size();at+=28){
                    auto* v=a.bytes.data()+at;
                    if(Sprites4::word(v+12) || Sprites4::word(v+14))continue; // age zero only
                    auto pt=Sprites4::xyz(v);
                    const Vehicles27::Anchor* hit=nullptr;
                    for(const auto& q:vehicles27_.anchors){
                        if(!q.wheel)continue;
                        float x=pt.x-q.from[0],z=pt.z-q.from[2],drop=q.from[1]-pt.y;
                        if(!(drop>.08f && drop<.95f && x*x+z*z<.04f))continue;
                        if(hit){hit=nullptr;break;}
                        hit=&q;
                    }
                    if(!hit)continue;
                    auto step=Vehicles27::sub(hit->to,hit->from);
                    if(!(Vehicles27::sq(step)>.000001f && Vehicles27::sq(step)<4.f))continue;
                    Sprites4::put(v,pt+Sprites4::V{step[0],step[1],step[2]});
                    ++tips;
                }
                if(tips){
                    stripTips33_+=tips;
                    for(unsigned i:{a.draw,b.draw}){
                        p.draws[i].spriteOffset4=unsigned(sprites4_.output.size());
                        p.draws[i].spriteSize4=unsigned(a.bytes.size());
                    }
                    sprites4_.output.insert(sprites4_.output.end(),a.bytes.begin(),a.bytes.end());
                }
                break;
            }
        }
    }
    void planSprites4(Tape24& p) {
        sprites4_.prepare(epoch30_,cam_prev_.data(),cam_cur_.data());
        if(lights33_)planLights33();
        if(strips33_)planStrips33(p);
        const auto& bytes=sprites4_.output;
        if (bytes.empty()) return;
        // An immutable, tape-owned buffer separate from the guest snapshot.
        // No aliasing between draws, even for overlapping guest descriptors.
        auto scratch=[device_ newBufferWithBytes:bytes.data() length:bytes.size() options:MTLResourceStorageModeShared];
        if (!scratch || !scratch.gpuAddress) return;
        p.sprites4=scratch;
        for (const auto& q : sprites4_.frames[epoch30_&1].draws) {
            if (q.output==~0u || q.draw>=p.draws.size()) continue;
            auto& d=p.draws[q.draw];
            d.spriteOffset4=q.output;
            d.spriteSize4=q.count*q.stride;
        }
    }

    void prepare24(bool admitted) {
        stage23_ = 2;
        send24_ = false;
        if (!admitted) return;
        if (totals24_->disabled.load() || totals24_->busy.load()) {
            ++report24_.pressure;
            gate23_.stop();
            return;
        }
        if (!tape24_ || streamDirty24_ || tape24_->failed || tape24_->scans != 1 || tape24_->draws.empty() ||
            !new_tv_scan_ || !scan_[0] || recs_[rec_cur_].overflow || recs_[rec_cur_^1].overflow) {
            ++report24_.invalid;
            ++report24_.invState;
            if (!tape24_) ++report24_.invNoTape;
            else if (streamDirty24_) ++report24_.invStream;
            else if (tape24_->failed) {
                ++report24_.invFailed;
                if (tape24_->failReason == 1) ++report24_.invFailTiming;
                else if (tape24_->failReason == 2) ++report24_.invFailOmit;
                else if (tape24_->failReason == 3) ++report24_.invFailChunk;
                else if (tape24_->failReason == 4) ++report24_.invFailCap;
            } else if (tape24_->scans != 1) ++report24_.invScans;
            else if (tape24_->draws.empty()) ++report24_.invEmpty;
            else if (!new_tv_scan_ || !scan_[0]) ++report24_.invNoScan;
            else ++report24_.invOverflow;
            return;
        }
        auto& p = *tape24_;
        bool inPass = false;
        for (auto* pass : p.passes) if (!pass) { ++report24_.invalid; ++report24_.invNullPass; return; }
        for (const auto& cp : p.copies) if (!cp.from) { ++report24_.invalid; ++report24_.invNullCopy; return; }
        for (auto [op,i] : p.ops) {
            if (op == Op24::Draw) {
                if (!inPass) { ++report24_.invalid; ++report24_.invOutOfPass; return; }
            } else inPass = op == Op24::Pass;
        }
        const double wall = now_seconds(), cpu = thread_cpu_seconds();
        const bool valid = layout24(p);
        report24_.layout += (now_seconds()-wall)*1000;
        if (!valid) { ++report24_.invalid; ++report24_.invLayout; return; }
        start_blend_replay();
        const double apply = thread_cpu_seconds();
        const bool selected = select24(p);
        if (selected && (sprites4_.lights || sprites4_.dust || strips33_) && cam_state_) planSprites4(p);
        if (selected && (mips30_ || filters30_ || mask30_)) reuse30(p);
        if (selected && (stores30_ || transient30_ || blits30_)) optimize30(p);
        report23_.apply += (thread_cpu_seconds()-apply)*1000;
        planned23_ = (thread_cpu_seconds()-cpu)*1000;
        report23_.select += planned23_;
        ++report23_.attempts;
        if (!selected) { ++report24_.invalid; ++report24_.invSelect; return; }
        const double spent = std::max(planned23_, (now_seconds()-wall)*1000);
        if (budget23_ && gate23_.overAfterSelection(real23_ + spent + priorPresent23_,
                gate23_.predictedGpu + std::max(0., double(bytes24_) / 1.e7 - snapshot24_))) {
            ++report23_.veto;
            gate23_.stop();
            return;
        }
        send24_ = true;
    }
    // Called after the slot's B has been submitted. Only this thread ever
    // changes slots or accesses guest mappings. The final real fence includes
    // the private snapshot, never the optional command buffer.
    bool submit24(PresentSlot& slot, id<MTLTexture> realOutput, bool scaled) {
        const double start = now_seconds();
        auto p = std::move(tape24_);
        if (!p) return false;
        if (!slot.scan24 || slot.scan24.width != scan_[0].width || slot.scan24.height != scan_[0].height ||
            slot.scan24.pixelFormat != scan_[0].pixelFormat || slot.scan24.usage != scan_[0].usage) {
            MTLTextureDescriptor* desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:scan_[0].pixelFormat
                width:scan_[0].width height:scan_[0].height mipmapped:NO];
            desc.usage = scan_[0].usage;
            desc.storageMode = MTLStorageModePrivate;
            slot.scan24 = [device_ newTextureWithDescriptor:desc];
            slot.view24 = nil;
            slot.extra = nil;
        }
        if (!slot.scan24) return false;
        p->scan = slot.scan24;
        id<MTLTexture> input = display_values(slot.scan24, slot.view24);
        if (input.pixelFormat != realOutput.pixelFormat) {
            ++totals24_->rejected;
            return false;
        }
        if (!scaled) {
            slot.extra = input; // real used the sampler too
        } else {
            // Match the CP's actual output (including cap, aspect, rounding and usage).
            // One private destination per slot, written directly by the worker.
            ++report24_.requestedFX;
#if __has_include(<MetalFX/MetalFX.h>)
            if (!slot.extra || slot.extra.width != realOutput.width || slot.extra.height != realOutput.height ||
                slot.extra.pixelFormat != realOutput.pixelFormat || slot.extra.usage != realOutput.usage)
                slot.extra = make_private_tex(device_, realOutput.pixelFormat, uint32_t(realOutput.width),
                                              uint32_t(realOutput.height), realOutput.usage);
            if (!slot.extra) { ++totals24_->rejected; return false; }
#else
            return false;
#endif
        }
        if (bytes24_ && (!slot.heap24 || slot.heap24.length < bytes24_)) {
            const NSUInteger len = (bytes24_ + 0xfffff) & ~NSUInteger(0xfffff);
            slot.heap24 = [device_ newBufferWithLength:len options:MTLResourceStorageModePrivate];
        }
        if (p->staging && (!slot.scratch24 || slot.scratch24.length < p->staging))
            slot.scratch24 = [device_ newBufferWithLength:p->staging options:MTLResourceStorageModePrivate];
        if ((bytes24_ && !slot.heap24) || (p->staging && !slot.scratch24)) return false;
        p->heap = slot.heap24;
        p->scratch = slot.scratch24;
        if (bytes24_) {
            if (!p->heap.gpuAddress || (p->heap.gpuAddress & 3)) return false;
            stage23_ = 3;
            // Guest mappings are untracked. Order any earlier GPU stream-out
            // producer explicitly, even when it belonged to an earlier flush.
            if (streamVersion24_) [cmd() encodeWaitForEvent:streamEvent24_ value:streamVersion24_];
            if (!gather30_ || !gather30(p->heap)) {
                if (gather30_) ++fallbacks30_;
                auto blit = blit_encoder("async guest snapshot");
                if (!blit) { stage23_ = 2; return false; }
                for (const auto& s : spans24_) {
                    id<MTLBuffer> from = guest_[s.region].buffer;
                    [blit copyFromBuffer:from sourceOffset:s.lo-from.gpuAddress toBuffer:p->heap
                       destinationOffset:s.at size:s.hi-s.lo];
                }
            }
            flush();
            stage23_ = 2;
        }
        worker24_.start();
        id<MTLCommandBuffer> cb = [queue_ commandBuffer];
        if (!cb) return false;
        auto result = std::make_shared<Result24>();
        auto totals = totals24_;
        auto sample = gpu23_;
        auto ub = union_;
        totals->busy.store(true);
        // Optional isolated GPU timing. Reserve both positions before handing off.
        id<MTLCommandBuffer> probe = scaled && timeSpatial28_ ? [queue_ commandBuffer] : nil;
        const bool split = probe != nil;
        sample->pending += split ? 2 : 1;
        sample->replay = true;
        auto complete = ^(id<MTLCommandBuffer> done, bool last) {
            // Holding the packet pins index allocation leases through GPU use.
            (void)p->leases.size();
            const double s = done.GPUEndTime - done.GPUStartTime;
            const bool ok = done.status == MTLCommandBufferStatusCompleted;
            if (ok && s > 0 && s < 1) {
                totals->gpu += uint64_t(s*1e9);
                std::lock_guard lock(ub->m);
                if (last && result->scaled.load()) {
                    ++totals->scaled;
                    if (split) { ++totals->timed; totals->seconds += s; }
                }
                const double a = std::max(done.GPUStartTime, ub->last_end);
                if (done.GPUEndTime > a) ub->total += done.GPUEndTime-a;
                ub->last_end = std::max(ub->last_end,done.GPUEndTime);
            } else {
                ++totals->errors;
                if (!ok) totals->disabled.store(true);
            }
            sample->finish(1,s,ok);
            if (last) {
                ++totals->completed;
                totals->busy.store(false);
            }
        };
        [cb addCompletedHandler:^(id<MTLCommandBuffer> done) { complete(done, !split); }];
        if (split) [probe addCompletedHandler:^(id<MTLCommandBuffer> done) { complete(done, true); }];
        slot.ticket24 = result;
        // enqueue reserves this position even if another thread commits
        // the next tick first. The CP's submitted_/completed_ stay unchanged.
        submitted30_.add(p->changes30);
#if !TARGET_OS_IOS
        [cb enqueue];
        if (split) [probe enqueue];
#endif
        worker24_.submit({std::move(p), result, totals, cb, probe, scaled ? input : nil, scaled ? slot.extra : nil});
        ++report24_.sent;
        ++replay60_count_;
        ++extra_presents_;
        report24_.bytes += bytes24_;
        report24_.spans += spans24_.size();
        report24_.copy += (now_seconds()-start)*1000;
        return true;
    }
    void log24(double elapsed) {
        if (gather30_) {
            std::fprintf(stderr, "nfs: t30 snapshot dispatch %llu fallback %llu ranges %llu MB %.2f\n",
                (unsigned long long)gathers30_, (unsigned long long)fallbacks30_,
                (unsigned long long)ranges30_, double(bytes30_)/1e6);
            gathers30_ = fallbacks30_ = ranges30_ = bytes30_ = 0;
        }
        if (mips30_ || filters30_ || mask30_) {
            std::fprintf(stderr, "nfs: t30 submitted G mips %d skipped %llu filters %d skipped %llu "
                "mask %d skipped %llu reflections %d\n", mips30_, (unsigned long long)submitted30_.mips,
                filters30_, (unsigned long long)submitted30_.filters, mask30_,
                (unsigned long long)submitted30_.mask, probes26_);
        }
        if (slices30_ || stores30_ || transient30_ || blits30_ || present30_ || times30_ ||
            mips30_ || filters30_ || mask30_) {
            const auto& x = submitted30_;
            std::fprintf(stderr, "nfs: t30 cube %d removed %llu/%llu guest-Mpix %.2f | submitted G "
                "stores %d dropped %llu memoryless %d replaced %llu blits %d repeat %llu dead %llu | "
                "present %d full %llu Gtimes %d\n", slices30_, (unsigned long long)slicesCut30_,
                (unsigned long long)slicesSeen30_, double(slicePixels30_)/1e6, stores30_,
                (unsigned long long)x.stores, transient30_, (unsigned long long)x.transient,
                blits30_, (unsigned long long)x.repeated, (unsigned long long)x.dead, present30_,
                (unsigned long long)covers30_.exchange(0), times30_);
            submitted30_ = {};
            slicesSeen30_ = slicesCut30_ = slicePixels30_ = 0;
        }
        if (stats23_) {
            encodeWait24_.report("replay-ticket");
            drawableWait24_.report("nextDrawable");
            if (pool24_) std::fprintf(stderr, "nfs: tape capacity reused %llu/%llu\n",
                (unsigned long long)poolHits24_, (unsigned long long)poolRequests24_);
            poolHits24_ = poolRequests24_ = 0;
        }
        const auto& r = report24_;
        const auto& s = report23_;
        const double n = std::max(1u, s.ticks), a = std::max(1u, s.attempts);
        const auto done = totals24_->completed.exchange(0);
        const double k = 1.e-6/std::max<uint64_t>(1,done);
        const double sent = std::max<uint64_t>(1,r.sent);
        const uint64_t gpuNs = totals24_->gpu.exchange(0);
        double old = gpu_busy_seconds_.load();
        while (!gpu_busy_seconds_.compare_exchange_weak(old,old+gpuNs*1.e-9)) {}
        std::fprintf(stderr,"nfs: t24 real %.2f/s queued %.2f/s completed %.2f/s skipped %u invalid %llu occupied %llu "
            "no-slot %llu CP-ms/tick %.2f capture %.3f layout/attempt %.3f snapshot-encode/job %.3f "
            "worker CPU %.2f wall %.2f GPU %.2f snapshot-GPU %.2f ms %.2f MB %.0f spans errors %llu\n",
            s.ticks/elapsed, r.sent/elapsed, done/elapsed, s.skipped, (unsigned long long)r.invalid,
            (unsigned long long)r.pressure, (unsigned long long)r.late,
            (s.real+s.select+s.present)/n, r.capture/n, r.layout/a, r.copy/sent,
            totals24_->cpu.exchange(0)*k, totals24_->wall.exchange(0)*k, gpuNs*k,
            s.snapshot/std::max(1u,s.pairs), r.bytes/sent/1.e6, r.spans/sent,
            (unsigned long long)totals24_->errors.exchange(0));
        if (r.invalid) {
            std::fprintf(stderr,
                "nfs: t24 invalid-reasons total=%llu state=%llu"
                "(noTape=%llu stream=%llu failed=%llu[time=%llu omit=%llu chunk=%llu cap=%llu] "
                "scans=%llu empty=%llu noScan=%llu overflow=%llu) "
                "nullPass=%llu nullCopy=%llu outOfPass=%llu layout=%llu select=%llu\n",
                (unsigned long long)r.invalid, (unsigned long long)r.invState,
                (unsigned long long)r.invNoTape, (unsigned long long)r.invStream,
                (unsigned long long)r.invFailed, (unsigned long long)r.invFailTiming,
                (unsigned long long)r.invFailOmit, (unsigned long long)r.invFailChunk,
                (unsigned long long)r.invFailCap, (unsigned long long)r.invScans,
                (unsigned long long)r.invEmpty, (unsigned long long)r.invNoScan,
                (unsigned long long)r.invOverflow, (unsigned long long)r.invNullPass,
                (unsigned long long)r.invNullCopy, (unsigned long long)r.invOutOfPass,
                (unsigned long long)r.invLayout, (unsigned long long)r.invSelect);
        }
        if (spatial_requested_) {
            std::lock_guard lock(union_->m);
            const auto samples = totals24_->timed;
            std::fprintf(stderr, "nfs: t28 spatial real-encoded %llu/%llu G-complete %llu/%llu rejected %llu "
                         "G-FX-GPU-ms %.3f samples %llu direct-real %llu\n",
                         (unsigned long long)r.realFX, (unsigned long long)r.realSlots,
                         (unsigned long long)totals24_->scaled.exchange(0), (unsigned long long)r.requestedFX,
                         (unsigned long long)totals24_->rejected.exchange(0),
                         samples ? totals24_->seconds * 1000 / samples : -1., (unsigned long long)samples,
                         (unsigned long long)r.directReal);
            totals24_->timed = 0;
            totals24_->seconds = 0;
        }
        report24_ = {};
    }
    std::array<PresentSlot, 3> slots_{};
    std::deque<int> ready_slots_;
    std::mutex present_mutex_;
    std::condition_variable present_cv_;
    std::thread present_thread_;
    bool present_stop_ = false;
    uint32_t present_slot_next_ = 0;
    std::atomic<uint64_t> present_dropped_{0};

    void show_on_drawable(id<MTLCommandBuffer> cb, id<CAMetalDrawable> drawable, id<MTLTexture> image) {
        const uint32_t w = static_cast<uint32_t>(drawable.texture.width), h = static_cast<uint32_t>(drawable.texture.height);
#if __has_include(<MetalFX/MetalFX.h>)
        if (gpu1080_blit_present_ && image && w && h && sharpness_ == 0 && fill_mode_ == 0 &&
            layer_.opaque && !drawable.texture.framebufferOnly &&
            image.width == w && image.height == h && image.pixelFormat == drawable.texture.pixelFormat &&
            blit_copy_2d(cb, image, drawable.texture, w, h)) {
            host::note_picture({0, 0, int(w), int(h)}, w, h);
            gpu1080_blit_present_hits_.fetch_add(1, std::memory_order_relaxed);
            return;
        }
#endif
        if (gpu1080_blit_present_ && image) {
            gpu1080_blit_present_fallbacks_.fetch_add(1, std::memory_order_relaxed);
        }
        MTLRenderPassDescriptor* rp = [MTLRenderPassDescriptor renderPassDescriptor];
        rp.colorAttachments[0].texture = drawable.texture;
        const MTLViewport vp30 = image ? picture_viewport(w, h, image) : MTLViewport{};
        // present_vs covers the viewport. Keep the clear for bars and blank frames.
        const bool cover30 = (present30_ || hd60_tiles_) && image && w && h && vp30.originX <= 0 && vp30.originY <= 0 &&
                             vp30.originX + vp30.width >= w && vp30.originY + vp30.height >= h;
        rp.colorAttachments[0].loadAction = cover30 ? MTLLoadActionDontCare : MTLLoadActionClear;
        if (cover30) {
            ++covers30_;
            if (hd60_tiles_) hd60_present_dontcare_.fetch_add(1, std::memory_order_relaxed);
        }
        rp.colorAttachments[0].storeAction = MTLStoreActionStore;
        rp.colorAttachments[0].clearColor = MTLClearColorMake(0, 0, 0, 1);
        id<MTLRenderCommandEncoder> e = [cb renderCommandEncoderWithDescriptor:rp];
        if (image) {
            [e setViewport:vp30];
            [e setRenderPipelineState:present_pipeline_];
            [e setFragmentTexture:image atIndex:0];
            [e setFragmentSamplerState:present_sampler_ atIndex:0];
            [e setFragmentBytes:&sharpness_ length:sizeof(sharpness_) atIndex:0];
            [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
        }
        [e endEncoding];
    }

    // Require an exact full-viewport output. Leave letterbox/crop, smaller
    // output caps and the existing sharpen pass on the ordinary CP path.
    static bool panel_full(uint32_t sw, uint32_t sh, uint32_t w, uint32_t h,
                           bool stretch, uint32_t cap) {
        return sw && sh && w > sw && h > sh && !(w & 1u) && !(h & 1u) &&
               (!cap || cap >= h) && (stretch || uint64_t(w) * sh == uint64_t(h) * sw);
    }

#if __has_include(<MetalFX/MetalFX.h>)
    // Presenter only. These scalers never share mutable state with the CP.
    Spatial28 panel_fx_, panel_fallback_;
    id<MTLTexture> panel_temp_ = nil;

    bool panel_encode(id<MTLCommandBuffer> cb, id<CAMetalDrawable> d, const PresentSlot& slot) {
        if (@available(iOS 17.0, macOS 13.0, *)) {
            id<MTLTexture> src = slot.real, dst = d.texture;
            const uint32_t w = slot.panel_w, h = slot.panel_h;
            if (dst && dst.width == w && dst.height == h && !dst.framebufferOnly &&
                dst.storageMode == MTLStorageModePrivate && layer_.opaque) {
                panel_fx_.prepare(device_, src, w, h, dst.pixelFormat);
                // encode also checks the scaler's required output texture usage.
                if (panel_fx_.encode(cb, src, dst)) {
                    host::note_picture({0, 0, int(w), int(h)}, w, h);
                    return true;
                }
            }
            // Resize or unsupported drawable usage/format. Still run spatial
            // into a private texture, then present with the normal sampler (or 1:1 blit).
            const MTLPixelFormat fallbackFmt = (gpu1080_blit_present_ && dst && !dst.framebufferOnly &&
                                                sharpness_ == 0 && fill_mode_ == 0 && layer_.opaque &&
                                                dst.width == w && dst.height == h)
                                                   ? dst.pixelFormat : src.pixelFormat;
            if (panel_fallback_.prepare(device_, src, w, h, fallbackFmt)) panel_temp_ = nil;
            if (panel_fallback_.scaler) {
                if (!panel_temp_) panel_temp_ = make_private_tex(device_, fallbackFmt, w, h,
                    panel_fallback_.scaler.outputTextureUsage | MTLTextureUsageShaderRead);
                if (panel_temp_ && panel_fallback_.encode(cb, src, panel_temp_)) {
                    show_on_drawable(cb, d, panel_temp_);
                    return false;
                }
            }
        }
        ++panel_sampler_;
        show_on_drawable(cb, d, slot.real);
        return false;
    }
#endif
    uint64_t panel_probe_ = 0;
    uint64_t panel_shown_ = 0, panel_hits_ = 0, panel_deferred_ = 0, panel_sampler_ = 0;

    // Self-healing watchdog (caller holds present_mutex_): if a committed present CB already
    // finished (or the GPU is idle >250 ms after commit), reclaim the slot so pacing can never stall.
    // Never touches a slot still queued in ready_slots_ or legitimately blocked in nextDrawable().
    bool reclaim_stale_slots_locked() {
        const double now = now_seconds();
        const uint64_t done_submit = completed_.load();
        bool reclaimed = false;
        for (int k = 0; k < 3; ++k) {
            PresentSlot& s = slots_[k];
            if (!s.busy || !s.cb_committed) continue;
            if (std::find(ready_slots_.begin(), ready_slots_.end(), k) != ready_slots_.end()) continue;
            const bool cb_done = s.pres_cb != nil &&
                (s.pres_cb.status == MTLCommandBufferStatusCompleted || s.pres_cb.status == MTLCommandBufferStatusError);
            const bool idle_stuck = s.render_submit != 0 && done_submit >= s.render_submit && (now - s.busy_since) > 0.25;
            if (!cb_done && !idle_stuck) continue;
            const double age_ms = (now - s.busy_since) * 1000.0;
            ++s.gen;
            s.busy = false;
            s.cb_committed = false;
            s.pres_cb = nil;
            ++pres_pace_reclaimed_;
            reclaimed = true;
            static double last_warn = 0.0;
            if (now - last_warn >= 5.0) {
                last_warn = now;
                std::fprintf(stderr, "nfs: pres_pacing: reclaimed stale slot %d (cb_done=%d idle_stuck=%d age=%.0f ms)\n",
                             k, int(cb_done), int(idle_stuck), age_ms);
            }
        }
        return reclaimed;
    }

    void present_loop() {
        CpuScope cpuScope("nfs present");
        cafe_set_thread_qos("nfs present", CafeThreadQos::kUserInteractive);
        // Capture ONLY `this`: every per-frame value (`slot_idx`, `slot_gen`, `counts`) MUST be passed
        // by value so Objective-C blocks inside `show` never capture stack references from `for (;;)`
        // that get overwritten by the next loop iteration (which leaked `slots_[i].busy = true` forever).
        const auto show = [this](int slot_idx, uint64_t slot_gen, id<MTLTexture> image, bool generated, bool last,
                                 std::shared_ptr<Shown> counts) {
            PresentSlot& slot = slots_[slot_idx];
            const bool time_acq = stats23_ || n60_present_;
            const double acquireStart = time_acq ? now_seconds() : 0;
            id<CAMetalDrawable> d = nfs_gpu_drawable(layer_);
            if (time_acq) {
                const double acqDt = now_seconds() - acquireStart;
                if (stats23_) {
                    drawableWait24_.add(acqDt);
                    if (!d) ++drawableWait24_.missing;
                }
                if (n60_present_) {
                    if (acqDt > 0.0) pres_drawable_wait_ns_.fetch_add(static_cast<uint64_t>(acqDt * 1e9), std::memory_order_relaxed);
                    pres_drawable_calls_.fetch_add(1, std::memory_order_relaxed);
                }
            }
            // If nextDrawable blocked and another tick arrived, spend
            // this drawable on the real image and retire this slot.
            if ((budget23_ || async24_) && generated && d) {
                std::lock_guard lock(present_mutex_);
                if (!ready_slots_.empty()) {
                    image = slot.real;
                    generated = false;
                    last = true;
                    ++late23_;
                }
            }
            const bool use_ded_queue = pres_ded_queue_ && present_queue_ != nil && present_event_ != nil && slot.ready_event != 0;
            id<MTLCommandBuffer> cb = [use_ded_queue ? present_queue_ : queue_ commandBuffer];
            if (cb == nil) {
                if (last) {
                    std::lock_guard lock(present_mutex_);
                    if (slots_[slot_idx].gen == slot_gen) {
                        slots_[slot_idx].busy = false;
                        slots_[slot_idx].cb_committed = false;
                        slots_[slot_idx].pres_cb = nil;
                    }
                    present_cv_.notify_all();
                }
                return last;
            }
            if (use_ded_queue) {
                [cb encodeWaitForEvent:present_event_ value:slot.ready_event];
                pres_ded_queue_submitted_.fetch_add(1, std::memory_order_relaxed);
            }
            if (d) {
                bool direct_panel = false;
#if __has_include(<MetalFX/MetalFX.h>)
                if (slot.panel_w && !generated) {
                    ++panel_deferred_;
                    direct_panel = panel_encode(cb, d, slot);
                } else
#endif
                {
                    show_on_drawable(cb, d, image);
                }
                if (panel_times_ && n60_present_ && !replay60_ && !interp_requested_ && ++panel_probe_ % 90 == 1)
                    timeOutput30(cb, direct_panel ? "panel-direct-FX" :
                                     (slot.panel_w ? "panel-fallback" : "panel-present"));
                if (panel_enabled()) {
                    panel_hits_ += direct_panel;
                    if (slot.panel_w) {
                        [cb addCompletedHandler:^(id<MTLCommandBuffer> done) {
                            if (done.status == MTLCommandBufferStatusError)
                                std::fprintf(stderr, "nfs: n60_panel: GPU error %s\n",
                                             done.error.localizedDescription.UTF8String);
                        }];
                    }
                    if (++panel_shown_ % 300 == 1)
                        std::fprintf(stderr, "nfs: n60_panel: drawable=%ux%u input=%ux%u encoded=%llu "
                                     "deferred=%llu direct=%llu samplerFallback=%llu\n",
                                     unsigned(d.texture.width), unsigned(d.texture.height),
                                     unsigned(image.width), unsigned(image.height),
                                     (unsigned long long)panel_shown_, (unsigned long long)panel_deferred_,
                                     (unsigned long long)panel_hits_, (unsigned long long)panel_sampler_);
                }
                if (output30_ && ++shows30_[generated ? 1 : 0] % 90 == 1)
                    timeOutput30(cb, generated ? "G-present" : "B-present");
                if (counts) {
                    [d addPresentedHandler:^(id<MTLDrawable> x) {
                        if (x.presentedTime > 0) {
                            (generated ? counts->generated : counts->real).fetch_add(1);
                            counts->presented(x.presentedTime);
                        }
                    }];
                }
#if TARGET_OS_IOS
                if (ios_vsync_pace_) {
                    const double hz = host::window_refresh_rate();
                    const double minDur = ios_min_duration(hz);
                    [cb presentDrawable:d afterMinimumDuration:minDur];
                } else
#endif
                    [cb presentDrawable:d];
            }
            if (last) {
                {
                    std::lock_guard lock(present_mutex_);
                    if (slots_[slot_idx].gen == slot_gen) {
                        slots_[slot_idx].pres_cb = cb;
                        slots_[slot_idx].cb_committed = true;
                    }
                }
                [cb addCompletedHandler:^(id<MTLCommandBuffer> done) {
                    const double s = done.GPUEndTime - done.GPUStartTime;
                    if (s > 0.0 && s < 1.0) {
                        pres_gpu_ns_.fetch_add(static_cast<uint64_t>(s * 1e9), std::memory_order_relaxed);
                        pres_gpu_samples_.fetch_add(1, std::memory_order_relaxed);
                    }
                    std::lock_guard lock(present_mutex_);
                    if (slots_[slot_idx].gen == slot_gen) {
                        slots_[slot_idx].busy = false;
                        slots_[slot_idx].cb_committed = false;
                        slots_[slot_idx].pres_cb = nil;
                    }
                    present_cv_.notify_all();
                }];
            }
            nfs_gpu_commit(cb);
            return last;
        };
        for (;;) {
            int i;
            uint64_t gen;
            {
                std::unique_lock lock(present_mutex_);
                present_cv_.wait(lock, [&] { return present_stop_ || !ready_slots_.empty(); });
                if (present_stop_) return;
                i = ready_slots_.front();
                ready_slots_.pop_front();
                gen = slots_[i].gen;
            }
            PresentSlot& slot = slots_[i];
            auto counts = shown_;
            bool showExtra = slot.hasExtra;
            if (showExtra && slot.ticket24) {
                // Presenter only. Never hold the slot mutex waiting for encoding.
                const double waitStart = stats23_ ? now_seconds() : 0;
                slot.ticket24->encoded.wait(0);
                if (stats23_) encodeWait24_.add(now_seconds() - waitStart);
                showExtra = slot.ticket24->encoded.load() > 0;
            }
            if ((budget23_ || async24_) && showExtra) {
                std::lock_guard lock(present_mutex_);
                if (!ready_slots_.empty()) { showExtra = false; ++late23_; }
            }
            // This is a long-lived std::thread without a Cocoa event loop.
            // Drain temporaries before requesting another display drawable.
            bool retired = false;
            if (showExtra) {
                @autoreleasepool { retired = show(i, gen, slot.extra, true, false, counts); }
            }
            if (!retired) {
                @autoreleasepool { show(i, gen, slot.real, false, true, counts); }
            }
        }
    }

    // Copies `image` into the slot's own texture (the sources are reused next frame).
    id<MTLTexture> slot_copy(id<MTLTexture> image, __strong id<MTLTexture>& keep) {
        if (!image) return nil;
        if (!keep || keep.width != image.width || keep.height != image.height || keep.pixelFormat != image.pixelFormat) {
            MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:image.pixelFormat
                                                                                         width:image.width
                                                                                        height:image.height
                                                                                     mipmapped:NO];
            d.usage = MTLTextureUsageShaderRead;
            d.storageMode = MTLStorageModePrivate;
            keep = [device_ newTextureWithDescriptor:d];
        }
        if (!keep) return nil;
        auto blit = blit_encoder("present slot");
        if (!blit) return nil;
        [blit copyFromTexture:image toTexture:keep];
        return keep;
    }

    bool present_threaded(double dt, uint64_t after) {
        static const bool on = std::getenv("NFS_METAL_PRESENT_THREAD") != nullptr;
        const bool n60_only = n60_present_ && !(interp_requested_ || replay60_);
        if (!n60_only && ((!on && !budget23_ && !async24_) || !(interp_requested_ || replay60_))) return false; // (NFS_REPLAY60: its image as the extra one)
        if (!present_thread_.joinable()) present_thread_ = std::thread([this] { present_loop(); });
        // A free slot: with NFS_PRES_PACING=1, pace CP to GPU+presenter (never > max_inflight ahead,
        // never drop a rendered frame); otherwise keep existing non-blocking drop behavior.
        int i = -1;
        {
            std::unique_lock lock(present_mutex_);
            if (n60_only && pres_pacing_) {
                const auto busy_count = [&] {
                    int b = 0;
                    for (const auto& s : slots_) if (s.busy) ++b;
                    return b;
                };
                if (busy_count() > pres_max_inflight_) {
                    reclaim_stale_slots_locked();
                }
                if (busy_count() > pres_max_inflight_) {
                    const double wt0 = now_seconds();
                    const bool ok = present_cv_.wait_for(lock, std::chrono::milliseconds(50), [&] {
                        return present_stop_ || busy_count() <= pres_max_inflight_;
                    });
                    const double wdt = now_seconds() - wt0;
                    if (wdt > 0.0) pres_pace_wait_ns_ += static_cast<uint64_t>(wdt * 1e9);
                    ++pres_pace_waits_;
                    if (!ok) {
                        reclaim_stale_slots_locked();
                        if (busy_count() > pres_max_inflight_) ++pres_pace_timeouts_;
                    }
                }
            } else if (!budget23_ && !async24_ && !n60_only) present_cv_.wait_for(lock, std::chrono::milliseconds(40), [&] {
                for (auto& s : slots_) if (!s.busy) return true;
                return false;
            });
            for (int k = 0; k < 3 && i < 0; ++k) {
                const int c = (present_slot_next_ + k) % 3;
                if (!slots_[c].busy) i = c;
            }
            if (i < 0 && reclaim_stale_slots_locked()) {
                for (int k = 0; k < 3 && i < 0; ++k) {
                    const int c = (present_slot_next_ + k) % 3;
                    if (!slots_[c].busy) i = c;
                }
            }
            // Only discard slots still in the deque. A dequeued slot
            // belongs to the presenter until its last GPU read completes.
            if ((budget23_ || n60_only) && i < 0 && !ready_slots_.empty()) {
                i = ready_slots_.front();
                ready_slots_.pop_front();
                ++present_dropped_;
                if (n60_only) {
                    ++n60_present_dropped_;
                    ++n60_present_dropped_evict_;
                }
            }
            if (i >= 0) {
                slots_[i].busy = true;
                ++slots_[i].gen;
                slots_[i].busy_since = now_seconds();
                slots_[i].cb_committed = false;
                slots_[i].pres_cb = nil;
                slots_[i].render_submit = 0;
            }
        }
        if (i < 0) {
            ++present_dropped_;
            if (n60_only) {
                ++n60_present_dropped_;
                ++n60_present_dropped_busy_;
            }
            hd60_scan_target_ = nullptr;
            hd60_scan_tex_ = nil;
            flush();
            return true;
        }
        present_slot_next_ = (i + 1) % 3;
        uint32_t w = 0, h = 0;
        presentation_size(w, h);
        if (w && h && (layer_.drawableSize.width != w || layer_.drawableSize.height != h)) layer_.drawableSize = CGSizeMake(w, h);
        id<MTLTexture> extra = nil;
        if (replay60_) {
            if (replay_scan_valid_) extra = display_values(replay_scan_, replay_values_);
            replay_scan_valid_ = false;
        } else if (!n60_only) {
#if HAVE_METALFX_INTERP
            if (@available(macOS 26.0, *)) {
                if (scan_[0]) extra = interpolate<NfsCameraSnapshot>(display_values(scan_[0], tv_values_), after, dt);
            }
#endif
        }
        PresentSlot& slot = slots_[i];
        if (extra) slot.extra = slot_copy(upscale(extra, w, h), slot.extra);
        else if (!budget23_ && !async24_) slot.extra = nil;
        slot.hasExtra = extra != nil && slot.extra != nil;
        if (n60_only) slot.ticket24.reset();
        __strong id<MTLTexture>& real_keep = slot.real;
        id<MTLTexture> scan_src = scan_[0];
        if (n60_only && hd60_scan_tex_ != nil) {
            scan_src = hd60_scan_tex_;
            hd60_scan_target_ = nullptr;
            hd60_scan_tex_ = nil;
            ++hd60_scan_elided_;
        }
        id<MTLTexture> realInput = display_values(scan_src, tv_values_);
        const bool direct = (async24_ && directReal28_) || (n60_only && hd60_metalfx_);
        // Never queue a pointer to the game's next writable target. The
        // existing slot_copy below snapshots the small input before flush.
        const bool defer = n60_only && panel_active() && panel_direct() && realInput &&
            panel_full(uint32_t(realInput.width), uint32_t(realInput.height), w, h, stretch_, output_cap_);
        slot.panel_w = defer ? w : 0;
        slot.panel_h = defer ? h : 0;
        id<MTLTexture> realOutput = defer ? realInput : upscale(realInput, w, h, direct ? &real_keep : nullptr);
        const bool scaled = realOutput != realInput;
        if (hd60_metalfx_ && scaled) {
            ++hd60_fx_frames_;
            if (direct) ++hd60_fx_direct_;
        }
        if (direct && scaled) {
            if (async24_) ++report24_.directReal;
        } else slot.real = slot_copy(realOutput, real_keep);
        if (defer && !slot.real) {
            ++n60_present_dropped_;
            ++present_dropped_;
            flush();
            std::lock_guard lock(present_mutex_);
            slot.busy = false;
            slot.cb_committed = false;
            slot.pres_cb = nil;
            present_cv_.notify_all();
            return true;
        }
        if (extra) ++extra_presents_;
        ++real_presents_;
        if (pre_hud_scan_valid_) dump_frame(pre_hud_scan_, "prehud");
        dump_frame(slot.real, "real");
        if (slot.hasExtra) dump_frame(slot.extra, "gen");
        slot.ready_event = 0;
        if (pres_ded_queue_ && n60_only && present_event_ != nil) {
            end_encoders();
            const uint64_t ev = ++present_event_val_;
            [cmd() encodeSignalEvent:present_event_ value:ev];
            slot.ready_event = ev;
        }
        last_present_submit_ = flush();
        if (async24_) {
            slot.ticket24.reset();
            ++report24_.realSlots;
            if (!slot.real) {
                // Never publish a black real image or pair a stale copy with a fresh replay.
                ++present_dropped_;
                std::lock_guard lock(present_mutex_);
                slot.busy = false;
                slot.cb_committed = false;
                slot.pres_cb = nil;
                present_cv_.notify_all();
                return true;
            }
            if (scaled) ++report24_.realFX;
            if (send24_) slot.hasExtra = submit24(slot, realOutput, scaled);
        }
        if (n60_only) ++n60_present_queued_;
        {
            std::lock_guard lock(present_mutex_);
            slots_[i].render_submit = last_present_submit_;
            ready_slots_.push_back(i);
        }        present_cv_.notify_all();
        return true;
    }

    void present() {
        struct PresentTimer {
            uint64_t* dst;
            double t0;
            PresentTimer(bool on, uint64_t* out) : dst(on ? out : nullptr), t0(on ? now_seconds() : 0.0) {}
            ~PresentTimer() {
                if (dst) {
                    const double dt = now_seconds() - t0;
                    if (dt > 0) *dst += static_cast<uint64_t>(dt * 1e9);
                }
            }
        } n60_present_timer(n60_times_, &n60_present_ns_);
        const double now = now_seconds(), dt = now - last_swap_time_;
        last_swap_time_ = now;
        if (dt > 0.005 && dt < 0.2) measured_period_ = 0.9 * measured_period_ + 0.1 * dt;
        const uint64_t after = last_swap_event_;
        last_swap_event_ = events_;
        const bool fresh_scan = new_tv_scan_;
        new_tv_scan_ = false;
        uint32_t w = 0, h = 0;
        presentation_size(w, h);
        const bool resized = layer_.drawableSize.width != w || layer_.drawableSize.height != h;
#if HAVE_METALFX_INTERP
        if (resized || !fresh_scan) {
            interp_.seeded = false;
            interp_.reset = true;
        }
#endif
        if (!w || !h) return;
        if (resized) layer_.drawableSize = CGSizeMake(w, h);
        end_encoders();
        if ((budget23_ || async24_) && !fresh_scan) return;
        if (fresh_scan && present_threaded(dt, after)) return;
        materialize_hd60_scan(nullptr);
        double tp0 = now_seconds();
        id<CAMetalDrawable> first = nfs_gpu_drawable(layer_);
        double tp1 = now_seconds();
        present_wait_[0] += tp1 - tp0;
        if (!first) {
#if HAVE_METALFX_INTERP
            interp_.seeded = false;
            interp_.reset = true;
#endif
            return;
        }
        id<MTLTexture> extra = nil;
        const double hz = host::window_refresh_rate();
        if (replay60_ && replay_scan_valid_ && fresh_scan && scan_[0]) extra = display_values(replay_scan_, replay_values_);
        replay_scan_valid_ = false;
        if (interp_requested_ && fresh_scan && scan_[0]) {
#if HAVE_METALFX_INTERP
            if (@available(macOS 26.0, *)) {
                const double ti = now_seconds();
                extra = interpolate<NfsCameraSnapshot>(display_values(scan_[0], tv_values_), after, dt);
                present_wait_[1] += now_seconds() - ti;
            } else
#endif
            {
                static bool reported = false;
                if (!reported) std::fprintf(stderr, "ttt2: GPU: frame interpolation requires a macOS 26 SDK and runtime\n");
                reported = true;
            }
        }
        id<CAMetalDrawable> real = first;
        // TTT2_FPS can name a display mode. The two output slots divide one actual title frame.
        double period = frame_seconds_;
#if HAVE_METALFX_INTERP
        static const bool explicit_period = std::getenv("NFS_METAL_FRAME_MS") != nullptr;
        if (interp_.fx && !explicit_period) {
            constexpr double base = 1001.0 / 60000.0;
            period = measured_period_ < base * 1.3 ? base : measured_period_;
        }
#endif
        if (extra) {
            const double t2 = now_seconds();
            id<CAMetalDrawable> second = nfs_gpu_drawable(layer_);
            present_wait_[2] += now_seconds() - t2;
            if (second) {
                real = second;
                draw_drawable(first, extra);
                if (replay60_) dump_frame(extra, "replay"); // (NFS_METAL_DUMP: next to the real "frame" image)
                queue_drawable(first, period * 0.5, hz, true);
                flush(); // submit the intermediate before scheduling the real image on the same queue
                ++extra_presents_;
            }
        }
        draw_drawable(real, display_values(scan_[0], tv_values_));
        dump_frame();
        queue_drawable(real, real == first ? period : period * 0.5, hz, false);
        const double tf = now_seconds();
        last_present_submit_ = flush();
        present_wait_[3] += now_seconds() - tf;
        present_wait_[4] += now_seconds() - tp0;
        ++real_presents_;
    }

    // NFS_METAL_DUMP=<dir>: the scan buffer as a 1280-wide BMP every 600 frames (checks without a screen grab).
    void dump_frame(id<MTLTexture> image = nil, const char* tag = "frame") {
        static const char* dir = std::getenv("NFS_METAL_DUMP");
        id<MTLTexture> scan = image ? image : scan_[0];
        if (dir == nullptr || scan == nil) return;
        static const uint64_t every = [] {
            const char* e = std::getenv("NFS_METAL_DUMP_EVERY"); // frames between dumps (diagnosis)
            return e ? std::max<uint64_t>(1, std::strtoull(e, nullptr, 10)) : 0;
        }();
        static const std::pair<uint64_t, uint64_t> range = [] { // NFS_METAL_DUMP_RANGE=a-b: every frame from a to b
            const char* e = std::getenv("NFS_METAL_DUMP_RANGE");
            uint64_t lo = 0, hi = 0;
            if (e) std::sscanf(e, "%llu-%llu", reinterpret_cast<unsigned long long*>(&lo), reinterpret_cast<unsigned long long*>(&hi));
            return std::make_pair(lo, hi);
        }();
        if (range.second) {
            if (frame_number_ < range.first || frame_number_ > range.second) return;
        } else if (every) {
            if (frame_number_ % every) return;
        } else if (frame_number_ % 600 != 300 && !(image && frame_number_ % 600 == 301)) return; // (301: a real/generated/real triple)
        const uint32_t w = 1280, h = static_cast<uint32_t>(1280.0 * scan.height / scan.width);
        if (dump_pipeline_ == nil) {
            NSError* error = nil;
            id<MTLLibrary> lib = [device_ newLibraryWithSource:[NSString stringWithUTF8String:kPresentSource]
                                                       options:nil
                                                         error:&error];
            MTLRenderPipelineDescriptor* pd = [MTLRenderPipelineDescriptor new];
            pd.vertexFunction = [lib newFunctionWithName:@"present_vs"];
            pd.fragmentFunction = [lib newFunctionWithName:@"present_fs"];
            pd.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
            dump_pipeline_ = [device_ newRenderPipelineStateWithDescriptor:pd error:&error];
        }
        MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                     width:w
                                                                                    height:h
                                                                                 mipmapped:NO];
        d.usage = MTLTextureUsageRenderTarget;
        d.storageMode = MTLStorageModeShared;
        id<MTLTexture> out = [device_ newTextureWithDescriptor:d];
        MTLRenderPassDescriptor* rp = [MTLRenderPassDescriptor renderPassDescriptor];
        rp.colorAttachments[0].texture = out;
        rp.colorAttachments[0].loadAction = MTLLoadActionClear;
        rp.colorAttachments[0].storeAction = MTLStoreActionStore;
        id<MTLCommandBuffer> c = [queue_ commandBuffer];
        id<MTLRenderCommandEncoder> e = [c renderCommandEncoderWithDescriptor:rp];
        [e setRenderPipelineState:dump_pipeline_];
        [e setFragmentTexture:scan atIndex:0];
        [e setFragmentSamplerState:present_sampler_ atIndex:0];
        const float no_sharpening = 0.0f;
        [e setFragmentBytes:&no_sharpening length:sizeof(no_sharpening) atIndex:0];
        [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
        [e endEncoding];
        flush(); // (the frame's own work first: same queue, in order)
        if (!nfs_gpu_commit(c)) return;
        [c waitUntilCompleted];
        std::vector<uint8_t> px(size_t{w} * h * 4);
        [out getBytes:px.data() bytesPerRow:w * 4 fromRegion:MTLRegionMake2D(0, 0, w, h) mipmapLevel:0];
        char name[512];
        std::snprintf(name, sizeof(name), "%s/%s_%05llu.bmp", dir, tag, static_cast<unsigned long long>(frame_number_));
        FILE* f = std::fopen(name, "wb");
        if (f == nullptr) return;
        const uint32_t row = w * 3, size = 54 + row * h;
        uint8_t hdr[54] = {'B', 'M'};
        const auto put = [&](int at, uint32_t v) { std::memcpy(hdr + at, &v, 4); };
        put(2, size); put(10, 54); put(14, 40); put(18, w); put(22, h);
        hdr[26] = 1; hdr[28] = 24; put(34, row * h);
        std::fwrite(hdr, 1, 54, f);
        std::vector<uint8_t> line(row);
        for (uint32_t y = 0; y < h; ++y) {
            const uint8_t* src = px.data() + size_t{h - 1 - y} * w * 4;
            for (uint32_t x = 0; x < w; ++x) {
                line[x * 3] = src[x * 4 + 2];
                line[x * 3 + 1] = src[x * 4 + 1];
                line[x * 3 + 2] = src[x * 4];
            }
            std::fwrite(line.data(), 1, row, f);
        }
        std::fclose(f);
        if (const char* ta = std::getenv("NFS_METAL_DUMP_TARGET")) dump_depth_target(static_cast<uint32_t>(std::strtoul(ta, nullptr, 16)), dir);
        if (const char* tx = std::getenv("NFS_METAL_DUMP_TEXTURE")) {
            const uint32_t want = static_cast<uint32_t>(std::strtoul(tx, nullptr, 16));
            for (auto& [key, t] : textures_) {
                if (t->level_address[0] != want || t->texture == nil) continue;
                id<MTLTexture> img = t->direct != nil ? t->direct : t->texture;
                if (img.pixelFormat != MTLPixelFormatR16Unorm && img.pixelFormat != MTLPixelFormatR32Float) continue;
                const uint32_t w = static_cast<uint32_t>(img.width), h = static_cast<uint32_t>(img.height);
                const uint32_t bpp = img.pixelFormat == MTLPixelFormatR16Unorm ? 2 : 4;
                id<MTLBuffer> buf = [device_ newBufferWithLength:size_t{w} * h * bpp options:MTLResourceStorageModeShared];
                id<MTLCommandBuffer> c = [queue_ commandBuffer];
                id<MTLBlitCommandEncoder> b = [c blitCommandEncoder];
                [b copyFromTexture:img sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0) sourceSize:MTLSizeMake(w, h, 1)
                          toBuffer:buf destinationOffset:0 destinationBytesPerRow:w * bpp destinationBytesPerImage:size_t{w} * h * bpp];
                [b endEncoding];
                if (!nfs_gpu_commit(c)) return;
                [c waitUntilCompleted];
                for (uint32_t part = 0; part < 3; ++part) {
                    double sum = 0, lo = 1e9, hi = -1e9;
                    const uint32_t y0 = h * part / 3, y1 = h * (part + 1) / 3;
                    for (uint32_t y = y0; y < y1; ++y) {
                        for (uint32_t x = 0; x < w; ++x) {
                            const size_t i = size_t{y} * w + x;
                            const double v = bpp == 2 ? static_cast<const uint16_t*>(buf.contents)[i] / 65535.0 : static_cast<const float*>(buf.contents)[i];
                            sum += v; lo = std::min(lo, v); hi = std::max(hi, v);
                        }
                    }
                    std::fprintf(stderr, "ttt2: gpu: texture %08X %ux%u fmt %u part %u: min %.4f max %.4f mean %.4f (loaded %llu)%c", want, w, h,
                                 (unsigned)img.pixelFormat, part, lo, hi, sum / (double(w) * (y1 - y0)), (unsigned long long)t->loaded, 10);
                }
            }
        }
        std::fprintf(stderr, "ttt2: gpu: dumped %s (scan %ux%u fmt %u)%c", name, static_cast<uint32_t>(scan.width),
                     static_cast<uint32_t>(scan.height), static_cast<uint32_t>(scan.pixelFormat), 10);
    }
    id<MTLRenderPipelineState> dump_pipeline_ = nil;
    std::array<const Target*, 8> draw_colors_{}; // the attachments of the draw binding textures
    const Target* draw_depth_ = nullptr;

    void dump_depth_target(uint32_t address, const char* dir) {
        const auto it = targets_by_addr_.find(address);
        if (it == targets_by_addr_.end()) return;
        for (Target* t : it->second) {
            if (t->depth) dump_depth(t, dir);
        }
    }
    void dump_depth(Target* t, const char* dir) {
        const uint32_t address = t->address;
        const uint32_t w = static_cast<uint32_t>(t->texture.width), h = static_cast<uint32_t>(t->texture.height);
        const uint32_t bpp = t->texture.pixelFormat == MTLPixelFormatDepth16Unorm ? 2u : 4u;
        id<MTLBuffer> buf = [device_ newBufferWithLength:size_t{w} * h * bpp options:MTLResourceStorageModeShared];
        id<MTLCommandBuffer> c = [queue_ commandBuffer];
        id<MTLBlitCommandEncoder> b = [c blitCommandEncoder];
        id<MTLTexture> image = t->band_live ? shadow_atlas_ : t->texture;
        const NSUInteger y = t->band_live ? t->shadow_band * h : 0;
        [b copyFromTexture:image sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, y, 0)
                sourceSize:MTLSizeMake(w, h, 1) toBuffer:buf destinationOffset:0 destinationBytesPerRow:w * bpp
                destinationBytesPerImage:size_t{w} * h * bpp options:MTLBlitOptionDepthFromDepthStencil];
        [b endEncoding];
        if (!nfs_gpu_commit(c)) return;
        [c waitUntilCompleted];
        std::vector<float> v(size_t{w} * h);
        for (size_t i = 0; i < v.size(); ++i) {
            if (bpp == 2) v[i] = static_cast<const uint16_t*>(buf.contents)[i] / 65535.0f;
            else v[i] = static_cast<const float*>(buf.contents)[i];
        }
        float lo = 1e9f, hi = -1e9f;
        double sum = 0;
        size_t at_one = 0;
        for (float x : v) { lo = std::min(lo, x); hi = std::max(hi, x); sum += x; at_one += x >= 0.99999f; }
        std::fprintf(stderr, "ttt2: gpu: depth %08X %ux%u: min %.5f max %.5f mean %.5f, %.1f%% at 1; written %llu ovw %llu pending clear %d%c",
                     address, w, h, lo, hi, sum / v.size(), 100.0 * at_one / v.size(), (unsigned long long)t->written,
                     (unsigned long long)t->overwritten, t->pending_clear ? 1 : 0, 10);
        char name[512];
        std::snprintf(name, sizeof(name), "%s/depth_%08X_%ux%u_%05llu.bmp", dir, address, w, h, static_cast<unsigned long long>(frame_number_));
        FILE* f = std::fopen(name, "wb");
        if (f == nullptr) return;
        const uint32_t row = (w * 3 + 3) & ~3u;
        uint8_t hdr[54] = {'B', 'M'};
        const auto put = [&](int at, uint32_t x) { std::memcpy(hdr + at, &x, 4); };
        put(2, 54 + row * h); put(10, 54); put(14, 40); put(18, w); put(22, h);
        hdr[26] = 1; hdr[28] = 24; put(34, row * h);
        std::fwrite(hdr, 1, 54, f);
        std::vector<uint8_t> line(row);
        const float span = hi > lo ? hi - lo : 1;
        for (uint32_t y = 0; y < h; ++y) {
            for (uint32_t x = 0; x < w; ++x) {
                const uint8_t g = static_cast<uint8_t>(255.0f * (v[size_t{h - 1 - y} * w + x] - lo) / span);
                line[x * 3] = line[x * 3 + 1] = line[x * 3 + 2] = g;
            }
            std::fwrite(line.data(), 1, row, f);
        }
        std::fclose(f);
    }
    id<MTLBuffer> depth_staging_ = nil;
    id<MTLBuffer> stencil_staging_ = nil;

