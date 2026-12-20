#pragma once
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

typedef void (^NFSReport)(NSString *);
typedef void (^NFSReady)(id<MTLRenderPipelineState>);
// Asynchronous. Both callbacks are delivered on main.
void nfs_probe_start(id<MTLDevice> device, NFSReport report, NFSReady ready);
