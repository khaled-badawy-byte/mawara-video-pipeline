#!/usr/bin/env python3
"""Align a written script to ASR word timings, robustly.

Exact-match alignment (difflib) collapses whenever the recogniser writes a word
differently, and every unmatched word then gets a zero-length timestamp, which
shows up as subtitles that flash or sit still for seconds. This aligns with a
fuzzy similarity score instead, and distributes unmatched words across the
recognised words that surround them, so every word keeps a real, ordered time.
"""
import difflib, re

def norm(w):
    w = re.sub(r'[\u064B-\u0652\u0670\u0640]', '', w)
    w = w.replace('أ', 'ا').replace('إ', 'ا').replace('آ', 'ا').replace('ى', 'ي').replace('ة', 'ه')
    w = re.sub(r'[^\w\u0600-\u06FF]', '', w)
    return w

def _sim(a, b):
    if a == b: return 1.0
    if not a or not b: return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()

def align(script_words, asr_words, threshold=0.62):
    """Return list of (asr_index or None, similarity) per script word."""
    A = [norm(w['w']) for w in asr_words]
    B = [norm(w) for w in script_words]
    n, m = len(A), len(B)
    if n == 0 or m == 0:
        return [(None, 0.0)] * m
    GAP = 1.0
    INF = float('inf')
    # DP over (asr i, script j); small inputs, full matrix is fine
    cost = [[INF] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    cost[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            c = cost[i][j]
            if c == INF: continue
            if i < n and j < m:
                s = _sim(A[i], B[j])
                sub = c + (1.0 - s) if s >= threshold else c + 1.9
                if sub < cost[i+1][j+1]:
                    cost[i+1][j+1] = sub; back[i+1][j+1] = ('d', s)
            if i < n and c + GAP < cost[i+1][j]:
                cost[i+1][j] = c + GAP; back[i+1][j] = ('u', 0.0)
            if j < m and c + GAP < cost[i][j+1]:
                cost[i][j+1] = c + GAP; back[i][j+1] = ('l', 0.0)
    out = [(None, 0.0)] * m
    i, j = n, m
    while i > 0 or j > 0:
        step, s = back[i][j]
        if step == 'd':
            out[j-1] = (i-1, s); i -= 1; j -= 1
        elif step == 'u':
            i -= 1
        else:
            j -= 1
    return out

def word_times(script_words, asr_words, t0=0.0, seg_dur=None):
    """Per-word (start, end) for every script word, ordered and non-degenerate."""
    pairs = align(script_words, asr_words)
    m = len(script_words)
    times = [None] * m
    for k, (ai, s) in enumerate(pairs):
        if ai is not None:
            times[k] = [asr_words[ai]['s'], asr_words[ai]['e']]
    anchors = [k for k in range(m) if times[k]]
    end_of_audio = seg_dur if seg_dur else (asr_words[-1]['e'] if asr_words else 0.0)
    for k in range(m):
        if times[k]: continue
        prev = max([a for a in anchors if a < k], default=None)
        nxt = min([a for a in anchors if a > k], default=None)
        if prev is not None and nxt is not None:
            p = times[prev][1]; q = times[nxt][0]
            span = nxt - prev
            frac = (k - prev) / span
            st = p + (q - p) * frac
            en = p + (q - p) * ((k - prev + 1) / span)
            times[k] = [st, max(st + 0.01, en)]
        elif prev is not None:
            st = times[prev][1]; times[k] = [st, st + 0.01]
        elif nxt is not None:
            en = times[nxt][0]; times[k] = [max(0.0, en - 0.01), en]
        else:
            times[k] = [0.0, 0.01]
    # enforce monotonic order and a floor on duration
    for k in range(m):
        times[k][0] = max(times[k][0], times[k-1][0] + 0.01 if k else 0.0)
        times[k][1] = max(times[k][1], times[k][0] + 0.05)
    for k in range(m - 1):
        if times[k][1] > times[k+1][0]:
            mid = (times[k][0] + times[k+1][1]) / 2
            times[k][1] = max(times[k][0] + 0.05, min(times[k][1], mid))
            times[k+1][0] = max(times[k+1][0], times[k][1])
    return [{'w': script_words[k], 's': round(t0 + times[k][0], 3), 'e': round(t0 + times[k][1], 3)}
            for k in range(m)], sum(1 for _, s in pairs if s >= 0.62)
