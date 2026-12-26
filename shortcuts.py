"""Puts a MillDesk icon on the desktop and starts MillDesk when this PC is turned on. setup.bat runs it."""
import os
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$w = New-Object -ComObject WScript.Shell
$desktop = $env:MD_DESKTOP; if (-not $desktop) { $desktop = [Environment]::GetFolderPath('Desktop') }
$startup = $env:MD_STARTUP; if (-not $startup) { $startup = [Environment]::GetFolderPath('Startup') }
foreach ($x in @(@($desktop, 'open.bat', '', 'Open MillDesk'), @($startup, 'start.bat', 'auto', 'Start MillDesk with this PC'))) {
  $s = $w.CreateShortcut((Join-Path $x[0] 'MillDesk.lnk'))
  $s.TargetPath = Join-Path $env:MD_BASE $x[1]; $s.Arguments = $x[2]; $s.Description = $x[3]
  $s.WorkingDirectory = $env:MD_BASE; $s.WindowStyle = 7
  $s.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"
  $s.Save()
}
"""


def main():
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", SCRIPT],
                           env={**os.environ, "MD_BASE": str(BASE)}, capture_output=True, text=True, errors="replace", timeout=60)
        error = r.stderr.strip() if r.returncode else ""
    except (OSError, subprocess.TimeoutExpired) as e:
        error = str(e)
    if error:
        print(f"Could not make the desktop icon ({error[:200]}). Open start.bat to use MillDesk.")
        return 1
    print("A MillDesk icon is on the desktop. MillDesk also starts by itself when this PC is turned on.")
    print("To stop that: press Windows + R, type shell:startup, and delete MillDesk there.")


if __name__ == "__main__":
    sys.exit(main())
