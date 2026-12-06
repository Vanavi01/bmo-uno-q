"""Measure a speech WAV: pitch (F0), pace, pauses, brightness, grain, rough formants.
Needs numpy + scipy.   python tools/analyze_voice.py BMO_isolated.wav BMO_transcript.txt
Everything is a rough estimate (plain autocorrelation/LPC), good enough to tune a synthetic voice.
"""
import re
import sys

import numpy as np
from scipy.io import wavfile
from scipy.linalg import solve_toeplitz
from scipy.signal import resample_poly

wav_path = sys.argv[1]
txt_path = sys.argv[2] if len(sys.argv) > 2 else None

sr, x = wavfile.read(wav_path)
x = x.astype(np.float64)
if x.ndim > 1:
    x = x.mean(axis=1)
x /= max(1.0, np.abs(x).max())
dur = len(x) / sr

FRAME, HOP = int(0.025 * sr), int(0.010 * sr)
n = 1 + (len(x) - FRAME) // HOP
frames = np.stack([x[i * HOP:i * HOP + FRAME] * np.hanning(FRAME) for i in range(n)])
rms = np.sqrt((frames ** 2).mean(axis=1))
db = 20 * np.log10(rms + 1e-9)

# --- speech / pause segmentation
thr = db.max() - 28            # this clip has almost no true silence; dips are shallow
speech = db > thr
segs, start = [], None
for i, s in enumerate(speech):
    if s and start is None:
        start = i
    if not s and start is not None:
        segs.append([start, i]); start = None
if start is not None:
    segs.append([start, n])
merged = []
for s in segs:                       # merge gaps shorter than 120 ms
    if merged and (s[0] - merged[-1][1]) * 0.010 < 0.06:
        merged[-1][1] = s[1]
    else:
        merged.append(s)
merged = [m for m in merged if (m[1] - m[0]) * 0.010 > 0.12]
speech_time = sum((m[1] - m[0]) * 0.010 for m in merged)
pauses = [(merged[i + 1][0] - merged[i][1]) * 0.010 for i in range(len(merged) - 1)]

# --- F0 by normalized autocorrelation
LO, HI = int(sr / 900), int(sr / 90)
f0 = np.full(n, np.nan)
for i in np.where(speech)[0]:
    f = frames[i] - frames[i].mean()
    ac = np.correlate(f, f, "full")[len(f) - 1:]
    if ac[0] <= 1e-9:
        continue
    ac = ac / ac[0]
    seg = ac[LO:HI]
    peaks = [j for j in range(1, len(seg) - 1) if seg[j] >= seg[j - 1] and seg[j] > seg[j + 1]]
    if not peaks:
        continue
    top = max(seg[j] for j in peaks)
    k = next(j for j in peaks if seg[j] >= 0.9 * top)    # first strong peak = shortest period (avoids octave-down errors)
    if top > 0.55:
        f0[i] = sr / (LO + k)
v = f0[~np.isnan(f0)]

# --- spectrum: brightness and grain
spec = np.abs(np.fft.rfft(frames[speech], axis=1)) ** 2 + 1e-12
freqs = np.fft.rfftfreq(FRAME, 1 / sr)
centroid = ((spec * freqs).sum(axis=1) / spec.sum(axis=1))
flat = np.exp(np.log(spec).mean(axis=1)) / spec.mean(axis=1)       # 0 tonal .. 1 noisy
hf = spec[:, freqs > 4000].sum(axis=1) / spec.sum(axis=1)

# --- rough formants (LPC on 16 kHz, voiced frames only)
y = resample_poly(x, 16000, sr)
F1, F2 = [], []
F = 400
for i in np.where(~np.isnan(f0))[0]:
    c = int(i * 0.010 * 16000)
    seg = y[c:c + F]
    if len(seg) < F:
        continue
    seg = np.append(seg[0], seg[1:] - 0.97 * seg[:-1]) * np.hamming(F)
    r = np.correlate(seg, seg, "full")[F - 1:F + 13]
    try:
        a = solve_toeplitz(r[:12], r[1:13])
    except Exception:
        continue
    roots = np.roots(np.concatenate(([1], -a)))
    roots = roots[np.imag(roots) > 0.01]
    fr = sorted(np.angle(roots) * 16000 / (2 * np.pi))
    fr = [q for q in fr if 250 < q < 4500]
    if len(fr) >= 2:
        F1.append(fr[0]); F2.append(fr[1])

words = len(re.findall(r"[A-Za-z']+", open(txt_path, encoding="utf-8").read())) if txt_path else None

print(f"file: {wav_path}  {dur:.1f}s @ {sr} Hz")
print(f"speech segments: {len(merged)}   speech time: {speech_time:.1f}s ({100 * speech_time / dur:.0f}% of file)")
print(f"pauses > 0.06s: {len(pauses)}   median {np.median(pauses):.2f}s   max {max(pauses):.2f}s" if pauses else "no pauses")
if words:
    print(f"words in transcript: {words}   pace: {words / speech_time:.1f} words/s while speaking, "
          f"{words / dur:.1f} words/s overall")
if len(v):
    st = lambda f: 12 * np.log2(f / 100)
    print(f"F0 voiced frames: {len(v)}   median {np.median(v):.0f} Hz   10th-90th pct "
          f"{np.percentile(v, 10):.0f}-{np.percentile(v, 90):.0f} Hz   min/max {v.min():.0f}/{v.max():.0f} Hz")
    print(f"pitch spread (10th-90th pct): {st(np.percentile(v, 90)) - st(np.percentile(v, 10)):.1f} semitones "
          f"(typical calm adult speech ~4-6)")
print(f"brightness: spectral centroid median {np.median(centroid):.0f} Hz   energy above 4 kHz: {100 * np.median(hf):.0f}%")
print(f"grain proxy (spectral flatness, 0=tonal 1=noise): median {np.median(flat):.3f}   90th pct {np.percentile(flat, 90):.3f}")
if F1:
    print(f"rough formants (LPC, noisy): F1 median {np.median(F1):.0f} Hz   F2 median {np.median(F2):.0f} Hz")
print("loudness: speech frames dB range (p10-p90) "
      f"{np.percentile(db[speech], 10) - db.max():.0f} to {np.percentile(db[speech], 90) - db.max():.0f} dB re peak")
