# backend/ocr_vision.py
import os, sys, json, re, tempfile, argparse
import cv2
import numpy as np
from google.cloud import vision

# 3–4 digits (we’ll accept either)
DIGITS = re.compile(r"\b\d{3,4}\b")

def enhance(img_bgr):
    g = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
    g = clahe.apply(g)
    g = cv2.GaussianBlur(g, (0,0), 0.5)
    g = cv2.addWeighted(g, 1.5, cv2.GaussianBlur(g, (0,0), 1.2), -0.5, 0)
    return g

def write_tmp(img):
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    cv2.imwrite(path, img)
    return path

def parse_digits(response):
    out = []
    ann = response.full_text_annotation
    if not ann: return out
    for page in ann.pages:
        for block in page.blocks:
            for para in block.paragraphs:
                for word in para.words:
                    txt = "".join([s.text for s in word.symbols])
                    if DIGITS.fullmatch(txt):
                        conf = float(getattr(word, "confidence", 0.0))
                        out.append((txt, conf))
    if not out and ann.text:
        for m in DIGITS.finditer(ann.text):
            out.append((m.group(0), 0.0))
    return out

def crop_if_roi(path, roi_str):
    if not roi_str: 
        return None  # no crop requested
    x,y,w,h = [int(v) for v in roi_str.split(',')]
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    if img is None: 
        return None
    H, W = img.shape[:2]
    x = max(0, min(x, W-1)); y = max(0, min(y, H-1))
    w = max(1, min(w, W-x)); h = max(1, min(h, H-y))
    crop = img[y:y+h, x:x+w].copy()
    tmp = write_tmp(crop)
    return tmp

def best_digits(path, client, roi=None, debug_dir=None):
    # Optional ROI crop
    tmp_crop = crop_if_roi(path, roi)
    use_path = tmp_crop if tmp_crop else path

    with open(use_path, "rb") as f:
        img_bytes = f.read()

    resp1 = client.document_text_detection(image=vision.Image(content=img_bytes))
    cand1 = parse_digits(resp1)

    img = cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    cand2 = []
    if img is not None:
        enh = enhance(img)
        p2 = write_tmp(cv2.cvtColor(enh, cv2.COLOR_GRAY2BGR))
        try:
            with open(p2, "rb") as f2:
                resp2 = client.document_text_detection(image=vision.Image(content=f2.read()))
            cand2 = parse_digits(resp2)
        finally:
            try: os.remove(p2)
            except: pass

    if tmp_crop:
        try: os.remove(tmp_crop)
        except: pass

    allc = cand1 + cand2
    if not allc:
        return {"ok": False, "value": None, "confidence": 0.0, "candidates": []}

    # pick best by conf; if tie, prefer enhanced (cand2) by ordering
    allc_sorted = sorted(allc, key=lambda t: t[1])
    value, conf = allc_sorted[-1]
    uniq = []
    seen = set()
    for v,c in sorted(allc, key=lambda x: (-x[1], x[0])):
        if v not in seen:
            seen.add(v)
            uniq.append({"value": v, "confidence": float(c)})
    # Optional debug crop dump
    if debug_dir:
        os.makedirs(debug_dir, exist_ok=True)
        cv2.imwrite(os.path.join(debug_dir, "debug_last_enh.png"), enh if img is not None else np.zeros((10,10), np.uint8))
    return {"ok": True, "value": value, "confidence": float(conf), "candidates": uniq}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('imageA')
    ap.add_argument('imageB')
    ap.add_argument('--roiA', default='')
    ap.add_argument('--roiB', default='')
    ap.add_argument('--min_conf', default='0.80')
    ap.add_argument('--debug', default='')
    args = ap.parse_args()

    if not os.path.exists(args.imageA) or not os.path.exists(args.imageB):
        print(json.dumps({"ok": False, "error": "missing_image"}))
        sys.exit(0)

    client = vision.ImageAnnotatorClient()

    # A = PCB side, B = Top Plate side
    a = best_digits(args.imageA, client, roi=args.roiA, debug_dir=args.debug)
    b = best_digits(args.imageB, client, roi=args.roiB, debug_dir=args.debug)

    min_conf = float(args.min_conf)
    status = "ok" if (a.get("ok") and b.get("ok") and a["confidence"] >= min_conf and b["confidence"] >= min_conf) else "low_conf"

    print(json.dumps({
        "ok": status == "ok",
        "status": status,
        "A": a,
        "B": b
    }))
    sys.exit(0)

if __name__ == "__main__":
    main()
