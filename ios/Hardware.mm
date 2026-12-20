#import "Hardware.h"
#import "GpuGate.h"
#import "Stack.h"
#import <MetalFX/MetalFX.h>
#import <mach/mach.h>
#import <mach-o/loader.h>
#import <os/proc.h>
#include <sys/mman.h>
#include <pthread.h>
#include <cerrno>
#include <cstring>
#include <vector>
#include <algorithm>
#include <shaderc/shaderc.h>
#include <spirv_cross/spirv_cross_c.h>

namespace {
constexpr size_t MiB = 1ull << 20;
struct Job {
    id<MTLDevice> device;
    NFSReport report;
    id<MTLRenderPipelineState> pipeline;
};
void logLine(Job& job, NSString *s) {
    NSLog(@"NFS probe %@",s);
    NFSReport report = job.report;
    dispatch_async(dispatch_get_main_queue(), ^{ report(s); });
}
void memory(Job& job, NSString *stage) {
    task_vm_info_data_t vm{};
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    auto kr = task_info(mach_task_self(), TASK_VM_INFO, reinterpret_cast<task_info_t>(&vm), &count);
    logLine(job,[NSString stringWithFormat:@"%@ available=%llu footprint=%llu task_info=%d",stage,
        (unsigned long long)os_proc_available_memory(),(unsigned long long)vm.phys_footprint,kr]);
}

// Read only the current app's signed XML entitlements, without private iOS APIs.
// Xcode device app is a thin arm64 Mach-O. Unavailable/DER-only means unknown.
NSDictionary *signedKeys() {
    NSData *file = [NSData dataWithContentsOfFile:NSBundle.mainBundle.executablePath
        options:NSDataReadingMappedIfSafe error:nil];
    if (file.length < sizeof(mach_header_64)) return nil;
    const auto *p = static_cast<const uint8_t *>(file.bytes);
    mach_header_64 h; memcpy(&h,p,sizeof h);
    if (h.magic != MH_MAGIC_64 || h.sizeofcmds > file.length-sizeof h) return nil;
    size_t off=sizeof h, end=off+h.sizeofcmds;
    for (uint32_t i=0;i<h.ncmds;i++) {
        if (end-off<sizeof(load_command)) return nil;
        load_command cmd; memcpy(&cmd,p+off,sizeof cmd);
        if (cmd.cmdsize<sizeof cmd || cmd.cmdsize>end-off) return nil;
        if (cmd.cmd==LC_CODE_SIGNATURE && cmd.cmdsize>=sizeof(linkedit_data_command)) {
            linkedit_data_command sig; memcpy(&sig,p+off,sizeof sig);
            if (sig.dataoff>file.length || sig.datasize>file.length-sig.dataoff || sig.datasize<12) return nil;
            auto be=[&](size_t a) { uint32_t x; memcpy(&x,p+sig.dataoff+a,4); return __builtin_bswap32(x); };
            if (be(0)!=0xfade0cc0 || be(4)>sig.datasize || be(4)<12 || be(8)>(be(4)-12)/8) return nil;
            for (size_t j=0;j<be(8);++j) {
                if (be(12+j*8)!=5) continue;
                size_t a=be(16+j*8);
                if (a>be(4)-8 || be(a)!=0xfade7171 || be(a+4)<8 || be(a+4)>be(4)-a) return nil;
                NSData *xml=[file subdataWithRange:NSMakeRange(sig.dataoff+a+8,be(a+4)-8)];
                id keys=[NSPropertyListSerialization propertyListWithData:xml options:0 format:nullptr error:nil];
                return [keys isKindOfClass:NSDictionary.class] ? keys : nil;
            }
            return nil;
        }
        off+=cmd.cmdsize;
    }
    return nil;
}

uint8_t *reserve(Job& job) {
    constexpr size_t span=4ull<<30, guard=65536, align=2*MiB, total=span+guard+align;
    int flags=MAP_PRIVATE | MAP_ANON;
#ifdef MAP_NORESERVE
    flags |= MAP_NORESERVE;
#endif
    errno=0;
    void *raw=mmap(nullptr,total,PROT_NONE,flags,-1,0);
    int e=errno;
    logLine(job,[NSString stringWithFormat:@"mmap(%zu)=%p errno=%d vm_page_size=%u",total,raw,e,(unsigned)vm_page_size]);
    if (raw==MAP_FAILED) return nullptr;
    uintptr_t a=(uintptr_t(raw)+align-1)&~(align-1);
    auto *base=reinterpret_cast<uint8_t*>(a);
    size_t prefix=a-uintptr_t(raw);
    errno=0;
    if ((prefix && munmap(raw,prefix)) || munmap(base+span+guard,align-prefix) ||
        mprotect(base,span,PROT_READ|PROT_WRITE)) {
        int err=errno;
        logLine(job,[NSString stringWithFormat:@"FAIL trim/mprotect errno=%d",err]);
        return nullptr;
    }
    volatile uint8_t *v=base;
    v[0]=25; v[span-1]=72;
    if (v[0]!=25 || v[span-1]!=72) return nullptr;
    logLine(job,[NSString stringWithFormat:@"PASS RW span=%zu base=%p guard=%zu",span,base,guard]);
    return base;
}

struct Region { id<MTLBuffer> b; };
std::vector<Region> resident; // Probe lifetime matches the mapping.
enum class Result { OK, CannotMap, ReadError };
Result checkRegion(Job& job, id<MTLCommandQueue> q, uint8_t *base, size_t off, size_t n) {
    auto dev=job.device;
    auto *ptr=base+off;
    NSString *label=[NSString stringWithFormat:@"0x%zx %zu MiB",off,n/MiB];
    if (n>dev.maxBufferLength || uintptr_t(ptr)%vm_page_size || n%vm_page_size) {
        logLine(job,[label stringByAppendingString:@" exceeds limit / unaligned"]);
        return Result::CannotMap;
    }
    auto options=MTLResourceOptions(MTLResourceStorageModeShared | MTLResourceHazardTrackingModeUntracked);
    id<MTLBuffer> b=[dev newBufferWithBytesNoCopy:ptr length:n options:options deallocator:nil];
    if (!b || !b.gpuAddress || b.contents!=ptr) {
        logLine(job,[label stringByAppendingString:@" FAIL no-copy"]); return Result::CannotMap;
    }
    resident.push_back({b});
    uint32_t values[2]={0x51ab0000u ^ uint32_t(off), 0xf5ed0000u ^ uint32_t(n)};
    memcpy(ptr,values,4); memcpy(ptr+n-4,values+1,4);
    id<MTLBuffer> out=[dev newBufferWithLength:8 options:MTLResourceStorageModeShared];
    id<MTLCommandBuffer> cb=[q commandBuffer];
    id<MTLBlitCommandEncoder> enc=[cb blitCommandEncoder];
    if (!out || !enc) { logLine(job,@"FAIL blit allocation"); return Result::ReadError; }
    [enc copyFromBuffer:b sourceOffset:0 toBuffer:out destinationOffset:0 size:4];
    [enc copyFromBuffer:b sourceOffset:n-4 toBuffer:out destinationOffset:4 size:4];
    [enc endEncoding];
    if (!nfs_gpu_commit(cb)) return Result::ReadError;
    [cb waitUntilCompleted];
    bool ok=cb.status==MTLCommandBufferStatusCompleted && !memcmp(out.contents,values,8);
    logLine(job,[NSString stringWithFormat:@"%@ gpu=0x%llx readback %@ %@", label,
        (unsigned long long)b.gpuAddress,ok?@"PASS":@"FAIL",cb.error.localizedDescription ?: @""]);
    return ok ? Result::OK : Result::ReadError;
}

void probeMemory(Job& job) {
    NSDictionary *keys=signedKeys();
    auto entitlement=[&](NSString *k) -> NSString* {
        if (!keys) return @"unknown";
        return [keys[[@"com.apple.developer.kernel." stringByAppendingString:k]] boolValue] ? @"yes" : @"no";
    };
    logLine(job,[NSString stringWithFormat:@"RAM=%llu signed extendedVA=%@ increasedLimit=%@",
        (unsigned long long)NSProcessInfo.processInfo.physicalMemory,entitlement(@"extended-virtual-addressing"),
        entitlement(@"increased-memory-limit")]);
    memory(job,@"start");
    auto dev=job.device;
    if (dev) logLine(job,[NSString stringWithFormat:@"%@ maxBufferLength=%zu BC=%d spatial=%d",
        dev.name,(size_t)dev.maxBufferLength,dev.supportsBCTextureCompression,
        [MTLFXSpatialScalerDescriptor supportsDevice:dev]]);
    auto *base=reserve(job);
    memory(job,@"reserved");
    if (!dev) { logLine(job,@"FAIL no Metal device"); return; }
    id<MTLCommandQueue> q=[dev newCommandQueue];
    if (!base) {
        logLine(job,@"4 GiB contiguous failed (expected on free Apple ID) • probing max VA & split regions");
        int flags=MAP_PRIVATE | MAP_ANON;
#ifdef MAP_NORESERVE
        flags |= MAP_NORESERVE;
#endif
        for (size_t mb : {3584ul, 3072ul, 2560ul, 2048ul, 1536ul, 1024ul}) {
            void *p=mmap(nullptr,mb*MiB,PROT_NONE,flags,-1,0);
            if (p!=MAP_FAILED) {
                logLine(job,[NSString stringWithFormat:@"PASS max contiguous mmap=%zu MiB (%p)",mb,p]);
                munmap(p,mb*MiB);
                break;
            }
            logLine(job,[NSString stringWithFormat:@"mmap(%zu MiB) failed errno=%d",mb,errno]);
        }
        // Test whether standalone 1 GiB MEM2 + 32 MiB MEM1 succeed without 4 GiB span
        void *m2=mmap(nullptr,1024*MiB,PROT_READ|PROT_WRITE,flags,-1,0);
        void *m1=mmap(nullptr,32*MiB,PROT_READ|PROT_WRITE,flags,-1,0);
        if (m2!=MAP_FAILED && m1!=MAP_FAILED) {
            auto rm2=checkRegion(job,q,static_cast<uint8_t*>(m2),0,1024*MiB);
            auto rm1=checkRegion(job,q,static_cast<uint8_t*>(m1),0,32*MiB);
            logLine(job,(rm2==Result::OK && rm1==Result::OK)
                ? @"PASS standalone MEM2 (1 GiB) + MEM1 (32 MiB) no-copy"
                : @"FAIL standalone MEM2/MEM1 no-copy");
        } else {
            logLine(job,[NSString stringWithFormat:@"FAIL standalone mmap m2=%p m1=%p errno=%d",m2,m1,errno]);
            if (m2!=MAP_FAILED) munmap(m2,1024*MiB);
            if (m1!=MAP_FAILED) munmap(m1,32*MiB);
        }
        memory(job,@"fallback");
        return;
    }
    auto r=checkRegion(job,q,base,0x10000000,1024*MiB);
    if (r==Result::CannotMap) {
        logLine(job,@"Diagnostic only • MEM2 needs split-descriptor staging");
        for (size_t i=0;i<4;i++)
            if (checkRegion(job,q,base,0x10000000+i*256*MiB,256*MiB)!=Result::OK) break;
    }
    auto r1=checkRegion(job,q,base,0xf4000000,32*MiB);
    logLine(job,(r==Result::OK && r1==Result::OK) ? @"PASS native MEM2 + MEM1" : @"FAIL native mapping");
    memory(job,@"mapped");
}
id<MTLFunction> translate(Job& job, bool vertex) {
    const char *glsl=vertex ?
        "#version 450\nvoid main(){vec2 p[3]=vec2[3](vec2(-.6,-.65),vec2(.6,-.65),vec2(0,.75));"
        "gl_Position=vec4(p[gl_VertexIndex],0,1);}" :
        "#version 450\nlayout(location=0) out vec4 c; void main(){c=vec4(.1,.85,.55,1.);}";
    shaderc_compiler_t compiler=shaderc_compiler_initialize();
    if (!compiler) { logLine(job,@"FAIL shaderc init"); return nil; }
    shaderc_compile_options_t scOpts=shaderc_compile_options_initialize();
    if (!scOpts) {
        shaderc_compiler_release(compiler);
        logLine(job,@"FAIL shaderc options");
        return nil;
    }
    shaderc_compile_options_set_target_env(scOpts,shaderc_target_env_vulkan,shaderc_env_version_vulkan_1_3);
    shaderc_compile_options_set_optimization_level(scOpts,shaderc_optimization_level_performance);
    auto result=shaderc_compile_into_spv(compiler,glsl,strlen(glsl),
        vertex?shaderc_vertex_shader:shaderc_fragment_shader,"probe","main",scOpts);
    shaderc_compile_options_release(scOpts);
    shaderc_compiler_release(compiler);
    if (!result || shaderc_result_get_compilation_status(result)!=shaderc_compilation_status_success) {
        logLine(job,[NSString stringWithFormat:@"FAIL shaderc %s", result?shaderc_result_get_error_message(result):"nil"]);
        if (result) shaderc_result_release(result);
        return nil;
    }
    spvc_context ctx{};
    spvc_parsed_ir ir{};
    spvc_compiler spv{};
    spvc_compiler_options opts{};
    const char *source=nullptr;
    bool ok=spvc_context_create(&ctx)==SPVC_SUCCESS &&
        spvc_context_parse_spirv(ctx,reinterpret_cast<const SpvId*>(shaderc_result_get_bytes(result)),
                                 shaderc_result_get_length(result)/4,&ir)==SPVC_SUCCESS &&
        spvc_context_create_compiler(ctx,SPVC_BACKEND_MSL,ir,SPVC_CAPTURE_MODE_TAKE_OWNERSHIP,&spv)==SPVC_SUCCESS &&
        spvc_compiler_create_compiler_options(spv,&opts)==SPVC_SUCCESS &&
        spvc_compiler_options_set_uint(opts,SPVC_COMPILER_OPTION_MSL_PLATFORM,SPVC_MSL_PLATFORM_IOS)==SPVC_SUCCESS &&
        spvc_compiler_options_set_uint(opts,SPVC_COMPILER_OPTION_MSL_VERSION,SPVC_MAKE_MSL_VERSION(3,1,0))==SPVC_SUCCESS &&
        spvc_compiler_install_compiler_options(spv,opts)==SPVC_SUCCESS &&
        spvc_compiler_compile(spv,&source)==SPVC_SUCCESS && source;
    shaderc_result_release(result);
    NSString *msl=ok ? [NSString stringWithUTF8String:source] : nil;
    if (!msl) logLine(job,[NSString stringWithFormat:@"FAIL SPIRV-Cross %s",
        ctx?spvc_context_get_last_error_string(ctx):"init"]);
    if (ctx) spvc_context_destroy(ctx);
    if (!msl) return nil;
    MTLCompileOptions *options=[MTLCompileOptions new];
    options.languageVersion=MTLLanguageVersion3_1;
    NSError *err=nil;
    id<MTLLibrary> lib=[job.device newLibraryWithSource:msl options:options error:&err];
    if (!lib || lib.functionNames.count!=1) {
        logLine(job,[NSString stringWithFormat:@"FAIL Metal library %@",err]); return nil;
    }
    return [lib newFunctionWithName:lib.functionNames.firstObject];
}
void probeTriangle(Job& job) {
    MTLRenderPipelineDescriptor *desc=[MTLRenderPipelineDescriptor new];
    desc.vertexFunction=translate(job,true);
    desc.fragmentFunction=translate(job,false);
    if (!desc.vertexFunction || !desc.fragmentFunction) return;
    desc.colorAttachments[0].pixelFormat=MTLPixelFormatBGRA8Unorm;
    NSError *err=nil;
    auto pso=[job.device newRenderPipelineStateWithDescriptor:desc error:&err];
    if (!pso) { logLine(job,[NSString stringWithFormat:@"FAIL PSO %@",err]); return; }
    auto td=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
        width:32 height:32 mipmapped:NO];
    td.storageMode=MTLStorageModeShared;
    td.usage=MTLTextureUsageRenderTarget;
    auto target=[job.device newTextureWithDescriptor:td];
    auto queue=[job.device newCommandQueue];
    auto cb=[queue commandBuffer];
    if (!target || !cb) { logLine(job,@"FAIL target/queue"); return; }
    auto pass=[MTLRenderPassDescriptor renderPassDescriptor];
    pass.colorAttachments[0].texture=target;
    pass.colorAttachments[0].loadAction=MTLLoadActionClear;
    pass.colorAttachments[0].clearColor=MTLClearColorMake(0,0,0,1);
    pass.colorAttachments[0].storeAction=MTLStoreActionStore;
    auto enc=[cb renderCommandEncoderWithDescriptor:pass];
    if (!enc) { logLine(job,@"FAIL triangle encoder"); return; }
    [enc setRenderPipelineState:pso];
    [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [enc endEncoding];
    if (!nfs_gpu_commit(cb)) return;
    [cb waitUntilCompleted];
    if (cb.status!=MTLCommandBufferStatusCompleted) {
        logLine(job,[NSString stringWithFormat:@"FAIL triangle %@",cb.error]); return;
    }
    uint8_t pixel[4]{}, corner[4]{};
    [target getBytes:pixel bytesPerRow:4 fromRegion:MTLRegionMake2D(16,16,1,1) mipmapLevel:0];
    [target getBytes:corner bytesPerRow:4 fromRegion:MTLRegionMake2D(0,0,1,1) mipmapLevel:0];
    if (pixel[1]<210 || pixel[1]>222 || pixel[2]>30 || pixel[0]<135 || pixel[0]>145 ||
        corner[0] || corner[1] || corner[2]) { logLine(job,@"FAIL triangle readback"); return; }
    job.pipeline=pso;
    logLine(job,@"PASS GLSL → SPIR-V → iOS MSL 3.1 → triangle + pixel check");
}
void *worker(void *p) {
    @autoreleasepool {
        auto& job=*static_cast<Job *>(p);
        probeMemory(job);
        if (job.device) probeTriangle(job);
        memory(job,@"compiled");
    }
    return nullptr;
}
bool run(Job& job) {
    // Paint an explicitly allocated pthread stack. Inspect only after join.
    // No writes to another thread's live stack. Keep one inaccessible low guard.
    const size_t n=nfs_ios_stack_size(), page=vm_page_size;
    void *raw=mmap(nullptr,n+page,PROT_NONE,MAP_PRIVATE|MAP_ANON,-1,0);
    if (raw==MAP_FAILED) { logLine(job,@"FAIL stack reservation"); return false; }
    auto *stack=static_cast<unsigned char*>(raw)+page;
    if (mprotect(stack,n,PROT_READ|PROT_WRITE)) {
        munmap(raw,n+page); logLine(job,@"FAIL stack protection"); return false;
    }
    memset(stack,0xa5,n);
    pthread_attr_t attr;
    pthread_t thread{};
    int rc=pthread_attr_init(&attr);
    if (!rc) {
        rc=pthread_attr_setstack(&attr,stack,n);
        if (!rc) rc=pthread_create(&thread,&attr,worker,&job);
        pthread_attr_destroy(&attr);
    }
    if (rc) {
        logLine(job,[NSString stringWithFormat:@"FAIL pthread stack/create %d • using dispatch stack",rc]);
        worker(&job);
    } else {
        if (pthread_join(thread,nullptr)) {
            // Do not free memory still possibly owned by the worker.
            logLine(job,@"FAIL pthread join"); return false;
        }
        size_t untouched=0;
        while (untouched<n && stack[untouched]==0xa5) ++untouched;
        logLine(job,[NSString stringWithFormat:@"probe stack high-water ≈%zu/%zu bytes",n-untouched,n]);
    }
    munmap(raw,n+page);
    return true;
}
} // namespace
void nfs_probe_start(id<MTLDevice> dev, NFSReport report, NFSReady ready) {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        @autoreleasepool {
            // The address span and buffers live for the process. A reconnected
            // scene reuses the result rather than reserving another 4 GiB.
            static id<MTLRenderPipelineState> pso;
            static dispatch_once_t once;
            dispatch_once(&once, ^{
                static Job job{dev,report,nil};
                if (run(job)) pso=job.pipeline;
                job.report=nil;
            });
            dispatch_async(dispatch_get_main_queue(), ^{ ready(pso); });
        }
    });
}
