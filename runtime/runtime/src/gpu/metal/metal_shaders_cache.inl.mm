    // ---------------------------------------------------------------- shaders
    const Program* program(uint32_t address, uint32_t size, uint64_t& hash) {
        const uint64_t key = (uint64_t{address} << 32) | size;
        auto it = programs_.find(key);
        if (it == programs_.end()) {
            ProgramEntry e{0, {}, false};
            if (size != 0 && guest_memory_committed(address, size)) {
                std::vector<uint32_t> words(size / 4);
                std::memcpy(words.data(), guest_pointer(address), words.size() * 4);
                e.hash = fnv(words.data(), words.size() * 4);
                std::string error;
                e.ok = decode(words, e.program, error);
                if (!e.ok) std::fprintf(stderr, "ttt2: gpu: shader at 0x%08X: %s\n", address, error.c_str());
            }
            it = programs_.emplace(key, std::move(e)).first;
        }
        hash = it->second.hash;
        return it->second.ok ? &it->second.program : nullptr;
    }

    Shader* shader(Stage stage, uint32_t address, uint32_t size, uint32_t fetch_address, uint32_t fetch_size,
                   const ShaderEnvironment& env) {
        uint64_t program_hash = 0, fetch_hash = 0;
        const Program* p = program(address, size, program_hash);
        if (p == nullptr) return nullptr;
        const Program* fetch = nullptr;
        if (stage == Stage::kVertex && fetch_address != 0) fetch = program(fetch_address, fetch_size, fetch_hash);
        const uint64_t keys[3] = {program_hash, fetch_hash, environment_key(env)};
        const uint64_t key = fnv(keys, sizeof(keys));
        if (auto it = shaders_.find(key); it != shaders_.end()) return it->second;
        Shader*& entry = shaders_[key];
        TranslatedShader info;
        std::string error;
        if (!translate(*p, fetch, env, info, error)) {
            std::fprintf(stderr, "ttt2: gpu: cannot translate %s %016llx: %s\n", stage == Stage::kVertex ? "vs" : "ps",
                         static_cast<unsigned long long>(program_hash), error.c_str());
            return nullptr;
        }
        ReplayPolicy policy;
        if (position_only_ && stage == Stage::kVertex) {
            ++position_analyzed_;
            if (env.uniform_registers && info.uses_registers)
                policy = ReplayPolicy::classify(*p, fetch, env, std::min(position_only_, 2u), info.register_count);
            info.position_regs = policy.rows;
            ++original_counts_[static_cast<unsigned>(policy.original)];
            ++selected_counts_[static_cast<unsigned>(policy.selected)];
            if (info.position_regs.any()) ++position_known_;
        }
        const uint64_t glsl_hash = fnv(info.glsl.data(), info.glsl.size());
        // (Shared by environments that translate alike, as gpu/vulkan/draw.cpp's modules.)
        uint64_t code = glsl_hash;
        for (auto it = shaders_by_glsl_.find(code); it != shaders_by_glsl_.end(); it = shaders_by_glsl_.find(++code)) {
            const TranslatedShader& o = it->second->info;
            if (o.glsl == info.glsl && o.texture_mask == info.texture_mask && o.uses_registers == info.uses_registers &&
                o.register_count == info.register_count && o.position_regs == info.position_regs &&
                it->second->original_reason == policy.original && it->second->selected_reason == policy.selected &&
                it->second->replay_live == policy.live) {
                return entry = it->second.get();
            }
        }
        auto s = std::make_unique<Shader>();
        s->glsl_hash = glsl_hash;
        s->replay_live = policy.live;
        s->original_reason = policy.original;
        s->selected_reason = policy.selected;
        const uint64_t cache_key = spirv_optimized() ? glsl_hash ^ 0x9E3779B97F4A7C15ull : glsl_hash;
#if TARGET_OS_IOS
        s->program_hash = program_hash;
        s->cache_key = cache_key;
        if (!host::display::active().async_shaders) {
            s->spirv = load_cached_spirv(cache_key);
            if (s->spirv.empty()) {
                s->spirv = compile_spirv(compiler_, stage == Stage::kVertex, info.glsl, program_hash);
                if (s->spirv.empty()) return nullptr;
                store_cached_spirv(cache_key, s->spirv);
            }
        }
#else
        s->spirv = load_cached_spirv(cache_key);
        if (s->spirv.empty()) {
            s->spirv = compile_spirv(compiler_, stage == Stage::kVertex, info.glsl, program_hash);
            if (s->spirv.empty()) return nullptr;
            store_cached_spirv(cache_key, s->spirv);
        }
#endif
        s->reads_frag_coord = info.glsl.find("gl_FragCoord") != std::string::npos;
        s->info = std::move(info);
        entry = s.get();
        shaders_by_glsl_.emplace(code, std::move(s));
        return entry;
    }

    struct WarmShaders {
        std::mutex mutex;
        std::unordered_map<std::string, id<MTLFunction>> functions;
        std::vector<std::filesystem::path> files;
    };
    std::shared_ptr<WarmShaders> warm_shaders_;
    std::atomic<uint64_t> warm_hits_{0};
    bool last_pipe_pending_ = false;

#if TARGET_OS_IOS
    struct AsyncPipeJob {
        uint64_t key = 0;
        Shader* vs = nullptr;
        Shader* ps = nullptr;
        bool vs_points = false;
        bool discard = false;
        MTLRenderPipelineDescriptor* desc = nil;
    };
    struct AsyncPipeDone {
        uint64_t key = 0;
        id<MTLRenderPipelineState> pso = nil;
        double elapsed = 0;
    };
    std::mutex async_pipe_mutex_;
    std::condition_variable async_pipe_cv_;
    std::deque<AsyncPipeJob> async_pipe_jobs_;
    std::vector<std::thread> async_pipe_workers_;
    bool async_pipe_started_ = false;
    bool async_pipe_stop_ = false;
    std::mutex async_done_mutex_;
    std::vector<AsyncPipeDone> async_done_;
    std::atomic<uint32_t> async_done_count_{0};
    std::unordered_set<uint64_t> pending_pipelines_;
    std::unordered_set<uint64_t> failed_pipelines_;

    void start_async_pipelines() {
        if (async_pipe_started_) return;
        async_pipe_started_ = true;
        const char* count = std::getenv("TTT2_SHADER_THREADS");
        const size_t workers = count ? static_cast<size_t>(std::clamp(std::atoi(count), 1, 8)) : 3;
        async_pipe_workers_.reserve(workers);
        for (size_t i = 0; i < workers; ++i) {
            async_pipe_workers_.emplace_back([this, i] { async_pipe_worker(i); });
        }
    }

    void stop_async_pipelines() {
        if (!async_pipe_started_) return;
        {
            std::lock_guard lock(async_pipe_mutex_);
            async_pipe_stop_ = true;
            async_pipe_jobs_.clear();
        }
        async_pipe_cv_.notify_all();
        for (auto& t : async_pipe_workers_) {
            if (t.joinable()) t.join();
        }
        async_pipe_workers_.clear();
        async_pipe_started_ = false;
    }

    id<MTLFunction> function_async(shaderc_compiler_t comp, Shader* s, bool vertex, bool points) {
        const int k = points ? 1 : 0;
        std::lock_guard slock(s->compile_mutex);
        if (s->function[k] != nil || s->failed[k]) return s->function[k];
        char name[48];
        std::snprintf(name, sizeof(name), "%016llx%s%s.metal", static_cast<unsigned long long>(s->glsl_hash),
                      points ? "_p" : "", spirv_optimized() ? "_o" : "");
        const std::filesystem::path path = cache_directory() / "msl" / name;
        if (warm_shaders_) {
            std::lock_guard lock(warm_shaders_->mutex);
            auto entry = warm_shaders_->functions.find(name);
            if (entry != warm_shaders_->functions.end()) {
                s->function[k] = entry->second;
                warm_shaders_->functions.erase(entry);
                if (s->function[k]) {
                    warm_hits_.fetch_add(1, std::memory_order_relaxed);
                    return s->function[k];
                }
            }
        }
        std::string msl, entry = "main0";
        if (std::ifstream in(path); in) {
            msl.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
        }
        if (msl.empty()) {
            if (s->spirv.empty()) {
                s->spirv = load_cached_spirv(s->cache_key);
                if (s->spirv.empty()) {
                    s->spirv = compile_spirv(comp, vertex, s->info.glsl, s->program_hash);
                    if (s->spirv.empty()) {
                        s->failed[k] = true;
                        return nil;
                    }
                    store_cached_spirv(s->cache_key, s->spirv);
                }
            }
            msl = spirv_to_msl(s->spirv, vertex, points, entry);
            if (!msl.empty()) {
                if (cafe_thread_qos_enabled()) shader_disk_writer().enqueue(path, msl);
                else std::ofstream(path) << msl;
            }
        }
        if (msl.empty()) {
            s->failed[k] = true;
            return nil;
        }
        NSError* error = nil;
        MTLCompileOptions* options = [MTLCompileOptions new];
        options.languageVersion = MTLLanguageVersion3_1;
        id<MTLLibrary> lib = [device_ newLibraryWithSource:[NSString stringWithUTF8String:msl.c_str()]
                                                   options:options
                                                     error:&error];
        if (lib == nil) {
            std::fprintf(stderr, "ttt2: gpu: Metal shader %016llx: %s\n", static_cast<unsigned long long>(s->glsl_hash),
                         error.localizedDescription.UTF8String);
            s->failed[k] = true;
            return nil;
        }
        s->function[k] = [lib newFunctionWithName:[NSString stringWithUTF8String:entry.c_str()]];
        if (s->function[k] == nil) s->failed[k] = true;
        return s->function[k];
    }

    void async_pipe_worker(size_t idx) {
        char wname[24];
        std::snprintf(wname, sizeof(wname), "shader pipe %zu", idx);
        cafe_set_thread_name(wname);
        cafe_set_thread_qos(wname, CafeThreadQos::kUtility);
        shaderc_compiler_t comp = shaderc_compiler_initialize();
        for (;;) {
            AsyncPipeJob job;
            {
                std::unique_lock lock(async_pipe_mutex_);
                async_pipe_cv_.wait(lock, [this] { return async_pipe_stop_ || !async_pipe_jobs_.empty(); });
                if (async_pipe_stop_) break;
                job = std::move(async_pipe_jobs_.front());
                async_pipe_jobs_.pop_front();
            }
            @autoreleasepool {
                const double t0 = now_seconds();
                id<MTLFunction> vf = function_async(comp, job.vs, true, job.vs_points);
                id<MTLFunction> ff = job.discard ? nil : function_async(comp, job.ps, false, false);
                id<MTLRenderPipelineState> pso = nil;
                if (vf != nil && (job.discard || ff != nil)) {
                    job.desc.vertexFunction = vf;
                    job.desc.fragmentFunction = ff;
                    NSError* error = nil;
                    pso = [device_ newRenderPipelineStateWithDescriptor:job.desc error:&error];
                    if (pso == nil) {
                        static std::atomic<int> said{0};
                        if (said.fetch_add(1) < 20)
                            std::fprintf(stderr, "ttt2: gpu: Metal pipeline: %s\n", error.localizedDescription.UTF8String);
                    }
                }
                const double elapsed = now_seconds() - t0;
                {
                    std::lock_guard dlock(async_done_mutex_);
                    async_done_.push_back({job.key, pso, elapsed});
                    async_done_count_.fetch_add(1, std::memory_order_release);
                }
            }
        }
        if (comp) shaderc_compiler_release(comp);
    }

    void drain_async_pipelines() {
        if (async_done_count_.load(std::memory_order_acquire) == 0) return;
        std::vector<AsyncPipeDone> batch;
        {
            std::lock_guard dlock(async_done_mutex_);
            batch.swap(async_done_);
            async_done_count_.store(0, std::memory_order_relaxed);
        }
        for (auto& item : batch) {
            pending_pipelines_.erase(item.key);
            compile_seconds_ += item.elapsed;
            max_pipeline_ = std::max(max_pipeline_, item.elapsed);
            if (item.pso != nil) {
                pipelines_[item.key] = item.pso;
            } else {
                failed_pipelines_.insert(item.key);
            }
        }
    }
#endif

    void warm_shader_cache() {
        if (!present_option("NFS_PRECOMPILE")) return;
        auto warm = std::make_shared<WarmShaders>();
        std::error_code ec;
        const auto cache = cache_directory();
        if (cache.empty()) return;
        for (std::filesystem::directory_iterator it(cache / "msl", ec), end; !ec && it != end; it.increment(ec)) {
            const auto& path = it->path();
            const std::string name = path.filename().string();
            if (name.size() < 22 || name.find_first_not_of("0123456789abcdef") != 16 || !it->is_regular_file(ec)) continue;
            const auto suffix = name.substr(16);
            if (spirv_optimized() ? suffix != "_o.metal" && suffix != "_p_o.metal"
                                  : suffix != ".metal" && suffix != "_p.metal") continue;
            warm->files.push_back(path);
            warm->functions.emplace(name, nil);
        }
        if (warm->files.empty()) return;
        warm_shaders_ = warm;
        const char* count = std::getenv("TTT2_SHADER_THREADS");
        const size_t workers = std::min<size_t>(warm->files.size(), count ? std::clamp(std::atoi(count), 1, 16) : 3);
        const bool async = host::display::active().async_shaders;
        std::fprintf(stderr, "ttt2: gpu: warming %zu native Metal shaders with %zu workers (%s)\n",
                     warm->files.size(), workers, async ? "background" : "startup");
        // Workers own the device and cache state. They never access the renderer or guest memory.
        const auto work = [warm, device = device_](size_t worker_idx) {
            char wname[24];
            std::snprintf(wname, sizeof(wname), "shader warm %zu", worker_idx);
            cafe_set_thread_name(wname);
            cafe_set_thread_qos(wname, CafeThreadQos::kUtility);
            for (;;) {
                std::filesystem::path path;
                {
                    std::lock_guard lock(warm->mutex);
                    if (warm->files.empty()) return;
                    path = std::move(warm->files.back());
                    warm->files.pop_back();
                    if (!warm->functions.count(path.filename().string())) continue;
                }
                @autoreleasepool {
                    std::ifstream in(path);
                    if (!in) continue;
                    std::string source{std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
                    MTLCompileOptions* opts = [MTLCompileOptions new];
                    opts.languageVersion = MTLLanguageVersion3_1;
                    id<MTLLibrary> lib = [device newLibraryWithSource:[NSString stringWithUTF8String:source.c_str()]
                                                              options:opts error:nullptr];
                    id<MTLFunction> fn = [lib newFunctionWithName:@"main0"];
                    std::lock_guard lock(warm->mutex);
                    auto it = warm->functions.find(path.filename().string());
                    if (it != warm->functions.end()) it->second = fn;
                }
            }
        };
        std::vector<std::thread> threads;
        threads.reserve(workers);
        for (size_t i = 0; i < workers; ++i) {
            try {
                std::thread thread(work, i);
                if (async) thread.detach();
                else threads.push_back(std::move(thread));
            } catch (const std::system_error&) {
                break; // normal first-use compilation handles any entries left cold
            }
        }
        for (auto& thread : threads) thread.join();
    }

    // The stage's Metal function, with first-use compilation for every cold or failed warm entry.
    id<MTLFunction> function(Shader* s, bool vertex, bool points) {
        const int k = points ? 1 : 0;
        if (s->function[k] != nil || s->failed[k]) return s->function[k];
        char name[48];
        std::snprintf(name, sizeof(name), "%016llx%s%s.metal", static_cast<unsigned long long>(s->glsl_hash),
                      points ? "_p" : "", spirv_optimized() ? "_o" : "");
        const std::filesystem::path path = cache_directory() / "msl" / name;
        if (warm_shaders_) {
            std::lock_guard lock(warm_shaders_->mutex);
            auto entry = warm_shaders_->functions.find(name);
            if (entry != warm_shaders_->functions.end()) {
                s->function[k] = entry->second;
                warm_shaders_->functions.erase(entry);
                if (s->function[k]) {
                    ++warm_hits_;
                    return s->function[k];
                }
            }
        }
        std::string msl, entry = "main0";
        if (std::ifstream in(path); in) {
            msl.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
        }
        if (msl.empty()) {
            msl = spirv_to_msl(s->spirv, vertex, points, entry);
            if (!msl.empty()) {
                if (cafe_thread_qos_enabled()) shader_disk_writer().enqueue(path, msl);
                else std::ofstream(path) << msl;
            }
        }
        if (msl.empty()) {
            s->failed[k] = true;
            return nil;
        }
        NSError* error = nil;
        MTLCompileOptions* options = [MTLCompileOptions new];
        options.languageVersion = MTLLanguageVersion3_1;
        const double t0 = now_seconds();
        id<MTLLibrary> lib = [device_ newLibraryWithSource:[NSString stringWithUTF8String:msl.c_str()]
                                                   options:options
                                                     error:&error];
        compile_seconds_ += now_seconds() - t0;
        if (lib == nil) {
            std::fprintf(stderr, "ttt2: gpu: Metal shader %016llx: %s\n", static_cast<unsigned long long>(s->glsl_hash),
                         error.localizedDescription.UTF8String);
            s->failed[k] = true;
            return nil;
        }
        s->function[k] = [lib newFunctionWithName:[NSString stringWithUTF8String:entry.c_str()]];
        if (s->function[k] == nil) s->failed[k] = true;
        return s->function[k];
    }

    static uint32_t pipelineBlend(uint32_t raw) {
        // RGB bits 0..12, independent-alpha flag 29 and (only then) alpha bits 16..28.
        return 0x80000000u | (raw & 0x1fffu) | ((raw & (1u << 29)) ? raw & 0x3fff0000u : 0u);
    }
    id<MTLRenderPipelineState> pipeline(const Registers& regs, Shader* vs, Shader* ps, const MTLPixelFormat* colors,
                                        uint32_t color_count, MTLPixelFormat depth, uint32_t topology_class,
                                        bool discard, uint32_t active_channels) {
        PipelineKey k;
        std::memset(&k, 0, sizeof(k));
        k.vs = vs;
        k.ps = ps;
        k.color_count = color_count;
        k.depth = static_cast<uint32_t>(depth);
        const uint32_t color_control = regs[reg::CB_COLOR_CONTROL];
        const uint32_t blend_enable = (color_control >> 8) & 0xFF;
        const bool per_mrt = (color_control >> 7) & 1;
        k.write_mask = regs[reg::CB_TARGET_MASK] & regs[reg::CB_SHADER_MASK] & active_channels;
        if (ps->info.color_written_mask != 0) k.write_mask &= ps->info.color_written_mask;
        for (uint32_t i = 0; i < color_count; ++i) {
            k.colors[i] = static_cast<uint32_t>(colors[i]);
            if (colors[i] == MTLPixelFormatInvalid) continue;
            if ((blend_enable >> i) & 1 && !is_integer(colors[i])) {
                const auto raw = regs[reg::CB_BLEND0_CONTROL + (per_mrt ? i * 4 : 0)];
                k.blend[i] = compactKeys_ ? pipelineBlend(raw) : (raw | 0x80000000u);
            }
        }
        // Omit register fields ignored by the resulting pipeline descriptor.
        if (compactKeys_ && discard) {
            k.ps = nullptr;
            k.depth = k.color_count = k.write_mask = 0;
            std::memset(k.colors, 0, sizeof k.colors);
            std::memset(k.blend, 0, sizeof k.blend);
        } else if (compactKeys_) {
            uint32_t active = 0;
            for (uint32_t i = 0; i < color_count; ++i)
                if (colors[i] != MTLPixelFormatInvalid) active |= 0xfu << (4 * i);
            k.write_mask &= active;
        }
        k.topology_class = topology_class;
        k.discard = discard;
        if (draw_cache_) {
            if (last_pipe_valid_ && last_pipe_ != nil && std::memcmp(&k, &last_pipe_key_, sizeof(k)) == 0) {
                ++dc_pipe_hits_;
                return last_pipe_;
            }
            ++dc_pipe_misses_;
        }
        const uint64_t key = fnv(&k, sizeof(k));
#if TARGET_OS_IOS
        drain_async_pipelines();
#endif
        if (auto it = pipelines_.find(key); it != pipelines_.end()) {
            if (draw_cache_ && it->second != nil) {
                last_pipe_key_ = k;
                last_pipe_ = it->second;
                last_pipe_valid_ = true;
            }
            return it->second;
        }
#if TARGET_OS_IOS
        if (host::display::active().async_shaders) {
            if (failed_pipelines_.count(key)) return nil;
            if (pending_pipelines_.count(key)) {
                last_pipe_pending_ = true;
                return nil;
            }
            MTLRenderPipelineDescriptor* d = [MTLRenderPipelineDescriptor new];
            d.rasterizationEnabled = !discard;
            d.inputPrimitiveTopology = topology_class == 0   ? MTLPrimitiveTopologyClassPoint
                                       : topology_class == 1 ? MTLPrimitiveTopologyClassLine
                                                             : MTLPrimitiveTopologyClassTriangle;
            for (uint32_t i = 0; i < color_count && !discard; ++i) {
                MTLRenderPipelineColorAttachmentDescriptor* a = d.colorAttachments[i];
                a.pixelFormat = colors[i];
                if (colors[i] == MTLPixelFormatInvalid) continue;
                const uint32_t m = (k.write_mask >> (4 * i)) & 0xF;
                a.writeMask = ((m & 1) ? MTLColorWriteMaskRed : 0) | ((m & 2) ? MTLColorWriteMaskGreen : 0) |
                              ((m & 4) ? MTLColorWriteMaskBlue : 0) | ((m & 8) ? MTLColorWriteMaskAlpha : 0);
                if (const uint32_t b = k.blend[i]) {
                    a.blendingEnabled = YES;
                    a.sourceRGBBlendFactor = blend_factor(b & 0x1F);
                    a.rgbBlendOperation = blend_op((b >> 5) & 7);
                    a.destinationRGBBlendFactor = blend_factor((b >> 8) & 0x1F);
                    if ((b >> 29) & 1) {
                        a.sourceAlphaBlendFactor = blend_factor((b >> 16) & 0x1F);
                        a.alphaBlendOperation = blend_op((b >> 21) & 7);
                        a.destinationAlphaBlendFactor = blend_factor((b >> 24) & 0x1F);
                    } else {
                        a.sourceAlphaBlendFactor = a.sourceRGBBlendFactor;
                        a.alphaBlendOperation = a.rgbBlendOperation;
                        a.destinationAlphaBlendFactor = a.destinationRGBBlendFactor;
                    }
                }
            }
            if (!discard) {
                d.depthAttachmentPixelFormat = depth;
                if (has_stencil(depth)) d.stencilAttachmentPixelFormat = depth;
            }
            start_async_pipelines();
            pending_pipelines_.insert(key);
            {
                std::lock_guard lock(async_pipe_mutex_);
                async_pipe_jobs_.push_back({key, vs, ps, topology_class == 0, discard, d});
            }
            async_pipe_cv_.notify_one();
            last_pipe_pending_ = true;
            return nil;
        }
#endif
        __strong id<MTLRenderPipelineState>& entry = pipelines_[key];
        id<MTLFunction> vf = function(vs, true, topology_class == 0);
        id<MTLFunction> ff = discard ? nil : function(ps, false, false);
        if (vf == nil || (!discard && ff == nil)) return nil;
        MTLRenderPipelineDescriptor* d = [MTLRenderPipelineDescriptor new];
        d.vertexFunction = vf;
        d.fragmentFunction = ff;
        d.rasterizationEnabled = !discard;
        d.inputPrimitiveTopology = topology_class == 0   ? MTLPrimitiveTopologyClassPoint
                                   : topology_class == 1 ? MTLPrimitiveTopologyClassLine
                                                         : MTLPrimitiveTopologyClassTriangle;
        for (uint32_t i = 0; i < color_count && !discard; ++i) {
            MTLRenderPipelineColorAttachmentDescriptor* a = d.colorAttachments[i];
            a.pixelFormat = colors[i];
            if (colors[i] == MTLPixelFormatInvalid) continue;
            const uint32_t m = (k.write_mask >> (4 * i)) & 0xF;
            a.writeMask = ((m & 1) ? MTLColorWriteMaskRed : 0) | ((m & 2) ? MTLColorWriteMaskGreen : 0) |
                          ((m & 4) ? MTLColorWriteMaskBlue : 0) | ((m & 8) ? MTLColorWriteMaskAlpha : 0);
            if (const uint32_t b = k.blend[i]) {
                a.blendingEnabled = YES;
                a.sourceRGBBlendFactor = blend_factor(b & 0x1F);
                a.rgbBlendOperation = blend_op((b >> 5) & 7);
                a.destinationRGBBlendFactor = blend_factor((b >> 8) & 0x1F);
                if ((b >> 29) & 1) {
                    a.sourceAlphaBlendFactor = blend_factor((b >> 16) & 0x1F);
                    a.alphaBlendOperation = blend_op((b >> 21) & 7);
                    a.destinationAlphaBlendFactor = blend_factor((b >> 24) & 0x1F);
                } else {
                    a.sourceAlphaBlendFactor = a.sourceRGBBlendFactor;
                    a.alphaBlendOperation = a.rgbBlendOperation;
                    a.destinationAlphaBlendFactor = a.destinationRGBBlendFactor;
                }
            }
        }
        if (!discard) {
            d.depthAttachmentPixelFormat = depth;
            if (has_stencil(depth)) d.stencilAttachmentPixelFormat = depth;
        }
        NSError* error = nil;
        const double t0 = now_seconds();
        entry = [device_ newRenderPipelineStateWithDescriptor:d error:&error];
        const double elapsed = now_seconds() - t0;
        compile_seconds_ += elapsed;
        max_pipeline_ = std::max(max_pipeline_, elapsed);
        if (entry == nil) {
            static int said = 0;
            if (said++ < 20) std::fprintf(stderr, "ttt2: gpu: Metal pipeline: %s\n", error.localizedDescription.UTF8String);
        } else if (draw_cache_) {
            last_pipe_key_ = k;
            last_pipe_ = entry;
            last_pipe_valid_ = true;
        }
        return entry;
    }

    id<MTLDepthStencilState> depth_stencil(uint32_t depth_control, bool has_depth, bool stencil_aspect, uint32_t ref,
                                           uint32_t ref_bf) {
        const uint32_t key_words[5] = {has_depth ? depth_control : 0, has_depth, stencil_aspect, (ref >> 8) & 0xFFFF,
                                       (ref_bf >> 8) & 0xFFFF};
        if (draw_cache_) {
            if (last_dss_valid_ && last_dss_ != nil && std::memcmp(key_words, last_dss_words_, sizeof(key_words)) == 0) {
                ++dc_dss_hits_;
                return last_dss_;
            }
            ++dc_dss_misses_;
        }
        const uint64_t key = fnv(key_words, sizeof(key_words));
        if (auto it = dss_.find(key); it != dss_.end()) {
            if (draw_cache_ && it->second != nil) {
                std::memcpy(last_dss_words_, key_words, sizeof(key_words));
                last_dss_ = it->second;
                last_dss_valid_ = true;
            }
            return it->second;
        }
        MTLDepthStencilDescriptor* d = [MTLDepthStencilDescriptor new];
        if (has_depth && ((depth_control >> 1) & 1)) d.depthCompareFunction = static_cast<MTLCompareFunction>((depth_control >> 4) & 7);
        else d.depthCompareFunction = MTLCompareFunctionAlways;
        d.depthWriteEnabled = has_depth && ((depth_control >> 2) & 1);
        if (stencil_aspect && (depth_control & 1)) {
            const bool backface = (depth_control >> 7) & 1;
            const auto make = [&](uint32_t shift_func, uint32_t shift_ops, uint32_t r) {
                MTLStencilDescriptor* s = [MTLStencilDescriptor new];
                s.stencilCompareFunction = static_cast<MTLCompareFunction>((depth_control >> shift_func) & 7);
                s.stencilFailureOperation = static_cast<MTLStencilOperation>((depth_control >> shift_ops) & 7);
                s.depthStencilPassOperation = static_cast<MTLStencilOperation>((depth_control >> (shift_ops + 3)) & 7);
                s.depthFailureOperation = static_cast<MTLStencilOperation>((depth_control >> (shift_ops + 6)) & 7);
                s.readMask = (r >> 8) & 0xFF;
                s.writeMask = (r >> 16) & 0xFF;
                return s;
            };
            // Latte: STENCILFAIL at 11/23, STENCILZPASS at 14/26, STENCILZFAIL at 17/29 (gpu/vulkan/draw.cpp order).
            MTLStencilDescriptor* front = [MTLStencilDescriptor new];
            front.stencilCompareFunction = static_cast<MTLCompareFunction>((depth_control >> 8) & 7);
            front.stencilFailureOperation = static_cast<MTLStencilOperation>((depth_control >> 11) & 7);
            front.depthStencilPassOperation = static_cast<MTLStencilOperation>((depth_control >> 14) & 7);
            front.depthFailureOperation = static_cast<MTLStencilOperation>((depth_control >> 17) & 7);
            front.readMask = (ref >> 8) & 0xFF;
            front.writeMask = (ref >> 16) & 0xFF;
            MTLStencilDescriptor* back = front;
            if (backface) {
                back = [MTLStencilDescriptor new];
                back.stencilCompareFunction = static_cast<MTLCompareFunction>((depth_control >> 20) & 7);
                back.stencilFailureOperation = static_cast<MTLStencilOperation>((depth_control >> 23) & 7);
                back.depthStencilPassOperation = static_cast<MTLStencilOperation>((depth_control >> 26) & 7);
                back.depthFailureOperation = static_cast<MTLStencilOperation>((depth_control >> 29) & 7);
                back.readMask = (ref_bf >> 8) & 0xFF;
                back.writeMask = (ref_bf >> 16) & 0xFF;
            }
            (void)make;
            d.frontFaceStencil = front;
            d.backFaceStencil = back;
        }
        id<MTLDepthStencilState> s = [device_ newDepthStencilStateWithDescriptor:d];
        dss_[key] = s;
        if (draw_cache_ && s != nil) {
            std::memcpy(last_dss_words_, key_words, sizeof(key_words));
            last_dss_ = s;
            last_dss_valid_ = true;
        }
        return s;
    }

