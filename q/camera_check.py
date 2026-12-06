"""Camera check. Run in App Lab as python/main.py (needs the cv2 already in the container).
Plug the webcam in BEFORE pressing Run. Prints what each video node is and whether
OpenCV can read a frame from it.
"""
import glob
import os

print("== /dev/video* ==", sorted(glob.glob("/dev/video*")))
print("== names (sysfs) ==")
for d in sorted(glob.glob("/sys/class/video4linux/video*")):
    try:
        name = open(os.path.join(d, "name")).read().strip()
    except Exception as e:
        name = f"(unreadable: {e})"
    print(os.path.basename(d), "->", name)
print("== usb devices (sysfs) ==")
for d in sorted(glob.glob("/sys/bus/usb/devices/*")):
    try:
        prod = open(os.path.join(d, "product")).read().strip()
        print(os.path.basename(d), "->", prod)
    except Exception:
        pass

import cv2
print("== OpenCV capture test ==")
for path in sorted(glob.glob("/dev/video*")):
    cap = cv2.VideoCapture(path, cv2.CAP_V4L2)
    ok, frame = (cap.read() if cap.isOpened() else (False, None))
    print(path, "opened:", cap.isOpened(), "frame:", frame.shape if ok else None)
    cap.release()
