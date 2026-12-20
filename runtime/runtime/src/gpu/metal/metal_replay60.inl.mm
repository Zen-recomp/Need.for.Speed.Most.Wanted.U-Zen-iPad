    // ---- NFS_REPLAY60=1 (measuring, off by default): every title frame is rendered a second time from the
    // command processor's frame log (command_processor.cpp replay_frame), the replay's image shown first and
    // the real one 1/60 s later. Stage A of "title at 30, render at 60": the replay uses this frame's constants
    // as they are (no blending yet), so it measures whether a second render fits on the CPU and GPU. Nothing
    // the title can see changes: no write-backs, no guest-memory bookkeeping, no stream-out, no DRC image.
    const int replay60_mode_ = [this] {
#if TARGET_OS_IOS
        return 0; // no pre-enqueued replay buffers on the device queues
#endif
        const char* e = std::getenv("NFS_REPLAY60");
        const int mode = e && (e[0] == '1' || e[0] == '2') ? e[0] - '0' : 0;
        if (mode && interp_requested_) {
            std::fprintf(stderr, "nfs: replay60: off (NFS_METALFX_INTERP is on; use one of them)\n");
            return 0;
        }
        if (mode == 1) std::fprintf(stderr, "nfs: replay60: every title frame rendered twice (measuring, no blending)\n");
        if (mode == 2) std::fprintf(stderr, "nfs: replay60: every title frame rendered twice, 3D constants blended halfway\n");
        return mode;
    }();
    const bool replay60_ = replay60_mode_ > 0;
    const bool replay_blend_ = replay60_mode_ == 2;
    const unsigned position_only_ = [this] {
        const char* s = std::getenv("NFS_REPLAY60_POSONLY");
        if (!replay_blend_ || !s) return 0u;
        if (!std::strcmp(s, "1")) return 1u;
        if (!std::strcmp(s, "3")) { // 2 + every other draw (lighting, full-screen passes) and the PS bank, row-guarded
            std::fprintf(stderr, "nfs: replay60: POSONLY=3: lighting and full-screen passes follow the in-between camera\n");
            return 3u;
        }
        if (!std::strcmp(s, "4")) { // selective: the shared TV camera (+ NFS_REPLAY60_OBJ=1 paired objects) only
            std::fprintf(stderr, "nfs: replay60: POSONLY=4: selective, the TV camera blended halfway%s\n",
                         std::getenv("NFS_REPLAY60_OBJ") ? " + paired objects" : "");
            return 4u;
        }
        return !std::strcmp(s, "2") ? 2u : 0u;
    }();
    const uint64_t position_report_frame_ = [] {
        const char* s = std::getenv("NFS_REPLAY60_REPORT_FRAME");
        return s ? std::strtoull(s, nullptr, 10) : 1800ull;
    }();
    bool position_report_done_ = false;
    std::array<uint64_t,std::size(proof_names)> original_counts_{}, selected_counts_{};
    void report_position_coverage() {
        if (!position_only_ || position_report_done_ || !position_analyzed_) return;
        position_report_done_ = true;
        std::fprintf(stderr, "r60coverage mode=%u frame=%llu VS-variants=%llu\n", position_only_,
                     (unsigned long long)frame_number_, (unsigned long long)position_analyzed_);
        for (unsigned i = 0; i < original_counts_.size(); ++i) {
            std::fprintf(stderr, "r60reason %s task15=%llu active=%llu\n", proof_names[i],
                         (unsigned long long)original_counts_[i], (unsigned long long)selected_counts_[i]);
        }
        struct Rank { uint64_t count = 0; const Shader* busiest = nullptr; };
        std::unordered_map<uint64_t,Rank> by_hash;
        for (const auto& entry : shaders_by_glsl_) {
            const Shader* s = entry.second.get();
            if (!s->replay_draw_count) continue;
            Rank& r = by_hash[s->glsl_hash];
            r.count += s->replay_draw_count;
            if (!r.busiest || r.busiest->replay_draw_count < s->replay_draw_count) r.busiest = s;
        }
        std::vector<Rank> ranked;
        for (const auto& entry : by_hash) ranked.push_back(entry.second);
        std::sort(ranked.begin(), ranked.end(), [](const Rank& a, const Rank& b) {
            if (a.count != b.count) return a.count > b.count;
            return a.busiest->glsl_hash < b.busiest->glsl_hash;
        });
        for (size_t i = 0; i < std::min<size_t>(10, ranked.size()); ++i) {
            const Rank& r = ranked[i];
            const Shader& s = *r.busiest;
            std::fprintf(stderr, "r60top %zu vs=%016llx draws=%llu busiest_variant=%llu task15=%s active=%s rows=%zu\n",
                         i+1, (unsigned long long)s.glsl_hash, (unsigned long long)r.count,
                         (unsigned long long)s.replay_draw_count, proof_names[static_cast<unsigned>(s.original_reason)],
                         proof_names[static_cast<unsigned>(s.selected_reason)], s.info.position_regs.count());
        }
    }
    uint64_t position_analyzed_ = 0, position_known_ = 0;
    uint64_t position_draws_ = 0, position_moved_ = 0;

    // ---- NFS_REPLAY60=2 (stage B): the replay's 3D (depth-tested) draws read their constant blocks (uniform
    // blocks and buffer resources) blended halfway between the previous frame's copy and this frame's
    // (gpu/replay_blend.h, the Vulkan renderer's rules). A real frame records its draws (a key: shaders, count,
    // targets, primitive) and copies of their blocks on the CPU; the replay pairs each 3D draw with the previous
    // frame's draw of the same key, in order, blends the blocks that changed into a GPU ring and points the draw
    // at them. Real frames read guest memory as before. Fewer than half the 3D draws paired (a cut): no blending.
    // Moving props are independent of object-row sharing. Pool 8-row depth and
    // 9-row colour draws by mesh and exact transform xyz. Keep each draw's own w.
    struct Props29 {
        using Mesh = std::array<uint64_t,3>; // VB0, index address, count
        using P = std::array<float,3>;
        using Pose = std::array<P,4>;
        struct Bank { Mesh mesh; Pose pose; unsigned draw,rows; };
        struct Body {
            Mesh mesh; Pose pose; unsigned first,end,passes;
            bool used=false;
        };
        struct Track { Mesh mesh; Pose pose; P velocity; };
        struct Frame {
            std::vector<Bank> banks;
            std::vector<Body> bodies;
            void clear(){ banks.clear(); bodies.clear(); }
            void add(Mesh mesh,unsigned draw,const uint8_t* data,unsigned n){
                if(!mesh[0] || !mesh[1] || !mesh[2] || !data || (n!=128 && n!=144))return;
                Pose pose;
                for(int i=0;i<4;++i){
                    float row[4];
                    std::memcpy(row,data+n-64+16*i,16);
                    if(row[3]!=1.f)return;
                    for(int k=0;k<3;++k){
                        if(!std::isfinite(row[k]))return;
                        pose[i][k]=row[k];
                    }
                }
                for(int i=0;i<3;++i)for(int j=0;j<=i;++j)
                    if(!(std::abs(dot(pose[i],pose[j])-(i==j?1.f:0.f))<.002f))return;
                banks.push_back({mesh,pose,draw,n/16});
            }
            void group(){
                std::sort(banks.begin(),banks.end(),[](const Bank& a,const Bank& b){
                    return a.mesh!=b.mesh ? a.mesh<b.mesh : a.pose<b.pose;
                });
                for(unsigned i=0;i<banks.size();){
                    const auto& a=banks[i];
                    unsigned j=i,passes=0;
                    do { passes|=banks[j++].rows==8?1u:2u; }
                    while(j<banks.size() && a.mesh==banks[j].mesh && a.pose==banks[j].pose);
                    bodies.push_back({a.mesh,a.pose,i,j,passes});
                    i=j;
                }
            }
        } oldFrame,newFrame;
        std::vector<Track> tracks;
        uint64_t last=~uint64_t{0};
        std::unordered_map<unsigned,Pose> output;
        static P sub(P a,P b){for(int k=0;k<3;++k)a[k]-=b[k];return a;}
        static float dot(P a,P b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
        static float dist(P a,P b){P d=sub(a,b);return std::sqrt(dot(d,d));}
        static P cross(P a,P b){return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};}
        static float trace(const Pose& a,const Pose& b){return dot(a[0],b[0])+dot(a[1],b[1])+dot(a[2],b[2]);}
        static float hand(const Pose& t){return dot(cross(t[0],t[1]),t[2]);}
        // TEST 9. For theta < 60 degrees, sum cross(Ai,Bi) = 2 sin(theta) axis.
        // Rotate each axis by theta/2, including for reflected orthonormal frames.
        static Pose rigidHalf(const Pose& a,const Pose& b){
            const float c=std::sqrt(std::min(1.f,.25f*(1.f+trace(a,b))));
            P v{};
            for(int i=0;i<3;++i){
                P term=cross(a[i],b[i]);
                for(int k=0;k<3;++k)v[k]+=term[k]/(4.f*c);
            }
            Pose g=a;
            for(int i=0;i<3;++i){
                P u=cross(v,a[i]), w=cross(v,u);
                for(int k=0;k<3;++k)g[i][k]+=u[k]+w[k]/(1.f+c);
                g[3][i]=(a[3][i]+b[3][i])*.5f;
            }
            return g;
        }
        const bool falling=Sprites4::enabled("NFS_REPLAY60_T10_PROPS");
        unsigned moving33=0,single33=0,changed33=0,refused33=0,absent33=0,over33=0;
        std::vector<std::pair<Pose,Pose>> links33;
        void fall33(uint64_t tick){
            links33.clear();
            const auto& a=oldFrame.bodies;
            const auto& b=newFrame.bodies;
            struct Choice {
                int id=-1;
                float best=1e6f,second=1e6f;
                void add(int i,float v){
                    if(v<best){second=best;best=v;id=i;}
                    else second=std::min(second,v);
                }
                bool clear()const{return id>=0 && second>best*1.35f+.12f;}
            };
            // Stationary instances were removed on both sides. A full mesh ID
            // may survive a lost depth pass or a different material count.
            std::vector<Track> next;
            if(a.size()<=128 && b.size()<=128){
                Choice left[128],right[128];
                for(unsigned i=0;i<a.size();++i){
                    const auto& x=a[i];
                    P estimate=x.pose[3];
                    bool prediction=false;
                    if(last+1==tick)for(const auto& t:tracks)
                        if(t.mesh==x.mesh && t.pose==x.pose){
                            for(int k=0;k<3;++k)estimate[k]+=t.velocity[k];
                            prediction=true;break;
                        }
                    for(unsigned j=0;j<b.size();++j){
                        const auto& y=b[j];
                        if(x.mesh!=y.mesh || !(x.passes&y.passes))continue;
                        const float gap=dist(x.pose[3],y.pose[3]), tr=trace(x.pose,y.pose);
                        if(hand(x.pose)*hand(y.pose)<=0 || !(gap<3.f) || !(tr>0.f)){
                            ++fast;continue; // reject at 120 degrees, before the half-turn singularity
                        }
                        const float err=dist(estimate,y.pose[3]);
                        // Require separation even when extrapolating a recent track.
                        if(!prediction && gap>1.5f && tr>2.998f)continue;
                        float score=gap+.18f*std::sqrt(std::max(0.f,3.f-tr));
                        if(prediction && err<.55f)score=.35f*score+.65f*err;
                        left[i].add(j,score);right[j].add(i,score);
                    }
                }
                for(unsigned j=0;j<b.size();++j){
                    const auto& y=b[j];
                    int source=-1;
                    bool conflict=false;
                    // One decision per exact current pose, including submeshes
                    // with no surviving draw on A. Reject joins and splits.
                    for(unsigned k=0;k<b.size();++k)if(b[k].pose==y.pose){
                        const auto& q=right[k];
                        if(q.id<0)continue;
                        if(!q.clear() || !left[q.id].clear() || left[q.id].id!=int(k) ||
                           (source>=0 && a[source].pose!=a[q.id].pose)){conflict=true;break;}
                        source=q.id;
                    }
                    if(source<0){++absent33;continue;}
                    const auto& x=a[source];
                    for(unsigned i=0;i<a.size();++i)if(a[i].pose==x.pose && left[i].id>=0 &&
                        b[left[i].id].pose!=y.pose)conflict=true;
                    if(conflict){++refused33;continue;}
                    const Pose g=rigidHalf(x.pose,y.pose);
                    if(y.passes!=3 || x.passes!=3)++single33;
                    if(x.end-x.first!=y.end-y.first || x.passes!=y.passes)++changed33;
                    ++moving33;
                    links33.emplace_back(x.pose,y.pose);
                    next.push_back({y.mesh,y.pose,sub(y.pose[3],x.pose[3])});
                    for(unsigned k=y.first;k<y.end;++k)output.emplace(newFrame.banks[k].draw,g);
                }
            }else ++over33;
            // Refusals must bypass unrelated generic row sharing as well.
            for(const auto& y:b)for(unsigned k=y.first;k<y.end;++k)
                output.try_emplace(newFrame.banks[k].draw,y.pose);
            tracks.swap(next);last=tick;
            if(++samples%300==0){
                std::fprintf(stderr,"nfs: t33 props/300 rigid=%u single=%u changedPass=%u ambiguous=%u noPair=%u limitTests=%u overflow=%u\n",
                    moving33,single33,changed33,refused33,absent33,fast,over33);
                moving33=single33=changed33=refused33=absent33=fast=over33=0;
            }
        }
        const bool strict=Sprites4::enabled("NFS_REPLAY60_T9_PROPS");
        unsigned samples=0, paired=0, fast=0, held=0, split=0;
        void strictBuild(const P* vehicle){
            const auto& a=oldFrame.bodies;
            const auto& b=newFrame.bodies;
            // Repeated signs can cross. Require a unique endpoint in both
            // directions even if last tick's velocity favours another piece.
            int match[64];
            for(unsigned j=0;j<b.size();++j){
                match[j]=-1;
                const auto& y=b[j];
                if(y.passes!=3)continue;
                for(unsigned i=0;i<a.size();++i){
                    const auto& x=a[i];
                    if(x.mesh!=y.mesh || x.passes!=3 || x.end-x.first!=y.end-y.first)continue;
                    float gap=dist(x.pose[3],y.pose[3]), tr=trace(x.pose,y.pose);
                    if(!(gap<1.5f) || hand(x.pose)*hand(y.pose)<=0)continue;
                    if(tr<=2.f){++fast;continue;}
                    if(gap<.005f && tr>2.999f)continue;
                    if(!(vehicle && dist(*vehicle,y.pose[3])<12.f) &&
                        !(tr<2.998f && dist(x.pose[1],y.pose[1])>.035f))continue;
                    float margin=std::max(2.5f*gap,gap+.75f);
                    auto near=[&](const auto& list,const Body& self,const Pose& other){
                        for(const auto& e:list)if(&e!=&self && e.mesh==self.mesh &&
                            dist(e.pose[3],other[3])<=margin)return true;
                        return false;
                    };
                    if(near(a,x,y.pose)||near(b,y,x.pose))continue;
                    int balance=0;
                    for(unsigned n=0;n<x.end-x.first;++n)
                        balance+=int(oldFrame.banks[x.first+n].rows)-int(newFrame.banks[y.first+n].rows);
                    if(!balance){match[j]=int(i);break;}
                }
            }
            for(unsigned j=0;j<b.size();++j){
                const auto& y=b[j];
                bool agree=match[j]>=0;
                if(agree){
                    const auto& x=a[match[j]];
                    unsigned oldCount=0,newCount=0;
                    for(const auto& q:oldFrame.banks)if(q.pose==x.pose)++oldCount;
                    for(const auto& q:newFrame.banks)if(q.pose==y.pose)++newCount;
                    unsigned grouped=0;
                    for(unsigned k=0;k<b.size();++k)if(b[k].pose==y.pose &&
                        match[k]>=0 && a[match[k]].pose==x.pose)grouped+=b[k].end-b[k].first;
                    agree=grouped==oldCount && grouped==newCount;
                    if(!agree)++split;
                }
                // Explicit B also bypasses generic row sharing on refused pairs.
                if(agree)++paired;else ++held;
                const Pose g=agree?rigidHalf(a[match[j]].pose,y.pose):y.pose;
                for(unsigned n=y.first;n<y.end;++n)output.emplace(newFrame.banks[n].draw,g);
            }
            if(++samples%300==0){
                std::fprintf(stderr,"nfs: t32 props/300 rigid=%u held=%u fastCandidates=%u split=%u\n",
                             paired,held,fast,split);
                paired=held=fast=split=0;
            }
        }
        static Pose half(const Pose& a,const Pose& b){
            Pose g=b;
            for(int k=0;k<3;++k)g[3][k]=(a[3][k]+b[3][k])*.5f;
            if(trace(a,b)<=1.f)return g; // trace = 1 + 2 cos(angle), hold rotation from 90 degrees
            for(int i=0;i<2;++i){
                for(int k=0;k<3;++k)g[i][k]+=a[i][k];
                if(i){
                    float q=dot(g[0],g[1]);
                    for(int k=0;k<3;++k)g[1][k]-=q*g[0][k];
                }
                float norm=std::sqrt(dot(g[i],g[i]));
                for(float& x:g[i])x/=norm;
            }
            g[2]=cross(g[0],g[1]);
            if(hand(b)<0)for(float& x:g[2])x=-x;
            return g;
        }
        void build(uint64_t tick,const P* vehicle){
            output.clear();
            oldFrame.group(); newFrame.group();
            auto& a=oldFrame.bodies; auto& b=newFrame.bodies;
            // Cancel both sides, including partial passes. Never let a stationary
            // instance become a candidate just because the material or eye changed.
            size_t j=0;
            for(auto& x:a){
                while(j<b.size() && b[j].mesh<x.mesh)++j;
                for(size_t k=j;k<b.size() && b[k].mesh==x.mesh;++k){
                    auto& y=b[k];
                    if(x.pose==y.pose || (dist(x.pose[3],y.pose[3])<.005f && trace(x.pose,y.pose)>2.999f))
                        x.used=y.used=true;
                }
            }
            auto prune=[](auto& list){
                list.erase(std::remove_if(list.begin(),list.end(),[](const Body& x){return x.used;}),list.end());
            };
            prune(a);prune(b);
            if(falling){fall33(tick);return;}
            if(a.size()>64 || b.size()>64){tracks.clear();return;}
            if(strict){strictBuild(vehicle);return;}
            std::vector<Track> next;
            // Freeze distances for each pass so accepting one candidate cannot
            // make its ambiguous neighbour look unique later in the same pass.
            struct Best {
                float first=1.e9f,second=1.e9f; int id=-1;
                void test(int i,float x){
                    if(x<first){second=first;first=x;id=i;}
                    else if(x<second)second=x;
                }
            };
            for(bool predict:{true,false}){
                if(predict && (last+1!=tick || tracks.empty()))continue;
                Best fwd[64],back[64];
                for(int i=0;i<int(a.size());++i){
                    if(a[i].used)continue;
                    P p=a[i].pose[3];
                    if(predict){
                        auto it=std::find_if(tracks.begin(),tracks.end(),[&](const Track& t){
                            return t.mesh==a[i].mesh && t.pose==a[i].pose;
                        });
                        if(it==tracks.end())continue;
                        for(int k=0;k<3;++k)p[k]+=it->velocity[k];
                    }
                    for(int k=0;k<int(b.size());++k)if(!b[k].used && a[i].mesh==b[k].mesh){
                        float d=dist(p,b[k].pose[3]);
                        fwd[i].test(k,d); back[k].test(i,d);
                    }
                }
                for(int i=0;i<int(a.size());++i){
                    int k=fwd[i].id;
                    if(k<0 || back[k].id!=i || a[i].passes!=3 || b[k].passes!=3)continue;
                    const Pose& x=a[i].pose; const Pose& y=b[k].pose;
                    float gap=dist(x[3],y[3]), err=fwd[i].first;
                    if(!(gap>.02f && gap<3.f) || hand(x)*hand(y)<=0)continue;
                    float margin=predict?std::max(.05f,2*err):std::max(2.5f*gap,gap+1.5f);
                    if(std::min(fwd[i].second,back[k].second)<=margin)continue;
                    if(predict){
                        if(err>=.60f)continue;
                    }else{
                        // Yaw alone is weak evidence on a street full of repeated signs.
                        bool close=vehicle && dist(*vehicle,y[3])<12.f;
                        if(!close && !(trace(x,y)<2.998f && dist(x[1],y[1])>.035f))continue;
                    }
                    const Pose g=half(x,y);
                    for(unsigned r=b[k].first;r<b[k].end;++r)output.emplace(newFrame.banks[r].draw,g);
                    next.push_back({b[k].mesh,y,sub(y[3],x[3])});
                    a[i].used=b[k].used=true;
                }
            }
            tracks.swap(next);last=tick;
        }
        bool apply(unsigned draw,std::vector<uint8_t>& out)const{
            if(output.empty() || (out.size()!=128 && out.size()!=144))return false;
            auto it=output.find(draw);
            if(it==output.end())return false;
            for(unsigned i=0;i<4;++i)std::memcpy(out.data()+out.size()-64+16*i,it->second[i].data(),12);
            return true;
        }
    };
    Props29 props29_;
    struct RecSlot {
        uint8_t index; // dc_slot()
        bool swapped;
        uint32_t offset, size, misalign;
    };
    struct RecDraw {
        uint64_t key;
        uint32_t first_slot, slot_count;
        bool blend;
    };
    struct RecSnapshot {
        uint32_t offset;
        bool swapped;
    };
    struct FrameRec {
        std::vector<RecDraw> draws;
        std::vector<Props29::Mesh> mesh29;
        std::vector<RecSlot> slots;
        std::vector<uint8_t> data;
        std::unordered_map<uint64_t, RecSnapshot> snapshots; // fnv(device address, size) -> copy in data
        // POSONLY=4: VS c0-c3 of the 3D draws, counted: the most common is the frame's TV camera (Task 20: every
        // world draw and every car part shares those 64 bytes; c0-c2 = view-projection rows, c3 = depth terms).
        std::unordered_map<uint64_t, std::pair<uint32_t, std::array<uint8_t, 64>>> cams;
        std::vector<std::pair<uint32_t, uint32_t>> wheels; // (draw, VS row of the wheel center): Task 21 follow-up
        uint64_t frame = 0;
        bool overflow = false;
        void clear() {
            cams.clear();
            wheels.clear();
            mesh29.clear();
            draws.clear();
            slots.clear();
            data.clear();
            snapshots.clear();
            overflow = false;
        }
    };
    static constexpr uint32_t kRecordSlotMax = 256u << 10;
    static constexpr size_t kRecordBytesMax = 48u << 20;
    static constexpr size_t kBlendRingBytes = 16u << 20;
    // M1 at 1x: 25.7 / 31.9 ms GPU, 12.5 / 14.7+ real CPU. No long average.
    struct Admission23 {
        static constexpr double cpuLimit = 36, gpuLimit = 42;
        bool overAfterSelection(double cpu, double gpu) {
            const bool c = cpu >= cpuLimit, g = gpu >= gpuLimit;
            why[1] += c;
            why[2] += g;
            return c || g;
        }
        bool running = false;
        unsigned cool = 0;
        double cpuRatio = 9.3 / 12.5, gpuRatio = 0.6; // (M1 1x: in-between GPU ~10 ms vs real ~16; measured once replays run)
        double predictedCpu = 0, predictedGpu = 0;
        unsigned why[6] = {};
        double emaInterval = 0;
        double sumCpu = 0, sumGpu = 0, sumInt = 0; unsigned n = 0;
        void stop() { running = false; cool = 0; }
        bool allow(double real, double priorCpu, double realGpu, double extraGpu,
                   double copyGpu, bool hadExtra, double interval, bool pressure, bool async = false) {
            if (pressure || !(real > 0 && realGpu > 0) || (hadExtra && !(extraGpu > 0))) {
                stop();
                return false;
            }
            if (hadExtra) gpuRatio = std::clamp(extraGpu / realGpu, 0.5, 1.5);
            predictedCpu = std::max(priorCpu, real * (1 + (async ? 0.25 : cpuRatio)));
            predictedGpu = realGpu + copyGpu + (hadExtra ? extraGpu : realGpu * gpuRatio);
            sumCpu += predictedCpu; sumGpu += predictedGpu; sumInt += interval; ++n;
            // (2026-12-13 M1: the GPU timers include queue waits, so real+extra summed past 31 ms while the same
            // route ran 30 real + 30 in-between unbudgeted. Guard the outcome instead: the real tick interval.
            // Estimates stay only as extreme-case limits.)
            if (interval > 0) emaInterval = emaInterval > 0 ? emaInterval * 0.75 + interval * 0.25 : interval;
            const bool r0 = !async && real >= 22, r1 = predictedCpu >= cpuLimit, r2 = predictedGpu >= gpuLimit,
                       r3 = interval > 40 || emaInterval > 34.5;
            why[0] += r0; why[1] += r1; why[2] += r2; why[3] += r3;
            if (r0 || r1 || r2 || r3) {
                stop();
                return false;
            }
            if (!running) {
                if ((!async && real > 20) || emaInterval > 33.9) { cool = 0; ++why[4]; }
                else if (++cool >= 3) running = true;
                else ++why[5];
            }
            return running;
        }
    } gate23_;
    static int option23(const char* key) {
        const char* s = std::getenv(key);
        return s ? std::atoi(s) : 0;
    }
    const bool asyncSpatial28_ = !std::getenv("NFS_REPLAY60_ASYNC_SPATIAL") || option23("NFS_REPLAY60_ASYNC_SPATIAL") == 1;
    const bool directReal28_ = option23("NFS_REPLAY60_DIRECT_REAL") == 1;
    const bool timeSpatial28_ = option23("NFS_REPLAY60_ASYNC_SPATIAL_TIME") == 1;
#if TARGET_OS_IOS
    const bool async24_ = false;
#else
    const bool async24_ = position_only_ == 4 && (!spatial_requested_ || asyncSpatial28_) &&
                          option23("NFS_REPLAY60_ASYNC") == 1;
#endif
    const bool keepSerialLog_ = option23("NFS_REPLAY60_KEEP_PM4") == 1;
    const bool cacheState_ = option23("NFS_REPLAY60_ALWAYS_BIND") != 1;
    const bool pruneCopies_ = option23("NFS_REPLAY60_PRUNE_COPIES") == 1;
    const bool tileStores_ = option23("NFS_REPLAY60_TILE_STORES") == 1;
    // Task 30. CPU-side planning and counting only. The presenter owns its own counter.
    const bool slices30_ = async24_ && option23("NFS_GPU_CUBE_SLICES") == 1;
    const bool stores30_ = async24_ && option23("NFS_GPU_G_STORES") == 1;
    const bool transient30_ = async24_ && option23("NFS_GPU_G_MEMORYLESS") == 1;
    const bool blits30_ = async24_ && option23("NFS_GPU_G_BLITS") == 1;
    const bool present30_ = async24_ && option23("NFS_GPU_PRESENT_LOAD") == 1;
    const bool times30_ = async24_ && option23("NFS_GPU_G_TIMES") == 1;
    const bool output30_ = async24_ && option23("NFS_GPU_OUTPUT_TIMES") == 1;
    uint64_t shows30_[2]{};
    const bool mips30_ = async24_ && option23("NFS_GPU_G_MIPS") == 1;
    const bool filters30_ = async24_ && option23("NFS_GPU_G_FILTERS") == 1;
    const bool mask30_ = async24_ && option23("NFS_GPU_G_MASK") == 1;
    uint64_t epoch30_ = 0, slicesSeen30_ = 0, slicesCut30_ = 0, slicePixels30_ = 0;
    std::atomic<uint64_t> covers30_{0};
    struct Counts30 {
        uint64_t stores = 0, transient = 0, repeated = 0, dead = 0;
        uint64_t mips = 0, filters = 0, mask = 0;
        void add(const Counts30& x) {
            stores += x.stores; transient += x.transient;
            repeated += x.repeated; dead += x.dead;
            mips += x.mips; filters += x.filters; mask += x.mask;
        }
    } submitted30_;
    // Replay only. Restrict to the measured NFS 1x guest layout. Keys use
    // deswizzled guest addresses, independent of host texture allocation.
    const bool contact33_=Sprites4::enabled("NFS_REPLAY60_T10_SHADOWS");
    unsigned extra33_=0;
    const bool caster32_ = replay60_ && position_only_==4 && vehicles_on27() &&
                           (contact33_ || Sprites4::enabled("NFS_REPLAY60_T9_SHADOWS"));
    const int requested26_ = replay60_ && position_only_ == 4 ? option23("NFS_REPLAY60_REUSE_SHADOWS") : 0;
    // Retain the near map for vehicle casters. Middle is a separate GPU cost.
    const bool midMap32_ = caster32_ && Sprites4::enabled("NFS_REPLAY60_T9_MID_SHADOWS");
    const int shadows26_ = caster32_ && requested26_==1 ? 2 : requested26_;
    const bool probes26_ = replay60_ && position_only_ == 4 && option23("NFS_REPLAY60_REUSE_REFLECTIONS") == 1;
    const bool reuse26_ = shadows26_ == 1 || shadows26_ == 2 || probes26_;
    unsigned omit26_ = 0;
    uint64_t omitted26_[3]{};

    unsigned producer26(const Target* t) const {
        if (!reuse26_ || !t) return 0;
        const uint32_t a = t->address;
        if (t->depth && t->pitch == 1024 && t->height == 1024 && (t->format & 63) == 5) {
            if (a == 0xf4520000) return shadows26_ == 1;
            if (midMap32_ && a == 0xf4720000) return 0;
            if (a == 0xf4720000 || a == 0xf4920000) return shadows26_ == 1 || shadows26_ == 2;
        }
        if (!probes26_ || t->pitch != 256 || t->height != 256) return 0;
        // Dedicated probe depth is read by the six faces. Never suppress
        // clears of their shared raster depth, also used by the TV scene.
        if (t->depth) return a == 0xf5f6c000 ? 2 : 0;
        return a >= 0xf5cc0000 && a <= 0xf5e00000 && !(a & 0x3ffff) ? 2 : 0;
    }
    unsigned pass26(const Attachments& a) const {
        if (!reuse26_) return 0;
        for (unsigned i = 1; i < a.colors.size(); ++i) if (a.colors[i]) return 0;
        if (!a.colors[0]) return producer26(a.depth);
        if (a.depth && a.depth->address != 0xf58e0000) return 0;
        return producer26(a.colors[0]);
    }
    void log26() {
        std::fprintf(stderr, "nfs: t26 shadows=%d reflections=%d async=%d skipped draws (capture or serial) "
                     "shadow=%llu probe=%llu\n", shadows26_, int(probes26_), int(async24_),
                     (unsigned long long)omitted26_[1], (unsigned long long)omitted26_[2]);
        omitted26_[1] = omitted26_[2] = 0;
    }
    const int budget23_ = async24_ && !std::getenv("NFS_REPLAY60_BUDGET") ? 1 :
        (replay60_ ? option23("NFS_REPLAY60_BUDGET") : 0);
    const bool stats23_ = replay60_ && option23("NFS_REPLAY60_STATS");
    const bool flare34_ = position_only_ == 4 && Sprites4::enabled("NFS_REPLAY60_T11_FLARE");
    const bool noStall34_ = position_only_ == 4 && Sprites4::enabled("NFS_FLARE_NOSTALL");
    const bool times34_ = position_only_ == 4 && Sprites4::enabled("NFS_FLARE_TIMES");
    const bool measure23_ = stats23_ || budget23_ || async24_ || times34_;
    const bool fast23_ = position_only_ == 4 && option23("NFS_REPLAY60_FAST");
    const bool thread23_ = position_only_ == 4 && option23("NFS_REPLAY60_THREAD");
    struct Sample23 {
        // CP only. Read these alongside this same tick's completed GPU timestamps.
        int sun34 = -1;
        bool fan34 = false, lit34 = false;
        double cpu34 = 0, period34 = 0, compile34 = 0;
        std::atomic<unsigned> pending{0};
        std::atomic<uint64_t> ns[4]{};
        std::atomic<bool> bad{false};
        bool replay = false;
        uint64_t frame = 0;
        void finish(unsigned stage, double seconds, bool ok) {
            if (!ok || !(seconds > 0 && seconds < 1)) bad.store(true);
            else ns[stage].fetch_add(uint64_t(seconds * 1e9));
            --pending;
        }
        double ms(unsigned stage) const { return ns[stage].load() * 1e-6; }
    };
    // Capture a separate lifetime token per tick. No waiting for timestamp queries.
    std::shared_ptr<Sample23> gpu23_ = measure23_ ? std::make_shared<Sample23>() : nullptr;
    std::deque<std::shared_ptr<Sample23>> history23_;
    unsigned stage23_ = 0;
    struct Report23 {
        unsigned ticks = 0, replays = 0, skipped = 0, pressure = 0, samples = 0, pairs = 0, missing = 0;
        unsigned attempts = 0, veto = 0, indexed = 0;
        double real = 0, select = 0, translate = 0, record = 0, present = 0, apply = 0;
        double shared = 0, previous = 0, wheels = 0, cache = 0, pair = 0, worker = 0;
        double gpu = 0, extra = 0, copy = 0, snapshot = 0;
    } report23_;
    double start23_ = 0, real23_ = 0, selection23_ = 0, lastCpu23_ = 0;
    double encodeRatio23_ = 9.3 / 12.5, priorPresent23_ = 0, planned23_ = 0;
    bool prepared23_ = false;
    double swap23_ = 0, period23_ = 0;
    std::atomic<unsigned> late23_{0};
    uint64_t lastDropped23_ = 0;
    void log23(double elapsed) {
        auto& s = report23_;
        const double t = std::max(1u, s.ticks), r = std::max(1u, s.replays);
        const double g = std::max(1u, s.samples), a = std::max(1u, s.attempts);
        const uint64_t drops = present_dropped_.load();
        std::fprintf(stderr, "nfs: t23 real %.2f/s replay %.2f/s skip %u pressure %u drop %llu late-extra %u "
            "attempts %u veto %u indexed %u CPU-ms/tick real %.2f (record %.2f) present %.2f "
            "CPU-ms/attempt select %.2f CPU-ms/replay encode %.2f (apply %.2f) "
            "select-ms pair %.2f shared %.2f previous %.2f wheels %.2f rows %.2f worker-ms/tick %.2f "
            "GPU-ms real %.2f replay %.2f copy %.2f samples %u paired %u missing %u budget %d fast %d thread %d\n",
            s.ticks / elapsed, s.replays / elapsed, s.skipped, s.pressure, (unsigned long long)(drops-lastDropped23_),
            late23_.exchange(0), s.attempts, s.veto, s.indexed,
            s.real/t, s.record/t, s.present/t, s.select/a, s.translate/r, s.apply/r,
            s.pair/a, s.shared/a, s.previous/a, s.wheels/a, s.cache/a, s.worker/t,
            s.gpu/g, s.extra/std::max(1u,s.pairs), s.copy/g, s.samples, s.pairs, s.missing,
            budget23_, int(fast23_), int(thread23_));
        lastDropped23_ = drops;
        std::fprintf(stderr, "nfs: t23 pressure why: no-sample %u old-sample %u (avg age %.1f) no-scan %u slots-busy %u ready-queued %u\n",
            why23_[0], why23_[1], why23_[1] ? double(whyAge23_) / why23_[1] : 0., why23_[2], why23_[3], why23_[4]);
        for (auto& w : why23_) w = 0;
        { auto& g = gate23_; const double k = 1.0 / std::max(1u, g.n);
          std::fprintf(stderr, "nfs: t23 gate why: real-cpu %u pred-cpu %u pred-gpu %u interval %u warm-reset %u warming %u | avg pred cpu %.1f gpu %.1f interval %.1f\n",
            g.why[0], g.why[1], g.why[2], g.why[3], g.why[4], g.why[5], g.sumCpu*k, g.sumGpu*k, g.sumInt*k);
          for (auto& w : g.why) w = 0; g.sumCpu = g.sumGpu = g.sumInt = 0; g.n = 0; }
        whyAge23_ = 0;
        s = {};
    }
    unsigned why23_[5] = {};
    uint64_t whyAge23_ = 0;
    struct SunTimes34 {
        unsigned n=0, pairs=0, slow=0, fan=0, lit=0;
        double cp=0, real=0, extra=0, peak=0, compile=0;
    } sunTimes34_[2]{};
    unsigned timed34_=0;
    double compileBase34_=0;
    void retire34(const Sample23& p) {
        if (p.sun34<0 || !(p.period34>0 && p.period34<1000)) return;
        auto& g=sunTimes34_[p.sun34];
        ++g.n;
        g.fan+=p.fan34;
        g.lit+=p.lit34;
        g.cp+=p.cpu34;
        g.real+=p.ms(0);
        g.compile+=p.compile34;
        if (p.replay && p.ms(1)>0) { ++g.pairs; g.extra+=p.ms(1); }
        g.slow+=p.period34>40;
        g.peak=std::max(g.peak,p.period34);
        if (++timed34_!=300) return;
        for (unsigned i=0;i<2;++i) {
            auto& x=sunTimes34_[i];
            if (x.n) std::fprintf(stderr,"nfs: t34 times/300 sun=%s n=%u fan=%u lit=%u CP=%.2f B=%.2f G=%.2f pairs=%u gap40=%u maxGap=%.2f compileTotal=%.2f ms\n",
                i?"in":"out",x.n,x.fan,x.lit,x.cp/x.n,x.real/x.n,x.pairs?x.extra/x.pairs:0.,
                x.pairs,x.slow,x.peak,x.compile);
            x={};
        }
        timed34_=0;
    }
    bool admit23() {
        // A replay may have no TV output or the PM4 log may be incomplete.
        // Retire only completed samples, and refuse stale predictions.
        std::shared_ptr<Sample23> prev;
        while (!history23_.empty()) {
            auto p = history23_.front();
            if (p->pending.load() && history23_.size() < 8) break;
            history23_.pop_front();
            if (p->pending.load() || p->bad.load() || p->ms(0) <= 0) {
                ++report23_.missing;
                continue;
            }
            if (times34_) retire34(*p);
            prev = p;
            ++report23_.samples;
            report23_.gpu += p->ms(0);
            report23_.copy += p->ms(2);
            if (p->replay) {
                ++report23_.pairs;
                report23_.extra += p->ms(1);
                if (async24_) {
                    snapshot24_ = p->ms(3);
                    report23_.snapshot += snapshot24_;
                }
            }
        }
        if (!budget23_) return true;
        bool pressure = !prev || prev->frame + 1 != frame_number_ || !new_tv_scan_;
        why23_[0] += !prev;
        why23_[1] += prev && prev->frame + 1 != frame_number_;
        if (prev && prev->frame + 1 != frame_number_) whyAge23_ += frame_number_ - prev->frame;
        why23_[2] += !new_tv_scan_;
        {
            std::lock_guard lock(present_mutex_);
            unsigned busy = 0;
            for (auto& slot : slots_) busy += slot.busy;
            // (3 slots: one on screen + one queued is the normal steady state on the M1; only all 3 = backlog)
            why23_[3] += busy >= 3;
            why23_[4] += !ready_slots_.empty();
            pressure |= busy >= 3 || !ready_slots_.empty();
        }
        if (pressure) ++report23_.pressure;
        if (budget23_ != 1 || position_only_ != 4 || pressure || recs_[rec_cur_].overflow ||
            recs_[rec_cur_ ^ 1].overflow) {
            gate23_.stop();
            return false;
        }
        return gate23_.allow(real23_, lastCpu23_, prev->ms(0), prev->ms(1),
                             prev->ms(2) + (async24_ ? snapshot24_ : 0.),
                             prev->replay, period23_, false, async24_);
    }
    void finish23() {
        auto& s = report23_;
        ++s.ticks;
        const double present = (thread_cpu_seconds() - start23_) * 1000;
        s.present += present;
        s.real += real23_;
        priorPresent23_ = present;
        lastCpu23_ = real23_ + present + planned23_;
        gpu23_->frame = frame_number_;
        if (gpu23_->replay) {
            ++s.replays;
            lastCpu23_ += selection23_ + encode23_;
            encodeRatio23_ = std::clamp(encode23_ / std::max(1., real23_), .5, 1.5);
            gate23_.cpuRatio = std::clamp((selection23_ + encode23_ + present) / std::max(1., real23_), .6, 1.5);
        } else ++s.skipped;
        if (history23_.size() >= 8) { history23_.pop_front(); ++s.missing; }
        if (times34_) {
            gpu23_->cpu34=lastCpu23_;
            gpu23_->period34=period23_;
            gpu23_->compile34=1000.*(compile_seconds_-compileBase34_);
            compileBase34_=compile_seconds_;
        }
        history23_.push_back(std::move(gpu23_));
        gpu23_ = std::make_shared<Sample23>();
        stage23_ = 0;
    }
    double encode23_ = 0;
    // The only payload shared with the worker is a sealed CPU record. Never
    // capture Renderer, guest memory, PM4 log, Metal objects or the presenter.
    struct Records23 {
        std::shared_ptr<FrameRec> data[2]{std::make_shared<FrameRec>(), std::make_shared<FrameRec>()};
        FrameRec& operator[](int i) { return *data[i]; }
        const FrameRec& operator[](int i) const { return *data[i]; }
    } recs_;
    using Groups23 = std::unordered_map<uint64_t, std::vector<uint32_t>>;
    struct Index23 {
        std::atomic<bool> ready{false};
        uint64_t frame = 0;
        Groups23 groups;
        std::array<uint8_t,64> camera{};
        std::unordered_set<uint64_t> tails;
        bool hasCamera = false;
        double cpu = 0;
    };
    std::shared_ptr<Index23> index23_;
    static void indexFrame23(const FrameRec& f, Index23& dst) {
        const double start = thread_cpu_seconds();
        dst.hasCamera = best_camera(f, dst.camera);
        for (uint32_t i = 0; i < f.draws.size(); ++i) {
            const auto& d = f.draws[i];
            if (d.blend) dst.groups[d.key].push_back(i);
            if (!dst.hasCamera) continue;
            uint32_t n = 0;
            const auto* p = vs_bank(f, d, n);
            if (p && n > 64 && !std::memcmp(p, dst.camera.data(), 64))
                dst.tails.insert(fnv(p + 64, n - 64) ^ n);
        }
        dst.cpu = (thread_cpu_seconds() - start) * 1000;
        dst.ready.store(true);
    }
    bool indexed23(const FrameRec& prev) const {
        return index23_ && index23_->frame == prev.frame && index23_->ready.load();
    }
    void queueIndex23() {
        if (!thread23_ || budget23_ >= 2) return;
        // One job at most. No join on the CP. If late, use the serial path.
        if (index23_) {
            if (!index23_->ready.load()) return;
            report23_.worker += index23_->cpu;
            index23_.reset();
        }
        const std::shared_ptr<const FrameRec> f = recs_.data[rec_cur_];
        if (f->draws.empty() || f->overflow) return;
        auto job = std::make_shared<Index23>();
        job->frame = f->frame;
        index23_ = job;
        static const bool utility = option23("NFS_REPLAY60_INDEX_UTILITY") == 1 || cafe_thread_qos_enabled();
        if (utility) {
            // Optional precomputation only. If the result is late, the CP builds locally.
            auto work = dispatch_block_create_with_qos_class(DISPATCH_BLOCK_ENFORCE_QOS_CLASS,
                QOS_CLASS_UTILITY, 0, ^{
                    static std::once_flag qos_logged;
                    std::call_once(qos_logged, [] { cafe_set_thread_qos("t23 index", CafeThreadQos::kUtility); });
                    indexFrame23(*f, *job);
                });
            if (work) {
                dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), work);
                return;
            }
        }
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
            indexFrame23(*f, *job);
        });
    }
    int rec_cur_ = 0;
    uint64_t rec_frame_ = 0;
    id<MTLBuffer> blend_ring_[3] = {nil, nil, nil};
    uint64_t blend_ring_value_[3] = {0, 0, 0};
    int blend_ring_k_ = 0;
    size_t blend_used_ = 0;
    std::unordered_map<uint64_t, uint32_t> blended_; // (previous offset << 32 | current offset) -> ring offset
    std::vector<int32_t> match_;                     // this frame's draw -> the previous frame's, -1 none
    bool blend_frame_ = false;
    uint32_t replay_draw_ = 0;
    uint64_t rb_scene_ = 0, rb_matched_ = 0, rb_blended_ = 0, rb_mismatch_ = 0, rb_cut_ = 0, rb_overflow_ = 0;

    static abi::Buffer* dc_slot(abi::DrawConstants& dc, uint32_t s) { // 64 slots, bank by bank
        switch (s >> 4) {
        case 0: return &dc.vs_cb[s & 15];
        case 1: return &dc.ps_cb[s & 15];
        case 2: return &dc.vs_buf[s & 15];
        default: return &dc.ps_buf[s & 15];
        }
    }
    const uint8_t* host_of(uint64_t device, uint32_t size) const {
        for (const GuestRegion& g : guest_) {
            const uint64_t base = g.buffer.gpuAddress;
            if (device >= base && device + size <= base + g.size)
                return static_cast<const uint8_t*>(g.buffer.contents) + (device - base);
        }
        return nullptr;
    }
    // Register constants (SQ_ALU_CONSTANT, uniform-register mode) recorded as slots 64 (VS) and 65 (PS);
    // the replay binds a blended copy (replay_vs_regs_/replay_ps_regs_) in place of the register file.
    const bool propsOn29_ = position_only_==4 && option23("NFS_REPLAY60_PROPS")==1;
    // Capture on the CP, before Metal tessellates guest quads. These are
    // vertex programs, independent of the PS, fetch and target specialization.
    enum Solar34 : uint8_t { Other34, Dome34, Disc34, Fan34, Dirt34 };
    struct RegConstants {
        Solar34 solar34=Other34;
        Props29::Mesh mesh29{};
        const uint8_t* data[2] = {nullptr, nullptr};
        uint32_t bytes[2] = {0, 0};
        uint64_t shader[2] = {};
        const std::bitset<256>* position_regs = nullptr;
        const ReplayRows* live = nullptr;
        uint32_t color = 0, depth = 0;
    };
    std::vector<uint8_t> replay_reg_scratch_[2];
    const uint8_t* replay_vs_regs_ = nullptr;
    const uint8_t* replay_ps_regs_ = nullptr;
    uint64_t rb_slots_ = 0, rb_reg_slots_ = 0, rb_draws3d_ = 0;
    void record_regs(FrameRec& f, RecDraw& rd, const RegConstants& rc) {
        static const bool blend_ps = [] { // NFS_REPLAY60_PS=0: blend vertex-shader registers only (diagnosis)
            const char* e = std::getenv("NFS_REPLAY60_PS");
            return !(e && e[0] == '0');
        }();
        for (int k = 0; k < 2 && !f.overflow; ++k) {
            if (rc.data[k] == nullptr || rc.bytes[k] == 0) continue;
            if (k == 1 && !blend_ps) continue;
            if (f.data.size() + rc.bytes[k] > kRecordBytesMax) {
                f.overflow = true;
                ++rb_overflow_;
                return;
            }
            const uint32_t offset = static_cast<uint32_t>(f.data.size());
            f.data.insert(f.data.end(), rc.data[k], rc.data[k] + rc.bytes[k]);
            f.slots.push_back({static_cast<uint8_t>(64 + k), false, offset, rc.bytes[k], 0}); // (host order)
            ++rd.slot_count;
            ++rb_reg_slots_;
        }
    }
    void record_constants(abi::DrawConstants& dc, uint64_t key, bool blend, const RegConstants& rc) {
        FrameRec& f = recs_[rec_cur_];
        if(propsOn29_)f.mesh29.push_back(rc.mesh29);
        RecDraw rd{key, static_cast<uint32_t>(f.slots.size()), 0, blend};
        if (blend) ++rb_draws3d_;
        for (uint32_t s = 0; blend && !f.overflow && s < 64; ++s) {
            const abi::Buffer& b = *dc_slot(dc, s);
            if (b.size == 0 || b.size > kRecordSlotMax) continue;
            const uint64_t device = uint64_t{b.address_lo} | uint64_t{b.address_hi} << 32;
            const uint64_t ids[2] = {device, b.size};
            const uint64_t sk = fnv(ids, sizeof(ids));
            RecSnapshot snap;
            if (auto it = f.snapshots.find(sk); it != f.snapshots.end()) {
                snap = it->second;
            } else {
                const uint8_t* src = host_of(device, b.size);
                if (src == nullptr) continue;
                if (f.data.size() + b.size > kRecordBytesMax) {
                    f.overflow = true;
                    ++rb_overflow_;
                    break;
                }
                snap.offset = static_cast<uint32_t>(f.data.size());
                f.data.insert(f.data.end(), src, src + b.size);
                snap.swapped = replay::big_endian(f.data.data() + snap.offset, b.size);
                f.snapshots.emplace(sk, snap);
            }
            f.slots.push_back({static_cast<uint8_t>(s), snap.swapped, snap.offset, b.size, static_cast<uint32_t>(device & 15)});
            ++rd.slot_count;
            ++rb_slots_;
        }
        if (blend) record_regs(f, rd, rc);
        if (blend && position_only_ == 4 && rc.data[0] && rc.bytes[0] >= 64) {
            auto& c = f.cams[fnv(rc.data[0], 64)];
            if (c.first++ == 0) std::memcpy(c.second.data(), rc.data[0], 64);
            uint32_t slot = 0; // (the car wheel shaders, PC-identified by GPT; Metal GLSL hashes are the same)
            switch (rc.shader[0]) {
            case 0x835582669fb0fee0ull: case 0x880f1b5c0e6d8d2aull:
            case 0x8ba4d639311a6c48ull: case 0x0425d538d0cfa21cull: slot = 7; break;
            case 0x625dc3202a94dd0eull: case 0xeb310362a62c53b4ull: slot = 14; break;
            default: break;
            }
            if (slot) f.wheels.push_back({static_cast<uint32_t>(f.draws.size()), slot});
        }
        f.draws.push_back(rd);
    }
    const replay::RegisterFilter register_filter_{replay_blend_ ? std::getenv("NFS_REPLAY60_REGS") : nullptr};
    const uint64_t replay_trace_frame_ = [] {
        const char* s = std::getenv("NFS_REPLAY60_TRACE_FRAME");
        return s ? std::strtoull(s, nullptr, 10) : 0ull;
    }();
    bool trace_replay_frame() const {
        // present() dumps after swap() has advanced the counter. begin_replay() rewinds it for draws.
        return replay60_ && replay_trace_frame_ == frame_number_ + 1;
    }
    void trace_op(const char* op, uint32_t src, uint32_t dst, uint32_t detail = 0) const {
        std::fprintf(stderr, "r60op f=%llu %s %s src=%08x dst=%08x detail=%u\n",
                     (unsigned long long)replay_trace_frame_, replaying_ ? "replay" : "real", op, src, dst, detail);
    }
    // One line per contiguous run of changed vec4s with the same outcome. Sample a changed lane.
    static void trace_registers(uint32_t draw, uint32_t previous, const RegConstants& rc, unsigned stage,
                                const uint8_t* a, const uint8_t* b, const uint8_t* out, uint32_t bytes) {
        for (uint32_t i = 0; i < bytes / 16;) {
            const uint32_t start = i++;
            if (!std::memcmp(a + start * 16, b + start * 16, 16)) continue;
            const bool moved = std::memcmp(b + start * 16, out + start * 16, 16) != 0;
            while (i < bytes / 16 && std::memcmp(a + i * 16, b + i * 16, 16) &&
                   (std::memcmp(b + i * 16, out + i * 16, 16) != 0) == moved) ++i;
            const uint8_t* different = moved ? out : a;
            uint32_t offset = start * 16;
            while (!std::memcmp(different + offset, b + offset, 4)) offset += 4;
            uint32_t x, y, v;
            std::memcpy(&x, a + offset, 4);
            std::memcpy(&y, b + offset, 4);
            std::memcpy(&v, out + offset, 4);
            std::fprintf(stderr, "r60reg draw=%u prev=%u rt=%08x z=%08x %s=%016llx regs=%u-%u %s lane=%u prev/cur/out=%08x/%08x/%08x\n",
                         draw, previous, rc.color, rc.depth, stage ? "ps" : "vs",
                         (unsigned long long)rc.shader[stage], start, i - 1, moved ? "moved" : "current",
                         (offset / 4) % 4, x, y, v);
        }
    }
    void blend_constants(abi::DrawConstants& dc, uint64_t key, const RegConstants& rc) {
        const FrameRec& cur = recs_[rec_cur_];
        const FrameRec& prev = recs_[rec_cur_ ^ 1];
        uint32_t j = replay_draw_;
        if (j >= cur.draws.size() || cur.draws[j].key != key) { // (a draw the real frame left out, or the other way)
            ++rb_mismatch_;
            uint32_t found = UINT32_MAX;
            for (uint32_t k = j; k < cur.draws.size() && k < j + 16; ++k) {
                if (cur.draws[k].key == key) {
                    found = k;
                    break;
                }
            }
            if (found == UINT32_MAX) return;
            j = found;
        }
        replay_draw_ = j + 1;
        if (!blend_frame_ || !cur.draws[j].blend || match_[j] < 0 || blend_ring_[blend_ring_k_] == nil) return;
        const bool proven = rc.position_regs && rc.position_regs->any();
        if (position_only_ && position_only_ != 3 && !proven) return;
        const RecDraw& a = prev.draws[static_cast<uint32_t>(match_[j])];
        const RecDraw& b = cur.draws[j];
        if (position_only_ == 3 && !rc.position_regs) {
            // A pass with no proven transform (lights, full-screen quads): blend only if every changed register
            // row is close, i.e. the same light a frame later; else the real frame's values (2026-12-11).
            for (uint32_t i = 0; i < b.slot_count; ++i) {
                const RecSlot& sa = prev.slots[a.first_slot + i];
                const RecSlot& sb = cur.slots[b.first_slot + i];
                if (sb.index < 64 || sa.index != sb.index || sa.size != sb.size) continue;
                if (!replay::rows_close(prev.data.data() + sa.offset, cur.data.data() + sb.offset, sb.size)) {
                    ++rb_far_;
                    return;
                }
            }
        }
        for (uint32_t i = 0; i < b.slot_count; ++i) {
            const RecSlot& sa = prev.slots[a.first_slot + i];
            const RecSlot& sb = cur.slots[b.first_slot + i];
            if (sa.index != sb.index || sa.size != sb.size) continue;
            if (position_only_ && sb.index != 64 && !(position_only_ == 3 && sb.index == 65)) continue; // live PS, CB, buffers
            const uint8_t* pa = prev.data.data() + sa.offset;
            const uint8_t* pb = cur.data.data() + sb.offset;
            if (std::memcmp(pa, pb, sb.size) == 0) continue;
            if (sb.index >= 64) { // register constants: a CPU copy, bound with setVertexBytes/setFragmentBytes
                std::vector<uint8_t>& out = replay_reg_scratch_[sb.index - 64];
                out.resize(sb.size);
                const unsigned stage = sb.index - 64;
                // (mode 3: depth-tested geometry keeps its PS bank current, as mode 2: blending it dimmed the
                // wet-road reflections on the in-between frames; only lighting/full-screen passes follow the camera)
                if (position_only_ == 3 && stage == 1 && rc.position_regs) continue;
                if (position_only_ == 3 && (stage == 1 || !proven)) {
                    if (rc.bytes[stage] != sb.size || std::memcmp(rc.data[stage], pb, sb.size) != 0) continue;
                    if (!replay::blend_rows_guarded(out.data(), pa, pb, sb.size)) continue;
                } else if (position_only_) {
                    if (rc.bytes[0] != sb.size || std::memcmp(rc.data[0], pb, sb.size) != 0) return;
                    const bool moved = position_only_ >= 2
                        ? replay::blend_export_rows(out.data(), pa, pb, sb.size, *rc.position_regs, *rc.live)
                        : replay::blend_position(out.data(), pa, pb, sb.size, *rc.position_regs);
                    if (!moved) return;
                    ++position_moved_;
                } else {
                    register_filter_.apply(out.data(), pa, pb, sb.size, stage == 1, rc.shader[stage]);
                }
                if (trace_replay_frame()) trace_registers(j, static_cast<uint32_t>(match_[j]), rc, stage,
                                                         pa, pb, out.data(), sb.size);
                (sb.index == 64 ? replay_vs_regs_ : replay_ps_regs_) = out.data();
                ++rb_blended_;
                continue;
            }
            const uint64_t bk = uint64_t{sa.offset} << 32 | sb.offset;
            uint32_t at;
            if (auto it = blended_.find(bk); it != blended_.end()) {
                at = it->second;
            } else {
                const size_t need = (size_t{sb.size} + 16 + 15) & ~size_t{15};
                if (blend_used_ + need > kBlendRingBytes) {
                    ++rb_overflow_;
                    return;
                }
                at = static_cast<uint32_t>(blend_used_) + sb.misalign; // (the same misalignment as the guest's copy)
                blend_used_ += need;
                replay::blend(static_cast<uint8_t*>(blend_ring_[blend_ring_k_].contents) + at, pa, pb, sb.size, 0.5f, sb.swapped);
                blended_.emplace(bk, at);
            }
            const uint64_t device = blend_ring_[blend_ring_k_].gpuAddress + at;
            abi::Buffer* d = dc_slot(dc, sb.index);
            d->address_lo = static_cast<uint32_t>(device);
            d->address_hi = static_cast<uint32_t>(device >> 32);
            ++rb_blended_;
        }
    }
    // ---- POSONLY=4 (selective replay, 2026-12-12): the replay keeps every constant as the real frame drew it,
    // except the shared TV camera (VS c0-c2) of draws that use it, set halfway between the previous frame's camera
    // and this frame's. NFS_REPLAY60_OBJ=1 also blends the object rows (c4 on: model transforms, car bone palettes)
    // of such a draw paired with the previous frame's draw of the same mesh, when the pair was under the TV camera
    // both frames and every changed row is close (the same object a frame later).
    std::array<uint8_t, 64> cam_prev_{}, cam_cur_{};
    int cam_state_ = 0; // 0 none or a cut (everything replays as drawn), 1 still camera (objects only), 2 moving
    uint64_t sel_frames_ = 0, sel_cut_ = 0, sel_cam_ = 0, sel_obj_ = 0, sel_obj_far_ = 0, sel_shared_ = 0, sel_shared_rows_ = 0;
    // Rows (offset + 16 bytes) of VS c4+ that most TV-camera draws share this frame: scene settings (shadow cascade /
    // light matrices, eye position, fog), not object transforms. They stay this frame's: a halfway shadow matrix
    // samples this frame's shadow map in the wrong place (tester 2026-12-12: sunlit/shaded walls flicker at 30 Hz).
    std::unordered_set<uint64_t> shared_rows_;
    // Task 21 (GPT, PC-measured 2026-12-12): NFS lights the scene in deferred passes that rebuild each pixel's
    // world position from depth with their OWN copies of the camera (the inverse of c0-c2's 3x3 part and the eye).
    // Left at tick N under a halfway camera, lamps flare and lit walls (the garage doors) flip every frame.
    // NFS_REPLAY60_RESOLVE=0 turns this off.
    struct ResolveCamera {
        float axis[3][3]; // columns of the inverse, by screen axis
        float eye[3];
    };
    static bool decode_camera(const uint8_t* bytes, ResolveCamera& out) {
        float m[3][4];
        std::memcpy(m, bytes, sizeof(m));
        double inv[3][3];
        for (int i = 0; i < 3; ++i) {
            const float* b = m[(i + 1) % 3];
            const float* c = m[(i + 2) % 3];
            for (int j = 0; j < 3; ++j) {
                const int u = (j + 1) % 3, v = (j + 2) % 3;
                inv[i][j] = double(b[u]) * c[v] - double(b[v]) * c[u];
            }
        }
        double det = 0;
        for (int j = 0; j < 3; ++j) det += m[0][j] * inv[0][j];
        if (!std::isfinite(det) || std::fabs(det) < 1e-6) return false;
        for (int j = 0; j < 3; ++j) {
            double pos = 0;
            for (int i = 0; i < 3; ++i) {
                const double k = inv[i][j] / det;
                if (!std::isfinite(k)) return false;
                out.axis[i][j] = float(k);
                pos -= k * m[i][3];
            }
            if (!std::isfinite(pos)) return false;
            out.eye[j] = float(pos);
        }
        return true;
    }
    static bool same_xyz(const uint8_t* data, const float* ref, float tolerance) {
        float xyz[3];
        std::memcpy(xyz, data, sizeof(xyz));
        for (int j = 0; j < 3; ++j)
            if (!(std::fabs(xyz[j] - ref[j]) <= tolerance)) return false;
        return true;
    }
    // The headlight cone uses a world-space inverse volume (VS) and a
    // camera-relative projector (PS). Move both by the same rigid transform.
    static bool throw29(const uint8_t* av, const uint8_t* ap, const uint8_t* bv, const uint8_t* bp,
                        std::vector<uint8_t>& vsOut, std::vector<uint8_t>& psOut) {
        if (!av || !ap || !bv || !bp || vsOut.size()!=128) return false;
        ResolveCamera a{},b{},g{};
        if (!decode_camera(av,a) || !decode_camera(bv,b) || !decode_camera(vsOut.data(),g)) return false;
        for(int i : {0,1,3}) {
            const int k=i==3?2:i;
            if(!same_xyz(ap+i*16,a.axis[k],.0002f) || !same_xyz(bp+i*16,b.axis[k],.0002f)) return false;
        }
        float p[11][4],q[11][4],v[8][4];
        std::memcpy(p,ap,sizeof p); std::memcpy(q,bp,sizeof q); std::memcpy(v,bv,sizeof v);
        using Vec=std::array<double,3>;
        auto dot=[](Vec x,Vec y){return x[0]*y[0]+x[1]*y[1]+x[2]*y[2];};
        auto cross=[](Vec x,Vec y)->Vec{return {x[1]*y[2]-x[2]*y[1],x[2]*y[0]-x[0]*y[2],x[0]*y[1]-x[1]*y[0]};};
        Vec A{},B{},G{},step{},axis{};
        for(int k=0;k<3;++k){
            A[k]=double(a.eye[k])+p[4][k]; B[k]=double(b.eye[k])+q[4][k];
            step[k]=A[k]-B[k]; G[k]=B[k]+.5*step[k];
        }
        if(!(dot(step,step)<16)) return false;
        // Sum cross products of corresponding unit columns = 2 sin(angle) * axis.
        double trace=0;
        for(int i : {0,1,3}){
            Vec x{},y{};
            for(int k=0;k<3;++k){x[k]=p[7+k][i]; y[k]=q[7+k][i];}
            double xx=dot(x,x), yy=dot(y,y);
            if(!(xx>.01 && yy>.01 && std::abs(xx/yy-1)<.02)) return false;
            double inv=1/std::sqrt(xx*yy);
            trace+=dot(y,x)*inv;
            auto z=cross(y,x);
            for(int k=0;k<3;++k)axis[k]+=z[k]*inv;
        }
        if(!(trace>2.7 && trace<3.001))return false;
        double c=.5*std::sqrt(1+trace);
        for(double& h:axis)h/=4*c;
        auto turn=[&](Vec x){
            Vec y=cross(axis,x),z=cross(axis,y);
            for(int k=0;k<3;++k)x[k]+=y[k]+z[k]/(1+c);
            return x;
        };
        for(int i=4;i<8;++i){
            Vec x{};
            for(int k=0;k<3;++k)x[k]=v[i][k]-B[k]*v[i][3];
            x=turn(x);
            for(int k=0;k<3;++k)v[i][k]=float(x[k]+G[k]*v[i][3]);
        }
        for(int i=0;i<4;++i){
            Vec col{q[7][i],q[8][i],q[9][i]}, turned=turn(col);
            double t=q[10][i];
            for(int k=0;k<3;++k){
                t+=col[k]*q[4][k]-turned[k]*(G[k]-g.eye[k]);
                q[7+k][i]=float(turned[k]);
            }
            q[10][i]=float(t);
        }
        // Preserve packed c4.w (often a NaN), colour, falloff and clip terms.
        for(int k=0;k<3;++k)q[4][k]=float(G[k]-g.eye[k]);
        for(int i=0;i<3;++i)std::memcpy(q[i==2?3:i],g.axis[i],12);
        std::memcpy(vsOut.data()+64,v+4,64);
        psOut.resize(sizeof q);
        std::memcpy(psOut.data(),q,sizeof q);
        return true;
    }

    // Projector geometry is streamed. Its VB and IB change on alternate ticks.
    static const uint8_t* projector29(const auto& f, const auto& camera) {
        const uint8_t* result=nullptr;
        for(const auto& d:f.draws){
            if(!d.blend)continue;
            uint32_t n=0;
            const auto* vs=vs_bank(f,d,n);
            if(!vs || n!=128 || std::memcmp(vs,camera.data(),64))continue;
            for(uint32_t i=0;i<d.slot_count;++i){
                const auto& r=f.slots[d.first_slot+i];
                if(r.index!=65 || r.size!=176)continue;
                if(result)return nullptr;
                result=f.data.data()+r.offset;
            }
        }
        return result;
    }
    uint64_t sel_light_ = 0, sel_prop_ = 0;
    // The three lighting layouts (exact register layouts, never by shader hash: the mirror shares the main VS).
    // vs = this tick's VS bank, out = its copy with the halfway camera already in c0-c2. True when one matched.
    bool fix_lighting(const RegConstants& rc, std::vector<uint8_t>& out) {
        const uint8_t* vs = rc.data[0];
        const uint32_t vs_bytes = rc.bytes[0];
        ResolveCamera real{}, half{};
        if (vs_bytes < 8 * 16 || !decode_camera(vs, real) || !decode_camera(out.data(), half)) return false;
        const uint8_t* ps = (rc.data[1] && rc.bytes[1] >= 4 * 16 && rc.bytes[1] <= 4096) ? rc.data[1] : nullptr;
        if (!ps && vs_bytes == 10 * 16 && same_xyz(vs + 6 * 16, real.axis[0], 1e-4f) && same_xyz(vs + 7 * 16, real.axis[1], 1e-4f) &&
            same_xyz(vs + 9 * 16, real.axis[2], 1e-4f)) { // inside a point light: a fullscreen quad, no PS bank
            float rel[3];
            std::memcpy(rel, vs + 4 * 16, 12);
            for (int j = 0; j < 3; ++j) rel[j] += real.eye[j] - half.eye[j];
            std::memcpy(out.data() + 4 * 16, rel, 12);
            std::memcpy(out.data() + 6 * 16, half.axis[0], 12);
            std::memcpy(out.data() + 7 * 16, half.axis[1], 12);
            std::memcpy(out.data() + 9 * 16, half.axis[2], 12);
            return true;
        }
        if (!ps) return false;
        std::vector<uint8_t>& pout = replay_reg_scratch_[1];
        static const bool headThrow = option23("NFS_REPLAY60_HEAD_THROW")==1;
        if (headThrow && vs_bytes==128 && rc.bytes[1]==176 &&
            rc.shader[0]==0x83527bd3de4e471full && rc.shader[1]==0x57d3c9ca4a832634ull &&
            projector29(recs_[rec_cur_],cam_cur_) &&
            throw29(cam_prev_.data(),projector29(recs_[rec_cur_^1],cam_prev_),vs,ps,out,pout)) {
            replay_ps_regs_ = pout.data();
            return true;
        }
        if ((vs_bytes == 10 * 16 || vs_bytes == 11 * 16) && same_xyz(ps, real.axis[0], 1e-4f) &&
            same_xyz(ps + 16, real.axis[1], 1e-4f) && same_xyz(ps + 3 * 16, real.axis[2], 1e-4f)) { // local light volumes
            float world[3], rel[3];
            std::memcpy(world, vs + vs_bytes - 16, 12);
            for (int i = 0; i < 3; ++i) rel[i] = world[i] - real.eye[i];
            if (!same_xyz(vs + 4 * 16, rel, 0.01f)) return false;
            Sprites4::V lamp{};
            if(lights33_ && (rc.shader[0]==0xd1a3d10916eb2b4full || rc.shader[0]==0xfcef80eafd706bb8ull) &&
               vehicleLight33({world[0],world[1],world[2]},lamp)){
                std::memcpy(world,&lamp,12);
                std::memcpy(out.data()+vs_bytes-16,world,12);
                ++lightVolume33_;
            }else if (task22_on() && move_light22(vs, vs_bytes, world))
                std::memcpy(out.data() + vs_bytes - 16, world, 12);
            for (int i = 0; i < 3; ++i) rel[i] = world[i] - half.eye[i];
            std::memcpy(out.data() + 4 * 16, rel, 12);
            pout.assign(ps, ps + rc.bytes[1]);
            std::memcpy(pout.data(), half.axis[0], 12);
            std::memcpy(pout.data() + 16, half.axis[1], 12);
            std::memcpy(pout.data() + 3 * 16, half.axis[2], 12);
            replay_ps_regs_ = pout.data();
            return true;
        }
        if (vs_bytes == 8 * 16 && rc.bytes[1] >= 20 * 16 && same_xyz(vs + 4 * 16, real.axis[0], 1e-4f) &&
            same_xyz(vs + 5 * 16, real.axis[1], 1e-4f) && same_xyz(vs + 7 * 16, real.axis[2], 1e-4f) &&
            same_xyz(ps + 16 * 16, real.eye, 0.01f)) { // the main deferred resolve (shadow atlas stays tick N's, paired)
            std::memcpy(out.data() + 4 * 16, half.axis[0], 12);
            std::memcpy(out.data() + 5 * 16, half.axis[1], 12);
            std::memcpy(out.data() + 7 * 16, half.axis[2], 12);
            pout.assign(ps, ps + rc.bytes[1]);
            std::memcpy(pout.data() + 16 * 16, half.eye, 12);
            if(contact33_)contactPoint33(rc,pout.data());
            if (same_xyz(ps + 19 * 16, real.axis[2], 1e-4f)) std::memcpy(pout.data() + 19 * 16, half.axis[2], 12);
            replay_ps_regs_ = pout.data();
            return true;
        }
        return false;
    }
    // Static props can swap draw order while the camera moves and pair with a neighbour: a draw whose exact
    // transform (last 4 rows of an 8/9-row bank, w=1) a TV draw had last tick stays still (Task 21: signs merged).
    std::vector<std::array<uint8_t, 64>> previous_props_;
    static bool prop_transform(const uint8_t* data, uint32_t bytes, std::array<uint8_t, 64>& t) {
        if (bytes != 8 * 16 && bytes != 9 * 16) return false;
        float w;
        std::memcpy(&w, data + bytes - 4, 4);
        if (w != 1.f) return false;
        std::memcpy(t.data(), data + bytes - 64, 64);
        return true;
    }
    std::unordered_set<uint64_t> previous_objects_; // (bank size, rows c4+) of last tick's TV draws, any layout
    void find_previous_props(const FrameRec& prev) {
        previous_props_.clear();
        if (indexed23(prev) && index23_->hasCamera && index23_->camera == cam_prev_) {
            previous_objects_.swap(index23_->tails);
            return;
        }
        previous_objects_.clear();
        for (const RecDraw& d : prev.draws) {
            for (uint32_t i = 0; i < d.slot_count; ++i) {
                const RecSlot& sl = prev.slots[d.first_slot + i];
                if (sl.index != 64) continue;
                const uint8_t* p = prev.data.data() + sl.offset;
                std::array<uint8_t, 64> t;
                if (sl.size >= 64 && !std::memcmp(p, cam_prev_.data(), 64)) {
                    if (!fast23_ && prop_transform(p, sl.size, t)) previous_props_.push_back(t);
                    if (sl.size > 64 && (!fast23_ || !task22_on() || sl.size >= 384)) previous_objects_.insert(fnv(p + 64, sl.size - 64) ^ sl.size);
                }
                break;
            }
        }
        std::sort(previous_props_.begin(), previous_props_.end());
    }
    // Wheels (GPT, Task 21 follow-up, PC: 44 of 56 wheel corners split across their ~7 draws by up to 1.6 units,
    // tester video: rear wheels leave the car every in-between frame). Each wheel's draws (materials, passes) share
    // one center: find the player car's 4 centers per tick, match them across ticks by shape after removing the
    // car's translation (never by spin or by the packed w), and give every draw of a corner one halfway center,
    // keeping this tick's rotation/spin/w. Ambiguous: the whole wheel stays at this tick, never half of it.
    // NFS_REPLAY60_WHEELS=0 turns it off.
    using Center = std::array<float, 3>;
    // Task 22. Opt-in until tested on device with the same capture.
    static bool task22_on() {
        static const char* flag = std::getenv("NFS_REPLAY60_TASK22");
        return flag && flag[0] == '1';
    }
    bool vehicle_step_valid_ = false;
    Center vehicle_now_{}, vehicle_step_{};
    // Astra (council, 2026-12-14): in the in-between frame the near shadow band redraws the player's casters at
    // tick N while the visible car sits halfway back, so its shadow leads the car. Move only the known player
    // body/wheel caster rows by the matched car's half step; keep their own offset, w, spin and the light matrix.
    const bool fov_blend_ = [] { const char* v = std::getenv("NFS_REPLAY60_FOV"); return !v || std::atoi(v) != 0; }(); // (default on; =0: old cut rule)
    uint64_t cut_why_[4] = {};
    const bool car_label_ = replay60_ && position_only_ == 4 && option23("NFS_REPLAY60_CAR_LABEL") == 1;
    const bool glow_cam_ = replay60_ && position_only_ == 4 && option23("NFS_REPLAY60_GLOW_CAM") == 1;
    uint64_t sel_glow_ = 0;
    const bool player_shadow_ = replay60_ && position_only_ == 4 && option23("NFS_REPLAY60_PLAYER_SHADOW") == 1;
    std::vector<uint8_t> player_shadow_regs_;
    unsigned player_shadow_draws_ = 0;
    unsigned casterBody32_=0, casterWheel32_=0, casterMiss32_=0, casterFrames32_=0;
    unsigned casterMid32_=0, casterMidSeen32_=0;
    bool casterMap32(uint32_t addr) const {
        return addr==0xf4520000 || (midMap32_ && addr==0xf4720000);
    }
    bool player_shadow(uint64_t shader, const uint32_t* live, uint32_t bytes, bool middle=false) {
        if (!caster32_ && !vehicle_step_valid_) return false;
        uint32_t row;
        switch (shader) {
        case 0xc81187bb7c0296c5ull: row = 151; break;
        case 0x43a774748dcc31abull: case 0xb5e323f4bb754af2ull:
        case 0x5b3b6908fe72a1e9ull: case 0xbb4b394f79d7a722ull: row = 7; break;
        default: return false;
        }
        if (bytes < 16 * row + 12 || bytes > 4096) return false;
        if (middle) ++casterMidSeen32_;
        Center p;
        std::memcpy(p.data(), live + 4 * row, 12);
        bool moved=false;
        if (caster32_) {
            // The shadow camera has its own basis. Transfer only the displacement
            // of a unique current TV anchor, retaining the caster's own offset.
            const Vehicles27::Anchor* hit=nullptr;
            for (const auto& q:vehicles27_.anchors) {
                if (q.wheel!=(row==7) || !(dist2(p,q.from)<.0625f)) continue;
                if (hit) { ++casterMiss32_; return false; }
                hit=&q;
            }
            if (hit) {
                for (int k=0;k<3;++k) p[k]+=hit->to[k]-hit->from[k];
                moved=true;
                if (row==7) ++casterWheel32_; else ++casterBody32_;
                if (middle) ++casterMid32_;
            } else ++casterMiss32_;
        }
        if (!moved) {
            if (middle || !player_shadow_ || !vehicle_step_valid_) return false;
            if (row == 151 && !(dist2(p, vehicle_now_) < 1.f)) return false;
            for (int k = 0; k < 3; ++k) p[k] += 0.5f * vehicle_step_[k];
            if (row == 7 && std::none_of(wheel_out_.begin(), wheel_out_.end(), [&](const auto& e) {
                    return e.second.trusted && dist2(e.second.xyz, p) < .0625f; }))
                return false;
        }
        player_shadow_regs_.resize(4096);
        std::memcpy(player_shadow_regs_.data(), live, bytes);
        std::memcpy(player_shadow_regs_.data() + 16 * row, p.data(), 12);
        ++player_shadow_draws_;
        return true;
    }
    bool move_light22(const uint8_t* vs, uint32_t size, float* world) {
        if (!vehicle_step_valid_ || !objects_on()) return false;
        Center p{world[0],world[1],world[2]}, predicted = p, found{};
        if (!(dist2(p, vehicle_now_) < 16.f)) return false;
        for (int i = 0; i < 3; ++i) predicted[i] += vehicle_step_[i];
        const float len2 = dist2(predicted, p);
        if (!(len2 > .0025f)) return false;
        int hits = 0;
        const FrameRec& prev = recs_[rec_cur_ ^ 1];
        for (const auto& d : prev.draws) {
            uint32_t n = 0;
            const auto* a = vs_bank(prev, d, n);
            if (!a || n != size || std::memcmp(a, cam_prev_.data(), 64) || std::memcmp(a + 80, vs + 80, 16)) continue;
            Center loc;
            std::memcpy(loc.data(), a + n - 16, 12);
            if (dist2(loc, p) < 1e-6f) return false;
            if (!(dist2(loc, predicted) < std::min(.0625f, len2 * .25f))) continue;
            found = loc;
            ++hits;
        }
        if (hits != 1) return false;
        for (int i = 0; i < 3; ++i) world[i] = found[i] + .5f * (p[i] - found[i]);
        return true;
    }
    struct WheelSet {
        std::array<Center, 4> points{};
        size_t count = 0;
        Center mean{};
    };
    struct WheelOut { uint32_t slot; Center xyz; bool trusted; };
    std::unordered_map<uint32_t, WheelOut> wheel_out_;
    uint64_t sel_wheel_ = 0, sel_wheel_held_ = 0;
    static float dist2(const Center& a, const Center& b) {
        float s = 0;
        for (int k = 0; k < 3; ++k) s += (a[k] - b[k]) * (a[k] - b[k]);
        return s;
    }
    static const uint8_t* vs_bank(const FrameRec& f, const RecDraw& d, uint32_t& bytes) {
        for (uint32_t i = 0; i < d.slot_count; ++i) {
            const RecSlot& sl = f.slots[d.first_slot + i];
            if (sl.index != 64) continue;
            bytes = sl.size;
            return f.data.data() + sl.offset;
        }
        return nullptr;
    }
    // Task 27. The packed fourth word can separate materials within one tick,
    // but changes with motion and can be shared by two identical cars.
    struct Vehicles27 {
        using P = std::array<float,3>;
        struct Bank {
            uint32_t draw, rows, slot;
            uint64_t key;
            const uint8_t* data;
            P pos(uint32_t j) const {
                P p;
                std::memcpy(p.data(), data + 16*j, 12);
                return p;
            }
            uint32_t tag(uint32_t j) const {
                uint32_t w;
                std::memcpy(&w, data + 16*j + 12, 4);
                return w;
            }
        };
        struct Corner { P p; uint32_t tag; std::vector<Bank> parts; };
        struct Car {
            P p;
            uint32_t tag;
            std::vector<Bank> parts;
            std::vector<Corner> wheels;
        };
        struct Change { uint32_t slot; P from, to; };
        struct Anchor { P from,to; bool wheel; std::array<P,3> axes{}; };
        std::vector<Anchor> anchors;
        const bool trucks=Sprites4::enabled("NFS_REPLAY60_T10_TRUCKS");
        const bool caster=Sprites4::enabled("NFS_REPLAY60_T9_SHADOWS") ||
            Sprites4::enabled("NFS_REPLAY60_T10_SHADOWS") || Sprites4::enabled("NFS_REPLAY60_T10_SKIDS") ||
            Sprites4::enabled("NFS_REPLAY60_T10_LIGHTS");
        unsigned long33=0,six33=0,turn33=0,failed33=0,frames33=0;
        std::unordered_map<uint32_t,std::vector<Change>> output;

        static float dot(const P& a, const P& b) {
            return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
        }
        static P sub(const P& a, const P& b) {
            return {a[0]-b[0],a[1]-b[1],a[2]-b[2]};
        }
        static float sq(const P& p) { return dot(p,p); }
        static float dist(const P& a, const P& b) { return sq(sub(a,b)); }
        static bool rigid(const Bank& b, uint32_t j) {
            P x=b.pos(j-3), y=b.pos(j-2), z=b.pos(j-1);
            return std::abs(sq(x)-1)<.025f && std::abs(sq(y)-1)<.025f && std::abs(sq(z)-1)<.025f &&
                std::abs(dot(x,y))<.025f && std::abs(dot(x,z))<.025f && std::abs(dot(y,z))<.025f;
        }
        std::vector<Car> collect(const std::vector<Bank>& banks) const {
            std::vector<Corner> points;
            for (const Bank& b : banks) if (b.slot) {
                P p=b.pos(b.slot);
                if (!(sq(p)<1e10f)) continue;
                uint32_t w=b.tag(b.slot);
                auto it=std::find_if(points.begin(),points.end(),[&](const Corner& c){return c.p==p && c.tag==w;});
                if (it==points.end()) points.push_back({p,w,{b}});
                else it->parts.push_back(b);
            }
            if (points.empty()) return {};
            std::vector<Car> cars;
            // A rigid body transform occurs in several different banks. Reject
            // stale palette tails without support from wheels in this TV pass.
            for (auto b : banks) {
                if (b.slot) continue;
                for (uint32_t j=7;j<b.rows && j<180;++j) {
                    uint32_t w=b.tag(j);
                    if (!w) continue;
                    P p=b.pos(j);
                    if (std::none_of(points.begin(),points.end(),[&](const Corner& c){
                            return c.tag==w && dist(c.p,p)<(trucks ? 20.25f : 9.f);
                        }) || !rigid(b,j)) continue;
                    auto it=std::find_if(cars.begin(),cars.end(),[&](const Car& car){return car.tag==w && car.p==p;});
                    b.slot=j;
                    if (it==cars.end()) cars.push_back({p,w,{b},{}});
                    else it->parts.push_back(b);
                }
            }
            cars.erase(std::remove_if(cars.begin(),cars.end(),[](const Car& c){
                return std::none_of(c.parts.begin(),c.parts.end(),[&](const Bank& b){return b.key!=c.parts.front().key;});
            }),cars.end());
            // The skinned bank stores the same xyz in c180 with a zero w.
            for (auto b : banks) if (!b.slot && b.rows==256 && b.tag(180)==0) {
                for (auto& car : cars) if (b.tag(188)==car.tag && dist(b.pos(180),car.p)<4e-6f) {
                    b.slot=180;
                    car.parts.push_back(b);
                    break;
                }
            }
            // Some additional rim materials use c14. Require an exact known
            // wheel center, including w, before admitting another short bank.
            for (auto b : banks) if (!b.slot && (b.rows==16 || b.rows==17)) {
                for (auto& c : points) if (c.tag==b.tag(14) && c.p==b.pos(14) && rigid(b,14)) {
                    b.slot=14;
                    c.parts.push_back(b);
                    break;
                }
            }
            for (auto& c : points) {
                Best best;
                for (size_t i=0;i<cars.size();++i) {
                    if (cars[i].tag!=c.tag) continue;
                    const float d=dist(cars[i].p,c.p);
                    if (d>.36f && d<(trucks ? 20.25f : 9.f)) best.add(int(i),d);
                }
                if (best.clear()) cars[best.index].wheels.push_back(std::move(c));
            }
            cars.erase(std::remove_if(cars.begin(),cars.end(),[this](const Car& c){
                const auto n=c.wheels.size();
                if(n==4)return false;
                if(!trucks || (n!=6 && n!=8))return true;
                // Reject partial neighbours of the same tag. Each axle must
                // have a wheel across the vehicle at a similar local depth.
                const auto& part=c.parts.front();
                for(const auto& q:c.wheels){
                    auto v=sub(q.p,c.p);
                    float lateral=dot(v,part.pos(part.slot-3));
                    if(!(std::abs(lateral)>.45f && std::abs(lateral)<1.65f &&
                         std::abs(dot(v,part.pos(part.slot-2)))<1.6f))return true;
                    if(std::none_of(c.wheels.begin(),c.wheels.end(),[&](const Corner& other){
                        return std::abs(dot(sub(other.p,c.p),part.pos(part.slot-3))+lateral)<.32f &&
                            std::abs(dot(sub(other.p,q.p),part.pos(part.slot-1)))<.32f;
                    }))return true;
                }
                return false;
            }),cars.end());
            return cars;
        }
        const bool slow=Sprites4::enabled("NFS_REPLAY60_T9_WHEELS");
        unsigned samples=0, turn=0, reject=0;
        bool spin(const Corner& x,const Corner& y,float step){
            if(x.parts.size()!=y.parts.size() || y.parts.empty() || y.parts.size()>32)return false;
            using Pose=Props29::Pose;
            auto pose=[](const Bank& q){
                return Pose{q.pos(q.slot-3),q.pos(q.slot-2),q.pos(q.slot-1),q.pos(q.slot)};
            };
            std::array<Pose,32> out;
            unsigned used=0;
            bool rotated=false;
            for(unsigned i=0;i<y.parts.size();++i){
                const auto& b=y.parts[i];
                if(b.slot<7 || !rigid(b,b.slot))return false;
                int id=-1;
                for(unsigned j=0;j<x.parts.size();++j){
                    const auto& a=x.parts[j];
                    if(a.key!=b.key || a.slot!=b.slot || a.rows!=b.rows)continue;
                    if(id>=0 && pose(a)!=pose(x.parts[id]))return false;
                    if(!(used&(1u<<j)))id=int(j);
                }
                if(id<0)return false;
                used|=1u<<id;
                const auto& a=x.parts[id];
                if(!rigid(a,a.slot))return false;
                Pose l=pose(a),r=pose(b);
                float tr=Props29::trace(l,r);
                // Reject mirrored swaps, high spin, and large angular motion
                // with little travel. Leave stationary brake components on B.
                if(Props29::hand(l)*Props29::hand(r)<=0 || tr<2.415f ||
                   3.f-tr>(5.f*step+.12f)*(5.f*step+.12f))return false;
                out[i]=r;
                if(tr<2.9999f){
                    out[i]=Props29::rigidHalf(l,r);
                    rotated=true;
                }
            }
            if(!rotated)return false;
            for(unsigned i=0;i<y.parts.size();++i){
                const auto& b=y.parts[i];
                for(unsigned k=0;k<3;++k){
                    unsigned row=b.slot-3+k;
                    output[b.draw].push_back({row,b.pos(row),out[i][k]});
                }
            }
            return true;
        }
        void put(const Bank& b, P p) {
            output[b.draw].push_back({b.slot,b.pos(b.slot),p});
        }
        void apply(uint32_t i, const uint8_t* raw, std::vector<uint8_t>& out) const {
            auto it=output.find(i);
            if (it==output.end()) return;
            for (const auto& change : it->second) {
                size_t off=16*change.slot;
                if (off+16<=out.size() && !std::memcmp(raw+off,change.from.data(),12))
                    std::memcpy(out.data()+off,change.to.data(),12);
            }
        }
        static P mix(P a, P b, float t) {
            for (int k=0;k<3;++k) a[k]+=(b[k]-a[k])*t;
            return a;
        }
        struct Best {
            int index=-1;
            float best=1e9f, second=1e9f;
            void add(int i, float score) {
                if (score<best) { second=best; best=score; index=i; }
                else if (score<second) second=score;
            }
            bool clear() const { return index>=0 && second-best>.25f; }
        };
        struct Track { P at, velocity; uint32_t tag; uint64_t tick; };
        std::vector<Track> history;
        template<class Order>
        void build(const std::vector<Bank>& a, const std::vector<Bank>& b,
                   const Order& order, float t, uint64_t tick) {
            auto prev=collect(a), cur=collect(b);
            std::vector<Best> left(prev.size()),right(cur.size());
            std::vector<Track> next;
            for (size_t j=0;j<cur.size();++j) for (size_t i=0;i<prev.size();++i) {
                const Car& x=prev[i];
                const Car& y=cur[j];
                if (x.wheels.size()!=y.wheels.size() || !(dist(x.p,y.p)<16.f)) continue;
                bool mesh=false, ordinal=false;
                for (const auto& q : y.parts) {
                    for (const auto& p : x.parts) if (p.key==q.key && p.slot==q.slot && p.rows==q.rows) {
                        mesh=true;
                        if (q.draw<order.size() && int64_t(order[q.draw])==int64_t(p.draw)) ordinal=true;
                    }
                    if (ordinal) break;
                }
                float score=dist(x.p,y.p);
                bool bridge=false;
                for (const auto& track : history) {
                    if (track.tick+1!=tick || track.at!=x.p || track.tag!=x.tag) continue;
                    // History is valid only at the exact previous endpoint.
                    // Keep a fresh nearest match possible after collisions.
                    float error=sq(sub(sub(y.p,x.p),track.velocity));
                    // A mesh switch can replace every VB at once. Require the
                    // same tag, a prediction within 8 cm and all four offsets.
                    if (!mesh && x.tag==y.tag && error<.0064f) {
                        bridge=std::all_of(y.wheels.begin(),y.wheels.end(),[&](const Corner& q){
                            return std::any_of(x.wheels.begin(),x.wheels.end(),[&](const Corner& p){
                                return dist(sub(q.p,y.p),sub(p.p,x.p))<.01f;
                            });
                        });
                    }
                    float radius=1.f+.4f*std::sqrt(sq(track.velocity));
                    if (error<radius*radius) score=.15f*score+.85f*error-.35f;
                    break;
                }
                if (!mesh && !bridge) continue;
                if (ordinal) score-=.01f; // cannot by itself resolve a tie
                left[i].add(int(j),score);
                right[j].add(int(i),score);
            }
            for (size_t j=0;j<cur.size();++j) {
                const Car& y=cur[j];
                const Best& m=right[j];
                bool ok=m.clear() && left[m.index].clear() && left[m.index].index==int(j);
                const Car& x=ok ? prev[m.index] : y;
                // Match corners in the vehicle's coordinate frame. A wheel's spin
                // and the order of its material draws are independent of its center.
                auto local=[](const Car& car, const Corner& c) {
                    const auto& b=car.parts.front();
                    const P v=sub(c.p,car.p);
                    return P{dot(v,b.pos(b.slot-3)),dot(v,b.pos(b.slot-2)),dot(v,b.pos(b.slot-1))};
                };
                std::array<int,8> source{};
                const int corners=int(y.wheels.size());
                unsigned used=0;
                for (int k=0;k<corners && ok;++k) {
                    Best best;
                    for (int l=0;l<corners;++l)
                        best.add(l,dist(local(x,x.wheels[l]),local(y,y.wheels[k])));
                    ok=best.clear() && best.best<.2025f && !(used & (1u<<best.index));
                    if (ok) used|=1u<<(source[k]=best.index);
                }
                if (ok) next.push_back({y.p,sub(y.p,x.p),y.tag,tick});
                P middle=mix(x.p,y.p,t);
                if (caster && ok){
                    const auto& part=y.parts.front();
                    anchors.push_back({y.p,middle,false,{part.pos(part.slot-3),part.pos(part.slot-2),part.pos(part.slot-1)}});
                }
                for (const auto& q : y.parts) put(q,ok ? middle : q.pos(q.slot));
                bool large=corners>4;
                if(trucks)for(const auto& c:y.wheels)if(dist(y.p,c.p)>4.f)large=true;
                if(trucks && large){
                    if(!ok)++failed33;
                    else if(corners>4)++six33;
                    else ++long33;
                }
                for (int k=0;k<corners;++k) {
                    const auto& c=y.wheels[k];
                    const P p=ok ? mix(x.wheels[source[k]].p,c.p,t) : c.p;
                    if (caster && ok) anchors.push_back({c.p,p,true});
                    for (const auto& part : c.parts) put(part,p);
                    if ((slow || (trucks && large)) && ok) {
                        float step=std::sqrt(dist(x.p,y.p));
                        if(trucks && large && step>.01f && step<.65f){
                            if(spin(x.wheels[source[k]],c,step))++turn33;
                        }else if (slow && step>.01f && step<.20f) {
                            if(spin(x.wheels[source[k]],c,step)) ++turn;
                            else ++reject;
                        }
                    }
                }
            }
            if(trucks && ++frames33%300==0){
                std::fprintf(stderr,"nfs: t33 trucks/300 long=%u multiAxle=%u spinCorners=%u rejected=%u\n",
                    long33,six33,turn33,failed33);
                long33=six33=turn33=failed33=0;
            }
            if(slow && ++samples%300==0){
                std::fprintf(stderr,"nfs: t32 wheels/300 lowSpinCorners=%u rejected=%u\n",turn,reject);
                turn=reject=0;
            }
            history.swap(next);
        }
    };
    Vehicles27 vehicles27_;
    static bool vehicles_on27() {
        static const bool on=[] {
            const char* v=std::getenv("NFS_REPLAY60_VEHICLES");
            return v && v[0]=='1' && !v[1];
        }();
        return on;
    }

    WheelSet collect_wheels(const FrameRec& f, const std::array<uint8_t, 64>& camera, bool current) {
        ResolveCamera view{};
        if (!decode_camera(camera.data(), view)) return {};
        const Center eye{view.eye[0], view.eye[1], view.eye[2]};
        std::unordered_map<uint32_t, WheelSet> groups;
        for (const auto& [draw, slot] : f.wheels) {
            if (draw >= f.draws.size()) continue;
            uint32_t bytes = 0;
            const uint8_t* vs = vs_bank(f, f.draws[draw], bytes);
            if (!vs || bytes < (slot + 1) * 16 || std::memcmp(vs, camera.data(), 64)) continue;
            Center p;
            std::memcpy(p.data(), vs + slot * 16, 12);
            if (!(dist2(p, eye) < 100.f)) continue;
            if (current) wheel_out_.emplace(draw, WheelOut{slot, p, false});
            uint32_t bits; // (the player and nearby traffic differ in the packed w: partitions one tick only)
            std::memcpy(&bits, vs + slot * 16 + 12, 4);
            WheelSet& w = groups[bits];
            if (w.count > 4 || std::find(w.points.begin(), w.points.begin() + w.count, p) != w.points.begin() + w.count) continue;
            if (w.count == 4) {
                ++w.count;
                continue;
            }
            w.points[w.count++] = p;
            for (int k = 0; k < 3; ++k) w.mean[k] += p[k] * 0.25f;
        }
        WheelSet chosen{};
        unsigned eligible = 0;
        float nearest = 36.f, runner = 36.f;
        for (const auto& [bits, c] : groups) {
            if (c.count != 4) continue;
            Center focus;
            for (int k = 0; k < 3; ++k) focus[k] = eye[k] + 6.f * view.axis[2][k];
            const float d = dist2(c.mean, focus);
            if (!(d < 36.f)) continue;
            ++eligible;
            if (d < nearest) { runner = nearest; nearest = d; chosen = c; }
            else runner = std::min(runner, d);
        }
        // In a collision two cars can be near the camera. Confirm the
        // wheel group with two skinned body draws sharing its same-tick tag.
        if (eligible > 1) {
            if (!task22_on()) return {};
            const auto focused = chosen;
            chosen = {};
            for (const auto& [bits, c] : groups) {
                if (c.count != 4) continue;
                Center focus;
                for (int k = 0; k < 3; ++k) focus[k] = eye[k] + 6.f * view.axis[2][k];
                if (!(dist2(c.mean, focus) < 36.f)) continue;
                int seen = 0;
                for (const auto& d : f.draws) {
                    uint32_t n = 0;
                    const auto* vs = vs_bank(f, d, n);
                    if (!vs || n < 384 || n > 4096 || std::memcmp(vs, camera.data(), 64)) continue;
                    for (uint32_t off = 64; off + 16 <= n; off += 16) {
                        if (std::memcmp(vs + off + 12, &bits, 4)) continue;
                        Center p;
                        std::memcpy(p.data(), vs + off, 12);
                        if (dist2(c.mean, p) < 9.f) { ++seen; break; }
                    }
                    if (seen >= 2) break;
                }
                if (seen < 2) continue;
                if (eligible == 2 && nearest < 9.f && runner >= 25.f && c.points == focused.points) return c;
                if (chosen.count) return {};
                chosen = c;
            }
        }
        return chosen;
    }
    void pair_wheels(const WheelSet& a, const WheelSet& b) {
        if (a.count != 4 || b.count != 4 || !(dist2(a.mean, b.mean) < 16.f)) return;
        std::array<int, 4> order{0, 1, 2, 3}, best{};
        float lowest = 1e30f, second = lowest;
        do {
            float worst = 0;
            for (int j = 0; j < 4; ++j) {
                Center t;
                for (int k = 0; k < 3; ++k) t[k] = (a.points[order[j]][k] - a.mean[k]) + b.mean[k];
                worst = std::max(worst, dist2(t, b.points[j]));
            }
            if (worst < lowest) {
                second = lowest;
                lowest = worst;
                best = order;
            } else second = std::min(second, worst);
        } while (std::next_permutation(order.begin(), order.end()));
        if (lowest > 0.25f * 0.25f || second < 1.f) return;
        vehicle_now_ = b.mean;
        for (int i = 0; i < 3; ++i) vehicle_step_[i] = a.mean[i] - b.mean[i];
        vehicle_step_valid_ = true;
        for (auto& [draw, out] : wheel_out_) {
            for (int j = 0; j < 4; ++j) {
                if (out.xyz != b.points[j]) continue;
                for (int k = 0; k < 3; ++k) out.xyz[k] = a.points[best[j]][k] + (b.points[j][k] - a.points[best[j]][k]) * 0.5f;
                out.trusted = true;
                break;
            }
        }
    }
    static bool objects_on() {
        static const bool on = std::getenv("NFS_REPLAY60_OBJ") != nullptr;
        return on;
    }
    static bool wheels_on() {
        static const bool on = [] { const char* e = std::getenv("NFS_REPLAY60_WHEELS"); return !e || e[0] != '0'; }();
        return on;
    }
    static bool resolve_on() {
        static const bool on = [] { const char* e = std::getenv("NFS_REPLAY60_RESOLVE"); return !e || e[0] != '0'; }();
        return on;
    }
    static uint64_t row_key(uint32_t off, const uint8_t* row) {
        uint64_t h = 1469598103934665603ull ^ off;
        for (int i = 0; i < 16; ++i) h = (h ^ row[i]) * 1099511628211ull;
        return h;
    }
    static bool best_camera(const FrameRec& f, std::array<uint8_t, 64>& out) {
        uint32_t best = 0;
        for (const auto& [k, c] : f.cams) {
            if (c.first > best) {
                best = c.first;
                out = c.second;
            }
        }
        return best >= 20; // (a menu or loading frame has no real 3D camera)
    }
    void find_shared_rows(const FrameRec& cur) {
        shared_rows_.clear();
        std::unordered_map<uint64_t, uint32_t> count;
        uint32_t draws = 0;
        for (const RecDraw& d : cur.draws) {
            for (uint32_t i = 0; i < d.slot_count; ++i) {
                const RecSlot& sl = cur.slots[d.first_slot + i];
                if (sl.index != 64 || sl.size <= 64 || sl.size > 4096) continue;
                const uint8_t* p = cur.data.data() + sl.offset;
                if (std::memcmp(p, cam_cur_.data(), 64) != 0) break;
                ++draws;
                for (uint32_t off = 64; off + 16 <= sl.size; off += 16) ++count[row_key(off, p + off)];
                break;
            }
        }
        // A car's parts share its bone rows (~10-20 draws); scene settings are in nearly every draw.
        const uint32_t min = std::max<uint32_t>(50, draws / 4);
        for (const auto& [k, n] : count)
            if (n >= min) shared_rows_.insert(k);
        if (trace_replay_frame()) { // (what the shared rows hold)
            for (const RecDraw& d : cur.draws) {
                for (uint32_t i = 0; i < d.slot_count; ++i) {
                    const RecSlot& sl = cur.slots[d.first_slot + i];
                    if (sl.index != 64 || sl.size <= 64 || sl.size > 4096) continue;
                    const uint8_t* p = cur.data.data() + sl.offset;
                    if (std::memcmp(p, cam_cur_.data(), 64) != 0) break;
                    for (uint32_t off = 64; off + 16 <= sl.size; off += 16) {
                        if (!shared_rows_.count(row_key(off, p + off))) continue;
                        float v[4];
                        std::memcpy(v, p + off, 16);
                        std::fprintf(stderr, "r60sel shared row c%u = %g %g %g %g (%u draws)\n", off / 16, v[0], v[1], v[2], v[3],
                                     count[row_key(off, p + off)]);
                    }
                    return;
                }
            }
        }
        sel_shared_rows_ += shared_rows_.size();
    }
    // One decision per object across ALL its passes (tester 4K video 2026-12-13: the road black for a frame).
    // NFS draws an object in a depth pre-pass and again in a depth-EQUAL colour pass; deciding per draw put one
    // halfway and the other at this tick, the colour pass then drew nothing. The first draw to output a row
    // value fixes it: every later draw holding the same current row gets the same output row.
    struct RowHash {
        size_t operator()(const std::array<uint8_t, 16>& r) const { return fnv(r.data(), 16); }
    };
    std::unordered_map<std::array<uint8_t, 16>, std::array<uint8_t, 16>, RowHash> row_out_;
    uint64_t sel_row_shared_ = 0;
    // (2026-12-13 tester: "first draw decides" froze whole cars at tick B — a car's first pass is often one that
    // cannot pair. Now the frame's blended rows are worked out BEFORE the replay (build_row_cache) and any pass
    // that left such a row at this tick takes the blended value: blended wins.)
    void share_rows(const uint8_t* cur, uint32_t size, std::vector<uint8_t>& out) {
        if (row_out_.empty()) return;
        if (task22_on() && (size < 384 || (cam_state_ == 2 && previous_objects_.count(fnv(cur + 64, size - 64) ^ size)))) return;
        for (uint32_t off = 64; off + 16 <= size; off += 16) {
            if (task22_on()) {
                if (shared_rows_.count(row_key(off, cur + off))) continue;
                float r[4];
                std::memcpy(r, cur + off, 16);
                if (!std::isfinite(r[3]) || !(std::fabs(r[3]) > 4.f) ||
                    !(std::max(std::fabs(r[0]), std::fabs(r[2])) > 10.f)) continue;
            } else if (std::memcmp(out.data() + off, cur + off, 16) != 0) continue;
            std::array<uint8_t, 16> k;
            std::memcpy(k.data(), cur + off, 16);
            if (auto it = row_out_.find(k); it != row_out_.end()) {
                std::memcpy(out.data() + off, it->second.data(), 16);
                ++sel_row_shared_;
            }
        }
    }
    // One object decision (shared by select_constants and build_row_cache): which rows of pb blend toward pa.
    // Returns false when the object stays as this tick has it.
    bool object_rows(const uint8_t* pa, const uint8_t* pb, uint32_t size, uint8_t* out, bool count) {
        if (std::memcmp(pa, cam_prev_.data(), 64) != 0) return false; // (not under the TV camera last tick)
        if (std::memcmp(pa + 64, pb + 64, size - 64) == 0) return false; // (a still object)
        // Rigid props (8/9-row banks: trees, lamps, signs) never blend: they do not move, and when detail levels
        // swap at speed the draw order shifts and they pair with a NEIGHBOUR (tester: trees jump out of place).
        if (size <= 9 * 16) {
            if (count) ++sel_prop_;
            return false;
        }
        if (cam_state_ == 2 && previous_objects_.count(fnv(pb + 64, size - 64) ^ size)) {
            if (count) ++sel_prop_;
            return false;
        }
        uint32_t changed = 0, near = 0;
        // Large banks have no aggregate near-ratio test. Count changes
        // during the actual blend, preserving the original diagnostics.
        const bool once = fast23_ && size >= 384;
        if (!once) for (uint32_t off = 64; off < size; off += 16) {
            if (!std::memcmp(pa + off, pb + off, 16) || shared_rows_.count(row_key(off, pb + off))) continue;
            ++changed;
            near += replay::row_close(pa + off, pb + off);
        }
        if (!once && !changed) {
            if (count) ++sel_shared_;
            return false;
        }
        if (size < 24 * 16 && near * 4 < changed * 3) { // (skinned banks, 24+ rows, blend row by row)
            if (count) ++sel_obj_far_;
            return false;
        }
        bool moved = false;
        for (uint32_t off = 64; off < size; off += 16) {
            if (!std::memcmp(pa + off, pb + off, 16) || shared_rows_.count(row_key(off, pb + off))) continue;
            if (once) ++changed;
            if (!replay::row_close(pa + off, pb + off) || !replay::row_blendable(pa + off, pb + off, replay::row_cos_max())) continue;
            for (int w = 0; w < 4; ++w) {
                float x, y;
                std::memcpy(&x, pa + off + w * 4, 4);
                std::memcpy(&y, pb + off + w * 4, 4);
                const float v = x + (y - x) * 0.5f;
                std::memcpy(out + off + w * 4, &v, 4);
            }
            moved = true;
        }
        if (once && !changed && count) ++sel_shared_;
        if (moved && count) ++sel_obj_;
        return moved;
    }
    void build_row_cache(const FrameRec& prev, const FrameRec& cur) {
        row_out_.clear();
        if (!objects_on() || !cam_state_ || !blend_frame_) return;
        std::vector<uint8_t> tmp;
        for (uint32_t j = 0; j < cur.draws.size(); ++j) {
            if (match_[j] < 0 || wheel_out_.count(j)) continue;
            uint32_t sb = 0, sa = 0;
            const uint8_t* pb = vs_bank(cur, cur.draws[j], sb);
            const uint8_t* pa = vs_bank(prev, prev.draws[static_cast<uint32_t>(match_[j])], sa);
            if (!pb || !pa || sa != sb || sb <= 64 || sb > 4096 || std::memcmp(pb, cam_cur_.data(), 64)) continue;
            if (task22_on() && sb < 384) continue;
            tmp.assign(pb, pb + sb);
            if (!object_rows(pa, pb, sb, tmp.data(), false)) continue;
            for (uint32_t off = 64; off < sb; off += 16) {
                if (!std::memcmp(tmp.data() + off, pb + off, 16)) continue;
                std::array<uint8_t, 16> k, v;
                std::memcpy(k.data(), pb + off, 16);
                std::memcpy(v.data(), tmp.data() + off, 16);
                row_out_.try_emplace(k, v);
            }
        }
    }
    void pick_cameras(const FrameRec& prev, const FrameRec& cur) {
        cam_state_ = 0;
        wheel_out_.clear();
        vehicle_step_valid_ = false;
        row_out_.clear();
        ++sel_frames_;
        if (prev.frame + 1 != cur.frame || !best_camera(prev, cam_prev_) || !best_camera(cur, cam_cur_)) {
            ++sel_cut_;
            ++cut_why_[0];
            return;
        }
        const double sharedStart = stats23_ ? thread_cpu_seconds() : 0;
        find_shared_rows(cur);
        if (stats23_) report23_.shared += (thread_cpu_seconds() - sharedStart) * 1000;
        if (cam_prev_ == cam_cur_) { // (still camera: only moving objects blend)
            cam_state_ = 1;
            return;
        }
        for (int row = 0; row < 3; ++row) {
            if (!replay::row_blendable(cam_prev_.data() + row * 16, cam_cur_.data() + row * 16, replay::row_cos_max())) {
                ++sel_cut_; // (a camera cut or a jump: the replay shows this frame's camera)
                ++cut_why_[1];
                return;
            }
        }
        if (std::memcmp(cam_prev_.data() + 48, cam_cur_.data() + 48, 16) != 0) { // (depth terms: fov/near/far)
            // NFS widens the field of view with speed and nitro, so these terms drift a little every tick while
            // accelerating. Treating that as a cut showed a copy (= a 30 fps moment). Small drift: blend it too.
            bool small = fov_blend_;
            for (int w = 12; small && w < 16; ++w) {
                float x, y;
                std::memcpy(&x, cam_prev_.data() + w * 4, 4);
                std::memcpy(&y, cam_cur_.data() + w * 4, 4);
                if (!std::isfinite(x) || !std::isfinite(y) || std::abs(y - x) > 0.05f * std::max(1e-3f, std::abs(x) + std::abs(y)))
                    small = false;
            }
            if (!small) {
                ++sel_cut_;
                ++cut_why_[2];
                return;
            }
            ++cut_why_[3];
        }
        cam_state_ = 2;
        const double previousStart = stats23_ ? thread_cpu_seconds() : 0;
        if (resolve_on()) find_previous_props(prev);
        if (stats23_) report23_.previous += (thread_cpu_seconds() - previousStart) * 1000;
        const double wheelsStart = stats23_ ? thread_cpu_seconds() : 0;
        if (wheels_on()) pair_wheels(collect_wheels(prev, cam_prev_, false), collect_wheels(cur, cam_cur_, true));
        if (stats23_) report23_.wheels += (thread_cpu_seconds() - wheelsStart) * 1000;
    }
    // A material may carry the TV eye in other rows, with packed flags in w.
    // Run after object sharing, including for an unpaired pass.
    void material_eye22(const RegConstants& rc, std::vector<uint8_t>& out) {
        static const bool enabled = [] {
            const char* e = std::getenv("NFS_REPLAY60_GLASS");
            return !e || e[0] != '0';
        }();
        if (!enabled || cam_state_ != 2 || !resolve_on() || rc.bytes[0] < 384 ||
            !rc.data[1] || rc.bytes[1] < 64 || rc.bytes[1] > 4096) return;
        ResolveCamera real{}, half{};
        if (!decode_camera(rc.data[0], real) || !decode_camera(out.data(), half)) return;
        for (uint32_t off = 64; off + 16 <= rc.bytes[0]; off += 16)
            if (same_xyz(rc.data[0] + off, real.eye, .01f))
                std::memcpy(out.data() + off, half.eye, 12);
        auto& pixels = replay_reg_scratch_[1];
        bool copied = false;
        for (uint32_t off = 0; off + 16 <= rc.bytes[1]; off += 16) {
            if (!same_xyz(rc.data[1] + off, real.eye, .01f)) continue;
            if (!copied) {
                pixels.assign(rc.data[1], rc.data[1] + rc.bytes[1]);
                replay_ps_regs_ = pixels.data();
                copied = true;
            }
            std::memcpy(pixels.data() + off, half.eye, 12);
        }
    }
    const bool wires33_=Sprites4::enabled("NFS_REPLAY60_T10_CABLES");
    const bool sun33_=Sprites4::enabled("NFS_REPLAY60_T10_FLARE");
    const bool jump33_=Sprites4::enabled("NFS_REPLAY60_T10_JUMP");
    unsigned views33_=0,wire33_[3]{},sunDisk33_=0,sky33_=0,hud33_=0,newHud33_=0;
    unsigned rays33_=0;
    struct FlareStats34 {
        unsigned seen[5]{}, half[5]{}, variant=0, attempts=0, active=0;
    } stats34_;
    unsigned bypass34_=0, kept34_=0, ticks34_=0;
    static bool zeroSun34(const uint32_t* v) {
        return !(v[8] | v[9] | v[10]); // c2.rgb, positive zeroes only
    }
    static int onScreen34(const uint32_t* v) {
        float m[16], dir[3];
        std::memcpy(m,v,sizeof m);
        std::memcpy(dir,v+36,sizeof dir);
        auto axis=[&](int i){return m[i]*dir[0]+m[i+4]*dir[1]+m[i+8]*dir[2];};
        const float w=axis(3), x=std::abs(axis(0)), y=std::abs(axis(1));
        if (!(std::isfinite(x) && std::isfinite(y) && std::isfinite(w))) return -1;
        if (w>0 && x<w && y<w) return 1;
        return (w<=0 || x>1.25f*w || y>1.25f*w) ? 0 : -1;
    }
    void logFlare34() {
        if (flare34_ && ++stats34_.attempts==300) {
            auto& f=stats34_;
            std::fprintf(stderr,"nfs: t34 flare/300 half/seen sky=%u/%u disk=%u/%u fan=%u/%u dirt=%u/%u variants=%u nonzero=%u\n",
                f.half[Dome34],f.seen[Dome34],f.half[Disc34],f.seen[Disc34],
                f.half[Fan34],f.seen[Fan34],f.half[Dirt34],f.seen[Dirt34],f.variant,f.active);
            f={};
        }
        if (noStall34_ && ++ticks34_==300) {
            std::fprintf(stderr,"nfs: t34 nostall/300 visibilityBypass=%u kept=%u\n",bypass34_,kept34_);
            bypass34_=kept34_=ticks34_=0;
        }
    }
    bool rays33(const RegConstants& rc){
        // T11 dispatch has already qualified the guest program and TV pass.
        if (rc.bytes[0]<48 || rc.bytes[0]>4096) return false;
        // c1 is the unit solar vector in view space, without projection
        // scale. The associated screen dirt and fullscreen fan stay fixed.
        using V=Sprites4::V;
        V ray;
        std::memcpy(&ray,rc.data[0]+16,12);
        if(!(std::abs(ray.len2()-1.f)<.002f))return false;
        Sprites4::Camera a,b;
        if(!a.load(cam_prev_.data()) || !b.load(cam_cur_.data()))return false;
        V world=b.inv[0]*(ray.x*std::sqrt(b.row[0].len2()))+
                b.inv[1]*(ray.y*std::sqrt(b.row[1].len2()))+
                b.inv[2]*(ray.z*std::sqrt(b.row[2].len2()));
        auto project=[&](int k){return world.dot(a.row[k])/std::sqrt(a.row[k].len2());};
        V mid=ray+V{project(0),project(1),project(2)};
        if(!(mid.len2()>3.8f && mid.len2()<4.02f))return false;
        mid=mid*(1.f/std::sqrt(mid.len2()));
        auto& out=replay_reg_scratch_[0];
        out.assign(rc.data[0],rc.data[0]+rc.bytes[0]);
        std::memcpy(out.data()+16,&mid,12);
        replay_vs_regs_=out.data();return true;
    }
    bool offsetView33(const RegConstants& rc){
        unsigned bank=3,off=0,eye=0;
        const auto vs=rc.shader[0], ps=rc.shader[1];
        const bool solar=flare34_ && (rc.solar34==Dome34 || rc.solar34==Disc34);
        if(!solar && rc.depth!=0xf58e0000)return false;
        if(!solar && wires33_){
            if(vs==0x2926821f598343b8ull && ps==0xc813cdaedcbe4f3dull){bank=0;off=2;eye=6;}
            if(vs==0x2d45a6b23155e4f4ull && ps==0x38195767804d9a48ull){bank=1;off=1;eye=5;}
            if(vs==0x84816f0724a084baull && ps==0x58c358115fe70956ull){bank=2;off=2;eye=14;}
        }
        const bool disk=solar ? (rc.solar34==Disc34 && rc.bytes[0]>=112) :
            sun33_ && vs==0x6cb74c7611a12b54ull && ps==0xe93db4c02238efeaull && rc.bytes[0]==112;
        const bool sky=solar ? (rc.solar34==Dome34 && rc.bytes[0]>=240) :
            sun33_ && vs==0x47e1b162d848483full && ps==0x56d13f4e46f77152ull && rc.bytes[0]==240;
        if(bank==3 && !sky && !disk)return false;
        if(disk)off=3;
        const auto* src=rc.data[0];
        float g[16],a[16],b[16],m[16];
        std::memcpy(a,cam_prev_.data(),64);std::memcpy(b,cam_cur_.data(),64);
        for(int i=0;i<16;++i)g[i]=a[i]+.5f*(b[i]-a[i]);
        ResolveCamera real{},half{};
        if(!decode_camera(cam_cur_.data(),real) || !decode_camera(reinterpret_cast<const uint8_t*>(g),half))return false;
        if(bank<3){
            if(rc.bytes[0]<(eye+1)*16 || std::memcmp(src+off*16,b,64) ||
               !same_xyz(src+eye*16,real.eye,.01f))return false;
            std::memcpy(m,g,64);
        }else{
            // Sky dome and solar disc store the full transposed projection.
            std::memcpy(m,src+off*16,64);
            for(int i=0;i<4;++i){
                if(m[i*4]!=b[i] || m[i*4+1]!=b[i+4] || m[i*4+3]!=b[i+8] ||
                   !(std::abs(m[i*4+2]-(b[i+8]*b[12]+(i==3?b[13]:0.f)))<.003f))return false;
                m[i*4]=g[i];m[i*4+1]=g[i+4];m[i*4+3]=g[i+8];
                m[i*4+2]=g[i+8]*g[12]+(i==3?g[13]:0.f);
            }
        }
        auto& out=replay_reg_scratch_[0];
        out.assign(src,src+rc.bytes[0]);
        std::memcpy(out.data()+off*16,m,64);
        if(bank<3){
            std::memcpy(out.data()+eye*16,half.eye,12);++wire33_[bank];
        }else if(sky){
            for(int i:{0,2}){
                float v;std::memcpy(&v,src+112+4*i,4);
                if(std::abs(v-real.eye[i])<.01f)std::memcpy(out.data()+112+4*i,&half.eye[i],4);
            }
            if (sun33_) ++sky33_;
        }else if (sun33_) ++sunDisk33_;
        replay_vs_regs_=out.data();return true;
    }
    const bool strips33_=Sprites4::enabled("NFS_REPLAY60_T10_SKIDS");
    struct Strip33 { unsigned draw,base; std::vector<uint8_t> bytes; };
    std::vector<Strip33> strips33data_;
    uint64_t stripTick33_=~uint64_t{0};
    unsigned stripFrames33_=0,stripDepth33_=0,stripPairs33_=0,stripTips33_=0;
    static bool depthStrip33(uint64_t vs,uint64_t ps){
        return vs==0x9c4d8d2d4ecbf31full && ps==0xfdc18be554b6db3full;
    }
    static bool colorStrip33(uint64_t vs,uint64_t ps){
        return vs==0xb63542613109dac1ull && ps==0x13a60e7461b881dcull;
    }
    const bool ribbons32_=Sprites4::enabled("NFS_REPLAY60_T9_SKIDS");
    unsigned ribbonFrames32_=0,ribbonSeen32_=0,ribbonFixed32_=0;
    bool skid32(const RegConstants& rc) {
        const bool depth=strips33_ && depthStrip33(rc.shader[0],rc.shader[1]);
        if ((!depth && !colorStrip33(rc.shader[0],rc.shader[1])) ||
            rc.depth!=0xf58e0000 || rc.bytes[0]!=7*16) return false;
        if(!depth)++ribbonSeen32_;
        // The streamed strip uses c0.xyz eye and c1..4 transposed VP.
        // Validate against this TV view, including the expanded depth column.
        float a[16], b[16], m[16], g[16];
        std::memcpy(a,cam_prev_.data(),64);
        std::memcpy(b,cam_cur_.data(),64);
        std::memcpy(m,rc.data[0]+16,64);
        for(int k=0;k<16;++k) g[k]=a[k]+(b[k]-a[k])*.5f;
        for(int i=0;i<4;++i) {
            const float z=b[8+i]*b[12]+(i==3?b[13]:0.f);
            if(m[4*i]!=b[i] || m[4*i+1]!=b[4+i] || m[4*i+3]!=b[8+i] ||
               !(std::abs(m[4*i+2]-z)<.002f))return false;
            m[4*i]=g[i]; m[4*i+1]=g[4+i]; m[4*i+3]=g[8+i];
            m[4*i+2]=g[8+i]*g[12]+(i==3?g[13]:0.f);
        }
        ResolveCamera real{},mid{};
        if(!decode_camera(cam_cur_.data(),real) || !same_xyz(rc.data[0],real.eye,.01f) ||
           !decode_camera(reinterpret_cast<const uint8_t*>(g),mid))return false;
        auto& out=replay_reg_scratch_[0];
        out.assign(rc.data[0],rc.data[0]+rc.bytes[0]);
        std::memcpy(out.data(),mid.eye,12);
        std::memcpy(out.data()+16,m,64);
        replay_vs_regs_=out.data();
        if(depth)++stripDepth33_;else ++ribbonFixed32_;
        return true;
    }
    void select_constants(uint64_t key, const RegConstants& rc) {
        const FrameRec& cur = recs_[rec_cur_];
        const FrameRec& prev = recs_[rec_cur_ ^ 1];
        uint32_t j = replay_draw_;
        bool found = j < cur.draws.size() && cur.draws[j].key == key;
        for (uint32_t k = j; !found && k < cur.draws.size() && k < j + 16; ++k) {
            if (cur.draws[k].key == key) {
                j = k;
                found = true;
            }
        }
        if (found) replay_draw_ = j + 1;
        else ++rb_mismatch_;
        // The fullscreen fan and dirt quads have THREE rows. Dispatch
        // before the generic four-row camera guard, after advancing the cursor.
        if (flare34_ && rc.solar34!=Other34) {
            const auto kind=rc.solar34;
            ++stats34_.seen[kind];
            if (!rc.data[0] || rc.bytes[0]>4096) return;
            const bool ray=kind==Fan34 || kind==Dirt34;
            if (ray && rc.bytes[0]>=48) {
                uint32_t gain[3]; std::memcpy(gain,rc.data[0]+32,12);
                stats34_.active+=bool(gain[0]|gain[1]|gain[2]);
            }
            if (cam_state_==2 && (ray ? rays33(rc) : offsetView33(rc))) {
                ++stats34_.half[kind];
                if (ray && sun33_) ++rays33_;
                return;
            }
            // A failed shape candidate must not suppress normal selection.
        }
        if (!cam_state_ || !rc.data[0] || rc.bytes[0] < 64 || rc.bytes[0] > 4096) return;
        if ((!flare34_ || rc.solar34==Other34) && (wires33_ || sun33_) &&
            cam_state_==2 && offsetView33(rc))return;
        if ((ribbons32_ || strips33_) && (cam_state_==2 || strips33_) && skid32(rc)) return;
        if (glow_cam_ && cam_state_ == 2) { // Neon (2026-12-14): light glow/flare + visibility probe keep the TV camera 1-2 rows lower
            const uint32_t at = rc.shader[0] == 0xadc16858b6e7e352ull ? 32u : rc.shader[0] == 0x84d3e5289b35d073ull ? 16u : 0u;
            if (at && rc.bytes[0] >= at + 64 && std::memcmp(rc.data[0] + at, cam_cur_.data(), 64) == 0) {
                std::vector<uint8_t>& o = replay_reg_scratch_[0];
                o.assign(rc.data[0], rc.data[0] + rc.bytes[0]);
                for (int w = 0; w < 16; ++w) {
                    float x, y;
                    std::memcpy(&x, cam_prev_.data() + w * 4, 4);
                    std::memcpy(&y, cam_cur_.data() + w * 4, 4);
                    const float v = x + (y - x) * 0.5f;
                    std::memcpy(o.data() + at + w * 4, &v, 4);
                }
                replay_vs_regs_ = o.data();
                ++sel_glow_;
                return;
            }
        }
        if (std::memcmp(rc.data[0], cam_cur_.data(), 64) != 0) return; // (not drawn with the TV camera)
        std::vector<uint8_t>& out = replay_reg_scratch_[0];
        out.assign(rc.data[0], rc.data[0] + rc.bytes[0]);
        const char* outcome = "camera";
        struct Trace { // NFS_REPLAY60_TRACE_FRAME: one line per TV-camera draw (car parts must all blend or all hold)
            const Renderer* r; uint32_t j; uint64_t vs; const char*& what;
            ~Trace() { if (r->trace_replay_frame()) std::fprintf(stderr, "r60sel draw=%u vs=%016llx %s\n", j, (unsigned long long)vs, what); }
        } trace{this, j, rc.shader[0], outcome};
        for (int w = 0; cam_state_ == 2 && w < 16; ++w) { // (plain halfway: replay::blend's grid rule would hold whole-number terms)
            float x, y;
            std::memcpy(&x, cam_prev_.data() + w * 4, 4);
            std::memcpy(&y, cam_cur_.data() + w * 4, 4);
            const float v = x + (y - x) * 0.5f;
            std::memcpy(out.data() + w * 4, &v, 4);
        }
        replay_vs_regs_ = out.data();
        if (cam_state_ == 2) ++sel_cam_;
        if (propsOn29_ && found && props29_.apply(j,out)) {
            if(props29_.falling && out.size()==144 && cam_state_==2){
                ResolveCamera real{},half{};
                if(decode_camera(rc.data[0],real) && same_xyz(rc.data[0]+64,real.eye,.01f) &&
                   decode_camera(out.data(),half))std::memcpy(out.data()+64,half.eye,12);
            }
            outcome = "camera + moving prop";
            return;
        }
        // Traffic's short translucent pass is below the Vehicles27 bank
        // cutoff. Require its actual c7 to equal a uniquely selected body.
        if(contact33_ && rc.shader[0]==0x567b712503205689ull && rc.shader[1]==0xc831e0eb3726e312ull && rc.bytes[0]==160){
            Center p;
            std::memcpy(p.data(),rc.data[0]+112,12);
            const Vehicles27::Anchor* one=nullptr;
            for(const auto& q:vehicles27_.anchors)if(!q.wheel && p==q.from){
                if(one){one=nullptr;break;}
                one=&q;
            }
            if(one){
                std::memcpy(out.data()+112,one->to.data(),12);
                ++extra33_;
                return;
            }
        }
        struct Share { // (every return below: this draw's object rows agree with the object's other passes)
            Renderer* r; const RegConstants& rc; std::vector<uint8_t>& out; uint32_t index; bool on = true;
            ~Share() {
                if (!on || !objects_on()) return;
                r->share_rows(rc.data[0], rc.bytes[0], out);
                if (!r->vehicles27_.output.empty()) r->vehicles27_.apply(index,rc.data[0],out);
                if (task22_on()) r->material_eye22(rc, out);
            }
        } share{this, rc, out, found ? j : ~0u};
        // The HUD text is already rendered at B. Keep its near car-attached
        // frame and leader at B too, including variants of the label material.
        if(jump33_ && !rc.depth && cam_state_==2 &&
           ((rc.bytes[0]==160 && (rc.shader[0]==0xead686d342ec04baull || rc.shader[0]==0x272b958fbc72ad80ull)) ||
            (rc.bytes[0]==400 && (rc.shader[0]==0xff0313ae979acac8ull || rc.shader[0]==0xc408c93299dc7dd7ull)))){
            float m[10][4];std::memcpy(m,rc.data[0],sizeof m);
            Center p{m[7][0],m[7][1],m[7][2]};
            float z=m[2][3];
            for(int k=0;k<3;++k)z+=m[2][k]*p[k];
            if(m[7][3]==1.f && z>.25f && z<17.f && vehicle_step_valid_ && dist2(p,vehicle_now_)<25.f){
                share.on=false;
                std::memcpy(out.data(),rc.data[0],out.size());
                ++hud33_;
                const float scale2=m[6][0]*m[6][0]+m[6][1]*m[6][1]+m[6][2]*m[6][2];
                if(rc.bytes[0]!=160 || z>=10.f ||
                   (rc.shader[0]==0xead686d342ec04baull && (!car_label_ ||
                    rc.shader[1]!=0x543ae8869197cadbull || std::abs(scale2-.0001f)>=.000005f)))++newHud33_;
                outcome="attached HUD";
                return;
            }
        }
        // Astra (2026-12-14): the floating car name + underline use another billboard pair, drawn without depth;
        // the same pair also draws distant signs, which keep the half camera (scale check below).
        const bool name_tag = car_label_ && rc.depth == 0 && rc.shader[0] == 0xead686d342ec04baull &&
                              rc.shader[1] == 0x543ae8869197cadbull;
        if (task22_on() && objects_on() && cam_state_ == 2 &&
            (rc.shader[0] == 0x272b958fbc72ad80ull || name_tag) && rc.bytes[0] == 160) {
            float basis[10][4];
            std::memcpy(basis, rc.data[0], sizeof(basis));
            float z = basis[2][3];
            for (int i = 0; i < 3; ++i) z += basis[2][i] * basis[7][i];
            float scale2 = 0;
            if (name_tag) for (int i = 0; i < 3; ++i) scale2 += basis[6][i] * basis[6][i];
            if (z > 0 && z < 10 && basis[7][3] == 1.f && (!name_tag || std::abs(scale2 - 0.0001f) < 0.000005f)) {
                share.on = false;
                std::memcpy(out.data(), rc.data[0], out.size());
                outcome = "near HUD label";
                return;
            }
        }
        if (cam_state_ == 2 && resolve_on() && fix_lighting(rc, out)) {
            share.on = false;
            ++sel_light_;
            outcome = "camera + lighting";
            return; // (no generic object blend over it)
        }
        if (cam_state_ == 2 && found) {
            if (auto it = wheel_out_.find(j); it != wheel_out_.end()) {
                if (rc.bytes[0] >= (it->second.slot + 1) * 16) {
                    if (task22_on()) share.on = false;
                    if (it->second.trusted) {
                        std::memcpy(out.data() + it->second.slot * 16, it->second.xyz.data(), 12);
                        ++sel_wheel_;
                        outcome = "camera + wheel";
                    } else {
                        ++sel_wheel_held_;
                        outcome = "camera, wheel held";
                    }
                    if (!vehicles27_.output.empty()) vehicles27_.apply(j,rc.data[0],out);
                    return; // (one center for every draw of the corner, this tick's spin)
                }
            }
        }
        const bool objects = objects_on();
        if (task22_on() && rc.bytes[0] < 384) return;
        if (!objects || !found || !blend_frame_ || match_[j] < 0 || rc.bytes[0] <= 64) return;
        const RecDraw& a = prev.draws[static_cast<uint32_t>(match_[j])];
        const RecDraw& b = cur.draws[j];
        const uint8_t *pa = nullptr, *pb = nullptr;
        uint32_t size = 0;
        for (uint32_t i = 0; i < b.slot_count && i < a.slot_count; ++i) {
            const RecSlot& sa = prev.slots[a.first_slot + i];
            const RecSlot& sb = cur.slots[b.first_slot + i];
            if (sb.index != 64 || sa.index != 64 || sa.size != sb.size) continue;
            pa = prev.data.data() + sa.offset;
            pb = cur.data.data() + sb.offset;
            size = sb.size;
        }
        if (!pa || size != rc.bytes[0] || std::memcmp(pb, rc.data[0], size) != 0) return;
        if (object_rows(pa, pb, size, out.data(), true)) outcome = "camera + object";
    }
    void replay_constants(abi::DrawConstants& dc, uint64_t key, bool blend, const RegConstants& rc) {
        if (replaying_ && position_only_ == 4) {
            const double applyStart = stats23_ ? thread_cpu_seconds() : 0;
            select_constants(key, rc);
            if (stats23_) report23_.apply += (thread_cpu_seconds() - applyStart) * 1000;
            return;
        }
        if (replaying_) {
            if (position_only_ && blend) ++position_draws_;
            blend_constants(dc, key, rc);
        } else if (budget23_ < 2) {
            const double t = stats23_ ? thread_cpu_seconds() : 0;
            record_constants(dc, key, blend, rc);
            if (stats23_) report23_.record += (thread_cpu_seconds() - t) * 1000;
        }
    }
    // How far apart two draws' constants are: the floats' total change relative to their size (over the first
    // 1 KB of each slot), plus 1 per changed word that is not a float. The same object a frame later: small.
    static constexpr float kPairDistanceMax = 0.35f;
    uint64_t rb_far_ = 0;
    static float constants_distance(const FrameRec& pf, const RecDraw& a, const FrameRec& cf, const RecDraw& b) {
        double change = 0, size = 1e-6;
        uint32_t odd = 0;
        for (uint32_t k = 0; k < b.slot_count; ++k) {
            const RecSlot& sa = pf.slots[a.first_slot + k];
            const RecSlot& sb = cf.slots[b.first_slot + k];
            if (sa.index != sb.index || sa.size != sb.size) return 1e30f;
            const uint8_t* pa = pf.data.data() + sa.offset;
            const uint8_t* pb = cf.data.data() + sb.offset;
            const uint32_t n = std::min<uint32_t>(sb.size, 1024);
            for (uint32_t w = 0; w + 4 <= n; w += 4) {
                uint32_t x, y;
                std::memcpy(&x, pa + w, 4);
                std::memcpy(&y, pb + w, 4);
                if (sb.swapped) {
                    x = __builtin_bswap32(x);
                    y = __builtin_bswap32(y);
                }
                if (x == y) {
                    if (replay::ordinary(y)) size += std::fabs(std::bit_cast<float>(y));
                    continue;
                }
                if (!replay::ordinary(x) || !replay::ordinary(y)) {
                    ++odd;
                    continue;
                }
                const float fx = std::bit_cast<float>(x), fy = std::bit_cast<float>(y);
                change += std::fabs(fy - fx);
                size += std::fabs(fy);
            }
        }
        return static_cast<float>(change / size) + static_cast<float>(odd);
    }
    // At the replay's start: the ring it blends into, and this frame's 3D draws paired with the previous frame's.
    // Capture after guest translation. Never put a Target*, Shader*, register
    // pointer, CP encoder or an unrelocated guest address in the sealed tape.
    struct Use24 {
        abi::Buffer b;
        unsigned slot;
    };
    struct Texture24 {
        id<MTLTexture> texture;
        id<MTLSamplerState> sampler;
        unsigned binding;
    };
    Sprites4 sprites4_;
    struct Draw24 {
        id<MTLRenderPipelineState> pipe;
        id<MTLDepthStencilState> depth;
        id<MTLBuffer> indices;
        NSUInteger offset;
        MTLPrimitiveType topology;
        EncoderState state;
        uint32_t instances, count, record;
        bool discard, shadowCaster = false, strip33=false;
        Solar34 solar34=Other34;
        unsigned spriteOffset4=~0u, spriteSize4=0;
        unsigned effect30 = 0;
        uint32_t depthAddr = 0;
        unsigned first, last, tex, endTex, off[2]{}, len[2]{};
        uint64_t shader[2]{};
        uint8_t tail[sizeof(abi::DrawConstants) - offsetof(abi::DrawConstants, base_vertex)];
    };
    struct Span24 {
        uint64_t lo, hi, at;
        unsigned region;
    };
    enum class Op24 { Pass, Draw, Rect, All, Depth, Stencil, StencilView, Mips, Scan };
    struct Copy24 {
        id<MTLTexture> from, to;
        NSUInteger w, h, sy, dy, slice, level, pitch;
    };
    struct Storage24 {
        std::vector<std::pair<Op24, unsigned>> ops;
        std::vector<MTLRenderPassDescriptor*> passes;
        std::vector<Copy24> copies;
        std::vector<Draw24> draws;
        std::vector<Use24> uses;
        std::vector<Texture24> textures;
        std::vector<uint8_t> regs;
        std::vector<std::shared_ptr<int>> leases;
        size_t reservedBytes() const {
            const auto bytes = [](const auto& v) { return v.capacity() * sizeof(v[0]); };
            return bytes(ops) + bytes(passes) + bytes(copies) + bytes(draws) +
                   bytes(uses) + bytes(textures) + bytes(regs) + bytes(leases);
        }
        void releaseContents() {
            ops.clear();
            passes.clear();
            copies.clear();
            draws.clear();
            uses.clear();
            textures.clear();
            regs.clear();
            leases.clear();
        }
    };
    // A free entry contains vector capacity only. No index leases or
    // retained Metal objects can survive into the next tick through it.
    struct Pool24 {
        std::mutex m;
        Storage24 idle[2];
        unsigned n = 0;
        bool take(Storage24& s) {
            std::lock_guard lock(m);
            if (!n) return false;
            s = std::move(idle[--n]);
            return true;
        }
        void put(Storage24& s) {
            if (s.reservedBytes() > (8u << 20)) return;
            s.releaseContents();
            std::lock_guard lock(m);
            if (n < 2) idle[n++] = std::move(s);
        }
    };
    // Disjoint from 30a's real-frame buffer. A probe belongs to one G
    // command buffer. Only the worker fills rows, before commit.
    struct Probe30 {
        id<MTLCounterSampleBuffer> buffer = nil;
        uint64_t frame = 0;
        std::vector<TimedPass> rows;
        void render(MTLRenderPassDescriptor* rp, uint32_t tag) {
            if (rows.size() >= 1024) return;
            char label[80];
            std::snprintf(label, sizeof label, "%ux%u target:%08X", unsigned(rp.renderTargetWidth),
                          unsigned(rp.renderTargetHeight), tag);
            auto& row = rows.emplace_back();
            row.label = label;
            row.sample = unsigned(rows.size()-1)*4;
            auto* a = rp.sampleBufferAttachments[0];
            a.sampleBuffer = buffer;
            a.startOfVertexSampleIndex = row.sample;
            a.endOfVertexSampleIndex = row.sample+1;
            a.startOfFragmentSampleIndex = row.sample+2;
            a.endOfFragmentSampleIndex = row.sample+3;
        }
        id<MTLBlitCommandEncoder> blit(id<MTLCommandBuffer> cb, const char* first) {
            if (rows.size() >= 1024) return [cb blitCommandEncoder];
            auto& row = rows.emplace_back();
            row.label = std::string("BLIT first:") + first;
            row.blit = true;
            row.sample = unsigned(rows.size()-1)*4;
            auto* bd = [MTLBlitPassDescriptor blitPassDescriptor];
            auto* a = bd.sampleBufferAttachments[0];
            a.sampleBuffer = buffer;
            a.startOfEncoderSampleIndex = row.sample;
            a.endOfEncoderSampleIndex = row.sample+1;
            return [cb blitCommandEncoderWithDescriptor:bd];
        }
        void report() const {
            if (rows.empty()) return;
            NSData* raw = [buffer resolveCounterRange:NSMakeRange(0, rows.size()*4)];
            if (!raw || raw.length < rows.size()*4*sizeof(MTLCounterResultTimestamp)) {
                std::fprintf(stderr, "nfs: t30 Gtimes resolve failed\n");
                return;
            }
            const auto* ts = static_cast<const MTLCounterResultTimestamp*>(raw.bytes);
            auto ms = [&](unsigned i) {
                auto a = ts[i].timestamp, b = ts[i+1].timestamp;
                return a && b > a && a != MTLCounterErrorValue && b != MTLCounterErrorValue ?
                    double(b-a)*1e-6 : -1.;
            };
            for (const auto& row : rows)
                std::fprintf(stderr, "Gpasstime %llu %u %.5f ms vertex %.5f draws %llu %s\n",
                    (unsigned long long)frame, row.sample/4, ms(row.sample+(row.blit ? 0 : 2)),
                    row.blit ? -1. : ms(row.sample), (unsigned long long)row.draws, row.label.c_str());
        }
    };
    std::shared_ptr<Probe30> probe30() {
        id<MTLCounterSet> set = nil;
        for (id<MTLCounterSet> c in device_.counterSets)
            if ([c.name isEqualToString:MTLCommonCounterSetTimestamp]) set = c;
        if (set && [device_ supportsCounterSampling:MTLCounterSamplingPointAtStageBoundary]) {
            auto* cd = [MTLCounterSampleBufferDescriptor new];
            cd.counterSet = set;
            cd.storageMode = MTLStorageModeShared;
            cd.sampleCount = 4096;
            NSError* err = nil;
            auto probe = std::make_shared<Probe30>();
            probe->buffer = [device_ newCounterSampleBufferWithDescriptor:cd error:&err];
            probe->frame = total_frames_;
            if (probe->buffer) return probe;
        }
        std::fprintf(stderr, "nfs: t30 Gtimes unavailable\n");
        return {};
    }
    static void timeOutput30(id<MTLCommandBuffer> cb, const char* stage) {
        [cb addCompletedHandler:^(id<MTLCommandBuffer> done) {
            double dt = done.GPUEndTime - done.GPUStartTime;
            if (done.status == MTLCommandBufferStatusCompleted && dt > 0 && dt < 1)
                std::fprintf(stderr, "nfs: t30 output %s %.5f ms\n", stage, 1000*dt);
        }];
    }
    struct Tape24 : Storage24 {
        // The last shared owner may be a GPU completion block, the worker,
        // or the CP dropping a skipped tape. Do not capture Renderer here.
        std::shared_ptr<Pool24> pool;
        ~Tape24() { if (pool) pool->put(*this); }
        id<MTLBuffer> heap = nil, scratch = nil;
        id<MTLTexture> scan = nil;
        id<MTLComputePipelineState> aa = nil;
        id<MTLSamplerState> aaSampler = nil;
        id<MTLComputePipelineState> stencilView = nil;
        std::shared_ptr<std::atomic<uint64_t>> gStencilViews;
        unsigned scans = 0;
        bool cacheState = true;
        bool failed = false;
        uint8_t failReason = 0; // 1=timing, 2=omit26, 3=idxChunk, 4=capLimit
        void fail(uint8_t reason) {
            if (!failed) failReason = reason;
            failed = true;
        }
        NSUInteger staging = 0;
        Counts30 changes30;
        std::shared_ptr<Probe30> probe30;
        std::vector<uint32_t> tags30;
        id<MTLBuffer> sprites4 = nil;
        // Only for the six immutable base faces retained from this real tick.
        // Keep the first blit into each cube and all non-base levels. The
        // destination is a sampled cube, never a render attachment. Mip
        // generation only changes higher levels. Reset on unrelated writes.
        std::array<unsigned, 6> baseCopy{};
        bool repeatedFace(id<MTLTexture> src, id<MTLTexture> dst, unsigned face,
                          NSUInteger w, NSUInteger h) {
            if (face >= baseCopy.size()) return false;
            auto& marker = baseCopy[face];
            if (marker) {
                const auto& c = copies[marker-1];
                if (c.from == src && c.to == dst && c.w == w && c.h == h) return true;
            }
            marker = unsigned(copies.size()) + 1; // the caller always appends the miss
            return false;
        }
        // An immediate full depth clear kills the previous depth store.
        // Change only the private descriptor. Keep stencil and color intact.
        size_t copiesAtPass = 0;
        bool discardDepthBefore(MTLRenderPassDescriptor* rp) {
            if (passes.empty() || copies.size() != copiesAtPass) return false;
            auto next = rp.depthAttachment;
            auto tex = next.texture;
            if (!tex || next.loadAction != MTLLoadActionClear || next.level || next.slice ||
                rp.renderTargetWidth != tex.width || rp.renderTargetHeight != tex.height) return false;
            auto prior = passes.back().depthAttachment;
            if (prior.texture != tex || prior.level || prior.slice || prior.storeAction != MTLStoreActionStore)
                return false;
            prior.storeAction = MTLStoreActionDontCare;
            return true;
        }
        void pass(MTLRenderPassDescriptor* rp, uint32_t tag) {
            if (probe30) tags30.push_back(tag);
            copiesAtPass = copies.size();
            ops.emplace_back(Op24::Pass, unsigned(passes.size()));
            // Descriptor created for this pass only. Copy also freezes its attachments.
            passes.push_back([rp copy]);
        }
        void copy(Op24 op, id<MTLTexture> src, id<MTLTexture> dst, NSUInteger w = 0, NSUInteger h = 0,
                  NSUInteger sy = 0, NSUInteger dy = 0, NSUInteger slice = 0, NSUInteger level = 0,
                  NSUInteger pitch = 0) {
            ops.emplace_back(op, unsigned(copies.size()));
            copies.push_back({src, dst, w, h, sy, dy, slice, level, pitch});
            staging = std::max(staging, pitch * h);
            if (op == Op24::Scan) ++scans;
        }
    };
    std::shared_ptr<Pool24> pool24_ = async24_ && option23("NFS_REPLAY60_RECYCLE") == 1
        ? std::make_shared<Pool24>() : nullptr;
    uint64_t poolHits24_ = 0, poolRequests24_ = 0;
    struct Wait24 {
        std::atomic<uint64_t> total{0}, samples{0}, peak{0}, missing{0};
        void add(double t) {
            const auto ns = uint64_t(std::max(0.0, t) * 1e9);
            total.fetch_add(ns, std::memory_order_relaxed);
            samples.fetch_add(1, std::memory_order_relaxed);
            auto old = peak.load(std::memory_order_relaxed);
            while (old < ns && !peak.compare_exchange_weak(old, ns, std::memory_order_relaxed)) {}
        }
        void report(const char* what) {
            const auto n = samples.exchange(0);
            std::fprintf(stderr, "nfs: present wait %s n=%llu avg-ms=%.3f max-ms=%.3f missing=%llu\n",
                         what, (unsigned long long)n, total.exchange(0)*1e-6/std::max<uint64_t>(1,n),
                         peak.exchange(0)*1e-6, (unsigned long long)missing.exchange(0));
        }
    } encodeWait24_, drawableWait24_;
    std::shared_ptr<Tape24> tape24_;
    std::vector<Span24> spans24_; // CP only, contains guest offsets
    NSUInteger bytes24_ = 0;
    bool send24_ = false;
    void reset24() {
        send24_ = false;
        tape24_.reset();
        if (!async24_ || budget23_ == 2) return;
        tape24_ = std::make_shared<Tape24>();
        ++epoch30_;
        if (pool24_) {
            ++poolRequests24_;
            tape24_->pool = pool24_;
            poolHits24_ += pool24_->take(*tape24_);
        }
        tape24_->cacheState = cacheState_;
        if (times30_ && total_frames_ % 180 == 97) tape24_->probe30 = probe30();
        auto& p = *tape24_;
        p.draws.reserve(5500);
        p.uses.reserve(12000);
        p.textures.reserve(24000);
        p.regs.reserve(2u << 20);
        p.ops.reserve(6200);
    }
    static abi::Buffer& at24(abi::DrawConstants& dc, unsigned slot) {
        return slot < 64 ? *dc_slot(dc, slot) : dc.vb[slot - 64];
    }
    // Merge only within one contiguous committed Metal mapping. Preserve the
    // two low address bits used by the translated shaders for unaligned loads.
    // Keep the B retirement boundary, private heap, and stream-out event.
    // Replace hundreds of small range blits with one gather. No cross-tick
    // payload cache or guest pointers survive into the worker.
    const bool gather30_ = async24_ && option23("NFS_GPU_SNAPSHOT") == 1;
    id<MTLComputePipelineState> gatherPipe30_ = nil;
    uint64_t gathers30_ = 0, fallbacks30_ = 0, ranges30_ = 0, bytes30_ = 0;
    void initGather30() {
        static const char* source = R"msl(
#include <metal_stdlib>
using namespace metal;
kernel void gather30(device const uint* g0 [[buffer(0)]], device const uint* g1 [[buffer(1)]],
                     device uint* dst [[buffer(2)]], device const uint4* jobs [[buffer(3)]],
                     uint lane [[thread_index_in_threadgroup]], uint3 group [[threadgroup_position_in_grid]]) {
    uint4 r = jobs[group.x];
    for (uint k = lane; k < r.z; k += 128u)
        dst[r.y + k] = r.w ? g1[r.x + k] : g0[r.x + k];
}
)msl";
        NSError* err = nil;
        auto lib = [device_ newLibraryWithSource:[NSString stringWithUTF8String:source] options:nil error:&err];
        auto fn = [lib newFunctionWithName:@"gather30"];
        if (fn) gatherPipe30_ = [device_ newComputePipelineStateWithFunction:fn error:&err];
        if (!gatherPipe30_ || gatherPipe30_.maxTotalThreadsPerThreadgroup < 128) gatherPipe30_ = nil;
        std::fprintf(stderr, "nfs: t30 snapshot gather %s\n", gatherPipe30_ ? "ready" : "unavailable, using blits");
    }
    struct Tile30 { uint32_t src, dst, count, region; };
    static_assert(sizeof(Tile30) == 16);
    std::vector<Tile30> tiles30_;
    bool gather30(id<MTLBuffer> heap) {
        if (!gatherPipe30_ || guest_.empty() || guest_.size() > 2) return false;
        tiles30_.clear();
        for (const auto& s : spans24_) {
            const auto& g = guest_[s.region];
            uint64_t at = s.lo - g.buffer.gpuAddress;
            const uint64_t size = s.hi - s.lo;
            if (((at | size | s.at) & 3) || at > g.size || size > g.size - at || s.at + size > heap.length)
                return false;
            for (uint64_t k = 0; k < size; k += 4096) {
                tiles30_.push_back({uint32_t((at+k)/4), uint32_t((s.at+k)/4),
                                    uint32_t(std::min<uint64_t>(size-k,4096)/4), s.region});
            }
        }
        if (tiles30_.empty()) return false;
        auto jobs = [device_ newBufferWithBytes:tiles30_.data() length:tiles30_.size()*sizeof(Tile30)
                                        options:MTLResourceStorageModeShared];
        if (!jobs) return false;
        auto e = [cmd() computeCommandEncoder];
        if (!e) return false;
        [e setComputePipelineState:gatherPipe30_];
        [e setBuffer:guest_.front().buffer offset:0 atIndex:0];
        [e setBuffer:guest_.back().buffer offset:0 atIndex:1];
        [e setBuffer:heap offset:0 atIndex:2];
        [e setBuffer:jobs offset:0 atIndex:3];
        [e dispatchThreadgroups:MTLSizeMake(tiles30_.size(),1,1) threadsPerThreadgroup:MTLSizeMake(128,1,1)];
        [e endEncoding];
        ++gathers30_;
        ranges30_ += spans24_.size();
        bytes30_ += bytes24_;
        return true;
    }
    bool layout24(Tape24& p) {
        spans24_.clear();
        for (auto& u : p.uses) {
            const uint64_t a = uint64_t{u.b.address_hi} << 32 | u.b.address_lo;
            const auto hi = (a + u.b.size + 3) & ~uint64_t{3};
            unsigned g = 0;
            for (; g < guest_.size(); ++g) {
                const uint64_t base = guest_[g].buffer.gpuAddress;
                if (a >= base && hi <= base + guest_[g].size) break;
            }
            if (g == guest_.size() || hi <= a) return false;
            spans24_.push_back({a & ~uint64_t{3}, hi, 0, g});
        }
        std::sort(spans24_.begin(), spans24_.end(), [](auto a, auto b) { return a.lo < b.lo; });
        size_t n = 0;
        for (auto s : spans24_) {
            if (n && s.region == spans24_[n-1].region && s.lo <= spans24_[n-1].hi + (gatherPipe30_ ? 0 : 256))
                spans24_[n-1].hi = std::max(spans24_[n-1].hi, s.hi);
            else spans24_[n++] = s;
        }
        spans24_.resize(n);
        bytes24_ = 0;
        for (auto& s : spans24_) {
            s.at = bytes24_;
            bytes24_ += s.hi - s.lo;
            if (bytes24_ > (32u << 20)) return false;
        }
        for (auto& u : p.uses) {
            const uint64_t a = uint64_t{u.b.address_hi} << 32 | u.b.address_lo;
            auto it = std::upper_bound(spans24_.begin(), spans24_.end(), a,
                [](uint64_t key, const Span24& s) { return key < s.lo; });
            if (it == spans24_.begin() || a + u.b.size > (--it)->hi) return false;
            u.b.address_lo = uint32_t(it->at + (a - it->lo));
            u.b.address_hi = 0;
        }
        return true;
    }
    unsigned propFrames33_=0,resolveHits33_=0,resolveMoves33_=0,propDepth33_=0,propExtra33_=0;
    // PS c21 is measured from reconstructed world position by the deferred
    // resolve. It follows body position + local up. c2..5 are atlas space.
    void contactPoint33(const RegConstants& rc,uint8_t* ps){
        if(!contact33_ || rc.shader[0]!=0x0edf9f9078b9692bull || rc.shader[1]!=0xe41088823c3e3e7dull ||
           rc.bytes[1]!=352 || rc.bytes[0]!=128 || std::memcmp(rc.data[0],cam_cur_.data(),64))return;
        Center point;
        std::memcpy(point.data(),ps+21*16,12);
        const Vehicles27::Anchor* hit=nullptr;
        for(const auto& q:vehicles27_.anchors){
            if(q.wheel || !(dist2(Vehicles27::sub(point,q.from),q.axes[1])<.0001f))continue;
            if(hit)return;
            hit=&q;
        }
        if(!hit)return;
        ++resolveHits33_;
        if(dist2(hit->from,hit->to)>.000001f){
            for(int k=0;k<3;++k)point[k]+=hit->to[k]-hit->from[k];
            std::memcpy(ps+21*16,point.data(),12);
            ++resolveMoves33_;
        }
    }
    void propPass33(const RegConstants& rc,uint8_t* dst){
        if(!props29_.falling || props29_.links33.empty() || !blend_frame_ ||
           props29_.last!=recs_[rec_cur_].frame)return;
        const bool depth=rc.depth==0xf4520000 && rc.bytes[0]==128 &&
            (rc.shader[0]==0xbbe901548260988bull || rc.shader[0]==0xf10a3fc4ab00da2dull ||
             rc.shader[0]==0x255a81f9d7f60ad3ull);
        const bool material=rc.depth==0xf58e0000 && rc.bytes[0]==176 &&
            rc.shader[0]==0x2926821f598343b8ull;
        if(!depth && !material)return;
        auto* rows=dst+rc.bytes[0]-64;
        Props29::Pose pose;
        for(int k=0;k<4;++k)std::memcpy(pose[k].data(),rows+16*k,12);
        for(const auto& link:props29_.links33)if(link.second==pose){
            auto mid=Props29::rigidHalf(link.first,link.second);
            for(int k=0;k<4;++k)std::memcpy(rows+16*k,mid[k].data(),12);
            if(depth)++propDepth33_;else ++propExtra33_;
            return;
        }
    }
    bool select24(Tape24& p) {
        auto& cur = recs_[rec_cur_];
        for (auto& d : p.draws) {
            if (d.record >= cur.draws.size()) return false;
            RegConstants rc;
            for (int i = 0; i < 2; ++i) {
                if (d.len[i]) rc.data[i] = p.regs.data() + d.off[i];
                rc.bytes[i] = d.len[i];
                rc.shader[i] = d.shader[i];
            }
            rc.depth = d.depthAddr;
            rc.solar34 = d.solar34;
            // A scissor/cull return may have recorded a bank without drawing.
            replay_draw_ = d.record;
            replay_vs_regs_ = replay_ps_regs_ = nullptr;
            select_constants(cur.draws[d.record].key, rc);
            if(strips33_ && replay_vs_regs_ && d.depthAddr==0xf58e0000 && d.len[0]==112 &&
               (depthStrip33(d.shader[0],d.shader[1]) || colorStrip33(d.shader[0],d.shader[1])))
                d.strip33=true;
            if (((player_shadow_ && cam_state_==2) || (caster32_ && cam_state_)) && !replay_vs_regs_ && d.shadowCaster && d.len[0] &&
                player_shadow(d.shader[0], reinterpret_cast<const uint32_t*>(p.regs.data() + d.off[0]), d.len[0],
                              d.depthAddr==0xf4720000))
                replay_vs_regs_ = player_shadow_regs_.data();
            const bool propMaterial=props29_.falling && d.len[0]==176 &&
                d.shader[0]==0x2926821f598343b8ull && !std::memcmp(rc.data[0]+32,cam_cur_.data(),64);
            if (replay_vs_regs_ && d.len[0]) std::memcpy(p.regs.data()+d.off[0], replay_vs_regs_, d.len[0]);
            if (replay_ps_regs_ && d.len[1]) std::memcpy(p.regs.data()+d.off[1], replay_ps_regs_, d.len[1]);
            if(props29_.falling && cam_state_ && (d.len[0]==128 || propMaterial))
                propPass33(rc,p.regs.data()+d.off[0]);
        }
        replay_vs_regs_ = replay_ps_regs_ = nullptr;
        return true;
    }
    // No Renderer instance on the encoder thread. Commands here are fully
    // resolved and resources stay retained through the completion handler.
    struct Result24 {
        std::atomic<bool> scaled{false};
        std::atomic<int> encoded{0}; // 0 queued, 1 committed, -1 unusable
    };
    struct Totals24 {
        std::atomic<uint64_t> scaled{0}, rejected{0};
        uint64_t timed = 0; // protected with union_->m
        double seconds = 0;
        std::atomic<uint64_t> cpu{0}, wall{0}, gpu{0}, completed{0}, errors{0};
        std::atomic<bool> busy{false}, disabled{false};
    };
    struct Report24 {
        uint64_t realFX = 0, realSlots = 0, requestedFX = 0, directReal = 0;
        uint64_t sent = 0, invalid = 0, pressure = 0, late = 0, bytes = 0, spans = 0;
        // Per-site invalid breakdown for the 6 ++report24_.invalid sites in prepare24().
        uint64_t invState = 0, invNullPass = 0, invNullCopy = 0, invOutOfPass = 0, invLayout = 0, invSelect = 0;
        uint64_t invNoTape = 0, invStream = 0, invFailed = 0, invScans = 0, invEmpty = 0, invNoScan = 0, invOverflow = 0;
        uint64_t invFailTiming = 0, invFailOmit = 0, invFailChunk = 0, invFailCap = 0;
        double capture = 0, layout = 0, copy = 0;
    } report24_;
    std::shared_ptr<Totals24> totals24_ = async24_ ? std::make_shared<Totals24>() : nullptr;
    // Pointers refer to the sealed tape. No extra ARC ownership or cross-pass state.
    struct Bindings {
        const EncoderState* state = nullptr;
        const Texture24* tex[64]{};
        static unsigned changes(const EncoderState* old, const EncoderState& s) {
            if (!old) return 0x1ff;
            unsigned mask = 0;
            if (std::memcmp(&s.viewport, &old->viewport, sizeof s.viewport)) mask |= 1;
            if (std::memcmp(&s.scissor, &old->scissor, sizeof s.scissor)) mask |= 2;
            if (s.cull != old->cull) mask |= 4;
            if (s.winding != old->winding) mask |= 8;
            if (s.fill != old->fill) mask |= 16;
            if (s.clip != old->clip) mask |= 32;
            if (std::memcmp(s.bias, old->bias, sizeof s.bias)) mask |= 64;
            if (std::memcmp(s.blend, old->blend, sizeof s.blend)) mask |= 128;
            if (s.stencil_ref != old->stencil_ref) mask |= 256;
            return mask;
        }
        unsigned update(const Texture24& t, bool cache) {
            auto& last = tex[t.binding];
            const unsigned mask = !cache || !last ? 3u :
                unsigned(t.texture != last->texture) | (unsigned(t.sampler != last->sampler) << 1);
            last = &t;
            return mask;
        }
    };
    static bool emit24(const Tape24& p, id<MTLCommandBuffer> cb) {
        id<MTLRenderCommandEncoder> e = nil;
        id<MTLBlitCommandEncoder> blit = nil;
        id<MTLRenderPipelineState> lastPipe = nil;
        id<MTLDepthStencilState> lastDepth = nil;
        Bindings bound;
        const uint64_t base = p.heap.gpuAddress;
        for (const auto& [op, i] : p.ops) {
            if (op != Op24::Draw && e) {
                [e endEncoding];
                e = nil;
            }
            if ((op == Op24::Pass || op == Op24::Scan || op == Op24::StencilView) && blit) {
                [blit endEncoding];
                blit = nil;
            }
            if (op == Op24::Pass) {
                auto* rp = p.passes[i];
                if (p.probe30) {
                    rp = [rp copy];
                    p.probe30->render(rp, p.tags30[i]);
                }
                e = [cb renderCommandEncoderWithDescriptor:rp];
                if (!e) return false;
                lastPipe = nil;
                lastDepth = nil;
                bound = {};
                if (p.sprites4) [e useResource:p.sprites4 usage:MTLResourceUsageRead stages:MTLRenderStageVertex];
                if (p.heap) [e useResource:p.heap usage:MTLResourceUsageRead
                                      stages:MTLRenderStageVertex | MTLRenderStageFragment];
                continue;
            }
            if (op == Op24::Draw) {
                if (!e) return false;
                if (p.probe30 && !p.probe30->rows.empty()) ++p.probe30->rows.back().draws;
                const auto& d = p.draws[i];
                if (lastPipe != d.pipe) {
                    [e setRenderPipelineState:d.pipe];
                    lastPipe = d.pipe;
                }
                if (lastDepth != d.depth) {
                    [e setDepthStencilState:d.depth];
                    lastDepth = d.depth;
                }
                abi::DrawConstants dc{};
                std::memcpy(&dc.base_vertex, d.tail, sizeof d.tail);
                for (unsigned j = d.first; j < d.last; ++j) {
                    auto b = p.uses[j].b;
                    const uint64_t a = base + b.address_lo;
                    b.address_lo = uint32_t(a);
                    b.address_hi = uint32_t(a >> 32);
                    at24(dc,p.uses[j].slot) = b;
                }
                if (d.spriteOffset4!=~0u && p.sprites4) {
                    const uint64_t addr4=p.sprites4.gpuAddress+d.spriteOffset4;
                    dc.vb[0].address_lo=uint32_t(addr4);
                    dc.vb[0].address_hi=uint32_t(addr4>>32);
                    dc.vb[0].size=d.spriteSize4;
                    dc.base_vertex=0;
                }
                [e setVertexBytes:&dc length:sizeof dc atIndex:0];
                if (!d.discard) [e setFragmentBytes:&dc length:sizeof dc atIndex:0];
                if (d.len[0]) [e setVertexBytes:p.regs.data()+d.off[0] length:d.len[0] atIndex:1];
                if (d.len[1]) [e setFragmentBytes:p.regs.data()+d.off[1] length:d.len[1] atIndex:1];
                for (unsigned j = d.tex; j < d.endTex; ++j) {
                    const auto& t = p.textures[j];
                    const unsigned bind = bound.update(t, p.cacheState);
                    if (t.binding < 32) {
                        if (bind & 1) [e setVertexTexture:t.texture atIndex:t.binding];
                        if (bind & 2) [e setVertexSamplerState:t.sampler atIndex:t.binding];
                    } else {
                        if (bind & 1) [e setFragmentTexture:t.texture atIndex:t.binding-32];
                        if (bind & 2) [e setFragmentSamplerState:t.sampler atIndex:t.binding-32];
                    }
                }
                const auto& s = d.state;
                const unsigned changed = Bindings::changes(bound.state, s);
                if (p.cacheState) bound.state = &s;
                if (changed & 1) [e setViewport:s.viewport];
                if (changed & 2) [e setScissorRect:s.scissor];
                if (changed & 4) [e setCullMode:static_cast<MTLCullMode>(s.cull)];
                if (changed & 8) [e setFrontFacingWinding:static_cast<MTLWinding>(s.winding)];
                if (changed & 16) [e setTriangleFillMode:static_cast<MTLTriangleFillMode>(s.fill)];
                if (changed & 32) [e setDepthClipMode:static_cast<MTLDepthClipMode>(s.clip)];
                if (changed & 64) [e setDepthBias:s.bias[0] slopeScale:s.bias[1] clamp:s.bias[2]];
                if (changed & 128) [e setBlendColorRed:s.blend[0] green:s.blend[1] blue:s.blend[2] alpha:s.blend[3]];
                if ((changed & 256) && s.stencil_ref >= 0)
                    [e setStencilFrontReferenceValue:uint32_t(s.stencil_ref >> 8)
                                  backReferenceValue:uint32_t(s.stencil_ref & 255)];
                if (d.indices) {
                    [e drawIndexedPrimitives:d.topology indexCount:d.count indexType:MTLIndexTypeUInt32
                                 indexBuffer:d.indices indexBufferOffset:d.offset instanceCount:d.instances];
                } else {
                    [e drawPrimitives:d.topology vertexStart:0 vertexCount:d.count instanceCount:d.instances];
                }
                continue;
            }
            const auto& c = p.copies[i];
            if (op == Op24::StencilView) {
                if (!p.stencilView || !c.from || !c.to) return false;
                id<MTLComputeCommandEncoder> ce = [cb computeCommandEncoder];
                if (!ce) return false;
                [ce setComputePipelineState:p.stencilView];
                [ce setTexture:c.from atIndex:0];
                [ce setTexture:c.to atIndex:1];
                [ce dispatchThreads:MTLSizeMake(c.w, c.h, 1) threadsPerThreadgroup:MTLSizeMake(16, 16, 1)];
                [ce endEncoding];
                if (p.gStencilViews) p.gStencilViews->fetch_add(1, std::memory_order_relaxed);
                continue;
            }
            if (op == Op24::Scan && p.aa) {
                id<MTLComputeCommandEncoder> aa = [cb computeCommandEncoder];
                if (!aa) return false;
                [aa setComputePipelineState:p.aa];
                [aa setTexture:c.from atIndex:0];
                [aa setTexture:p.scan atIndex:1];
                [aa setSamplerState:p.aaSampler atIndex:0];
                uint32_t sz[4] = {uint32_t(c.w),uint32_t(c.h),uint32_t(c.from.width),uint32_t(c.from.height)};
                [aa setBytes:sz length:sizeof sz atIndex:0];
                [aa dispatchThreads:MTLSizeMake(c.w,c.h,1) threadsPerThreadgroup:MTLSizeMake(16,16,1)];
                [aa endEncoding];
                continue;
            }
            if (!blit) {
                const char* first = op == Op24::Depth ? "depth" : op == Op24::Stencil ? "stencil" :
                    op == Op24::Scan ? "scan" : op == Op24::Mips ? "mips" : op == Op24::All ? "all" :
                    c.to.textureType == MTLTextureTypeCube ? "cube" : "rect";
                blit = p.probe30 ? p.probe30->blit(cb, first) : [cb blitCommandEncoder];
            }
            if (!blit) return false;
            if (op == Op24::All) {
                [blit copyFromTexture:c.from toTexture:c.to];
            } else if (op == Op24::Mips) {
                [blit generateMipmapsForTexture:c.from];
            } else if (op == Op24::Depth || op == Op24::Stencil) {
                const MTLBlitOption opt = op == Op24::Depth ? MTLBlitOptionDepthFromDepthStencil :
                                                              MTLBlitOptionStencilFromDepthStencil;
                [blit copyFromTexture:c.from sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,0,0)
                           sourceSize:MTLSizeMake(c.w,c.h,1) toBuffer:p.scratch destinationOffset:0
               destinationBytesPerRow:c.pitch destinationBytesPerImage:c.pitch*c.h options:opt];
                [blit copyFromBuffer:p.scratch sourceOffset:0 sourceBytesPerRow:c.pitch
                 sourceBytesPerImage:c.pitch*c.h sourceSize:MTLSizeMake(c.w,c.h,1)
                           toTexture:c.to destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(0,c.dy,0)];
            } else {
                id<MTLTexture> dst = op == Op24::Scan ? p.scan : c.to;
                [blit copyFromTexture:c.from sourceSlice:0 sourceLevel:0 sourceOrigin:MTLOriginMake(0,c.sy,0)
                           sourceSize:MTLSizeMake(c.w,c.h,1) toTexture:dst destinationSlice:c.slice
                     destinationLevel:c.level destinationOrigin:MTLOriginMake(0,c.dy,0)];
            }
        }
        if (e) [e endEncoding];
        if (blit) [blit endEncoding];
        if (auto sample = p.probe30) {
            [cb addCompletedHandler:^(id<MTLCommandBuffer> done) {
                @autoreleasepool {
                    if (done.status == MTLCommandBufferStatusCompleted) sample->report();
                }
            }];
        }
        return true;
    }

    struct Job24 {
        std::shared_ptr<const Tape24> tape;
        std::shared_ptr<Result24> result;
        std::shared_ptr<Totals24> totals;
        id<MTLCommandBuffer> cb = nil, probe = nil;
        id<MTLTexture> input = nil, output = nil; // strong references, never borrow the slot
    };
    struct Worker24 {
        std::mutex mutex;
        std::condition_variable cv;
        std::thread thread;
        Job24 next;
        bool stopping = false;
        void run() {
            CpuScope cpuScope("nfs replay");
            cafe_set_thread_qos("nfs replay", CafeThreadQos::kUserInteractive);
#if __has_include(<MetalFX/MetalFX.h>)
            Spatial28 spatial;
#endif
            for (;;) {
                @autoreleasepool {
                    Job24 j;
                    {
                        std::unique_lock lock(mutex);
                        cv.wait(lock, [&]{ return stopping || next.tape; });
                        if (!next.tape) {
#if __has_include(<MetalFX/MetalFX.h>)
                            spatial = {}; // release worker resources inside the pool
#endif
                            return;
                        }
                        j = std::move(next);
                    }
                    const double wall = now_seconds(), cpu = thread_cpu_seconds();
                    const bool ok = emit24(*j.tape, j.cb);
                    bool ready = ok;
                    if (ok && j.output) {
#if __has_include(<MetalFX/MetalFX.h>)
                        const bool rebuilt = spatial.prepare(j.input.device, j.input, uint32_t(j.output.width), uint32_t(j.output.height));
                        ready = spatial.encode(j.probe ? j.probe : j.cb, j.input, j.output);
                        if (rebuilt) std::fprintf(stderr,
                            "nfs: t28 worker %s %ux%u -> %ux%u format %u slot-bytes %llu stage-bytes %llu\n",
                            ready ? "active" : "rejected", unsigned(j.input.width), unsigned(j.input.height),
                            unsigned(j.output.width), unsigned(j.output.height), unsigned(j.output.pixelFormat),
                            (unsigned long long)j.output.allocatedSize, (unsigned long long)spatial.stage.allocatedSize);
#else
                        ready = false;
#endif
                        j.result->scaled.store(ready);
                        if (!ready) ++j.totals->rejected;
                    }
                    // An enqueued command buffer must always be committed,
                    // even when the image has been superseded or rejected.
                    nfs_gpu_commit(j.cb);
                    if (j.probe) nfs_gpu_commit(j.probe);
                    j.totals->cpu += uint64_t((thread_cpu_seconds()-cpu)*1e9);
                    j.totals->wall += uint64_t((now_seconds()-wall)*1e9);
                    if (!ok) {
                        ++j.totals->errors;
                        j.totals->disabled.store(true);
                    }
                    j.result->encoded.store(ready ? 1 : -1);
                    j.result->encoded.notify_all();
                }
            }
        }
        void start() {
            if (!thread.joinable()) thread = std::thread([this]{ run(); });
        }
        void submit(Job24 j) {
            {
                std::lock_guard lock(mutex);
                next = std::move(j);
            }
            cv.notify_one();
        }
        void stop() {
            if (!thread.joinable()) return;
            {
                std::lock_guard lock(mutex);
                stopping = true;
            }
            cv.notify_one();
            thread.join();
        }
        ~Worker24() { stop(); }
    } worker24_;
    void start_blend_replay() {
        replay_draw_ = 0;
        blended_.clear();
        blend_used_ = 0;
        const bool needRing = !(async24_ || fast23_ || (budget23_ && position_only_ == 4));
        if (needRing && blend_ring_[0] == nil) {
            for (auto& ring : blend_ring_) {
                ring = [device_ newBufferWithLength:kBlendRingBytes
                                            options:MTLResourceStorageModeShared | MTLResourceHazardTrackingModeUntracked];
            }
        }
        if (needRing) wait_for(blend_ring_value_[blend_ring_k_]); // (the GPU done with what it held three frames ago)
        const FrameRec& cur = recs_[rec_cur_];
        const FrameRec& prev = recs_[rec_cur_ ^ 1];
        match_.assign(cur.draws.size(), -1);
        blend_frame_ = false;
        vehicles27_.output.clear();
        vehicles27_.anchors.clear();
        if(lights33_ && ++lightFrames33_%300==0){
            std::fprintf(stderr,"nfs: t33 lights/300 vehicle=%u layer=%u volume=%u fixed=%u falling=%u standalone=%u\n",
                lightCars33_,lightLayers33_,lightVolume33_,lightStatic33_,lightProps33_,orphan33_);
            lightCars33_=lightLayers33_=lightVolume33_=lightStatic33_=lightProps33_=orphan33_=0;
        }
        if((wires33_ || sun33_ || jump33_) && ++views33_%300==0){
            if(wires33_)std::fprintf(stderr,"nfs: t33 cables/300 2926=%u 2d45=%u 8481=%u\n",wire33_[0],wire33_[1],wire33_[2]);
            if(sun33_)std::fprintf(stderr,"nfs: t33 flare/300 sky=%u disk=%u ray=%u\n",sky33_,sunDisk33_,rays33_);
            if(jump33_)std::fprintf(stderr,"nfs: t33 jump/300 attached=%u additional=%u\n",hud33_,newHud33_);
            wire33_[0]=wire33_[1]=wire33_[2]=sky33_=sunDisk33_=rays33_=hud33_=newHud33_=0;
        }
        if(strips33_ && ++stripFrames33_%300==0){
            std::fprintf(stderr,"nfs: t33 skids/300 depthVP=%u paired=%u zeroAgeVertices=%u\n",stripDepth33_,stripPairs33_,stripTips33_);
            stripDepth33_=stripPairs33_=stripTips33_=0;
        }
        if (ribbons32_ && ++ribbonFrames32_%300==0) {
            std::fprintf(stderr,"nfs: t32 skids/300 b635=%u halfVP=%u\n",ribbonSeen32_,ribbonFixed32_);
            ribbonSeen32_=ribbonFixed32_=0;
        }
        if (caster32_ && ++casterFrames32_%300==0) {
            std::fprintf(stderr,"nfs: t32 shadows/300 reuse=%d body=%u wheels=%u unmatched=%u midMap=%d middle=%u/%u\n",
                         shadows26_,casterBody32_,casterWheel32_,casterMiss32_,int(midMap32_),casterMid32_,casterMidSeen32_);
            if(contact33_){
                std::fprintf(stderr,"nfs: t33 shadows/300 resolvePoint=%u moved=%u extraTV=%u\n",
                    resolveHits33_,resolveMoves33_,extra33_);
                resolveHits33_=resolveMoves33_=extra33_=0;
            }
            casterMid32_=casterMidSeen32_=0;
            casterBody32_=casterWheel32_=casterMiss32_=0;
        }
        props29_.output.clear();
        props29_.links33.clear();
        if(props29_.falling && ++propFrames33_%300==0){
            std::fprintf(stderr,"nfs: t33 propPass/300 nearDepth=%u material=%u\n",propDepth33_,propExtra33_);
            propDepth33_=propExtra33_=0;
        }
        if (position_only_ == 4) pick_cameras(prev, cur);
        if (prev.draws.empty() || prev.frame + 1 != cur.frame) return;
        const double pairStart = stats23_ ? thread_cpu_seconds() : 0;
        Groups23 local;
        const bool ready = indexed23(prev);
        if (ready) ++report23_.indexed;
        if (!ready) {
            for (uint32_t i = 0; i < prev.draws.size(); ++i)
                if (prev.draws[i].blend) local[prev.draws[i].key].push_back(i);
        }
        const auto& by_key = ready ? index23_->groups : local;
        // Each 3D draw pairs with the NEAREST unused previous draw of its key (around its place in order), and
        // only when its constants are close: objects the game adds or drops between frames shift the order, and
        // pairing two different objects puts one halfway to the other (a stray block on the road, 2026-12-10).
        std::unordered_map<uint64_t, uint32_t> next; // per key: where in order the next pairing is expected
        std::vector<uint8_t> taken(prev.draws.size(), 0);
        uint32_t scene = 0, matched = 0;
        for (uint32_t i = 0; i < cur.draws.size(); ++i) {
            if (!cur.draws[i].blend) continue;
            ++scene;
            const auto it = by_key.find(cur.draws[i].key);
            if (it == by_key.end()) continue;
            const std::vector<uint32_t>& list = it->second;
            uint32_t& u = next[cur.draws[i].key];
            const uint32_t lo = u > 8 ? u - 8 : 0, hi = std::min<uint32_t>(static_cast<uint32_t>(list.size()), u + 9);
            float best = 1e30f;
            uint32_t best_pos = UINT32_MAX;
            for (uint32_t pos = lo; pos < hi; ++pos) {
                const uint32_t m = list[pos];
                if (taken[m] || prev.draws[m].slot_count != cur.draws[i].slot_count) continue;
                const float d = constants_distance(prev, prev.draws[m], cur, cur.draws[i]);
                if (d < best) {
                    best = d;
                    best_pos = pos;
                }
            }
            if (best_pos == UINT32_MAX) continue;
            u = best_pos + 1;
            if (best > kPairDistanceMax) {
                ++rb_far_;
                continue;
            }
            const uint32_t m = list[best_pos];
            taken[m] = 1;
            match_[i] = static_cast<int32_t>(m);
            ++matched;
        }
        rb_scene_ += scene;
        rb_matched_ += matched;
        blend_frame_ = scene > 0 && matched * 2 >= scene;
        if (!blend_frame_) ++rb_cut_;
        if (stats23_) report23_.pair += (thread_cpu_seconds() - pairStart) * 1000;
        if (position_only_ == 4) {
            const double t = stats23_ ? thread_cpu_seconds() : 0;
            build_row_cache(prev, cur);
            if(propsOn29_ && blend_frame_ && cam_state_ && objects_on() && task22_on() && !prev.overflow && !cur.overflow){
                auto collect29=[&](Props29::Frame& dst,const auto& f,const auto& camera,const auto& keys){
                    dst.clear();
                    for(unsigned i=0;i<f.draws.size() && i<keys.size();++i){
                        if(!f.draws[i].blend || !keys[i][0])continue;
                        uint32_t n=0;
                        auto p=vs_bank(f,f.draws[i],n);
                        if(p && (n==128 || n==144) && !std::memcmp(p,camera.data(),64))dst.add(keys[i],i,p,n);
                    }
                };
                collect29(props29_.oldFrame,prev,cam_prev_,prev.mesh29);
                collect29(props29_.newFrame,cur,cam_cur_,cur.mesh29);
                const auto& delta=vehicle_step_;
                const bool moving=vehicle_step_valid_ && Props29::dot(delta,delta)>.0004f;
                props29_.build(cur.frame,moving?&vehicle_now_:nullptr);
            }
            if (vehicles_on27() && blend_frame_ && task22_on() && wheels_on() && objects_on() && cam_state_) {
                auto banks27=[&](const auto& f, const auto& camera, const auto& tags) {
                    std::vector<Vehicles27::Bank> banks;
                    std::vector<uint32_t> slots(f.draws.size());
                    for (const auto& [draw,slot] : tags) if (draw<slots.size()) slots[draw]=slot;
                    for (uint32_t i=0;i<f.draws.size();++i) {
                        const auto& d=f.draws[i];
                        if (!d.blend) continue;
                        uint32_t n=0;
                        const auto* p=vs_bank(f,d,n);
                        if (!p || n<128 || n>4096 || n%16 || n/16<=slots[i] ||
                            std::memcmp(p,camera.data(),64)) continue;
                        if (slots[i] || n==160 || n==256 || n==272 || n>=384)
                            banks.push_back({i,n/16,slots[i],d.key,p});
                    }
                    return banks;
                };
                vehicles27_.build(banks27(prev,cam_prev_,prev.wheels),
                                  banks27(cur,cam_cur_,cur.wheels),
                                  match_,0.5f,cur.frame);
            }
            if (stats23_) report23_.cache += (thread_cpu_seconds() - t) * 1000;
        }
    }
    bool replaying_ = false;
    bool present_pending_ = false;
    id<MTLTexture> replay_scan_ = nil, replay_values_ = nil;
    bool replay_scan_valid_ = false;
    double replay60_frame_start_ = 0, replay60_real_cpu_ = 0, replay60_cpu_ = 0, replay60_wall_ = 0;
    double replay60_t0_ = 0, replay60_w0_ = 0;
    uint64_t replay60_count_ = 0;
    static double thread_cpu_seconds() {
        timespec ts{};
        clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts);
        return ts.tv_sec + ts.tv_nsec * 1e-9;
    }

public:
    uint32_t frames_per_frame() const override { return replay60_ ? 2 : 1; }
    bool needs_frame_log_data() const override {
        return !async24_ || keepSerialLog_;
    }
    bool want_replays() override {
        if (!measure23_) return replay60_;
        flush(); // split real and optional GPU timestamps and submit the real work first
        real23_ = (thread_cpu_seconds() - replay60_frame_start_) * 1000;
        bool go = admit23();
        if (async24_) {
            prepare24(go);
            return false; // frame_shown still presents B and rotates both records
        }
        // Last safe veto point. Once replay_frame starts, the CP will
        // execute the complete log, including clears, copies and writes.
        if (go && budget23_ == 1) {
            const double w = now_seconds(), cpu = thread_cpu_seconds();
            start_blend_replay();
            prepared23_ = true;
            planned23_ = (thread_cpu_seconds() - cpu) * 1000;
            ++report23_.attempts;
            report23_.select += planned23_;
            const double spent = std::max(planned23_, (now_seconds() - w) * 1000);
            if (gate23_.overAfterSelection(real23_ + spent + real23_ * encodeRatio23_ + priorPresent23_, gate23_.predictedGpu)) {
                go = false;
                gate23_.stop();
                ++report23_.veto;
            }
        }
        stage23_ = go ? 1 : 2;
        return go;
    }
    void begin_replay(uint32_t n) override {
        if (!replay60_ || n == 0) return;
        if (measure23_) {
            start23_ = thread_cpu_seconds();
            gpu23_->replay = true;
        }
        copy_write_backs(); // (the real frame's results reach guest memory before the replay draws over them)
        end_encoders();
        if (replay_blend_ && !prepared23_) start_blend_replay();
        // swap() already counted the frame: the replay draws as the frame it repeats (cube throttle, traces).
        --frame_number_;
        --total_frames_;
        replaying_ = true;
        replay_scan_valid_ = false;
        replay60_t0_ = thread_cpu_seconds();
        if (measure23_) {
            if (!prepared23_) ++report23_.attempts;
            selection23_ = (replay60_t0_ - start23_) * 1000;
            report23_.select += selection23_;
        }
        replay60_w0_ = now_seconds();
    }
    void end_replay() override {
        if (!replaying_) return;
        if (measure23_) {
            flush();
            encode23_ = (thread_cpu_seconds() - replay60_t0_) * 1000;
            report23_.translate += encode23_;
            stage23_ = 2;
        }
        replaying_ = false;
        ++frame_number_;
        ++total_frames_;
        // What the replay's draws set up belongs to no frame: the next real frame starts as after swap().
        if (!pfv_retired_.empty()) pfv_retired_.clear();
        tv_scene_written_ = false;
        tv_active_ = nullptr;
        pre_hud_valid_ = false;
        frame_growth_.clear();
        last_logical_ = {};
        replay60_cpu_ += thread_cpu_seconds() - replay60_t0_;
        replay60_wall_ += now_seconds() - replay60_w0_;
        ++replay60_count_;
    }
    void frame_shown() override {
        if (measure23_) {
            if (!stage23_) flush(); // incomplete PM4 log
            stage23_ = 2;
            start23_ = thread_cpu_seconds();
        }
        if (present_pending_) {
            present_pending_ = false;
            present();
        }
        if (replay_blend_) {
            flush();
            blend_ring_value_[blend_ring_k_] = submitted_; // (everything that reads it is submitted by now)
            blend_ring_k_ = (blend_ring_k_ + 1) % 3;
            queueIndex23();
            rec_cur_ ^= 1;
            // A late reader may pin the old allocation. Rotate in a fresh
            // record only then. No guest data or GPU resource is recycled.
            if (recs_.data[rec_cur_].use_count() != 1)
                recs_.data[rec_cur_] = std::make_shared<FrameRec>();
            recs_[rec_cur_].clear();
            recs_[rec_cur_].frame = ++rec_frame_;
        }
        if (async24_) {
            if (send24_ && !gpu23_->replay) ++report24_.late;
            reset24();
        }
        if (measure23_) { flush(); finish23(); }
        replay60_frame_start_ = thread_cpu_seconds();
    }
