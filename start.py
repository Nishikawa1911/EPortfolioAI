# start.py - Visual Studio-да "Start" (F5) немесе run.bat басқанда іске қосылады.
import importlib.util
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

REQUIRED = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "multipart": "python-multipart",
    "pypdf": "pypdf",
    "google.genai": "google-genai",
    "pydantic": "pydantic",
}


def free_port(start=8000):
    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return start


def open_when_ready(port):
    url = f"http://127.0.0.1:{port}"
    for _ in range(120):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                time.sleep(0.6)
                break
        time.sleep(0.5)
    try:
        if os.name == "nt" and hasattr(os, "startfile"):
            os.startfile(url)
        elif not webbrowser.open(url):
            webbrowser.open_new_tab(url)
    except Exception:
        pass


def main():
    missing = [pkg for mod, pkg in REQUIRED.items() if importlib.util.find_spec(mod) is None]
    if missing:
        print("Installing libraries (first run only, internet needed):", ", ".join(missing))
        subprocess.check_call([sys.executable, "-m", "pip", "install", *missing])

    import uvicorn
    from main import app

    port = free_port(8000)
    threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
    print(f"\n=== E-Portfolio AI is running: http://127.0.0.1:{port}  (stop: Shift+F5 / Ctrl+C) ===\n")
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception:
        traceback.print_exc()
        print("\nERROR: copy the text above and send it to the developer.")
        try:
            input("Press Enter to close...")
        except Exception:
            pass
