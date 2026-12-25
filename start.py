"""Launch Milewise from a fresh checkout using only Python."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if sys.version_info < (3, 12):
        parser.error("Use Python 3.12 or newer. Python 3.13 is recommended.")
    python = (
        ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", ".venv"], cwd=ROOT, check=True)

    def run(*command):
        subprocess.run([str(python), *command], cwd=ROOT, check=True)

    run("-m", "pip", "install", "--disable-pip-version-check", "-r", "requirements.txt")
    run("-m", "planner.catalog")
    address = f"127.0.0.1:{args.port}"
    print(f"Open http://{address}/", flush=True)
    run("manage.py", "runserver", address, "--noreload")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
