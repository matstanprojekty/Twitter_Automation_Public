"""ElevenLabs REST adapter and per-run credit accounting."""

import http.client
import json
import os
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from ..video.manifest import SAMPLE_RATE, ProductionError, object_value
from ..video.render import tool_path
from .manifest import Manifest
from .processing import ffmpeg_audio

HOST = "api.elevenlabs.io"
OUTPUT_FORMAT = "mp3_44100_128"
DEFAULT_MODEL = "eleven_multilingual_v2"
# Documented base credits per character and maximum characters per request.
MODELS = {
    DEFAULT_MODEL: (1, 10_000),
    "eleven_flash_v2_5": (0.5, 40_000),
    "eleven_turbo_v2_5": (0.5, 40_000),
}
FREE_RIGHTS = "ElevenLabs Free — wyłącznie testy niekomercyjne."
RIGHTS_ERROR = f"ElevenLabs: tts.rights musi jawnie określać przeznaczenie: {FREE_RIGHTS}"
RIGHTS_PREVIEW_LIMIT = 256
# Reject credential-shaped declarations before copying any part to a report.
RIGHTS_SECRET = re.compile(
    r"(?i)\b(?:sk_[0-9a-z_-]+|[0-9a-f]{24,}|xi-api-key|elevenlabs_api_key|bearer)\b"
)
VOICE_PLACEHOLDER = "voice-id-from-my-voices"
MAX_AUDIO_BYTES = 16 * 1024 * 1024
VOICE_RANGES = {
    "stability": (0, 1),
    "similarity_boost": (0, 1),
    "style": (0, 1),
    "speed": (0.7, 1.2),
}

ERROR_CODES = {
    "bad_request": "serwer nie rozpoznał struktury żądania",
    "malformed_json": "serwer odrzucił składnię JSON",
    "invalid_content_type": "serwer odrzucił typ treści żądania",
    "invalid_parameters": "serwer odrzucił wartość parametru",
    "missing_required_field": "brak wymaganego pola w żądaniu",
    "invalid_text": "serwer odrzucił znaki lub formatowanie tekstu",
    "invalid_voice_id": "serwer odrzucił format identyfikatora głosu",
    "invalid_voice_settings": "serwer odrzucił ustawienia głosu",
    "unsupported_model": "model nie obsługuje tej operacji",
    "invalid_audio_format": "serwer odrzucił format audio",
    "invalid_output_format": "serwer odrzucił format wyjściowy",
    "subscription_required": "plan konta nie obejmuje wymaganej funkcji",
    "insufficient_permissions": "brak uprawnień do tej operacji",
    "workspace_access_denied": "brak dostępu do workspace z wybranym zasobem",
    "text_too_long": "tekst przekracza limit modelu",
    "feature_not_available": "funkcja jest niedostępna na tym koncie lub planie",
    "voice_access_denied": "brak dostępu do wybranego głosu",
    "model_access_denied": "brak dostępu do wybranego modelu",
    "insufficient_credits": "brak wystarczających kredytów",
    "rate_limit_exceeded": "przekroczono limit zapytań",
    "concurrent_limit_exceeded": "przekroczono limit równoległych zapytań",
    "internal_error": "wewnętrzny błąd usługi",
    "service_unavailable": "usługa jest chwilowo niedostępna",
    "invalid_api_key": "nieprawidłowy lub wygasły klucz API",
    "missing_permissions": "klucz nie ma uprawnień do syntezy",
    "quota_exceeded": "wyczerpano limit kredytów konta lub klucza",
    "voice_not_found": "głos jest niedostępny dla tego konta",
    "model_not_found": "model jest niedostępny dla tego konta",
    "max_character_limit_exceeded": "tekst przekracza limit modelu",
}
HTTP_ERRORS = {
    400: "serwer odrzucił parametry syntezy",
    401: "klucz jest nieprawidłowy, wygasł lub ma ograniczone uprawnienia",
    402: "operacja wymaga innego planu lub większej puli kredytów",
    403: "brak uprawnień do syntezy, formatu, modelu lub głosu",
    404: "nie znaleziono modelu lub głosu",
    422: "serwer odrzucił dane wejściowe",
    429: "przekroczono limit zapytań lub kredytów",
}


ERROR_PARAMETERS = {"voice_id", "model_id", "text", "voice_settings", "output_format", "language_code"}
MAX_ERROR_BYTES = 8192


class ElevenLabsHTTPError(ProductionError):
    def __init__(self, status: int, code: str | None, description: str, parameter: str | None):
        self.diagnostic = {
            "http_status": status,
            "code": code,
            "description": description,
        }
        if parameter is not None:
            self.diagnostic["parameter"] = parameter
        super().__init__(f"ElevenLabs HTTP {status}: {description}" + (f" [{code}]" if code else ""))


def response_error(response: http.client.HTTPResponse) -> ElevenLabsHTTPError:
    status = response.status
    fallback = "awaria usługi" if 500 <= status < 600 else "nieoczekiwana odpowiedź serwera"
    description = HTTP_ERRORS.get(status, fallback)
    code = None
    parameter = None
    if 400 <= status < 600:
        try:
            body = response.read(MAX_ERROR_BYTES + 1)
            detail = json.loads(body)["detail"] if len(body) <= MAX_ERROR_BYTES else None
        except (ValueError, KeyError, TypeError, RecursionError, OSError, http.client.HTTPException):
            detail = None
        if isinstance(detail, dict):
            # Current API uses detail.code. Older endpoints may use detail.status.
            # Only known vocabulary is safe to retain. The message can echo secrets or input.
            for field in ("code", "status"):
                candidate = detail.get(field)
                if isinstance(candidate, str) and candidate in ERROR_CODES:
                    code = candidate
                    description = ERROR_CODES[code]
                    break
            candidate = detail.get("param")
            if isinstance(candidate, str) and candidate in ERROR_PARAMETERS:
                parameter = candidate
    return ElevenLabsHTTPError(status, code, description, parameter)


def read_audio(response: http.client.HTTPResponse) -> bytes:
    content_type = response.getheader("Content-Type", "").partition(";")[0].strip().lower()
    if content_type != "audio/mpeg":
        raise ProductionError("ElevenLabs: oczekiwano odpowiedzi audio/mpeg")
    declared = response.getheader("Content-Length")
    if declared is not None and (
        not re.fullmatch(r"[0-9]{1,9}", declared) or not 1 <= int(declared) <= MAX_AUDIO_BYTES
    ):
        raise ProductionError("ElevenLabs: niepoprawny lub zbyt duży rozmiar odpowiedzi")
    audio = response.read(MAX_AUDIO_BYTES + 1)
    if declared is not None and int(declared) != len(audio):
        raise ProductionError("ElevenLabs: niekompletna odpowiedź audio")
    if len(audio) > MAX_AUDIO_BYTES:
        raise ProductionError("ElevenLabs: odpowiedź audio przekracza limit rozmiaru")
    if len(audio) < 3 or not (
        audio.startswith(b"ID3") or (audio[0] == 0xFF and (audio[1] & 0xE0) == 0xE0)
    ):
        raise ProductionError("ElevenLabs: odpowiedź nie zawiera danych MP3")
    return audio


def rights_diagnostic(rights: str) -> dict:
    accepted = rights == FREE_RIGHTS
    preview = rights[:RIGHTS_PREVIEW_LIMIT]
    safe = rights.isprintable() and not RIGHTS_SECRET.search(rights)
    return {
        "plan": "Free",
        "rights": FREE_RIGHTS,
        "requested_rights": preview if safe else None,
        "requested_rights_truncated": safe and len(rights) > RIGHTS_PREVIEW_LIMIT,
        "requested_rights_redacted": not safe,
        "rights_validation": "accepted" if accepted else "rejected",
        "rights_rejection_reason": None if accepted else RIGHTS_ERROR,
    }


class ElevenLabsProvider:
    def __init__(self) -> None:
        self.usage: dict = {}
        self.planned = False
        self._authorized = False
        self._rights: str | None = None

    def prepare(
        self, manifest: Manifest, input_root: Path, *, allow_elevenlabs: bool = False,
    ) -> None:
        """Validate configuration offline and bind explicit consent to this run."""
        self.planned = False
        self._authorized = False
        self._rights = None
        if manifest.rights != FREE_RIGHTS:
            raise ProductionError(RIGHTS_ERROR)
        options = manifest.parameters
        if options.keys() - {"model_id", "voice_settings", "max_credits", "max_requests", "timeout_seconds"}:
            raise ProductionError("ElevenLabs: nieznany parametr w tts.parameters")
        self.model = options.get("model_id", DEFAULT_MODEL)
        if not isinstance(self.model, str) or self.model not in MODELS:
            raise ProductionError("ElevenLabs: model bez skonfigurowanej stawki lub poza zakresem MVP")
        self.rate, self.max_characters = MODELS[self.model]
        self.voice = manifest.voice
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.voice):
            raise ProductionError("ElevenLabs: niepoprawny identyfikator głosu")

        self.settings = object_value(options.get("voice_settings", {}), "tts.parameters.voice_settings").copy()
        if self.settings.keys() - {*VOICE_RANGES, "use_speaker_boost"}:
            raise ProductionError("ElevenLabs: nieznane pole w voice_settings")
        for key, value in self.settings.items():
            if key == "use_speaker_boost":
                if type(value) is not bool:
                    raise ProductionError("ElevenLabs: use_speaker_boost wymaga wartości logicznej")
            else:
                lower, upper = VOICE_RANGES[key]
                if type(value) not in (int, float) or not lower <= value <= upper:
                    raise ProductionError(f"ElevenLabs: {key} musi mieścić się w zakresie {lower}–{upper}")

        self.usage = {
            "credits_per_character": self.rate,
            "budget_scope": "local_run",
            "reservation_credits_per_character": 1,
            "verified_max_credits_per_character": None,
            "provider_credit_quota_verified": False,
            "max_credits": self._limit(options, "max_credits", 2_000, 2_000),
            "max_requests": self._limit(options, "max_requests", 10, 50),
            "planned_characters": 0,
            "planned_requests": 0,
            "estimated_credits": 0,
            "reserved_credits": 0,
            "attempted_requests": 0,
            "reported_credits": 0,
            "requests_without_reported_cost": 0,
            "credits_counted_against_budget": 0,
        }
        self.timeout = self._limit(options, "timeout_seconds", 60, 300)
        self._rights = manifest.rights
        self._authorized = allow_elevenlabs is True

    @staticmethod
    def _limit(options: dict, key: str, default: int, maximum: int) -> int:
        value = options.get(key, default)
        if type(value) is not int or not 1 <= value <= maximum:
            raise ProductionError(f"ElevenLabs: {key} wymaga liczby całkowitej od 1 do {maximum}")
        return value

    def plan(self, texts: list[str]) -> None:
        self.planned = False
        counts = [len(text) for text in texts]
        self.usage.update(
            planned_characters=sum(counts),
            planned_requests=len(counts),
            estimated_credits=sum(counts) * self.rate,
            # Reserve one credit per character even when the API model has a discount.
            reserved_credits=sum(counts),
        )
        if any(not 1 <= count <= self.max_characters for count in counts):
            raise ProductionError(f"ElevenLabs: scena przekracza zakres 1–{self.max_characters} znaków")
        if len(counts) > self.usage["max_requests"]:
            raise ProductionError("ElevenLabs: plan przekracza limit zapytań")
        if self.usage["reserved_credits"] > self.usage["max_credits"]:
            raise ProductionError("ElevenLabs: plan przekracza budżet kredytów")
        self.planned = True

    def _require_live_consent(self) -> None:
        if self._rights != FREE_RIGHTS:
            raise ProductionError(RIGHTS_ERROR)
        if not self._authorized:
            raise ProductionError("ElevenLabs: synteza wymaga jawnej zgody allow_elevenlabs=True")

    def synthesize(self, text: str, destination: Path) -> None:
        self._require_live_consent()
        if not self.planned or not 1 <= len(text) <= self.max_characters:
            raise ProductionError("ElevenLabs: wymagany poprawny plan syntezy")
        if self.voice == VOICE_PLACEHOLDER:
            raise ProductionError("ElevenLabs: zastąp przykładowy identyfikator głosem dostępnym na koncie")
        key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
        if not key:
            raise ProductionError("ElevenLabs: ustaw zmienną ELEVENLABS_API_KEY")
        if not re.fullmatch(r"[!-~]{1,512}", key):
            raise ProductionError("ElevenLabs: niepoprawny format klucza API")
        ffmpeg = tool_path("ffmpeg")
        audio = self._request(text, key)
        with TemporaryDirectory(dir=destination.parent) as directory:
            mp3 = Path(directory) / "speech.mp3"
            wav = mp3.with_suffix(".wav")
            mp3.write_bytes(audio)
            try:
                ffmpeg_audio(ffmpeg, mp3, [
                    "-map_metadata", "-1", "-ar", str(SAMPLE_RATE), "-ac", "1",
                    "-c:a", "pcm_s16le", "-f", "wav", str(wav),
                ], input_format="mp3")
            except ProductionError:
                raise ProductionError("ElevenLabs: FFmpeg nie zdekodował odpowiedzi MP3") from None
            wav.rename(destination)

    def _request(self, text: str, key: str) -> bytes:
        self._require_live_consent()
        if not self.planned or not 1 <= len(text) <= self.max_characters:
            raise ProductionError("ElevenLabs: wymagany poprawny plan syntezy")
        usage = self.usage
        if usage["attempted_requests"] >= min(usage["planned_requests"], usage["max_requests"]):
            raise ProductionError("ElevenLabs: osiągnięto limit zapytań")
        reservation = len(text)
        if usage["credits_counted_against_budget"] + reservation > usage["max_credits"]:
            raise ProductionError("ElevenLabs: kolejne zapytanie przekroczyłoby budżet kredytów")
        body = {"text": text, "model_id": self.model}
        if self.settings:
            body["voice_settings"] = self.settings
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        usage["attempted_requests"] += 1
        usage["requests_without_reported_cost"] += 1
        usage["credits_counted_against_budget"] += reservation
        try:
            # HTTPSConnection verifies TLS and performs a single POST without following redirects.
            with closing(http.client.HTTPSConnection(HOST, timeout=self.timeout)) as connection:
                connection.request(
                    "POST", f"/v1/text-to-speech/{self.voice}?output_format={OUTPUT_FORMAT}", encoded,
                    {"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
                )
                with connection.getresponse() as response:
                    if response.status != 200:
                        raise response_error(response)
                    cost = response.getheader("character-cost", "")
                    if re.fullmatch(r"[0-9]{1,9}", cost):
                        reported = int(cost)
                        usage["reported_credits"] += reported
                        usage["requests_without_reported_cost"] -= 1
                        # Record the API value without releasing the conservative reservation.
                        usage["credits_counted_against_budget"] += max(0, reported - reservation)
                    if usage["credits_counted_against_budget"] > usage["max_credits"]:
                        raise ProductionError("ElevenLabs: raportowany koszt przekroczył budżet kredytów")
                    return read_audio(response)
        except TimeoutError:
            raise ProductionError("ElevenLabs: upłynął limit czasu połączenia lub odczytu") from None
        except (http.client.IncompleteRead, http.client.RemoteDisconnected):
            raise ProductionError("ElevenLabs: przerwano pobieranie odpowiedzi audio") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise ProductionError("ElevenLabs: błąd HTTPS lub uszkodzona odpowiedź") from None
