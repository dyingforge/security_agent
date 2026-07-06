import sys
import subprocess


def main() -> int:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-v"],
        cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent),
    )
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
