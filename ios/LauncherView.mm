#import "LauncherView.h"
#import "Settings.h"
#import <GameController/GameController.h>
#import <QuartzCore/QuartzCore.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include "wua.h"
#include "cafe/generated.h"
#include "cafe/runtime.h"
#include <filesystem>
#include <memory>
#include <initializer_list>

namespace {
NSURL *games() { return [NFSDocuments() URLByAppendingPathComponent:@"Game" isDirectory:YES]; }
NSURL *logURL() { return [NFSDocuments() URLByAppendingPathComponent:@"last_log.txt"]; }
NSString *canonical(NSURL *url) { return url.URLByResolvingSymlinksInPath.URLByStandardizingPath.path; }
NSString *validate(NSURL *file) {
    try {
        std::unique_ptr<ZArchiveReader> archive(ZArchiveReader::OpenFromFile(std::filesystem::path(file.fileSystemRepresentation)));
        if (!archive) return @"Cannot open this WUA. Check for an incomplete download or a damaged archive.";
        const auto layers=cafe::wua::game_layers(*archive);
        if (layers.empty() || layers.front()!="0005000010128800_v0")
            return @"Select the US base game (v0). An update alone or another region cannot run.";
        auto code=cafe::wua::find(*archive,layers,"code/Hawaii.rpx");
        if (code==ZARCHIVE_INVALID_NODE) return @"The base game is missing code/Hawaii.rpx.";
        auto length=archive->GetFileSize(code);
        if (!length || length>(128ull<<20)) return @"Invalid base program size.";
        std::vector<uint8_t> image(length);
        if (archive->ReadFromFile(code,0,length,image.data())!=length) return @"Truncated base program.";
        const auto hash=cafe::sha256_hex(image);
        if (hash!="074e1eef1bc4b3f064a249a2918daa6ea120c43e41aa7b0a3f52620c650dc785")
            return @"The program does not match the supported US v0 release.";
#if !NFS_IOS_SHELL
        if (!cafe_program_info.rpx_sha256 || hash!=cafe_program_info.rpx_sha256)
            return @"This game does not match the installed build.";
#endif
        std::vector<cafe::wua::Entry> entries;
        if (!cafe::wua::list(*archive,layers,"content",entries) || entries.empty())
            return @"Game content is missing or unreadable.";
        return nil;
    } catch (...) { return @"Damaged archive. Please select a complete base game."; }
}

// Coordinated read also materializes cloud-backed files. Never replace a
// working installation until its sibling temporary file has passed validation.
NSString *importGame(NSURL *source, NSURL *__strong *out) {
    if (![source.pathExtension.lowercaseString isEqual:@"wua"]) return @"Choose a .wua file.";
    BOOL scope=[source startAccessingSecurityScopedResource];
    @try {
        NSFileCoordinator *coordinator=[[NSFileCoordinator alloc] initWithFilePresenter:nil];
        NSError *coordError=nil;
        __block NSString *problem=nil;
        __block NSURL *result=nil;
        [coordinator coordinateReadingItemAtURL:source options:0 error:&coordError byAccessor:^(NSURL *url){
            NSNumber *regular=nil,*link=nil;
            [url getResourceValue:&regular forKey:NSURLIsRegularFileKey error:nil];
            [url getResourceValue:&link forKey:NSURLIsSymbolicLinkKey error:nil];
            if (!regular.boolValue || link.boolValue) { problem=@"Select a regular .wua file."; return; }
            if ([canonical(url.URLByDeletingLastPathComponent) isEqual:canonical(games())]) {
                problem=validate(url);
                if (!problem) result=url;
                return;
            }
            NSURL *tmp=[games() URLByAppendingPathComponent:[@"." stringByAppendingString:NSUUID.UUID.UUIDString]];
            NSURL *target=[games() URLByAppendingPathComponent:@"nfsmwu.wua"];
            NSFileManager *fm=NSFileManager.defaultManager;
            NSError *error=nil;
            if (![fm copyItemAtURL:url toURL:tmp error:&error]) problem=error.localizedDescription;
            else if (!(problem=validate(tmp))) {
                if (rename(tmp.fileSystemRepresentation,target.fileSystemRepresentation)==0) result=target;
                else problem=@"Could not install the game in Documents/Game.";
            }
            if (!result) [fm removeItemAtURL:tmp error:nil];
        }];
        *out=result;
        return problem ?: coordError.localizedDescription ?: (result?nil:@"Unable to read the selected game.");
    } @finally {
        if (scope) [source stopAccessingSecurityScopedResource];
    }
}

UIColor *amber() { return [UIColor colorWithRed:1 green:.73 blue:.29 alpha:1]; }
UIColor *mint() { return [UIColor colorWithRed:.34 green:.94 blue:.68 alpha:1]; }
UIImageView *glyph(NSString *symbol,CGFloat size) {
    UIImageView *v=[[UIImageView alloc] initWithImage:NFSSymbol(symbol,size)];
    v.contentMode=UIViewContentModeScaleAspectFit; v.tintColor=NFSCyan();
    [v.widthAnchor constraintEqualToConstant:22].active=YES;
    return v;
}
UIButton *tool(NSString *text,NSString *icon,void (^action)(void)) {
    UIButton *b=NFSButton(text,action);
    UIButtonConfiguration *c=b.configuration;
    c.image=NFSSymbol(icon,16);
    c.imagePlacement=NSDirectionalRectEdgeTop;
    c.attributedTitle=[[NSAttributedString alloc] initWithString:text attributes:@{
        NSFontAttributeName:[UIFont systemFontOfSize:12 weight:UIFontWeightMedium]}];
    c.contentInsets=NSDirectionalEdgeInsetsMake(8,2,8,2);
    c.baseForegroundColor=UIColor.whiteColor; b.configuration=c;
    [b.heightAnchor constraintEqualToConstant:60].active=YES;
    return b;
}
}

// Original side profile and speed lines. Draw only on a size change.
@interface NFSSilhouette : UIView
@end
@implementation NFSSilhouette
- (void)drawRect:(CGRect)rect {
    CGContextRef c=UIGraphicsGetCurrentContext();
    CGFloat k=MIN(self.bounds.size.width/340.,self.bounds.size.height/108.);
    CGContextTranslateCTM(c,(self.bounds.size.width-340*k)/2,(self.bounds.size.height-108*k)/2);
    CGContextScaleCTM(c,k,k);
    CGContextSetLineCap(c,kCGLineCapRound);
    for (int i=0;i<18;++i) {
        CGContextSetStrokeColorWithColor(c,[NFSCyan() colorWithAlphaComponent:i%4==1?.16:.054].CGColor);
        CGContextSetLineWidth(c,i%4==0?3:.8);
        CGContextMoveToPoint(c,5+i*18,96); CGContextAddLineToPoint(c,58+i*18,6);
        CGContextStrokePath(c);
    }
    for (int i=0;i<5;++i) {
        CGContextSetStrokeColorWithColor(c,[(i==1?amber():NFSCyan()) colorWithAlphaComponent:.68-i*.09].CGColor);
        CGContextSetLineWidth(c,i==1?2:1);
        CGContextMoveToPoint(c,5+i*6,50+i*7); CGContextAddLineToPoint(c,82+i*9,46+i*7); CGContextStrokePath(c);
    }
    UIBezierPath *body=[UIBezierPath bezierPath];
    [body moveToPoint:CGPointMake(38,49)];
    [body addLineToPoint:CGPointMake(85,42)];
    [body addCurveToPoint:CGPointMake(226,39) controlPoint1:CGPointMake(142,-1) controlPoint2:CGPointMake(174,11)];
    [body addCurveToPoint:CGPointMake(319,61) controlPoint1:CGPointMake(268,43) controlPoint2:CGPointMake(308,49)];
    [body addLineToPoint:CGPointMake(325,78)]; [body addLineToPoint:CGPointMake(58,80)];
    [body addLineToPoint:CGPointMake(42,69)]; [body closePath];
    [[UIColor colorWithRed:.04 green:.11 blue:.16 alpha:1] setFill]; [body fill];
    [NFSCyan() setStroke]; body.lineWidth=1.8; [body stroke];
    CGContextSetStrokeColorWithColor(c,[UIColor colorWithWhite:1 alpha:.75].CGColor);
    CGContextSetLineWidth(c,1.4);
    CGContextMoveToPoint(c,75,51); CGContextAddLineToPoint(c,230,40);
    CGContextMoveToPoint(c,151,20); CGContextAddLineToPoint(c,134,46);
    CGContextMoveToPoint(c,120,73); CGContextAddLineToPoint(c,218,63);
    CGContextAddLineToPoint(c,248,50); CGContextMoveToPoint(c,284,56);
    CGContextAddLineToPoint(c,297,62); CGContextAddLineToPoint(c,317,62); CGContextStrokePath(c);
    [amber() setFill]; UIRectFill(CGRectMake(40,53,22,4));
    for (int wheel : {89,262}) {
        for (int radius : {22,16,7}) {
            UIBezierPath *rim=[UIBezierPath bezierPathWithOvalInRect:CGRectMake(wheel-radius,77-radius,2*radius,2*radius)];
            [[UIColor colorWithRed:.035 green:.06 blue:.085 alpha:1] setFill]; [rim fill];
            [[NFSCyan() colorWithAlphaComponent:radius==16?.85:.38] setStroke]; rim.lineWidth=2; [rim stroke];
        }
    }
}
@end
@interface NFSLaunchSurface : UIView
@end
@implementation NFSLaunchSurface
+ (Class)layerClass { return CAGradientLayer.class; }
@end
@interface NFSLauncher : UIViewController <UIDocumentPickerDelegate>
@property(copy) NSString *(^play)(NSURL *);
@end
@implementation NFSLauncher {
    UILabel *status,*cache,*controller,*verification;
    UIButton *stop;
    UISegmentedControl *tabs;
    NSArray<UIScrollView *> *pages;
    int seconds;
    id connectObserver,disconnectObserver;
    UIButton *playButton,*selectButton;
    NSURL *selected;
    BOOL busy,automatic;
}
- (void)refreshCache {
    NSURL *root=NFSCache();
    unsigned long long size=0;
    for (NSURL *url in [NSFileManager.defaultManager enumeratorAtURL:root includingPropertiesForKeys:@[NSURLFileSizeKey] options:0 errorHandler:nil]) {
        NSNumber *n=nil; [url getResourceValue:&n forKey:NSURLFileSizeKey error:nil]; size+=n.unsignedLongLongValue;
    }
    cache.text=[NSString stringWithFormat:@"Shader cache   %.1f MB",size/1048576.];
}
- (void)clearCache {
    [self cancelLaunch];
    NSError *error=nil;
    if (![NSFileManager.defaultManager removeItemAtURL:NFSCache() error:&error]) status.text=error.localizedDescription;
    [self refreshCache];
}
- (void)showLog:(BOOL)share {
    [self cancelLaunch];
    NSData *data=[NSData dataWithContentsOfURL:logURL() options:NSDataReadingMappedIfSafe error:nil];
    if (!data) { status.text=@"No session log yet. Play once, then relaunch."; return; }
    UIViewController *vc;
    if (share) {
        vc=[[UIActivityViewController alloc] initWithActivityItems:@[logURL()] applicationActivities:nil];
        vc.popoverPresentationController.sourceView=cache;
        vc.popoverPresentationController.sourceRect=cache.bounds;
    } else {
        vc=[UIViewController new];
        UITextView *view=[UITextView new]; view.editable=NO;
        view.font=[UIFont monospacedSystemFontOfSize:12 weight:UIFontWeightRegular];
        NSUInteger n=MIN(data.length,512*1024UL);
        NSData *tail=[data subdataWithRange:NSMakeRange(data.length-n,n)];
        view.text=[[NSString alloc] initWithData:tail encoding:NSUTF8StringEncoding] ?:
                  [[NSString alloc] initWithData:tail encoding:NSISOLatin1StringEncoding];
        vc.view=view;
    }
    [self presentViewController:vc animated:YES completion:nil];
}
- (void)launch {
    if (busy || self.presentedViewController) return;
    [self cancelLaunch];
    if (selected) { [self check:selected thenPlay:YES]; return; }
#if NFS_IOS_SHELL
    [self start];
#else
    [self pick];
#endif
}
- (void)start {
    if (UIApplication.sharedApplication.applicationState!=UIApplicationStateActive) {
        status.text=@"Ready. Tap PLAY to continue."; return;
    }
    NFSApply(self.view.bounds.size);
    if (!freopen(logURL().fileSystemRepresentation,"w",stderr)) {
        status.text=@"Could not open last_log.txt."; return;
    }
    setvbuf(stderr,nullptr,_IOLBF,0);
    fprintf(stderr,"NFS iPad session started\n");
    NSString *error=self.play(selected);
    if (error) status.text=error;
}
- (void)check:(NSURL *)source thenPlay:(BOOL)run {
    if (busy) return;
    busy=YES; playButton.enabled=selectButton.enabled=NO;
    [self state:@"CHECKING" verified:NO];
    status.text=@"Checking the game…";
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        @autoreleasepool {
            NSURL *local=nil;
            NSString *error=importGame(source,&local);
            dispatch_async(dispatch_get_main_queue(),^{
                self->busy=NO; self->playButton.enabled=self->selectButton.enabled=YES;
                if (error) { [self state:@"CHECK FILE" verified:NO]; self->status.text=error; self->automatic=NO; return; }
                self->selected=local;
                [self state:@"VERIFIED   /   US V0" verified:YES];
                self->status.text=local.lastPathComponent;
                if (run) [self start];
            });
        }
    });
}
- (void)pick {
    [self cancelLaunch];
    UIDocumentPickerViewController *picker=[[UIDocumentPickerViewController alloc]
        initForOpeningContentTypes:@[UTTypeData] asCopy:NO];
    picker.allowsMultipleSelection=NO;
    picker.delegate=self;
    [self presentViewController:picker animated:YES completion:nil];
}
- (void)documentPicker:(UIDocumentPickerViewController *)picker didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    if (urls.firstObject) [self check:urls.firstObject thenPlay:NO];
}
- (void)state:(NSString *)text verified:(BOOL)ok {
    UIColor *color=ok?mint():amber();
    verification.text=text;
    verification.textColor=color;
    verification.backgroundColor=[color colorWithAlphaComponent:.11];
}
- (void)refreshController {
    GCController *pad=nil;
    for (GCController *p in GCController.controllers)
        if (p.extendedGamepad || p.microGamepad) { pad=p; break; }
    controller.text=pad?(pad.vendorName ?: @"Controller connected"):@"Touch controls";
    controller.textColor=pad?mint():NFSMuted();
}
- (void)dealloc {
    if (connectObserver) [NSNotificationCenter.defaultCenter removeObserver:connectObserver];
    if (disconnectObserver) [NSNotificationCenter.defaultCenter removeObserver:disconnectObserver];
}
- (void)selectPage {
    NSInteger i=tabs.selectedSegmentIndex;
    for (UIScrollView *page in pages) page.hidden=page!=pages[i];
}
- (void)cancelLaunch {
    automatic=NO;
    stop.hidden=YES;
}
- (void)countDown {
    if (!automatic) return;
    if (!seconds) { [self launch]; return; }
    UIButtonConfiguration *c=stop.configuration;
    c.title=[NSString stringWithFormat:@"Cancel auto-launch   ·   %ds",seconds--];
    stop.configuration=c;
    __weak NFSLauncher *weak=self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{ [weak countDown]; });
}
- (BOOL)prefersStatusBarHidden { return YES; }
- (void)loadView { self.view=[NFSLaunchSurface new]; }
- (void)viewDidLoad {
    [super viewDidLoad];
    self.overrideUserInterfaceStyle=UIUserInterfaceStyleDark;
    self.view.tintColor=NFSCyan();
    CAGradientLayer *back=(CAGradientLayer *)self.view.layer;
    back.colors=@[(id)[UIColor colorWithRed:.038 green:.14 blue:.19 alpha:1].CGColor,
                  (id)[UIColor colorWithRed:.022 green:.04 blue:.069 alpha:1].CGColor,
                  (id)[UIColor colorWithRed:.046 green:.073 blue:.108 alpha:1].CGColor];
    back.startPoint=CGPointMake(.03,0); back.endPoint=CGPointMake(.94,.92);
    __weak NFSLauncher *weak=self;
    void (^cancel)(NSString *)=^(NSString *){ [weak cancelLaunch]; };

    UILabel *title=NFSLine(@"MOST WANTED U",40,YES);
    UIFont *heavy=[UIFont systemFontOfSize:40 weight:UIFontWeightBlack];
    title.font=[UIFont fontWithDescriptor:[heavy.fontDescriptor fontDescriptorWithMatrix:CGAffineTransformMake(1,0,.16,1,0,0)] size:40];
    title.minimumScaleFactor=.63;
    UILabel *subtitle=NFSLine(@"iPadOS Metal   •   Native 60",13,YES);
    subtitle.textColor=NFSCyan();
    subtitle.font=[UIFont monospacedSystemFontOfSize:13 weight:UIFontWeightSemibold];
    NFSSilhouette *art=[NFSSilhouette new]; art.opaque=NO;
    art.backgroundColor=UIColor.clearColor; art.contentMode=UIViewContentModeRedraw;
    [art.heightAnchor constraintEqualToAnchor:art.widthAnchor multiplier:.31].active=YES;
#if NFS_IOS_SHELL
    UILabel *detail=NFSLine(@"CONTROLS LAB   /   NO GAMEPLAY",12,YES);
#else
    UILabel *detail=NFSLine(@"FAIRHAVEN   /   SINGLE PLAYER",12,YES);
#endif
    detail.textColor=NFSMuted();
    UIStackView *identity=NFSStack(@[detail,title,subtitle,art],6,NO);

    verification=NFSLine(@"",11,YES);
    verification.textAlignment=NSTextAlignmentCenter;
    verification.layer.cornerRadius=11; verification.clipsToBounds=YES;
    [verification.widthAnchor constraintEqualToConstant:144].active=YES;
    [verification.heightAnchor constraintEqualToConstant:24].active=YES;
    [self state:@"SELECT .WUA" verified:NO];
    status=NFSText(@"Select the US base game in Files.",14,NO);
    status.numberOfLines=3; status.lineBreakMode=NSLineBreakByTruncatingTail;
#if NFS_IOS_SHELL
    status.text=@"Optional. Tap Play to test controls without a game.";
#endif
    cache=NFSLine(@"",14,NO); cache.textColor=NFSMuted();
    controller=NFSLine(@"",14,NO);
    [self refreshCache]; [self refreshController];
    NSNotificationCenter *center=NSNotificationCenter.defaultCenter;
    connectObserver=[center addObserverForName:GCControllerDidConnectNotification object:nil queue:NSOperationQueue.mainQueue
        usingBlock:^(NSNotification *){ [weak refreshController]; }];
    disconnectObserver=[center addObserverForName:GCControllerDidDisconnectNotification object:nil queue:NSOperationQueue.mainQueue
        usingBlock:^(NSNotification *){ [weak refreshController]; }];
    automatic=NFSValue(@"launch")!=0;
    NSArray *files=[NSFileManager.defaultManager contentsOfDirectoryAtURL:games() includingPropertiesForKeys:nil
        options:NSDirectoryEnumerationSkipsHiddenFiles error:nil];
    for (NSURL *url in files) if ([url.pathExtension.lowercaseString isEqual:@"wua"]) {
        if (selected) {
            selected=nil; automatic=NO; [self state:@"SELECT .WUA" verified:NO];
            status.text=@"Multiple games found. Choose one in Files."; break;
        }
        selected=url; [self state:@"VERIFY ON PLAY" verified:NO]; status.text=url.lastPathComponent;
    }
#if !NFS_IOS_SHELL
    if (!selected) automatic=NO;
#endif
    UIView *info=[UIView new]; NFSCard(info);
    NFSPin(NFSStack(@[NFSStack(@[NFSLine(@"Game file",16,YES),verification],8,YES),status,
        NFSStack(@[glyph(@"gamecontroller.fill",14),controller],9,YES),
        NFSStack(@[glyph(@"internaldrive",14),cache],9,YES)],10,NO),info,16);

    NFSLaunchSurface *playSurface=[NFSLaunchSurface new];
    CAGradientLayer *gradient=(CAGradientLayer *)playSurface.layer;
    gradient.colors=@[(id)NFSCyan().CGColor,(id)[UIColor colorWithRed:.16 green:.75 blue:.97 alpha:1].CGColor];
    gradient.startPoint=CGPointMake(0,.5); gradient.endPoint=CGPointMake(1,.5);
    gradient.cornerRadius=16; gradient.shadowColor=NFSCyan().CGColor;
    gradient.shadowOpacity=.18; gradient.shadowRadius=13; gradient.shadowOffset=CGSizeMake(0,5);
    UIButtonConfiguration *play=[UIButtonConfiguration plainButtonConfiguration];
    play.image=NFSSymbol(@"play.fill",19); play.imagePadding=10;
    play.baseForegroundColor=[UIColor colorWithRed:.01 green:.07 blue:.11 alpha:1];
    play.attributedTitle=[[NSAttributedString alloc] initWithString:@"PLAY" attributes:@{
        NSFontAttributeName:[UIFont systemFontOfSize:23 weight:UIFontWeightBlack],NSKernAttributeName:@2}];
    playButton=[UIButton buttonWithConfiguration:play primaryAction:[UIAction actionWithHandler:^(UIAction *){ [weak launch]; }]];
    NFSPin(playButton,playSurface,0);
    [playSurface.heightAnchor constraintEqualToConstant:66].active=YES;
    selectButton=NFSButton(@"Select .wua",^{ [weak pick]; });
    UIButtonConfiguration *select=selectButton.configuration;
    select.image=NFSSymbol(@"folder",16);
    selectButton.configuration=select;
    stop=NFSButton(@"Cancel auto-launch",^{ [weak cancelLaunch]; });
    stop.hidden=!automatic;
    UIStackView *utilities=NFSStack(@[
        tool(@"Clear Cache",@"trash",^{ [weak clearCache]; }),
        tool(@"View Log",@"doc.text",^{ [weak showLog:NO]; }),
        tool(@"Share Log",@"square.and.arrow.up",^{ [weak showLog:YES]; })],8,YES);
    utilities.distribution=UIStackViewDistributionFillEqually;
    UIStackView *rail=NFSStack(@[identity,info,playSurface,selectButton,stop,utilities],12,NO);
    [rail setCustomSpacing:20 afterView:info];
    UIScrollView *left=NFSScroll(rail);

    tabs=NFSSegments(@[@"Graphics",@"Controls",@"System"],0);
    [tabs addAction:[UIAction actionWithHandler:^(UIAction *){ [weak cancelLaunch]; [weak selectPage]; }]
        forControlEvents:UIControlEventValueChanged];
    pages=@[NFSScroll(NFSOptions(NFSPage::Graphics,cancel)),
            NFSScroll(NFSOptions(NFSPage::Controls,cancel)),
            NFSScroll(NFSOptions(NFSPage::System,cancel))];
    UIView *content=[UIView new];
    for (UIView *page in pages) NFSPin(page,content,0);
    [self selectPage];
    UIStackView *right=NFSStack(@[tabs,content],20,NO);
    left.translatesAutoresizingMaskIntoConstraints=NO;
    right.translatesAutoresizingMaskIntoConstraints=NO;
    [self.view addSubview:left]; [self.view addSubview:right];
    UILayoutGuide *g=self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [left.leadingAnchor constraintEqualToAnchor:g.leadingAnchor constant:32],
        [left.topAnchor constraintEqualToAnchor:g.topAnchor constant:30],
        [left.bottomAnchor constraintEqualToAnchor:g.bottomAnchor constant:-18],
        [left.widthAnchor constraintEqualToAnchor:g.widthAnchor multiplier:.37 constant:-34],
        [right.leadingAnchor constraintEqualToAnchor:left.trailingAnchor constant:32],
        [right.trailingAnchor constraintEqualToAnchor:g.trailingAnchor constant:-32],
        [right.topAnchor constraintEqualToAnchor:left.topAnchor],
        [right.bottomAnchor constraintEqualToAnchor:left.bottomAnchor]]];
    if (automatic) { seconds=4; [self countDown]; }
}
@end
UIViewController *NFSCreateLauncher(NSString *(^play)(NSURL *)) {
    NFSLauncher *vc=[NFSLauncher new];
    vc.play=play;
    return vc;
}
