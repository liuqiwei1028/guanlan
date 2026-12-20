"""Create the local development environment and run checks or the browser app."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
env = ROOT / ".venv"
python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

def run(*args):
    subprocess.run([str(a) for a in args], check=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="run offline tests and exit")
    parser.add_argument("--serve", action="store_true", help="launch without opening a browser")
    parser.add_argument("--offline", action="store_true", help="use bundled wheels only")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        raise SystemExit("Please install Python 3.10 or newer.")
    if not python.is_file():
        run(sys.executable, "-m", "venv", env)
    wheels = ROOT / 'transfer-cache' / 'wheels'
    pip = [python, "-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements-dev.txt"]
    if wheels.exists() or args.offline:
        try:
            run(*pip, "--no-index", "--find-links", wheels)
        except subprocess.CalledProcessError:
            if args.offline:
                raise
            print("No compatible offline package. Trying the configured Python package index.")
            run(*pip)
    else:
        run(*pip)
    if args.check:
        run(python, "-X", "utf8", "-m", "unittest", "discover", "-q")
        if shutil.which("node"):
            for js in [*sorted(Path("static").glob("*.js")), Path("android/phone.js")]:
                run("node", "--check", js)
            run("node", "android/check_bridge.js")
        else:
            print("Node.js unavailable. Skipped JS checks.")
        return
    if args.serve:
        run(python, "-X", "utf8", "desktop.py", "--serve")
    else:
        run(python, "-X", "utf8", "desktop.py")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError as e:
        raise SystemExit(e.returncode)
