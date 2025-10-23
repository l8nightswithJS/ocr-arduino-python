# backend/cam_settings.py
import cv2
import argparse
import time
from pathlib import Path

def try_set(cap, prop, value, label):
    ok = cap.set(prop, value)
    got = cap.get(prop)
    print(f"{label}: set->{value}  ok={ok}  readback={got}")
    return ok

def map_trackbar_to_exposure(pos):
    # Common UVC/Logitech range on Windows (DirectShow) is ~[-13 .. -1]
    # We'll map slider 0..20 to -13..0
    return int(pos - 13)

def ensure_manual_exposure(cap):
    # Different drivers use different switches:
    # - OpenCV/DirectShow sometimes wants 1 for manual, 0.25 for auto
    # - Others want 0 (auto) and 1 (manual)
    # We'll try both ways until readback looks stable.
    print("\n-- disabling auto features --")
    try_set(cap, cv2.CAP_PROP_AUTOFOCUS, 0, "AUTOFOCUS")
    # Try DirectShow convention: 0.25=auto, 0.75=manual
    if not try_set(cap, cv2.CAP_PROP_AUTO_EXPOSURE, 0.75, "AUTO_EXPOSURE(0.75=manual)"):
        # Fall back: 1=manual
        try_set(cap, cv2.CAP_PROP_AUTO_EXPOSURE, 1, "AUTO_EXPOSURE(1=manual)")
    time.sleep(0.1)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cam", type=int, default=0, help="camera index (0/1/…)")
    parser.add_argument("--outdir", default="backend/jobs/_manual", help="where to save snapshots (spacebar)")
    args = parser.parse_args()

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(args.cam, cv2.CAP_DSHOW)
    if not cap.isOpened():
        raise SystemExit(f"Could not open camera index {args.cam}")

    # Some cams won’t accept writes unless we touch the stream first
    cap.read()

    ensure_manual_exposure(cap)

    # Seed values (sane defaults for Logitech-type cams under bright rings)
    focus_init = int(min(max(cap.get(cv2.CAP_PROP_FOCUS) or 40, 0), 255))
    exposure_init = int(cap.get(cv2.CAP_PROP_EXPOSURE)) if cap.get(cv2.CAP_PROP_EXPOSURE) != 0 else -6
    # Map exposure to slider 0..20
    exp_slider_init = exposure_init + 13
    gain_init = int(cap.get(cv2.CAP_PROP_GAIN) or 0)

    # Create UI
    win = "Preview (manual focus/exposure)"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win, 960, 720)

    def on_focus(v):
        try_set(cap, cv2.CAP_PROP_FOCUS, v, "FOCUS")

    def on_exposure(v):
        exp = map_trackbar_to_exposure(v)
        try_set(cap, cv2.CAP_PROP_EXPOSURE, exp, "EXPOSURE")

    def on_gain(v):
        try_set(cap, cv2.CAP_PROP_GAIN, v, "GAIN")

    cv2.createTrackbar("Focus  (0-255)", win, focus_init, 255, on_focus)
    cv2.createTrackbar("Exposure(-13..0)", win, exp_slider_init, 20, on_exposure)
    cv2.createTrackbar("Gain   (0-30)", win, min(gain_init, 30), 30, on_gain)

    # Apply initial values
    on_focus(focus_init)
    on_exposure(exp_slider_init)
    on_gain(min(gain_init, 30))

    print("\nControls:")
    print("  Use the sliders to tune Focus/Exposure/Gain")
    print("  Spacebar: save a snapshot to", outdir.resolve())
    print("  Esc: quit\n")

    while True:
        ok, frame = cap.read()
        if not ok:
            continue
        cv2.imshow(win, frame)
        k = cv2.waitKey(1) & 0xFF
        if k == 27:  # Esc
            break
        if k == 32:  # Space -> save
            ts = int(time.time() * 1000)
            path = outdir / f"snap_{args.cam}_{ts}.jpg"
            cv2.imwrite(str(path), frame)
            print(f"Saved {path}")

    cap.release()
    cv2.destroyAllWindows()

if __name__ == "__main__":
    main()
