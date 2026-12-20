    // --------------------------------------------------------------- textures
    void mark_textures_dirty(uint32_t address, uint64_t end) {
        for_pages(address, end, [&](uint32_t page) {
            const auto it = texture_pages_.find(page);
            if (it == texture_pages_.end()) return;
            for (Texture* t : it->second) {
                for (const auto& range : t->memory) {
                    if (range[0] < end && range[1] > address) t->dirty = true;
                }
            }
        });
    }
    template <typename F>
    void for_pages(uint32_t address, uint64_t end, F f) {
        if (end - address > (256u << 20)) { // huge: everything
            for (auto& [page, list] : texture_pages_) f(page);
            return;
        }
        for (uint64_t page = address >> 16; page <= (end - 1) >> 16; ++page) f(static_cast<uint32_t>(page));
    }

    void create_texture_image(Texture& t, float scale_x, float scale_y) {
        const Resource r = decode_resource(t.words.data());
        const vk::FormatInfo f = vk::color_format(r.format);
        const MTLPixelFormat pf = metal_format(f.format);
        t.scale_x = scale_x;
        t.scale_y = scale_y;
        const MTLTextureType type = texture_type(r.dim);
        MTLTextureDescriptor* d = [MTLTextureDescriptor new];
        d.textureType = type;
        d.pixelFormat = pf;
        d.width = scaled(r.width, scale_x);
        d.height = type == MTLTextureType1D || type == MTLTextureType1DArray ? 1 : scaled(r.height, scale_y);
        d.depth = type == MTLTextureType3D ? r.depth : 1;
        d.arrayLength = type == MTLTextureType2DArray || type == MTLTextureType1DArray ? r.depth : 1;
        d.mipmapLevelCount = type == MTLTextureType1D || type == MTLTextureType1DArray ? 1 : r.last_level + 1;
        if (type == MTLTextureTypeCube) {
            d.arrayLength = 1;
            d.height = d.width = std::max(d.width, d.height);
        }
        d.usage = MTLTextureUsageShaderRead | MTLTextureUsagePixelFormatView;
        d.storageMode = MTLStorageModePrivate;
        t.texture = [device_ newTextureWithDescriptor:d];
        if (t.texture == nil) {
            t.view = nil;
            return;
        }
        const uint32_t levels = static_cast<uint32_t>(t.texture.mipmapLevelCount);
        const uint32_t base_level = std::min(std::min(r.base_level, r.last_level), levels - 1);
        const uint32_t layers = type == MTLTextureTypeCube ? 6 : static_cast<uint32_t>(t.texture.arrayLength);
        uint32_t first = std::min(r.first_slice, layers - 1);
        uint32_t count = std::min(r.last_slice, layers - 1) - first + 1;
        if (type == MTLTextureTypeCube) {
            first = 0;
            count = 6;
        } else if (type != MTLTextureType2DArray && type != MTLTextureType1DArray) {
            first = 0;
            count = 1;
        }
        t.view = [t.texture newTextureViewWithPixelFormat:pf
                                              textureType:type
                                                   levels:NSMakeRange(base_level, levels - base_level)
                                                   slices:NSMakeRange(first, count)
                                                  swizzle:MTLTextureSwizzleChannelsMake(
                                                              swizzle_of(f, r.sel[0]), swizzle_of(f, r.sel[1]),
                                                              swizzle_of(f, r.sel[2]), swizzle_of(f, r.sel[3]))];
        if (t.view == nil) t.view = t.texture;
    }

    Texture* texture(const uint32_t words[7]) {
        uint64_t key = fnv(words, 28);
        auto& entry = textures_[key];
        if (!entry) {
            const Resource r = decode_resource(words);
            const vk::FormatInfo f = vk::color_format(r.format);
            if (metal_format(f.format) == MTLPixelFormatInvalid) {
                report_once("unsupported texture format", r.format);
                textures_.erase(key);
                return nullptr;
            }
            auto t = std::make_unique<Texture>();
            std::copy(words, words + 7, t->words.begin());
            create_texture_image(*t, 1, 1);
            if (t->texture == nil) {
                report_once("texture could not be created, format", r.format);
                textures_.erase(key);
                return nullptr;
            }
            const gx2::Surface s = surface_of(r);
            t->memory[0][0] = s.image;
            t->memory[0][1] = s.image + s.image_size;
            t->memory[1][0] = s.mipmaps;
            t->memory[1][1] = s.mip_levels > 1 ? uint32_t{s.mipmaps} + s.mipmap_size : uint32_t{s.mipmaps};
            for (uint32_t level = 0; level < std::min(r.last_level + 1, 14u); ++level) {
                uint32_t address = level == 0 ? uint32_t{s.image}
                                              : s.mipmaps + (level > 1 ? uint32_t{s.mip_level_offset[level - 1]} : 0u);
                if (gx2::is_macro_tiled(r.tile_mode)) address &= ~0x700u;
                t->level_address[level] = address;
            }
            for (const auto& range : t->memory) {
                if (range[1] > range[0]) {
                    for (uint64_t page = range[0] >> 16; page <= (uint64_t{range[1]} - 1) >> 16; ++page) {
                        texture_pages_[static_cast<uint32_t>(page)].push_back(t.get());
                    }
                }
            }
            entry = std::move(t);
        }
        load_texture(*entry);
        entry->used_cb = submitted_ + 1; // (bound, or copied into, by the command buffer being encoded)
        return entry.get();
    }

    // Render targets at the texture's address written after the CPU last wrote it hold its contents (level 0;
    // same pixel format only for now).
    bool load_texture_from_targets(Texture& t) {
        const Resource r = decode_resource(t.words.data());
        const vk::FormatInfo f = vk::color_format(r.format);
        const MTLPixelFormat want = metal_format(f.format);
        // Level 0's target: the newest at the address; one of the texture's own format drawn later wins.
        Target* src = find_target(t.level_address[0], 0, false);
        if (src == nullptr || src->written <= src->overwritten) return false;
        if (src->texture.pixelFormat != want) {
            if (Target* same = find_target(t.level_address[0], r.format, false);
                same != nullptr && same->written > same->overwritten && same->texture.pixelFormat == want) {
                src = same;
            } else if (vk::color_format(src->format).bytes != f.bytes || f.compressed) {
                report_once("texture over a render target of another size per pixel, fmt", r.format);
                return false;
            }
        }
        if (skip_drc_) src->drc_observed = true;
        const float sx = src->scale_x, sy = src->scale_y;
        // Sampled in place when the target is the texture's exact size (one 2D level): in command order a draw then
        // sees what a copy made now would hold, without the copy and without ending the pass.
        static const bool no_alias = std::getenv("NFS_METAL_NO_ALIAS") != nullptr; // (A/B: within run-to-run noise)
        const bool drawn_now = std::find(draw_colors_.begin(), draw_colors_.end(), src) != draw_colors_.end() ||
                               draw_depth_ == src; // (the draw renders into it: a copy, as the title's snapshot)
        if (!no_alias && !drawn_now && (r.dim == gx2::kDim2D || r.dim == gx2::kDim2DMsaa) && r.last_level == 0 && r.base_level == 0 &&
            src->texture.width == scaled(r.width, sx) && src->texture.height == scaled(r.height, sy)) {
            const MTLTextureSwizzleChannels sw = MTLTextureSwizzleChannelsMake(
                swizzle_of(f, r.sel[0]), swizzle_of(f, r.sel[1]), swizzle_of(f, r.sel[2]), swizzle_of(f, r.sel[3]));
            const uint32_t key = 0x80000000u | static_cast<uint32_t>(want) << 12 | sw.red << 9 | sw.green << 6 | sw.blue << 3 | sw.alpha;
            if (want != src->texture.pixelFormat && !(src->texture.usage & MTLTextureUsagePixelFormatView)) {
                flush_clear(src);
                with_pfv(*src, want);
            }
            auto& v = src->views[key];
            if (v == nil) {
                v = [src->texture newTextureViewWithPixelFormat:want
                                                    textureType:MTLTextureType2D
                                                         levels:NSMakeRange(0, 1)
                                                         slices:NSMakeRange(0, 1)
                                                        swizzle:sw];
            }
            if (v != nil) {
                flush_clear(src);
                t.direct = v;
                t.direct_root = src->texture;
                t.alias = true;
                t.source = src;
                t.scale_x = sx;
                t.scale_y = sy;
                t.loaded = ++events_;
                t.dirty = false;
                return true;
            }
        }
        if (static const bool trace = std::getenv("NFS_METAL_TRACE_COPYTEX") != nullptr; trace) {
            static std::vector<uint64_t> seen;
            const uint64_t k = uint64_t{r.width} << 48 | uint64_t{r.height} << 32 | src->pitch << 16 | src->height ^ (r.dim << 4) ^ r.last_level ^ (drawn_now ? 0x8000 : 0);
            if (std::find(seen.begin(), seen.end(), k) == seen.end() && seen.size() < 60) {
                seen.push_back(k);
                std::fprintf(stderr, "copytex %08X tex %ux%u dim %u levels %u base %u fmt %03X | target %ux%u (img %ux%u) fmt %03X scale %g %s%c",
                             t.level_address[0], r.width, r.height, r.dim, r.last_level + 1, r.base_level, r.format, src->pitch,
                             src->height, (unsigned)src->texture.width, (unsigned)src->texture.height, src->format, (double)sx,
                             drawn_now ? "DRAWN-NOW" : "", 10);
            }
        }
        if (t.alias) {
            t.alias = false;
            t.direct = nil;
            t.direct_root = nil;
            t.loaded = 0;
        }
        if (t.scale_x != sx || t.scale_y != sy || t.texture == nil) create_texture_image(t, sx, sy);
        if (t.texture == nil) return false;
        // Every (level, slice) of a cube or array texture from the target the title rendered it to: slice k of
        // level m lies k slice sizes past the level's address (gpu/vulkan/textures.cpp).
        const MTLTextureType type = t.texture.textureType;
        const bool layered = type == MTLTextureTypeCube || type == MTLTextureType2DArray;
        const uint32_t layers = type == MTLTextureTypeCube ? 6u : layered ? static_cast<uint32_t>(t.texture.arrayLength) : 1u;
        const uint32_t levels = std::min<uint32_t>(std::min(r.last_level + 1, 14u), static_cast<uint32_t>(t.texture.mipmapLevelCount));
        struct Copy {
            Target* from;
            uint32_t level, layer;
        };
        std::vector<Copy> copies;
        uint64_t newest = 0;
        for (uint32_t level = 0; level < levels; ++level) {
            Target* base = level == 0 ? src : find_target(t.level_address[level], 0, false);
            if (base != nullptr && (base->written <= base->overwritten || vk::color_format(base->format).bytes != f.bytes ||
                                    base->scale_x != sx || base->scale_y != sy)) {
                base = nullptr;
            }
            if (base == nullptr) {
                if (level == 0) return false;
                continue;
            }
            const uint64_t slice_bytes = uint64_t{base->pitch} * base->height * vk::color_format(base->format).bytes;
            for (uint32_t layer = 0; layer < layers; ++layer) {
                Target* from = base;
                if (layer > 0) {
                    from = find_target(static_cast<uint32_t>(t.level_address[level] + layer * slice_bytes), 0, false);
                    if (from && (from->written <= from->overwritten || vk::color_format(from->format).bytes != f.bytes ||
                                 from->scale_x != sx || from->scale_y != sy)) {
                        from = nullptr;
                    }
                }
                if (from == nullptr) continue;
                if (skip_drc_) from->drc_observed = true;
                if (cube_interval_ >= 2 && type == MTLTextureTypeCube && !from->cube_face) {
                    from->cube_face = true;
                    cube_discovery_frame_ = frame_number_;
                }
                copies.push_back({from, level, layer});
                newest = std::max(newest, from->written);
            }
        }
        if (t.source == src && t.loaded >= newest) return true;
        static const bool all_slices = std::getenv("NFS_METAL_COPY_CHANGED_SLICES") == nullptr; // opt-in: no measured win
        if (t.slice_image != t.texture || t.slice_from.size() != size_t{levels} * layers) {
            t.slice_from.assign(size_t{levels} * layers, {nullptr, 0});
            t.slice_image = t.texture;
        }
        if (gpu1080_fast_cube_ && !tape24_ && (layered || levels > 1)) {
            bool any_missing_level = false;
            if (layered && levels > 1) {
                for (uint32_t level = 1; level < levels && !any_missing_level; ++level) {
                    any_missing_level = std::none_of(copies.begin(), copies.end(),
                                                     [&](const Copy& c) { return c.level == level; });
                }
            }
            std::vector<Copy> changed_base, changed_mips, all_mips;
            changed_base.reserve(copies.size());
            changed_mips.reserve(copies.size());
            all_mips.reserve(copies.size());
            for (const Copy& c : copies) {
                if (c.level > 0) all_mips.push_back(c);
                const auto& e = t.slice_from[size_t{c.level} * layers + c.layer];
                const bool unchanged = (e.first == c.from && e.second == c.from->written && !c.from->pending_clear);
                if (unchanged) {
                    ++gpu1080_fc_slices_skipped_;
                    continue;
                }
                if (c.level == 0) changed_base.push_back(c);
                else changed_mips.push_back(c);
            }
            const bool need_mipgen = layered && levels > 1 && any_missing_level && !changed_base.empty();
            if (layered && levels > 1 && any_missing_level && changed_base.empty() && !changed_mips.empty()) {
                ++gpu1080_fc_mipgen_skipped_;
            }
            id<MTLBlitCommandEncoder> blit = nil;
            bool counted = false;
            const auto emit_slice = [&](const Copy& c) {
                id<MTLTexture> from = view_as(*c.from, want);
                if (from == nil) return;
                const uint32_t width = std::min<uint32_t>({scaled(std::max(1u, r.width >> c.level), sx),
                                                           std::max<uint32_t>(1, static_cast<uint32_t>(t.texture.width) >> c.level),
                                                           static_cast<uint32_t>(from.width)});
                const uint32_t height = std::min<uint32_t>({scaled(std::max(1u, r.height >> c.level), sy),
                                                            std::max<uint32_t>(1, static_cast<uint32_t>(t.texture.height) >> c.level),
                                                            static_cast<uint32_t>(from.height)});
                t.slice_from[size_t{c.level} * layers + c.layer] = {c.from, c.from->written};
                blit = blit_encoder("texture from target");
                if (!counted) {
                    ++copytex_counts_[t.level_address[0]];
                    counted = true;
                }
                [blit copyFromTexture:from
                          sourceSlice:0
                          sourceLevel:0
                         sourceOrigin:MTLOriginMake(0, 0, 0)
                           sourceSize:MTLSizeMake(width, height, 1)
                            toTexture:t.texture
                     destinationSlice:c.layer
                     destinationLevel:c.level
                    destinationOrigin:MTLOriginMake(0, 0, 0)];
                ++gpu1080_fc_slices_copied_;
            };
            for (const Copy& c : changed_base) flush_clear(c.from);
            if (need_mipgen) {
                for (const Copy& c : all_mips) flush_clear(c.from);
            } else {
                for (const Copy& c : changed_mips) flush_clear(c.from);
            }
            for (const Copy& c : changed_base) emit_slice(c);
            if (need_mipgen && blit != nil) {
                [blit generateMipmapsForTexture:t.texture];
                ++gpu1080_fc_mipgen_done_;
                for (const Copy& c : all_mips) emit_slice(c);
            } else {
                for (const Copy& c : changed_mips) emit_slice(c);
            }
            t.source = src;
            t.loaded = ++events_;
            t.dirty = false;
            return true;
        }
        // The destination is a private sampled cube. Never assume that its
        // contents survived G. Prime every level on the first refresh per tape.
        // A partial chain may generate mips, invalidating all non-base stamps.
        const bool cube30 = slices30_ && all_slices && tape24_ && type == MTLTextureTypeCube &&
            t.level_address[0] == 0xf5cc0000 && r.width == 256 && r.height == 256 &&
            copies.size() >= 6 && copies[5].level == 0;
        const bool intact30 = cube30 && copies.size() == size_t{levels} * layers;
        bool complete30 = cube30;
        if (cube30) {
            slicesSeen30_ += copies.size();
            if (t.cubeEpoch30 == epoch30_ && t.cubeLoad30 == t.loaded && t.source == src && !t.dirty) {
                std::erase_if(copies, [&](const Copy& c) {
                    // For partial chains retain all higher levels and at least
                    // one base blit, so the original mip generation still fires.
                    if (c.level && (!intact30 || !t.cubeWhole30)) return false;
                    if (!intact30 && !c.level && c.layer == 0) return false;
                    const auto& e = t.slice_from[size_t{c.level} * layers + c.layer];
                    if (e.first != c.from || e.second != c.from->written || c.from->pending_clear) return false;
                    ++slicesCut30_;
                    slicePixels30_ += uint64_t{std::max(1u, 256u >> c.level)} * std::max(1u, 256u >> c.level);
                    return true;
                });
            }
        }
        if (slices30_) t.cubeEpoch30 = 0;
        if (!all_slices) {
            std::erase_if(copies, [&](const Copy& c) {
                const auto& e = t.slice_from[size_t{c.level} * layers + c.layer];
                return e.first == c.from && e.second == c.from->written && !c.from->pending_clear;
            });
        }
        id<MTLBlitCommandEncoder> blit = nil;
        for (const Copy& c : copies) {
            flush_clear(c.from);
        }
        for (const Copy& c : copies) {
            id<MTLTexture> from = view_as(*c.from, want);
            if (from == nil) { complete30 = false; continue; }
            const uint32_t width = std::min<uint32_t>({scaled(std::max(1u, r.width >> c.level), sx),
                                                       std::max<uint32_t>(1, static_cast<uint32_t>(t.texture.width) >> c.level),
                                                       static_cast<uint32_t>(from.width)});
            const uint32_t height = std::min<uint32_t>({scaled(std::max(1u, r.height >> c.level), sy),
                                                        std::max<uint32_t>(1, static_cast<uint32_t>(t.texture.height) >> c.level),
                                                        static_cast<uint32_t>(from.height)});
            t.slice_from[size_t{c.level} * layers + c.layer] = {c.from, c.from->written};
            if (blit == nil) {
                blit = blit_encoder("texture from target");
                ++copytex_counts_[t.level_address[0]];
            }
        if (tape24_) {
                const bool stable = pruneCopies_ && probes26_ && type == MTLTextureTypeCube &&
                    !c.level && c.layer < 6 && width == 256 && height == 256 &&
                    t.level_address[0] == 0xf5cc0000 && producer26(c.from) == 2 &&
                    c.from->address == 0xf5cc0000u + c.layer * 0x40000u;
                if (stable && tape24_->repeatedFace(from, t.texture, c.layer, width, height)) {
                    ++savedCopies_;
                } else {
                    if (!stable && !c.level && type == MTLTextureTypeCube) tape24_->baseCopy = {};
                    tape24_->copy(Op24::Rect, from, t.texture, width, height, 0, 0, c.layer, c.level);
                }
            }
            [blit copyFromTexture:from
                      sourceSlice:0
                      sourceLevel:0
                     sourceOrigin:MTLOriginMake(0, 0, 0)
                       sourceSize:MTLSizeMake(width, height, 1)
                        toTexture:t.texture
                 destinationSlice:c.layer
                 destinationLevel:c.level
                destinationOrigin:MTLOriginMake(0, 0, 0)];
        }
        // Levels no target holds: filtered down from level 0 (the Vulkan renderer filters from the level above).
        if (layered && levels > 1 && blit != nil && !intact30) {
            bool missing = false;
            for (uint32_t level = 1; level < levels && !missing; ++level) {
                missing = std::none_of(copies.begin(), copies.end(), [&](const Copy& c) { return c.level == level; });
            }
            if (missing && tape24_) tape24_->copy(Op24::Mips, t.texture, nil);
            if (missing) [blit generateMipmapsForTexture:t.texture];
        }
        if (static const bool trace = std::getenv("NFS_METAL_TRACE_CUBE") != nullptr; trace && layered) {
            static std::vector<uint32_t> seen;
            if (std::find(seen.begin(), seen.end(), t.level_address[0]) == seen.end()) {
                seen.push_back(t.level_address[0]);
                std::fprintf(stderr, "ttt2: gpu: layered texture %08X %ux%u x%u, %u levels: %zu (level, slice) copies (Metal)%c",
                             t.level_address[0], r.width, r.height, layers, levels, copies.size(), 10);
            }
        }
        if (complete30 && blit) {
            t.cubeEpoch30 = epoch30_;
            t.cubeLoad30 = events_ + 1;
            t.cubeWhole30 = intact30;
        }
        t.source = src;
        t.loaded = ++events_;
        t.dirty = false;
        return true;
    }

    bool bind_shadow_atlas(Texture& t, const Resource& r, Target* const* bands, uint32_t count) {
        if (count != 3 || r.dim != gx2::kDim2D || r.width != 1024 || r.height != 3072 ||
            r.base_level != 0 || r.last_level != 0 || vk::color_format(r.format).format != VK_FORMAT_R16_UNORM) return false;
        for (uint32_t i = 0; i < count; ++i) {
            const Target* b = bands[i];
            if (b == draw_depth_ || b->copy_peer || b->written <= b->overwritten ||
                b->texture.pixelFormat != MTLPixelFormatDepth16Unorm || b->scale_x != 1 || b->scale_y != 1 ||
                b->pitch != 1024 || b->height != 1024 || (shadow_atlas_ && b->shadow_band != int(i))) return false;
        }
        if (shadow_atlas_ == nil) {
            MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth16Unorm
                                                                                         width:1024 height:3072 mipmapped:NO];
            d.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead | MTLTextureUsagePixelFormatView;
            d.storageMode = MTLStorageModePrivate;
            shadow_atlas_ = [device_ newTextureWithDescriptor:d];
            if (shadow_atlas_ == nil) return false;
            for (uint32_t i = 0; i < count; ++i) bands[i]->shadow_band = int(i);
        }
        const auto f = vk::color_format(r.format);
        const auto sw = MTLTextureSwizzleChannelsMake(swizzle_of(f, r.sel[0]), swizzle_of(f, r.sel[1]),
                                                       swizzle_of(f, r.sel[2]), swizzle_of(f, r.sel[3]));
        const uint32_t key = 0x20000000u | sw.red << 9 | sw.green << 6 | sw.blue << 3 | sw.alpha;
        auto& v = bands[0]->views[key];
        if (v == nil) v = [shadow_atlas_ newTextureViewWithPixelFormat:MTLPixelFormatDepth16Unorm textureType:MTLTextureType2D
                                                               levels:NSMakeRange(0, 1) slices:NSMakeRange(0, 1) swizzle:sw];
        if (v == nil) return false;
        if (atlas_pass_) end_pass("shadow atlas read");
        uint64_t newest = 0;
        for (uint32_t i = 0; i < count; ++i) {
            move_band(*bands[i], true);
            newest = std::max(newest, bands[i]->written);
        }
        // Rebinding an unchanged stack is a cache hit in the staging path. The guest invalidation
        // heuristic uses events_ as a clock, so a read-only hit must not advance it.
        if (t.alias && t.direct == v && t.source == bands[0] && t.loaded >= newest) return true;
        t.direct = v;
        t.direct_root = shadow_atlas_;
        t.alias = true;
        t.source = bands[0];
        t.scale_x = t.scale_y = 1;
        t.loaded = ++events_;
        t.dirty = false;
        return true;
    }

    void load_texture(Texture& t) {
        const Resource r = decode_resource(t.words.data());
        const uint32_t hw = r.format & 0x3F;
        if (hw == fmt::k8_24 || hw == fmt::k8_24Float || hw == fmt::k32Float || hw == fmt::k16 ||
            hw == fmt::kX24_8_32Float) {
            const uint32_t depth_address = gx2::is_macro_tiled(r.tile_mode) ? r.base & ~0x700u : r.base;
            if (Target* src = find_target(depth_address, 0, true); src && src->written > src->overwritten) {
                flush_clear(src);
                // NFS: a texture taller than the depth buffer at its address spans the buffers after it
                // (cascaded shadow maps: three 1024x1024 D16 buffers read as one 1024x3072 texture).
                Target* stacked[8] = {src};
                uint32_t count = 1;
                uint64_t newest = src->written;
                if (r.height > src->height) {
                    const uint32_t bytes = (hw == fmt::k16 ? 2u : 4u) * src->pitch * src->height;
                    for (uint32_t k = 1; k < 8 && k * src->height < r.height; ++k) {
                        Target* next = find_target(depth_address + k * bytes, 0, true);
                        if (!next || next->pitch != src->pitch || next->height != src->height ||
                            next->texture.pixelFormat != src->texture.pixelFormat || next->scale_y != src->scale_y) {
                            break;
                        }
                        flush_clear(next);
                        stacked[count++] = next;
                        newest = std::max(newest, next->written);
                    }
                }
                if (static const bool trace = std::getenv("NFS_METAL_TRACE_DEPTHTEX") != nullptr; trace) {
                    static std::vector<uint64_t> seen;
                    const uint64_t k = uint64_t{depth_address} << 24 | uint64_t{r.format} << 12 | r.height;
                    if (std::find(seen.begin(), seen.end(), k) == seen.end()) {
                        seen.push_back(k);
                        std::fprintf(stderr, "depthtex f%llu %08X fmt %03X dim %u %ux%u tile %u sel %u%u%u%u -> target %ux%u pf %u scale %g, %u stacked%c",
                                     (unsigned long long)frame_number_, depth_address, r.format, r.dim, r.width, r.height, r.tile_mode,
                                     r.sel[0], r.sel[1], r.sel[2], r.sel[3], src->pitch, src->height, (unsigned)src->texture.pixelFormat,
                                     (double)src->scale_x, count, 10);
                    }
                }
                // One depth buffer the texture's exact size: sampled in place (Metal samples depth formats as float,
                // as the copy below holds), unless the draw renders into it.
                static const bool depth_alias = std::getenv("NFS_METAL_NO_DEPTH_ALIAS") == nullptr;
                if (shadow_atlas_on_ && depth_alias && bind_shadow_atlas(t, r, stacked, count)) {
                    if (depth_views_) ++depth_views_used_;
                    return;
                }
                for (uint32_t k = 0; k < count; ++k) move_band(*stacked[k], false);
                const bool can_alias_depth =
                    (src != draw_depth_ || (depth_views_ && !draw_depth_writes_)) &&
                    r.base_level == 0 && (r.last_level == 0 || (depth_views_ && src->texture.mipmapLevelCount == 1));
                if (depth_alias && count == 1 && can_alias_depth &&
                    (r.dim == gx2::kDim2D || r.dim == gx2::kDim2DMsaa) &&
                    scaled(r.width, src->scale_x) == src->texture.width && scaled(r.height, src->scale_y) == src->texture.height) {
                    const vk::FormatInfo cf = vk::color_format(r.format);
                    const MTLTextureSwizzleChannels sw = MTLTextureSwizzleChannelsMake(
                        swizzle_of(cf, r.sel[0]), swizzle_of(cf, r.sel[1]), swizzle_of(cf, r.sel[2]), swizzle_of(cf, r.sel[3]));
                    const uint32_t key = 0x40000000u | sw.red << 9 | sw.green << 6 | sw.blue << 3 | sw.alpha;
                    auto& v = src->views[key];
                    if (v == nil) {
                        v = [src->texture newTextureViewWithPixelFormat:src->texture.pixelFormat
                                                            textureType:MTLTextureType2D
                                                                 levels:NSMakeRange(0, 1)
                                                                 slices:NSMakeRange(0, 1)
                                                                swizzle:sw];
                    }
                    if (v != nil) {
                        if (depth_views_) {
                            ++depth_views_used_;
                            if (src == draw_depth_) ++depth_views_ro_used_;
                        }
                        if (t.alias && t.direct == v && t.source == src && t.loaded >= newest) return;
                        t.direct = v;
                        t.direct_root = src->texture;
                        t.alias = true;
                        t.source = src;
                        t.scale_x = src->scale_x;
                        t.scale_y = src->scale_y;
                        t.loaded = ++events_;
                        t.dirty = false;
                        return;
                    }
                }
                if (t.alias) {
                    t.alias = false;
                    t.direct = nil;
                    t.direct_root = nil;
                    t.loaded = 0;
                }
                if (t.source == src && t.loaded >= newest && t.direct == nil) return;
                if (depth_views_) ++depth_views_fallback_;
                if (t.direct != nil || t.scale_x != src->scale_x || t.scale_y != src->scale_y || t.texture == nil) {
                    t.direct = nil;
                    t.direct_root = nil;
                    create_texture_image(t, src->scale_x, src->scale_y);
                }
                t.source = src;
                t.scale_x = src->scale_x;
                t.scale_y = src->scale_y;
                if (t.texture == nil) return;
                const uint32_t bpp = src->texture.pixelFormat == MTLPixelFormatDepth16Unorm ? 2u : 4u;
                const uint32_t want = vk::color_format(r.format).bytes;
                if (want != bpp) {
                    report_once("depth buffer read as a texture of another size per pixel, fmt", r.format);
                    return;
                }
                const uint32_t w = std::min<uint32_t>(static_cast<uint32_t>(src->texture.width), static_cast<uint32_t>(t.texture.width));
                const uint32_t slice_h = static_cast<uint32_t>(src->texture.height);
                const size_t slice_bytes = size_t{w} * slice_h * bpp;
                if (depth_staging_ == nil || depth_staging_.length < slice_bytes * count) {
                    depth_staging_ = [device_ newBufferWithLength:slice_bytes * count options:MTLResourceStorageModePrivate];
                }
                id<MTLBlitCommandEncoder> blit = blit_encoder("depth texture");
                for (uint32_t k = 0; k < count; ++k) {
                    const uint32_t y = k * slice_h;
                    if (y >= t.texture.height) break;
                    const uint32_t h = std::min<uint32_t>(slice_h, static_cast<uint32_t>(t.texture.height) - y);
                    if (tape24_) tape24_->copy(Op24::Depth, stacked[k]->texture, t.texture, w, h, 0, y, 0, 0, w*bpp);
                    [blit copyFromTexture:stacked[k]->texture
                                     sourceSlice:0
                                     sourceLevel:0
                                    sourceOrigin:MTLOriginMake(0, 0, 0)
                                      sourceSize:MTLSizeMake(w, h, 1)
                                        toBuffer:depth_staging_
                               destinationOffset:k * slice_bytes
                          destinationBytesPerRow:w * bpp
                        destinationBytesPerImage:size_t{w} * h * bpp
                                         options:MTLBlitOptionDepthFromDepthStencil];
                    [blit copyFromBuffer:depth_staging_
                               sourceOffset:k * slice_bytes
                          sourceBytesPerRow:w * bpp
                        sourceBytesPerImage:size_t{w} * h * bpp
                                 sourceSize:MTLSizeMake(w, h, 1)
                                  toTexture:t.texture
                           destinationSlice:0
                           destinationLevel:0
                          destinationOrigin:MTLOriginMake(0, y, 0)];
                }
                t.loaded = ++events_;
                t.dirty = false;
                return;
            }
        }
        // NFS: 8_8_8_8 selecting only W over a D24S8 depth buffer reads its stencil (gpu/vulkan/textures.cpp).
        static const bool stencil_tex = std::getenv("NFS_METAL_NO_STENCIL_TEX") == nullptr; // (as the Vulkan renderer)
        if (stencil_tex && hw == fmt::k8_8_8_8 && r.sel[0] == 3 && r.sel[1] == 3 && r.sel[2] == 3 && r.sel[3] == 3) {
            const uint32_t depth_address = gx2::is_macro_tiled(r.tile_mode) ? r.base & ~0x700u : r.base;
            if (Target* src = find_target(depth_address, 0, true);
                src && src->written > src->overwritten && has_stencil(src->texture.pixelFormat)) {
                if (t.source == src && t.loaded >= src->written && t.direct != nil) return;
                flush_clear(src);
                const uint32_t tw = scaled(r.width, src->scale_x), th = scaled(r.height, src->scale_y);
                const uint32_t w = std::min<uint32_t>(tw, static_cast<uint32_t>(src->texture.width));
                const uint32_t h = std::min<uint32_t>(th, static_cast<uint32_t>(src->texture.height));
                if (static bool said_size = false; !said_size) {
                    said_size = true;
                    std::fprintf(stderr, "ttt2: gpu: stencil texture %ux%u over depth buffer %ux%u (Metal)%c", r.width, r.height,
                                 src->pitch, src->height, 10);
                }
                if (t.stack == nil || t.stack.pixelFormat != MTLPixelFormatR8Unorm || t.stack.width != tw || t.stack.height != th) {
                    MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatR8Unorm
                                                                                                 width:tw
                                                                                                height:th
                                                                                             mipmapped:NO];
                    d.usage = MTLTextureUsageShaderRead | MTLTextureUsagePixelFormatView |
                              (depth_views_ ? MTLTextureUsageShaderWrite : 0);
                    d.storageMode = MTLStorageModePrivate;
                    id<MTLTexture> image = [device_ newTextureWithDescriptor:d];
                    t.stack = [image newTextureViewWithPixelFormat:MTLPixelFormatR8Unorm
                                                       textureType:MTLTextureType2D
                                                            levels:NSMakeRange(0, 1)
                                                            slices:NSMakeRange(0, 1)
                                                           swizzle:MTLTextureSwizzleChannelsMake(MTLTextureSwizzleRed,
                                                                                                 MTLTextureSwizzleRed,
                                                                                                 MTLTextureSwizzleRed,
                                                                                                 MTLTextureSwizzleRed)];
                }
                bool used_stencil_view = false;
                if (depth_views_ && stencil_view_pso_ != nil && t.stack != nil &&
                    (t.stack.parentTexture.usage & MTLTextureUsageShaderWrite) &&
                    src->texture.pixelFormat == MTLPixelFormatDepth32Float_Stencil8 &&
                    (src != draw_depth_ || !draw_depth_writes_)) {
                    with_pfv(*src, MTLPixelFormatX32_Stencil8);
                    id<MTLTexture> sview = nil;
                    if (src->texture.usage & MTLTextureUsagePixelFormatView) {
                        auto& sv = src->views[0x30000000u];
                        if (sv == nil) {
                            sv = [src->texture newTextureViewWithPixelFormat:MTLPixelFormatX32_Stencil8
                                                                 textureType:MTLTextureType2D
                                                                      levels:NSMakeRange(0, 1)
                                                                      slices:NSMakeRange(0, 1)];
                        }
                        sview = sv;
                    }
                    if (sview != nil) {
                        end_encoders("stencil view");
                        id<MTLComputeCommandEncoder> ce = [cmd() computeCommandEncoder];
                        if (ce != nil) {
        if (tape24_) {
                                tape24_->stencilView = stencil_view_pso_;
                                tape24_->gStencilViews = g_stencil_views_;
                                tape24_->copy(Op24::StencilView, sview, t.stack.parentTexture, tw, th);
                            }
                            [ce setComputePipelineState:stencil_view_pso_];
                            [ce setTexture:sview atIndex:0];
                            [ce setTexture:t.stack.parentTexture atIndex:1];
                            [ce dispatchThreads:MTLSizeMake(tw, th, 1) threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
                            [ce endEncoding];
                            ++stencil_views_used_;
                            used_stencil_view = true;
                        }
                    }
                }
                if (!used_stencil_view) {
                    if (depth_views_) ++stencil_views_fallback_;
                    const size_t bytes = size_t{w} * h;
                    if (stencil_staging_ == nil || stencil_staging_.length < bytes) {
                        stencil_staging_ = [device_ newBufferWithLength:bytes options:MTLResourceStorageModePrivate];
                    }
                    id<MTLBlitCommandEncoder> blit = blit_encoder("stencil texture");
                    if (tape24_) tape24_->copy(Op24::Stencil, src->texture, t.stack.parentTexture, w, h, 0, 0, 0, 0, w);
                    [blit copyFromTexture:src->texture
                                     sourceSlice:0
                                     sourceLevel:0
                                    sourceOrigin:MTLOriginMake(0, 0, 0)
                                      sourceSize:MTLSizeMake(w, h, 1)
                                        toBuffer:stencil_staging_
                               destinationOffset:0
                          destinationBytesPerRow:w
                        destinationBytesPerImage:bytes
                                         options:MTLBlitOptionStencilFromDepthStencil];
                    [blit copyFromBuffer:stencil_staging_
                               sourceOffset:0
                          sourceBytesPerRow:w
                        sourceBytesPerImage:bytes
                                 sourceSize:MTLSizeMake(w, h, 1)
                                  toTexture:t.stack.parentTexture
                           destinationSlice:0
                           destinationLevel:0
                          destinationOrigin:MTLOriginMake(0, 0, 0)];
                }
                t.direct = t.stack;
                t.direct_root = nil;
                t.source = src;
                t.scale_x = src->scale_x;
                t.scale_y = src->scale_y;
                t.loaded = ++events_;
                t.dirty = false;
                static bool said = false;
                if (!said) {
                    said = true;
                    std::fprintf(stderr, "ttt2: gpu: stencil of depth buffer 0x%08X read as a texture (Metal)%c", src->address, 10);
                }
                return;
            }
        }
        if ((t.direct != nil && !t.alias) || (t.source != nullptr && t.source->depth)) { // (a depth buffer before)
            t.direct = nil;
            t.direct_root = nil;
            t.source = nullptr;
            t.dirty = true;
            t.scale_x = t.scale_y = 1;
            create_texture_image(t, 1, 1);
        }
        if (load_texture_from_targets(t)) return;
        if (t.alias) { // (a target before: the texture's own image again, from memory)
            t.alias = false;
            t.direct = nil;
            t.direct_root = nil;
            t.source = nullptr;
            t.dirty = true;
            t.hash = 0;
        }
        if (!t.dirty && t.source == nullptr) return;
        const vk::FormatInfo f = vk::color_format(r.format);
        const gx2::Surface s = surface_of(r);
        if (!guest_memory_committed(s.image, s.image_size) ||
            (s.mip_levels > 1 && !guest_memory_committed(s.mipmaps, s.mipmap_size))) {
            t.dirty = false;
            return;
        }
        uint64_t h = fnv(guest_pointer(s.image), s.image_size);
        if (s.mip_levels > 1) h ^= fnv(guest_pointer(s.mipmaps), s.mipmap_size) * 31;
        t.dirty = false;
        if (h == t.hash && t.source == nullptr && t.loaded != 0 && t.scale_x == 1.0f && t.scale_y == 1.0f) return;
        if (t.scale_x != 1.0f || t.scale_y != 1.0f) create_texture_image(t, 1, 1);
        if (t.texture == nil) return;
        t.hash = h;
        t.source = nullptr;
        t.loaded = ++events_;
        const uint32_t first_non_macro = (s.swizzle >> 16) & 0xFF;
        const uint32_t block = f.compressed ? 4 : 1;
        const uint32_t levels = std::min<uint32_t>(s.mip_levels, static_cast<uint32_t>(t.texture.mipmapLevelCount));
        const MTLTextureType type = t.texture.textureType;
        for (uint32_t level = 0; level < levels; ++level) {
            const gx2::SurfaceInfo li = gx2::surface_info(s, level);
            const uint32_t level_address =
                level == 0 ? uint32_t{s.image} : s.mipmaps + (level > 1 ? uint32_t{s.mip_level_offset[level - 1]} : 0u);
            const uint32_t swizzle = gx2::is_macro_tiled(li.tile_mode) && level < first_non_macro ? (s.swizzle & 0x700) : 0;
            TiledLevel tl{};
            tl.data = guest_pointer(level_address);
            tl.base256b = (level_address | swizzle) >> 8;
            tl.tile_mode = li.tile_mode;
            tl.bpp = li.bpp;
            tl.pitch = (level == 0 && r.tile_mode <= 1 && r.pitch > li.pitch) ? r.pitch : li.pitch;
            tl.height = li.height;
            tl.slices = std::max(li.depth, 1u);
            tl.samples = 1;
            tl.depth = r.depth_tiles;
            const uint32_t width = std::max(1u, r.width >> level), height = std::max(1u, r.height >> level);
            const uint32_t ew = (width + block - 1) / block, eh = (height + block - 1) / block;
            const uint32_t slices = r.dim == gx2::kDim3D ? std::max(1u, r.depth >> level) : r.depth;
            const size_t row = size_t{ew} * f.bytes, image = row * eh;
            id<MTLBuffer> buffer = nil;
            size_t offset = 0;
            uint8_t* staging = upload(image * slices, 256, buffer, offset);
            detile(tl, ew, eh, 0, slices, staging);
            if (hw == fmt::k8_24) {
                auto* v = reinterpret_cast<uint32_t*>(staging);
                for (size_t i = 0; i < image * slices / 4; ++i) {
                    const float d = static_cast<float>(v[i] & 0xFFFFFF) / 16777215.0f;
                    std::memcpy(&v[i], &d, 4);
                }
            }
            const uint32_t tex_w = std::max<uint32_t>(1, static_cast<uint32_t>(t.texture.width) >> level);
            const uint32_t tex_h = std::max<uint32_t>(1, static_cast<uint32_t>(t.texture.height) >> level);
            const MTLSize size = MTLSizeMake(std::min(width, tex_w), std::min(height, tex_h),
                                             type == MTLTextureType3D ? slices : 1);
            static const bool no_early = std::getenv("NFS_METAL_NO_EARLY_UPLOAD") != nullptr;
            const bool early = !no_early && t.used_cb != submitted_ + 1;
            id<MTLBlitCommandEncoder> blit = early ? early_blit() : blit_encoder("texture upload");
            if (early) ++early_uploads_;
            else t.used_cb = submitted_ + 1;
            const uint32_t copies = type == MTLTextureType3D ? 1 : std::min<uint32_t>(slices, type == MTLTextureTypeCube ? 6 : static_cast<uint32_t>(t.texture.arrayLength));
            for (uint32_t slice = 0; slice < copies; ++slice) {
                [blit copyFromBuffer:buffer
                           sourceOffset:offset + slice * image
                      sourceBytesPerRow:row
                    sourceBytesPerImage:type == MTLTextureType3D ? image : 0
                             sourceSize:size
                              toTexture:t.texture
                       destinationSlice:slice
                       destinationLevel:level
                      destinationOrigin:MTLOriginMake(0, 0, 0)];
            }
        }
    }

    id<MTLTexture> null_texture() {
        if (null_texture_ == nil) {
            MTLTextureDescriptor* d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm
                                                                                         width:1
                                                                                        height:1
                                                                                     mipmapped:NO];
            d.usage = MTLTextureUsageShaderRead;
            d.storageMode = MTLStorageModeShared;
            null_texture_ = [device_ newTextureWithDescriptor:d];
            const uint32_t zero = 0;
            [null_texture_ replaceRegion:MTLRegionMake2D(0, 0, 1, 1) mipmapLevel:0 withBytes:&zero bytesPerRow:4];
        }
        return null_texture_;
    }

    id<MTLSamplerState> sampler(const uint32_t words[3], const float border[4], bool compare) {
        uint32_t key_words[4] = {words[0], words[1], words[2], compare};
        const uint64_t key = fnv(key_words, sizeof(key_words));
        if (auto it = samplers_.find(key); it != samplers_.end()) return it->second;
        const auto address_mode = [](uint32_t clamp) {
            switch (clamp) {
            case 0: return MTLSamplerAddressModeRepeat;
            case 1: return MTLSamplerAddressModeMirrorRepeat;
            case 2: return MTLSamplerAddressModeClampToEdge;
            case 3: case 5: case 7: return MTLSamplerAddressModeMirrorClampToEdge;
            default: return MTLSamplerAddressModeClampToBorderColor;
            }
        };
        const uint32_t w0 = words[0], w1 = words[1];
        MTLSamplerDescriptor* d = [MTLSamplerDescriptor new];
        d.sAddressMode = address_mode(w0 & 7);
        d.tAddressMode = address_mode((w0 >> 3) & 7);
        d.rAddressMode = address_mode((w0 >> 6) & 7);
        const uint32_t mag = (w0 >> 9) & 7, min = (w0 >> 12) & 7, mip = (w0 >> 17) & 3;
        d.magFilter = (mag & 1) ? MTLSamplerMinMagFilterLinear : MTLSamplerMinMagFilterNearest;
        d.minFilter = (min & 1) ? MTLSamplerMinMagFilterLinear : MTLSamplerMinMagFilterNearest;
        d.mipFilter = mip == 0 ? MTLSamplerMipFilterNotMipmapped
                      : mip == 2 ? MTLSamplerMipFilterLinear
                                 : MTLSamplerMipFilterNearest;
        d.lodMinClamp = (w1 & 0x3FF) / 64.0f;
        d.lodMaxClamp = std::max(d.lodMinClamp, ((w1 >> 10) & 0x3FF) / 64.0f);
        // NFS_TEX_LOD=N (graphics setting "texture detail"): skip the N largest mip levels of mipmapped textures,
        // so the GPU reads 1/4 (N=1) or 1/16 (N=2) of the texels. Never touches non-mipmapped or depth-compare samplers.
        static const float tex_lod = [] {
            const char* v = std::getenv("NFS_TEX_LOD");
            const int n = v ? std::atoi(v) : 0;
            return n >= 1 && n <= 2 ? float(n) : 0.f;
        }();
        if (tex_lod > 0 && mip != 0 && !compare) {
            d.lodMinClamp = std::max(d.lodMinClamp, tex_lod);
            d.lodMaxClamp = std::max(d.lodMaxClamp, d.lodMinClamp);
        }
        static const int forced = [] {
            const char* v = std::getenv("NFS_ANISO");
            return v ? std::atoi(v) : (std::getenv("CAFE_RPX") ? 4 : 0);
        }();
        uint32_t aniso = (w0 >> 19) & 7;
        const bool force = forced > 0 && (min & 1) && mip == 2 && !compare;
        if (force) aniso = std::max<uint32_t>(aniso, static_cast<uint32_t>(forced));
        if (((mag >= 2 || min >= 2) && aniso > 0) || force) d.maxAnisotropy = 1u << std::min(aniso, 4u);
        if (compare) d.compareFunction = static_cast<MTLCompareFunction>((w0 >> 26) & 7);
        switch ((w0 >> 22) & 3) {
        case 1: d.borderColor = MTLSamplerBorderColorOpaqueBlack; break;
        case 2: d.borderColor = MTLSamplerBorderColorOpaqueWhite; break;
        default: d.borderColor = MTLSamplerBorderColorTransparentBlack; break;
        }
        (void)border;
        id<MTLSamplerState> s = [device_ newSamplerStateWithDescriptor:d];
        samplers_[key] = s;
        return s;
    }

