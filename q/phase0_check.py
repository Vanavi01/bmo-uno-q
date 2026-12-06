"""Phase 0 board check. In App Lab: make a throwaway app, paste this as
python/main.py, hit Run, and copy the console output. (Plain `python3` over
SSH/adb shell also works.) No pip packages needed.
"""
import glob
import platform
import shutil
import socket
import subprocess


def sh(cmd):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15)
        return (r.stdout + r.stderr).strip() or "(no output)"
    except Exception as e:
        return f"(failed: {e})"


print("== kernel ==", platform.platform())
print("== memory ==\n" + sh("free -h"))
print("== disk ==\n" + sh("df -h /"))
print("== cpu cores ==", sh("nproc"))
print("== python ==", platform.python_version())
for mod in ("paho.mqtt.client", "cv2", "numpy", "llama_cpp"):
    try:
        __import__(mod)
        print(f"module {mod}: OK")
    except Exception as e:
        print(f"module {mod}: MISSING ({e})")
print("== llama-server / ollama on PATH ==", shutil.which("llama-server"), shutil.which("ollama"))
print("== bluetooth ==\n" + sh("bluetoothctl list"))
print("== hid-nintendo ==\n" + sh("modinfo hid_nintendo | head -3"))
print("== cameras ==", glob.glob("/dev/video*") or "none")
print("== usb ==\n" + sh("lsusb"))
for port in (8080, 8081):
    try:
        socket.create_connection(("test.mosquitto.org", port), timeout=5).close()
        print(f"broker port {port}: reachable")
    except Exception as e:
        print(f"broker port {port}: FAILED ({e})")
