#pragma once
#import <UIKit/UIKit.h>
#import "HUDLayout.h"

// Cache the two Retina images for the current size and role on each key.
@interface NFSHUDKey : UIImageView
- (void)configure:(int)zone frame:(CGRect)frame base:(CGSize)base menu:(BOOL)menu paused:(BOOL)paused scale:(CGFloat)scale;
- (void)press:(BOOL)pressed cruise:(BOOL)cruise;
@end

@interface NFSGyroMeter : UIView
- (void)displayValues:(const nfs::hud::MeterValues&)values;
@end
