"""Compare the required FFprobe measurements without treating missing data as a mismatch."""

import re
from dataclasses import dataclass
from fractions import Fraction

from ..audio.quality import wav_probe_checks
from ..video.manifest import FPS, HEIGHT, SAMPLE_RATE, WIDTH
from ..video.render import as_fraction

FRAME_TOLERANCE = Fraction(1, FPS)
SAMPLE_TOLERANCE = Fraction(1, SAMPLE_RATE)
FFPROBE_NUMBER = re.compile(r"-?[0-9]{1,24}(?:[./][0-9]{1,24})?")
STREAM_TYPES = ("video", "audio", "subtitle", "data", "attachment")


def number(value: object) -> Fraction | None:
    if isinstance(value, str) and not FFPROBE_NUMBER.fullmatch(value):
        return None
    return as_fraction(value) if type(value) in (str, int, float) else None


def field(data: dict, key: str, expected: str | int) -> bool | None:
    value = data.get(key)
    if type(value) is not type(expected) or value == "":
        return None
    return value == expected


def ratio(data: dict, key: str, expected: int) -> bool | None:
    value = number(data.get(key))
    return None if value is None else value == expected


def within_duration(value: Fraction | None, expected: Fraction, tolerance: Fraction) -> bool | None:
    return None if value is None else value > 0 and abs(value - expected) <= tolerance


@dataclass(frozen=True)
class FilmTimeline:
    """Timing fields from an identified MP4 container and its video stream."""

    frames: Fraction | None
    rates: tuple[Fraction | None, Fraction | None]
    container_duration: Fraction | None
    video_duration: Fraction | None

    def matches(self, frames: int, fps: int) -> bool | None:
        expected = Fraction(frames, fps)
        checks = (
            self.frames == frames if self.frames is not None and self.frames > 0
            and self.frames.denominator == 1 else None,
            *(rate == fps if rate is not None and rate > 0 else None for rate in self.rates),
            *(within_duration(duration, expected, FRAME_TOLERANCE) if duration is not None and duration > 0
              else None for duration in (self.container_duration, self.video_duration)),
        )
        if False in checks:
            return False
        return None if None in checks else True


@dataclass(frozen=True)
class FilmMeasurements:
    checks: tuple[bool | None, ...]
    durations: tuple[Fraction | None, ...]
    video_duration: bool | None
    timeline: FilmTimeline | None

    @property
    def complete(self) -> bool:
        return None not in self.checks and self.video_duration is not None

    @property
    def passed(self) -> bool:
        return self.complete and all(self.checks) and self.video_duration is True


def film_measurements(probe: object, frames: int) -> FilmMeasurements:
    probe = probe if isinstance(probe, dict) else {}
    container = probe.get("format")
    container = container if isinstance(container, dict) else {}
    tags = container.get("tags")
    tags = tags if isinstance(tags, dict) else {}
    format_name = container.get("format_name")
    format_known = isinstance(format_name, str) and bool(format_name)
    streams = probe.get("streams")
    streams = streams if isinstance(streams, list) else None
    typed = [item for item in streams or () if isinstance(item, dict)
             and item.get("codec_type") in STREAM_TYPES]
    video = [item for item in typed if item["codec_type"] == "video"]
    audio = [item for item in typed if item["codec_type"] == "audio"]
    count_matches = None
    if streams is not None and len(typed) == len(streams) and (typed or format_known):
        count_matches = len(typed) == 2 and len(video) == len(audio) == 1
    elif len(typed) > 2 or len(video) > 1 or len(audio) > 1:
        count_matches = False

    is_mp4 = "mp4" in format_name.split(",") if format_known else None
    checks = [
        is_mp4,
        field(tags, "major_brand", "mp42"), count_matches,
    ]
    video_stream = video[0] if len(video) == 1 else {}
    audio_stream = audio[0] if len(audio) == 1 else {}
    if video_stream:
        checks.extend((
            field(video_stream, "codec_name", "h264"), field(video_stream, "width", WIDTH),
            field(video_stream, "height", HEIGHT), ratio(video_stream, "avg_frame_rate", FPS),
            ratio(video_stream, "r_frame_rate", FPS), ratio(video_stream, "nb_frames", frames),
        ))
    if audio_stream:
        checks.extend((field(audio_stream, "codec_name", "aac"), field(audio_stream, "channels", 2),
                       ratio(audio_stream, "sample_rate", SAMPLE_RATE)))
    durations = tuple(number(item.get("duration")) for item in (container, audio_stream, video_stream))
    expected = Fraction(frames, FPS)
    checks.append(within_duration(durations[0], expected, FRAME_TOLERANCE))
    if audio_stream:
        checks.append(within_duration(durations[1], expected, FRAME_TOLERANCE))
    video_duration = within_duration(durations[2], expected, FRAME_TOLERANCE) if video_stream else (
        False if count_matches is False else None
    )
    timeline = None
    if is_mp4 and video_stream and len(typed) == len(streams):
        timeline = FilmTimeline(
            number(video_stream.get("nb_frames")),
            (number(video_stream.get("avg_frame_rate")), number(video_stream.get("r_frame_rate"))),
            durations[0], durations[2],
        )
    return FilmMeasurements(tuple(checks), durations, video_duration, timeline)


def wav_probe_matches(probe: object, duration: Fraction, *, current: dict | None = None) -> bool:
    if not isinstance(probe, dict):
        return False
    container, stream = probe.get("format"), probe.get("stream")
    if not isinstance(container, dict) or not isinstance(stream, dict):
        return False
    durations = tuple(number(item.get("duration")) for item in (container, stream))
    if not all(wav_probe_checks(container, stream, float(duration))) or not all(
        within_duration(value, duration, SAMPLE_TOLERANCE) for value in durations
    ):
        return False
    return current is None or all(
        abs(saved - number(current[key]["duration"])) <= SAMPLE_TOLERANCE
        for saved, key in zip(durations, ("format", "stream"), strict=True)
    )
