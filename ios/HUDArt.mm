#import "HUDArt.h"
#import "Settings.h"
#import <QuartzCore/QuartzCore.h>

namespace {
using namespace nfs::hud;
UIColor *tone(int zone) {
    if (zone==Brake || zone==Drift || zone==Cancel)
        return [UIColor colorWithRed:1 green:.69 blue:.25 alpha:1];
    return NFSCyan();
}
void text(NSString *s,CGFloat x,CGFloat y,CGFloat size,UIColor *ink) {
    NSDictionary *a=@{NSFontAttributeName:[UIFont systemFontOfSize:size weight:UIFontWeightHeavy],
                      NSForegroundColorAttributeName:ink};
    CGSize d=[s sizeWithAttributes:a];
    [s drawAtPoint:CGPointMake(x-d.width*.5,y-d.height*.5) withAttributes:a];
}
void icon(NSString *name,CGFloat x,CGFloat y,CGFloat size,UIColor *ink) {
    UIImage *img=[NFSSymbol(name,size) imageWithTintColor:ink renderingMode:UIImageRenderingModeAlwaysOriginal];
    [img drawAtPoint:CGPointMake(x-img.size.width*.5,y-img.size.height*.5)];
}
void glass(UIBezierPath *p,UIColor *accent,BOOL hot) {
    CGContextRef ctx=UIGraphicsGetCurrentContext();
    CGContextSaveGState(ctx);
    [p addClip];
    UIColor *upper=hot?[accent colorWithAlphaComponent:.63]:[UIColor colorWithRed:.19 green:.25 blue:.30 alpha:.68];
    UIColor *lower=[UIColor colorWithRed:.016 green:.043 blue:.07 alpha:.79];
    CGColorSpaceRef space=CGColorSpaceCreateDeviceRGB();
    NSArray *colors=@[(id)upper.CGColor,(id)lower.CGColor];
    CGGradientRef g=CGGradientCreateWithColors(space,(__bridge CFArrayRef)colors,nullptr);
    CGContextDrawLinearGradient(ctx,g,p.bounds.origin,CGPointMake(p.bounds.origin.x,CGRectGetMaxY(p.bounds)),0);
    CGGradientRelease(g); CGColorSpaceRelease(space);
    CGContextRestoreGState(ctx);
    [(hot?accent:[UIColor colorWithWhite:1 alpha:.62]) setStroke];
    p.lineWidth=hot?2:1.2; [p stroke];
}
void pedal(CGSize d,bool brake,BOOL hot) {
    CGContextRef c=UIGraphicsGetCurrentContext();
    CGContextSaveGState(c);
    CGContextTranslateCTM(c,d.width/2,d.height/2);
    CGContextRotateCTM(c,brake?-.105:.135);
    CGFloat w=d.width*(brake?.86:.69), h=d.height*(brake?.78:.885);
    CGRect plate=CGRectMake(-w/2,-h/2,w,h);
    UIColor *accent=tone(brake?Brake:Gas);
    UIBezierPath *rim=[UIBezierPath bezierPathWithRoundedRect:plate cornerRadius:12];
    glass(rim,accent,hot);
    [[UIColor colorWithWhite:1 alpha:.20] setStroke];
    UIBezierPath *inside=[UIBezierPath bezierPathWithRoundedRect:CGRectInset(plate,4,4) cornerRadius:8];
    [inside stroke];
    for (int i=-2;i<=2;i++) {
        CGFloat t=i*(brake?h:w)*.121;
        CGRect groove=brake?CGRectMake(-w*.35,t-2,w*.7,4):CGRectMake(t-2,-h*.36,4,h*.72);
        [[UIColor colorWithWhite:1 alpha:.39] setFill];
        [[UIBezierPath bezierPathWithRoundedRect:CGRectOffset(groove,0,1) cornerRadius:2] fill];
        [[UIColor colorWithWhite:.035 alpha:.78] setFill];
        [[UIBezierPath bezierPathWithRoundedRect:groove cornerRadius:2] fill];
    }
    [accent setFill];
    if (brake) {
        for(int i=-2;i<=2;i++) {
            CGFloat x=i*7, y=-h*.37;
            CGContextMoveToPoint(c,x-3,y); CGContextAddLineToPoint(c,x,y-4);
            CGContextAddLineToPoint(c,x+4,y-4); CGContextAddLineToPoint(c,x+1,y);
            CGContextClosePath(c); CGContextFillPath(c);
        }
    } else {
        [[UIBezierPath bezierPathWithRoundedRect:CGRectMake(-w*.22,-h*.44,w*.44,3) cornerRadius:1.5] fill];
    }
    CGContextRestoreGState(c);
}
void steering(CGSize d,bool right,BOOL hot) {
    CGContextRef c=UIGraphicsGetCurrentContext();
    CGContextSaveGState(c);
    CGContextTranslateCTM(c,d.width/2,d.height/2);
    CGContextScaleCTM(c,(right?1:-1)*d.width/92,d.height/86);
    UIBezierPath *shape=[UIBezierPath bezierPath];
    [shape moveToPoint:CGPointMake(-30,-29)];
    [shape addLineToPoint:CGPointMake(7,-29)];
    [shape addQuadCurveToPoint:CGPointMake(16,-25) controlPoint:CGPointMake(13,-29)];
    [shape addLineToPoint:CGPointMake(37,-5)];
    [shape addQuadCurveToPoint:CGPointMake(37,5) controlPoint:CGPointMake(42,0)];
    [shape addLineToPoint:CGPointMake(16,25)];
    [shape addQuadCurveToPoint:CGPointMake(7,29) controlPoint:CGPointMake(13,29)];
    [shape addLineToPoint:CGPointMake(-30,29)];
    [shape addQuadCurveToPoint:CGPointMake(-40,19) controlPoint:CGPointMake(-40,29)];
    [shape addLineToPoint:CGPointMake(-40,-19)];
    [shape addQuadCurveToPoint:CGPointMake(-30,-29) controlPoint:CGPointMake(-40,-29)];
    [shape closePath]; glass(shape,NFSCyan(),hot);
    CGContextSetLineJoin(c,kCGLineJoinRound); CGContextSetLineCap(c,kCGLineCapRound);
    for(int n=0;n<2;++n) {
        CGFloat x=-14+n*14;
        CGContextSetStrokeColorWithColor(c,n?UIColor.whiteColor.CGColor:NFSCyan().CGColor);
        CGContextSetLineWidth(c,n?5:3);
        CGContextMoveToPoint(c,x,-13); CGContextAddLineToPoint(c,x+14,0); CGContextAddLineToPoint(c,x,13);
        CGContextStrokePath(c);
    }
    CGContextRestoreGState(c);
}
void skid(CGFloat x,CGFloat y,CGFloat s,UIColor *ink) {
    CGContextRef c=UIGraphicsGetCurrentContext();
    CGContextSaveGState(c); CGContextTranslateCTM(c,x,y); CGContextScaleCTM(c,s,s);
    CGContextSetLineWidth(c,2.3); CGContextSetLineCap(c,kCGLineCapRound);
    CGContextSetStrokeColorWithColor(c,ink.CGColor);
    for (int i=0;i<2;i++) {
        CGFloat a=-11+i*7;
        CGContextMoveToPoint(c,a,12); CGContextAddCurveToPoint(c,a+21,2,a-8,0,a+12,-11); CGContextStrokePath(c);
    }
    CGContextMoveToPoint(c,7,-14); CGContextAddLineToPoint(c,14,-14);
    CGContextAddLineToPoint(c,13,-7); CGContextStrokePath(c);
    CGContextRestoreGState(c);
}
UIImage *art(int z,CGSize d,CGSize pixels,CGFloat scale,BOOL menu,BOOL paused,BOOL hot) {
    UIGraphicsImageRendererFormat *format=[UIGraphicsImageRendererFormat preferredFormat];
    format.scale=scale; format.opaque=NO;
    UIGraphicsImageRenderer *renderer=[[UIGraphicsImageRenderer alloc] initWithSize:pixels format:format];
    return [renderer imageWithActions:^(UIGraphicsImageRendererContext *) {
        // Scale every detail, including letter badges and icon strokes.
        CGContextScaleCTM(UIGraphicsGetCurrentContext(),pixels.width/d.width,pixels.height/d.height);
        CGFloat x=d.width*.5,y=d.height*.5;
        UIColor *accent=tone(z),*white=UIColor.whiteColor;
        if (z==Gas || z==Brake) { pedal(d,z==Brake,hot); return; }
        if (z==Left || z==Right) { steering(d,z==Right,hot); return; }
        if (z==Stick) {
            // Resting spot of the floating stick. It follows the thumb while held.
            CGFloat r=MIN(d.width,d.height)*.5-12;
            glass([UIBezierPath bezierPathWithOvalInRect:CGRectMake(x-r,y-r,2*r,2*r)],accent,hot);
            [[UIColor colorWithWhite:1 alpha:.40] setFill];
            UIRectFill(CGRectMake(x-r+14,y-1,2*r-28,2)); UIRectFill(CGRectMake(x-1,y-r+14,2,2*r-28));
            text(@"GAS",x,y-r*.62,11,white); text(@"BRAKE",x,y+r*.62,11,white);
            return;
        }
        BOOL circle=z==Nitro || z==Drift || z==Accept || z==Cancel || (menu && (z==X || z==Y));
        CGRect r=circle?CGRectMake(x-y+5,5,d.height-10,d.height-10):
            CGRectInset(CGRectMake(0,0,d.width,d.height),3,z==Slider?y-19:5);
        glass([UIBezierPath bezierPathWithRoundedRect:r cornerRadius:circle?r.size.height/2:MIN(16.,r.size.height*.5)],accent,hot);
        if (z==Slider) {
            [[UIColor colorWithWhite:1 alpha:.48] setFill]; UIRectFill(CGRectMake(22,y-1,d.width-44,2));
            for (int i=-2;i<=2;i++) UIRectFill(CGRectMake(x+i*(x-25)*.5-1,y-5,2,10));
            return;
        }
        if (menu && (z==Accept || z==Cancel || z==X || z==Y)) {
            BOOL mainAction=z==Accept || z==Cancel;
            text(z==Accept?@"A":z==Cancel?@"B":z==X?@"X":@"Y",x,mainAction?y*.81:y,y*.70,z==Cancel?accent:white);
            if (mainAction) text(z==Accept?@"OK":@"Back",x,y*1.36,y*.31,white);
            return;
        }
        NSString *badge=nil;
        switch (z) {
        case Nitro: icon(@"flame.fill",x,y-1,y*.73,hot?white:accent); badge=@"B"; break;
        case Drift: skid(x,y,y/34,hot?white:accent); badge=@"A"; break;
        case Up: icon(@"chevron.up",x,y,16,white); break;
        case Down: icon(@"chevron.down",x,y,16,white); break;
        case Back: icon(@"chevron.left",x,y,16,white); break;
        case Select: icon(@"chevron.right",x,y,16,white); break;
        case Minus: icon(@"map.fill",x-4,y,15,white); badge=@"−"; break;
        case X: icon(@"car.fill",x-4,y-3,16,white); icon(@"arrow.left.arrow.right",x-4,y+8,8,accent); badge=@"X"; break;
        case Y: icon(@"camera.fill",x-4,y,16,white); badge=@"Y"; break;
        case L: icon(menu?@"chevron.left":@"arrow.uturn.backward",x-4,y,15,white); badge=@"L"; break;
        case R: icon(menu?@"chevron.right":@"forward.end.fill",x-4,y,15,white); badge=@"R"; break;
        case LS: case RS: text(z==LS?@"LS":@"RS",x,y,13,white); break;
        case Gear: icon(@"gearshape.fill",x,y,18,white); break;
        case Pause:
            if (paused) text(@"Resume",x-6,y,14,white);
            else icon(@"pause.fill",x-4,y,16,white);
            badge=@"+"; break;
        case Pad:
            if (menu) text(@"Drive HUD",x,y,13,white);
            else icon(@"dpad.fill",x,y,19,accent);
            break;
        case Swipe:
            if (d.width>60) { text(@"EasyDrive",x-11,y,13,white); icon(@"chevron.right",d.width-22,y,11,accent); }
            else icon(@"chevron.right",x,y,13,accent);
            break;
        default: break;
        }
        if (badge) {
            CGFloat radius=circle?10:8.5;
            CGFloat a=circle?x+y*.58:d.width-11,b=circle?y*1.55:y+6;
            [[UIColor colorWithRed:.015 green:.055 blue:.085 alpha:.96] setFill];
            [[UIBezierPath bezierPathWithOvalInRect:CGRectMake(a-radius,b-radius,2*radius,2*radius)] fill];
            text(badge,a,b,circle?13:11,accent);
        }
    }];
}
}

@implementation NFSHUDKey {
    BOOL down,lit;
    int variant;
    CGFloat pixelScale;
    CGSize rendered,sourceSize;
}
- (void)configure:(int)zone frame:(CGRect)frame base:(CGSize)base menu:(BOOL)menu paused:(BOOL)paused scale:(CGFloat)scale {
    self.bounds=(CGRect){CGPointZero,frame.size};
    self.center=CGPointMake(CGRectGetMidX(frame),CGRectGetMidY(frame));
    self.userInteractionEnabled=NO;
    int key=zone+100*menu+200*paused;
    if (variant==key && pixelScale==scale && CGSizeEqualToSize(rendered,frame.size) && CGSizeEqualToSize(sourceSize,base)) return;
    sourceSize=base; rendered=frame.size; variant=key; pixelScale=scale;
    self.image=art(zone,base,rendered,scale,menu,paused,NO);
    self.highlightedImage=art(zone,base,rendered,scale,menu,paused,YES);
    self.layer.shadowColor=tone(zone).CGColor;
    self.layer.shadowRadius=6; self.layer.shadowOffset=CGSizeZero;
    self.layer.shadowPath=[UIBezierPath bezierPathWithRoundedRect:CGRectInset(self.bounds,6,6)
        cornerRadius:MIN(rendered.width,rendered.height)*.36].CGPath;
}
- (void)press:(BOOL)pressed cruise:(BOOL)cruise {
    BOOL light=pressed || cruise;
    if (light==lit && pressed==down) return;
    down=pressed; lit=light;
    self.highlighted=light;
    self.layer.shadowOpacity=pressed?.68f:cruise?.32f:0.f;
    CGFloat s=pressed?.93:1;
    [UIView animateWithDuration:pressed?.065:.12 delay:0
        options:UIViewAnimationOptionBeginFromCurrentState|UIViewAnimationOptionAllowUserInteraction
        animations:^{ self.transform=CGAffineTransformMakeScale(s,s); } completion:nil];
}
@end

@implementation NFSGyroMeter {
    UIView *segments[11],*bar,*needle;
    UIColor *normal,*amber;
    CGFloat atlasScale;
    int previous[11];
    BOOL clipped;
}
- (UIView *)part:(CGRect)frame color:(UIColor *)color {
    UIView *part=[[UIView alloc] initWithFrame:frame];
    part.backgroundColor=color;
    [self addSubview:part];
    return part;
}
- (instancetype)initWithFrame:(CGRect)frame {
    if ((self=[super initWithFrame:frame])) {
        self.userInteractionEnabled=NO;
        self.backgroundColor=[UIColor colorWithRed:.015 green:.035 blue:.06 alpha:.72];
        self.layer.cornerRadius=12;
        normal=NFSCyan();
        amber=[UIColor colorWithRed:1 green:.66 blue:.22 alpha:1];
        UIView *track=[self part:CGRectMake(51,9,78,6) color:[UIColor colorWithWhite:1 alpha:.18]];
        track.layer.cornerRadius=3;
        bar=[self part:CGRectMake(90,9,0,6) color:normal];
        [self part:CGRectMake(89.5,5,1,14) color:[UIColor colorWithWhite:1 alpha:.65]];
        needle=[self part:CGRectMake(89,6,2,12) color:UIColor.whiteColor];
        for (int i=0;i<11;++i) {
            CGFloat x=i<6?3+8*i:132+8*(i-6);
            segments[i]=[self part:CGRectMake(x,4,8,16) color:UIColor.clearColor];
            previous[i]=-1;
        }
    }
    return self;
}
- (void)didMoveToWindow {
    [super didMoveToWindow];
    if (!self.window || atlasScale==self.window.screen.scale) return;
    atlasScale=self.window.screen.scale;
    UIGraphicsImageRendererFormat *format=[UIGraphicsImageRendererFormat preferredFormat];
    format.scale=atlasScale; format.opaque=NO;
    UIGraphicsImageRenderer *renderer=[[UIGraphicsImageRenderer alloc] initWithSize:CGSizeMake(128,16) format:format];
    UIImage *atlas=[renderer imageWithActions:^(UIGraphicsImageRendererContext *) {
        NSArray *chars=@[@"0",@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@" ",@"+",@"−",@".",@"°",@"%"];
        for (int i=0;i<16;++i) text(chars[i],4+8*i,8,i==15?8:10,UIColor.whiteColor);
    }];
    for (int i=0;i<11;++i) {
        CALayer *layer=segments[i].layer;
        layer.contentsScale=atlasScale;
        layer.contents=(__bridge id)atlas.CGImage;
        int cell=previous[i]<0?MeterValues::Blank:previous[i];
        layer.contentsRect=CGRectMake(cell/16.,0,1./16.,1);
    }
}
- (void)displayValues:(const nfs::hud::MeterValues&)values {
    for (int i=0;i<11;++i) {
        int index=values.glyph[i];
        if (index==previous[i]) continue;
        previous[i]=index;
        segments[i].layer.contentsRect=CGRectMake(index/16.,0,1./16.,1);
    }
    CGFloat dx=39*values.fill;
    bar.frame=CGRectMake(90+MIN(0.,dx),9,std::abs(dx),6);
    needle.center=CGPointMake(90+38*values.marker,12);
    if (clipped!=values.clipped) {
        clipped=values.clipped;
        bar.backgroundColor=clipped?amber:normal;
    }
}
@end
