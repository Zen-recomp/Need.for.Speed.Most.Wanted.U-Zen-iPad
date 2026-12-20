#include "Racing.h"
#include "Lifecycle.h"
#include <thread>
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "Steering.h"
#include <cassert>
#include <cstdio>

int main() {
    for (bool right : {true,false}) {
        for (double neutral : {0., 3.11}) {
            NFSSteering s;
            double t=1;
            auto sample=[&](double degrees) {
                t+=.01;
                double a=neutral+degrees*3.141592653589793/180.;
                double sign=right ? 1. : -1.;
                return s.tilt(sign*std::cos(a),sign*std::sin(a),right,t,t);
            };
            auto settle=[&](double degrees) {
                for(int i=0;i<80;i++) sample(degrees);
                return sample(degrees);
            };
            assert(settle(0)==0 && s.ready);
            assert(settle(2.9)==0);
            assert(settle(30)>.999);
            assert(settle(-30)<-.999);
            assert(std::abs(settle(16.5)-.5)<.001);
            assert(s.tilt(1,0,right,t,t+.2)==0 && !s.ready);
            settle(0);
            assert(s.tilt(.02,.02,right,t,t)==0 && !s.ready);
        }
    }
    NFSSteering s;
    assert(s.ramp(false,true,.04)==.25);
    for (int i=0;i<3;i++) s.ramp(false,true,.04);
    assert(s.arrow==1 && s.ramp(true,false,.04)==-.25);
    assert(s.ramp(false,false,.01)==0 && s.ramp(true,true,.04)==0);
    assert(s.slider(400,100,80)==1 && s.slider(60,100,80)==-.5 && s.slider(100,100,80)==0);
    using namespace cafe::os::vpad;
    NFSCockpit c;
    NFSIOSFrame f{};
    c.drive(f,true,0); assert(!f.zr);
    c.start(); c.start(); c.drive(f,true,1); assert(f.presses==kPlus && f.zr && c.taps.empty());
    f.buttons=kZL|kZR; f.presses=kZR; c.drive(f,true,2);
    assert(!f.zr && f.zl && !f.presses && f.buttons==kZL);
    f={}; f.presses=kZL; c.drive(f,true,2.1);
    assert(f.zl && !f.zr && !(f.buttons&kZR));
    c.pause(); c.drive(f,true,3); assert(!f.zl && !f.zr && f.presses==kPlus);
    c.pause(); f={}; c.drive(f,true,4); assert(f.zr && !f.zl && f.presses==kPlus);
    NFSSwipe{0,0}.finish(c,2,1); NFSSwipe{0,0}.finish(c,0,71);
    NFSSwipe{40,0}.finish(c,0,0); NFSSwipe{0,36}.finish(c,0,0);
    double t=5;
    for (auto key : {kRight,kDown,kDown,kLeft,kUp}) {
        f={}; c.drive(f,false,t); assert(f.presses==key);
        f={}; c.drive(f,false,t+.02); assert(!f.presses); t+=.11;
    }
    c={}; f.lx=.4; c.drive(f,true,7); c.start(); assert(c.taps.empty() && f.zr);
    using namespace nfs::lifecycle;
    pause(true); pause(true);
    auto before=active_ns();
    std::atomic<bool> ready{},done{};
    std::thread worker([&] { ready=true; nfs::lifecycle::wait(); done=true; });
    while (!ready.load()) std::this_thread::yield();
    std::this_thread::sleep_for(std::chrono::milliseconds(10));
    assert(active_ns()==before && !done && revision==2);
    pause(false); pause(false);
    worker.join();
    assert(done && active_ns()>=before && excluded>=10000000 && revision==4);
    std::puts("PASS frozen timebase, worker wake, idempotent pause/resume");
    std::puts("PASS tilt, wrap, calibration, stale/flat, arrows, slider, title, gas, brake, pause, swipes");
}
