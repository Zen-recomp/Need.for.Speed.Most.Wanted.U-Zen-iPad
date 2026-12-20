#pragma once
#include <atomic>
#include <chrono>
#include <cstdint>

// One UI writer. Readers see either a running clock or its frozen instant,
// never a new offset paired with an old sample.
namespace nfs::lifecycle {
inline std::atomic<uint64_t> revision{}, frozen{}, excluded{};
inline uint64_t now_ns() {
    using namespace std::chrono;
    return duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
}
inline uint64_t active_ns() {
    for (;;) {
        auto v=revision.load();
        if (v&1) continue;
        auto t=frozen.load();
        auto result=(t?t:now_ns())-excluded.load();
        if (v==revision.load()) return result;
    }
}
inline void pause(bool stop) {
    if (bool(frozen.load())==stop) return;
    revision.fetch_add(1);
    auto t=now_ns();
    if (!stop) excluded.fetch_add(t-frozen.load());
    frozen.store(stop?t:0);
    revision.fetch_add(1);
    if (!stop) frozen.notify_all();
}
inline void wait() {
    while (auto t=frozen.load()) frozen.wait(t);
}
}
