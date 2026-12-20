// TEST 8: CPU-built sprites. Keep two real ticks on the command processor.
// The source is always big-endian VB0. Never write through a guest pointer.
struct Sprites4 {
    static bool enabled(const char* name) {
        const char* s = std::getenv(name);
        return s && s[0] == '1' && !s[1];
    }
    const bool extended=enabled("NFS_REPLAY60_T10_LIGHTS");
    const bool lights = enabled("NFS_REPLAY60_TRAFFIC_GLOW") || extended;
    const bool lamps = enabled("NFS_REPLAY60_T9_LAMPS");
    const bool clouds = enabled("NFS_REPLAY60_T9_DUST");
    unsigned fixed=0, halos=0, large=0, reshaped=0, cameraOnly=0;
    unsigned seen32[5]{}, paired32[5]{};
    static unsigned family(uint64_t vs) {
        switch(vs) {
        case 0x62b06ddb4c9b0b95ull:return 0;
        case 0xe903dcbca7096d18ull:return 1;
        case 0xac6c3453ed67bc9bull:return 2;
        case 0x59024a4118ad29abull:return 3;
        default:return 4; // b031
        }
    }
    const bool dust = enabled("NFS_REPLAY60_PARTICLES");
    enum Kind { None, Glow, Probe, Particle, Layer };
    struct V {
        float x,y,z;
        V operator+(V b) const { return {x+b.x,y+b.y,z+b.z}; }
        V operator-(V b) const { return {x-b.x,y-b.y,z-b.z}; }
        V operator*(float k) const { return {x*k,y*k,z*k}; }
        float dot(V b) const { return x*b.x+y*b.y+z*b.z; }
        float len2() const { return dot(*this); }
        V cross(V b) const { return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x}; }
    };
    struct Camera {
        V row[3], t, inv[3];
        bool load(const void* p) {
            float a[12];
            std::memcpy(a,p,sizeof a);
            for (float x : a) if (!std::isfinite(x)) return false;
            for (int i=0;i<3;++i) row[i]={a[4*i],a[4*i+1],a[4*i+2]};
            t={a[3],a[7],a[11]};
            float det=row[0].dot(row[1].cross(row[2]));
            if (!(std::abs(det)>.05f && std::abs(det)<100.f)) return false;
            for (int i=0;i<3;++i) inv[i]=row[(i+1)%3].cross(row[(i+2)%3])*(1.f/det);
            return true;
        }
        V project(V x) const { return V{row[0].dot(x),row[1].dot(x),row[2].dot(x)}+t; }
        V world(V x) const {
            x=x-t;
            return inv[0]*x.x+inv[1]*x.y+inv[2]*x.z;
        }
    };
    static V xyz(const uint8_t* v) {
        uint32_t w[3]; std::memcpy(w,v,12);
        return {std::bit_cast<float>(__builtin_bswap32(w[0])),std::bit_cast<float>(__builtin_bswap32(w[1])),
                std::bit_cast<float>(__builtin_bswap32(w[2]))};
    }
    static void put(uint8_t* dst,V p) {
        uint32_t w[]={__builtin_bswap32(std::bit_cast<uint32_t>(p.x)),__builtin_bswap32(std::bit_cast<uint32_t>(p.y)),
                      __builtin_bswap32(std::bit_cast<uint32_t>(p.z))};
        std::memcpy(dst,w,12);
    }
    static unsigned word(const uint8_t* v) { return (unsigned(v[0])<<8)|v[1]; }
    struct Batch {
        Kind kind;
        unsigned draw, stride, base, count, offset;
        uint64_t vs;
        uint32_t target;
        float sx, sy;
        unsigned output=~0u;
        float vp[16]{};
    };
    struct Frame {
        uint64_t tick=~uint64_t{0};
        std::vector<Batch> draws;
        std::vector<uint8_t> bytes;
    } frames[2];
    uint64_t built=~uint64_t{0}, hits[5]{}, samples=0;
    std::vector<uint8_t> output;
    Kind classify(uint64_t vs,uint64_t ps,uint32_t target,unsigned stride) const {
        if (lights && target==0xf4b20000 && stride==28 && vs==0x23defead966fcec4ull && ps==0x4943077eb2dbca71ull) return Glow;
        if (lights && target==0xf5f68000 && stride==16 && vs==0xb32221b6e0bcba9eull && ps==0x317666b76e8eff8cull) return Probe;
        if (lights && target==0xf5570000 && stride==28 && vs==0x0ecc97fae0d09012ull && ps==0x112cba32d25f39e9ull) return Layer;
        if (lights && (lamps || extended) && target==0xf4b20000 && stride==28 &&
            vs==0x0ecc97fae0d09012ull && ps==0x1a6170eb2608d643ull) return Layer;
        if (!dust || (target!=0xf4b20000 && target!=0xf5570000)) return None;
        if (stride==52 && vs==0xb0311b79c91b0900ull && ps==0x0c7f8b22be5542a1ull) return Particle;
        if (stride!=44) return None;
        if ((vs==0x62b06ddb4c9b0b95ull && ps==0x14375b2c1b3bca4eull) ||
            (vs==0xe903dcbca7096d18ull && ps==0xf583791b87cfa997ull) ||
            ((vs==0xac6c3453ed67bc9bull || vs==0x59024a4118ad29abull) && ps==0xa49cd0209e67dd09ull)) return Particle;
        return None;
    }
    void record(uint64_t tick,unsigned draw,Kind kind,uint64_t vs,uint32_t target,unsigned stride,
                unsigned base,unsigned count,const uint8_t* data,const void* regs) {
        auto& f=frames[tick&1];
        if (f.tick!=tick) { f.draws.clear(); f.bytes.clear(); f.tick=tick; }
        if (f.draws.size()>=256 || f.bytes.size()+count*stride>256*1024) return;
        float sx=1,sy=1;
        if (kind!=Particle) {
            float p[16];
            std::memcpy(p,static_cast<const uint8_t*>(regs)+(kind==Probe?16:32),sizeof p);
            sx=p[0]; sy=p[5];
            if (!(sx>.1f && sx<10 && sy>.1f && sy<10 && p[11]==1 && p[15]==0 && p[3]==0 && p[7]==0)) return;
        }
        f.draws.push_back({kind,draw,stride,base,count,unsigned(f.bytes.size()),vs,target,sx,sy});
        if (kind==Particle) {
            const unsigned first=vs==0x62b06ddb4c9b0b95ull ? 4 : 5;
            std::memcpy(f.draws.back().vp,static_cast<const uint8_t*>(regs)+first*16,64);
        }
        f.bytes.insert(f.bytes.end(),data,data+count*stride);
    }
    struct Quad {
        unsigned batch, first;
        V center, world, edge, rgb;
        uint64_t key;
        int mate=-1;
        float best=100, second=100;
        void consider(int i,float d) {
            if (d<best) {second=best;best=d;mate=i;}
            else if (d<second) second=d;
        }
        bool clear() const { return mate>=0 && second>best*1.18f+.0004f; }
    };
    std::vector<Quad> quads[2];
    struct Lamp { unsigned batch,first; V center,world; bool front; };
    std::vector<Lamp> layers, fixtures;
    // Stopped cars need the camera correction too. Require a pair of -1
    // sprites and two zero-tagged sprites forming the other end of a car.
    bool stoppedPair(V pos) const {
        for (size_t i=1;i<layers.size();++i) {
            const auto& p=layers[i-1]; const auto& q=layers[i];
            if (!p.front || !q.front || p.batch!=q.batch || p.first+4!=q.first ||
                ((p.world-pos).len2()>.000025f && (q.world-pos).len2()>.000025f)) continue;
            V width=q.world-p.world;
            if (width.len2()<1.f || width.len2()>4.f || std::abs(width.y)>.15f) continue;
            for (size_t j=1;j<layers.size();++j) {
                const auto& r=layers[j-1]; const auto& s=layers[j];
                if (r.front || s.front || r.batch!=s.batch || r.first+4!=s.first) continue;
                V side=r.world-p.world;
                if (side.len2()>=6.25f && side.len2()<=20.f && std::abs(side.y)<=.55f &&
                    std::abs(side.dot(width))<=.45f && (s.world-r.world-width).len2()<.01f) return true;
            }
        }
        return false;
    }
    void collect(Frame& f,const Camera& cam,std::vector<Quad>& out) {
        out.clear();
        layers.clear();
        fixtures.clear();
        for (unsigned j=0;j<f.draws.size();++j) {
            const auto& d=f.draws[j];
            if (d.kind==Probe) continue;
            if (d.kind==Particle) {
                // The same emitter can also be rendered from a different camera.
                const auto* p=d.vp;
                if ((V{p[0],p[4],p[8]}-cam.row[0]).len2()!=0 ||
                    (V{p[1],p[5],p[9]}-cam.row[1]).len2()!=0 ||
                    (V{p[3],p[7],p[11]}-cam.row[2]).len2()!=0 ||
                    (V{p[12],p[13],p[15]}-cam.t).len2()!=0) continue;
            }
            for (unsigned k=0;k+3<d.count && out.size()<1536;k+=4) {
                const auto* v=f.bytes.data()+d.offset+k*d.stride;
                V p=xyz(v),u=xyz(v+d.stride),q=xyz(v+2*d.stride),w=xyz(v+3*d.stride);
                V center=(p+u+q+w)*.25f, edge=u-p, world=center, rgb{};
                if (!(center.len2()<1.e9f && edge.len2()>.000001f && edge.len2()<10000 &&
                      ((p+q)-(u+w)).len2()<.01f)) continue;
                uint64_t key=d.vs ^ d.target;
                if (d.kind==Layer) {
                    if (d.target==0xf5570000 && layers.size()<512 && word(v+14)==0 && (word(v+12)==0xbf80 || !word(v+12)))
                        layers.push_back({j,k,center,cam.world({center.x*d.sx,center.y*d.sy,center.z}),word(v+12)!=0});
                    if (lamps && fixtures.size()<512 && !word(v+14)) {
                        unsigned tag=word(v+12);
                        if ((d.target==0xf5570000 && (tag==0xc040 || tag==0xc120 || tag==0xc080)) ||
                            (d.target==0xf4b20000 && tag==0xbfc0))
                            fixtures.push_back({j,k,center,{},false});
                    }
                    continue;
                }
                if (d.kind==Glow) {
                    if (center.z<1 || center.z>180 || std::abs(p.z-q.z)>.01f) continue;
                    world=cam.world({center.x*d.sx,center.y*d.sy,center.z});
                    rgb={float(word(v+12)),float(word(v+14)),float(word(v+16))};
                    if (!(rgb.len2()>0)) continue;
                    rgb=rgb*(1.f/std::sqrt(rgb.len2()));
                } else {
                    // Match atlas corner and emitter fields across ring rotation.
                    // +24 is stable on the two-sided sheets, animated on smoke.
                    for (int off : {20,22,30,34,42}) key=(key^word(v+off))*1099511628211ull;
                    if (word(v+42)==0xe99a || word(v+42)==0x1666)
                        key=(key^word(v+24))*1099511628211ull;
                }
                out.push_back({j,k,center,world,edge,rgb,key});
            }
        }
    }
    uint8_t* edit(Frame& f,Batch& d) {
        if (d.output==~0u) {
            d.output=unsigned(output.size());
            auto* v=f.bytes.data()+d.offset;
            output.insert(output.end(),v,v+d.stride*d.count);
        }
        return output.data()+d.output;
    }
    void prepare(uint64_t tick,const void* prev,const void* cur) {
        if (built==tick) return;
        if (samples && samples%300==0) {
            std::fprintf(stderr,"nfs: sprites4 traffic %d particles %d planned/300 glows %llu probes %llu particles %llu layers %llu\n",
                lights,dust,(unsigned long long)hits[Glow],(unsigned long long)hits[Probe],(unsigned long long)hits[Particle],
                (unsigned long long)hits[Layer]);
            hits[Glow]=hits[Probe]=hits[Particle]=hits[Layer]=0;
            if (lamps) {
                std::fprintf(stderr,"nfs: t32 lamps/300 staticProbePairs=%u halos=%u\n",fixed,halos);
                fixed=halos=0;
            }
            if (clouds) {
                std::fprintf(stderr,"nfs: t32 dust/300 paired/TV 62b0=%u/%u e903=%u/%u ac6c=%u/%u 5902=%u/%u b031=%u/%u shape=%u cameraOnly=%u dense=%u\n",
                    paired32[0],seen32[0],paired32[1],seen32[1],paired32[2],seen32[2],
                    paired32[3],seen32[3],paired32[4],seen32[4],reshaped,cameraOnly,large);
                for(int i=0;i<5;++i) paired32[i]=seen32[i]=0;
                reshaped=cameraOnly=large=0;
            }
        }
        ++samples;
        built=tick;
        output.clear();
        Frame &a=frames[(tick^1)&1], &b=frames[tick&1];
        if (!tick || a.tick!=tick-1 || b.tick!=tick) return;
        Camera ca,cb;
        if (!ca.load(prev) || !cb.load(cur)) return;
        auto& left=quads[0]; auto& right=quads[1];
        collect(a,ca,left); collect(b,cb,right);
        // Bound search including degenerate frames with hundreds of identical keys.
        std::array<int,1024> head;
        std::array<int,1536> link;
        head.fill(-1);
        auto bucket=[](uint64_t k){return (k^(k>>17)^(k>>31))&1023;};
        if (left.size()>link.size() || right.size()>link.size()) return;
        if (left.size()>1024 || right.size()>1024) {
            if (!clouds || !dust) return;
            ++large;
        }
        for (unsigned i=0;i<left.size();++i) {
            auto& h=head[bucket(left[i].key)]; link[i]=h; h=int(i);
        }
        for (unsigned j=0;j<right.size();++j) {
            auto& y=right[j];
            const auto& db=b.draws[y.batch];
            for (int i=head[bucket(y.key)];i>=0;i=link[i]) {
                auto& x=left[i];
                const auto& da=a.draws[x.batch];
                if (y.key!=x.key || db.vs!=da.vs || db.target!=da.target) continue;
                float dist=(y.world-x.world).len2();
                if (!(dist<6.25f)) continue;
                if (db.kind==Glow) {
                    if (dist>.000625f && x.rgb.dot(y.rgb)<.96f) continue;
                } else {
                    const auto* vb=b.bytes.data()+db.offset+y.first*db.stride;
                    const bool sheet=word(vb+42)==0xe99a || word(vb+42)==0x1666;
                    if (dist>(sheet ? 1.44f : .36f)) continue;
                    float la=x.edge.len2(),lb=y.edge.len2();
                    if (la>lb*2.25f || lb>la*2.25f || x.edge.dot(y.edge)<.65f*std::sqrt(la*lb)) continue;
                }
                x.consider(int(j),dist); y.consider(i,dist);
            }
        }
        Batch* probe=nullptr;
        unsigned probes=0;
        for (auto& d:b.draws) if (d.kind==Probe) {probe=&d;++probes;}
        for (unsigned j=0;j<right.size();++j) {
            auto& y=right[j];
            auto& db=b.draws[y.batch];
            const auto* v=b.bytes.data()+db.offset+y.first*db.stride;
            const bool tracked=clouds && db.kind==Particle;
            const bool cloud=tracked && family(db.vs)!=0 && word(v+42)!=0xe99a && word(v+42)!=0x1666;
            if (tracked) ++seen32[family(db.vs)];
            if (!y.clear() || !left[y.mate].clear() || left[y.mate].mate!=int(j)) {
                // Untracked births have no velocity, but the TV camera is known.
                if (cloud) {
                    V h=(ca.project(y.world)+cb.project(y.world))*.5f;
                    if (!(h.z>.5f && h.len2()<1.e8f)) continue;
                    V delta=cb.world(h)-y.center;
                    if (!(delta.len2()<100.f)) continue;
                    auto* dst=edit(b,db)+y.first*db.stride;
                    for (unsigned k=0;k<4;++k) put(dst+k*db.stride,xyz(v+k*db.stride)+delta);
                    ++cameraOnly;
                }
                continue;
            }
            auto& x=left[y.mate];
            V mid=(x.world+y.world)*.5f;
            V clip=(ca.project(mid)+cb.project(mid))*.5f;
            if (!(clip.z>.5f && clip.len2()<1.e8f)) continue;
            V g{};
            if (db.kind==Glow) {
                if (probes!=1) continue;
                const bool stationary=y.best<.000625f && !stoppedPair(y.world);
                if (stationary) {
                    if (!lamps || y.best>.000225f || x.rgb.dot(y.rgb)<.98f) continue;
                    // Hold the fixture in world space, never hold its B screen position.
                    clip=(ca.project(y.world)+cb.project(y.world))*.5f;
                    if (!(clip.z>.5f && clip.len2()<1.e8f)) continue;
                }
                // UV selects a visibility texel, not a stable light ID. Cross-check
                // against the current 3D light and the half-metre depth bias.
                unsigned u=word(v+24),t=word(v+26);
                if (u%128!=64 || t%128!=64 || u>=4096 || t>=4096) continue;
                unsigned slot=(t/128)*32+u/128;
                if (slot>=probe->count || probe->sx!=db.sx || probe->sy!=db.sy) continue;
                V old=xyz(b.bytes.data()+probe->offset+slot*16);
                V expect=y.center*(1.f-.5f/std::sqrt(y.center.len2()));
                if (!((old-expect).len2()<.0004f)) continue;
                g={clip.x/db.sx,clip.y/db.sy,clip.z};
                if (!((g-y.center).len2()<100.f)) continue;
                put(edit(b,*probe)+slot*16,g*(1.f-.5f/std::sqrt(g.len2())));
                ++hits[Probe];
                if (stationary) {
                    ++fixed;
                    for (const auto& l:fixtures) {
                        auto& d=b.draws[l.batch];
                        if (d.sx!=db.sx || d.sy!=db.sy || !((l.center-y.center).len2()<.000025f)) continue;
                        const auto* src=b.bytes.data()+d.offset+l.first*d.stride;
                        auto* dst=edit(b,d)+l.first*d.stride;
                        for (unsigned k=0;k<4;++k) put(dst+k*d.stride,xyz(src+k*d.stride)+(g-y.center));
                        ++halos;
                    }
                }
                for (const auto& l:layers) {
                    auto& d=b.draws[l.batch];
                    if (!l.front || d.sx!=db.sx || d.sy!=db.sy || !((l.center-y.center).len2()<.000025f)) continue;
                    const auto* src=b.bytes.data()+d.offset+l.first*d.stride;
                    auto* dst=edit(b,d)+l.first*d.stride;
                    for (unsigned k=0;k<4;++k) put(dst+k*d.stride,xyz(src+k*d.stride)+(g-y.center));
                    ++hits[Layer];
                }
            } else {
                // Particle c4/c5 holds transposed B VP. Express the half-camera
                // center in that basis. Only the optional cloud path moves births.
                g=cb.world(clip);
                if (!((g-y.center).len2()<100.f)) continue;
            }
            V delta=g-y.center;
            auto* dst=edit(b,db)+y.first*db.stride;
            float scale=1.f;
            if (tracked) ++paired32[family(db.vs)];
            if (cloud) {
                // Interpolate expansion only for uniformly growing/shrinking quads.
                // Keep B orientation, colour, UV, age and all packed fields.
                const auto& da=a.draws[x.batch];
                const auto* u=a.bytes.data()+da.offset+x.first*da.stride;
                V ax=xyz(u+3*da.stride)-xyz(u), ay=xyz(v+3*db.stride)-xyz(v);
                float r=std::sqrt(x.edge.len2()/y.edge.len2());
                if (r>.8f && r<1.25f && std::abs(r-1.f)>.001f && ay.len2()>.000001f &&
                    std::abs(ax.len2()-r*r*ay.len2())<.025f*ay.len2() &&
                    ax.dot(ay)>.95f*r*ay.len2() && x.edge.dot(y.edge)>.95f*r*y.edge.len2()) {
                    scale=(1.f+r)*.5f;
                    ++reshaped;
                }
            }
            for (unsigned k=0;k<4;++k) {
                V p=xyz(v+k*db.stride);
                put(dst+k*db.stride,scale==1.f ? p+delta : g+(p-y.center)*scale);
            }
            ++hits[db.kind];
        }
    }
};


double now_seconds() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

uint64_t fnv(const void* data, size_t size, uint64_t h = 0xCBF29CE484222325ull) {
    const auto* p = static_cast<const uint8_t*>(data);
    for (size_t i = 0; i < size; ++i) h = (h ^ p[i]) * 0x100000001B3ull;
    return h;
}

void report_once(const char* what, uint32_t value) {
    static std::vector<std::pair<std::string, uint32_t>> seen;
    for (const auto& s : seen) {
        if (s.first == what && s.second == value) return;
    }
    seen.emplace_back(what, value);
    std::fprintf(stderr, "ttt2: gpu: %s (0x%X) (Metal)\n", what, value);
}

// The title's size in image pixels at `scale`, as gpu/vulkan/renderer.h's scaled().
uint32_t scaled(uint32_t n, float scale) {
    const double v = static_cast<double>(n) * scale;
    const double r = std::round(v);
    return std::fabs(v - r) < 1e-3 ? static_cast<uint32_t>(r) : static_cast<uint32_t>(std::ceil(v));
}

// Address of the level a color/depth buffer view renders to (gpu/vulkan/targets.cpp).
uint32_t view_address(const gx2::Surface& s, uint32_t view_mip) {
    uint32_t address = s.image;
    if (view_mip != 0) {
        address = s.mipmaps;
        if (view_mip > 1) address += s.mip_level_offset[view_mip - 1];
    }
    if (gx2::is_macro_tiled(s.tile_mode) && view_mip < ((s.swizzle >> 16) & 0xFF)) address ^= s.swizzle & 0xFFFF;
    return address;
}

uint32_t strip_swizzle(uint32_t address, uint32_t tile_mode) {
    return gx2::is_macro_tiled(tile_mode) ? address & ~0x700u : address;
}

uint32_t field(uint32_t v, uint32_t shift, uint32_t bits) { return (v & ((1u << bits) - 1)) << shift; }

// The color buffer registers of a surface's level (gpu/vulkan/targets.cpp).
void surface_level_registers(const gx2::Surface& s, uint32_t level, uint32_t& base, uint32_t& size, uint32_t& info) {
    const gx2::SurfaceInfo li = gx2::surface_info(s, level);
    base = view_address(s, level) >> 8;
    size = field(li.pitch / 8 - 1, 0, 10) | field(li.pitch * li.height / 64 - 1, 10, 20);
    const uint32_t type = gx2::surface_format::type(s.format);
    uint32_t number = 0;
    switch (type) {
    case gx2::surface_format::kTypeSnorm: number = 1; break;
    case gx2::surface_format::kTypeUint: number = 4; break;
    case gx2::surface_format::kTypeSint: number = 5; break;
    case gx2::surface_format::kTypeSrgb: number = 6; break;
    case gx2::surface_format::kTypeFloat: number = 7; break;
    default: break;
    }
    info = field(s.format & 0x3F, 2, 6) | field(li.tile_mode, 8, 4) | field(number, 12, 3);
}

uint32_t db_format_of(uint32_t format) {
    switch (format) {
    case gx2::surface_format::kUnormR16: return 1;
    case gx2::surface_format::kFloatR32: return 6;
    case gx2::surface_format::kFloatD24S8: return 5;
    case gx2::surface_format::kFloatX8X24: return 7;
    default: return 3;
    }
}

// The Vulkan format the shared rules chose, as Metal's (MoltenVK's mapping, for the formats GX2 surfaces use).
MTLPixelFormat metal_format(VkFormat f) {
    switch (f) {
    case VK_FORMAT_R8_UNORM: return MTLPixelFormatR8Unorm;
    case VK_FORMAT_R8_SNORM: return MTLPixelFormatR8Snorm;
    case VK_FORMAT_R8_UINT: return MTLPixelFormatR8Uint;
    case VK_FORMAT_R8_SINT: return MTLPixelFormatR8Sint;
    case VK_FORMAT_R8_SRGB: return MTLPixelFormatR8Unorm_sRGB;
    case VK_FORMAT_R8G8_UNORM: return MTLPixelFormatRG8Unorm;
    case VK_FORMAT_R8G8_SNORM: return MTLPixelFormatRG8Snorm;
    case VK_FORMAT_R8G8_UINT: return MTLPixelFormatRG8Uint;
    case VK_FORMAT_R8G8_SINT: return MTLPixelFormatRG8Sint;
    case VK_FORMAT_R8G8_SRGB: return MTLPixelFormatRG8Unorm_sRGB;
    case VK_FORMAT_B5G6R5_UNORM_PACK16: return MTLPixelFormatB5G6R5Unorm;
    case VK_FORMAT_A1R5G5B5_UNORM_PACK16: return MTLPixelFormatA1BGR5Unorm;
    case VK_FORMAT_R4G4B4A4_UNORM_PACK16: return MTLPixelFormatABGR4Unorm;
    case VK_FORMAT_R16_UNORM: return MTLPixelFormatR16Unorm;
    case VK_FORMAT_R16_SNORM: return MTLPixelFormatR16Snorm;
    case VK_FORMAT_R16_UINT: return MTLPixelFormatR16Uint;
    case VK_FORMAT_R16_SINT: return MTLPixelFormatR16Sint;
    case VK_FORMAT_R16_SFLOAT: return MTLPixelFormatR16Float;
    case VK_FORMAT_R32_UINT: return MTLPixelFormatR32Uint;
    case VK_FORMAT_R32_SINT: return MTLPixelFormatR32Sint;
    case VK_FORMAT_R32_SFLOAT: return MTLPixelFormatR32Float;
    case VK_FORMAT_R16G16_UNORM: return MTLPixelFormatRG16Unorm;
    case VK_FORMAT_R16G16_SNORM: return MTLPixelFormatRG16Snorm;
    case VK_FORMAT_R16G16_UINT: return MTLPixelFormatRG16Uint;
    case VK_FORMAT_R16G16_SINT: return MTLPixelFormatRG16Sint;
    case VK_FORMAT_R16G16_SFLOAT: return MTLPixelFormatRG16Float;
    case VK_FORMAT_B10G11R11_UFLOAT_PACK32: return MTLPixelFormatRG11B10Float;
    case VK_FORMAT_A2B10G10R10_UNORM_PACK32: return MTLPixelFormatRGB10A2Unorm;
    case VK_FORMAT_A2B10G10R10_UINT_PACK32: return MTLPixelFormatRGB10A2Uint;
    case VK_FORMAT_R8G8B8A8_UNORM: return MTLPixelFormatRGBA8Unorm;
    case VK_FORMAT_R8G8B8A8_SNORM: return MTLPixelFormatRGBA8Snorm;
    case VK_FORMAT_R8G8B8A8_UINT: return MTLPixelFormatRGBA8Uint;
    case VK_FORMAT_R8G8B8A8_SINT: return MTLPixelFormatRGBA8Sint;
    case VK_FORMAT_R8G8B8A8_SRGB: return MTLPixelFormatRGBA8Unorm_sRGB;
    case VK_FORMAT_R32G32_UINT: return MTLPixelFormatRG32Uint;
    case VK_FORMAT_R32G32_SINT: return MTLPixelFormatRG32Sint;
    case VK_FORMAT_R32G32_SFLOAT: return MTLPixelFormatRG32Float;
    case VK_FORMAT_R16G16B16A16_UNORM: return MTLPixelFormatRGBA16Unorm;
    case VK_FORMAT_R16G16B16A16_SNORM: return MTLPixelFormatRGBA16Snorm;
    case VK_FORMAT_R16G16B16A16_UINT: return MTLPixelFormatRGBA16Uint;
    case VK_FORMAT_R16G16B16A16_SINT: return MTLPixelFormatRGBA16Sint;
    case VK_FORMAT_R16G16B16A16_SFLOAT: return MTLPixelFormatRGBA16Float;
    case VK_FORMAT_R32G32B32A32_UINT: return MTLPixelFormatRGBA32Uint;
    case VK_FORMAT_R32G32B32A32_SINT: return MTLPixelFormatRGBA32Sint;
    case VK_FORMAT_R32G32B32A32_SFLOAT: return MTLPixelFormatRGBA32Float;
    case VK_FORMAT_BC1_RGBA_UNORM_BLOCK: return MTLPixelFormatBC1_RGBA;
    case VK_FORMAT_BC1_RGBA_SRGB_BLOCK: return MTLPixelFormatBC1_RGBA_sRGB;
    case VK_FORMAT_BC2_UNORM_BLOCK: return MTLPixelFormatBC2_RGBA;
    case VK_FORMAT_BC2_SRGB_BLOCK: return MTLPixelFormatBC2_RGBA_sRGB;
    case VK_FORMAT_BC3_UNORM_BLOCK: return MTLPixelFormatBC3_RGBA;
    case VK_FORMAT_BC3_SRGB_BLOCK: return MTLPixelFormatBC3_RGBA_sRGB;
    case VK_FORMAT_BC4_UNORM_BLOCK: return MTLPixelFormatBC4_RUnorm;
    case VK_FORMAT_BC4_SNORM_BLOCK: return MTLPixelFormatBC4_RSnorm;
    case VK_FORMAT_BC5_UNORM_BLOCK: return MTLPixelFormatBC5_RGUnorm;
    case VK_FORMAT_BC5_SNORM_BLOCK: return MTLPixelFormatBC5_RGSnorm;
    // Depth: Apple GPUs have no 24-bit depth; the shared rules already pick 32-bit float for it.
    case VK_FORMAT_D16_UNORM: return MTLPixelFormatDepth16Unorm;
    case VK_FORMAT_D32_SFLOAT: return MTLPixelFormatDepth32Float;
    case VK_FORMAT_D32_SFLOAT_S8_UINT: return MTLPixelFormatDepth32Float_Stencil8;
    default: return MTLPixelFormatInvalid;
    }
}

bool has_stencil(MTLPixelFormat f) { return f == MTLPixelFormatDepth32Float_Stencil8; }

bool is_integer(MTLPixelFormat f) {
    switch (f) {
    case MTLPixelFormatR8Uint: case MTLPixelFormatR8Sint: case MTLPixelFormatRG8Uint: case MTLPixelFormatRG8Sint:
    case MTLPixelFormatRGBA8Uint: case MTLPixelFormatRGBA8Sint: case MTLPixelFormatR16Uint: case MTLPixelFormatR16Sint:
    case MTLPixelFormatRG16Uint: case MTLPixelFormatRG16Sint: case MTLPixelFormatRGBA16Uint:
    case MTLPixelFormatRGBA16Sint: case MTLPixelFormatR32Uint: case MTLPixelFormatR32Sint: case MTLPixelFormatRG32Uint:
    case MTLPixelFormatRG32Sint: case MTLPixelFormatRGBA32Uint: case MTLPixelFormatRGBA32Sint:
    case MTLPixelFormatRGB10A2Uint:
        return true;
    default: return false;
    }
}

MTLBlendFactor blend_factor(uint32_t f) {
    switch (f) {
    case 0: return MTLBlendFactorZero;
    case 1: return MTLBlendFactorOne;
    case 2: return MTLBlendFactorSourceColor;
    case 3: return MTLBlendFactorOneMinusSourceColor;
    case 4: return MTLBlendFactorSourceAlpha;
    case 5: return MTLBlendFactorOneMinusSourceAlpha;
    case 6: return MTLBlendFactorDestinationAlpha;
    case 7: return MTLBlendFactorOneMinusDestinationAlpha;
    case 8: return MTLBlendFactorDestinationColor;
    case 9: return MTLBlendFactorOneMinusDestinationColor;
    case 10: return MTLBlendFactorSourceAlphaSaturated;
    case 13: return MTLBlendFactorBlendColor;
    case 14: return MTLBlendFactorOneMinusBlendColor;
    case 15: return MTLBlendFactorSource1Color;
    case 16: return MTLBlendFactorOneMinusSource1Color;
    case 17: return MTLBlendFactorSource1Alpha;
    case 18: return MTLBlendFactorOneMinusSource1Alpha;
    case 19: return MTLBlendFactorBlendAlpha;
    case 20: return MTLBlendFactorOneMinusBlendAlpha;
    default:
        report_once("unsupported blend factor", f);
        return MTLBlendFactorOne;
    }
}

MTLBlendOperation blend_op(uint32_t f) {
    switch (f) {
    case 1: return MTLBlendOperationSubtract;
    case 2: return MTLBlendOperationMin;
    case 3: return MTLBlendOperationMax;
    case 4: return MTLBlendOperationReverseSubtract;
    default: return MTLBlendOperationAdd;
    }
}

