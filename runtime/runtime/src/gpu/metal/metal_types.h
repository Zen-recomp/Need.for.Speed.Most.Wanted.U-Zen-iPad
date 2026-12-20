// ---------------------------------------------------------------- state

// A color or depth buffer the GPU renders into (gpu/vulkan/renderer.h's Target, growing per milestone).
struct Target {
    uint32_t address = 0, format = 0, pitch = 0, height = 0, tile_mode = 0, base_reg = 0;
    bool depth = false;
    bool ever_drawn = false, cube_face = false, drc_observed = false;
    mutable bool cube_depth = false, shared_depth = false;
    float scale_x = 1, scale_y = 1;
    id<MTLTexture> texture = nil;
    Target* copy_peer = nullptr;        // an exclusive pair, with one original allocation held in reserve
    id<MTLTexture> copy_spare = nil;
    int shadow_band = -1;
    bool band_live = false;             // the atlas holds this target's current pixels
    uint64_t written = 0, overwritten = 0;
    mutable uint64_t sampled_in_pass = 0; // direct texture reads, for learning wide pass transitions
    uint32_t end = 0;
    bool pending_clear = false;
    bool clear_depth = false, clear_stencil = false;
    MTLClearColor clear_color{};
    double clear_depth_value = 1;
    uint32_t clear_stencil_value = 0;
    std::unordered_map<uint32_t, id<MTLTexture>> views; // the image read as another format of its size
    bool write_back = false;        // small and stored as in guest memory: copied back after it is drawn
    bool write_back_queued = false;
};

struct Attachments {
    std::array<Target*, 8> colors{};
    Target* depth = nullptr;
    bool operator==(const Attachments&) const = default;

    std::array<uint32_t, 2> extent() const {
        std::array<uint32_t, 2> size{UINT32_MAX, UINT32_MAX};
        const auto include = [&](Target* t) {
            if (!t) return;
            size[0] = std::min<uint32_t>(size[0], t->texture.width);
            size[1] = std::min<uint32_t>(size[1], t->texture.height);
        };
        for (Target* t : colors) include(t);
        include(depth);
        if (size[0] == UINT32_MAX) return {1, 1};
        return size;
    }

    // Metal fixes both the attachment slots and the render area for the lifetime of an encoder.
    bool can_extend(const Attachments& smaller, uint64_t previous_pass = 0) const {
        const auto slot_ok = [previous_pass](Target* physical, Target* logical) {
            if (logical) return physical == logical;
            return !physical || (!physical->pending_clear &&
                                 (!previous_pass || physical->sampled_in_pass != previous_pass));
        };
        if (!slot_ok(depth, smaller.depth)) return false;
        for (size_t i = 0; i < colors.size(); ++i) {
            if (!slot_ok(colors[i], smaller.colors[i])) return false;
        }
        const auto size = extent();
        return size[0] >= 1024 && size == smaller.extent();
    }
};

struct Texture {
    std::array<uint32_t, 7> words{};
    id<MTLTexture> texture = nil; // the image
    id<MTLTexture> view = nil;    // with the resource's component selects, levels and slices
    uint32_t memory[2][2] = {};
    std::array<uint32_t, 14> level_address{};
    uint64_t loaded = 0, hash = 0;
    uint64_t used_cb = 0; // the command buffer (submitted_ + 1 then) that last read or wrote `texture`
    // Per (level, slice) copied from a target: which target and its `written` stamp then (copy only what changed).
    std::vector<std::pair<const void*, uint64_t>> slice_from;
    id<MTLTexture> slice_image = nil;
    uint64_t cubeEpoch30 = 0, cubeLoad30 = 0;
    bool cubeWhole30 = false;
    bool dirty = true;
    const Target* source = nullptr;
    float scale_x = 1, scale_y = 1;
    id<MTLTexture> direct = nil;      // a depth buffer sampled as is
    id<MTLTexture> direct_root = nil; // root parent MTLTexture of `direct` (avoids per-draw parentTexture objc_msgSend)
    id<MTLTexture> stack = nil;       // depth buffers that follow each other in memory, as one image
    bool alias = false;               // `direct` is a render target sampled in place (no copy)
};

struct Shader {
    bool reads_frag_coord = false;
    TranslatedShader info;
    std::vector<uint32_t> spirv;
    uint64_t glsl_hash = 0;
    ProofReason original_reason = ProofReason::NoRegisters, selected_reason = ProofReason::NoRegisters;
    uint64_t replay_draw_count = 0;
    ReplayRows replay_live;
    id<MTLFunction> function[2] = {nil, nil}; // [points]: made on first use
    bool failed[2] = {false, false};
#if TARGET_OS_IOS
    uint64_t program_hash = 0;
    uint64_t cache_key = 0;
    std::mutex compile_mutex;
#endif
};

struct PipelineKey {
    const Shader* vs;
    const Shader* ps;
    uint32_t colors[8]; // MTLPixelFormat
    uint32_t depth;
    uint32_t color_count;
    uint32_t blend[8];
    uint32_t write_mask;
    uint32_t topology_class;
    uint32_t discard;
};

