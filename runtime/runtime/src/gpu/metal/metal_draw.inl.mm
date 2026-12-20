// ------------------------------------------------------------------- draws (gpu/vulkan/draw.cpp's draw())

void Renderer::draw(const Registers& regs, const Draw& d) {
    struct DrawTimer {
        uint64_t* dst;
        double t0;
        DrawTimer(bool on, uint64_t* out) : dst(on ? out : nullptr), t0(on ? now_seconds() : 0.0) {}
        ~DrawTimer() {
            if (dst) {
                const double dt = now_seconds() - t0;
                if (dt > 0) *dst += static_cast<uint64_t>(dt * 1e9);
            }
        }
    } n60_draw_timer(n60_times_, &n60_draw_ns_);
    ++draws_;
    if (!draws_on_) return;
    const auto r = [&](uint32_t address) { return regs[address]; };
    const uint32_t instances = std::max<uint32_t>(d.num_instances, 1);
    enum class Convert { kNone, kQuads, kQuadStrip, kLoop, kFan } convert = Convert::kNone;
    MTLPrimitiveType topology = MTLPrimitiveTypeTriangle;
    uint32_t topology_class = 2;
    switch (r(reg::VGT_PRIMITIVE_TYPE)) {
    case 0x01: topology = MTLPrimitiveTypePoint; topology_class = 0; break;
    case 0x02: topology = MTLPrimitiveTypeLine; topology_class = 1; break;
    case 0x03: topology = MTLPrimitiveTypeLineStrip; topology_class = 1; break;
    case 0x12: topology = MTLPrimitiveTypeLineStrip; topology_class = 1; convert = Convert::kLoop; break;
    case 0x04: topology = MTLPrimitiveTypeTriangle; break;
    case 0x05: case 0x15: topology = MTLPrimitiveTypeTriangle; convert = Convert::kFan; break;
    case 0x06: topology = MTLPrimitiveTypeTriangleStrip; break;
    case 0x13: topology = MTLPrimitiveTypeTriangle; convert = Convert::kQuads; break;
    case 0x14: topology = MTLPrimitiveTypeTriangle; convert = Convert::kQuadStrip; break;
    default:
        report_once("unsupported primitive type", r(reg::VGT_PRIMITIVE_TYPE));
        ++skipped_;
        return;
    }
    if (d.use_opaque) {
        report_once("unsupported stream-out draw", 0);
        ++skipped_;
        return;
    }
    if (d.count == 0) return;
    const bool indexed = d.source != Draw::kAuto || convert != Convert::kNone;
    const bool restart = indexed && (r(reg::VGT_MULTI_PRIM_IB_RESET_EN) & 1) && d.source != Draw::kAuto;

    // Render targets.
    std::array<Target*, 8> colors{};
    uint32_t color_count = 0;
    const uint32_t target_mask = r(reg::CB_TARGET_MASK);
    for (uint32_t t = 0; t < 8; ++t) {
        const uint32_t info = r(reg::CB_COLOR0_INFO + t * 4), base = r(reg::CB_COLOR0_BASE + t * 4);
        if (((target_mask >> (4 * t)) & 0xF) == 0 || ((info >> 2) & 0x3F) == 0 || base == 0) continue;
        const uint32_t size = r(reg::CB_COLOR0_SIZE + t * 4);
        const uint32_t slice = r(reg::CB_COLOR0_VIEW + t * 4) & 0x7FF;
        if (n60_fast_draw_) {
            auto& m = n60_ct_mru_[t];
            if (m.target != nullptr && m.epoch == target_epoch_ && m.base == base && m.size == size &&
                m.info == info && m.slice == slice) {
                m.target->base_reg = m.base_reg;
                colors[t] = m.target;
                ++n60_tgt_hits_;
            } else {
                ++n60_tgt_misses_;
                const uint32_t breg = vk::slice_base(base, size, info, slice);
                colors[t] = color_target(breg, size, info);
                m = {target_epoch_, base, size, info, slice, breg, colors[t]};
            }
        } else {
            colors[t] = color_target(vk::slice_base(base, size, info, slice), size, info);
        }
        if (colors[t]) color_count = t + 1;
    }
    const uint32_t depth_control = r(reg::DB_DEPTH_CONTROL);
    Target* depth = nullptr;
    if ((depth_control & 7) != 0 && (r(reg::DB_DEPTH_INFO) & 7) != 0 && r(reg::DB_DEPTH_BASE) != 0) {
        const uint32_t db = r(reg::DB_DEPTH_BASE), ds = r(reg::DB_DEPTH_SIZE), di = r(reg::DB_DEPTH_INFO);
        if (n60_fast_draw_) {
            if (n60_dt_mru_.target != nullptr && n60_dt_mru_.epoch == target_epoch_ && n60_dt_mru_.base == db &&
                n60_dt_mru_.size == ds && n60_dt_mru_.info == di) {
                depth = n60_dt_mru_.target;
                ++n60_tgt_hits_;
            } else {
                ++n60_tgt_misses_;
                depth = depth_target(db, ds, di);
                n60_dt_mru_ = {target_epoch_, db, ds, di, depth};
            }
        } else {
            depth = depth_target(db, ds, di);
        }
    }
    const bool rasterizer_discard = (r(reg::PA_CL_CLIP_CNTL) >> 22) & 1;
    const bool stream_out = r(reg::VGT_STRMOUT_EN) & 1;
    if (!stream_out && gpu1080_half_refl_) {
        if (const unsigned kind = gpu1080_skip_refl_pass(colors, color_count, depth)) {
            ++gpu1080_refl_draws_[kind];
            return;
        }
    }
    if (stream_out && trace_replay_frame()) {
        for (uint32_t i = 0; i < 4; ++i) {
            const uint32_t base = r(reg::VGT_STRMOUT_BUFFER_BASE_0 + i * 16) << 8;
            if (base) trace_op(replaying_ ? "stream-out-skipped" : "stream-out-request", 0, base, i);
        }
    }
    if (stream_out && replaying_) return; // (NFS_REPLAY60: stream-out writes guest memory; later draws read the real frame's)
    if (color_count == 0 && depth == nullptr && !stream_out) return;

    const bool only_cube = cube_interval_ >= 2 && color_count > 0 &&
        std::all_of(colors.begin(), colors.begin() + color_count, [](const Target* t) { return !t || t->cube_face; });
    if (!stream_out && color_count && hidden_drc(drc_target_) &&
        std::all_of(colors.begin(), colors.begin() + color_count, [&](const Target* t) { return !t || t == drc_target_; }) &&
        (!depth || (depth->pitch == drc_target_->pitch && depth->height == drc_target_->height))) {
        ++drc_skips_;
        return;
    }
    if (cube_interval_ >= 2 && !stream_out) {
        if (depth && color_count) {
            if (only_cube) depth->cube_depth = true;
            else depth->shared_depth = true;
        }
        if ((only_cube && std::all_of(colors.begin(), colors.begin() + color_count,
                                     [&](const Target* t) { return !t || reuse_cube(t); })) ||
            (!color_count && depth && depth->cube_depth && !depth->shared_depth && reuse_cube(depth))) {
            ++cube_skips_;
            return;
        }
    }

    // Shaders.
    ShaderEnvironment vs_env_local, ps_env_local;
    ShaderEnvironment* vs_env_ptr = &vs_env_local;
    ShaderEnvironment* ps_env_ptr = &ps_env_local;
    uint64_t vs_ek = 0, ps_ek = 0;
    if (bt_cp_opt_) {
        if (&regs != cached_env_regs_) {
            cached_env_regs_ = &regs;
            cached_vs_env_gen_ = 0;
            cached_ps_env_gen_ = 0;
            cached_vs_alu_gen_ = 0;
            cached_ps_alu_gen_ = 0;
        }
        if (regs.vs_env_gen == cached_vs_env_gen_ && cached_vs_env_gen_ != 0) {
            ++bt_env_hits_;
        } else {
            ++bt_env_misses_;
            build_environment(regs.value, Stage::kVertex, cached_vs_env_);
            cached_vs_env_key_ = environment_key(cached_vs_env_);
            cached_vs_env_gen_ = regs.vs_env_gen;
        }
        if (regs.ps_env_gen == cached_ps_env_gen_ && cached_ps_env_gen_ != 0) {
            ++bt_env_hits_;
        } else {
            ++bt_env_misses_;
            build_environment(regs.value, Stage::kPixel, cached_ps_env_);
            cached_ps_env_key_ = environment_key(cached_ps_env_);
            cached_ps_env_gen_ = regs.ps_env_gen;
        }
        vs_env_ptr = &cached_vs_env_;
        ps_env_ptr = &cached_ps_env_;
        vs_ek = cached_vs_env_key_;
        ps_ek = cached_ps_env_key_;
    } else {
        build_environment(regs.value, Stage::kVertex, vs_env_local);
        build_environment(regs.value, Stage::kPixel, ps_env_local);
    }
    const ShaderEnvironment& vs_env = *vs_env_ptr;
    const ShaderEnvironment& ps_env = *ps_env_ptr;
    const uint32_t vs_addr = r(reg::SQ_PGM_START_VS) << 8, vs_size = r(reg::SQ_PGM_START_VS + 4) << 3;
    const uint32_t fs_addr = r(reg::SQ_PGM_START_FS) << 8, fs_size = r(reg::SQ_PGM_START_FS + 4) << 3;
    const uint32_t ps_addr = r(reg::SQ_PGM_START_PS) << 8, ps_size = r(reg::SQ_PGM_START_PS + 4) << 3;
    Shader* vs = nullptr;
    Shader* ps = nullptr;
    if (draw_cache_) {
        if (!bt_cp_opt_) vs_ek = environment_key(vs_env);
        if (last_vs_.shader != nullptr && last_vs_.epoch == shader_epoch_ && last_vs_.addr == vs_addr &&
            last_vs_.size == vs_size && last_vs_.fetch_addr == fs_addr && last_vs_.fetch_size == fs_size &&
            last_vs_.env_key == vs_ek) {
            vs = last_vs_.shader;
            ++dc_shader_hits_;
        } else {
            ++dc_shader_misses_;
            vs = shader(Stage::kVertex, vs_addr, vs_size, fs_addr, fs_size, vs_env);
            last_vs_ = {shader_epoch_, vs_ek, vs_addr, vs_size, fs_addr, fs_size, vs};
        }
        if (!bt_cp_opt_) ps_ek = environment_key(ps_env);
        if (last_ps_.shader != nullptr && last_ps_.epoch == shader_epoch_ && last_ps_.addr == ps_addr &&
            last_ps_.size == ps_size && last_ps_.env_key == ps_ek) {
            ps = last_ps_.shader;
            ++dc_shader_hits_;
        } else {
            ++dc_shader_misses_;
            ps = shader(Stage::kPixel, ps_addr, ps_size, 0, 0, ps_env);
            last_ps_ = {shader_epoch_, ps_ek, ps_addr, ps_size, 0, 0, ps};
        }
    } else {
        vs = shader(Stage::kVertex, vs_addr, vs_size, fs_addr, fs_size, vs_env);
        ps = shader(Stage::kPixel, ps_addr, ps_size, 0, 0, ps_env);
    }
    if (vs == nullptr || ps == nullptr) {
        ++skipped_;
        return;
    }
    const bool band_draw = depth && depth->shadow_band >= 0 && color_count == 0 &&
                           !ps->reads_frag_coord && !rasterizer_discard && !stream_out;
    if (atlas_pass_ && !band_draw) end_pass("shadow band layout");
    static const bool trace_small = option("NFS_METAL_TRACE_SMALL_SHADER");
    if (trace_small && total_frames_ == 3000) {
        for (Target* a : colors) {
            if (a && a->format == 0x019 && a->pitch == 32 && a->height == 32)
                std::fprintf(stderr, "smallshader %08X VS %016llx PS %016llx count %u\n", a->address,
                             (unsigned long long)vs->glsl_hash, (unsigned long long)ps->glsl_hash, d.count);
                for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
                    if (!(ps->info.texture_mask & (1u << slot))) continue;
                    uint32_t words[7];
                    for (int i = 0; i < 7; ++i) words[i] = r(kResourceBase + ((resource::kPsTexture + slot) * resource::kWords + i) * 4);
                    const Resource rr = decode_resource(words);
                    std::fprintf(stderr, "   slot %u base %08X fmt %03X %ux%u dim %u%c", slot, rr.base, rr.format, rr.width, rr.height, rr.dim, 10);
                }
        }
    }

    if (static const char* tw = std::getenv("NFS_METAL_TRACE_WRITER"); tw != nullptr && depth != nullptr &&
        depth->address == static_cast<uint32_t>(std::strtoul(tw, nullptr, 16)) && depth->pitch == 1024) {
        static std::vector<uint64_t> seen;
        static uint64_t frame = 0, count = 0;
        if (frame != frame_number_) {
            if (count && frame % 300 == 0) std::fprintf(stderr, "writer f%llu: %llu draws into the shadow map%c", (unsigned long long)frame, (unsigned long long)count, 10);
            frame = frame_number_;
            count = 0;
        }
        ++count;
        const uint64_t k = vs->glsl_hash ^ (ps->glsl_hash * 31) ^ r(reg::SX_ALPHA_TEST_CONTROL);
        if (std::find(seen.begin(), seen.end(), k) == seen.end() && seen.size() < 40) {
            seen.push_back(k);
            std::fprintf(stderr, "writer f%llu vs %016llx ps %016llx colors %u alpha 0x%X ref %g tex 0x%X cull %u dc 0x%X prim 0x%X count %u%c",
                         (unsigned long long)frame_number_, (unsigned long long)vs->glsl_hash, (unsigned long long)ps->glsl_hash,
                         color_count, r(reg::SX_ALPHA_TEST_CONTROL), std::bit_cast<float>(r(reg::SX_ALPHA_REF)), ps->info.texture_mask,
                         r(reg::PA_SU_SC_MODE_CNTL) & 7, depth_control, r(reg::VGT_PRIMITIVE_TYPE), d.count, 10);
        }
    }
    // Textures, before the pass (they may upload or copy).
    // Trivially destructible (__unsafe_unretained) so 4,280 draws/frame do not run
    // ~460k ARC retain/release calls when NFS_BT_CP_OPT=1; when off, bt_arc_guard_
    // retains bound objects for the draw scope to match previous lifetime exactly.
    struct Bound {
        __unsafe_unretained id<MTLTexture> texture = nil;
        __unsafe_unretained id<MTLSamplerState> sampler = nil;
        bool scaled = false;
        const Target* alias = nullptr;
        __unsafe_unretained id<MTLTexture> root = nil;
    };
    struct ArcGuardScope {
        std::vector<id>* vec;
        ~ArcGuardScope() {
            if (vec != nullptr && !vec->empty()) vec->clear();
        }
    } bt_arc_scope{bt_cp_opt_ ? nullptr : &bt_arc_guard_};
    Solar34 solar34=Other34;
    bool zeroProbe34=false;
    if ((flare34_ || noStall34_ || times34_) && colors[0] && !rasterizer_discard &&
        !stream_out && vs->info.uses_registers) {
        const auto color=colors[0]->address;
        const auto rows=vs->info.register_count;
        const auto vert=vs->glsl_hash, frag=ps->glsl_hash;
        const auto* v=&regs.value[reg::SQ_ALU_CONSTANT0_256 >> 2];
        const bool scene=color==0xf5570000 || (depth && depth->address==0xf58e0000);
        const bool overlay=!depth && (rows==3 || !rows);
        // The guest program survives a different translation or PS. Avoid a
        // second lookup on the common path and on unrelated material draws.
        if (scene && rows==15 && vert==0x47e1b162d848483full) solar34=Dome34;
        else if (scene && vert==0x6cb74c7611a12b54ull) solar34=Disc34;
        else if (overlay && vert==0xa6b8fbc1f0421c22ull) solar34=Fan34;
        else if (overlay && vert==0xaa189bafdf8a0837ull) solar34=Dirt34;
        else if ((scene && (rows==15 || (rows==7 && d.count==4))) ||
                 (overlay && color==0x1224c000)) {
            const auto it=programs_.find((uint64_t{vs_addr}<<32)|vs_size);
            const uint64_t guest=it==programs_.end()?0:it->second.hash;
            if (scene && rows==15 && guest==0x55eae21b5a610371ull) solar34=Dome34;
            else if (scene && (guest==0x695362cf18d39621ull ||
                     (color==0xf5570000 && d.count==4 && rows==7 && !v[0] && !v[1] && !v[4] &&
                      v[5]==0x3f800000u && !v[6] && !v[7] && !(v[8]|v[9]|v[10]|v[11]))))
                solar34=Disc34; // still requires the entire TV VP at c3
            else if (overlay && guest==0xf5386fb7ec9c398aull) solar34=Fan34;
            else if (overlay && guest==0x2e5db081e6cb3eceull) solar34=Dirt34;
        }
        if (solar34!=Other34) {
            const bool fan=solar34==Fan34, dirt=solar34==Dirt34;
            const bool fanPair=fan && vert==0xa6b8fbc1f0421c22ull && frag==0x0d72b3cabd0047cbull;
            const bool dirtPair=dirt && vert==0xaa189bafdf8a0837ull && frag==0x9e57d23ea2dad530ull;
            if (times34_ && !replaying_ && gpu23_) {
                if (solar34==Dome34) gpu23_->sun34=onScreen34(v);
                if (fan) gpu23_->fan34=true;
                if ((fan || dirt) && !zeroSun34(v)) gpu23_->lit34=true;
            }
            if (flare34_ && !replaying_ &&
                ((solar34==Disc34 && (vert!=0x6cb74c7611a12b54ull || frag!=0xe93db4c02238efeaull ||
                  rows!=7 || !depth || depth->address!=0xf58e0000)) ||
                 (fan && !fanPair) || (dirt && !dirtPair))) {
                if (!stats34_.variant++)
                    std::fprintf(stderr,"nfs: t34 variant kind=%u vs=%016llx ps=%016llx rows=%u rt=%08x depth=%08x\n",
                        unsigned(solar34),(unsigned long long)vert,(unsigned long long)frag,rows,
                        color,depth?depth->address:0u);
            }
            // In these exact programs c2=0 forces v1.rgb=0. PS tex1.r
            // only multiplies v1.rgb. Keep tex0, tex2, blend and alpha.
            zeroProbe34=noStall34_ && rows==3 && (fanPair || dirtPair) && zeroSun34(v);
        }
    }
    Bound vs_textures[abi::kTextureSlots]{}, ps_textures[abi::kTextureSlots]{};
    bool samples_target = false; // a texture whose content came from a render target
    const auto bind_textures = [&](const Shader* s, uint32_t stage_idx, uint32_t resource_base, uint32_t sampler_base,
                                   uint32_t border_base, Bound* out) {
        uint32_t mask = s->info.texture_mask & ((1u << abi::kTextureSlots) - 1u);
        while (mask != 0) {
            const uint32_t slot = static_cast<uint32_t>(__builtin_ctz(mask));
            mask &= mask - 1;
            uint32_t words[7];
            for (int i = 0; i < 7; ++i) words[i] = r(kResourceBase + ((resource_base + slot) * resource::kWords + i) * 4);
            uint32_t sampler_words[3];
            for (int i = 0; i < 3; ++i) sampler_words[i] = r(kSamplerBase + ((sampler_base + slot) * sampler::kWords + i) * 4);
            float border[4]{};
            if (!n60_fast_draw_) {
                for (int i = 0; i < 4; ++i) border[i] = std::bit_cast<float>(r(border_base + slot * 16 + i * 4));
            }
            const bool compare = (s->info.shadow_mask >> slot) & 1;
            const bool valid = (words[6] >> 30) == (resource::kTypeValidTexture >> 30);
            const bool dead34=zeroProbe34 && stage_idx==1 && slot==1 && valid &&
                !compare && (words[2]<<8)==0xf5f68000 && null_texture()!=nil;
            if (noStall34_ && stage_idx==1 && slot==1 && (solar34==Fan34 || solar34==Dirt34)) {
                if (dead34) ++bypass34_; else ++kept34_;
            }
            const Texture* t = nullptr;
            if (valid && !dead34) {
                if (n60_fast_draw_) {
                    auto& tm = n60_tex_mru_[stage_idx][slot];
                    if (tm.tex != nullptr && tm.target_epoch == target_epoch_ && !tm.tex->dirty &&
                        tm.tex->source == nullptr && std::memcmp(tm.words, words, sizeof(words)) == 0) {
                        tm.tex->used_cb = submitted_ + 1;
                        t = tm.tex;
                        ++n60_tex_hits_;
                    } else {
                        ++n60_tex_misses_;
                        Texture* resolved = texture(words);
                        t = resolved;
                        if (resolved != nullptr && resolved->source == nullptr && !resolved->dirty &&
                            targets_by_addr_.find(resolved->level_address[0]) == targets_by_addr_.end()) {
                            tm.target_epoch = target_epoch_;
                            std::memcpy(tm.words, words, sizeof(words));
                            tm.tex = resolved;
                        } else {
                            tm.tex = nullptr;
                        }
                    }
                } else {
                    t = texture(words);
                }
            }
            auto get_sampler = [&]() -> __unsafe_unretained id<MTLSamplerState> {
                if (n60_fast_draw_) {
                    auto& sm = n60_samp_mru_[stage_idx][slot];
                    if (sm.state != nil && sm.compare == compare && sm.words[0] == sampler_words[0] &&
                        sm.words[1] == sampler_words[1] && sm.words[2] == sampler_words[2]) {
                        ++n60_samp_hits_;
                        return sm.state;
                    }
                    ++n60_samp_misses_;
                    id<MTLSamplerState> st = sampler(sampler_words, border, compare);
                    sm.words[0] = sampler_words[0];
                    sm.words[1] = sampler_words[1];
                    sm.words[2] = sampler_words[2];
                    sm.compare = compare;
                    sm.state = st;
                    return st;
                }
                return sampler(sampler_words, border, compare);
            };
            if (trace_replay_frame() && t && t->source) {
                std::fprintf(stderr, "r60read %s %s=%016llx slot=%u src=%08x written=%llu loaded=%llu rt=%08x z=%08x ztest=%u count=%u\n",
                             replaying_ ? "replay" : "real", resource_base == resource::kVsTexture ? "vs" : "ps",
                             (unsigned long long)s->glsl_hash, slot, t->source->address,
                             (unsigned long long)t->source->written, (unsigned long long)t->loaded,
                             colors[0] ? colors[0]->address : 0u, depth ? depth->address : 0u, (depth_control >> 1) & 1u, d.count);
            }
            if (static const bool trace = std::getenv("NFS_METAL_TRACE_SHADOW") != nullptr; trace && compare) {
                static std::vector<uint64_t> seen;
                const Resource rr = decode_resource(words);
                const uint64_t k = uint64_t{rr.base} << 20 | rr.format << 8 | (t ? (t->stack ? 2 : t->direct ? 1 : 3) : 0);
                if (std::find(seen.begin(), seen.end(), k) == seen.end()) {
                    seen.push_back(k);
                    Target* dt = find_target(strip_swizzle(rr.base, rr.tile_mode), 0, true);
                    std::fprintf(stderr, "shadowtex f%llu slot %u base %08X fmt %03X dim %u %ux%u tile %u: %s; depth target %s %ux%u fmt %u written %llu ovw %llu%c",
                                 (unsigned long long)frame_number_, slot, rr.base, rr.format, rr.dim, rr.width, rr.height, rr.tile_mode,
                                 t == nullptr ? "NULL" : t->stack ? "stack" : t->direct ? "direct" : "own image",
                                 dt ? "yes" : "no", dt ? dt->pitch : 0, dt ? dt->height : 0, dt ? (unsigned)dt->texture.pixelFormat : 0,
                                 dt ? (unsigned long long)dt->written : 0ull, dt ? (unsigned long long)dt->overwritten : 0ull, 10);
                }
            }
            if (t == nullptr || t->view == nil) {
                __unsafe_unretained id<MTLTexture> nt = null_texture();
                __unsafe_unretained id<MTLSamplerState> st = get_sampler();
                if (!bt_cp_opt_) {
                    if (nt != nil) bt_arc_guard_.push_back(nt);
                    if (st != nil) bt_arc_guard_.push_back(st);
                }
                out[slot] = {nt, st, false, nullptr, nil};
                continue;
            }
            samples_target = samples_target || t->source != nullptr;
            static const bool depth_noview = std::getenv("NFS_METAL_DEPTH_NOVIEW") != nullptr;
            const bool raw = depth_noview && t->source != nullptr && t->source->depth && t->direct == nil;
            if (cube_interval_ >= 2 && t->source && t->source->depth) {
                if (only_cube) t->source->cube_depth = true;
                else t->source->shared_depth = true;
            }
            __unsafe_unretained id<MTLTexture> tex_obj = t->direct != nil ? t->direct : raw ? t->texture : t->view;
            __unsafe_unretained id<MTLSamplerState> samp_obj = get_sampler();
            __unsafe_unretained id<MTLTexture> root_obj = t->direct != nil ? t->direct_root : nil;
            if (!bt_cp_opt_) {
                if (tex_obj != nil) bt_arc_guard_.push_back(tex_obj);
                if (samp_obj != nil) bt_arc_guard_.push_back(samp_obj);
                if (root_obj != nil) bt_arc_guard_.push_back(root_obj);
            }
            out[slot] = {tex_obj, samp_obj,
                         t->scale_x != 1.0f || t->scale_y != 1.0f, t->alias ? t->source : nullptr,
                         root_obj};
        }
    };
    const bool stencil_backface = (depth_control >> 7) & 1;
    const uint32_t stencil_ref_early = r(reg::DB_STENCILREFMASK);
    const uint32_t stencil_ref_bf_early = stencil_backface ? r(reg::DB_STENCILREFMASK_BF) : stencil_ref_early;
    const bool draw_writes_depth = draw_writes_depth_stencil(depth, depth_control, stencil_ref_early, stencil_ref_bf_early);
    std::copy(colors.begin(), colors.end(), draw_colors_.begin());
    draw_depth_ = depth;
    draw_depth_writes_ = draw_writes_depth;
    bind_textures(vs, 0, resource::kVsTexture, sampler::kVs, reg::TD_VS_SAMPLER_BORDER0_RED, vs_textures);
    bind_textures(ps, 1, resource::kPsTexture, sampler::kPs, reg::TD_PS_SAMPLER_BORDER0_RED, ps_textures);
    draw_colors_.fill(nullptr);
    draw_depth_ = nullptr;
    draw_depth_writes_ = false;
    if (pre_hud_wanted() && color_count >= 1 && !stream_out && !rasterizer_discard) {
        const bool depth_tested = depth != nullptr && (depth_control & 2);
        if (depth_tested || samples_target) {
            for (uint32_t i = 0; i < color_count; ++i) {
                if (colors[i] != nullptr && tv_targets_.count(colors[i])) {
                    tv_active_ = colors[i];
                    tv_scene_written_ = true;
                    pre_hud_valid_ = false;
                }
            }
        } else if (!pre_hud_valid_ && tv_scene_written_ && color_count == 1 && colors[0] == tv_active_ && depth == nullptr) {
            Target* tv = colors[0];
            id<MTLTexture> src = tv->texture;
            if (pre_hud_ == nil || pre_hud_.width != src.width || pre_hud_.height != src.height || pre_hud_.pixelFormat != src.pixelFormat) {
                MTLTextureDescriptor* dd = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:src.pixelFormat
                                                                                              width:src.width height:src.height mipmapped:NO];
                dd.usage = MTLTextureUsageShaderRead;
                dd.storageMode = MTLStorageModePrivate;
                pre_hud_ = [device_ newTextureWithDescriptor:dd];
            }
            flush_clear(tv);
            if (id<MTLBlitCommandEncoder> blit = blit_encoder("hud snapshot"); blit && pre_hud_) {
                [blit copyFromTexture:src sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0, 0, 0)
                           sourceSize:MTLSizeMake(src.width, src.height, 1) toTexture:pre_hud_ destinationSlice:0
                     destinationLevel:0 destinationOrigin:MTLOriginMake(0, 0, 0)];
                pre_hud_valid_ = true;
            }
        }
    }
    if (static const char* tr = std::getenv("NFS_METAL_TRACE_READER"); tr != nullptr) {
        const uint32_t watch = static_cast<uint32_t>(std::strtoul(tr, nullptr, 16));
        bool hit = false;
        for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
            if (!(ps->info.texture_mask & (1u << slot))) continue;
            uint32_t w2 = r(kResourceBase + ((resource::kPsTexture + slot) * resource::kWords + 2) * 4);
            if (((w2 << 8) & ~0x700u) == watch) hit = true;
        }
        static std::vector<uint64_t> seen;
        if (hit && std::find(seen.begin(), seen.end(), ps->glsl_hash) == seen.end() && seen.size() < 12) {
            seen.push_back(ps->glsl_hash);
            std::fprintf(stderr, "reader f%llu ps %016llx colors %u [0]=%08X fmt %03X depth %08X:%c", (unsigned long long)frame_number_,
                         (unsigned long long)ps->glsl_hash, color_count, colors[0] ? colors[0]->address : 0u,
                         colors[0] ? colors[0]->format : 0u, depth ? depth->address : 0u, 10);
            for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
                if (!(ps->info.texture_mask & (1u << slot))) continue;
                uint32_t words[7];
                for (int i = 0; i < 7; ++i) words[i] = r(kResourceBase + ((resource::kPsTexture + slot) * resource::kWords + i) * 4);
                const Resource rr = decode_resource(words);
                Texture* t = textures_[fnv(words, 28)].get();
                std::fprintf(stderr, "   slot %2u %08X fmt %03X dim %u %ux%u sel %u%u%u%u tex %s src %08X %s fmt %03X %ux%u%s sampler %08X%c", slot, rr.base, rr.format,
                             rr.dim, rr.width, rr.height, rr.sel[0], rr.sel[1], rr.sel[2], rr.sel[3],
                             t == nullptr ? "none" : t->direct ? "direct" : "image",
                             t && t->source ? t->source->address : 0u, t && t->source ? (t->source->depth ? "depth" : "color") : "-",
                             t && t->source ? t->source->format : 0u, t && t->source ? t->source->pitch : 0u,
                             t && t->source ? t->source->height : 0u, (ps->info.shadow_mask >> slot) & 1 ? " COMPARE" : "",
                             r(kSamplerBase + ((sampler::kPs + slot) * sampler::kWords) * 4), 10);
            }
        }
    }

    const bool subset = subset_on_, predict = predict_on_;
    const Attachments logical{colors, depth};
    const auto samples_depth_target = [&](const Target* d) {
        if (!d) return false;
        if (n60_fast_draw_) {
            const id<MTLTexture> dt = d->texture;
            for (uint32_t m = vs->info.texture_mask & ((1u << abi::kTextureSlots) - 1u); m; m &= m - 1) {
                if (vs_textures[__builtin_ctz(m)].root == dt) return true;
            }
            for (uint32_t m = ps->info.texture_mask & ((1u << abi::kTextureSlots) - 1u); m; m &= m - 1) {
                if (ps_textures[__builtin_ctz(m)].root == dt) return true;
            }
            return false;
        }
        for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
            for (const Bound* b : {&vs_textures[slot], &ps_textures[slot]}) {
                id<MTLTexture> base = b->texture;
                if (base == nil) continue;
                while (id<MTLTexture> parent = base.parentTexture) base = parent;
                if (d->texture == base) return true;
            }
        }
        return false;
    };
    const auto samples_attachment = [&](const Attachments& layout, bool allow_ro_depth) {
        if (n60_fast_draw_) {
            const auto check_root = [&](__unsafe_unretained id<MTLTexture> base) {
                if (base == nil) return false;
                for (const Target* a : layout.colors) if (a && a->texture == base) return true;
                if (layout.depth && layout.depth->texture == base) {
                    if (!allow_ro_depth || pass_depth_written_ || draw_writes_depth) return true;
                }
                return false;
            };
            for (uint32_t m = vs->info.texture_mask & ((1u << abi::kTextureSlots) - 1u); m; m &= m - 1) {
                if (check_root(vs_textures[__builtin_ctz(m)].root)) return true;
            }
            for (uint32_t m = ps->info.texture_mask & ((1u << abi::kTextureSlots) - 1u); m; m &= m - 1) {
                if (check_root(ps_textures[__builtin_ctz(m)].root)) return true;
            }
            return false;
        }
        for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
            for (const Bound* b : {&vs_textures[slot], &ps_textures[slot]}) {
                id<MTLTexture> base = b->texture;
                if (base == nil) continue;
                while (id<MTLTexture> parent = base.parentTexture) base = parent;
                for (const Target* a : layout.colors) if (a && a->texture == base) return true;
                if (layout.depth && layout.depth->texture == base) {
                    if (!allow_ro_depth || pass_depth_written_ || draw_writes_depth) return true;
                }
            }
        }
        return false;
    };
    const bool depth_war = depth_views_ && pass_ != nil && pass_depth_sampled_ && draw_writes_depth &&
                           depth != nullptr && depth == pass_targets_.depth;
    const bool feedback = pass_ != nil && (samples_attachment(pass_targets_, depth_views_) || depth_war);
    const bool eligible = !rasterizer_discard && !stream_out;
    const bool separate = (subset || predict) && pass_ != nil && logical != last_logical_ &&
                          (!eligible || !pass_mergeable_);
    const bool continuing = pass_ != nil && !feedback && !separate;
    // Geometry, depth/stencil tests and guest write tracking use the logical targets throughout the draw.
    // Only the render-pass descriptor and PSO formats use the physical layout.
    Attachments physical = logical;
    if (eligible && continuing && logical != pass_targets_ &&
        ((predicted_prefix_ && logical == last_logical_) ||
         (subset && (logical == last_logical_ || pass_targets_.can_extend(logical))))) {
        physical = pass_targets_;
    }
    const Attachments baseline_layout = physical;
    const bool needs_encoder = !continuing || baseline_layout != pass_targets_;
    if (predict && eligible && needs_encoder) {
        for (const Growth& g : previous_growth_) {
            if (g.from == logical && g.to.can_extend(logical) && !samples_attachment(g.to, false)) {
                physical = g.to;
                ++prediction_candidates_;
                break;
            }
        }
    }

    const auto pipeline_for = [&](const Attachments& layout) {
        MTLPixelFormat formats[8]{};
        uint32_t count = 0, active_channels = 0;
        for (uint32_t i = 0; i < 8; ++i) {
            if (layout.colors[i]) {
                formats[i] = layout.colors[i]->texture.pixelFormat;
                count = i + 1;
            }
            if (colors[i]) active_channels |= 0xFu << (4 * i);
        }
        const MTLPixelFormat df = layout.depth ? layout.depth->texture.pixelFormat : MTLPixelFormatInvalid;
        return pipeline(regs, vs, ps, formats, count, df, topology_class, rasterizer_discard, active_channels);
    };
    last_pipe_pending_ = false;
    id<MTLRenderPipelineState> pipe = pipeline_for(physical);
    if (pipe == nil && !last_pipe_pending_ && physical != baseline_layout) {
        ++prediction_fallbacks_;
        physical = baseline_layout;
        pipe = pipeline_for(physical);
    }
    if (pipe == nil && !last_pipe_pending_ && physical != logical) {
        physical = logical;
        pipe = pipeline_for(logical);
    }
    if (pipe == nil) {
        ++skipped_;
        return;
    }

    // Per-draw constants.
    abi::DrawConstants dc{};
    const auto buffer_at = [&](uint32_t slot) {
        const uint32_t base = kResourceBase + slot * resource::kWords * 4;
        if ((r(base + 24) >> 30) != (resource::kTypeValidBuffer >> 30)) return abi::Buffer{};
        return buffer_descriptor(r(base), r(base + 4) + 1, (r(base + 8) >> 8) & 0x7FF);
    };
    if (n60_fast_draw_) {
        uint32_t active_slots = 0;
        for (uint32_t m = vs->info.constant_bank_mask & 0xFFFFu; m; m &= m - 1) {
            const uint32_t i = static_cast<uint32_t>(__builtin_ctz(m));
            ++active_slots;
            if (const uint32_t a = r(reg::SQ_ALU_CONST_CACHE_VS_0 + i * 4)) {
                dc.vs_cb[i] = buffer_descriptor(a << 8, r(reg::SQ_ALU_CONST_BUFFER_SIZE_VS_0 + i * 4) << 8, 16);
            }
        }
        if (!rasterizer_discard) {
            for (uint32_t m = ps->info.constant_bank_mask & 0xFFFFu; m; m &= m - 1) {
                const uint32_t i = static_cast<uint32_t>(__builtin_ctz(m));
                ++active_slots;
                if (const uint32_t a = r(reg::SQ_ALU_CONST_CACHE_PS_0 + i * 4)) {
                    dc.ps_cb[i] = buffer_descriptor(a << 8, r(reg::SQ_ALU_CONST_BUFFER_SIZE_PS_0 + i * 4) << 8, 16);
                }
            }
        }
        for (uint32_t m = vs->info.buffer_mask & 0xFFFFu; m; m &= m - 1) {
            const uint32_t i = static_cast<uint32_t>(__builtin_ctz(m));
            ++active_slots;
            dc.vs_buf[i] = buffer_at(resource::kVsBuffer + i);
        }
        if (!rasterizer_discard) {
            for (uint32_t m = ps->info.buffer_mask & 0xFFFFu; m; m &= m - 1) {
                const uint32_t i = static_cast<uint32_t>(__builtin_ctz(m));
                ++active_slots;
                dc.ps_buf[i] = buffer_at(resource::kPsBuffer + i);
            }
        }
        for (uint32_t i = 0; i < 16; ++i) {
            if (vs->info.vb_extent[i] != 0 || (i == 0 && replay_blend_)) {
                ++active_slots;
                dc.vb[i] = buffer_at(resource::kVsAttrib + i);
            }
        }
        if (active_slots < 80) n60_dc_slots_skipped_ += 80 - active_slots;
    } else {
        for (uint32_t i = 0; i < 16; ++i) {
            if (const uint32_t a = r(reg::SQ_ALU_CONST_CACHE_VS_0 + i * 4)) {
                dc.vs_cb[i] = buffer_descriptor(a << 8, r(reg::SQ_ALU_CONST_BUFFER_SIZE_VS_0 + i * 4) << 8, 16);
            }
            if (const uint32_t a = r(reg::SQ_ALU_CONST_CACHE_PS_0 + i * 4)) {
                dc.ps_cb[i] = buffer_descriptor(a << 8, r(reg::SQ_ALU_CONST_BUFFER_SIZE_PS_0 + i * 4) << 8, 16);
            }
            dc.vs_buf[i] = buffer_at(resource::kVsBuffer + i);
            dc.ps_buf[i] = buffer_at(resource::kPsBuffer + i);
            dc.vb[i] = buffer_at(resource::kVsAttrib + i);
        }
    }
    if (stream_out) {
        for (uint32_t i = 0; i < 4; ++i) {
            const uint32_t base = r(reg::VGT_STRMOUT_BUFFER_BASE_0 + i * 16) << 8;
            const uint32_t offset = r(reg::VGT_STRMOUT_BUFFER_OFFSET_0 + i * 16) * 4;
            const uint32_t size = r(reg::VGT_STRMOUT_BUFFER_SIZE_0 + i * 16) * 4;
            if (base == 0 || size <= offset) continue;
            dc.so[i] = buffer_descriptor(base + offset, size - offset, 0);
        }
    }
    dc.base_vertex = r(reg::SQ_VTX_BASE_VTX_LOC);
    dc.start_instance = r(reg::SQ_VTX_START_INST_LOC);
    dc.step_rate[0] = r(reg::VGT_INSTANCE_STEP_RATE_0);
    dc.step_rate[1] = r(reg::VGT_INSTANCE_STEP_RATE_0 + 4);
    replay_vs_regs_ = replay_ps_regs_ = nullptr;
    if (replay_blend_ && !stream_out) {
        RegConstants rc;
        if (replaying_ && position_only_ && (depth_control & 2) && depth) {
            rc.position_regs = &vs->info.position_regs;
            rc.live = &vs->replay_live;
            if (!position_report_done_) ++vs->replay_draw_count;
        }
        rc.shader[0] = vs->glsl_hash;
        rc.shader[1] = ps->glsl_hash;
        rc.solar34 = solar34;
        rc.color = colors[0] ? colors[0]->address : 0;
        rc.depth = depth ? depth->address : 0;
        if (vs->info.uses_registers) {
            rc.data[0] = reinterpret_cast<const uint8_t*>(&regs.value[reg::SQ_ALU_CONSTANT0_256 >> 2]);
            rc.bytes[0] = (vs->info.register_count > 0 ? vs->info.register_count : 256u) * 16;
        }
        if (ps->info.uses_registers && !rasterizer_discard) {
            rc.data[1] = reinterpret_cast<const uint8_t*>(&regs.value[reg::SQ_ALU_CONSTANT0_0 >> 2]);
            rc.bytes[1] = (ps->info.register_count > 0 ? ps->info.register_count : 256u) * 16;
        }
        // (the mesh's own vertex and index buffers too: different props share shaders and counts, 2026-12-11)
        const uint64_t parts[8] = {reinterpret_cast<uintptr_t>(vs), reinterpret_cast<uintptr_t>(ps), d.count,
                                   reinterpret_cast<uintptr_t>(colors[0]), reinterpret_cast<uintptr_t>(depth),
                                   r(reg::VGT_PRIMITIVE_TYPE),
                                   uint64_t{dc.vb[0].address_hi} << 32 | dc.vb[0].address_lo, d.index_address};
        if(propsOn29_ && !replaying_ && (rc.bytes[0]==128 || rc.bytes[0]==144))
            rc.mesh29={props29_.falling ? uint64_t(r(kResourceBase+resource::kVsAttrib*resource::kWords*4)) : parts[6],parts[7],d.count};
        replay_constants(dc, fnv(parts, sizeof(parts)),
                         position_only_ == 3 || ((depth_control & 2) != 0 && depth != nullptr), rc);
    }
    if (((player_shadow_ && cam_state_==2) || (caster32_ && cam_state_)) && replaying_ && !replay_vs_regs_ && !stream_out && !colors[0] && depth &&
        casterMap32(depth->address) && depth->pitch == 1024 && depth->height == 1024 && vs->info.uses_registers &&
        player_shadow(vs->glsl_hash, &regs.value[reg::SQ_ALU_CONSTANT0_256 >> 2], 4096,
                      depth->address==0xf4720000))
        replay_vs_regs_ = player_shadow_regs_.data();
    // Serial replay consumes the original record even for suppressed draws.
    // Keep alias selection current without modifying the retained pixels.
    if (replaying_ && reuse26_ && !stream_out) {
        if (const unsigned kind = pass26(logical)) {
            Target* out = logical.colors[0] ? logical.colors[0] : logical.depth;
            out->written = ++events_;
            ++omitted26_[kind];
            return;
        }
    }
    float pass_scale_x = 0, pass_scale_y = 0;
    const auto take_scale = [&](const Target* t) {
        if (t == nullptr) return;
        pass_scale_x = std::max(pass_scale_x, t->scale_x);
        pass_scale_y = std::max(pass_scale_y, t->scale_y);
    };
    for (uint32_t i = 0; i < color_count; ++i) take_scale(colors[i]);
    take_scale(depth);
    if (pass_scale_x == 0) pass_scale_x = 1;
    if (pass_scale_y == 0) pass_scale_y = 1;
    {
        const Target* t = nullptr;
        for (uint32_t i = 0; i < color_count && t == nullptr; ++i) t = colors[i];
        if (t == nullptr) t = depth;
        if (t != nullptr && t->height > 0 && t->pitch > 0 && (t->scale_x != 1.0f || t->scale_y != 1.0f)) {
            pass_scale_x = static_cast<float>(t->texture.width) / static_cast<float>(t->pitch);
            pass_scale_y = static_cast<float>(t->texture.height) / static_cast<float>(t->height);
        }
    }
    dc.alpha_ref = std::bit_cast<float>(r(reg::SX_ALPHA_REF));
    dc.point_size = static_cast<float>((r(reg::PA_SU_POINT_SIZE) >> 16) & 0xFFFF) / 8.0f * pass_scale_y;
    dc.pixel_scale = pass_scale_x;
    dc.texture_scale = scale_x_;
    dc.pixel_scale_x = pass_scale_x;
    dc.pixel_scale_y = pass_scale_y;
    dc.texture_scale_x = scale_x_;
    dc.texture_scale_y = scale_y_;
    for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
        if (vs_textures[slot].scaled) dc.vs_scaled_textures |= 1u << slot;
        if (ps_textures[slot].scaled) dc.ps_scaled_textures |= 1u << slot;
    }

    // Indices, 32-bit host order (and triangles for quads and fans).
    const bool stream4 = tape24_ && (sprites4_.lights || sprites4_.dust) && !stream_out &&
        vs && ps && colors[0] && d.count <= 4096 && instances == 1 && dc.vb[0].size == 914432;
    const auto kind4 = stream4 ? sprites4_.classify(vs->glsl_hash, ps->glsl_hash, colors[0]->address,
                                             dc.vb[0].stride) : Sprites4::None;
    bool dense4 = d.source == Draw::kAuto;
    uint32_t index_count = d.count;
    id<MTLBuffer> index_buffer = nil;
    size_t index_offset = 0;
    if (indexed) {
        const uint32_t type = r(reg::VGT_DMA_INDEX_TYPE);
        const bool wide = type & 1;
        const uint32_t swap = (type >> 2) & 3;
        const uint32_t restart_index = r(reg::VGT_MULTI_PRIM_IB_RESET_INDX);
        const uint8_t* source = nullptr;
        if (d.source != Draw::kAuto) {
            const uint32_t bytes = d.count * (wide ? 4 : 2);
            if (d.host_indices) {
                source = d.host_indices;
            } else {
                if (!guest_memory_committed(d.index_address, bytes)) {
                    ++skipped_;
                    return;
                }
                source = guest_pointer(d.index_address);
            }
        }
        const auto index = [&](uint32_t i) -> uint32_t {
            if (source == nullptr) return i;
            uint32_t v;
            if (d.source == Draw::kImmediate) {
                const uint32_t word = __builtin_bswap32(reinterpret_cast<const uint32_t*>(source)[wide ? i : i / 2]);
                v = wide ? word : (i & 1 ? word >> 16 : word & 0xFFFF);
            } else if (wide) {
                std::memcpy(&v, source + i * 4, 4);
                if (swap == 2) v = __builtin_bswap32(v);
                else if (swap == 1) v = ((v & 0x00FF00FFu) << 8) | ((v >> 8) & 0x00FF00FFu);
            } else {
                uint16_t h;
                std::memcpy(&h, source + i * 2, 2);
                if (swap != 0) h = static_cast<uint16_t>((h >> 8) | (h << 8));
                v = h;
            }
            if (restart && v == restart_index) return 0xFFFFFFFFu;
            return v;
        };
        if (convert == Convert::kQuads) index_count = d.count / 4 * 6;
        else if (convert == Convert::kQuadStrip) index_count = d.count >= 4 ? (d.count - 2) / 2 * 6 : 0;
        else if (convert == Convert::kLoop) index_count = d.count + 1;
        else if (convert == Convert::kFan) index_count = d.count >= 3 ? (d.count - 2) * 3 : 0;
        if (index_count == 0) return;
        uint32_t* out = reinterpret_cast<uint32_t*>(upload(size_t{index_count} * 4, 4, index_buffer, index_offset));
        switch (convert) {
        case Convert::kNone:
            if (n60_fast_draw_ && d.source == Draw::kIndexBuffer && source != nullptr && !wide && swap != 0) {
                if (!restart) {
                    for (uint32_t i = 0; i < index_count; ++i) {
                        uint16_t h;
                        std::memcpy(&h, source + i * 2, 2);
                        out[i] = static_cast<uint16_t>((h >> 8) | (h << 8));
                    }
                } else {
                    for (uint32_t i = 0; i < index_count; ++i) {
                        uint16_t h;
                        std::memcpy(&h, source + i * 2, 2);
                        const uint32_t v = static_cast<uint16_t>((h >> 8) | (h << 8));
                        out[i] = v == restart_index ? 0xFFFFFFFFu : v;
                    }
                }
                ++n60_fast_idx_;
            } else if (n60_fast_draw_ && d.source == Draw::kIndexBuffer && source != nullptr && !wide && swap == 0 && !restart) {
                for (uint32_t i = 0; i < index_count; ++i) {
                    uint16_t h;
                    std::memcpy(&h, source + i * 2, 2);
                    out[i] = h;
                }
                ++n60_fast_idx_;
            } else if (n60_fast_draw_ && d.source == Draw::kIndexBuffer && source != nullptr && wide && swap == 2 && !restart) {
                for (uint32_t i = 0; i < index_count; ++i) {
                    uint32_t v;
                    std::memcpy(&v, source + i * 4, 4);
                    out[i] = __builtin_bswap32(v);
                }
                ++n60_fast_idx_;
            } else {
                for (uint32_t i = 0; i < index_count; ++i) out[i] = index(i);
            }
            break;
        case Convert::kQuads:
            if (kind4 != Sprites4::None && !dense4) {
                dense4 = true;
                for (uint32_t k=0;k<d.count;++k) if (index(k)!=k) { dense4=false; break; }
            }
            for (uint32_t q = 0; q < d.count / 4; ++q) {
                static constexpr uint32_t kOrder[6] = {0, 1, 2, 0, 2, 3};
                for (int k = 0; k < 6; ++k) out[q * 6 + k] = index(q * 4 + kOrder[k]);
            }
            break;
        case Convert::kQuadStrip:
            for (uint32_t q = 0; q < (d.count - 2) / 2; ++q) {
                static constexpr uint32_t kOrder[6] = {0, 1, 3, 0, 3, 2};
                for (int k = 0; k < 6; ++k) out[q * 6 + k] = index(q * 2 + kOrder[k]);
            }
            break;
        case Convert::kLoop:
            for (uint32_t i = 0; i < d.count; ++i) out[i] = index(i);
            out[d.count] = index(0);
            break;
        case Convert::kFan: {
            uint32_t out_n = 0, run = 0, v0 = 0, prev = 0;
            for (uint32_t i = 0; i < d.count; ++i) {
                const uint32_t v = index(i);
                if (restart && v == 0xFFFFFFFFu) {
                    run = 0;
                    continue;
                }
                if (run == 0) {
                    v0 = v;
                    run = 1;
                } else if (run == 1) {
                    prev = v;
                    run = 2;
                } else {
                    out[out_n++] = v0;
                    out[out_n++] = prev;
                    out[out_n++] = v;
                    prev = v;
                }
            }
            index_count = out_n;
            if (index_count == 0) return;
            break;
        }
        }
    }

    // A blit, materialized clear or flush already closed the encoder. Direct reads of an extra
    // attachment are tracked separately because they can happen without ending the smaller pass.
    // Learn paid growth; renew a successful prediction when its prefix actually expands.
    // Subset reuse already covers an ordinary drop and re-add within the same encoder.
    if (predict && eligible && continuing && (needs_encoder || (predicted_prefix_ && logical == pass_targets_)) &&
        pass_width_ >= 1024 && logical != last_logical_ &&
        logical.can_extend(last_logical_, pass_serial_)) {
        auto it = std::find_if(frame_growth_.begin(), frame_growth_.end(),
                               [&](const Growth& g) { return g.from == last_logical_; });
        if (it == frame_growth_.end()) frame_growth_.push_back({last_logical_, logical});
        else it->to = logical;
    }
    if (feedback) end_pass("feedback");
    else if (separate) end_pass("attachments");
    if ((subset || predict) && continuing && pass_targets_ == physical && last_logical_ != logical &&
        pass_width_ >= 1024) ++wide_kept_;
    if (pass_ == nil || pass_targets_ != physical) {
        if (static const bool trace = std::getenv("NFS_METAL_TRACE_SWITCH") != nullptr; trace && pass_ != nil && pass_width_ >= 1024) {
            static uint64_t shown = 0;
            if (total_frames_ >= 3000 && total_frames_ < 3002 && shown < 80) { // two frames of gameplay
                ++shown;
                auto name = [](const Target* x) {
                    char b[40];
                    if (!x) return std::string("-");
                    std::snprintf(b, sizeof(b), "%08X/%03X/%ux%u", x->address, x->format, (unsigned)x->texture.width, (unsigned)x->texture.height);
                    return std::string(b);
                };
                std::string line = "switch f" + std::to_string(total_frames_) + " from [";
                for (size_t i = 0; i < 8; ++i) if (pass_targets_.colors[i]) line += std::to_string(i) + "=" + name(pass_targets_.colors[i]) + " ";
                line += "| " + name(pass_targets_.depth) + "] to [";
                for (size_t i = 0; i < 8; ++i) if (physical.colors[i]) line += std::to_string(i) + "=" + name(physical.colors[i]) + " ";
                line += "| " + name(physical.depth) + "]";
                std::fprintf(stderr, "%s%c", line.c_str(), 10);
            }
        }
        end_encoders("attachments");
        const auto [width, height] = physical.extent();
        const auto prepare_attachment = [&](Target* t) {
            if (!t) return;
            const bool replace = fully_cleared(*t) && width == t->texture.width && height == t->texture.height;
            detach_copy(*t, !replace);
        };
        for (Target* a : physical.colors) {
            if (a) materialize_hd60_scan(a);
            prepare_attachment(a);
        }
        prepare_attachment(physical.depth);
        const bool use_band = band_draw && physical == logical;
        if (use_band) {
            flush_clear(depth);  // a hardware clear on just the standalone 1024x1024 target
            move_band(*depth, true);
        } else if (physical.depth && physical.depth->band_live) {
            move_band(*physical.depth, false);
        }
        end_blit();
        MTLRenderPassDescriptor* rp = [MTLRenderPassDescriptor renderPassDescriptor];
        for (uint32_t i = 0; i < 8; ++i)
            if (physical.colors[i]) apply_clear(rp, physical.colors[i], i);
        const bool cleared_depth = !use_band && physical.depth && physical.depth->pending_clear;
        if (use_band) {
            rp.depthAttachment.texture = shadow_atlas_;
            rp.depthAttachment.loadAction = MTLLoadActionLoad;
            rp.depthAttachment.storeAction = MTLStoreActionStore;
        } else if (physical.depth) apply_clear(rp, physical.depth);
        rp.renderTargetWidth = width;
        rp.renderTargetHeight = use_band ? shadow_atlas_.height : height;
        if (!color_count && !depth) rp.defaultRasterSampleCount = 1;
        // NFS_METAL_PASS_TIME_EVERY=N (Task 30a): time one real frame every N frames (first at frame 600, or at
        // NFS_METAL_PASS_TIME if given). The tape of a timed frame is dropped, so one in-between frame per N is a copy.
        static const uint64_t every30 = std::getenv("NFS_METAL_PASS_TIME_EVERY") ? std::strtoull(std::getenv("NFS_METAL_PASS_TIME_EVERY"), nullptr, 10) : 0;
        if (pass_time_at_ == UINT64_MAX)
            pass_time_at_ = std::getenv("NFS_METAL_PASS_TIME") ? std::strtoull(std::getenv("NFS_METAL_PASS_TIME"), nullptr, 10)
                            : every30 ? 600 : 0;
        if (const uint64_t when = pass_time_at_; when != 0) {
            if (time_buffer_ == nil && total_frames_ + 5 >= when) {
                id<MTLCounterSet> set = nil;
                for (id<MTLCounterSet> c in device_.counterSets)
                    if ([c.name isEqualToString:MTLCommonCounterSetTimestamp]) set = c;
                MTLCounterSampleBufferDescriptor* cd = [MTLCounterSampleBufferDescriptor new];
                cd.counterSet = set;
                cd.storageMode = MTLStorageModeShared;
                cd.sampleCount = 4 * 1024;
                NSError* err = nil;
                if (set != nil && [device_ supportsCounterSampling:MTLCounterSamplingPointAtStageBoundary])
                    time_buffer_ = [device_ newCounterSampleBufferWithDescriptor:cd error:&err];
                std::fprintf(stderr, "ttt2: gpu: pass timing %s%c", time_buffer_ ? "on" : "UNAVAILABLE", 10);
            }
            time_frame_req_ = when;
            if (time_buffer_ != nil && total_frames_ == when && timed_.size() < 1024) {
                time_frame_ = when;
                TimedPass tp;
                tp.sample = static_cast<uint32_t>(timed_.size() * 4);
                tp.draws_start = draws_;
                char b[64];
                std::snprintf(b, sizeof(b), "%ux%u", width, height);
                tp.label = b;
                for (uint32_t i = 0; i < color_count; ++i)
                    if (colors[i]) {
                        std::snprintf(b, sizeof(b), " c%u:%08X/%03X", i, colors[i]->address, colors[i]->format);
                        tp.label += b;
                    }
                if (depth) {
                    std::snprintf(b, sizeof(b), " d:%08X/%03X", depth->address, depth->format);
                    tp.label += b;
                }
                auto* sa = rp.sampleBufferAttachments[0];
                sa.sampleBuffer = time_buffer_;
                sa.startOfVertexSampleIndex = tp.sample;
                sa.endOfVertexSampleIndex = tp.sample + 1;
                sa.startOfFragmentSampleIndex = tp.sample + 2;
                sa.endOfFragmentSampleIndex = tp.sample + 3;
                timed_.push_back(std::move(tp));
                timing_pass_ = true;
            }
            if (time_buffer_ != nil && !time_reported_ && !timed_.empty() && total_frames_ >= when + 10) {
                time_reported_ = true;
                report_pass_times();
                if (every30 >= 30) { // re-arm for the next sample
                    pass_time_at_ = when + every30;
                    timed_.clear();
                    time_reported_ = false;
                }
            }
        }
        if (!timing_pass_ && n60_times_ && !replay60_ && n60_gpu_cur_ >= 0 &&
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
        if (tape24_) {
            if (timing_pass_) tape24_->fail(1);
            // The real encoder always runs. Omit the producer from G at
            // capture, including its load clears and private draw payloads.
            // The real pass has already chosen all consumer texture objects.
            omit26_ = pass26(physical);
            if (omit26_ && timing_pass_ && !timed_.empty()) timed_.back().label += " G:reused";
            if (!omit26_) {
                if (tileStores_ && tape24_->discardDepthBefore(rp)) ++savedStores_;
                tape24_->pass(rp, colors[0] ? colors[0]->address : depth ? depth->address : 0);
            }
        }
        pass_ = [cmd() renderCommandEncoderWithDescriptor:rp];
        atlas_pass_ = use_band;
        if (use_band) ++band_passes_;
        // Guest memory is read only, unless a draw of the pass streams out (then read-write from that draw on):
        // passes that only read it need not wait for each other.
        static const bool guest_rw = std::getenv("NFS_METAL_GUEST_READONLY") == nullptr; // (read-only: no measured win)
        pass_writes_guest_ = guest_rw;
        for (const GuestRegion& g : guest_) {
            [pass_ useResource:g.buffer
                         usage:guest_rw ? MTLResourceUsageRead | MTLResourceUsageWrite : MTLResourceUsageRead
                        stages:MTLRenderStageVertex | MTLRenderStageFragment];
        }
        if (replay_blend_ && blend_ring_[blend_ring_k_] != nil) { // (NFS_REPLAY60=2: blended constants)
            [pass_ useResource:blend_ring_[blend_ring_k_] usage:MTLResourceUsageRead
                        stages:MTLRenderStageVertex | MTLRenderStageFragment];
        }
        pass_targets_ = physical;
        pass_depth_written_ = cleared_depth;
        pass_depth_sampled_ = false;
        predicted_prefix_ = physical != logical;
        if (predicted_prefix_) ++wide_predicted_;
        pass_mergeable_ = true;
        ++pass_serial_;
        pass_width_ = width;
        pass_height_ = height;
        ++passes_;
    }
    if (logical == physical) predicted_prefix_ = false;
    pass_mergeable_ &= eligible;
    if (subset || predict) last_logical_ = logical;
    id<MTLRenderCommandEncoder> e = pass_;
    if (stream_out && !pass_writes_guest_) {
        pass_writes_guest_ = true;
        for (const GuestRegion& g : guest_) {
            [e useResource:g.buffer
                     usage:MTLResourceUsageRead | MTLResourceUsageWrite
                    stages:MTLRenderStageVertex | MTLRenderStageFragment];
        }
    }
    // Stream-out data a draw wrote into guest memory, read by the draws after it.
    if (stream_out_pending_ && !stream_out) {
        [e memoryBarrierWithScope:MTLBarrierScopeBuffers afterStages:MTLRenderStageVertex beforeStages:MTLRenderStageVertex];
        stream_out_pending_ = false;
    }
    if (bound_pipeline_ != pipe) {
        [e setRenderPipelineState:pipe];
        bound_pipeline_ = pipe;
    }

    if (draw_cache_) {
        const bool dc_same = cached_dc_valid_ && cached_dc_buf_ != nil &&
                             std::memcmp(&cached_dc_, &dc, sizeof(dc)) == 0;
        const uint64_t baseline_dc_bytes = sizeof(dc) * (rasterizer_discard ? 1u : 2u);
        if (!dc_same) {
            id<MTLBuffer> dc_buf = nil;
            size_t dc_off = 0;
            uint8_t* ptr = upload_dc(sizeof(dc), 256, dc_buf, dc_off);
            if (ptr != nullptr && dc_buf != nil) {
                std::memcpy(ptr, &dc, sizeof(dc));
                std::memcpy(&cached_dc_, &dc, sizeof(dc));
                cached_dc_buf_ = dc_buf;
                cached_dc_off_ = dc_off;
                cached_dc_valid_ = true;
                cached_vs_dc_valid_ = false;
                cached_ps_dc_valid_ = false;
                dc_bytes_saved_ += baseline_dc_bytes - sizeof(dc);
            } else {
                cached_dc_buf_ = nil;
                cached_dc_valid_ = cached_vs_dc_valid_ = cached_ps_dc_valid_ = false;
                bound_vs_buf0_ = bound_ps_buf0_ = nil;
                [e setVertexBytes:&dc length:sizeof(dc) atIndex:0];
                ++dc_const_done_;
                if (!rasterizer_discard) {
                    [e setFragmentBytes:&dc length:sizeof(dc) atIndex:0];
                    ++dc_const_done_;
                }
            }
        } else {
            dc_bytes_saved_ += baseline_dc_bytes;
        }
        if (cached_dc_valid_ && cached_dc_buf_ != nil) {
            if (cached_vs_dc_valid_) {
                ++dc_const_skipped_;
            } else {
                if (bound_vs_buf0_ == cached_dc_buf_) [e setVertexBufferOffset:cached_dc_off_ atIndex:0];
                else {
                    [e setVertexBuffer:cached_dc_buf_ offset:cached_dc_off_ atIndex:0];
                    bound_vs_buf0_ = cached_dc_buf_;
                }
                cached_vs_dc_valid_ = true;
                ++dc_const_done_;
            }
            if (!rasterizer_discard) {
                if (cached_ps_dc_valid_) {
                    ++dc_const_skipped_;
                } else {
                    if (bound_ps_buf0_ == cached_dc_buf_) [e setFragmentBufferOffset:cached_dc_off_ atIndex:0];
                    else {
                        [e setFragmentBuffer:cached_dc_buf_ offset:cached_dc_off_ atIndex:0];
                        bound_ps_buf0_ = cached_dc_buf_;
                    }
                    cached_ps_dc_valid_ = true;
                    ++dc_const_done_;
                }
            }
        }
        if (vs->info.uses_registers) {
            const uint32_t count = vs->info.register_count > 0 ? vs->info.register_count : 256u;
            const uint32_t bytes = count * 16;
            const void* vs_regs = replay_vs_regs_ ? static_cast<const void*>(replay_vs_regs_) : &regs.value[reg::SQ_ALU_CONSTANT0_256 >> 2];
            const bool vs_gen_same = bt_cp_opt_ && !replay_vs_regs_ && &regs == cached_env_regs_ &&
                                     cached_vs_alu_gen_ != 0 && regs.vs_alu_gen == cached_vs_alu_gen_ &&
                                     bytes <= cached_vs_regs_len_;
            if (vs_gen_same) {
                ++bt_alu_gen_hits_;
                ++dc_const_skipped_;
                dc_bytes_saved_ += bytes;
            } else if (bytes <= cached_vs_regs_len_ && bytes <= sizeof(cached_vs_regs_) &&
                       std::memcmp(cached_vs_regs_, vs_regs, bytes) == 0) {
                if (bt_cp_opt_ && !replay_vs_regs_ && &regs == cached_env_regs_) cached_vs_alu_gen_ = regs.vs_alu_gen;
                ++dc_const_skipped_;
                dc_bytes_saved_ += bytes;
            } else {
                [e setVertexBytes:vs_regs length:bytes atIndex:1];
                if (bytes <= sizeof(cached_vs_regs_)) {
                    std::memcpy(cached_vs_regs_, vs_regs, bytes);
                    cached_vs_regs_len_ = bytes;
                    cached_vs_alu_gen_ = (bt_cp_opt_ && !replay_vs_regs_ && &regs == cached_env_regs_) ? regs.vs_alu_gen : 0;
                } else {
                    cached_vs_regs_len_ = 0;
                    cached_vs_alu_gen_ = 0;
                }
                ++dc_const_done_;
            }
        }
        if (ps->info.uses_registers && !rasterizer_discard) {
            const uint32_t count = ps->info.register_count > 0 ? ps->info.register_count : 256u;
            const uint32_t bytes = count * 16;
            const void* ps_regs = replay_ps_regs_ ? static_cast<const void*>(replay_ps_regs_) : &regs.value[reg::SQ_ALU_CONSTANT0_0 >> 2];
            const bool ps_gen_same = bt_cp_opt_ && !replay_ps_regs_ && &regs == cached_env_regs_ &&
                                     cached_ps_alu_gen_ != 0 && regs.ps_alu_gen == cached_ps_alu_gen_ &&
                                     bytes <= cached_ps_regs_len_;
            if (ps_gen_same) {
                ++bt_alu_gen_hits_;
                ++dc_const_skipped_;
                dc_bytes_saved_ += bytes;
            } else if (bytes <= cached_ps_regs_len_ && bytes <= sizeof(cached_ps_regs_) &&
                       std::memcmp(cached_ps_regs_, ps_regs, bytes) == 0) {
                if (bt_cp_opt_ && !replay_ps_regs_ && &regs == cached_env_regs_) cached_ps_alu_gen_ = regs.ps_alu_gen;
                ++dc_const_skipped_;
                dc_bytes_saved_ += bytes;
            } else {
                [e setFragmentBytes:ps_regs length:bytes atIndex:1];
                if (bytes <= sizeof(cached_ps_regs_)) {
                    std::memcpy(cached_ps_regs_, ps_regs, bytes);
                    cached_ps_regs_len_ = bytes;
                    cached_ps_alu_gen_ = (bt_cp_opt_ && !replay_ps_regs_ && &regs == cached_env_regs_) ? regs.ps_alu_gen : 0;
                } else {
                    cached_ps_regs_len_ = 0;
                    cached_ps_alu_gen_ = 0;
                }
                ++dc_const_done_;
            }
        }
        for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
            if (vs->info.texture_mask & (1u << slot)) {
                if (predict && vs_textures[slot].alias) vs_textures[slot].alias->sampled_in_pass = pass_serial_;
                if (bound_vs_tex_[slot] != vs_textures[slot].texture) {
                    [e setVertexTexture:vs_textures[slot].texture atIndex:slot];
                    bound_vs_tex_[slot] = vs_textures[slot].texture;
                    ++dc_tex_done_;
                } else {
                    ++dc_tex_skipped_;
                }
                if (bound_vs_samp_[slot] != vs_textures[slot].sampler) {
                    [e setVertexSamplerState:vs_textures[slot].sampler atIndex:slot];
                    bound_vs_samp_[slot] = vs_textures[slot].sampler;
                    ++dc_tex_done_;
                } else {
                    ++dc_tex_skipped_;
                }
            }
            if ((ps->info.texture_mask & (1u << slot)) && !rasterizer_discard) {
                if (predict && ps_textures[slot].alias) ps_textures[slot].alias->sampled_in_pass = pass_serial_;
                if (bound_ps_tex_[slot] != ps_textures[slot].texture) {
                    [e setFragmentTexture:ps_textures[slot].texture atIndex:slot];
                    bound_ps_tex_[slot] = ps_textures[slot].texture;
                    ++dc_tex_done_;
                } else {
                    ++dc_tex_skipped_;
                }
                if (bound_ps_samp_[slot] != ps_textures[slot].sampler) {
                    [e setFragmentSamplerState:ps_textures[slot].sampler atIndex:slot];
                    bound_ps_samp_[slot] = ps_textures[slot].sampler;
                    ++dc_tex_done_;
                } else {
                    ++dc_tex_skipped_;
                }
            }
        }
    } else {
        [e setVertexBytes:&dc length:sizeof(dc) atIndex:0];
        if (!rasterizer_discard) [e setFragmentBytes:&dc length:sizeof(dc) atIndex:0];
        if (vs->info.uses_registers) {
            const uint32_t count = vs->info.register_count > 0 ? vs->info.register_count : 256u;
            const void* vs_regs = replay_vs_regs_ ? static_cast<const void*>(replay_vs_regs_) : &regs.value[reg::SQ_ALU_CONSTANT0_256 >> 2];
            [e setVertexBytes:vs_regs length:count * 16 atIndex:1];
        }
        if (ps->info.uses_registers && !rasterizer_discard) {
            const uint32_t count = ps->info.register_count > 0 ? ps->info.register_count : 256u;
            const void* ps_regs = replay_ps_regs_ ? static_cast<const void*>(replay_ps_regs_) : &regs.value[reg::SQ_ALU_CONSTANT0_0 >> 2];
            [e setFragmentBytes:ps_regs length:count * 16 atIndex:1];
        }
        for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
            if (vs->info.texture_mask & (1u << slot)) {
                if (predict && vs_textures[slot].alias) vs_textures[slot].alias->sampled_in_pass = pass_serial_;
                [e setVertexTexture:vs_textures[slot].texture atIndex:slot];
                [e setVertexSamplerState:vs_textures[slot].sampler atIndex:slot];
            }
            if ((ps->info.texture_mask & (1u << slot)) && !rasterizer_discard) {
                if (predict && ps_textures[slot].alias) ps_textures[slot].alias->sampled_in_pass = pass_serial_;
                [e setFragmentTexture:ps_textures[slot].texture atIndex:slot];
                [e setFragmentSamplerState:ps_textures[slot].sampler atIndex:slot];
            }
        }
    }

    // Viewport: the Latte transform as is (negative heights flip y, as in Vulkan; MoltenVK passes them on too).
    const float xscale = std::bit_cast<float>(r(reg::PA_CL_VPORT_XSCALE_0));
    const float xoffset = std::bit_cast<float>(r(reg::PA_CL_VPORT_XSCALE_0 + 4));
    const float yscale = std::bit_cast<float>(r(reg::PA_CL_VPORT_XSCALE_0 + 8));
    const float yoffset = std::bit_cast<float>(r(reg::PA_CL_VPORT_XSCALE_0 + 12));
    const float zscale = std::bit_cast<float>(r(reg::PA_CL_VPORT_XSCALE_0 + 16));
    const float zoffset = std::bit_cast<float>(r(reg::PA_CL_VPORT_XSCALE_0 + 20));
    MTLViewport vp;
    vp.originX = (xoffset - xscale) * pass_scale_x;
    vp.width = 2.0f * xscale * pass_scale_x;
    const NSUInteger band_y = atlas_pass_ ? pass_targets_.depth->shadow_band * pass_height_ : 0;
    vp.originY = static_cast<double>((yoffset - yscale) * pass_scale_y) + band_y;
    vp.height = 2.0f * yscale * pass_scale_y;
    if (vp.width <= 0.0) {
        vp.originX += vp.width;
        vp.width = std::max(-vp.width, 1.0);
    }
    if (vs_env.clip_space_dx) {
        vp.znear = zoffset;
        vp.zfar = zoffset + zscale;
    } else {
        vp.znear = zoffset - zscale;
        vp.zfar = zoffset + zscale;
    }
    vp.znear = std::clamp(vp.znear, 0.0, 1.0);
    vp.zfar = std::clamp(vp.zfar, 0.0, 1.0);
    if (std::memcmp(&vp, &state_.viewport, sizeof(vp)) != 0 || !state_.valid) {
        [e setViewport:vp];
        state_.viewport = vp;
    }
    const uint32_t tl = r(reg::PA_SC_GENERIC_SCISSOR_TL), br = r(reg::PA_SC_GENERIC_SCISSOR_TL + 4);
    const uint32_t vtl = r(reg::PA_SC_VPORT_SCISSOR_0_TL), vbr = r(reg::PA_SC_VPORT_SCISSOR_0_TL + 4);
    int32_t x0 = std::max<int32_t>(tl & 0x7FFF, vtl & 0x7FFF), y0 = std::max<int32_t>((tl >> 16) & 0x7FFF, (vtl >> 16) & 0x7FFF);
    int32_t x1 = std::min<int32_t>(br & 0x7FFF, vbr & 0x7FFF), y1 = std::min<int32_t>((br >> 16) & 0x7FFF, (vbr >> 16) & 0x7FFF);
    const auto edge = [&](int32_t v, float s) { return static_cast<int32_t>(std::ceil(v * s - 0.5f)); };
    x0 = std::clamp<int32_t>(edge(x0, pass_scale_x), 0, static_cast<int32_t>(pass_width_));
    y0 = std::clamp<int32_t>(edge(y0, pass_scale_y), 0, static_cast<int32_t>(pass_height_));
    x1 = std::clamp<int32_t>(edge(x1, pass_scale_x), x0, static_cast<int32_t>(pass_width_));
    y1 = std::clamp<int32_t>(edge(y1, pass_scale_y), y0, static_cast<int32_t>(pass_height_));
    if (x1 <= x0 || y1 <= y0) return; // nothing inside: Metal takes no empty scissor
    const MTLScissorRect sc{static_cast<NSUInteger>(x0), static_cast<NSUInteger>(y0) + band_y, static_cast<NSUInteger>(x1 - x0),
                            static_cast<NSUInteger>(y1 - y0)};
    if (std::memcmp(&sc, &state_.scissor, sizeof(sc)) != 0 || !state_.valid) {
        [e setScissorRect:sc];
        state_.scissor = sc;
    }
    state_.valid = true;

    const uint32_t mode = r(reg::PA_SU_SC_MODE_CNTL);
    const bool cull_front = mode & 1, cull_back = mode & 2;
    if (cull_front && cull_back && topology_class == 2) return; // everything culled
    static const bool no_cull = std::getenv("NFS_METAL_NO_CULL") != nullptr;
    static const bool flip_winding = std::getenv("NFS_METAL_FLIP_WINDING") != nullptr;
    const MTLCullMode cull = no_cull ? MTLCullModeNone : cull_front ? MTLCullModeFront : cull_back ? MTLCullModeBack : MTLCullModeNone;
    if (state_.cull != static_cast<int>(cull)) {
        [e setCullMode:cull];
        state_.cull = static_cast<int>(cull);
    }
    const MTLWinding winding = (((mode >> 2) & 1) != 0) != flip_winding ? MTLWindingClockwise : MTLWindingCounterClockwise;
    if (state_.winding != static_cast<int>(winding)) {
        [e setFrontFacingWinding:winding];
        state_.winding = static_cast<int>(winding);
    }
    const MTLTriangleFillMode fill =
        ((mode >> 3) & 3) && ((mode >> 5) & 7) == 1 ? MTLTriangleFillModeLines : MTLTriangleFillModeFill;
    if (state_.fill != static_cast<int>(fill)) {
        [e setTriangleFillMode:fill];
        state_.fill = static_cast<int>(fill);
    }
    const uint32_t clip = r(reg::PA_CL_CLIP_CNTL);
    const MTLDepthClipMode clip_mode = ((clip >> 26) & 3) == 3 ? MTLDepthClipModeClamp : MTLDepthClipModeClip;
    if (state_.clip != static_cast<int>(clip_mode)) {
        [e setDepthClipMode:clip_mode];
        state_.clip = static_cast<int>(clip_mode);
    }
    float bias[3] = {0, 0, 0};
    if ((mode >> 11) & 1) {
        bias[0] = std::bit_cast<float>(r(reg::PA_SU_POLY_OFFSET_FRONT_SCALE + 4));
        bias[1] = std::bit_cast<float>(r(reg::PA_SU_POLY_OFFSET_FRONT_SCALE)) / 16.0f;
        bias[2] = std::bit_cast<float>(r(reg::PA_SU_POLY_OFFSET_CLAMP));
    }
    if (std::memcmp(bias, state_.bias, sizeof(bias)) != 0) {
        [e setDepthBias:bias[0] slopeScale:bias[1] clamp:bias[2]];
        std::memcpy(state_.bias, bias, sizeof(bias));
    }
    const float blend[4] = {std::bit_cast<float>(r(reg::CB_BLEND_RED)), std::bit_cast<float>(r(reg::CB_BLEND_RED + 4)),
                            std::bit_cast<float>(r(reg::CB_BLEND_RED + 8)), std::bit_cast<float>(r(reg::CB_BLEND_RED + 12))};
    if (std::memcmp(blend, state_.blend, sizeof(blend)) != 0) {
        [e setBlendColorRed:blend[0] green:blend[1] blue:blend[2] alpha:blend[3]];
        std::memcpy(state_.blend, blend, sizeof(blend));
    }
    const bool stencil_aspect = depth != nullptr && has_stencil(depth->texture.pixelFormat);
    const bool backface = (depth_control >> 7) & 1;
    const uint32_t ref = r(reg::DB_STENCILREFMASK), ref_bf = backface ? r(reg::DB_STENCILREFMASK_BF) : ref;
    id<MTLDepthStencilState> dss = depth_stencil(depth_control, depth != nullptr, stencil_aspect, ref, ref_bf);
    if (dss != bound_dss_) {
        [e setDepthStencilState:dss];
        bound_dss_ = dss;
    }
    if (stencil_aspect) {
        const int64_t sr = int64_t{ref & 0xFF} << 8 | (ref_bf & 0xFF);
        if (state_.stencil_ref != sr) {
            [e setStencilFrontReferenceValue:ref & 0xFF backReferenceValue:ref_bf & 0xFF];
            state_.stencil_ref = sr;
        }
    }

    if (tape24_ && !stream_out && !tape24_->failed && reuse26_) {
        // Never detach a draw from a mixed or predicted wider pass.
        if (omit26_ != pass26(logical)) tape24_->fail(2);
        else if (omit26_) ++omitted26_[omit26_];
    }
    if (tape24_ && !stream_out && !tape24_->failed && !omit26_) {
        auto& p = *tape24_;
        const double start = stats23_ ? now_seconds() : 0;
        p.ops.emplace_back(Op24::Draw, unsigned(p.draws.size()));
        auto& b = p.draws.emplace_back();
        b.pipe = pipe;
        b.depth = dss;
        b.indices = index_buffer;
        b.offset = index_offset;
        b.topology = topology;
        b.state = state_;
        b.instances = instances;
        b.count = indexed ? index_count : d.count;
        b.record = unsigned(recs_[rec_cur_].draws.size()) - 1;
        b.discard = rasterizer_discard;
        // Match the original guest quad before using the converted Metal index count.
        if (d.count == 4 && colors[0] && !depth && (mips30_ || filters30_ || mask30_))
            b.effect30 = effect30(colors[0]->address, colors[0]->pitch, colors[0]->height);
        b.depthAddr = depth ? depth->address : 0;
        b.solar34 = solar34;
        b.shadowCaster = !colors[0] && depth && casterMap32(depth->address) && depth->pitch == 1024 && depth->height == 1024;
        std::memcpy(b.tail, &dc.base_vertex, sizeof b.tail);
        if (indexed) {
            auto& chunk = chunks_[current_chunk_];
            if (chunk.buffer != index_buffer) p.fail(3);
            if (!chunk.lease) chunk.lease = std::make_shared<int>(0);
            if (p.leases.empty() || p.leases.back() != chunk.lease) p.leases.push_back(chunk.lease);
        }
        b.first = unsigned(p.uses.size());
        auto use = [&](const abi::Buffer& v, unsigned slot) {
            if (v.size) p.uses.push_back({v,slot});
        };
        for (unsigned k = 0; k < 16; ++k) {
            if (vs->info.vb_extent[k]) use(dc.vb[k],64+k);
            if (vs->info.constant_bank_mask & (1u<<k)) use(dc.vs_cb[k],k);
            if (ps->info.constant_bank_mask & (1u<<k)) use(dc.ps_cb[k],16+k);
            if (vs->info.buffer_mask & (1u<<k)) use(dc.vs_buf[k],32+k);
            if (ps->info.buffer_mask & (1u<<k)) use(dc.ps_buf[k],48+k);
        }
        b.last = unsigned(p.uses.size());
        b.tex = unsigned(p.textures.size());
        for (unsigned k = 0; k < abi::kTextureSlots; ++k) {
            if (vs->info.texture_mask & (1u<<k))
                p.textures.push_back({vs_textures[k].texture, vs_textures[k].sampler, k});
            if (!rasterizer_discard && (ps->info.texture_mask & (1u<<k)))
                p.textures.push_back({ps_textures[k].texture, ps_textures[k].sampler, 32+k});
        }
        b.endTex = unsigned(p.textures.size());
        if (strips33_ && !stream_out && !rasterizer_discard && depth && depth->address==0xf58e0000 &&
            instances==1 && d.source==Draw::kAuto && r(reg::VGT_PRIMITIVE_TYPE)==6 &&
            dc.vb[0].stride==28 && d.count>=4 && d.count<=4096 &&
            (colorStrip33(vs->glsl_hash,ps->glsl_hash) || depthStrip33(vs->glsl_hash,ps->glsl_hash))){
            if(stripTick33_!=epoch30_){stripTick33_=epoch30_;strips33data_.clear();}
            const uint64_t off=uint64_t{dc.base_vertex}*28;
            const uint64_t addr=uint64_t{r(kResourceBase+resource::kVsAttrib*resource::kWords*4)}+off;
            const unsigned size=d.count*28;
            if(strips33data_.size()<32 && off+size<=dc.vb[0].size && addr+size<=0x100000000ull &&
               guest_memory_committed(uint32_t(addr),size)){
                const auto* v=reinterpret_cast<const uint8_t*>(guest_pointer(uint32_t(addr)));
                strips33data_.push_back({unsigned(p.draws.size()-1),uint32_t(addr),std::vector<uint8_t>(v,v+size)});
            }
        }
        if (kind4 != Sprites4::None && dense4 && !rasterizer_discard &&
            (kind4==Sprites4::Probe ? r(reg::VGT_PRIMITIVE_TYPE)==1 : convert==Convert::kQuads)) {
            const unsigned count4 = kind4==Sprites4::Probe ? d.count : d.count & ~3u;
            const auto& vb4=dc.vb[0];
            const uint64_t offset4=uint64_t{dc.base_vertex}*vb4.stride;
            const uint64_t start4=uint64_t{r(kResourceBase + resource::kVsAttrib*resource::kWords*4)}+offset4;
            if (count4 && offset4+count4*vb4.stride<=vb4.size && start4+count4*vb4.stride<=0x100000000ull &&
                guest_memory_committed(uint32_t(start4),count4*vb4.stride))
                sprites4_.record(epoch30_,unsigned(p.draws.size()-1),kind4,vs->glsl_hash,colors[0]->address,
                         vb4.stride,dc.base_vertex,count4,guest_pointer(uint32_t(start4)),
                         &regs.value[reg::SQ_ALU_CONSTANT0_256 >> 2]);
        }
        for (int k = 0; k < 2; ++k) {
            const auto* s = k ? ps : vs;
            b.shader[k] = s->glsl_hash;
            if (!s->info.uses_registers || (k && rasterizer_discard)) continue;
            const auto* data = reinterpret_cast<const uint8_t*>(&regs.value[
                (k ? reg::SQ_ALU_CONSTANT0_0 : reg::SQ_ALU_CONSTANT0_256) >> 2]);
            b.off[k] = unsigned(p.regs.size());
            b.len[k] = 16 * (s->info.register_count ? s->info.register_count : 256u);
            p.regs.insert(p.regs.end(), data, data + b.len[k]);
        }
        if (p.draws.size() > 16000 || p.regs.size() > (16u<<20)) p.fail(4);
        if (stats23_) report24_.capture += (now_seconds()-start)*1000;
    }
    if (indexed) {
        [e drawIndexedPrimitives:topology
                      indexCount:index_count
                       indexType:MTLIndexTypeUInt32
                     indexBuffer:index_buffer
               indexBufferOffset:index_offset
                   instanceCount:instances];
    } else {
        [e drawPrimitives:topology vertexStart:0 vertexCount:d.count instanceCount:instances];
    }
    if (stream_out) stream_out_pending_ = true;
    if (stream_out && async24_) streamDirty24_ = true;

    const uint64_t now = ++events_;
    if (trace_replay_frame()) {
        std::fprintf(stderr, "r60draw %s serial=%llu vs=%016llx ps=%016llx rt=%08x mask=%x z=%08x dc=%x count=%u\n",
                     replaying_ ? "replay" : "real", (unsigned long long)now, (unsigned long long)vs->glsl_hash,
                     (unsigned long long)ps->glsl_hash, colors[0] ? colors[0]->address : 0u, target_mask,
                     depth ? depth->address : 0u, depth_control, d.count);
    }
    for (uint32_t i = 0; i < color_count; ++i) {
        if (colors[i] && ((target_mask >> (4 * i)) & 0xF) != 0) {
            colors[i]->ever_drawn = true;
            colors[i]->written = now;
            note_written(colors[i]);
        }
    }
    if (depth_views_) {
        if (draw_writes_depth && depth != nullptr && depth == pass_targets_.depth) pass_depth_written_ = true;
        if (samples_depth_target(pass_targets_.depth)) pass_depth_sampled_ = true;
    }
    if (depth && (depth_views_ ? draw_writes_depth : (((depth_control >> 2) & 1) || (stencil_aspect && (depth_control & 1))))) {
        depth->ever_drawn = true;
        depth->written = now;
    }
}

