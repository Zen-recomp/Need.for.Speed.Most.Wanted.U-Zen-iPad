"""Loudness matching of decoded sounds (int16 [channels, samples]): bring a clip to another clip's level, so that a
sound taken from one game plays as loud as the one it stands in for.

Level = active RMS: the RMS over the WINDOW-second windows (half overlapping) whose own RMS lies within ACTIVE_DB of
the loudest window's, so that silence before, after and inside a clip does not count. match() scales a clip to a
target level by one gain (at most MAX_GAIN_DB up), then, where the scaled peaks pass the ceiling, lowers them with a
limiter (no wave shaping): the gain each sample needs is held over HOLD seconds on either side (a running minimum)
and smoothed over the same span, so it reaches its least on every over-ceiling sample and returns to 1 within
2 x HOLD. The level after limiting is a little below the target on clips whose peaks were limited (level() tells).

Written for this project (numpy only).
"""
import numpy as np

WINDOW = 0.03           # seconds
ACTIVE_DB = 20.0
MAX_GAIN_DB = 12.0
CEILING = 0.97          # of full scale
HOLD = 0.0025           # seconds
FULL = 32768.0


def level(a, rate):
    """The active RMS of int16 [channels, samples] (or [samples]) at `rate`: 0.0 for silence."""
    a = np.asarray(a, np.float64)
    if a.ndim == 1:
        a = a[None, :]
    power = (a ** 2).mean(0)
    n = max(1, int(round(WINDOW * rate)))
    if power.size < n:
        return float(np.sqrt(power.mean())) if power.size else 0.0
    hop = max(1, n // 2)
    c = np.concatenate(([0.0], np.cumsum(power)))
    starts = np.arange(0, power.size - n + 1, hop)
    windows = (c[starts + n] - c[starts]) / n
    top = windows.max()
    if top <= 0:
        return 0.0
    keep = windows >= top * 10 ** (-ACTIVE_DB / 10)
    return float(np.sqrt(windows[keep].mean()))


def _running(x, radius, op):
    if radius <= 0:
        return x
    p = np.pad(x, radius, mode='edge')
    view = np.lib.stride_tricks.sliding_window_view(p, 2 * radius + 1)
    return op(view, axis=1)


def match(a, rate, target, max_gain_db=MAX_GAIN_DB, ceiling=CEILING):
    """int16 [channels, samples] scaled to active RMS `target` (gain at most max_gain_db up; any gain down), peaks
    limited to `ceiling` of full scale -> (int16 [channels, samples], the gain applied before limiting, the share of
    samples the limiter lowered)."""
    a = np.asarray(a, np.float64)
    single = a.ndim == 1
    if single:
        a = a[None, :]
    now = level(a, rate)
    if now <= 0 or target <= 0:
        out = np.clip(np.round(a), -32768, 32767).astype(np.int16)
        return (out[0] if single else out), 1.0, 0.0
    gain = min(target / now, 10 ** (max_gain_db / 20))
    y = a * gain
    peak = np.abs(y).max(0)
    limit = ceiling * FULL
    need = np.minimum(1.0, limit / np.maximum(peak, 1e-9))
    lowered = 0.0
    if need.min() < 1.0:
        r = max(1, int(round(HOLD * rate)))
        g = _running(need, r, np.min)
        g = _running(g, r, np.mean)
        g = np.minimum(g, need)                     # (guards the ends of the clip)
        y = y * g
        lowered = float((g < 0.999).mean())
    out = np.clip(np.round(y), -32768, 32767).astype(np.int16)
    return (out[0] if single else out), float(gain), lowered
