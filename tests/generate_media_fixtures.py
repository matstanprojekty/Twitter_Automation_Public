"""Generate three local PNG boards and WAV tones for the engine tests."""

import argparse
import json
import struct
import wave
import zlib
from pathlib import Path

COLORS = ((205, 48, 65), (37, 162, 85), (41, 98, 200))


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data)) + kind + data
        + struct.pack(">I", zlib.crc32(kind + data))
    )


def board(path: Path, number: int, color: tuple[int, int, int]) -> None:
    width, height = 320, 180
    background = bytes(color) * width
    pattern = (bytes((235, 239, 247)) * 18 + bytes(color) * 8) * number
    marked_row = background[: 72 * 3] + pattern + background[72 * 3 + len(pattern):]
    pixels = b"".join(
        b"\0" + (marked_row if 55 <= row < 125 else background)
        for row in range(height)
    )
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + png_chunk(b"IDAT", zlib.compress(pixels))
        + png_chunk(b"IEND", b"")
    )


def tone(path: Path, period: int, samples: int) -> None:
    pcm = bytearray(samples * 2)
    for index in range(samples):
        half_period = period // 2
        distance = min(index % period, period - index % period)
        sample = (distance * 8_000 // half_period - 4_000)
        envelope = min(index, samples - index - 1, 200)
        struct.pack_into("<h", pcm, index * 2, sample * envelope // 200)
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 24_000, 0, "NONE", "not compressed"))
        file.writeframes(pcm)


def create_fixtures(input_root: Path) -> Path:
    directory = input_root / "media-engine-demo"
    directory.mkdir(parents=True)
    scenes = []
    for index, (color, period, samples) in enumerate(
        zip(COLORS, (120, 80, 60), (13_245, 18_105, 24_403), strict=True), start=1
    ):
        image = directory / f"board-{index}.png"
        audio = directory / f"tone-{index}.wav"
        board(image, index, color)
        tone(audio, period, samples)
        scenes.append({
            "id": f"scene-{index}",
            "image": {
                "path": image.relative_to(input_root).as_posix(),
                "provenance": {
                    "source": "Plansza wygenerowana lokalnie przez generator testów",
                    "rights": "Materiał testowy do użytku lokalnego",
                },
            },
            "audio": {
                "path": audio.relative_to(input_root).as_posix(),
                "provenance": {
                    "source": "Sygnał syntetyczny wygenerowany lokalnie przez generator testów",
                    "rights": "Materiał testowy do użytku lokalnego",
                },
            },
        })
    manifest = directory / "manifest.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "project_id": "media-engine-demo",
        "title": "Media Production Engine — próba lokalna",
        "language": "pl",
        "video": {"width": 1920, "height": 1080, "fps": 30},
        "scenes": scenes,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    args = parser.parse_args()
    try:
        print(create_fixtures(args.workspace / "input"))
    except FileExistsError as exc:
        parser.exit(1, f"Katalog materiałów testowych już istnieje: {exc.filename}\n")
