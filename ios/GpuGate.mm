#include "GpuGate.h"
#include <condition_variable>
#include <mutex>
#include <vector>

namespace {
std::mutex gateMutex;
std::condition_variable wake;
bool gateOpen = true;
bool shuttingDown = false;
unsigned long long generation;
NFSGateStats counters{};
struct Tail {
    id<MTLCommandQueue> queue;
    id<MTLCommandBuffer> buffer;
    bool needsScheduleCheck = true;
};
std::vector<Tail> tails;

// Serialize admission and actual commit, never drawable acquisition or GPU waits.
void submit(id<MTLCommandBuffer> b) {
    [b commit];
    ++counters.submitted;
    for (auto& t : tails) {
        if (t.queue == b.commandQueue) { t.buffer = b; t.needsScheduleCheck = true; return; }
    }
    tails.push_back({b.commandQueue, b});
}
}
bool nfs_gpu_active() { std::lock_guard guard(gateMutex); return gateOpen && !shuttingDown; }
NFSGateStats nfs_gpu_stats() { std::lock_guard guard(gateMutex); return counters; }
bool nfs_gpu_try_commit(id<MTLCommandBuffer> b, bool teardownDrain) {
    std::lock_guard guard(gateMutex);
    if (!gateOpen || !b || (shuttingDown && !teardownDrain)) return false;
    submit(b);
    return true;
}
bool nfs_gpu_commit(id<MTLCommandBuffer> b) {
    if (!b) return false;
    std::unique_lock guard(gateMutex);
    wake.wait(guard, [] { return gateOpen || shuttingDown; });
    if (shuttingDown) return false;
    submit(b);
    return true;
}
id<CAMetalDrawable> nfs_gpu_drawable(CAMetalLayer *layer) {
    unsigned long long before;
    {
        std::lock_guard guard(gateMutex);
        if (!gateOpen || shuttingDown) return nil;
        before = generation;
    }
    id<CAMetalDrawable> d = [layer nextDrawable];
    std::lock_guard guard(gateMutex);
    return gateOpen && !shuttingDown && before == generation ? d : nil;
}
void nfs_gpu_park() {
    std::vector<Tail> pending;
    {
        std::lock_guard guard(gateMutex);
        if (!gateOpen) return;
        gateOpen = false;
        ++generation;
        ++counters.parks;
        // Retain already submitted tails across park. Their completion handlers
        // may still reference renderer storage if destruction precedes resume.
        for (auto& t : tails) {
            if (!t.needsScheduleCheck) continue;
            pending.push_back(t);
            t.needsScheduleCheck = false;
        }
    }
    for (auto& t : pending) {
        [t.buffer waitUntilScheduled];
        const auto state = t.buffer.status;
        std::lock_guard guard(gateMutex);
        if (state == MTLCommandBufferStatusScheduled || state == MTLCommandBufferStatusCompleted)
            ++counters.scheduled;
        else ++counters.failures;
    }
}
void nfs_gpu_resume() {
    {
        std::lock_guard guard(gateMutex);
        if (shuttingDown) return;
        gateOpen = true;
    }
    wake.notify_all();
}
void nfs_gpu_shutdown() {
    std::vector<Tail> pending;
    {
        std::lock_guard guard(gateMutex);
        if (shuttingDown) return;
        shuttingDown = true;
        ++generation;
        pending = tails;
    }
    wake.notify_all();
    // No new background work. Only finish callbacks on previously committed buffers.
    for (auto& t : pending) [t.buffer waitUntilCompleted];
}
