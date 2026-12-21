#import <GameController/GameController.h>
#import "LauncherView.h"
#import "Settings.h"
#import "AudioSession.h"
#import "GpuGate.h"
#include "Controls.h"
#include "Stack.h"
#include "Lifecycle.h"
#include "cafe/input.h"
#include "cafe/vfs.h"
#include "host/window.h"
#include "gpu/gpu.h"
#include <algorithm>
#include <pthread.h>
#include <string>
#include <cstdio>
#include <cmath>

int cafe_ios_run_game(const char *);
namespace {
bool playing,background;
void updateScreen(UIWindow *window) {
    NSInteger hz=window.windowScene.screen.maximumFramesPerSecond;
    if (hz<=0) hz=UIScreen.mainScreen.maximumFramesPerSecond;
    cafe::host::ios_set_refresh_rate(hz>0 ? float(hz) : 60.f);
}
std::atomic<int> result{0};
#if NFS_IOS_SHELL
CAMetalLayer *layer;
id<MTLCommandQueue> queue;
UILabel *readout;
void showInput(const NFSIOSFrame& f) {
    using namespace cafe::os::vpad;
    static NSString *last=@"Tap or swipe EasyDrive at top left";
    static unsigned steps;
    static uint32_t held=~0u;
    static int steer,zl,zr;
    int x=(int)std::round(f.lx*100),l=(int)std::round(f.zl*100),r=(int)std::round(f.zr*100);
    if (f.presses) {
        NSString *key=f.presses&kUp?@"↑":f.presses&kDown?@"↓":f.presses&kLeft?@"← Back":
            f.presses&kRight?@"→ Select":f.presses&kPlus?@"+ Start / Pause":
            f.presses&kMinus?@"− Map":f.presses&kX?@"X  Switch car":f.presses&kY?@"Y  Camera":
            f.presses&kA?@"A  Drift / Confirm":f.presses&kB?@"B  Nitro / Back":
            f.presses&kL?@"L  Look back":f.presses&kR?@"R  Track / Horn":
            f.presses&kZR?@"ZR  Gas":f.presses&kZL?@"ZL  Brake":
            [NSString stringWithFormat:@"VPAD %04X",f.presses];
        last=[NSString stringWithFormat:@"%u   %@",++steps,key];
    }
    if (f.presses || held!=f.buttons || steer!=x || zl!=l || zr!=r) {
        held=f.buttons; steer=x; zl=l; zr=r;
        readout.text=[NSString stringWithFormat:@"CONTROLS LAB\n%@\nSteer %+.2f    ZL %.2f    ZR %.2f\nHeld %04X",
            last,f.lx,f.zl,f.zr,f.buttons];
    }
    id<CAMetalDrawable> d=nfs_gpu_drawable(layer);
    if (!d) return;
    MTLRenderPassDescriptor *pass=[MTLRenderPassDescriptor renderPassDescriptor];
    auto a=pass.colorAttachments[0];
    a.texture=d.texture; a.loadAction=MTLLoadActionClear; a.storeAction=MTLStoreActionStore;
    a.clearColor=MTLClearColorMake(.022+.09*f.zl,.055+.07*f.zr,.1+.05*f.lx,1);
    id<MTLCommandBuffer> b=[queue commandBuffer];
    [[b renderCommandEncoderWithDescriptor:pass] endEncoding];
    [b presentDrawable:d];
    nfs_gpu_try_commit(b);
}
#else
std::string game;
CFTimeInterval lastTimestamp=0;
CFTimeInterval sessionStart=0;
id thermalObserver;
void reportThermal() {
    const int level=std::clamp(int(NSProcessInfo.processInfo.thermalState),0,3);
    cafe::gpu::set_ios_thermal_level(level);
    constexpr const char *states[]={"Nominal","Fair","Serious","Critical"};
    fprintf(stderr,"nfs: ios_thermal: t=%.0fs state=%s\n",CACurrentMediaTime()-sessionStart,states[level]);
}
void startThermal() {
    sessionStart=CACurrentMediaTime();
    thermalObserver=[NSNotificationCenter.defaultCenter
        addObserverForName:NSProcessInfoThermalStateDidChangeNotification object:nil
        queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *) { reportThermal(); }];
    reportThermal();
}
void *runGame(void *) {
    @autoreleasepool { result.store(cafe_ios_run_game(game.c_str())==0?1:-1); }
    return nullptr;
}
#endif

void setBackground(bool stop) {
    if (!playing || background==stop) return;
    background=stop;
#if !NFS_IOS_SHELL
    lastTimestamp=0;
    if (stop) cafe::gpu::host_vsync_stopped();
#endif
    if (stop) {
        nfs::lifecycle::pause(true);
        nfs_ios_set_active(false);
        NFSIOSFrame neutral{};
        nfs_ios_snapshot(&neutral);
        cafe::os::set_ios_gamepad_state({},0,0,0,neutral.epoch);
        NFSAudioActive(false);
        if (auto rc=cafe::vfs::flush_dirty_saves()) fprintf(stderr,"Save flush failed (%d)\n",int(rc));
        fflush(stderr);
    } else {
        NFSAudioActive(true);
        nfs_ios_set_active(true);
        nfs::lifecycle::pause(false);
    }
}
// GameController axes already have positive Y up. Preserve trigger travel
// independently of the digital VPAD threshold.
NFSIOSFrame pollInput() {
    using namespace cafe::os::vpad;
    GCController *pad=GCController.current;
    if (!pad.extendedGamepad && !pad.microGamepad) {
        for (GCController *candidate in GCController.controllers) {
            if (candidate.extendedGamepad || candidate.microGamepad) { pad=candidate; break; }
        }
    }
    GCExtendedGamepad *extended=pad.extendedGamepad;
    GCMicroGamepad *micro=pad.microGamepad;
    if (!extended && !micro) pad=nil;
    static GCController *previous;
    static uint32_t held;
    if (previous!=pad) {
        if (previous) nfs_ios_set_gamepad_connected(0);
        nfs_ios_set_gamepad_connected(pad!=nil);
        previous=pad;
        held=0;
    }
    NFSIOSFrame f{};
    nfs_ios_snapshot(&f);
    if (pad) {
        auto button=[&](GCControllerButtonInput *input,uint32_t bit){
            if (input.isPressed) f.buttons|=bit;
        };
        GCControllerDirectionPad *d=extended?extended.dpad:micro.dpad;
        button(d.up,kUp); button(d.down,kDown); button(d.left,kLeft); button(d.right,kRight);
        // Same physical A/B and X/Y assignment as the NFS_SWAP_AB preset.
        if (extended) {
            button(extended.buttonA,kA); button(extended.buttonB,kB);
            button(extended.buttonX,kX); button(extended.buttonY,kY);
            button(extended.buttonMenu,kPlus); button(extended.buttonOptions,kMinus);
            button(extended.leftShoulder,kL); button(extended.rightShoulder,kR);
            button(extended.leftThumbstickButton,kStickL); button(extended.rightThumbstickButton,kStickR);
            f.lx=extended.leftThumbstick.xAxis.value;
            f.ly=extended.leftThumbstick.yAxis.value;
            f.rx=extended.rightThumbstick.xAxis.value;
            f.ry=extended.rightThumbstick.yAxis.value;
            f.zl=extended.leftTrigger.value; f.zr=extended.rightTrigger.value;
            if (f.zl>.5f) f.buttons|=kZL;
            if (f.zr>.5f) f.buttons|=kZR;
        } else {
            button(micro.buttonMenu,kPlus);
            button(micro.buttonA,kA); button(micro.buttonX,kB);
            f.lx=d.xAxis.value; f.ly=d.yAxis.value;
        }
        // Synthetic touch edges force full triggers in VPADRead. The pad
        // supplies live analog values, so latch only its non-trigger edges.
        f.presses=f.buttons & ~held & ~(kZL|kZR);
        held=f.buttons;
        nfs_ios_observe_gamepad(&f);
    }
    cafe::os::set_ios_gamepad_state({f.buttons,f.lx,f.ly,f.rx,f.ry},f.zl,f.zr,f.presses,f.epoch);
    return f;
}
} // namespace

@interface Canvas : UIView
@end
@implementation Canvas
+ (Class)layerClass { return CAMetalLayer.class; }
- (void)layoutSubviews {
    [super layoutSubviews];
    if (!self.window || CGRectIsEmpty(self.bounds)) return;
    updateScreen(self.window);
    CGFloat scale=self.window.screen.scale;
    CAMetalLayer *metal=(CAMetalLayer *)self.layer;
    metal.contentsScale=scale;
    const CGSize pixels=CGSizeMake(round(self.bounds.size.width*scale),round(self.bounds.size.height*scale));
    // After startup only the renderer chooses the capped drawable size.
#if !NFS_IOS_SHELL
    if (!playing)
#endif
        metal.drawableSize=pixels;
    cafe::host::ios_resize((uint32_t)pixels.width,(uint32_t)pixels.height);
}
@end

@interface NFSGameViewController : UIViewController
- (NSString *)startInWindow:(UIWindow *)window archive:(NSURL *)url;
- (void)active:(BOOL)active;
- (void)shutdown;
@end
@implementation NFSGameViewController {
    CADisplayLink *display;
}
- (void)loadView { self.view=[Canvas new]; }
- (BOOL)prefersStatusBarHidden { return YES; }
- (NSString *)startInWindow:(UIWindow *)window archive:(NSURL *)url {
    updateScreen(window);
    CAMetalLayer *metal=(CAMetalLayer *)self.view.layer;
    metal.device=MTLCreateSystemDefaultDevice();
    if (!metal.device) return @"Metal unavailable.";
    metal.pixelFormat=MTLPixelFormatBGRA8Unorm;
    [self.view setNeedsLayout];
    [self.view layoutIfNeeded];
    if (!self.view.window || !metal.drawableSize.width || !metal.drawableSize.height)
        return @"No drawable area. Tap PLAY to retry.";
#if NFS_IOS_SHELL
    layer=metal;
    queue=[metal.device newCommandQueue];
    if (!queue) return @"Cannot create Metal queue.";
    readout=NFSText(@"CONTROLS LAB",19,YES);
    readout.textAlignment=NSTextAlignmentCenter;
    readout.frame=self.view.bounds;
    readout.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
    [self.view addSubview:readout];
#endif
    if (nfs_ios_attach((__bridge void *)window)) return @"Cannot attach controls.";
    cafe::host::ios_bind_layer((__bridge void *)metal,(uint32_t)metal.drawableSize.width,(uint32_t)metal.drawableSize.height);
    if (!cafe::host::open_window("NFS iPad")) return @"Display unavailable.";
    NFSAudioStart();
#if !NFS_IOS_SHELL
    lastTimestamp=0;
    startThermal();
    game=url.fileSystemRepresentation;
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr,nfs_ios_stack_size());
    pthread_attr_setdetachstate(&attr,PTHREAD_CREATE_DETACHED);
    pthread_t worker;
    int failure=pthread_create(&worker,&attr,runGame,nullptr);
    pthread_attr_destroy(&attr);
    if (failure) return @"Cannot start the game worker.";
#endif
    playing=true;
    display=[CADisplayLink displayLinkWithTarget:self selector:@selector(frame:)];
    display.preferredFrameRateRange=CAFrameRateRangeMake(60,60,60);
    [display addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    [self active:window.windowScene.activationState==UISceneActivationStateForegroundActive];
    return nil;
}
- (void)frame:(CADisplayLink *)link {
    if (background || !playing) return;
    auto f=pollInput();
#if NFS_IOS_SHELL
    showInput(f);
#else
    if (!result.load()) {
        const double target=link.targetTimestamp;
        const double ticks=lastTimestamp>0 ? (target-lastTimestamp)*60.0 : 1.0;
        lastTimestamp=target;
        cafe::gpu::host_vsync(uint32_t(std::clamp(std::round(ticks),1.0,4.0)));
    } else {
        [self active:NO];
        UILabel *message=NFSText(@"Game session ended. Relaunch to start again.",20,YES);
        message.frame=self.view.bounds;
        message.textAlignment=NSTextAlignmentCenter;
        [self.view addSubview:message];
    }
#endif
}
- (void)active:(BOOL)active {
    if (!playing || (active && result.load())) return;
    if (active) updateScreen(self.view.window);
    display.paused=!active;
    setBackground(!active);
}
- (void)shutdown {
    [self active:NO];
    [display invalidate]; display=nil;
#if !NFS_IOS_SHELL
    lastTimestamp=0;
    cafe::gpu::host_vsync_stopped();
    if (thermalObserver) [NSNotificationCenter.defaultCenter removeObserver:thermalObserver];
    thermalObserver=nil;
#endif
    playing=false;
    nfs_ios_detach();
    NFSAudioStop();
    cafe::host::ios_bind_layer(nullptr,0,0);
}
@end

// A disconnected scene may reconnect to this process. Keep the guest's
// single view/layer alive and parked instead of creating a second worker.
static NFSGameViewController *sessionController;
@interface NFSScene : UIResponder<UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation NFSScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    NFSPrepare();
    self.window=[[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    __weak UIWindow *weakWindow=self.window;
    self.window.rootViewController=sessionController ?: NFSCreateLauncher(^NSString *(NSURL *archive){
        UIWindow *window=weakWindow;
        if (!window || sessionController) return @"Scene unavailable.";
        UIViewController *launcher=window.rootViewController;
        NFSGameViewController *controller=[NFSGameViewController new];
        window.rootViewController=controller;
        [window makeKeyAndVisible];
        [window layoutIfNeeded];
        NSString *error=[controller startInWindow:window archive:archive];
        if (error) {
            [controller shutdown];
            window.rootViewController=launcher;
            return error;
        }
        sessionController=controller;
        return nil;
    });
    [self.window makeKeyAndVisible];
}
- (void)windowScene:(UIWindowScene *)scene didUpdateCoordinateSpace:(id<UICoordinateSpace>)previous
    interfaceOrientation:(UIInterfaceOrientation)orientation traitCollection:(UITraitCollection *)traits {
    updateScreen(self.window);
}
- (void)sceneWillResignActive:(UIScene *)scene { [sessionController active:NO]; }
- (void)sceneDidEnterBackground:(UIScene *)scene {
    [sessionController active:NO];
    if (playing) { cafe::vfs::flush_dirty_saves(); fflush(stderr); }
}
- (void)sceneDidBecomeActive:(UIScene *)scene { [sessionController active:YES]; }
- (void)sceneDidDisconnect:(UIScene *)scene {
    [sessionController active:NO];
    self.window.rootViewController=nil;
    self.window=nil;
}
@end

@interface NFSApp : UIResponder<UIApplicationDelegate>
@end
@implementation NFSApp
- (UISceneConfiguration *)application:(UIApplication *)app configurationForConnectingSceneSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    UISceneConfiguration *config=[[UISceneConfiguration alloc] initWithName:@"NFS" sessionRole:session.role];
    config.delegateClass=NFSScene.class;
    return config;
}
- (void)applicationWillTerminate:(UIApplication *)app {
    [sessionController shutdown];
    nfs_gpu_shutdown();
}
@end
int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass(NFSApp.class)); }
}
