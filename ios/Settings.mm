#import "Settings.h"
#import <QuartzCore/QuartzCore.h>
#include <cmath>
#include <algorithm>
#include <cerrno>
#include "Controls.h"
#include "Steering.h"
#include <cstdlib>
#include <cstdio>
#include <initializer_list>

static NSURL *directory(NSSearchPathDirectory base,NSString *part) {
    NSFileManager *fm=NSFileManager.defaultManager;
    NSURL *url=[fm URLsForDirectory:base inDomains:NSUserDomainMask].firstObject;
    if (part.length) url=[url URLByAppendingPathComponent:part isDirectory:YES];
    NSError *err=nil;
    if (![fm createDirectoryAtURL:url withIntermediateDirectories:YES attributes:nil error:&err])
        NSLog(@"Directory unavailable %@",err);
    return url;
}
NSURL *NFSDocuments() { return directory(NSDocumentDirectory,@""); }
NSURL *NFSCache() {
    NSFileManager *fm=NSFileManager.defaultManager;
    NSURL *cache=directory(NSApplicationSupportDirectory,@"ttt2/shader-cache-v1");
    // The directory is recreated after Clear Cache. Only attempt migration
    // once, before any worker can open a cache file. Never merge two caches.
    static dispatch_once_t once;
    dispatch_once(&once,^{
        NSUserDefaults *prefs=NSUserDefaults.standardUserDefaults;
        NSString *done=@"nfsShaderCacheMigratedV1";
        if ([prefs boolForKey:done]) return;
        NSURL *old=[[fm URLsForDirectory:NSCachesDirectory inDomains:NSUserDomainMask].firstObject
            URLByAppendingPathComponent:@"NFS-ios-v1" isDirectory:YES];
        BOOL dir=NO;
        if (![fm fileExistsAtPath:old.path isDirectory:&dir] || !dir) return;
        NSArray *entries=[fm contentsOfDirectoryAtURL:cache includingPropertiesForKeys:nil options:0 error:nullptr];
        if (!entries) return;
        if (entries.count) {
            // Clearing this cache later must not resurrect the legacy one.
            [prefs setBool:YES forKey:done];
            return;
        }
        // Same app container. rename replaces an empty directory atomically.
        if (std::rename(old.fileSystemRepresentation,cache.fileSystemRepresentation)==0) {
            [prefs setBool:YES forKey:done];
            NSLog(@"Shader cache moved to Application Support");
        } else NSLog(@"Shader cache move failed (%d), original kept",errno);
    });
    NSError *error=nil;
    if (![cache setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:&error])
        NSLog(@"Could not exclude shader cache from backup %@",error);
    return cache;
}
static NSURL *settingsFile() {
    return [directory(NSApplicationSupportDirectory,@"ttt2") URLByAppendingPathComponent:@"ios_settings.plist"];
}
static NSMutableDictionary *values() {
    static NSMutableDictionary *v;
    if (!v) {
        v=[@{@"vsync":@1,
             @"gyroStyle":@0,@"gyroSens":@5,@"gyroDead":@.5,@"gyroMeter":@0,@"gyroCurve":@0,@"hudLift":@1,
             @"hudSecondary":@0,@"opacity":@.65,@"scale":@1,@"haptics":@1,@"fill":@1} mutableCopy];
        NSDictionary *saved=[NSDictionary dictionaryWithContentsOfURL:settingsFile()];
        for (NSString *k in saved) {
            id value=saved[k];
            if ([k isEqual:@"layout_buttons"] || [k isEqual:@"layout_gyro"]) {
                if ([value isKindOfClass:NSDictionary.class]) v[k]=value;
            } else if ([value isKindOfClass:NSNumber.class] && std::isfinite([value doubleValue])) v[k]=value;
        }
        if (!v[@"res"]) v[@"res"]=[v[@"hd"] boolValue]?@2:@0;
        // 540p was added in front of 720p/900p/1080p: shift a saved choice once.
        if (![v[@"resV2"] boolValue]) {
            v[@"res"]=@(std::clamp([v[@"res"] integerValue],(NSInteger)0,(NSInteger)2)+1);
            v[@"resV2"]=@1;
        }
        [v removeObjectForKey:@"coolCpu"];
        if (!v[@"fps"]) v[@"fps"]=[v[@"fast"] boolValue]?@2:@0;
        // The new travel scale is independent of legacy gain and dead.
        v[@"gyroSens"]=@(std::round(std::clamp([v[@"gyroSens"] doubleValue],0.,10.)));
        v[@"gyroDead"]=@(std::round(std::clamp([v[@"gyroDead"] doubleValue],0.,6.)*2.)/2.);
        v[@"gyroStyle"]=@(std::round(std::clamp([v[@"gyroStyle"] doubleValue],0.,1.)));
        v[@"gyroCurve"]=@(std::round(std::clamp([v[@"gyroCurve"] doubleValue],0.,1.)));
        v[@"hudLift"]=@(std::round(std::clamp([v[@"hudLift"] doubleValue],0.,2.)));
        v[@"slider"]=@(std::round(std::clamp([v[@"slider"] doubleValue],0.,2.)));
        v[@"hudSecondary"]=@(std::round(std::clamp([v[@"hudSecondary"] doubleValue],0.,2.)));
        v[@"opacity"]=@(std::round(std::clamp([v[@"opacity"] doubleValue],.1,1.)*100.)/100.);
    }
    return v;
}
static NSString *layoutKey(BOOL gyro) { return gyro?@"layout_gyro":@"layout_buttons"; }
NSDictionary *NFSReadLayout(BOOL gyro) { return values()[layoutKey(gyro)] ?: @{}; }
BOOL NFSSaveLayout(BOOL gyro,NSDictionary *layout) {
    NSMutableDictionary *next=[values() mutableCopy];
    NSString *key=layoutKey(gyro);
    next[key]=[layout copy];
    if (![next writeToURL:settingsFile() atomically:YES]) return NO;
    values()[key]=next[key];
    return YES;
}
double NFSValue(NSString *key) {
    id value=values()[key];
    return [value isKindOfClass:NSNumber.class]?[value doubleValue]:0.;
}
static NSInteger optionIndex(NSString *key,NSInteger count) {
    return std::clamp((NSInteger)std::llround(NFSValue(key)),(NSInteger)0,count-1);
}
void NFSSet(NSString *key,double value) {
    values()[key]=@(value);
    if (![values() writeToURL:settingsFile() atomically:YES]) NSLog(@"Settings could not be saved");
}
void NFSPrepare() {
    directory(NSDocumentDirectory,@"Game");
    setenv("TTT2_SAVE_DIR",directory(NSDocumentDirectory,@"Saves").fileSystemRepresentation,1);
    setenv("XDG_CONFIG_HOME",directory(NSApplicationSupportDirectory,@"").fileSystemRepresentation,1);
    setenv("XDG_CACHE_HOME",NFSCache().fileSystemRepresentation,1);
    setenv("CAFE_RPX","Hawaii.rpx",1);
    unsetenv("NFS_WUA_UPDATE");
    setenv("TTT2_GPU","metal",1);
    setenv("TTT2_FULLSCREEN","1",1);
    setenv("NFS_ANALOG_TRIGGERS","1",1);
    setenv("MTL_HUD_ENABLED",NFSValue(@"hud")?"1":"0",1);
}
void NFSApply(CGSize size) {
    NFSPrepare();
    const NSInteger fpsMode=optionIndex(@"fps",3);
    const NSInteger res=optionIndex(@"res",4);
    const bool native60=fpsMode==2, frameGen=fpsMode==1;
    const bool fx=NFSValue(@"fx")!=0;
    constexpr const char *scales[]={"0.75","1","1.25","1.5"};
    setenv("TTT2_SCALE",scales[res],1);
    setenv("TTT2_FPS",native60?"60":"30",1);
    setenv("NFS_ASPECT",NFSValue(@"fill")?"auto":"16:9",1);
    char ratio[48];
    snprintf(ratio,sizeof ratio,"%.9f",size.width/MAX(size.height,1.));
    setenv("NFS_IOS_ASPECT",ratio,1);
    setenv("NFS_FILL","0",1);
    setenv("NFS_METALFX",fx?"1":"0",1);
    setenv("NFS_METALFX_PRESET","off",1);
    unsetenv("NFS_METALFX_TEMPORAL");
    unsetenv("NFS_REPLAY60");
    for (auto key : {"NFS_GX2_DL_NOLOCK","NFS_TBDR_BARRIERS","NFS_DEFER_CLEAR","NFS_SWAP_AB",
          "NFS_TBDR_OPT","NFS_COALESCE_SUBMIT","NFS_SKIP_DRC_RENDER","NFS_PASS_MERGE2",
          "TTT2_ASYNC_SHADERS","NFS_PRECOMPILE"}) setenv(key,"1",1);
    if (NFSValue(@"onecore")) unsetenv("NFS_LOCK_SPLIT"); else setenv("NFS_LOCK_SPLIT","g120",1);
    setenv("NFS_CUBE_THROTTLE","3",1);
    setenv("NFS_ANISO","2",1);
    setenv("TTT2_QUEUED_PIPELINES","64",1);
    setenv("TTT2_LATE_PIPELINES","64",1);
    setenv("TTT2_SHADER_THREADS","3",1);
    // Both 60 modes use the fast render path, but only Native 60 may
    // own game pacing and the native-only presentation queue.
    for (auto key : {"NFS_METAL_PRESENT_THREAD","NFS_LOCK_BACKOFF","NFS_PM4_BULK","NFS_DEPTH_VIEWS",
        "NFS_THREAD_QOS","NFS_DRAW_CACHE","NFS_HD60_TILES","NFS_HD60_COPIES",
        "NFS_GPU1080_HALF_REFL","NFS_GPU1080_HALF_FX","NFS_GPU1080_FAST_CUBE"}) {
        if (native60 || frameGen) setenv(key,"1",1); else unsetenv(key);
    }
    for (auto key : {"NFS_TRUE60","NFS_N60_TIMES","NFS_N60_PRESENT","NFS_N60_FAST_DRAW",
        "NFS_N60_GLOCK_DIRECT","NFS_N60_PACE","NFS_N60J_WAKE","NFS_N60L_FAST_RESV",
        "NFS_N60L_CLOCK_SLEEP","NFS_GPU1080_PACE_FIX","NFS_PRES_DEDICATED_QUEUE","NFS_PRES_PACING",
        "NFS_BT_CP_OPT","NFS_N60L_AX_CORE0","NFS_N60L_FAST_SYNC","NFS_HD60_METALFX",
        "NFS_N60_PANEL_DIRECT","NFS_GPU1080_BLIT_PRESENT"}) {
        if (native60) setenv(key,"1",1); else unsetenv(key);
    }
    setenv("NFS_BT_THERMAL","0",1);
    unsetenv("NFS_BT_CP_ECORE"); // Cool CPU mode raised CP encode to 13-18 ms on device
    if (native60) {
        setenv("NFS_IOS_VSYNC_PACE",NFSValue(@"vsync")?"1":"0",1);
    } else {
        unsetenv("NFS_IOS_VSYNC_PACE");
    }
    if (frameGen) {
        constexpr const char *interpScale[]={"1","1","0.75","0.67"};
        setenv("NFS_METALFX_INTERP","1",1);
        setenv("NFS_INTERP_SCALE",interpScale[res],1);
        unsetenv("NFS_N60_PANEL");
        unsetenv("NFS_SMOOTH60");
    } else {
        unsetenv("NFS_METALFX_INTERP");
        unsetenv("NFS_INTERP_SCALE");
        setenv("NFS_N60_PANEL",native60?"1":"0",1);
        setenv("NFS_SMOOTH60","0",1);
    }
    if (native60 || frameGen) unsetenv("NFS_ADAPTIVE_FLIP");
    else setenv("NFS_ADAPTIVE_FLIP","1",1);
}

UILabel *NFSText(NSString *text,CGFloat size,BOOL bold) {
    UILabel *l=[UILabel new];
    l.text=text; l.numberOfLines=0; l.textColor=UIColor.whiteColor;
    l.font=[UIFont systemFontOfSize:size weight:bold?UIFontWeightBold:UIFontWeightRegular];
    return l;
}
UIColor *NFSCyan() { return [UIColor colorWithRed:.90 green:.13 blue:.20 alpha:1]; }
UIColor *NFSMuted() { return [UIColor colorWithRed:.66 green:.69 blue:.74 alpha:1]; }
UIImage *NFSSymbol(NSString *name,CGFloat size) {
    UIImageSymbolConfiguration *style=[UIImageSymbolConfiguration configurationWithPointSize:size weight:UIImageSymbolWeightSemibold];
    return [UIImage systemImageNamed:name withConfiguration:style] ?: [UIImage systemImageNamed:@"circle" withConfiguration:style];
}
UILabel *NFSLine(NSString *text,CGFloat size,BOOL bold) {
    UILabel *l=NFSText(text,size,bold);
    l.numberOfLines=1;
    l.adjustsFontSizeToFitWidth=YES;
    l.minimumScaleFactor=.83;
    l.lineBreakMode=NSLineBreakByTruncatingTail;
    [l setContentCompressionResistancePriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    return l;
}
UIStackView *NFSStack(NSArray<UIView *> *views,CGFloat spacing,BOOL horizontal) {
    UIStackView *v=[[UIStackView alloc] initWithArrangedSubviews:views];
    v.axis=horizontal?UILayoutConstraintAxisHorizontal:UILayoutConstraintAxisVertical;
    v.alignment=horizontal?UIStackViewAlignmentCenter:UIStackViewAlignmentFill;
    v.spacing=spacing;
    return v;
}
void NFSCard(UIView *v) {
    v.backgroundColor=[UIColor colorWithRed:.09 green:.098 blue:.118 alpha:.94];
    v.layer.cornerRadius=16;
    v.layer.cornerCurve=kCACornerCurveContinuous;
    v.layer.borderWidth=1/UIScreen.mainScreen.scale;
    v.layer.borderColor=[UIColor colorWithWhite:1 alpha:.12].CGColor;
}
void NFSPin(UIView *child,UIView *parent,CGFloat inset) {
    child.translatesAutoresizingMaskIntoConstraints=NO;
    [parent addSubview:child];
    [NSLayoutConstraint activateConstraints:@[
        [child.topAnchor constraintEqualToAnchor:parent.topAnchor constant:inset],
        [child.leadingAnchor constraintEqualToAnchor:parent.leadingAnchor constant:inset],
        [child.trailingAnchor constraintEqualToAnchor:parent.trailingAnchor constant:-inset],
        [child.bottomAnchor constraintEqualToAnchor:parent.bottomAnchor constant:-inset]]];
}
UIScrollView *NFSScroll(UIView *content) {
    UIScrollView *scroll=[UIScrollView new];
    scroll.contentInsetAdjustmentBehavior=UIScrollViewContentInsetAdjustmentNever;
    scroll.showsVerticalScrollIndicator=NO;
    scroll.delaysContentTouches=NO;
    [scroll addSubview:content]; content.translatesAutoresizingMaskIntoConstraints=NO;
    UILayoutGuide *g=scroll.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [content.topAnchor constraintEqualToAnchor:g.topAnchor],
        [content.bottomAnchor constraintEqualToAnchor:g.bottomAnchor constant:-8],
        [content.leadingAnchor constraintEqualToAnchor:g.leadingAnchor],
        [content.trailingAnchor constraintEqualToAnchor:g.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor]]];
    return scroll;
}
UIButton *NFSButton(NSString *title,void (^action)(void)) {
    UIButtonConfiguration *c=[UIButtonConfiguration plainButtonConfiguration];
    c.title=title; c.imagePadding=7;
    c.baseForegroundColor=UIColor.whiteColor;
    c.contentInsets=NSDirectionalEdgeInsetsMake(8,12,8,12);
    c.background.backgroundColor=[UIColor colorWithWhite:1 alpha:.07];
    c.background.strokeWidth=1/UIScreen.mainScreen.scale;
    c.background.strokeColor=[UIColor colorWithWhite:1 alpha:.16];
    c.cornerStyle=UIButtonConfigurationCornerStyleFixed;
    c.background.cornerRadius=12;
    UIButton *b=[UIButton buttonWithConfiguration:c primaryAction:[UIAction actionWithHandler:^(UIAction *){ action(); }]];
    b.titleLabel.numberOfLines=1;
    b.titleLabel.adjustsFontSizeToFitWidth=YES;
    b.titleLabel.minimumScaleFactor=.82;
    NSLayoutConstraint *height=[b.heightAnchor constraintGreaterThanOrEqualToConstant:44];
    height.priority=999; height.active=YES;
    return b;
}
UISegmentedControl *NFSSegments(NSArray<NSString *> *titles,NSInteger index) {
    UISegmentedControl *s=[[UISegmentedControl alloc] initWithItems:titles];
    s.selectedSegmentIndex=index;
    s.backgroundColor=[UIColor colorWithRed:.045 green:.05 blue:.065 alpha:.95];
    s.selectedSegmentTintColor=NFSCyan();
    UIFont *font=[UIFont systemFontOfSize:14 weight:UIFontWeightSemibold];
    [s setTitleTextAttributes:@{NSFontAttributeName:font,NSForegroundColorAttributeName:NFSMuted()} forState:UIControlStateNormal];
    [s setTitleTextAttributes:@{NSFontAttributeName:font,NSForegroundColorAttributeName:UIColor.whiteColor} forState:UIControlStateSelected];
    [s.heightAnchor constraintEqualToConstant:40].active=YES;
    return s;
}

namespace {
using Change = void (^)(NSString *);
NSString *reading(NSString *key,float value) {
    if ([key isEqual:@"gyroSens"]) {
        int step=int(std::lround(value));
        return [NSString stringWithFormat:@"%d · %d°",step,NFSSteering::lockFor(step,int(NFSValue(@"gyroCurve")))];
    }
    if ([key isEqual:@"gyroDead"]) return [NSString stringWithFormat:@"%.1f°",value];
    if ([key isEqual:@"scale"]) return value<.94?@"Compact":value>1.06?@"Large":@"Medium";
    return [NSString stringWithFormat:@"%.0f%%",value*100];
}
// A normal function gives the escaping UIAction its own retained callback.
// The callback captures a weak view/controller, never a reference to a layout lambda.
void bindSetting(UIControl *control,NSString *key,UILabel *readout,Change changed) {
    UIAction *action=[UIAction actionWithHandler:^(UIAction *event) {
        id sender=event.sender;
        double value=0;
        if ([sender isKindOfClass:UISegmentedControl.class])
            value=[(UISegmentedControl *)sender selectedSegmentIndex];
        else if ([sender isKindOfClass:UISwitch.class]) value=[(UISwitch *)sender isOn];
        else if ([sender isKindOfClass:UISlider.class]) {
            UISlider *s=sender;
            value=s.value;
            if ([key isEqual:@"scale"]) value=.88+.12*std::round((value-.88)/.12);
            else if ([key isEqual:@"gyroDead"]) value=std::round(value*2.)/2.;
            else if ([key isEqual:@"gyroSens"]) value=std::round(value);
            else value=std::round(value*100)/100.;
            readout.text=reading(key,value);
            s.accessibilityValue=readout.text;
            if (s.tracking) {
                if (NFSValue(key)!=value) {
                    values()[key]=@(value);
                    if (changed) changed(key);
                }
                return;
            }
            s.value=value;
        } else return;
        NFSSet(key,value);
        if (changed) changed(key);
    }];
    [control addAction:action forControlEvents:UIControlEventValueChanged];
    if (readout) {
        [control addAction:[UIAction actionWithHandler:^(UIAction *event) {
            UISlider *s=event.sender;
            s.value=NFSValue(key);
            NFSSet(key,NFSValue(key));
        }] forControlEvents:UIControlEventTouchUpInside|UIControlEventTouchUpOutside|UIControlEventTouchCancel];
    }
}
UIView *option(NSString *title,NSString *sub,UIView *accessory,BOOL compact) {
    UILabel *caption=NFSLine(title,compact?15:17,YES);
    UILabel *hint=NFSLine(sub,compact?12:13,NO); hint.textColor=NFSMuted();
    if (!compact && sub.length>32) {
        hint.numberOfLines=2;
        hint.adjustsFontSizeToFitWidth=NO;
        hint.lineBreakMode=NSLineBreakByWordWrapping;
    }
    UIStackView *name=NFSStack(@[caption,hint],4,NO);
    [name.widthAnchor constraintGreaterThanOrEqualToConstant:compact?124:170].active=YES;
    [accessory setContentCompressionResistancePriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
    UIStackView *line=NFSStack(@[name,accessory],12,YES);
    [line.heightAnchor constraintGreaterThanOrEqualToConstant:compact?54:62].active=YES;
    if ([accessory isKindOfClass:UIControl.class]) accessory.accessibilityLabel=title;
    return line;
}
UIView *group(NSString *title,NSString *symbol,NSArray<UIView *> *rows) {
    UIImageView *icon=[[UIImageView alloc] initWithImage:NFSSymbol(symbol,14)];
    icon.tintColor=NFSCyan();
    icon.contentMode=UIViewContentModeScaleAspectFit;
    [icon.widthAnchor constraintEqualToConstant:18].active=YES;
    [icon.heightAnchor constraintEqualToConstant:18].active=YES;
    [icon setContentHuggingPriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
    UILabel *caption=NFSLine(title,12,YES); caption.textColor=NFSCyan();
    caption.font=[UIFont monospacedSystemFontOfSize:12 weight:UIFontWeightBold];
    UIStackView *list=NFSStack(@[NFSStack(@[icon,caption],8,YES)],0,NO);
    [list setCustomSpacing:6 afterView:list.arrangedSubviews.firstObject];
    for (UIView *row in rows) {
        if (row!=rows.firstObject) {
            UIView *rule=[UIView new]; rule.backgroundColor=[UIColor colorWithWhite:1 alpha:.11];
            [rule.heightAnchor constraintEqualToConstant:1/UIScreen.mainScreen.scale].active=YES;
            [list addArrangedSubview:rule];
        }
        [list addArrangedSubview:row];
    }
    UIView *card=[UIView new]; NFSCard(card);
    NFSPin(list,card,16);
    return card;
}
}
UIView *NFSOptions(NFSPage page, Change changed) {
    const BOOL compact=page==NFSPage::Drawer;
    const CGFloat width=compact?194:222;
    auto choice=[=](NSString *title,NSString *sub,NSString *key,NSArray *items=nil) {
        UIControl *control;
        if (items) {
            control=NFSSegments(items,optionIndex(key,items.count));
            BOOL rates=[key isEqual:@"fps"];
            if (rates || [key isEqual:@"hudSecondary"] || [key isEqual:@"res"])
                ((UISegmentedControl *)control).apportionsSegmentWidthsByContent=YES;
            CGFloat controlWidth=rates?286:[key isEqual:@"res"]?260:([key isEqual:@"hudSecondary"]?222:width);
            [control.widthAnchor constraintEqualToConstant:controlWidth].active=YES;
        } else {
            UISwitch *s=[UISwitch new];
            s.on=NFSValue(key)!=0; s.onTintColor=NFSCyan();
            s.thumbTintColor=UIColor.whiteColor;
            control=s;
        }
        bindSetting(control,key,nil,changed);
        return option(title,sub,control,compact);
    };
    auto range=[=](NSString *title,NSString *sub,NSString *key,float lo,float hi) {
        UISlider *s=[UISlider new]; s.minimumValue=lo; s.maximumValue=hi; s.value=NFSValue(key);
        s.minimumTrackTintColor=NFSCyan();
        s.maximumTrackTintColor=[UIColor colorWithWhite:1 alpha:.18];
        s.accessibilityLabel=title;
        UILabel *value=NFSLine(reading(key,s.value),13,YES);
        s.accessibilityValue=value.text;
        value.font=[UIFont monospacedDigitSystemFontOfSize:13 weight:UIFontWeightSemibold];
        value.textAlignment=NSTextAlignmentRight; value.textColor=NFSCyan();
        CGFloat numberWidth=[key isEqual:@"gyroSens"]?68:([key isEqual:@"scale"]?64:48);
        [value.widthAnchor constraintEqualToConstant:numberWidth].active=YES;
        UIStackView *slider=NFSStack(@[s,value],10,YES);
        [slider.widthAnchor constraintEqualToConstant:width].active=YES;
        bindSetting(s,key,value,changed);
        return option(title,sub,slider,compact);
    };
    if (page==NFSPage::Graphics) return NFSStack(@[
        group(@"DISPLAY",@"display",@[
            choice(@"Frame rate",@"Frame Gen 60 runs coolest on iPadOS 26+",@"fps",@[@"30 fps",@"Frame Gen 60",@"Native 60"]),
            choice(@"VSync pace",@"Even frame timing in Native 60",@"vsync"),
            choice(@"Resolution",@"540p + MetalFX stays coolest in Native 60",@"res",@[@"540p",@"720p",@"900p",@"1080p"]),
            choice(@"Screen fit",@"Expand the field of view",@"fill",@[@"16:9",@"Fill iPad"])]),
        group(@"RENDERING",@"square.3.layers.3d",@[
            choice(@"MetalFX Spatial",@"Upscale to the display",@"fx"),
            choice(@"Metal HUD",@"Show GPU performance",@"hud")])],16,NO);
    if (page==NFSPage::System) return NFSStack(@[
        group(@"STARTUP",@"power",@[
            choice(@"Auto-launch",@"Start after four seconds",@"launch"),
            choice(@"CPU threads",@"Use one core for testing",@"onecore",@[@"Multi",@"1 core"])]),
        group(@"CONTROLLER",@"gamecontroller",@[
            choice(@"Stick clicks",@"Show LS and RS on the HUD",@"raw")]),
        group(@"TOUCH GUIDE",@"hand.tap",@[
            NFSStack(@[NFSLine(@"A   Drift or confirm      B   Nitro or back",15,YES),
                       NFSLine(@"X   Switch car              Y   Camera or skip",15,YES),
                       NFSLine(@"L   Look back               R   Track or horn",15,YES),
                       ({ UILabel *l=NFSText(@"EasyDrive: tap or swipe right to select, up/down to scroll, left to exit.",14,NO); l.textColor=NFSMuted(); l; }),
                       ({ UILabel *l=NFSText(@"Tap the D-pad icon at top-right anytime to navigate menus without pausing.",14,NO); l.textColor=NFSMuted(); l; })],12,NO)])],16,NO);
    NSArray *drive=@[
        choice(@"Steering",@"Touch or tilt",@"mode",@[@"Buttons",@"Gyro"]),
        choice(@"Button style",@"Arrows, slider or joystick",@"slider",@[@"Arrows",@"Slider",@"Joystick"]),
        choice(@"Auto-Gas",@"Brake overrides gas",@"gas"),
        choice(@"EasyDrive",@"Top-left navigation",@"pad",@[@"Swipes",@"D-pad"])];
    NSMutableArray *tilt=[NSMutableArray arrayWithArray:@[
        choice(@"Motion style",@"Dip edge or rotate",@"gyroStyle",@[@"Bank",@"Wheel"]),
        choice(@"Tilt curve",@"Smooth is gentle near center",@"gyroCurve",@[@"Smooth",@"Direct"]),
        range(@"Sensitivity",@"Step · full turn angle",@"gyroSens",0,10),
        range(@"Deadzone",@"Center • 0.5° steps",@"gyroDead",0,6),
        choice(@"Steering meter",@"Tilt and stick output",@"gyroMeter")]];
    if (compact) [tilt addObject:NFSButton(@"Center gyro",^{ nfs_ios_calibrate(); })];
    UIView *editor;
    if (compact) {
        editor=NFSButton(@"Customize HUD",^{ if (changed) changed(@"customizeHUD"); });
    } else {
        UILabel *note=NFSText(@"Customize HUD   ·   Open the gear in game or Controls Lab to move and resize each button. Buttons and Gyro save separately.",14,NO);
        note.textColor=NFSMuted();
        editor=note;
    }
    return NFSStack(@[group(@"DRIVING",@"steeringwheel",drive),
        group(@"TOUCH HUD",@"hand.tap",@[
            range(@"Button size",@"Thumb controls",@"scale",.88,1.12),
            choice(@"Control height",@"Raise to keep the map clear",@"hudLift",@[@"Low",@"Mid",@"High"]),
            range(@"HUD opacity",@"Control visibility",@"opacity",.1,1),
            choice(@"Secondary buttons",@"X, Y, Map, L and R",@"hudSecondary",@[@"Follow HUD",@"Dim",@"Hide"]),
            choice(@"Haptics",@"Light tap on press",@"haptics"),editor]),
        group(@"GYRO",@"rotate.3d",tilt)],14,NO);
}
