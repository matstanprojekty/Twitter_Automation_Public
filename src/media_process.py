"""Environment for local multimedia subprocesses."""

import os


def multimedia_env() -> dict[str, str]:
    return {
        name: os.environ[name]
        for name in os.environ
        if name.upper() != "ELEVENLABS_API_KEY"
    }
