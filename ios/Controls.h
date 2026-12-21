#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
enum NFSMode { NFS_BUTTONS=0, NFS_GYRO=1 };
typedef struct {
    uint64_t epoch, sequence, sample_ns;
    uint32_t buttons, presses;
    float lx, ly, rx, ry, zl, zr;
} NFSIOSFrame;
// Calls on the main thread only. The window is borrowed. Snapshot consumes edges.
int nfs_ios_attach(void *uiWindow);
// Sensitivity is a 0–10 step (Smooth curve: 5 = 50 degrees, Direct: 5 = 32). Deadzone is 0–6 degrees.
void nfs_ios_configure(uint32_t mode, float sensitivity, float deadzone_deg);
void nfs_ios_calibrate(void);
void nfs_ios_set_gamepad_connected(int connected);
void nfs_ios_observe_gamepad(const NFSIOSFrame *frame);
void nfs_ios_set_active(int active);
void nfs_ios_snapshot(NFSIOSFrame *out);
void nfs_ios_detach(void);
#ifdef __cplusplus
}
#endif
