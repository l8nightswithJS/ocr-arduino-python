# backend/roi_picker.py
import cv2, sys
import numpy as np

img_path = sys.argv[1]
img = cv2.imdecode(np.fromfile(img_path, dtype=np.uint8), cv2.IMREAD_COLOR)

p0 = None; box = None
def on_mouse(event, x, y, flags, param):
    global p0, box
    if event == cv2.EVENT_LBUTTONDOWN:
        p0 = (x,y)
    elif event == cv2.EVENT_MOUSEMOVE and p0 is not None:
        x0,y0 = p0; box = (x0,y0,x-x0,y-y0)
        vis = img.copy()
        cv2.rectangle(vis, (x0,y0), (x,y), (0,255,0), 2)
        cv2.imshow("ROI", vis)
    elif event == cv2.EVENT_LBUTTONUP and p0 is not None:
        x0,y0 = p0; w = x-x0; h = y-y0
        if w<0: x0 += w; w = -w
        if h<0: y0 += h; h = -h
        print(f"{x0},{y0},{w},{h}")
        cv2.destroyAllWindows()

cv2.namedWindow("ROI", cv2.WINDOW_NORMAL)
cv2.setMouseCallback("ROI", on_mouse)
cv2.imshow("ROI", img); cv2.waitKey(0)
