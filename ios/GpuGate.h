#pragma once
#import <Metal/Metal.h>
#import <QuartzCore/CAMetalLayer.h>
// Lifecycle calls are serialized on main. Blocking commits are worker-only.
void nfs_gpu_park();
void nfs_gpu_resume();
// Terminal. Wake workers before joining them. Ordinary resume cannot reopen this gate.
void nfs_gpu_shutdown();
bool nfs_gpu_active();
bool nfs_gpu_try_commit(id<MTLCommandBuffer>, bool teardownDrain = false);
// False means the buffer was never submitted. Do not wait for its completion.
bool nfs_gpu_commit(id<MTLCommandBuffer>);
id<CAMetalDrawable> nfs_gpu_drawable(CAMetalLayer *);
struct NFSGateStats { unsigned long long submitted, parks, scheduled, failures; };
NFSGateStats nfs_gpu_stats();
