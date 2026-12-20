// ---------------------------------------------------------------- texture resources (gpu/vulkan/textures.cpp)

struct Resource {
    uint32_t dim, tile_mode, width, height, depth, format, base, mips, base_level, last_level, first_slice, last_slice;
    uint32_t pitch;
    bool depth_tiles;
    uint32_t sel[4];
};

Resource decode_resource(const uint32_t* w) {
    Resource r{};
    r.dim = w[0] & 7;
    r.tile_mode = (w[0] >> 3) & 0xF;
    r.depth_tiles = (w[0] >> 7) & 1;
    r.width = ((w[0] >> 19) & 0x1FFF) + 1;
    r.pitch = (((w[0] >> 8) & 0x7FF) + 1) * 8;
    r.height = (w[1] & 0x1FFF) + 1;
    r.depth = ((w[1] >> 13) & 0x1FFF) + 1;
    r.format = vk::texture_surface_format(w[1], w[4]);
    r.base = w[2] << 8;
    r.mips = w[3] << 8;
    for (int i = 0; i < 4; ++i) r.sel[i] = (w[4] >> (16 + 3 * i)) & 7;
    r.base_level = (w[4] >> 28) & 0xF;
    r.last_level = w[5] & 0xF;
    r.first_slice = (w[5] >> 4) & 0x1FFF;
    r.last_slice = (w[5] >> 17) & 0x1FFF;
    if (r.dim == gx2::kDim1D || r.dim == gx2::kDim1DArray) r.height = 1;
    if (r.dim == gx2::kDimCube) r.depth *= 6;
    if (r.dim == gx2::kDim1D || r.dim == gx2::kDim2D || r.dim == gx2::kDim2DMsaa) r.depth = 1;
    if (r.dim == gx2::kDim2DMsaa || r.dim == gx2::kDim2DMsaaArray) r.last_level = 0;
    return r;
}

gx2::Surface surface_of(const Resource& r) {
    gx2::Surface s{};
    s.dim = r.dim == gx2::kDim2DMsaa ? gx2::kDim2D : r.dim == gx2::kDim2DMsaaArray ? gx2::kDim2DArray : r.dim;
    s.width = r.width;
    s.height = r.height;
    s.depth = r.depth;
    s.mip_levels = r.last_level + 1;
    s.format = r.format;
    s.use = gx2::surface_use::kTexture | (r.depth_tiles ? gx2::surface_use::kDepthBuffer : 0);
    s.tile_mode = r.tile_mode;
    s.swizzle = gx2::is_macro_tiled(r.tile_mode) ? (r.base & 0x700) : 0;
    s.image = gx2::is_macro_tiled(r.tile_mode) ? r.base & ~0x700u : r.base;
    s.mipmaps = gx2::is_macro_tiled(r.tile_mode) ? r.mips & ~0x700u : r.mips;
    gx2::calc_surface_size_and_alignment(s);
    if (r.tile_mode <= 1 && r.pitch > s.pitch) {
        const uint32_t slices = r.dim == gx2::kDimCube ? std::max(6u, r.depth) : std::max(1u, r.depth);
        const uint32_t bpp = gx2::surface_info(s, 0).bpp;
        s.image_size = std::max<uint32_t>(s.image_size, r.pitch * r.height * slices * (bpp / 8));
        s.pitch = r.pitch;
    }
    return s;
}

MTLTextureType texture_type(uint32_t dim) {
    switch (dim) {
    case gx2::kDim1D: return MTLTextureType1D;
    case gx2::kDim3D: return MTLTextureType3D;
    case gx2::kDimCube: return MTLTextureTypeCube;
    case gx2::kDim1DArray: return MTLTextureType1DArray;
    case gx2::kDim2DArray: case gx2::kDim2DMsaaArray: return MTLTextureType2DArray;
    default: return MTLTextureType2D;
    }
}

MTLTextureSwizzle swizzle_of(const vk::FormatInfo& f, uint32_t sel) {
    const auto from_vk = [](VkComponentSwizzle c, MTLTextureSwizzle identity) {
        switch (c) {
        case VK_COMPONENT_SWIZZLE_R: return MTLTextureSwizzleRed;
        case VK_COMPONENT_SWIZZLE_G: return MTLTextureSwizzleGreen;
        case VK_COMPONENT_SWIZZLE_B: return MTLTextureSwizzleBlue;
        case VK_COMPONENT_SWIZZLE_A: return MTLTextureSwizzleAlpha;
        case VK_COMPONENT_SWIZZLE_ZERO: return MTLTextureSwizzleZero;
        case VK_COMPONENT_SWIZZLE_ONE: return MTLTextureSwizzleOne;
        default: return identity;
        }
    };
    static constexpr MTLTextureSwizzle kRgba[] = {MTLTextureSwizzleRed, MTLTextureSwizzleGreen, MTLTextureSwizzleBlue,
                                                  MTLTextureSwizzleAlpha};
    switch (sel) {
    case 0: return from_vk(f.swizzle.r, kRgba[0]);
    case 1: return from_vk(f.swizzle.g, kRgba[1]);
    case 2: return from_vk(f.swizzle.b, kRgba[2]);
    case 3: return from_vk(f.swizzle.a, kRgba[3]);
    case 4: return MTLTextureSwizzleZero;
    default: return MTLTextureSwizzleOne;
    }
}

// ---------------------------------------------------------------- shader cache (gpu/vulkan/draw.cpp's)

std::filesystem::path cache_directory() {
    static const std::filesystem::path dir = [] {
        std::filesystem::path d;
        if (const char* x = std::getenv("XDG_CACHE_HOME"); x && *x) d = x;
        else if (const char* h = std::getenv("HOME")) d = std::filesystem::path(h) / ".cache";
        else return std::filesystem::path();
        d /= "ttt2";
        std::error_code ec;
        std::filesystem::create_directories(d / "spirv", ec);
        std::filesystem::create_directories(d / "msl", ec);
        return d;
    }();
    return dir;
}

std::vector<uint32_t> load_cached_spirv(uint64_t key) {
    char name[32];
    std::snprintf(name, sizeof(name), "%016llx.spv", static_cast<unsigned long long>(key));
    std::ifstream in(cache_directory() / "spirv" / name, std::ios::binary | std::ios::ate);
    if (!in || in.tellg() < 20 || in.tellg() % 4 != 0) return {};
    std::vector<uint32_t> code(static_cast<size_t>(in.tellg()) / 4);
    in.seekg(0);
    in.read(reinterpret_cast<char*>(code.data()), static_cast<std::streamsize>(code.size() * 4));
    return in && code[0] == 0x07230203u ? code : std::vector<uint32_t>{};
}

// Background utility-QoS shader disk cache writer (used only when NFS_THREAD_QOS=1).
struct ShaderDiskWriter {
    struct Entry {
        std::filesystem::path path;
        std::string data;
    };
    std::mutex mutex;
    std::condition_variable cv;
    std::deque<Entry> queue;
    bool started = false;

    void enqueue(std::filesystem::path path, std::string data) {
        std::lock_guard lock(mutex);
        if (!started) {
            started = true;
            std::thread([this] { run(); }).detach();
        }
#if TARGET_OS_IOS
        if (queue.size() >= 4096) return;
#else
        if (queue.size() >= 256) return;
#endif
        queue.push_back({std::move(path), std::move(data)});
        cv.notify_one();
    }

    void run() {
        cafe_set_thread_name("shader cache");
        cafe_set_thread_qos("shader cache", CafeThreadQos::kUtility);
        for (;;) {
            Entry e;
            {
                std::unique_lock lock(mutex);
                cv.wait(lock, [this] { return !queue.empty(); });
                e = std::move(queue.front());
                queue.pop_front();
            }
            std::error_code ec;
            auto tmp = e.path;
            tmp += ".tmp";
            {
                std::ofstream out(tmp, std::ios::binary);
                if (!out.write(e.data.data(), static_cast<std::streamsize>(e.data.size()))) continue;
            }
            std::filesystem::rename(tmp, e.path, ec);
            if (ec) std::filesystem::remove(tmp, ec);
        }
    }
};

ShaderDiskWriter& shader_disk_writer() {
    static ShaderDiskWriter* w = new ShaderDiskWriter{};
    return *w;
}

void store_cached_spirv(uint64_t key, const std::vector<uint32_t>& code) {
    char name[32];
    std::snprintf(name, sizeof(name), "%016llx.spv", static_cast<unsigned long long>(key));
    const auto path = cache_directory() / "spirv" / name;
    if (cafe_thread_qos_enabled()) {
        std::string bytes(reinterpret_cast<const char*>(code.data()), code.size() * 4);
        shader_disk_writer().enqueue(path, std::move(bytes));
        return;
    }
    std::ofstream(path, std::ios::binary)
        .write(reinterpret_cast<const char*>(code.data()), static_cast<std::streamsize>(code.size() * 4));
}

// NFS_METAL_SPIRV_OPT=1: optimized SPIR-V (own disk-cache keys).
bool spirv_optimized() {
    static const bool on = std::getenv("NFS_METAL_SPIRV_OPT") != nullptr;
    return on;
}

std::vector<uint32_t> compile_spirv(shaderc_compiler_t compiler, bool vertex, const std::string& glsl, uint64_t hash) {
    shaderc_compile_options_t options = shaderc_compile_options_initialize();
    shaderc_compile_options_set_target_env(options, shaderc_target_env_vulkan, shaderc_env_version_vulkan_1_3);
    shaderc_compile_options_set_optimization_level(
        options, spirv_optimized() ? shaderc_optimization_level_performance : shaderc_optimization_level_zero);
    shaderc_compilation_result_t result =
        shaderc_compile_into_spv(compiler, glsl.data(), glsl.size(), vertex ? shaderc_vertex_shader : shaderc_fragment_shader,
                                 vertex ? "vs" : "ps", "main", options);
    shaderc_compile_options_release(options);
    std::vector<uint32_t> spirv;
    if (shaderc_result_get_compilation_status(result) == shaderc_compilation_status_success) {
        const auto* bytes = reinterpret_cast<const uint32_t*>(shaderc_result_get_bytes(result));
        spirv.assign(bytes, bytes + shaderc_result_get_length(result) / 4);
    } else {
        std::fprintf(stderr, "ttt2: gpu: cannot compile %s %016llx (Metal):\n%s\n", vertex ? "vs" : "ps",
                     static_cast<unsigned long long>(hash), shaderc_result_get_error_message(result));
    }
    shaderc_result_release(result);
    return spirv;
}

// SPIR-V -> MSL with our binding layout as Metal indices (latte/shader_abi.h): buffer 0 the draw constants,
// buffer 1 the stage's uniform registers, texture/sampler n the stage's slot n. `points`: the vertex stage
// writes the point size (only allowed for point pipelines).
std::string spirv_to_msl(const std::vector<uint32_t>& spirv, bool vertex, bool points, std::string& entry) {
    spvc_context ctx = nullptr;
    if (spvc_context_create(&ctx) != SPVC_SUCCESS) return {};
    std::string out;
    spvc_parsed_ir ir = nullptr;
    spvc_compiler comp = nullptr;
    spvc_compiler_options opts = nullptr;
    const SpvExecutionModel model = vertex ? SpvExecutionModelVertex : SpvExecutionModelFragment;
    if (spvc_context_parse_spirv(ctx, spirv.data(), spirv.size(), &ir) == SPVC_SUCCESS &&
        spvc_context_create_compiler(ctx, SPVC_BACKEND_MSL, ir, SPVC_CAPTURE_MODE_TAKE_OWNERSHIP, &comp) == SPVC_SUCCESS &&
        spvc_compiler_create_compiler_options(comp, &opts) == SPVC_SUCCESS) {
#if TARGET_OS_IOS
        constexpr unsigned platform = SPVC_MSL_PLATFORM_IOS;
#else
        constexpr unsigned platform = SPVC_MSL_PLATFORM_MACOS;
#endif
        if (spvc_compiler_options_set_uint(opts, SPVC_COMPILER_OPTION_MSL_PLATFORM, platform) != SPVC_SUCCESS) {
            spvc_context_destroy(ctx);
            return {};
        }
        spvc_compiler_options_set_uint(opts, SPVC_COMPILER_OPTION_MSL_VERSION, SPVC_MAKE_MSL_VERSION(3, 1, 0));
        spvc_compiler_options_set_bool(opts, SPVC_COMPILER_OPTION_FLIP_VERTEX_Y, SPVC_TRUE); // (as MoltenVK)
        spvc_compiler_options_set_bool(opts, SPVC_COMPILER_OPTION_MSL_ENABLE_POINT_SIZE_BUILTIN, points ? SPVC_TRUE : SPVC_FALSE);
        if (spvc_compiler_install_compiler_options(comp, opts) != SPVC_SUCCESS) {
            spvc_context_destroy(ctx);
            return {};
        }
        const auto bind = [&](uint32_t binding, uint32_t buffer, uint32_t texture, uint32_t sampler) {
            spvc_msl_resource_binding_2 b;
            spvc_msl_resource_binding_init_2(&b);
            b.stage = model;
            b.desc_set = 0;
            b.binding = binding;
            b.msl_buffer = buffer;
            b.msl_texture = texture;
            b.msl_sampler = sampler;
            spvc_compiler_msl_add_resource_binding_2(comp, &b);
        };
        bind(abi::kDrawConstantsBinding, 0, 0, 0);
        bind(vertex ? abi::kVsRegistersBinding : abi::kPsRegistersBinding, 1, 0, 0);
        for (uint32_t slot = 0; slot < abi::kTextureSlots; ++slot) {
            bind((vertex ? abi::kVsTextureBinding : abi::kPsTextureBinding) + slot, 0, slot, slot);
        }
        const char* source = nullptr;
        if (spvc_compiler_compile(comp, &source) == SPVC_SUCCESS && source != nullptr) {
            out = source;
            entry = spvc_compiler_get_cleansed_entry_point_name(comp, "main", model);
        } else {
            std::fprintf(stderr, "ttt2: gpu: SPIRV-Cross: %s\n", spvc_context_get_last_error_string(ctx));
        }
    }
    spvc_context_destroy(ctx);
    return out;
}

