#pragma once
#include "Controls.h"
#include <algorithm>
#include <cmath>
#include <cstdint>

// The first two rows of Core Motion's reference-to-device attitude matrix
// are the device X and Y axes in the world frame. No Euler singularity.
struct NFSMotion {
    struct Axis {
        double x{},y{},z{};
        Axis operator-() const { return {-x,-y,-z}; }
        double dot(Axis b) const { return x*b.x+y*b.y+z*b.z; }
    };
    Axis x{},y{};
    double time{}; // monotonic seconds
    template<class Matrix>
    static NFSMotion fromMatrix(const Matrix& a,double stamp) {
        // R maps reference vectors into the device. R*(0,0,1) is the
        // third column, so device X/Y have world heights m13 and m23.
        return {{a.m11,a.m12,a.m13},{a.m21,a.m22,a.m23},stamp};
    }
    bool fresh(double now) const {
        return time>0 && now-time<=.250 && time-now<=.010
            && std::abs(x.dot(x)-1)<.01 && std::abs(y.dot(y)-1)<.01 && std::abs(x.dot(y))<.01;
    }
};
struct NFSSteering {
    using Axis=NFSMotion::Axis;
    Axis right0{},up0{};
    double start{},last{},dead=.5,angle{};
    int sensitivity=5;
    bool wheel{},ready{},side{};
    static constexpr int lockFor(int step) { return 42-2*std::clamp(step,0,10); }
    int lock() const { return lockFor(sensitivity); }
    void reset() { ready=false; angle=start=last=0; }
    static double twist(Axis r,Axis u,Axis r0,Axis u0) {
        return std::atan2(u.dot(r0)-r.dot(u0),r.dot(r0)+u.dot(u0));
    }
    static double bank(Axis r) { return std::asin(std::clamp(-r.z,-1.,1.)); }
    float response(double degrees) const {
        const double zone=std::clamp(dead,0.,6.);
        double u=std::clamp((std::abs(degrees)-zone)/(lock()-zone),0.,1.);
        return float(std::copysign(std::pow(u,1.35),degrees));
    }
    float tilt(const NFSMotion& m,bool topOnRight,double now,bool instant=false) {
        if (!m.fresh(now)) { reset(); return 0; }
        const Axis r=topOnRight?m.y:-m.y, u=topOnRight?-m.x:m.x;
        if (instant || side!=topOnRight || m.time<last || (!ready && m.time-last>.100)) reset();
        side=topOnRight;
        last=m.time;
        constexpr double deg=57.29577951308232;
        if (!ready) {
            // Reject motion in either axis while finding the neutral grip.
            // In particular, a bank on a flat tablet can have zero twist.
            if (!start || std::abs(bank(r)-bank(right0))*deg>1. ||
                std::abs(twist(r,u,right0,up0))*deg>1.) {
                start=m.time; right0=r; up0=u;
            }
            if (instant || m.time-start>=.10-1e-9) {
                right0=r; up0=u; ready=true;
            }
            return 0;
        }
        // Bank responds to hand height at any recline. Wheel responds to
        // rotation in the plane of the display, including on a flat table.
        angle=deg*(wheel?twist(r,u,right0,up0):bank(r)-bank(right0));
        return response(angle);
    }
    // Compatibility for planar host fixtures. Production always supplies
    // the full attitude, including the reference axes for a flat screen.
    float tilt(double gx,double gy,bool side,double time,double now) {
        double n=std::hypot(gx,gy);
        if (!(n>=.25)) { reset(); return 0; }
        double c=gx/n,s=gy/n;
        return tilt({{s,0,-c},{-c,0,-s},time},side,now);
    }
    float arrow{};
    float ramp(bool left, bool right, double dt) {
        int dir=int(right)-int(left);
        if (!dir || dir*arrow < 0) arrow=0;
        arrow=std::clamp(arrow+float(dir*std::clamp(dt,0.,.05)/.16),-1.f,1.f);
        return arrow;
    }
    static float slider(double x,double midpoint,double halfWidth) {
        return float(std::clamp((x-midpoint)/std::max(1.,halfWidth),-1.,1.));
    }
};
