"""Run the base unittest suite and reject Python networking before discovery."""

import os
import sys
import unittest
from pathlib import Path


def block_network(event: str, _args: tuple) -> None:
    if event.startswith("socket."):
        raise AssertionError(f"Network operations are forbidden in CI ({event})")


def main() -> None:
    os.environ.pop("ELEVENLABS_API_KEY", None)
    sys.addaudithook(block_network)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    suite = unittest.defaultTestLoader.discover("tests")
    if suite.countTestCases() < 139:
        raise SystemExit("Expected at least 139 base tests. Check unittest discovery.")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
