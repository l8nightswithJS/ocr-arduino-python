#!/usr/bin/env python3
# backend/capture.py
#
# Robust dual-camera capture for Windows + Logitech:
# - Opens cameras sequentially (reduces driver contention)
# - Cam A prefers DirectShow (DSHOW), Cam B prefers Media Foundation (MSMF)
# - Short retries with brief pauses
# - Fast resolution set; falls back to MJPG if needed
# - Optional manual exposure/focus to stop “clicking”
# - Saves absolute file paths and reports which backend each cam used
# - Detects if both frames look identical (helps catch “same camera twice”)
#
# Usage:
#   python backend/capture.py <job_dir> <camA_index> <camB_index> [width] [height]
# Example:
#   python backend/capture.py backend/jobs/job_test 0 1 640 480

import sys, json, time, os
import cv2
import numpy as np

RETRIES        = 2          # open attempts per camera
OPEN_GAP_SEC   = 0.15       # pause between opening A and B
WARMUP_FRAMES  = 1          # minimal warmup for speed

# API constants
DSHOW = cv2.CAP_DSHOW
MSMF  = cv2.CAP_MSMF
ANY   = cv2.CAP_ANY

def try_open(idx: int, api: int):
    cap = cv2.VideoCapture(idx, api)
    if cap.isOpened():
        return cap
    cap.release()
    return None

def open_with_prefs(idx: int, apis):
    last_err = None
    for attempt in range(1, RETRIES + 1):
        for api, name in apis:
            cap = try_open(idx, api)
            if cap is not None:
                return cap, name
        last_err = f"cam {idx} open failed (attempt {attempt})"
        time.sleep(0.25)
    raise RuntimeError(last_err or f"cam {idx} open failed")

def try_set_resolution_quick(cap, w, h):
    if w is None or h is None:
        return True
    w, h = int(w), int(h)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  w)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
    time.sleep(0.02)
    rw = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)  or 0)
    rh = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    return (rw == w and rh == h)

def set_resolution(cap, w, h):
    if w is None or h is None:
        return True
    # quick attempt first
    if try_set_resolution_quick(cap, w, h):
        return True
    # fallback: set MJPG, then try again
    try:
        fourcc = cv2.VideoWriter_fourcc(*'MJPG')
        cap.set(cv2.CAP_PROP_FOURCC, fourcc)
        time.sleep(0.03)
        return try_set_resolution_quick(cap, w, h)
    except Exception:
        return False

def set_controls(cap, *, autofocus=None, focus=None, auto_exposure=None, exposure=None):
    # Not all cams honor these; ignore failures to keep capture fast.
    try:
        if autofocus is not None:
            cap.set(cv2.CAP_PROP_AUTOFOCUS, 1 if autofocus else 0)
    except Exception:
        pass
    try:
        if focus is not None:
            cap.set(cv2.CAP_PROP_FOCUS, float(focus))
    except Exception:
        pass
    try:
        if auto_exposure is not None:
            # Many Windows drivers (DSHOW) use: 0.25 = manual, 0.75 = auto
            cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, float(auto_exposure))
    except Exception:
        pass
    try:
        if exposure is not None:
            # Typical range uses negative log2 values, e.g., -6.0; tune per setup
            cap.set(cv2.CAP_PROP_EXPOSURE, float(exposure))
    except Exception:
        pass

def warmup(cap, n=WARMUP_FRAMES):
    for _ in range(n):
        cap.read()

def snap(cap):
    ok, frame = cap.read()
    return frame if ok else None

def save_jpg(path, frame):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ok = cv2.imwrite(path, frame)
    if not ok:
        raise RuntimeError(f"imwrite failed: {path}")

def frame_diff_score(a: np.ndarray, b: np.ndarray) -> float:
    """Return mean absolute difference per pixel as quick similarity heuristic."""
    if a is None or b is None: return 1e9
    if a.shape != b.shape: return 1e9
    d = cv2.absdiff(a, b)
    m = cv2.mean(d)[:3]  # BGR channels
    return float(sum(m) / 3.0)

def main():
    if len(sys.argv) < 4:
        print(json.dumps({"ok": False, "error": "usage: capture.py <job_dir> <camA_idx> <camB_idx> [w] [h]"}))
        sys.exit(2)

    job_dir = sys.argv[1]
    camA    = int(sys.argv[2])   # PCB side
    camB    = int(sys.argv[3])   # Top Plate side
    w       = int(sys.argv[4]) if len(sys.argv) > 4 else None
    h       = int(sys.argv[5]) if len(sys.argv) > 5 else None
    os.makedirs(job_dir, exist_ok=True)

    # Per-camera API preferences:
    #  - A prefers DSHOW, then MSMF, then ANY.
    #  - B prefers MSMF, then DSHOW, then ANY. (reduces API contention between two identical Logitechs)
    prefsA = ((DSHOW, "DSHOW"), (MSMF, "MSMF"), (ANY, "ANY"))
    prefsB = ((MSMF, "MSMF"), (DSHOW, "DSHOW"), (ANY, "ANY"))

    # --- Capture A (open → configure → warmup → grab → release) ---
    try:
        capA, apiA = open_with_prefs(camA, prefsA)
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"camA {camA} open failed: {e}"})); sys.exit(1)

    try:
        set_resolution(capA, w, h)
        set_controls(capA, autofocus=False, auto_exposure=0.25)
        warmup(capA)
        frameA = snap(capA)
        if frameA is None: raise RuntimeError("read A failed")
    except Exception as e:
        capA.release()
        print(json.dumps({"ok": False, "error": f"camA {camA} capture failed: {e}"})); sys.exit(1)
    finally:
        capA.release()

    time.sleep(OPEN_GAP_SEC)  # small gap before opening B

    # --- Capture B (sequential open) ---
    try:
        capB, apiB = open_with_prefs(camB, prefsB)
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"camB {camB} open failed: {e}"})); sys.exit(1)

    try:
        set_resolution(capB, w, h)
        set_controls(capB, autofocus=False, auto_exposure=0.25)
        warmup(capB)
        frameB = snap(capB)
        if frameB is None: raise RuntimeError("read B failed")
    except Exception as e:
        capB.release()
        print(json.dumps({"ok": False, "error": f"camB {camB} capture failed: {e}"})); sys.exit(1)
    finally:
        capB.release()

    # Save
    t = int(time.time())
    pathA = os.path.abspath(os.path.join(job_dir, f"A_{t}.jpg"))
    pathB = os.path.abspath(os.path.join(job_dir, f"B_{t}.jpg"))
    save_jpg(pathA, frameA)
    save_jpg(pathB, frameB)

    # Heuristic: are these frames essentially the same?
    diff = frame_diff_score(frameA, frameB)
    warn_same = (diff < 1.0)  # tune threshold as needed

    print(json.dumps({
        "ok": True,
        "A": pathA,
        "B": pathB,
        "apiA": apiA,
        "apiB": apiB,
        "diff": diff,
        "warn_same": warn_same
    }))
    sys.exit(0)

if __name__ == "__main__":
    main()
