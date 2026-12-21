#import <CoreMotion/CoreMotion.h>
#import <QuartzCore/QuartzCore.h>
#import "Settings.h"
#import "HUDArt.h"
#include "GpuGate.h"

using namespace nfs::hud;
namespace {
using Sample=NFSMotion;
uint64_t nextEpoch;
UILabel *hint(NSString *text) {
    UILabel *v=NFSLine(text,14,YES);
    v.textAlignment=NSTextAlignmentCenter;
    v.backgroundColor=[UIColor colorWithRed:.02 green:.05 blue:.08 alpha:.78];
    v.layer.cornerRadius=17; v.clipsToBounds=YES;
    v.layer.borderColor=[NFSCyan() colorWithAlphaComponent:.45].CGColor;
    v.layer.borderWidth=1/UIScreen.mainScreen.scale;
    return v;
}
}
namespace {
NSString *entryName(int z,bool menu) {
    NSString *name=[NSString stringWithUTF8String:nfs::hud::names[z]];
    return menu?[@"menu/" stringByAppendingString:name]:name;
}
Overrides readLayout(BOOL gyro) {
    Overrides result{};
    NSDictionary *saved=NFSReadLayout(gyro);
    for (int bank=0;bank<2;++bank) for (int z=0;z<Start;++z) {
        NSDictionary *d=saved[entryName(z,bank)];
        if (![d isKindOfClass:NSDictionary.class]) continue;
        result.key(z,bank)=Placement::decode([d](const char *field)->std::optional<double> {
            NSNumber *v=d[[NSString stringWithUTF8String:field]];
            if ([v isKindOfClass:NSNumber.class]) return v.doubleValue;
            return std::nullopt;
        });
    }
    return result;
}
BOOL saveLayout(BOOL gyro,const Overrides& layout) {
    NSMutableDictionary *data=[NSMutableDictionary dictionary];
    for (int bank=0;bank<2;++bank) for (int z=0;z<Start;++z) {
        const auto& p=layout.key(z,bank);
        if (!p.active && !p.opacity) continue;
        NSMutableDictionary *item=[NSMutableDictionary dictionary];
        p.encode([item](const char *field,double v) {
            item[[NSString stringWithUTF8String:field]]=@(v);
        });
        data[entryName(z,bank)]=item;
    }
    return NFSSaveLayout(gyro,data);
}
}

@interface NFSOverlay : UIView {
@public
    BOOL active,connected,raw,pad,gas,haptics,folded;
    int slider;
    uint32_t mode;
    uint64_t epoch,sequence;
    Contacts fingers;
    Layout layout;
    Overrides savedLayout,draft;
    CGSize safeSize;
    UIView *tools,*ring;
    UIButton *keyName,*follow;
    UILabel *percent,*alphaPercent,*policyHint;
    UISlider *keyScale,*keyAlpha;
    UIImageView *hiddenBadges[Start];
    __weak UITouch *dragTouch;
    CGPoint delta;
    int selectedKey;
    BOOL lowBar;
    NFSSteering steering;
    NFSCockpit cockpit;
    double last;
    CGFloat opacity,size;
    CGPoint origin;
    Sample sample;
    Secondary secondary;
    BOOL showMeter;
    NFSGyroMeter *meter;
    UIInterfaceOrientation orientation;
    CMMotionManager *motion;
    UIImpactFeedbackGenerator *feedback;
    UIView *drawer,*knob,*stickBase;
    UILabel *titleHint,*gyroHint;
    NFSHUDKey *keys[Count];
}
- (void)refresh;
- (void)recenter;
- (void)changeMode:(uint32_t)m;
- (void)loadOptions;
- (void)updateKeys;
- (NFSIOSFrame)take;
@end

static NFSOverlay *overlay;
@implementation NFSOverlay
- (instancetype)initWithFrame:(CGRect)frame {
    if ((self=[super initWithFrame:frame])) {
        for(int z=0;z<Start;++z) {
            keys[z]=[NFSHUDKey new];
            [self addSubview:keys[z]];
        }
        [self bringSubviewToFront:keys[Gear]];
        knob=[[UIView alloc] initWithFrame:CGRectMake(0,0,27,27)];
        knob.userInteractionEnabled=NO;
        knob.layer.cornerRadius=13.5; knob.backgroundColor=NFSCyan();
        knob.layer.borderWidth=2; knob.layer.borderColor=UIColor.whiteColor.CGColor;
        [self addSubview:knob];
        stickBase=[[UIView alloc] initWithFrame:CGRectMake(0,0,2*Contacts::stickRadius,2*Contacts::stickRadius)];
        stickBase.userInteractionEnabled=NO; stickBase.hidden=YES;
        stickBase.layer.cornerRadius=Contacts::stickRadius;
        stickBase.layer.borderWidth=2; stickBase.layer.borderColor=[UIColor colorWithWhite:1 alpha:.55].CGColor;
        stickBase.backgroundColor=[UIColor colorWithRed:.02 green:.05 blue:.08 alpha:.28];
        [self insertSubview:stickBase belowSubview:knob];
        titleHint=hint(@"Tap anywhere to start");
        gyroHint=hint(@"Hold still to center");
        [self addSubview:titleHint]; [self addSubview:gyroHint];
        feedback=[[UIImpactFeedbackGenerator alloc] initWithStyle:UIImpactFeedbackStyleLight];
        motion=[CMMotionManager new];
        mode=NFS_BUTTONS;
        active=UIApplication.sharedApplication.applicationState==UIApplicationStateActive;
    }
    return self;
}
- (void)resetMotion {
    [motion stopDeviceMotionUpdates];
    sample={};
    if (active && !connected && mode==NFS_GYRO && motion.deviceMotionAvailable) {
        motion.deviceMotionUpdateInterval=1.0/120.0;
        [motion startDeviceMotionUpdatesUsingReferenceFrame:CMAttitudeReferenceFrameXArbitraryZVertical];
    }
}
- (void)sampleMotion {
    // Pull one consistent object at input publication time. Never wait for
    // a new sample. A missing update leaves the 250 ms expiry in force.
    CMDeviceMotion *m=motion.deviceMotion;
    if (m && m.timestamp>sample.time)
        sample=Sample::fromMatrix(m.attitude.rotationMatrix,m.timestamp);
}
- (void)recenter { steering.reset(); [self updateKeys]; }
- (void)cancelContacts {
    fingers.clear(); steering.arrow=0; last=0;
    cockpit.cancel(); epoch=++nextEpoch;
    [self updateKeys];
}
- (void)changeMode:(uint32_t)m {
    if (mode==m) return;
    mode=m;
    [self cancelContacts]; [self resetMotion]; [self recenter]; [self setNeedsLayout];
}
- (void)loadOptions {
    uint32_t desired=NFSValue(@"mode")?NFS_GYRO:NFS_BUTTONS;
    if (!self.superview || desired!=mode) savedLayout=readLayout(desired==NFS_GYRO);
    [self changeMode:desired];
    steering.wheel=NFSValue(@"gyroStyle")!=0;
    steering.sensitivity=int(NFSValue(@"gyroSens"));
    steering.dead=NFSValue(@"gyroDead");
    steering.curve=int(NFSValue(@"gyroCurve"));
    showMeter=NFSValue(@"gyroMeter")!=0;
    if (showMeter && !meter) {
        meter=[[NFSGyroMeter alloc] initWithFrame:CGRectMake(0,0,180,24)];
        meter.hidden=YES;
        [self addSubview:meter];
    }
    secondary=static_cast<Secondary>(int(NFSValue(@"hudSecondary")));
    opacity=std::clamp(NFSValue(@"opacity"),.1,1.);
    size=std::clamp(NFSValue(@"scale"),.88,1.12);
    slider=std::clamp(int(NFSValue(@"slider")),0,2); gas=NFSValue(@"gas")!=0;
    constexpr double lifts[]={0,96,170};
    layout.lift=lifts[std::clamp(int(NFSValue(@"hudLift")),0,2)];
    pad=NFSValue(@"pad")!=0; raw=NFSValue(@"raw")!=0;
    haptics=NFSValue(@"haptics")!=0;
    [self setNeedsLayout]; [self updateKeys];
}
- (void)selectKey:(int)z {
    selectedKey=z;
    [self setNeedsLayout];
    [self layoutIfNeeded];
}
- (void)nextKey {
    if (dragTouch || keyScale.tracking || keyAlpha.tracking) return;
    // Reach a key even if two saved buttons completely overlap.
    for (int i=1;i<=Start;++i) {
        int z=(selectedKey+i)%Start;
        if (layout.target[z].w) { [self selectKey:z]; break; }
    }
}
- (void)placeKey:(CGPoint)center scale:(double)s {
    if (!tools || selectedKey<0) return;
    layout.place(draft.key(selectedKey,cockpit.menu()),selectedKey,
                 center.x-origin.x,center.y-origin.y,s,safeSize.width,safeSize.height);
    [self setNeedsLayout];
    [self layoutIfNeeded];
}
- (void)resizeKey:(UISlider *)sender {
    if (!tools || selectedKey<0 || dragTouch) return;
    [self placeKey:keys[selectedKey].center scale:std::round(sender.value*100.)/100.];
}
- (void)previewOpacity {
    // Alpha-only changes never enter the layout / HUDArt renderer.
    const auto& p=draft.key(selectedKey,cockpit.menu());
    CGFloat a=p.alpha(selectedKey,cockpit.menu(),opacity,secondary);
    keys[selectedKey].alpha=a;
    if (selectedKey==Slider) knob.alpha=a;
    BOOL safe=protectedKey(selectedKey);
    BOOL aux=secondaryKey(selectedKey,cockpit.menu());
    float minimum=safe?.75f:.10f;
    if (keyAlpha.minimumValue!=minimum) keyAlpha.minimumValue=minimum;
    double requested=std::max(double(keyAlpha.minimumValue),p.opacity.value_or(opacity));
    if (!keyAlpha.tracking) keyAlpha.value=requested;
    alphaPercent.text=[NSString stringWithFormat:@"%.0f%%",requested*100];
    keyAlpha.accessibilityValue=alphaPercent.text;
    follow.enabled=p.opacity.has_value();
    if (safe) policyHint.text=@"75% min";
    else if (aux && secondary==Secondary::Hide) policyHint.text=@"Hidden in drive";
    else if (aux && secondary==Secondary::Dim) policyHint.text=@"15% cap";
    else policyHint.text=p.opacity?@"Custom opacity":@"Following HUD";
}
- (void)adjustOpacity:(UISlider *)sender {
    if (!tools || dragTouch) return;
    draft.key(selectedKey,cockpit.menu()).opacity=std::round(sender.value*100.)/100.;
    [self previewOpacity];
}
- (void)followHUD {
    if (!tools || keyAlpha.tracking) return;
    draft.key(selectedKey,cockpit.menu()).opacity.reset();
    [self previewOpacity];
}
- (void)resetKeys:(BOOL)all {
    if (!tools) return;
    dragTouch=nil;
    if (all) draft={};
    else draft.key(selectedKey,cockpit.menu())={};
    [self setNeedsLayout];
}
- (void)finishEditing:(BOOL)save {
    if (!tools) return;
    if (save) {
        if (!saveLayout(mode==NFS_GYRO,draft)) {
            UIButtonConfiguration *config=keyName.configuration;
            config.title=@"Save failed";
            keyName.configuration=config;
            return;
        }
        savedLayout=draft;
    }
    [tools removeFromSuperview]; [ring removeFromSuperview];
    for (int z=0;z<Start;++z) {
        [hiddenBadges[z] removeFromSuperview]; hiddenBadges[z]=nil;
    }
    tools=nil; ring=nil; keyName=nil; keyScale=nil; percent=nil; dragTouch=nil;
    keyAlpha=nil; follow=nil; alphaPercent=nil; policyHint=nil;
    [self cancelContacts]; [self setNeedsLayout];
    [self layoutIfNeeded];
}
- (void)shiftBar {
    lowBar=!lowBar;
    [self setNeedsLayout];
}
- (void)editHUD {
    if (tools || !drawer) return;
    [drawer removeFromSuperview]; drawer=nil;
    [self cancelContacts];
    draft=savedLayout;
    dragTouch=nil; lowBar=NO;
    __weak NFSOverlay *weak=self;
    tools=[UIView new]; NFSCard(tools);
    tools.backgroundColor=[UIColor colorWithRed:.025 green:.05 blue:.085 alpha:.96];
    tools.layer.cornerRadius=22;
    tools.overrideUserInterfaceStyle=UIUserInterfaceStyleDark;
    tools.tintColor=NFSCyan();
    UIButton *shift=NFSButton(@"↕",^{ [weak shiftBar]; });
    shift.accessibilityLabel=@"Move toolbar";
    keyName=NFSButton(@"",^{ [weak nextKey]; });
    keyName.accessibilityHint=@"Select next button";
    UILabel *label=NFSLine(@"Size",14,YES);
    keyScale=[UISlider new]; keyScale.minimumValue=.60; keyScale.maximumValue=1.60;
    keyScale.accessibilityLabel=@"Selected button size";
    [keyScale addTarget:self action:@selector(resizeKey:) forControlEvents:UIControlEventValueChanged];
    percent=NFSLine(@"100%",14,YES); percent.textAlignment=NSTextAlignmentRight;
    percent.textColor=NFSCyan();
    UIButton *reset=NFSButton(@"Reset Key",^{ [weak resetKeys:NO]; });
    UIButton *all=NFSButton(@"Reset All",^{ [weak resetKeys:YES]; });
    UIButton *cancel=NFSButton(@"Cancel",^{ [weak finishEditing:NO]; });
    UIButton *save=NFSButton(@"Save",^{ [weak finishEditing:YES]; });
    [shift.widthAnchor constraintEqualToConstant:44].active=YES;
    [keyName.widthAnchor constraintEqualToConstant:144].active=YES;
    policyHint=NFSLine(@"",13,NO); policyHint.textColor=NFSMuted();
    [policyHint setContentHuggingPriority:1 forAxis:UILayoutConstraintAxisHorizontal];
    UIStackView *actions=NFSStack(@[shift,keyName,policyHint,reset,all,cancel,save],8,YES);

    keyAlpha=[UISlider new]; keyAlpha.minimumValue=.1; keyAlpha.maximumValue=1;
    keyAlpha.accessibilityLabel=@"Selected button opacity";
    [keyAlpha addTarget:self action:@selector(adjustOpacity:) forControlEvents:UIControlEventValueChanged];
    alphaPercent=NFSLine(@"100%",14,YES); alphaPercent.textAlignment=NSTextAlignmentRight;
    alphaPercent.textColor=NFSCyan();
    follow=NFSButton(@"Follow HUD",^{ [weak followHUD]; });
    [percent.widthAnchor constraintEqualToConstant:48].active=YES;
    [alphaPercent.widthAnchor constraintEqualToConstant:48].active=YES;
    [keyScale.widthAnchor constraintGreaterThanOrEqualToConstant:100].active=YES;
    [keyScale setContentHuggingPriority:1 forAxis:UILayoutConstraintAxisHorizontal];
    [keyAlpha setContentHuggingPriority:1 forAxis:UILayoutConstraintAxisHorizontal];
    UIStackView *sliders=NFSStack(@[label,keyScale,percent,NFSLine(@"Opacity",14,YES),
                                     keyAlpha,alphaPercent,follow],10,YES);
    NFSPin(NFSStack(@[actions,sliders],6,NO),tools,10);
    if (secondary==Secondary::Hide && !cockpit.menu()) {
        for (int z=0;z<Start;++z) {
            if (!secondaryKey(z,false)) continue;
            UIImageView *badge=[UIImageView new];
            badge.image=NFSSymbol(@"eye.slash.fill",10);
            badge.tintColor=UIColor.whiteColor;
            badge.contentMode=UIViewContentModeCenter;
            badge.backgroundColor=[UIColor colorWithWhite:.05 alpha:.88];
            badge.layer.cornerRadius=9; badge.clipsToBounds=YES;
            badge.userInteractionEnabled=NO;
            hiddenBadges[z]=badge;
            [self addSubview:badge];
        }
    }
    ring=[UIView new]; ring.userInteractionEnabled=NO;
    ring.layer.borderColor=NFSCyan().CGColor; ring.layer.borderWidth=2;
    ring.layer.cornerRadius=15;
    ring.layer.shadowColor=NFSCyan().CGColor;
    ring.layer.shadowRadius=7; ring.layer.shadowOpacity=.9; ring.layer.shadowOffset=CGSizeZero;
    [keyScale.widthAnchor constraintEqualToAnchor:keyAlpha.widthAnchor].active=YES;
    [self addSubview:ring]; [self addSubview:tools];
    [self selectKey:cockpit.menu()?Accept:Gas];
}
- (void)layoutEditor {
    CGFloat width=std::min<CGFloat>(846,safeSize.width-20);
    tools.frame=CGRectMake(origin.x+(safeSize.width-width)*.5,
        origin.y+(lowBar?safeSize.height*.43:86),width,114);
    if (!layout.target[selectedKey].w) selectedKey=cockpit.menu()?Accept:Gas;
    // Joystick style has no Gas key: fall back to the first visible one.
    for (int z=0;z<Start && !layout.target[selectedKey].w;++z) selectedKey=z;
    Box b=layout.target[selectedKey];
    ring.frame=CGRectMake(origin.x+b.x,origin.y+b.y,b.w,b.h);
    NSString *name=entryName(selectedKey,false);
    UIButtonConfiguration *config=keyName.configuration;
    config.title=[name stringByAppendingString:@"  ›"];
    keyName.configuration=config;
    double s=draft.key(selectedKey,cockpit.menu()).s;
    if (!keyScale.tracking) keyScale.value=s;
    percent.text=[NSString stringWithFormat:@"%.0f%%",s*100];
    keyScale.accessibilityValue=percent.text;
    [self previewOpacity];
}
- (void)beginDrag:(UITouch *)t {
    if (dragTouch || keyScale.tracking || keyAlpha.tracking) return;
    CGPoint p=[t locationInView:self];
    if (CGRectContainsPoint(tools.frame,p)) return;
    double x=p.x-origin.x,y=p.y-origin.y;
    int z=layout.hit(x,y,false);
    if (z<0) return;
    // A key selected via the name button can be dragged out of a stack.
    if (layout.target[selectedKey].has(x,y)) z=selectedKey;
    [self selectKey:z];
    dragTouch=t;
    CGPoint c=keys[z].center;
    delta=CGPointMake(c.x-p.x,c.y-p.y);
}
- (void)refresh {
    [self cancelContacts];
    self.hidden=!active||connected;
    self.userInteractionEnabled=!self.hidden;
    dragTouch=nil;
    if (self.hidden && tools) [self finishEditing:NO];
    if (self.hidden && drawer) { [drawer removeFromSuperview]; drawer=nil; }
    [self resetMotion]; [self recenter]; [self setNeedsLayout];
}
- (void)closeDrawer {
    if (!drawer) return;
    UIView *old=drawer;
    drawer=nil;
    old.userInteractionEnabled=NO;
    [self cancelContacts];
    [UIView animateWithDuration:.17 animations:^{
        old.transform=CGAffineTransformMakeTranslation(old.bounds.size.width+32,0);
    } completion:^(BOOL){ [old removeFromSuperview]; }];
}
- (void)openDrawer {
    if (drawer) return;
    __weak NFSOverlay *weak=self;
    UIView *panel=[UIView new];
    NFSCard(panel); panel.layer.cornerRadius=22;
    panel.backgroundColor=[UIColor colorWithRed:.024 green:.048 blue:.078 alpha:.965];
    panel.overrideUserInterfaceStyle=UIUserInterfaceStyleDark;
    panel.tintColor=NFSCyan();
    UIButton *done=NFSButton(@"Done",^{ [weak closeDrawer]; });
    [done.widthAnchor constraintEqualToConstant:84].active=YES;
    UIStackView *header=NFSStack(@[NFSLine(@"Quick controls",22,YES),done],12,YES);
    UIView *options=NFSOptions(NFSPage::Drawer,^(NSString *key){
        if ([key isEqual:@"customizeHUD"]) [weak editHUD];
        else [weak loadOptions];
    });
    NFSPin(NFSStack(@[header,NFSScroll(options)],14,NO),panel,16);
    drawer=panel;
    [self cancelContacts];
    [self addSubview:panel]; [self setNeedsLayout]; [self layoutIfNeeded];
    panel.transform=CGAffineTransformMakeTranslation(panel.bounds.size.width+32,0);
    [UIView animateWithDuration:.21 animations:^{ panel.transform=CGAffineTransformIdentity; }];
}
- (void)layoutSubviews {
    [super layoutSubviews];
    auto o=self.window.windowScene.interfaceOrientation;
    if (o!=UIInterfaceOrientationUnknown && o!=orientation) { orientation=o; [self refresh]; }
    CGRect b=UIEdgeInsetsInsetRect(self.bounds,self.safeAreaInsets);
    origin=b.origin; safeSize=b.size;
    if (safeSize.width<=0 || safeSize.height<=0) return;
    CGFloat w=b.size.width,h=b.size.height;
    if (drawer && CGAffineTransformIsIdentity(drawer.transform)) {
        CGFloat width=std::min<CGFloat>(448,w-32);
        drawer.frame=CGRectMake(CGRectGetMaxX(b)-width-16,origin.y+16,width,h-32);
    }
    layout.arrange(w,h,size,mode==NFS_GYRO,slider,pad,cockpit.menu(),raw,cockpit.paused,
                   tools?draft:savedLayout,folded,tools!=nil,secondary);
    const Overrides& current=tools?draft:savedLayout;
    CGFloat helper=std::max<CGFloat>(opacity,.75);
    for (int z=0;z<Start;++z) {
        Box box=layout.target[z];
        NFSHUDKey *v=keys[z];
        v.hidden=!box.w;
        if (!box.w) continue;
        v.alpha=current.key(z,cockpit.menu()).alpha(z,cockpit.menu(),opacity,secondary);
        if (hiddenBadges[z]) {
            CGFloat bx=std::clamp<CGFloat>(box.x+box.w-14,0,std::max<CGFloat>(0,w-18));
            CGFloat by=std::clamp<CGFloat>(box.y-4,0,std::max<CGFloat>(0,h-18));
            hiddenBadges[z].frame=CGRectMake(origin.x+bx,origin.y+by,18,18);
        }
        [v configure:z frame:CGRectMake(origin.x+box.x,origin.y+box.y,box.w,box.h)
            base:CGSizeMake(layout.base[z].w,layout.base[z].h)
            menu:cockpit.menu() paused:cockpit.paused scale:self.window.screen.scale ?: UIScreen.mainScreen.scale];
    }
    meter.center=CGPointMake(CGRectGetMidX(b),origin.y+43);
    knob.hidden=keys[Slider].hidden && keys[Stick].hidden;
    knob.alpha=keys[Slider].hidden?keys[Stick].alpha:keys[Slider].alpha;
    if (!keys[Stick].hidden) {
        CGFloat d=44;
        knob.bounds=CGRectMake(0,0,d,d); knob.layer.cornerRadius=d*.5;
    } else if (!knob.hidden) {
        CGFloat d=27*layout.target[Slider].w/185.;
        knob.bounds=CGRectMake(0,0,d,d); knob.layer.cornerRadius=d*.5;
    }
    if (tools) [self layoutEditor];
    titleHint.frame=CGRectMake(CGRectGetMidX(b)-103,CGRectGetMaxY(b)-97,206,36);
    gyroHint.frame=CGRectMake(CGRectGetMidX(b)-135,origin.y+75,270,36);
    titleHint.alpha=gyroHint.alpha=helper;
    [self updateKeys];
}
- (void)updateKeys {
    BOOL cruise=gas && !cockpit.title && !cockpit.menu() && !drawer && !tools && !fingers.holds[Brake];
    for (int z=0;z<Start;++z)
        [keys[z] press:fingers.holds[z]>0 cruise:z==Gas && cruise];
    stickBase.hidden=keys[Stick].hidden || !fingers.holds[Stick];
    if (!keys[Stick].hidden) {
        Box b=layout.target[Stick];
        CGPoint c=fingers.holds[Stick]
            ? CGPointMake(origin.x+fingers.stickX0,origin.y+fingers.stickY0)
            : CGPointMake(origin.x+b.x+b.w/2,origin.y+b.y+b.h/2);
        stickBase.center=c;
        knob.center=CGPointMake(c.x+fingers.stickX*Contacts::stickRadius,c.y+fingers.stickY*Contacts::stickRadius);
    } else if (!knob.hidden) {
        Box b=layout.target[Slider];
        knob.center=CGPointMake(origin.x+b.x+b.w/2+fingers.slide*b.w*(.5-24./185.),origin.y+b.y+b.h/2);
    }
    titleHint.hidden=tools!=nil || !cockpit.title || drawer!=nil || cockpit.menu();
    meter.hidden=!showMeter || mode!=NFS_GYRO || !steering.ready || !active ||
                 connected || tools!=nil || drawer!=nil || cockpit.menu();
    gyroHint.hidden=tools!=nil || mode!=NFS_GYRO || steering.ready || cockpit.menu() || drawer!=nil;
}
- (BOOL)pointInside:(CGPoint)p withEvent:(UIEvent *)event {
    return tools!=nil || drawer!=nil || layout.hit(p.x-origin.x,p.y-origin.y,cockpit.title && !cockpit.menu())>=0;
}
- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *t in touches) {
        CGPoint p=[t locationInView:self];
        if (tools) { [self beginDrag:t]; continue; }
        if (drawer) {
            if (!CGRectContainsPoint(drawer.frame,p)) [self closeDrawer];
            return;
        }
        double x=p.x-origin.x,y=p.y-origin.y;
        int z=layout.hit(x,y,cockpit.title && !cockpit.menu());
        if (z<0) continue;
        if (haptics && z!=Slider && z!=Stick) [feedback impactOccurredWithIntensity:.52];
        if (z==Gear) { [self openDrawer]; return; }
        if (z==Pause || z==Pad || z==Minus) {
            [self cancelContacts];
            if (z==Pause) cockpit.pause();
            else if (z==Pad) cockpit.togglePad();
            else {
                cockpit.title=false;
                if (!cockpit.paused) cockpit.manual=!cockpit.manual;
                cockpit.pulse(cafe::os::vpad::kMinus);
            }
            [self setNeedsLayout]; [self layoutIfNeeded]; return;
        }
        if (z==Swipe && !folded) { folded=YES; [self setNeedsLayout]; }
        if (z==Gas || z==Brake || z==Left || z==Right || z==Slider || z==Stick) cockpit.title=false;
        fingers.begin((__bridge const void *)t,z,x,y,layout);
    }
    [self updateKeys];
}
- (void)contacts:(NSSet<UITouch *> *)touches end:(BOOL)end cancel:(BOOL)cancel {
    for (UITouch *t in touches) {
        CGPoint p=[t locationInView:self];
        if (tools) {
            if (t==dragTouch) {
                if (end) dragTouch=nil;
                else [self placeKey:CGPointMake(p.x+delta.x,p.y+delta.y)
                              scale:draft.key(selectedKey,cockpit.menu()).s];
            }
            continue;
        }
        fingers.update((__bridge const void *)t,p.x-origin.x,p.y-origin.y,end,cancel,layout,cockpit);
    }
    [self updateKeys];
}
- (void)touchesMoved:(NSSet *)t withEvent:(UIEvent *)e { [self contacts:t end:NO cancel:NO]; }
- (void)touchesEnded:(NSSet *)t withEvent:(UIEvent *)e { [self contacts:t end:YES cancel:NO]; }
- (void)touchesCancelled:(NSSet *)t withEvent:(UIEvent *)e { [self contacts:t end:YES cancel:YES]; }
- (NFSIOSFrame)take {
    NFSIOSFrame f{};
    f.epoch=epoch; f.sequence=++sequence;
    if (!active || connected || drawer || tools) return f;
    bool gyro=mode==NFS_GYRO && UIInterfaceOrientationIsLandscape(orientation);
    if (gyro) [self sampleMotion];
    double now=NSProcessInfo.processInfo.systemUptime;
    fingers.read(f);
    bool ready=steering.ready, title=cockpit.title;
    if (gyro) {
        f.sample_ns=uint64_t(sample.time*1e9);
        f.lx=steering.tilt(sample,orientation==UIInterfaceOrientationLandscapeLeft,now);
        // Let tilt calibrate without treating a shift in grip as a start command.
        if (cockpit.title) f.lx=0;
    } else if (slider==Joystick) f.lx=fingers.stickX;
    else f.lx=slider?fingers.slide:steering.ramp(fingers.holds[Left],fingers.holds[Right],last?now-last:1./60);
    last=now;
    cockpit.drive(f,gas,now);
    if (title!=cockpit.title || ready!=steering.ready) [self updateKeys];
    if (gyro && meter && !meter.hidden) {
        MeterValues values(steering.angle,steering.lock(),f.lx);
        [meter displayValues:values];
    }
    return f;
}
@end

int nfs_ios_attach(void *p) {
    if (!NSThread.isMainThread || !p || overlay) return -1;
    UIWindow *w=(__bridge UIWindow *)p;
    if (!w.rootViewController) return -2;
    UIView *parent=w.rootViewController.view;
    overlay=[[NFSOverlay alloc] initWithFrame:parent.bounds];
    overlay.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
    overlay.backgroundColor=UIColor.clearColor;
    overlay.opaque=NO;
    overlay.multipleTouchEnabled=YES;
    [overlay loadOptions];
    [parent addSubview:overlay];
    [overlay refresh]; [overlay layoutIfNeeded];
    return 0;
}
void nfs_ios_configure(uint32_t m,float s,float d) {
    if (!overlay || m>NFS_GYRO || !std::isfinite(s) || !std::isfinite(d)) return;
    overlay->steering.sensitivity=int(std::lround(std::clamp(s,0.f,10.f)));
    overlay->steering.dead=std::round(std::clamp(d,0.f,6.f)*2.f)/2.f;
    if (overlay->mode!=m) {
        if (overlay->tools) [overlay finishEditing:NO];
        overlay->savedLayout=readLayout(m==NFS_GYRO);
        [overlay changeMode:m];
    }
}
void nfs_ios_calibrate() {
    if (!overlay) return;
    [overlay recenter];
    if (overlay->mode==NFS_GYRO && UIInterfaceOrientationIsLandscape(overlay->orientation)) {
        [overlay sampleMotion];
        overlay->steering.tilt(overlay->sample,overlay->orientation==UIInterfaceOrientationLandscapeLeft,
                                NSProcessInfo.processInfo.systemUptime,true);
        [overlay updateKeys];
    }
}
void nfs_ios_set_gamepad_connected(int c) {
    if (overlay && overlay->connected!=!!c) {
        overlay->connected=!!c;
        [overlay refresh];
    }
}
void nfs_ios_observe_gamepad(const NFSIOSFrame *frame) {
    if (overlay && overlay->connected && frame) overlay->cockpit.observePad(*frame);
}
void nfs_ios_set_active(int a) {
    if (a) nfs_gpu_resume();
    if (overlay && overlay->active!=!!a) { overlay->active=!!a; [overlay refresh]; }
    if (!a) nfs_gpu_park();
}
void nfs_ios_snapshot(NFSIOSFrame *out) {
    if (out) *out=overlay ? [overlay take] : NFSIOSFrame{};
}
void nfs_ios_detach() {
    if (!overlay) return;
    [overlay->motion stopDeviceMotionUpdates];
    [overlay removeFromSuperview];
    overlay=nil;
}
