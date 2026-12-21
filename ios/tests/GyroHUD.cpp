// Host-only C++20 regression tests. Compile with ios and the cafe input
// header directory on the include path, with assertions enabled.
#include "HUDLayout.h"
#include <cassert>
#include <cstdio>
#include <map>
#include <numbers>
#include <string>
using namespace nfs::hud;

// Positive bank lowers the right edge. The second independent motion is
// a clockwise rotation in the screen plane. Compose active quaternions,
// then transpose to the Core Motion reference-to-device matrix.
struct Q {
    double w,x,y,z;
    Q operator*(Q b) const {
        return {w*b.w-x*b.x-y*b.y-z*b.z,w*b.x+x*b.w+y*b.z-z*b.y,
                w*b.y-x*b.z+y*b.w+z*b.x,w*b.z+x*b.y-y*b.x+z*b.w};
    }
};
struct DCM {
    double m11,m12,m13,m21,m22,m23,m31,m32,m33;
};
static NFSMotion pose(bool side,double recline,double bank,double wheel,double heading,double t) {
    constexpr double rad=std::numbers::pi/180.;
    auto z=[](double a) { return Q{std::cos(a/2),0,0,std::sin(a/2)}; };
    double pitch=(90.-recline)*rad;
    Q incline{std::cos(pitch/2),std::sin(pitch/2),0,0};
    Q dip{std::cos(bank*rad/2),0,std::sin(bank*rad/2),0};
    auto [w,x,y,k]=z(heading*rad)*dip*incline*z(-wheel*rad)*z((side?-90.:90.)*rad);
    DCM a{1-2*(y*y+k*k),2*(x*y+w*k),2*(x*k-w*y),
          2*(x*y-w*k),1-2*(x*x+k*k),2*(y*k+w*x),
          2*(x*k+w*y),2*(y*k-w*x),1-2*(x*x+y*y)};
    return NFSMotion::fromMatrix(a,t);
}

static void gyroResponse() {
    NFSSteering s;
    assert(!s.wheel && s.sensitivity==5 && s.dead==.5 && s.curve==0 && s.lock()==50);
    s.curve=1;
    assert(s.lock()==32);
    assert(!s.response(.5) && !s.response(-.5));
    assert(std::abs(s.response(5)-.0723)<.0005);
    for (int step=0;step<=10;++step) for (int d=0;d<=12;++d) {
        s.sensitivity=step; s.dead=d*.5;
        double lock=42.-step*2;
        assert(s.lock()==lock);
        float prev=0;
        for(int i=0;i<=4400;++i) {
            double a=i*.01;
            float v=s.response(a);
            assert(std::isfinite(v) && v>=prev && v<=1 && s.response(-a)==-v);
            if (a<=s.dead) assert(!v);
            if (a>=lock) assert(v==1);
            if (a>s.dead && a<lock)
                assert(std::abs(v-std::pow((a-s.dead)/(lock-s.dead),1.35))<1e-6);
            assert(v-prev<.001);
            prev=v;
        }
    }
    std::puts("PASS 143 curves, defaults, full-lock angles, symmetry and continuity");
}
static void steering() {
    unsigned count=0;
    for (bool side:{true,false}) for (bool wheel:{false,true})
    for(int recline=0;recline<=90;++recline) for(double heading:{-127.,0.,63.}) {
        NFSSteering s;
        s.wheel=wheel; s.curve=count%2;
        auto motion=[&](double a,double t) {
            return pose(side,recline,wheel?0:a,wheel?a:0,heading,t);
        };
        for (int n=0;n<10;++n) {
            double t=1+n*.01;
            assert(!s.tilt(motion(0,t),side,t) && !s.ready);
        }
        assert(!s.tilt(motion(0,1.10),side,1.10) && s.ready);
        double t=1.11;
        for (double d:{5.,-5.,0.,32.,-32.,.25,-.25,10.,-10.}) {
            float v=s.tilt(motion(d,t),side,t);
            assert(std::abs(s.angle-d)<1e-8 && std::abs(v-s.response(d))<1e-6);
            t+=.01;
        }
        assert(!s.tilt(motion(8,2),side,2,true) && s.ready);
        // Drawer pause after explicit centering must not discard neutral.
        assert(std::abs(s.tilt(motion(13,4),side,4)-s.response(5))<1e-6);
        assert(s.tilt(motion(3,4.1),side,4.35)<0 && s.ready);
        assert(!s.tilt(motion(3,4.1),side,4.351) && !s.ready);
        s.tilt(motion(0,5),side,5,true);
        assert(!s.tilt(motion(1,5.01),!side,5.01) && !s.ready);
        if (wheel) {
            s.tilt(motion(179,6),side,6,true);
            assert(std::abs(s.tilt(motion(-178,6.01),side,6.01)-s.response(3))<1e-6);
        }
        ++count;
    }
    // Moving in either axis during calibration postpones centering, even
    // when that axis would be invisible in the selected style on a table.
    for(bool wheel:{false,true}) for(bool dip:{false,true}) {
        NFSSteering s;
        s.wheel=wheel;
        for(int i=0;i<=20;++i) {
            double a=i<8?0:5, t=1+i*.01;
            s.tilt(pose(true,90,dip?a:0,dip?0:a,27,t),true,t);
            assert(s.ready==(i>=18));
        }
        auto other=pose(true,90,dip?5:0,dip?0:5,27,2);
        s.tilt(other,true,2,true);
        assert(!s.tilt({},true,2.01) && !s.ready);
    }
    std::printf("PASS %u style/landscape/posture/heading combinations, auto-center, recenter and staleness\n",count);
}
static void smoothCurve() {
    NFSSteering s; // Smooth is the default
    for (int step=0;step<=10;++step) for (int d=0;d<=12;++d) {
        s.sensitivity=step; s.dead=d*.5;
        const double lock=60.-2*step;
        assert(s.lock()==lock);
        float prev=0;
        for (int i=0;i<=6200;++i) {
            double a=i*.01; float v=s.response(a);
            assert(std::isfinite(v) && v>=prev && v<=1 && s.response(-a)==-v);
            if (a<=s.dead) assert(!v);
            if (a>=lock) assert(v==1);
            assert(v-prev<.0015);
            prev=v;
        }
    }
    s.sensitivity=5; s.dead=0;
    assert(!s.response(.9));                              // 2% of 50 deg
    assert(std::abs(s.response(20)-.25)<1e-6);           // 40% -> 25%
    assert(std::abs(s.response(37.5)-.50)<1e-6);         // 75% -> 50%
    assert(s.response(50)==1 && s.response(-80)==-1);
    // Arrows: build up, flip at once, settle back instead of snapping.
    NFSSteering a;
    for (int i=0;i<16;++i) a.ramp(false,true,.01);
    assert(std::abs(a.arrow-1)<1e-5);
    a.ramp(false,false,.04); assert(std::abs(a.arrow-.5)<1e-5);
    a.ramp(false,false,.05); assert(a.arrow==0);
    a.ramp(false,true,.08); assert(a.arrow>0);
    a.ramp(true,false,.01); assert(a.arrow<0 && a.arrow>-.1);
    // Stick axis: small dead zone, symmetric, saturates.
    assert(!NFSSteering::stickAxis(5,72) && NFSSteering::stickAxis(72,72)==1 && NFSSteering::stickAxis(-200,72)==-1);
    std::puts("PASS 143 smooth curves, anchor points, arrow ramp and stick axis");
}
static void joystickLayout() {
    for (int style:{0,1,2}) for (bool gyro:{false,true}) for (double lift:{0.,96.,170.}) {
        Layout l; l.lift=lift;
        l.arrange(1194,814,1,gyro,style,false,false,false,false);
        const bool stick=!gyro && style==Joystick;
        assert(bool(l.target[Stick].w)==stick);
        assert(bool(l.target[Gas].w)==!stick && bool(l.target[Brake].w)==!stick);
        assert(l.target[Nitro].w && l.target[Drift].w && l.target[Minus].w && l.target[Pause].w);
        for (int z=0;z<Start;++z) {
            const Box& b=l.target[z];
            if (!b.w) continue;
            assert(b.x>=0 && b.y>=0 && b.x+b.w<=1194+1e-9 && b.y+b.h<=814+1e-9);
        }
        // The lift clears the bottom band by at least its height.
        for (int z:{Gas,Nitro,Brake,Drift,Left,Right,Slider,Stick})
            if (l.target[z].w) assert(l.target[z].y+l.target[z].h<=814-24-lift+1e-9);
        if (stick) {
            Contacts c; NFSCockpit cockpit;
            int dummy=0; const void *id=&dummy;
            Box b=l.target[Stick];
            double x=b.x+b.w/2,y=b.y+b.h/2;
            assert(c.begin(id,Stick,x,y,l));
            c.update(id,x+72,y-72,false,false,l,cockpit);
            assert(c.stickX==1 && c.stickY==-1);
            NFSIOSFrame f{}; c.read(f);
            assert((f.buttons&cafe::os::vpad::kZR) && !(f.buttons&cafe::os::vpad::kZL));
            c.update(id,x,y+60,false,false,l,cockpit);
            NFSIOSFrame g{}; c.read(g);
            assert((g.buttons&cafe::os::vpad::kZL) && !(g.buttons&cafe::os::vpad::kZR));
            c.update(id,x,y,true,false,l,cockpit);
            assert(!c.holds[Stick] && !c.stickX && !c.stickY);
        }
    }
    std::puts("PASS joystick style, control height lift and stick gas/brake");
}
static void opacityTests() {
    using Fields=std::map<std::string,double>;
    auto restore=[](const Fields& f) {
        return Placement::decode([&](const char *key)->std::optional<double> {
            auto it=f.find(key);
            if (it==f.end()) return {};
            return it->second;
        });
    };
    auto save=[](const Placement& p) {
        Fields f;
        p.encode([&](const char *k,double v){f[k]=v;});
        return f;
    };
    Overrides original{};
    auto& swipe=original.key(Swipe,false);
    swipe=restore({{"o",.12}});
    assert(!swipe.active && swipe.opacity==.12 && save(swipe).size()==1);
    Layout l;
    l.arrange(1194,814,1,false,false,false,false,false,false,original,true);
    assert(l.list.w>200 && l.hit(120,140,false)==Swipe);
    auto draft=original;
    auto& key=draft.key(Swipe,false);
    l.place(key,Swipe,540,500,1.3,1194,814);
    Fields moved=save(key);
    assert(moved.size()==4 && key.active && moved.at("o")==.12);
    assert(!original.key(Swipe,false).active && original.key(Swipe,false).opacity==.12);
    auto loaded=restore(moved);
    assert(loaded.active && loaded.s==1.3 && loaded.opacity==.12);
    assert(loaded.alpha(Swipe,false,.65,Secondary::Follow)==.12);
    loaded.opacity.reset();
    assert(loaded.active && loaded.s==1.3 && loaded.alpha(Swipe,false,.65,Secondary::Follow)==.65);
    assert(restore(save(loaded)).active && !restore(save(loaded)).opacity);
    loaded={}; assert(save(loaded).empty());
    assert(!restore({{"o",NAN}}).opacity && !restore({{"o",.01}}).opacity);
    draft.key(X,false).opacity=.81;
    draft.key(X,true).opacity=.31;
    assert(draft.key(X,true).alpha(X,true,.9,Secondary::Dim)==.31);
    assert(draft.key(X,false).alpha(X,false,.9,Secondary::Dim)==.15);
    assert(draft.key(X,false).alpha(X,false,.1,Secondary::Follow)==.81);
    for (int z=0;z<Start;++z) {
        Placement p;
        bool protect=z==Gear || z==Pad || z==Pause;
        bool aux=z==X || z==Y || z==Minus || z==L || z==R;
        assert(p.alpha(z,false,.1,Secondary::Follow)==(protect?.75:.1));
        p.opacity=.13;
        assert(p.alpha(z,false,.7,Secondary::Dim)==(protect?.75:.13));
        p.opacity=.9;
        assert(p.alpha(z,false,.7,Secondary::Dim)==(aux?.15:.9));
        assert(p.alpha(z,true,.7,Secondary::Dim)==.9);
    }
    for(bool gyro:{false,true}) for(bool menu:{false,true}) for(bool editing:{false,true}) {
        l.arrange(1194,814,1,gyro,false,false,menu,false,false,draft,false,editing,Secondary::Hide);
        for (int z:{X,Y,L,R,Minus}) {
            auto b=l.target[z];
            assert(bool(b.w)==(menu || editing));
            if(b.w) assert(l.hit(b.x+b.w/2,b.y+b.h/2,false)==z);
            else {
                Layout defaults;
                defaults.arrange(1194,814,1,gyro,false,false,menu,false,false);
                auto old=defaults.target[z];
                assert(l.hit(old.x+4,old.y+4,false)!=z);
            }
        }
        for(int z:{Pause,Gear,Pad}) assert(l.target[z].w);
    }
    draft={};
    for(auto& p:draft.data) assert(!p.active && !p.opacity);
    std::puts("PASS opacity-only, mixed and legacy layout fields, Follow, reset, EasyDrive, dim/hide and protected keys");
}
static void meterTests() {
    MeterValues level(0,32,0);
    assert(!level.clipped && !level.marker && !level.fill);
    MeterValues left(-32,32,-1);
    assert(left.clipped && left.marker==-1 && left.glyph[6]==MeterValues::MinusSign && left.glyph[7]==1);
    MeterValues small(5,32,.0723f);
    assert(small.marker==5./32 && small.glyph[2]==5 && small.glyph[9]==7 && !small.clipped);
    for(int i=-1800;i<=1800;++i) {
        MeterValues m(i*.1,32,NFSSteering{}.response(i*.1));
        assert(std::abs(m.marker)<=1. && std::abs(m.fill)<=1.);
        for (int v:m.glyph) assert(v>=0 && v<=15);
    }
    std::puts("PASS meter sign, scaling, clipping and glyph bounds");
}

static void editor() {
    unsigned cases=0;
    for (int bits=0;bits<32;++bits) for (double global:{.88,1.,1.12}) {
        bool gyro=bits&1,slider=bits&2,pad=bits&4,menu=bits&8,paused=bits&16;
        if (paused && !menu) continue;
        Layout l;
        Overrides blank{};
        auto arrange=[&](double w,double h,const Overrides& o,bool edit) {
            l.arrange(w,h,global,gyro,slider,pad,menu,true,paused,o,true,edit);
        };
        arrange(1194,814,blank,true);
        Layout defaults=l;
        for(int z=0;z<Start;z++) {
            if (!defaults.target[z].w) continue;
            for(double scale:{.6,1.,1.6}) {
                auto draft=blank;
                auto& p=draft.key(z,menu);
                defaults.place(p,z,597,407,scale,1194,814);
                assert(!blank.key(z,menu).active && !draft.key(z,!menu).active);
                for (auto [w,h]:{std::pair{1024.,748.},{1194.,814.},{1366.,1004.}}) {
                    arrange(w,h,draft,false);
                    Box b=l.target[z];
                    assert(l.hit(w/2,h/2,false)==z);
                    assert(std::abs(b.w-l.base[z].w*scale)<1e-6);
                    assert(std::abs(b.x+b.w/2-w/2)<1e-6);
                    assert(std::abs(b.y+b.h/2-h/2)<1e-6);
                    arrange(w,h,draft,true);
                    Box a=l.target[z];
                    assert(a.x==b.x && a.y==b.y && a.w==b.w && a.h==b.h);
                    for(int corner=0;corner<4;++corner) {
                        auto edge=draft;
                        l.place(edge.key(z,menu),z,corner&1?2*w:-w,corner&2?2*h:-h,scale,w,h);
                        arrange(w,h,edge,false);
                        Box e=l.target[z];
                        assert(e.x>=0 && e.y>=0 && e.x+e.w<=w+1e-6 && e.y+e.h<=h+1e-6);
                    }
                    ++cases;
                }
                p={};
                arrange(1194,814,draft,true);
                assert(l.target[z].x==defaults.target[z].x && l.target[z].w==defaults.target[z].w);
            }
        }
    }
    Placement p;
    p.set(NAN,0,1); assert(!p.active);
    p.set(-1,5,88); assert(p.nx==0 && p.ny==1 && p.s==1.6);
    std::printf("PASS %u key/size/layout cases with edge clamps, resets, menu isolation and hit checks\n",cases);
}
int main() { gyroResponse(); steering(); smoothCurve(); joystickLayout(); editor(); opacityTests(); meterTests(); }
