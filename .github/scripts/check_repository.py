"""Check public checkout contents and the input to dependency tools."""

import re
import subprocess
from pathlib import Path


PRIVATE_PATTERNS = (
    ".aws/", ".kube/", ".gnupg/", ".netrc", "_netrc", ".npmrc",
    "*.wav", "*.mp3", "*.mp4", "*.mkv", "*.webm", "*.zip", "*.7z",
)
PINNED_PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*==[A-Za-z0-9][A-Za-z0-9_.!+]*")
EMPTY_ENV_ENTRY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def main() -> None:
    paths = subprocess.check_output([
        "git", "ls-files", "-z", "--cached", "--ignored",
        "--exclude-per-directory=.gitignore",
        *(f"--exclude={pattern}" for pattern in PRIVATE_PATTERNS),
    ])
    if paths:
        print("Private or ignored paths tracked by Git:")
        for path in paths.rstrip(b"\0").split(b"\0"):
            print(f"  {path.decode('utf-8', errors='backslashreplace')!r}")
        raise SystemExit(1)

    for path, pattern in (
        (Path(".env.example"), EMPTY_ENV_ENTRY),
        (Path("requirements.txt"), PINNED_PACKAGE),
    ):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            entry = line.strip()
            if entry and not entry.startswith("#") and not pattern.fullmatch(entry):
                raise SystemExit(f"{path}:{number}: invalid entry for the public CI checkout")

    print("Tracked paths, .env.example and requirements.txt passed.")


if __name__ == "__main__":
    main()
