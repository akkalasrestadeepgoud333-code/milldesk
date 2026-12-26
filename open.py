"""What the MillDesk desktop icon does: start MillDesk if it is not running, then open it in the browser."""
import os
import socket
import subprocess
import time
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent
PORT = 8000


def running():
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def main():
    if not running():
        print("Starting MillDesk, please wait ...")
        start = subprocess.STARTUPINFO()
        start.dwFlags, start.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 7  # minimised, without taking the focus
        subprocess.Popen([os.environ.get("COMSPEC", "cmd.exe"), "/c", str(BASE / "start.bat")], cwd=BASE,
                         creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=start)
        until = time.time() + 600  # the first start after an update takes longer
        while not running():
            if time.time() > until:
                raise SystemExit("MillDesk did not start. Open start.bat and read what it says.")
            time.sleep(1)
    if not os.environ.get("MILLDESK_NO_BROWSER"):
        webbrowser.open(f"http://localhost:{PORT}")


if __name__ == "__main__":
    main()
