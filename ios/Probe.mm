#import <UIKit/UIKit.h>
#import <GameController/GameController.h>
#include "Hardware.h"
#include "Controls.h"
#include "GpuGate.h"

@interface Canvas : UIView
@end
@implementation Canvas
+ (Class)layerClass { return CAMetalLayer.class; }
- (void)layoutSubviews {
    [super layoutSubviews];
    CAMetalLayer *layer=(CAMetalLayer*)self.layer;
    CGFloat scale=self.window.screen.scale ?: 1;
    layer.drawableSize=CGSizeMake(self.bounds.size.width*scale,self.bounds.size.height*scale);
}
@end

@interface Probe : UIViewController {
    UILabel *readout;
    UITextView *logView;
    NSMutableString *lines;
    CADisplayLink *display;
    id<MTLCommandQueue> drawQueue, auxQueue;
    id<MTLRenderPipelineState> pipeline;
    unsigned long long parkedAt, lastScheduled;
    unsigned cycles, bad, inFlight;
    double lastHUD;
    BOOL started, inactive, backgrounded, eligible, awaiting, drew, clean;
}
- (void)disconnect;
- (void)pauseProbe;
- (void)background;
- (void)resumeProbe;
@end
@implementation Probe
- (void)loadView { self.view=[Canvas new]; }
- (BOOL)prefersStatusBarHidden { return YES; }
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor=[UIColor colorWithRed:.035 green:.06 blue:.09 alpha:1];
    lines=[NSMutableString string];
    readout=[UILabel new];
    readout.numberOfLines=4;
    readout.font=[UIFont monospacedSystemFontOfSize:13 weight:UIFontWeightSemibold];
    readout.textColor=UIColor.whiteColor;
    readout.textAlignment=NSTextAlignmentCenter;
    readout.backgroundColor=[UIColor colorWithWhite:0 alpha:.72];
    readout.adjustsFontSizeToFitWidth=YES;
    logView=[UITextView new];
    logView.backgroundColor=[UIColor colorWithWhite:0 alpha:.66];
    logView.font=[UIFont monospacedSystemFontOfSize:12 weight:UIFontWeightRegular];
    logView.textColor=UIColor.whiteColor;
    logView.editable=NO;
    [self.view addSubview:logView];
    [self.view addSubview:readout];
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    auto b=UIEdgeInsetsInsetRect(self.view.bounds,self.view.safeAreaInsets);
    CGFloat w=b.size.width,h=b.size.height;
    logView.frame=CGRectMake(b.origin.x+.18*w,b.origin.y+83,.64*w,MAX(70.,.43*h-83));
    readout.frame=CGRectMake(b.origin.x+.04*w,b.origin.y+.45*h,.92*w,78);
}
- (void)record:(NSString*)s {
    [lines appendFormat:@"%@\n",s];
    logView.text=lines;
    [logView scrollRangeToVisible:NSMakeRange(lines.length-1,1)];
    NSURL *folder=[NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory
        inDomains:NSUserDomainMask].firstObject;
    NSError *err=nil;
    if (![lines writeToURL:[folder URLByAppendingPathComponent:@"probe.txt"]
                atomically:YES encoding:NSUTF8StringEncoding error:&err]) NSLog(@"%@",err);
}
- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (started) return;
    started=YES;
    inactive=self.view.window.windowScene.activationState!=UISceneActivationStateForegroundActive;
    if (nfs_ios_attach((__bridge void *)self.view.window)) [self record:@"FAIL overlay attach"];
    nfs_ios_set_active(!inactive);
    CAMetalLayer *layer=(CAMetalLayer*)self.view.layer;
    id<MTLDevice> dev=MTLCreateSystemDefaultDevice();
    layer.device=dev;
    layer.pixelFormat=MTLPixelFormatBGRA8Unorm;
    layer.allowsNextDrawableTimeout=YES;
    drawQueue=[dev newCommandQueue];
    auxQueue=[dev newCommandQueue];
    if (!drawQueue || !auxQueue) [self record:@"FAIL device / queues"];
    [self record:@"NFS • hardware probe. Scroll this log or open Documents/probe.txt."];
    nfs_probe_start(dev,^(NSString *s){ [self record:s]; },^(id<MTLRenderPipelineState> pso) {
        self->pipeline=pso;
        [self record:pso ? @"Wait for READY. Go Home then return 20 times. Wait for READY each time." :
                           @"FAIL draw path • input HUD still active"];
    });
    display=[CADisplayLink displayLinkWithTarget:self selector:@selector(frame:)];
    display.preferredFrameRateRange = CAFrameRateRangeMake(60, 60, 60);
    [display addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    display.paused=inactive;
}
- (void)disconnect {
    [self pauseProbe];
    [display invalidate];
    nfs_ios_detach();
    started=NO;
}
- (void)pauseProbe {
    if (!started || inactive) return;
    inactive=YES;
    display.paused=YES;
    eligible=drew && !awaiting && !bad;
    drew=NO;
    clean=YES;
    nfs_ios_set_active(0);
    auto s=nfs_gpu_stats();
    parkedAt=s.submitted;
    if (s.failures || (eligible && s.scheduled < lastScheduled+2)) clean=NO;
    lastScheduled=s.scheduled;
}
- (void)background {
    [self pauseProbe];
    if (started) backgrounded=YES;
}
- (void)resumeProbe {
    if (!started || !inactive) return;
    auto s=nfs_gpu_stats();
    // Application and scene notifications may arrive in either order.
    if (backgrounded) {
        if (s.submitted!=parkedAt || !clean) {
            ++bad;
            [self record:@"FAIL parked commit or missing scheduled queue"];
        } else if (eligible) awaiting=YES;
        else [self record:@"Cycle not counted • wait for READY before leaving"];
    }
    backgrounded=NO;
    inactive=NO;
    nfs_ios_set_active(1);
    [self.view setNeedsLayout];
    display.paused=NO;
}
- (void)frame:(CADisplayLink*)link {
    if (inactive || !nfs_gpu_active()) return;
    BOOL connected=NO;
    for (GCController *c in GCController.controllers)
        if (c.extendedGamepad || c.microGamepad) { connected=YES; break; }
    nfs_ios_set_gamepad_connected(connected);
    NFSIOSFrame f{};
    nfs_ios_snapshot(&f);
    auto s=nfs_gpu_stats();
    if (f.presses || link.timestamp - lastHUD >= 1./15.) {
        lastHUD=link.timestamp;
        readout.text=[NSString stringWithFormat:
            @"%@  cycles %u/20  errors %u  commits %llu  scheduled %llu  %@\n"
             "epoch %llu  seq %llu  buttons %08x  taps %08x\n"
             "LS %+.3f %+.2f   RS %+.2f %+.2f   ZL %.2f   ZR %.2f   motion %.3fs",
             bad?@"FAIL":cycles>=20?@"PARK PASS":drew&&!awaiting?@"READY":@"WAIT",cycles,bad,s.submitted,s.scheduled,
             connected?@"Controller":@"Touch", f.epoch,f.sequence,f.buttons,f.presses,
             f.lx,f.ly,f.rx,f.ry,f.zl,f.zr,f.sample_ns*1e-9];
    }
    if (!pipeline || !drawQueue || !auxQueue || inFlight>=2 || bad) return;
    CAMetalLayer *layer=(CAMetalLayer*)self.view.layer;
    auto d=nfs_gpu_drawable(layer);
    if (!d) return;
    auto pass=[MTLRenderPassDescriptor renderPassDescriptor];
    pass.colorAttachments[0].texture=d.texture;
    pass.colorAttachments[0].loadAction=MTLLoadActionClear;
    pass.colorAttachments[0].clearColor=MTLClearColorMake(.022,.045,.078,1);
    pass.colorAttachments[0].storeAction=MTLStoreActionStore;
    auto cb=[drawQueue commandBuffer];
    auto aux=[auxQueue commandBuffer];
    auto enc=[cb renderCommandEncoderWithDescriptor:pass];
    if (!enc || !aux) { ++bad; [self record:@"FAIL frame allocation"]; return; }
    [enc setRenderPipelineState:pipeline];
    [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [enc endEncoding];
    [cb presentDrawable:d];
    const auto generation=s.parks;
    dispatch_group_t pair=dispatch_group_create();
    for (id<MTLCommandBuffer> item in @[aux,cb]) {
        dispatch_group_enter(pair);
        [item addCompletedHandler:^(id<MTLCommandBuffer> done){ dispatch_group_leave(pair); }];
    }
    if (!nfs_gpu_try_commit(aux) || !nfs_gpu_try_commit(cb)) {
        ++bad; [self record:@"FAIL frame admission"]; return;
    }
    ++inFlight;
    dispatch_group_notify(pair,dispatch_get_main_queue(),^{
        --self->inFlight;
        if (cb.status!=MTLCommandBufferStatusCompleted || aux.status!=MTLCommandBufferStatusCompleted) {
            ++self->bad;
            [self record:[NSString stringWithFormat:@"FAIL queue %@ %@",cb.error,aux.error]];
            return;
        }
        if (self->inactive || generation!=nfs_gpu_stats().parks) return;
        self->drew=YES;
        if (self->awaiting && !self->bad) {
            self->awaiting=NO;
            ++self->cycles;
            [self record:[NSString stringWithFormat:@"%@ cycle %u • parked at %llu, both queues completed after resume",
                self->cycles>=20 ? @"PASS 20/20" : @"OK",self->cycles,self->parkedAt]];
        }
    });
}
@end

@interface Scene : UIResponder<UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@property(nonatomic,strong) Probe *probe;
@end
@implementation Scene
- (void)scene:(UIScene*)scene willConnectToSession:(UISceneSession*)session options:(UISceneConnectionOptions*)options {
    self.window=[[UIWindow alloc] initWithWindowScene:(UIWindowScene*)scene];
    self.probe=[Probe new];
    self.window.rootViewController=self.probe;
    [self.window makeKeyAndVisible];
}
- (void)sceneDidDisconnect:(UIScene*)scene { [self.probe disconnect]; }
- (void)sceneWillResignActive:(UIScene*)scene { [self.probe pauseProbe]; }
- (void)sceneDidEnterBackground:(UIScene*)scene { [self.probe background]; }
- (void)sceneDidBecomeActive:(UIScene*)scene { [self.probe resumeProbe]; }
@end
@interface App : UIResponder<UIApplicationDelegate>
@end
@implementation App
- (void)applicationWillTerminate:(UIApplication*)app { nfs_gpu_shutdown(); }
- (UISceneConfiguration*)application:(UIApplication*)app configurationForConnectingSceneSession:(UISceneSession*)s options:(UISceneConnectionOptions*)options {
    UISceneConfiguration *config=[[UISceneConfiguration alloc] initWithName:@"Probe" sessionRole:s.role];
    config.delegateClass=Scene.class;
    return config;
}
@end
int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass(App.class)); }
}
