#pragma once
#include "Racing.h"
#include "Steering.h"
#include <array>
#include <optional>
#include <algorithm>

// All coordinates are points relative to the safe area. Art is inset from
// the touch rectangles, so a small icon needn't be a small target.
namespace nfs::hud {
enum Zone { Left,Right,Slider,Gas,Brake,Nitro,Drift,Swipe,Up,Down,Back,Select,
            Accept,Cancel,Y,L,R,X,LS,RS,Minus,Pause,Gear,Pad,Stick,Start,Count };
constexpr uint32_t mask(int z) {
    using namespace cafe::os::vpad;
    constexpr uint32_t bits[Count]={0,0,0,kZR,kZL,kB,kA,0,kUp,kDown,kLeft,kRight,
        kA,kB,kY,kL,kR,kX,kStickL,kStickR,kMinus,0,0,0,0,0};
    static_assert(sizeof(bits)/sizeof(bits[0])==Count,"one Wii U bit per zone");
    return bits[z];
}
struct Box {
    double x{},y{},w{},h{};
    bool has(double a,double b) const { return a>=x && b>=y && a<x+w && b<y+h; }
};
// Stable names in ios_settings.plist. Menu keys occupy a second bank
// so repositioning the driving X/Y pills cannot scramble the menu diamond.
inline constexpr const char *names[Start]={
    "Steer Left","Steer Right","Slider","Gas","Brake","Nitro","Drift","EasyDrive",
    "Up","Down","Left","Right","Confirm","Back","Y","L","R","X","LS","RS","Map",
    "Pause","Settings","Menu Pad","Joystick"
};
static_assert(sizeof(names)/sizeof(names[0])==Start,"one saved name per zone");
// Button steering styles. Gyro mode ignores this.
enum Style { Arrows=0, OneSlider=1, Joystick=2 };
enum class Secondary { Follow,Dim,Hide };
constexpr bool secondaryKey(int z,bool menu) {
    return !menu && (z==X || z==Y || z==Minus || z==L || z==R);
}
constexpr bool protectedKey(int z) { return z==Gear || z==Pause || z==Pad; }
struct Placement {
    double nx{},ny{},s{1};
    bool active{}; // geometry only, even when opacity is set
    std::optional<double> opacity;
    void set(double x,double y,double scale) {
        if (!std::isfinite(x) || !std::isfinite(y) || !std::isfinite(scale)) return;
        nx=std::clamp(x,0.,1.); ny=std::clamp(y,0.,1.);
        s=std::clamp(scale,.6,1.6); active=true;
    }
    double alpha(int z,bool menu,double global,Secondary policy) const {
        double value=std::clamp(opacity.value_or(global),.1,1.);
        if (protectedKey(z)) return std::max(.75,value);
        if (secondaryKey(z,menu) && policy==Secondary::Dim) return std::min(.15,value);
        return value;
    }
    // The same optional-field codec is used by plist I/O and host tests.
    template<class Read> static Placement decode(Read read) {
        Placement p;
        auto x=read("nx"),y=read("ny"),scale=read("s"),o=read("o");
        if (x && y && scale) p.set(*x,*y,*scale);
        if (o && std::isfinite(*o) && *o>=.1 && *o<=1.) p.opacity=*o;
        return p;
    }
    template<class Write> void encode(Write write) const {
        if (active) { write("nx",nx); write("ny",ny); write("s",s); }
        if (opacity) write("o",*opacity);
    }
};
struct Overrides {
    std::array<Placement,2*Start> data{};
    Placement& key(int z,bool menu) { return data[z+(menu?Start:0)]; }
    const Placement& key(int z,bool menu) const { return data[z+(menu?Start:0)]; }
};
struct Layout {
    std::array<Box,Count> target{};
    std::array<Box,Count> base{};
    Box list{};
    double lift{}; // raises the driving cluster to keep the minimap clear
    void arrange(double w,double h,double scale,bool gyro,int slider,bool pad,bool menu,bool raw,bool paused,
                 const Overrides& custom={},bool folded=false,bool editing=false,
                 Secondary policy=Secondary::Follow) {
        list={};
        defaults(w,h,scale,gyro,slider,pad,menu,raw,paused);
        // Empty targets are absent from both rendering and hit testing.
        if (!editing && policy==Secondary::Hide)
            for (int z=0;z<Start;++z) if (secondaryKey(z,menu)) target[z]={};
        if (target[Swipe].w) {
            Box& pill=target[Swipe];
            if (!editing && !custom.key(Swipe,false).active) {
                list=pill;
                if (folded) pill.w=46;
            }
            if (pill.w!=46) pill.w=132;
            pill.h=46;
        }
        base=target;
        for (int z=0;z<Start;++z) {
            Box& b=target[z];
            if (!b.w || w<=0 || h<=0) continue;
            const Placement& p=custom.key(z,menu);
            double cx=p.active?p.nx*w:b.x+b.w*.5;
            double cy=p.active?p.ny*h:b.y+b.h*.5;
            double k=std::min({p.s,w/b.w,h/b.h});
            b.w*=k; b.h*=k;
            b.x=std::clamp(cx-b.w*.5,0.,std::max(0.,w-b.w));
            b.y=std::clamp(cy-b.h*.5,0.,std::max(0.,h-b.h));
        }
    }
    // Always normalize the clamped center, even if the finger overshoots.
    void place(Placement& p,int z,double cx,double cy,double s,double w,double h) const {
        const Box& b=base[z];
        if (!b.w || w<=0 || h<=0) return;
        double k=std::min({std::clamp(s,.6,1.6),w/b.w,h/b.h});
        double dx=std::min(.5,b.w*k/(2*w)),dy=std::min(.5,b.h*k/(2*h));
        p.set(std::clamp(cx/w,dx,1.-dx),std::clamp(cy/h,dy,1.-dy),s);
    }
    void defaults(double w,double h,double scale,bool gyro,int slider,bool pad,bool menu,bool raw,bool paused) {
        target.fill({});
        const double raise=menu?0.:std::clamp(lift,0.,std::max(0.,h*.3));
        const double side=24,top=20,bottom=h-24-raise,edge=w-side;
        double s=std::clamp(scale,.88,1.12);
        auto corner=[&](Zone z,bool left,double dx,double dy,double width,double height) {
            target[z]={left?side+dx*s:edge-(dx+width)*s,bottom-(dy+height)*s,width*s,height*s};
        };
        auto cross=[&](double x,double y,double u) {
            target[Up]={x+u,y,u,u}; target[Down]={x+u,y+2*u,u,u};
            target[Back]={x,y+u,u,u}; target[Select]={x+2*u,y+u,u,u};
        };
        // The horizontal order of +, map and gear stays stable in menus.
        double cursor=edge;
        auto topKey=[&](Zone z,double width) {
            cursor-=width;
            target[z]={cursor,top,width,46};
            cursor-=5;
        };
        topKey(Gear,46); topKey(Pause,paused?104:50); topKey(Minus,50);
        if (!menu) { topKey(Y,50); topKey(X,50); }
        topKey(Pad,menu?94:54);
        if (raw) { target[LS]={edge-98,top+52,46,44}; target[RS]={edge-46,top+52,46,44}; }
        const double tabs=menu?side:side+150;
        target[L]={tabs,top,54,46}; target[R]={tabs+59,top,54,46};
        if (menu) {
            double u=std::max(46.,54*s);
            cross(side,bottom-3*u,u);
            corner(X,false,64,124,60,60); corner(Cancel,false,64,0,60,60);
            corner(Accept,false,0,62,60,60); corner(Y,false,128,62,60,60);
            return;
        }
        if (pad) cross(side,top,46);
        else target[Swipe]={side,top,std::min(310.,w*.31),std::min(256.,h*.36)};
        const bool stick=!gyro && slider==Joystick;
        if (!gyro) {
            if (stick) corner(Stick,true,0,0,250,200);
            else if (slider) corner(Slider,true,0,2,185,78);
            else {
                corner(Left,true,0,0,92,86);
                corner(Right,true,92,0,92,86);
            }
        }
        if (stick) {
            // The stick already drives gas and brake. Nitro and drift grow.
            corner(Nitro,false,0,0,84,84);
            corner(Drift,false,94,0,76,76);
            return;
        }
        corner(Gas,false,0,0,76,120);
        corner(Nitro,false,8,122,64,64);
        corner(Brake,gyro,gyro?0:80,4,96,83);
        corner(Drift,gyro,gyro?28:77,88,60,60);
    }
    int hit(double x,double y,bool title) const {
        // Match UIKit stacking. Keep the settings key reachable even
        // when a user stacks several controls in the same place.
        if (target[Gear].has(x,y)) return Gear;
        for (int i=Start-1;i>=0;--i)
            if (target[i].has(x,y)) return i;
        if (list.has(x,y)) return Swipe;
        return title?Start:-1;
    }
};
// Glyph indices for a cached, fixed-width Retina strip. No formatting or
// attributed-string creation in the display-link path.
struct MeterValues {
    enum { Blank=10,Plus,MinusSign,Dot,Degrees,Percent };
    std::array<int,11> glyph{};
    double marker{},fill{};
    bool clipped{};
    MeterValues(double angle,int lock,float stick) {
        marker=std::clamp(angle/lock,-1.,1.);
        fill=std::clamp(double(stick),-1.,1.);
        clipped=std::abs(fill)>=1.;
        int a=int(std::lround(std::min(180.,std::abs(angle))*10));
        int p=clipped?100:std::min(99,int(std::lround(std::abs(fill)*100)));
        glyph.fill(Blank);
        int sign=a?(angle<0?MinusSign:Plus):Blank;
        if (a>=1000) {
            int whole=(a+5)/10;
            glyph[1]=sign; glyph[2]=whole/100; glyph[3]=whole/10%10; glyph[4]=whole%10;
        } else {
            if (a>=100) glyph[1]=a/100;
            glyph[a>=100?0:1]=sign;
            glyph[2]=a/10%10; glyph[3]=Dot; glyph[4]=a%10;
        }
        glyph[5]=Degrees;
        if (p>=100) glyph[7]=1;
        if (p>=10) glyph[8]=p/10%10;
        if (p) glyph[p>=100?6:p>=10?7:8]=fill<0?MinusSign:Plus;
        glyph[9]=p%10; glyph[10]=Percent;
    }
};
struct Contact {
    const void *id{};
    int zone{};
    NFSSwipe gesture{};
};
struct Contacts {
    std::array<Contact,12> slots{};
    std::array<unsigned,Count> holds{};
    uint32_t presses{};
    float slide{};
    float stickX{},stickY{};
    double stickX0{},stickY0{};
    static constexpr double stickRadius=72, pedal=.45;
    void updateStick(double x,double y) {
        stickX=NFSSteering::stickAxis(x-stickX0,stickRadius);
        stickY=NFSSteering::stickAxis(y-stickY0,stickRadius);
    }
    Contact *find(const void *id) {
        for (auto& c:slots) if (c.id==id) return &c;
        return nullptr;
    }
    void clear() { *this={}; }
    void updateSlide(double x,const Box &b) {
        slide=NFSSteering::slider(x,b.x+b.w*.5,b.w*(.5-24./185.));
    }
    bool begin(const void *id,int z,double x,double y,const Layout& layout) {
        if (!id || find(id) || z<0 || z>=Count || ((z==Slider || z==Stick) && holds[z])) return false;
        Contact *c=find(nullptr);
        if (!c) return false;
        *c={id,z,{x,y}};
        if (z==Slider) updateSlide(x,layout.target[z]);
        if (z==Stick) { stickX0=x; stickY0=y; stickX=stickY=0; }
        if (++holds[z]==1) presses|=mask(z);
        return true;
    }
    void update(const void *id,double x,double y,bool end,bool cancel,const Layout &layout,NFSCockpit &cockpit) {
        Contact *c=find(id);
        if (!c) return;
        int z=c->zone;
        if (!cancel) {
            if (z==Start && end && std::hypot(x-c->gesture.x,y-c->gesture.y)<18) cockpit.start();
            if (z==Swipe) {
                if (end) c->gesture.finish(cockpit,x,y);
                else c->gesture.move(cockpit,x,y);
            }
            if (z==Slider) updateSlide(x,layout.target[z]);
            if (z==Stick && !end) updateStick(x,y);
            if (!end && (z==Left || z==Right)) {
                int target=layout.hit(x,y,false);
                if ((target==Left || target==Right) && target!=z) {
                    --holds[z]; ++holds[target]; c->zone=target;
                }
            }
        }
        if (end) {
            if (z==Slider) slide=0;
            if (z==Stick) stickX=stickY=0;
            if (--holds[z]==0 && cancel) presses&=~mask(z);
            *c={};
        }
    }
    void read(NFSIOSFrame &frame) {
        for (int i=0;i<Count;++i) if (holds[i]) frame.buttons|=mask(i);
        if (holds[Stick]) {
            using namespace cafe::os::vpad;
            if (stickY<-pedal) frame.buttons|=kZR;
            if (stickY>pedal) frame.buttons|=kZL;
        }
        frame.presses=presses; presses=0;
    }
};
}
