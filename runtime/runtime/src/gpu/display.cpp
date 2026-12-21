// The display: a vertical blank every 1/59.94 s, as the Wii U drives the TV
// and GamePad, or, when the window's display refreshes at a multiple of
// 60 Hz, at every 60th of a second of its refreshes (host_vsync). A frame
// whose swap command has executed on the GPU flips at the next vertical
// blank that respects the swap interval. Swap and flip counts and times are
// what GX2GetSwapStatus reports; titles pace their main loops on them.

#include "gpu/gpu.h"
#include "host/thread_name.h"
#include "os/kernel.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>
#if NFS_IOS
#include <dispatch/dispatch.h>
#endif

extern "C" uint64_t cafe_ppc_timebase(void);

namespace cafe::gpu {
namespace {

constexpr auto kRefreshPeriod = std::chrono::nanoseconds(1001000000 / 60); // 59.94 Hz

// All under the kernel lock, so guest waits see consistent values.
uint32_t g_swaps = 0;
uint32_t g_frames_ready = 0;
uint32_t g_flips = 0;
uint64_t g_last_flip = 0;
uint64_t g_last_vsync = 0;
uint64_t g_vsyncs = 0;
uint64_t g_last_flip_vsync = 0;
uint32_t g_swap_interval = 1;

void flip(uint64_t now) {
    ++g_flips;
    g_last_flip = now;
    g_last_flip_vsync = g_vsyncs;
}

#if NFS_IOS
// One UIKit producer. Only the existing display thread takes the guest
// kernel lock. A reset survives even if resume beats the consumer.
static_assert(std::atomic<int>::is_always_lock_free && std::atomic<uint32_t>::is_always_lock_free);
std::atomic<int> g_thermal{0};
constexpr uint32_t kReset = 8;
std::atomic<uint32_t> g_pending{0};
dispatch_semaphore_t g_display_signal = dispatch_semaphore_create(0);
#else
// Steady-clock nanoseconds of the last host_vsync, and the blanks the
// timer gave since (under the kernel lock).
std::atomic<int64_t> g_last_host_vsync{0};
int64_t steady_ns() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

#endif
uint32_t g_timer_vsyncs = 0;

void vsync_locked() {
    const uint64_t now = cafe_ppc_timebase();
    ++g_vsyncs;
    g_last_vsync = now;
    if (g_frames_ready > g_flips && g_vsyncs - g_last_flip_vsync >= std::max<uint32_t>(g_swap_interval, 1)) {
        flip(now);
    }
    os::wake(os::kWaitDisplay);
}

void display_main() {
    cafe_set_thread_name("display");
    track_thread_cpu("display");
#if NFS_IOS
    // Allow one missed link before fallback. Charge timer blanks only to
    // this outage, never to a new scene or the first link after a stop.
    bool tracking = false;
    auto delay = kRefreshPeriod;
    for (;;) {
        const bool signalled = dispatch_semaphore_wait(
            g_display_signal, dispatch_time(DISPATCH_TIME_NOW, delay.count())) == 0;
        os::KernelLock lock(os::kernel_mutex());
        // A timeout racing publication must leave its signal and payload paired.
        if (!signalled && g_pending.load()) continue;
        const uint32_t pending = signalled ? g_pending.exchange(0) : 0;
        if (pending & kReset) {
            tracking = false;
            g_timer_vsyncs = 0;
        }
        const uint32_t count = pending & ~kReset;
        if (count) {
            for (uint32_t i = g_timer_vsyncs; i < count; ++i) vsync_locked();
            g_timer_vsyncs = 0;
            tracking = true;
            delay = kRefreshPeriod * 2;
        } else {
            delay = kRefreshPeriod;
            if (pending & kReset) continue;
            if (tracking) g_timer_vsyncs = std::min(4u, g_timer_vsyncs + 1);
            vsync_locked();
        }
    }
#else
    auto next = std::chrono::steady_clock::now();
    for (;;) {
        next += kRefreshPeriod;
        std::this_thread::sleep_until(next);
        // The host display's blanks stand in while they come.
        if (steady_ns() - g_last_host_vsync.load() < 2 * kRefreshPeriod.count()) {
            next = std::chrono::steady_clock::now();
            continue;
        }
        {
            os::KernelLock lock(os::kernel_mutex());
            if (steady_ns() - g_last_host_vsync.load() >= 2 * kRefreshPeriod.count()) {
                // (At most the blanks a host catch-up reports.)
                g_timer_vsyncs = std::min(g_timer_vsyncs + 1, 4u);
                vsync_locked();
            }
        }
        // Far behind (debugger, suspended process): resynchronise.
        if (std::chrono::steady_clock::now() - next > kRefreshPeriod * 10) next = std::chrono::steady_clock::now();
    }
#endif
}

} // namespace

#if NFS_IOS
void set_ios_thermal_level(int level) {
    g_thermal.store(std::clamp(level, 0, 3), std::memory_order_relaxed);
}
int ios_thermal_level() { return g_thermal.load(std::memory_order_relaxed); }

void host_vsync(uint32_t count) {
    count = std::clamp(count, 1u, 4u);
    uint32_t old = g_pending.load();
    while (!g_pending.compare_exchange_weak(old, (old & kReset) | std::min(4u, (old & ~kReset) + count))) {}
    if (!old) dispatch_semaphore_signal(g_display_signal);
}

void host_vsync_stopped() {
    if (!g_pending.exchange(kReset)) dispatch_semaphore_signal(g_display_signal);
}
#else
void host_vsync(uint32_t count) {
    os::KernelLock lock(os::kernel_mutex());
    g_last_host_vsync.store(steady_ns());
    // Blanks the timer gave while the host's stopped count against these.
    const uint32_t covered = std::min(count, g_timer_vsyncs);
    g_timer_vsyncs -= covered;
    for (uint32_t i = covered; i < count; ++i) vsync_locked();
}

void host_vsync_stopped() {
    // As if the last came a period earlier: the timer's next check gives a
    // blank, at least a period after the host's last.
    g_last_host_vsync.fetch_sub(kRefreshPeriod.count());
}

#endif

void forget_timer_vsyncs() {
    os::KernelLock lock(os::kernel_mutex());
    g_timer_vsyncs = 0;
}

void start_display() {
    std::thread(display_main).detach();
}

SwapStatus swap_status() {
    os::KernelLock lock(os::kernel_mutex());
    return {g_swaps, g_flips, g_last_flip, g_last_vsync};
}

void note_swap_requested() {
    os::KernelLock lock(os::kernel_mutex());
    ++g_swaps;
}

void frame_ready() {
    os::glock::note_frame();
    os::KernelLock lock(os::kernel_mutex());
    ++g_frames_ready;
    // NFS_ADAPTIVE_FLIP=1: a frame that missed its blank (swap interval 2+, the blank it was due at already
    // passed) flips now instead of at the next blank, so a 34 ms frame costs 34 ms, not 50, and the title's
    // next frame starts at once (the console would hold it a whole refresh).
    static const bool adaptive = [] {
        const char* v = std::getenv("NFS_ADAPTIVE_FLIP");
        return v && *v && *v != '0';
    }();
    static uint32_t late = 0, total = 0;
    if (adaptive && g_swap_interval >= 2) {
        ++total;
        if (g_frames_ready > g_flips && g_vsyncs - g_last_flip_vsync >= g_swap_interval) {
            ++late;
            flip(cafe_ppc_timebase());
        }
        if (total >= 600) {
            std::fprintf(stderr, "nfs: adaptive flip: %u of %u frames late, flipped at once\n", late, total);
            late = total = 0;
        }
    }
    static const bool n60_pace = [] {
        const char* v = std::getenv("NFS_N60_PACE");
        const bool on = v && v[0] == '1';
        if (on) std::fprintf(stderr, "nfs: n60_pace: NFS_N60_PACE=1 active (adaptive swap-interval-1 flip)\n");
        return on;
    }();
    static uint64_t n60_late = 0, n60_total = 0;
    if (n60_pace && g_swap_interval == 1) {
        ++n60_total;
        if (g_frames_ready > g_flips && g_vsyncs - g_last_flip_vsync >= 1) {
            ++n60_late;
            flip(cafe_ppc_timebase());
        }
        if (n60_total >= 600) {
            std::fprintf(stderr, "nfs: n60_pace: adaptive-flip %llu of %llu frames late, flipped at once\n",
                         static_cast<unsigned long long>(n60_late), static_cast<unsigned long long>(n60_total));
            n60_late = n60_total = 0;
        }
    }
    if (g_swap_interval == 0) flip(cafe_ppc_timebase());
    os::wake(os::kWaitDisplay);
}

void wait_for_vsync() {
    const bool timed = n60_times_enabled();
    const auto t0 = timed ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
    os::KernelLock lock(os::kernel_mutex());
    const uint64_t target = g_vsyncs + 1;
    os::wait_until(lock, os::kWaitDisplay, [&] { return g_vsyncs >= target; }, os::glock::Site::kGpuWait);
    if (timed) {
        const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::steady_clock::now() - t0).count();
        if (ns > 0) n60_times().vsync_wait_ns.fetch_add(static_cast<uint64_t>(ns), std::memory_order_relaxed);
    }
}

void wait_for_flip() {
    const bool timed = n60_times_enabled();
    const auto t0 = timed ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
    os::KernelLock lock(os::kernel_mutex());
    if (g_flips == g_swaps) return; // nothing pending
    const uint32_t target = g_flips + 1;
    os::wait_until(lock, os::kWaitDisplay, [&] { return g_flips >= target; }, os::glock::Site::kGpuWait);
    if (timed) {
        const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::steady_clock::now() - t0).count();
        if (ns > 0) n60_times().flip_wait_ns.fetch_add(static_cast<uint64_t>(ns), std::memory_order_relaxed);
    }
}

void set_swap_interval(uint32_t interval) {
    os::KernelLock lock(os::kernel_mutex());
    g_swap_interval = interval;
}

uint32_t swap_interval() {
    os::KernelLock lock(os::kernel_mutex());
    return g_swap_interval;
}

} // namespace cafe::gpu
