#pragma once
#import <UIKit/UIKit.h>
NSURL *NFSDocuments(void);
NSURL *NFSCache(void);
double NFSValue(NSString *key);
void NFSSet(NSString *key,double value);
NSDictionary *NFSReadLayout(BOOL gyro);
BOOL NFSSaveLayout(BOOL gyro,NSDictionary *layout);
void NFSPrepare(void);
void NFSApply(CGSize size);
UILabel *NFSText(NSString *text, CGFloat size, BOOL bold);
UIButton *NFSButton(NSString *title, void (^action)(void));
enum class NFSPage { Graphics, Controls, System, Drawer };
UIView *NFSOptions(NFSPage page, void (^changed)(NSString *key));
UIColor *NFSCyan(void);
UIColor *NFSMuted(void);
UIImage *NFSSymbol(NSString *name,CGFloat size);
UILabel *NFSLine(NSString *text,CGFloat size,BOOL bold);
UIStackView *NFSStack(NSArray<UIView *> *views, CGFloat spacing, BOOL horizontal);
void NFSCard(UIView *v);
void NFSPin(UIView *child,UIView *parent,CGFloat inset);
UIScrollView *NFSScroll(UIView *content);
UISegmentedControl *NFSSegments(NSArray<NSString *> *titles,NSInteger index);
