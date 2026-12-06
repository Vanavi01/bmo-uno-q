"""Turn a human recording into a BMO-style voice (numpy + scipy only).

  python tools/make_bmo_voice.py recordedBMO_voice.wav my_voice [--semitones N] [--target-hz 416]

Cuts the recording into lines at the silences, then renders 3 variants of each into <outdir>:
  A_pitch   pitch up only (phase vocoder, keeps timing)
  B_muffled A + band-limit to ~3.2 kHz (matches the reference clip's muffled sound)
  C_console B + sample-rate / bit crush (video-game-console grit)
Writes seg_XX_<variant>.wav per line and demo_<variant>.wav (all lines in order, 0.7 s gaps).
"""
import argparse
import os

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, resample_poly, sosfilt

ap = argparse.ArgumentParser()
ap.add_argument("wav"); ap.add_argument("outdir")
ap.add_argument("--semitones", type=float, default=None, help="pitch shift (default: auto to --target-hz)")
ap.add_argument("--target-hz", type=float, default=416.0)
ap.add_argument("--max-semitones", type=float, default=16.0)
ap.add_argument("--crush-rate", type=int, default=11025)
ap.add_argument("--crush-bits", type=int, default=8)
ap.add_argument("--only", default=None, help="render only these variants, e.g. B_muffled")
a = ap.parse_args()

sr, x = wavfile.read(a.wav)
x = x.astype(np.float64)
x = x.mean(axis=1) if x.ndim > 1 else x
x /= np.abs(x).max()


# ---------------------------------------------------------------- segmentation
H, F = int(0.010 * sr), int(0.025 * sr)
n = 1 + (len(x) - F) // H
rms = np.array([np.sqrt((x[i * H:i * H + F] ** 2).mean()) for i in range(n)])
db = 20 * np.log10(rms + 1e-9) - 20 * np.log10(rms.max())
on, segs, st = db > -38, [], None
for i, s in enumerate(on):
    if s and st is None:
        st = i
    if not s and st is not None:
        segs.append([st, i]); st = None
if st is not None:
    segs.append([st, n])
merged = []
for s in segs:
    if merged and (s[0] - merged[-1][1]) * 0.01 < 0.35:
        merged[-1][1] = s[1]
    else:
        merged.append(s)
pad = int(0.08 * sr)
clips = [x[max(0, s[0] * H - pad):min(len(x), s[1] * H + pad)] for s in merged if (s[1] - s[0]) * 0.01 > 0.25]


# ---------------------------------------------------------------- pitch estimate
def median_f0(sig):
    f0 = []
    lo, hi = int(sr / 900), int(sr / 70)
    for i in range(0, len(sig) - F, H * 2):
        f = sig[i:i + F] * np.hanning(F)
        if np.sqrt((f ** 2).mean()) < 0.02:
            continue
        ac = np.correlate(f, f, "full")[F - 1:]
        ac = ac / (ac[0] + 1e-12)
        seg = ac[lo:hi]
        pk = [j for j in range(1, len(seg) - 1) if seg[j] >= seg[j - 1] and seg[j] > seg[j + 1]]
        if not pk:
            continue
        top = max(seg[j] for j in pk)
        if top > 0.55:
            f0.append(sr / (lo + next(j for j in pk if seg[j] >= 0.9 * top)))
    return float(np.median(f0)) if f0 else None


own = median_f0(np.concatenate(clips))
if a.semitones is None:
    a.semitones = float(np.clip(12 * np.log2(a.target_hz / own), 0, a.max_semitones)) if own else 8.0
print(f"your median pitch: {own:.0f} Hz  ->  shifting by {a.semitones:+.1f} semitones "
      f"(target {a.target_hz:.0f} Hz, cap {a.max_semitones}) " if own else "pitch not found; using default shift")


# ---------------------------------------------------------------- phase-vocoder pitch shift
def stft(sig, n_fft, hop):
    sig = np.pad(sig, (n_fft // 2, n_fft // 2))
    w = np.hanning(n_fft)
    nf = 1 + (len(sig) - n_fft) // hop
    return np.fft.rfft(np.stack([sig[i * hop:i * hop + n_fft] * w for i in range(nf)]), axis=1).T


def istft(S, n_fft, hop):
    w = np.hanning(n_fft)
    nf = S.shape[1]
    out = np.zeros(hop * (nf - 1) + n_fft); wsum = np.zeros_like(out)
    fr = np.fft.irfft(S.T, n=n_fft, axis=1)
    for i in range(nf):
        out[i * hop:i * hop + n_fft] += fr[i] * w
        wsum[i * hop:i * hop + n_fft] += w ** 2
    out = out / np.maximum(wsum, 1e-6)
    return out[n_fft // 2:-(n_fft // 2)]


def stretch(sig, rate, n_fft=2048, hop=512):
    S = stft(sig, n_fft, hop)
    bins, nf = S.shape
    steps = np.arange(0, nf - 1, rate)
    omega = 2 * np.pi * hop * np.arange(bins) / n_fft
    acc = np.angle(S[:, 0]); out = np.zeros((bins, len(steps)), complex)
    for t, s in enumerate(steps):
        i = int(s); fr = s - i
        mag = (1 - fr) * np.abs(S[:, i]) + fr * np.abs(S[:, i + 1])
        out[:, t] = mag * np.exp(1j * acc)
        d = np.angle(S[:, i + 1]) - np.angle(S[:, i]) - omega
        acc += omega + d - 2 * np.pi * np.round(d / (2 * np.pi))
    return istft(out, n_fft, hop)


def pitch_shift(sig, semis):
    r = 2 ** (semis / 12)
    y = stretch(sig, 1 / r)                       # r times longer, same pitch
    return resample_poly(y, 1000, int(round(r * 1000)))   # play r times faster: pitch x r, duration restored


def muffle(sig):
    hp = butter(2, 120, "hp", fs=sr, output="sos")
    lp = butter(6, 3200, "lp", fs=sr, output="sos")
    return sosfilt(lp, sosfilt(hp, sig))


def crush(sig):
    step = max(1, int(round(sr / a.crush_rate)))
    held = np.repeat(sig[::step], step)[:len(sig)]
    q = 2 ** (a.crush_bits - 1)
    return np.tanh(1.4 * np.round(held * q) / q) / np.tanh(1.4)


def norm(sig):
    return sig / (np.abs(sig).max() + 1e-9) * 0.85


os.makedirs(a.outdir, exist_ok=True)
variants = {"A_pitch": lambda s: s, "B_muffled": muffle, "C_console": lambda s: crush(muffle(s))}
if a.only:
    variants = {k: v for k, v in variants.items() if k in a.only.split(",")}
demo = {k: [] for k in variants}
gap = np.zeros(int(0.7 * sr))
for idx, c in enumerate(clips, 1):
    shifted = pitch_shift(c, a.semitones)
    for name, fx in variants.items():
        y = norm(fx(shifted))
        wavfile.write(os.path.join(a.outdir, f"seg_{idx:02d}_{name}.wav"), sr, (y * 32767).astype(np.int16))
        demo[name] += [y, gap]
for name, parts in demo.items():
    wavfile.write(os.path.join(a.outdir, f"demo_{name}.wav"), sr, (np.concatenate(parts) * 32767).astype(np.int16))
print(f"{len(clips)} lines -> {a.outdir}  (demo_A_pitch.wav, demo_B_muffled.wav, demo_C_console.wav + per-line files)")
for i, c in enumerate(clips, 1):
    print(f"  seg {i:02d}: {len(c) / sr:.2f}s")
