#pragma once
#include <cstdlib>
#include <cstddef>

inline size_t nfs_ios_stack_size() {
    const char* s = std::getenv("NFS_IOS_STACK_MIB");
    char* end = nullptr;
    long n = s ? std::strtol(s, &end, 10) : 0;
    return size_t(end && !*end && n >= 4 && n <= 64 ? n : 8) << 20;
}
