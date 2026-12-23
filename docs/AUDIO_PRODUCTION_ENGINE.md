# Audio Production Engine

Silnik tworzy po jednym pliku narracji na scenę z manifestu JSON w wersji 1.
Po syntezie i walidacji zapisuje pliki WAV, raport, rekord do odsłuchu
i indeks ścieżek do Media Production Engine.

## Wybór TTS

| Rozwiązanie | Ocena dla Windows i narracji polskiej oraz angielskiej |
| --- | --- |
| **Piper TTS (OHF-Voice)** | Lokalna synteza neuronowa, głosy PL i EN, bez subskrypcji. Pakiet 1.9.2 ma koło CPython `abi3` dla Windows x64. CLI izoluje wersję interpretera silnika od wersji środowiska Piper. Naturalność i wymowę ocenia się w odsłuchu wybranego głosu. [Dokumentacja CLI](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md), [pliki wydania](https://pypi.org/project/piper-tts/1.9.2/#files) |
| **Windows SAPI** | Lokalne głosy zależą od instalacji i wersji Windows. Dostęp przez COM z PowerShell oddziela SAPI od wersji Pythona. Microsoft wymienia głosy PL i EN, a dostępność w SAPI wymaga sprawdzenia na urządzeniu. Prawa do komercyjnego użycia nagrań wymagają osobnego sprawdzenia warunków danego głosu. Lokalna próba enumeracji SAPI zwróciła błąd `0x80045039`. [Lista głosów Windows](https://support.microsoft.com/en-us/accessibility/windows/narrator/appendix-a-supported-languages-and-voices), [warunki Windows](https://www.microsoft.com/licensing/terms/product/WindowsDesktopOperatingSystem/all) |
| **eSpeak NG** | Lokalny CLI i instalator x64, języki PL i EN, kod GPL-3.0-or-later. Synteza formantowa daje mechaniczne brzmienie i jest mniej odpowiednia do dłuższej narracji. Komercyjne korzystanie z programu dopuszcza GPL, a przy jego dystrybucji obowiązują jej warunki. [Projekt](https://github.com/espeak-ng/espeak-ng), [instalacja](https://github.com/espeak-ng/espeak-ng/blob/master/docs/guide.md) |
| **sherpa-onnx** | Lokalny silnik TTS z CLI dla Windows i obsługą modeli Piper. Kod projektu jest na licencji Apache-2.0. Dostępność języków, naturalność i prawa zależą od konkretnego modelu. Bezpośrednie CLI Piper umożliwia użycie tych głosów przy mniejszej liczbie komponentów. [Dokumentacja TTS](https://k2-fsa.github.io/sherpa/onnx/tts/index.html), [licencja](https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE) |

MVP używa **Piper 1.9.2**. Głosy `pl_PL-darkman-medium` i
`en_US-joe-medium` sprawdzono w rzeczywistej syntezie na Windows x64
i Pythonie 3.14. Kod silnika korzysta z biblioteki
standardowej Pythona i przeszedł testy deterministyczne na 3.13.14 i 3.14.0.
Adapter przyjmuje głosy polskie i angielskie korzystające z lokalnego
fonemizatora eSpeak. Wersje `pl-PL`, `en-US` i `en-GB` wybierają głos
oddzielnie, a znaczniki `pl` i `en` utrzymują zgodność wcześniejszych manifestów.
[Metadane wydania](https://pypi.org/project/piper-tts/1.9.2/)

### Licencja i pochodzenie

Piper jest udostępniany na GPL-3.0-or-later. Adapter uruchamia osobno
zainstalowany CLI i otrzymuje WAV. Warunki dystrybucji kodu Piper oraz prawa do
wag modelu, danych treningowych i wygenerowanej narracji należy sprawdzać
oddzielnie. Według karty `pl_PL-darkman-medium` zestaw nagrań oraz dane modelu
bazowego `nl_BE-rdh-medium` są na CC0. OHF-Voice wymienia tę wersję w zestawieniu
głosów, których cały łańcuch treningu korzysta z nagrań dopuszczających użycie
komercyjne. Oznaczenie MIT na stronie zbiorczej kolekcji modeli nie zastępuje
sprawdzenia konkretnego modelu i jego pochodzenia. Angielska demonstracja
używa przypiętej rewizji `en_US-joe-medium` z danymi CC0 w całym łańcuchu
treningu. [Rewizja, sumy kontrolne i ocena ręczna](AUDIO_PRONUNCIATION_AUDIT.md)

[Licencjonowanie Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md),
[zestawienie głosów](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md),
[karta darkman](https://huggingface.co/rhasspy/piper-voices/raw/main/pl/pl_PL/darkman/medium/MODEL_CARD)

W demonstracji użyto pliku ONNX o SHA-256
`cf757ee307e3a7c23d5d8f69934deab51683d01c1c6be376d3e13146020f1530`.
Suma odpowiada artefaktowi opublikowanemu w kolekcji modeli.
[Metadane pliku ONNX](https://huggingface.co/rhasspy/piper-voices/blob/main/pl/pl_PL/darkman/medium/pl_PL-darkman-medium.onnx)

## Instalacja i uruchamianie

Użyj istniejącego Pythona 3.13 lub 3.14 i FFmpeg oraz FFprobe w `PATH`.
Po zatwierdzeniu instalacji i głosu uruchom z katalogu repozytorium polecenia
PowerShell. Pierwsze uruchomienie wymaga pobrania wskazanych zależności i modelu.

```powershell
python -m venv workspace/processing/piper-venv
$piper = "./workspace/processing/piper-venv/Scripts/python.exe"
& $piper -m pip install -r requirements-audio.txt
New-Item -ItemType Directory -Force workspace/input/voices | Out-Null
& $piper -m piper_tts.download_voices --data-dir workspace/input/voices pl_PL-darkman-medium
```

W środowisku offline umieść zatwierdzone pliki `<voice>.onnx` i
`<voice>.onnx.json` w `workspace/input/voices/`. Silnik przekazuje Piperowi
pełne ścieżki tych plików. Po instalacji synteza działa lokalnie.

```powershell
Copy-Item templates/audio/nas-san.json workspace/input/nas-san-audio.json
& $piper -m src.audio.engine nas-san-audio.json
# Z interpretera projektu możesz wskazać osobny interpreter Piper.
python -m src.audio.engine nas-san-audio.json --piper-python $piper
```

Oba polecenia uruchamiają osobne przebiegi. `--workspace` wskazuje alternatywny
katalog roboczy. Podaj manifest względem jego podkatalogu `input`.
Używaj zaufanych, zatwierdzonych plików modelu i konfiguracji.

## Manifest v1

Pełny przykład z trzema polskimi narracjami jest w [nas-san.json](../templates/audio/nas-san.json).

| Pole | Wartość |
| --- | --- |
| `schema_version` | Liczba całkowita `1`. |
| `project_id`, `scenes[].id` | Od 1 do 64 znaków ASCII. Pierwszy znak to litera lub cyfra. Dalsze znaki mogą również zawierać `-` i `_`. Identyfikatory scen są unikalne także po zignorowaniu wielkości liter. |
| `title`, `language` | Niepusty tytuł i znacznik języka, np. `pl`, `pl-PL`, `en`, `en-US` lub `en-GB`. Piper porównuje go z konfiguracją głosu. |
| `tts.provider`, `tts.voice` | `piper` to domyślny wybór do pracy lokalnej. Wymaga nazwy modelu bez rozszerzenia. Opcjonalny `elevenlabs` wymaga ID głosu dostępnego dla klucza API. |
| `tts.rights` | Wymagana deklaracja praw do ścieżek. Dla Piper jest to opis zależny od głosu, a dla ElevenLabs akceptowana deklaracja to `ElevenLabs Free — wyłącznie testy niekomercyjne.` |
| `tts.parameters` | Opcjonalny obiekt. Dla ElevenLabs można ustawić `model_id`, `voice_settings`, `max_credits`, `max_requests` i `timeout_seconds`. |
| `tts.pronunciation_dictionary` | Opcjonalna ścieżka JSON względem `workspace/input`. Reguły zmieniają wyłącznie tekst przekazany TTS. [Format i próbki](AUDIO_PRONUNCIATION_AUDIT.md) |
| `scenes` | Niepusta tablica w kolejności narracji. Każda scena zawiera `id` i niepusty `narration` w UTF-8. Piper otrzymuje jeden tekst na scenę, a podziały wierszy zastępują spacje. |

| Parametr Piper | Dozwolona wartość |
| --- | --- |
| `length_scale` | Od 0,5 do 2,0. Wartość większa niż 1 wydłuża wymowę. |
| `sentence_silence` | Od 0 do 2 sekund ciszy między zdaniami. |
| `speaker_id` | Liczba całkowita od 0 do liczby mówców w konfiguracji głosu minus 1. |

## Jakość i przekazanie

FFmpeg przetwarza sygnał do mono i 48 kHz, mierzy głośność, następnie używa
drugiego przebiegu `loudnorm` i zapisuje WAV PCM signed 16-bit little-endian.
Cel dla narracji monofonicznej to **−23 LUFS** bez kompensacji dual mono.
Limit normalizatora wynosi **−2 dBTP**. Kontrola końcowa dopuszcza **±1 LU**
wokół celu i wymaga co najwyżej **−1 dBTP**, z zapasem na konwersję do 48 kHz
i PCM. Minimalny czas wynosi 0,4 s ze względu na okno pomiaru LUFS.
[Opis filtra loudnorm](https://ffmpeg.org/ffmpeg-filters.html#loudnorm)

Weryfikacja obejmuje nagłówek WAV, obecność deklarowanych próbek, kontener,
kodek, częstotliwość, liczbę kanałów, czas, pełne dekodowanie z `-xerror`,
głośność i true peak końcowego pliku. Cisza bez mierzalnego sygnału, pliki
uszkodzone i nagrania poza zakresem są odrzucane. Raport techniczny zawiera
parametry zmierzone dla scen, etap i szczegóły ewentualnego błędu. Odsłuch
przez właściciela projektu obejmuje wymowę, treść, tempo i spójność z planszami.

| Ścieżka względem workspace | Zawartość |
| --- | --- |
| `input/` | Manifesty, zatwierdzone modele w `voices/` i indeksy montażowe. |
| `processing/<run_id>/` | Surowe WAV i teksty w `raw/`, etapowe wyniki oraz `technical-report.json` w razie błędu. |
| `output/<run_id>/` | Zweryfikowane WAV i `technical-report.json`. |
| `review/<run_id>/review.json` | Rekord przekazania z oznaczeniem `pending_manual_review`. Późniejsze decyzje dla demonstracji są zapisane w [ocenie ręcznej](AUDIO_PRONUNCIATION_AUDIT.md#końcowa-ocena-ręczna-nas-vs-san). |
| `input/audio/<run_id>/` | Kopie zweryfikowanych WAV i `video-audio.json`, zawierający `scenes[].id` i `scenes[].audio` zgodne z manifestem wideo v1. Ścieżki WAV są względne wobec `input/`. |

Każdy przebieg używa losowego UUID i zakłada osobny katalog roboczy. Ścieżki
manifestu i modeli są ograniczone do katalogu wejściowego. Wyniki są
przenoszone etapami na tym samym systemie plików. Indeks i WAV dla montażu
pojawiają się razem, po walidacji wszystkich scen i zapisaniu rekordu
przeglądu. Przerwanie podczas przekazania może pozostawić zweryfikowane WAV
w `output/` lub rekord oczekujący w `review/` bez aktywnego indeksu montażowego.
Ponowienie tworzy nowy przebieg.

### Film NAS vs. SAN

Wygeneruj plansze istniejącym rendererem (wymaga już zainstalowanego Pillow).
Użyj ścieżek indeksów wypisanych przez silniki, zapisanych względem `workspace/input`.
Narzędzie demonstracyjne połączy ścieżki i plansze po identyfikatorach scen.

```powershell
python -m src.graphics.engine templates/infographics/nas-san.json
python -m src.audio.demo graphics/<graphics_run_id>/video-images.json audio/<audio_run_id>/video-audio.json
```

Film MP4 i jego raport są w `output/<video_run_id>/`. Zmontowano
trzy plansze o niezmienionym wzorcu w 1920 × 1080 przy 30 FPS z dźwiękiem AAC
stereo 48 kHz. Własny manifest montażu może użyć wpisów `audio` z indeksu
i wpisów `image` z Graphic Production Engine.

Wariant en-US korzysta z [angielskiego manifestu narracji](../templates/audio/nas-san-en.json)
i [angielskich plansz](../templates/infographics/nas-san-en.json).
Skopiuj używany [słownik](../templates/audio/pronunciation/nas-san.json) do
`workspace/input/pronunciation/nas-san.json`. Jeśli wybrany model angielski
jest już zatwierdzony i dostępny lokalnie, uruchom audio z angielskim
manifestem w `workspace/input` i przekaż obu indeksom polecenie `src.audio.demo`.
[Dobór modeli i status demonstracji](AUDIO_PRONUNCIATION_AUDIT.md)

## Testy i zakres zmian

```powershell
python -m unittest discover -s tests -v
$env:AUDIO_TEST_PIPER_PYTHON = (Resolve-Path $piper).Path
python -m unittest discover -s tests/real_tts -v
```

Zestaw podstawowy obejmuje 139 testów, w tym 83 testy grafiki, audio
i wideo oraz 56 testów researchu. Testy audio i wideo obejmują 28 testów
ElevenLabs. Testy audio korzystają z
lokalnych danych testowych i mocków HTTP. Zestaw wymaga FFmpeg, FFprobe
i Pillow. Osobny zestaw zawiera **4 testy rzeczywistej syntezy Piper**,
po dwa dla PL i EN, z lokalnymi modelami i wskazanym interpreterem Piper.
Oba zestawy działają offline.
[Historyczne wyniki testów integracji](ELEVENLABS_INTEGRATION.md#weryfikacja-021c)

Filmy demonstracyjne PL i EN przeszły kontrolę techniczną. Właściciel
zaakceptował film EN jakościowo, a wymowa angielskich terminów w narracji PL
wymaga dalszej pracy. [Wyniki](AUDIO_PRONUNCIATION_AUDIT.md)

`src/audio/` zawiera walidację, orkiestrację, adapter TTS, normalizację,
kontrolę jakości, raportowanie i montaż demonstracyjny. Przykład znajduje
się w `templates/audio/nas-san.json`, zależność opcjonalna w
`requirements-audio.txt`, a testy w `tests/test_audio_engine.py` i
`tests/real_tts/test_piper.py`. README i dokument architektury opisują nowy
przepływ. CLI rejestruje lokalnego dostawcę Piper i opcjonalnego ElevenLabs.
ElevenLabs wymaga jawnego wyboru w manifeście i `--allow-elevenlabs` do
syntezy. `--dry-run` sprawdza plan i budżet bez sieci. Programowe wywołanie
`produce(..., providers=...)` przyjmuje mapę adapterów. Dodatkowy adapter
wymaga jawnego wskazania przez wywołującego jako lokalny w `local_provider_names`.
Nazwa `elevenlabs` jest zarezerwowana dla adapterów `ElevenLabsProvider`.
Adapter implementuje `prepare` i `synthesize`, a jego PCM WAV przechodzi
wspólną normalizację i kontrolę. Reguły `piper_ipa` są właściwe dla Piper.
Raport pokazuje wynik walidacji WAV w `audio_validation` i wynik przekazania
indeksu w `handoff_status`. Status przebiegu `passed` jest zapisywany po
udostępnieniu indeksu. Przy błędzie przekazania już zapisane WAV pozostają
dostępne, a diagnostyka wskazuje etap `handoff`.
Próbki ElevenLabs i Piper w języku polskim wykorzystały ten sam tekst.
Obie przeszły kontrolę głośności i kontraktu montażowego. Ręczny odsłuch
próbki zdalnej potwierdził przydatność do dalszych testów niekomercyjnych.
[Podsumowanie próbki, dry-run i testy ElevenLabs](ELEVENLABS_INTEGRATION.md)
