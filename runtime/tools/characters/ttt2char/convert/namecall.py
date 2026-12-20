"""A name call for a fighter no announcer ever called, made from the player's own recordings (numpy only).

The select screen calls each fighter's name (convert/voice.name_call). Tekken 8's announcer has no call of Azazel
(no Play_syvo_name_GOT): his is his name as another fighter says it alone at the end of a line (Claudio's intro line
against him, tekken8/voice.Clips): last_word() finds it after the line's last pause, called() brings it to the
loudness of TTT2's own calls and the select bank's sample rate (RATE: no further resampling by voice._audio).
Gon's is joined from two of TTT2's own calls (made_call, below).

Nothing here is a voice of its own: every sample comes from the games' recordings, only cut, joined, turned up and
resampled.

Written for this project (no third-party code).
"""
import numpy as np

RATE = 44100            # the select bank's name calls' sample rate (se_Slt_StartChar: 44.1 kHz IDSP, every one)
PEAK = -0.1             # dBFS: the highest a call's true peak is turned up to by gain alone
LIMIT = -0.8            # dBFS: the limiter's ceiling (room for the overs between samples a resampling makes)
MOST_LIMITED = 3.0      # dB: the most the limiter takes off a peak (more boost than that is given up)
PAUSE = 0.3             # s of digital silence that end a line's last word but one


def last_word(samples, rate, pause=PAUSE):
    """The last stretch of sound of a mono int16 line after its last pause (`pause` s or more of exact zeros: the
    silence Tekken 8's lines are padded with), as int16; None when the line has no such pause before its last
    sound."""
    x = np.asarray(samples).reshape(-1)
    loud = np.nonzero(x)[0]
    if not len(loud):
        return None
    end = loud[-1] + 1
    gaps = np.nonzero(np.diff(loud) >= int(round(pause * rate)) + 1)[0]
    if not len(gaps):
        return None
    return x[loud[gaps[-1] + 1]:end].astype(np.int16)


def sinc_resample(x, rate_in, rate_out, zeros=32, beta=9.0, cutoff=0.95):
    """x (float) at rate_out by windowed-sinc interpolation (a Kaiser window, `zeros` zero crossings each side of the
    lower rate's Nyquist frequency; cutoff the fraction of it kept): band-limited, unlike a linear one."""
    x = np.asarray(x, np.float64)
    if rate_in == rate_out:
        return x.copy()
    ratio = float(rate_out) / float(rate_in)
    fc = cutoff * min(1.0, ratio)
    half = zeros / fc
    K = 2 * int(np.ceil(half)) + 2
    M = int(round(len(x) * ratio))
    xp = np.concatenate([np.zeros(K), x, np.zeros(K)])
    y = np.empty(M)
    norm = np.i0(beta)
    for s in range(0, M, 2048):
        m = np.arange(s, min(M, s + 2048))
        u = m / ratio
        n0 = np.floor(u).astype(np.int64) - K // 2 + 1
        idx = n0[:, None] + np.arange(K)[None, :]
        d = u[:, None] - idx
        z = d / half
        w = np.where(np.abs(z) < 1, np.i0(beta * np.sqrt(np.clip(1 - z * z, 0, None))) / norm, 0.0)
        h = fc * np.sinc(fc * d) * w
        y[s:s + len(m)] = (xp[np.clip(idx + K, 0, len(xp) - 1)] * h).sum(1)
    return y


def true_peak_db(x, rate):
    """The highest level (dBFS) of x between its samples too (four times oversampled)."""
    return 20 * np.log10(np.abs(sinc_resample(x, rate, rate * 4)).max() + 1e-12)


def peak_limit(x, rate, ceiling_db=LIMIT, boost_db=0.0, max_gr_db=MOST_LIMITED, attack=0.0015, release=0.06):
    """x turned up by boost_db under a gain that keeps it below the ceiling: it comes down over `attack` s before a
    peak (looking ahead) and recovers over `release` s; it takes at most max_gr_db off (the boost is lowered by
    0.25 dB steps until it fits) -> (y, the boost given in dB, the most taken off in dB)."""
    c = 10 ** (ceiling_db / 20)
    for _ in range(20):
        y = x * 10 ** (boost_db / 20)
        need = np.minimum(1.0, c / np.maximum(np.abs(y), 1e-12))
        a = max(1, int(attack * rate))
        pad = np.concatenate([need, np.ones(a)])
        mins = np.array([pad[i:i + a + 1].min() for i in range(len(need))])
        g = np.empty_like(mins)
        k = np.exp(-1.0 / (release * rate))
        cur = 1.0
        for i, m in enumerate(mins):
            cur = m if m < cur else (1 - k) * m + k * cur
            g[i] = cur
        # the attack: the gain smoothed over its window (no clicks), never above the gain needed
        ker = np.ones(a) / a
        g2 = np.minimum(np.convolve(np.concatenate([np.ones(a), g]), ker, 'valid')[:len(g)], g)
        gr = -20 * np.log10(g2.min())
        if gr <= max_gr_db + 1e-6 or boost_db <= 0:
            return np.clip(y * g2, -c, c), boost_db, gr
        boost_db -= 0.25
    return np.clip(x, -c, c), 0.0, 0.0


def called(word, rate, gain_db):
    """A word (int16) as a name call: turned up by gain_db (what brings it to TTT2's calls' loudness, their median
    -13.2 LUFS), by gain alone as far as its true peak reaches PEAK, the rest by peak_limit; 16-bit at the call's
    rate, then at RATE -> int16."""
    x = np.asarray(word, np.float64) / 32768.0
    g = min(gain_db, PEAK - true_peak_db(x, rate))
    y = x * 10 ** (g / 20)
    if gain_db - g > 0:
        y, _, _ = peak_limit(y, rate, LIMIT, min(gain_db - g, MOST_LIMITED), MOST_LIMITED)
    y = np.clip(np.round(y * 32768), -32768, 32767)
    if rate != RATE:
        y = np.clip(np.round(sinc_resample(y / 32768.0, rate, RATE) * 32768), -32768, 32767)
    return y.astype(np.int16)


# ------------------------------------------------------------------------------------------------ a name joined
# A fighter whose own game has no call of his name that TTT2's announcer could stand next to (Gon: Tekken 3's
# announcer, recorded at 8 kHz) gets one joined from TTT2's own calls: the start of one fighter's call and the end of
# another's (the definition's NAME_CALL_JOIN). Gon's "Gon" = the g of "Ganryu" (its voice bar, burst and the velar
# transition into the vowel) and the "-lan" of "Lee Chaolan" (its open vowel, n and natural ending), one crossfade
# inside the vowel. Each cut is found in the call by its sound (anchors_*: where the share of the energy below
# 400 Hz crosses a level, the steepest rise above 2.5 kHz, the level falling away), never at a fixed sample, and
# every search is relative to where the call's sound starts.
HOP = 0.001             # s: the anchors' tracks' hop (20 ms windows): a cut follows the sound to the millisecond
SPEECH_RMS = -14.0      # dBFS: a joined call is turned up towards this speech level (TTT2's calls' median -13.8)


def fft_filter(x, rate, gain_of_f, pad=4096):
    """x filtered (zero phase) by gain_of_f(frequencies in Hz) -> linear gains."""
    x = np.asarray(x, np.float64)
    n = len(x) + 2 * pad
    nfft = 1 << int(np.ceil(np.log2(n)))
    X = np.fft.rfft(np.concatenate([np.zeros(pad), x, np.zeros(nfft - len(x) - pad)]))
    f = np.fft.rfftfreq(nfft, 1.0 / rate)
    return np.fft.irfft(X * gain_of_f(f), nfft)[pad:pad + len(x)]


def highpass(x, rate, fc):
    width = max(20.0, 0.5 * fc)

    def g(f):
        return 1 - np.clip(0.5 + 0.5 * np.cos(np.pi * np.clip((f - fc + width / 2) / width, 0, 1)), 0, 1)
    return fft_filter(x, rate, g)


def frames_rms(x, rate, hop=0.005, win=0.020):
    """(frame centres s, RMS dBFS) of Hann-windowed frames."""
    h, n = int(round(hop * rate)), int(round(win * rate))
    t = np.arange(0, max(1, len(x) - n + 1), h)
    w = np.hanning(n)
    r = np.array([np.sqrt(np.mean((x[k:k + n] * w) ** 2) / np.mean(w ** 2) + 1e-12) for k in t])
    return (t + n / 2) / rate, 20 * np.log10(r)


def band_share(x, rate, lo, hi, hop=0.005, win=0.020, total=(0, None)):
    """(frame centres s, the share of each frame's energy in total=(lo, hi) Hz that is in [lo, hi) Hz)."""
    h, n = int(round(hop * rate)), int(round(win * rate))
    nfft = 1 << int(np.ceil(np.log2(n)))
    f = np.fft.rfftfreq(nfft, 1.0 / rate)
    w = np.hanning(n)
    t = np.arange(0, max(1, len(x) - n + 1), h)
    tot_hi = total[1] or rate / 2
    out = []
    for k in t:
        P = np.abs(np.fft.rfft(x[k:k + n] * w, nfft)) ** 2
        out.append(P[(f >= lo) & (f < hi)].sum() / (P[(f >= total[0]) & (f < tot_hi)].sum() + 1e-20))
    return (t + n / 2) / rate, np.array(out)


def zero_crossing_near(x, i, rate, within=0.002):
    """The sample of the zero crossing nearest sample i (within `within` s), else i."""
    w = int(within * rate)
    a, b = max(1, i - w), min(len(x) - 1, i + w)
    s = np.sign(x[a - 1:b])
    zc = np.where(s[:-1] * s[1:] <= 0)[0] + a
    return int(zc[np.argmin(np.abs(zc - i))]) if len(zc) else i


def burst(x, rate, lo, hi):
    """A stop's release in [lo, hi] s: the sample (at a zero crossing) of the steepest rise of the level above
    2.5 kHz, in 5 ms frames."""
    t, _ = band_share(x, rate, 2500, 20000, hop=0.0025, win=0.005)
    tt, r = frames_rms(highpass(x, rate, 2500), rate, hop=0.0025, win=0.005)
    n = min(len(tt), len(t))
    tt, r = tt[:n], r[:n]
    m = (tt >= lo) & (tt <= hi)
    dr = np.diff(r, prepend=r[0])
    k = np.where(m)[0][np.argmax(dr[m])]
    return zero_crossing_near(x, int((tt[k] - 0.0025) * rate), rate, 0.001)


def _first(t, cond):
    k = np.where(cond)[0]
    return float(t[k[0]]) if len(k) else None


def crossing(t, v, level, after, down=True, smooth=5):
    """When track v (on a `smooth`-frame moving average) first crosses `level` after `after` s (downwards when
    down), linearly interpolated between frames; None if it never does."""
    k = np.ones(smooth) / smooth
    vs = np.convolve(np.pad(v, smooth // 2, mode='edge'), k, 'valid')[:len(v)]
    s = vs - level if down else level - vs
    for i in range(1, len(t)):
        if t[i] > after and s[i - 1] > 0 >= s[i]:
            return float(t[i - 1] + (t[i] - t[i - 1]) * s[i - 1] / (s[i - 1] - s[i]))
    return None


def speech_start(x, rate):
    """Where a call's sound starts: its first 20 ms frame within 40 dB of its loudest, less 10 ms (0.0 for TTT2's,
    which start on the voice)."""
    tr, rms = frames_rms(x, rate, hop=HOP)
    return max(0.0, float(tr[np.where(rms >= rms.max() - 40)[0][0]]) - 0.01)


def anchors_gan(x, rate):
    """"Ganryu": the g's burst, the vowel's voicing onset (the share below 400 Hz back above 0.6 after the burst's
    aspiration) and the open vowel proper (that share falling through 0.3) -> {name: s}."""
    t, low = band_share(x, rate, 0, 400, total=(0, 2500), hop=HOP)
    s = speech_start(x, rate)
    a = {'burst': burst(x, rate, s + 0.04, s + 0.11) / rate}
    a['voice_on'] = crossing(t, low, 0.6, a['burst'] + 0.025, down=False)
    a['vowel'] = crossing(t, low, 0.3, a['voice_on'] + 0.02)
    return a


def anchors_lee(x, rate):
    """"Lee Chaolan": the l of "-lan" (the share below 400 Hz over 0.85, 0.6-0.9 s in), its open vowel (that share
    falling through 0.5), the final n (back over 0.5) and the end of the call's sound (62.4 dB under its loudest
    frame: -70 dBFS on TTT2's take) -> {name: s}."""
    t, low = band_share(x, rate, 0, 400, total=(0, 2500), hop=HOP)
    tr, rms = frames_rms(x, rate, hop=HOP)
    s = speech_start(x, rate)
    a = {'l_on': _first(t, (t > s + 0.6) & (t < s + 0.9) & (low > 0.85))}
    a['vowel'] = crossing(t, low, 0.5, a['l_on'])
    a['n_on'] = crossing(t, low, 0.5, a['vowel'] + 0.15, down=False)
    a['end'] = _first(tr, (tr > a['n_on']) & (rms < rms.max() - 62.4))
    return a


ANCHORS = {'gan': anchors_gan, 'lee': anchors_lee}


def level_at(x, rate, t, span=0.02, after=False):
    """The RMS (dBFS) of the `span` s of x before time t (after it when `after`)."""
    a, b = (t, t + span) if after else (t - span, t)
    seg = x[max(0, int(a * rate)):int(b * rate)]
    return 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-12)


def join(x, y, rate, cut_x, from_y, end_y, xfade, align):
    """x up to cut_x s, then y from from_y to end_y s (its level matched to x's at the join, 20 ms each side), mixed
    by complementary raised-cosine windows over `xfade` s centred on the join; y first shifted by the offset within
    +-align s whose sound best matches x's across the crossfade (normalised cross-correlation; near-ties to the
    smaller shift)."""
    gain = 10 ** ((level_at(x, rate, cut_x) - level_at(y, rate, from_y, after=True)) / 20)
    margin = 0.1                                          # (of y around its piece, for the shifts and the crossfade)
    a_y = max(0, int((from_y - margin) * rate))
    seg_y = y[a_y:min(len(y), int((end_y + margin) * rate))] * gain
    total = cut_x + (end_y - from_y)
    n_out = int(np.ceil((total + 0.3) * rate))
    tt = np.arange(n_out) / rate
    first = np.zeros(n_out)
    first[:min(n_out, len(x))] = x[:n_out]

    def second(shift):
        b = np.zeros(n_out)
        s_lo = int(round((from_y + shift) * rate)) - a_y - int(round(cut_x * rate))
        lo, hi = max(0, -s_lo), min(n_out, len(seg_y) - s_lo)
        if hi > lo:
            b[lo:hi] = seg_y[s_lo + lo:s_lo + hi]
        return b
    a, b = int((cut_x - xfade / 2) * rate), int((cut_x + xfade / 2) * rate)
    ref = first[a:b]
    scores = []
    for sh in np.arange(-align, align + 1e-9, 2.0 / rate):
        c = second(sh)[a:b]
        scores.append((float(np.sum(ref * c) / (np.sqrt(np.sum(ref ** 2) * np.sum(c ** 2)) + 1e-12)), float(sh)))
    best = max(scores, key=lambda q: q[0] - 0.05 * abs(q[1]) / align)[1]
    r = np.clip((tt - (cut_x - xfade / 2)) / xfade, 0, 1)
    up = 0.5 - 0.5 * np.cos(np.pi * r)
    out = first * (tt >= -1e-9) * (1 - up) + second(best) * up * (tt <= total + 1e-9)
    return out[:int(round(total * rate)) + 1]


def speech_rms_db(x, rate, floor=40.0):
    """The RMS (dBFS) of x's 30 ms frames within `floor` dB of its loudest (its speech)."""
    t, r = frames_rms(x, rate, 0.01, 0.03)
    return 10 * np.log10(np.mean(10 ** (r[r >= r.max() - floor] / 10)))


def fade(x, rate, fin=0.0, fout=0.0):
    y = x.copy()
    a, b = int(fin * rate), int(fout * rate)
    if a:
        y[:a] *= 0.5 - 0.5 * np.cos(np.pi * np.arange(a) / a)
    if b:
        y[-b:] *= 0.5 + 0.5 * np.cos(np.pi * np.arange(b) / b)
    return y


def finished(y, rate):
    """A joined call as TTT2's start: from 15 ms before its first frame within 45 dB of its loudest, to 20 ms after
    its last within 62 dB, faded over 3 / 5 ms at its ends, its peak at PEAK, turned up towards SPEECH_RMS by
    peak_limit (at most 3 dB, under PEAK), and scaled so that it peaks at PEAK at 48 kHz too (where its listening
    copy was judged) -> int16."""
    tr, rms = frames_rms(y, rate)
    y = y[max(0, int((_first(tr, rms > rms.max() - 45) - 0.015) * rate)):]
    tr, rms = frames_rms(y, rate)
    y = fade(y[:int((tr[np.where(rms > rms.max() - 62)[0][-1]] + 0.02) * rate)], rate, 0.003, 0.005)
    y = y * (10 ** (PEAK / 20) / np.abs(y).max())
    want = float(np.clip(SPEECH_RMS - speech_rms_db(y, rate), 0.0, MOST_LIMITED))
    y, _, _ = peak_limit(y, rate, PEAK, want, MOST_LIMITED)
    y = y * (10 ** (PEAK / 20) / np.abs(sinc_resample(y, rate, 48000)).max())
    return np.clip(np.round(y * 32768.0), -32768, 32767).astype(np.int16)


def joined(calls, recipe):
    """The name call NAME_CALL_JOIN `recipe` makes of TTT2's calls: calls(code) -> (rate, int16 samples) of
    fighter code's select-screen call; recipe {'start': (code, s after its vowel anchor), 'end': (code, s after its
    vowel anchor), 'crossfade': s} -> int16 at the calls' rate (RATE), or None when a call or a cut is not found."""
    (c1, after1), (c2, after2) = recipe['start'], recipe['end']
    try:
        (r1, x), (r2, y) = calls(c1), calls(c2)
    except (KeyError, IndexError, ValueError):
        return None
    if r1 != r2:
        return None
    x, y = np.asarray(x, np.float64) / 32768.0, np.asarray(y, np.float64) / 32768.0
    try:
        a1, a2 = ANCHORS[c1](x, r1), ANCHORS[c2](y, r2)
    except (IndexError, TypeError, ValueError):
        return None
    if a1.get('vowel') is None or a2.get('vowel') is None or a2.get('end') is None:
        return None
    return finished(join(x, y, r1, a1['vowel'] + after1, a2['vowel'] + after2, a2['end'], recipe['crossfade'],
                         0.004), r1)


def select_calls(data):
    """calls(code) -> (rate, int16 samples) of TTT2's select-screen call of fighter `code` in select bank `data`
    (voice.SELECT_BANK: the link tone sel_syvo_name_<code>'s first audio tone, IDSP)."""
    from ..ttt2 import dsp
    from ..ttt2.nus3bank import Bank
    bank = Bank(data)
    names = {bank.name(i): i for i in range(len(bank.tones))}

    def calls(code):
        i = names['sel_syvo_name_%s' % code]
        if not bank.has_audio(i):
            i = bank.links(i)[0][1]
        rate, channels = dsp.read_idsp(bank.audio[i])
        return rate, np.asarray(channels[0], np.int16)
    return calls


def made_call(d, archives):
    """Fighter d's name call joined from TTT2's (its NAME_CALL_JOIN; archives: TTT2's, ttt2/archive.py) as a clip
    (name, RATE, int16 [1, samples]) for voice.name_call, or None (no recipe, or a call or a cut not found)."""
    recipe = getattr(d, 'NAME_CALL_JOIN', None)
    if not recipe:
        return None
    from ..ttt2.archive import key_of
    from .voice import SELECT_BANK
    y = joined(select_calls(archives.raw(key_of(SELECT_BANK))), recipe)
    return None if y is None else ('name_call_%s' % d.CODE, RATE, y[None])
