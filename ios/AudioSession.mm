#import <AVFoundation/AVFoundation.h>
#import "AudioSession.h"
#include "host/audio.h"

namespace {
NSMutableArray *tokens;
bool foreground, interrupted, opened;
void synchronizeAudio() {
    if (!tokens) return;
    using namespace cafe::host;
    if (!foreground || interrupted) { ios_audio_pause(true); return; }
    AVAudioSession *s=AVAudioSession.sharedInstance;
    NSError *error=nil;
    if (![s setCategory:AVAudioSessionCategoryPlayback error:&error] ||
        ![s setActive:YES error:&error]) {
        ios_audio_pause(true);
        NSLog(@"Audio session unavailable %@",error);
        return;
    }
    [s setPreferredSampleRate:48000 error:nil];
    if (s.maximumOutputNumberOfChannels>=2) [s setPreferredOutputNumberOfChannels:2 error:nil];
    if (!opened) { open_audio(); opened=true; }
    ios_audio_pause(false);
}
}
void NFSAudioStart() {
    if (tokens) return;
    tokens=[NSMutableArray array];
    NSNotificationCenter *nc=NSNotificationCenter.defaultCenter;
    auto watch=[&](NSString *name,void (^action)(NSNotification *)) {
        [tokens addObject:[nc addObserverForName:name object:nil queue:nil usingBlock:^(NSNotification *note) {
            dispatch_async(dispatch_get_main_queue(),^{ if (tokens) action(note); });
        }]];
    };
    watch(AVAudioSessionInterruptionNotification,^(NSNotification *note){
        interrupted=[note.userInfo[AVAudioSessionInterruptionTypeKey] unsignedIntegerValue]==AVAudioSessionInterruptionTypeBegan;
        synchronizeAudio();
    });
    watch(AVAudioSessionRouteChangeNotification,^(NSNotification *note){
        auto reason=[note.userInfo[AVAudioSessionRouteChangeReasonKey] unsignedIntegerValue];
        if (reason==AVAudioSessionRouteChangeReasonNewDeviceAvailable ||
            reason==AVAudioSessionRouteChangeReasonOldDeviceUnavailable) {
            cafe::host::ios_audio_pause(true);
            synchronizeAudio(); // SDL follows the default playback device.
        }
    });
    watch(AVAudioSessionMediaServicesWereResetNotification,^(NSNotification *){
        cafe::host::close_audio();
        opened=interrupted=false;
        synchronizeAudio();
    });
    NFSAudioActive(true);
}
void NFSAudioActive(bool active) { foreground=active; synchronizeAudio(); }
void NFSAudioStop() {
    for (id token in tokens) [NSNotificationCenter.defaultCenter removeObserver:token];
    tokens=nil;
    cafe::host::close_audio();
    opened=foreground=interrupted=false;
    [AVAudioSession.sharedInstance setActive:NO error:nil];
}
