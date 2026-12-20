#pragma once
#include "Controls.h"
#include "cafe/input.h"
#include <cmath>
#include <array>

// Main thread. Separate successive menu taps by a release even on a 120 Hz display.
struct NFSCockpit {
    bool title=true, paused=false;
    struct Pulses {
        std::array<uint32_t,32> bits{};
        unsigned head=0,count=0;
        void clear() { head=count=0; }
        bool empty() const { return !count; }
        unsigned size() const { return count; }
        void push_back(uint32_t bit) { bits[(head+count++)%bits.size()]=bit; }
        uint32_t front() const { return bits[head]; }
        void pop_front() { head=(head+1)%bits.size(); --count; }
    } taps;
    bool manual=false;
    bool menu() const { return paused || manual; }
    void togglePad() {
        cancel();
        if (paused) { paused=false; manual=false; }
        else manual=!manual;
    }
    double next=0;
    void cancel() { taps.clear(); next=0; }
    void pulse(uint32_t bit) { if (taps.size()<32) taps.push_back(bit); }
    void start() { if (title) { title=false; manual=false; pulse(cafe::os::vpad::kPlus); } }
    // Keep the fallback touch layout in sync with actual controller actions.
    // Connection alone must neither dismiss the title nor enable Auto-Gas.
    void observePad(const NFSIOSFrame &pad) {
        using namespace cafe::os::vpad;
        if (pad.presses&kPlus) {
            if (!title) paused=!paused;
            title=false; manual=false;
        } else if ((pad.presses&kMinus) && !paused) {
            title=false; manual=!manual;
        } else if (!menu() && (std::abs(pad.lx)>.15f || pad.zr>.1f || pad.zl>.1f)) title=false;
    }
    void pause() {
        if (title) { start(); return; }
        manual=false;
        paused=!paused;
        cancel();
        pulse(cafe::os::vpad::kPlus);
    }
    void drive(NFSIOSFrame& f,bool autoGas,double now) {
        using namespace cafe::os::vpad;
        if (std::abs(f.lx)>.03 || ((f.buttons|f.presses)&(kZL|kZR))) title=false;
        if (menu()) {
            f.lx=0;
            f.buttons &= ~(kZL|kZR);
            f.presses &= ~(kZL|kZR);
        } else if (autoGas && !title) {
            if ((f.buttons|f.presses)&kZL) { f.buttons &= ~kZR; f.presses &= ~kZR; }
            else f.buttons |= kZR;
        }
        f.zr=!!((f.buttons|f.presses)&kZR);
        f.zl=!!((f.buttons|f.presses)&kZL);
        if (!taps.empty() && now>=next) {
            f.presses |= taps.front(); taps.pop_front(); next=now+.105;
        }
    }
};
struct NFSSwipe {
    double x,y;
    bool moved=false,horizontal=false;
    void move(NFSCockpit &c,double px,double py) {
        using namespace cafe::os::vpad;
        if (horizontal) return;
        double dx=px-x;
        if (!moved && std::abs(dx)>=35 && std::abs(dx)>std::abs(py-y)) {
            c.pulse(dx>0?kRight:kLeft); moved=horizontal=true; return;
        }
        while (std::abs(py-y)>=35) {
            moved=true; c.pulse(py>y?kDown:kUp); y+=py>y?35:-35;
        }
    }
    void finish(NFSCockpit &c,double px,double py) {
        move(c,px,py);
        if (!moved && std::hypot(px-x,py-y)<18) c.pulse(cafe::os::vpad::kRight);
    }
};
