# Twitter Automation

Projekt przygotowuje lokalnie materiały edukacyjne na podstawie
wersjonowanych manifestów. Obecne MVP obejmuje cztery moduły.
Publiczne repozytorium projektu to `Twitter_Automation_Public`.

| Moduł | Dane wejściowe i wynik |
| --- | --- |
| [Research Engine](docs/RESEARCH_ENGINE.md) | Brief, lokalne źródła i twierdzenia → Research Package v2 oraz decyzje operatora. |
| [Graphic Production Engine](docs/GRAPHIC_PRODUCTION_ENGINE.md) | Manifest infografiki → plansze PNG i indeks do montażu. |
| [Audio Production Engine](docs/AUDIO_PRODUCTION_ENGINE.md) | Teksty scen → ścieżki WAV i indeks. Lokalny Piper oraz opcjonalny adapter ElevenLabs. |
| [Media Production Engine](docs/MEDIA_PRODUCTION_ENGINE.md) | Manifest scen, plansze i audio → MP4, raport techniczny i pakiet do przeglądu. |

Silniki uruchamia się osobno. Indeksy grafiki i audio można wykorzystać w
manifeście wideo. Moduły zapisują pliki robocze i wyniki w `workspace/`.
Kontrola techniczna i decyzja o wykorzystaniu materiału to osobne etapy.
[Architektura i przepływ danych](docs/ARCHITECTURE.md)

## Wymagania lokalne

- Python 3.13 lub 3.14. Silniki researchu i wideo korzystają z biblioteki standardowej.
- Pillow 13.0.0 do uruchomienia Graphic Production Engine i jego testów.
- Git.
- FFmpeg i FFprobe w `PATH`. Użyj kompilacji FFmpeg z enkoderami
  `libx264` i `aac`. Prototyp sprawdzono na FFmpeg i FFprobe 9.1.

W katalogu repozytorium utwórz i aktywuj lokalne środowisko. Przykład
dla Windows PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Przed samodzielnym kopiowaniem manifestów utwórz lokalny katalog wejścia.

```powershell
New-Item -ItemType Directory -Force workspace/input | Out-Null
```

## Uruchamianie Research Engine

Z głównego katalogu repozytorium uruchom demonstrację NAS vs. SAN na lokalnych
danych testowych albo przekaż własny manifest i źródła z `workspace/input/`.

```powershell
python -m src.research.demo
python -m src.research.engine moj-research.json
python -m unittest discover -s tests -p test_research_engine.py -v
```

Silnik sprawdza sumy SHA-256 źródeł i zgodność cytatów ze wskazanymi zakresami.
Po poprawnym przebiegu wypisuje ścieżkę do lokalnego indeksu pakietu.
Manifest v1 tworzy Research Package v2. Walidator odczytu sprawdza kompletność
i integralność pakietu, a operator zapisuje decyzję dla wybranego twierdzenia
przez `python -m src.research.approval` (Human-in-the-loop Approval).
Każde twierdzenie zaczyna bez decyzji o dopuszczeniu. Cytaty, deklarowany
werdykt i kolejka przeglądu pozostają dostępne dla operatora.
[Kontrakt pakietu i zapis decyzji](docs/RESEARCH_ENGINE.md#research-approval-v1)

## Uruchamianie Media Production Engine

Z głównego katalogu repozytorium wygeneruj trzy plansze PNG, trzy syntetyczne
dźwięki WAV i manifest testowy. Następnie uruchom silnik i testy.

```powershell
python tests/generate_media_fixtures.py
python -m src.video.engine media-engine-demo/manifest.json
python -m unittest discover -s tests -p test_media_engine.py -v
```

W poleceniach użyj interpretera Python 3.13 lub 3.14 dostępnego w Twoim
środowisku. Generator tworzy `workspace/input/media-engine-demo/` przy
pierwszym uruchomieniu. Przy kolejnych renderach użyj tego samego manifestu.
Każdy przebieg otrzyma własny identyfikator i ścieżki wyjścia.

Silnik wypisuje ścieżkę do technicznie zweryfikowanego MP4. Raport leży obok
filmu w `workspace/output/<run_id>/`, a informacje do ręcznej akceptacji
w `workspace/review/<run_id>/`. W przypadku błędu silnik zwraca kod 1,
a diagnostyka trafia do `workspace/processing/<run_id>/`, jeśli katalog
przebiegu jest zapisywalny.

Aby użyć własnych materiałów, umieść je i manifest w `workspace/input/`,
a jako argument podaj ścieżkę manifestu względem tego katalogu. Opcja
`--workspace` pozwala wskazać inny katalog roboczy. Prototyp działa lokalnie,
bez pliku `.env`. [Kontrakt manifestu i raportu technicznego](docs/MEDIA_PRODUCTION_ENGINE.md)

## Uruchamianie Graphic Production Engine

Wygeneruj diagramy NAS i SAN oraz planszę porównawczą.

```powershell
python -m src.graphics.engine templates/infographics/nas-san.json
```

Polecenie wypisuje ścieżkę do indeksu `video-images.json` w katalogu
`workspace/input/graphics/<run_id>/`. W tym samym katalogu są plansze PNG
1920 × 1080. Pole `image` z indeksu można wstawić do sceny manifestu wideo.
[Instrukcja, format JSON i przykłady](docs/GRAPHIC_PRODUCTION_ENGINE.md)

## Uruchamianie Audio Production Engine

Po przygotowaniu zatwierdzonego środowiska Piper i lokalnego modelu głosu
uruchom syntezę trzech polskich narracji NAS vs. SAN.

```powershell
Copy-Item templates/audio/nas-san.json workspace/input/nas-san-audio.json
python -m src.audio.engine nas-san-audio.json --piper-python ./workspace/processing/piper-venv/Scripts/python.exe
```

Silnik wypisuje ścieżkę do `video-audio.json` w
`workspace/input/audio/<run_id>/`. Indeks zawiera ścieżki WAV PCM 16-bit,
48 kHz, mono po walidacji FFmpeg i FFprobe.
[Instalacja Piper, manifest, licencje i montaż demonstracji](docs/AUDIO_PRODUCTION_ENGINE.md)

Manifest może wskazywać głos osobno dla `pl-PL`, `en-US` i `en-GB`
oraz opcjonalny słownik wymowy. [Audyt wymowy, próbki i angielski NAS vs. SAN](docs/AUDIO_PRONUNCIATION_AUDIT.md)

### ElevenLabs Integration

Pole `tts.provider` wybiera `piper` lub `elevenlabs`. Manifesty demonstracyjne
pozwalają policzyć żądania i oszacować budżet w trybie `--dry-run` bez klucza
API. Rzeczywista synteza wymaga zatwierdzenia kosztu i zakresu, dostępu do
wybranego głosu oraz flagi `--allow-elevenlabs`. Ustaw limit kredytów
dedykowanego klucza także po stronie dostawcy.

```powershell
New-Item -ItemType Directory -Force workspace/input | Out-Null
Copy-Item templates/audio/nas-san-elevenlabs.json workspace/input/nas-san-elevenlabs.json
python -m src.audio.engine nas-san-elevenlabs.json --dry-run
```

[Konfiguracja klucza, limity, prawa i porównanie PL/EN](docs/ELEVENLABS_INTEGRATION.md)

## Konfiguracja

Demonstracje lokalne działają bez `.env`. Plik `.env.example` pokazuje nazwy
zmiennych z pustymi wartościami. Przy zatwierdzonej syntezie ElevenLabs
przekaż klucz w zmiennej środowiskowej procesu. Szczegóły środowiska i
materiały robocze przechowuj zgodnie z [zasadami bezpieczeństwa](docs/SECURITY.md).

## Testowanie

```powershell
python -m unittest discover -s tests -v
```

Zestaw podstawowy obejmuje 139 testów i używa lokalnego FFmpeg/FFprobe
oraz odpowiedzi HTTP z mocków. Na Windows test rzeczywistego dowiązania
symbolicznego może zostać pominięty z powodu uprawnień. Cztery testy
lokalnej syntezy Piper uruchamia się osobno po wskazaniu istniejącej
instalacji i modeli. [Testy Piper](docs/AUDIO_PRODUCTION_ENGINE.md#testy-i-zakres-zmian)

GitHub Actions sprawdza podstawowe testy na Ubuntu i Windows dla
Pythona 3.13 oraz 3.14. Kontrole obejmują też poświadczenia, zależności,
workflow i śledzone pliki. [CI i odtworzenie lokalne](docs/CI_CD.md)

## Ograniczenia MVP i rozwój

Research korzysta z lokalnych źródeł i wymaga decyzji operatora. Silniki
działają na lokalnych danych, a workspace wymaga zaufanych procesów z prawem
zapisu. Synteza zdalna jest opcjonalna. Pełny przepływ od briefu do materiału,
Script Production Engine, napisy, QA, integracja OpenBot,
RAG i infrastruktura inferencyjna należą do [roadmapy](docs/ROADMAP.md).

## Katalogi

- `agents/` — zakres odpowiedzialności i materiały dla ról agentów.
- `config/` — ustawienia projektu i środowisk.
- `workflows/` — definicje przyszłych, kontrolowanych przepływów.
- `src/` — moduły researchu (`src/research/`), grafiki (`src/graphics/`),
  narracji (`src/audio/`) i wideo (`src/video/`).
- `templates/` — szablony infografik, filmów i miniaturek.
- `prompts/` — prompty i instrukcje agentów.
- `tests/` — testy automatyczne i generator lokalnych materiałów testowych.
- `docs/` — dokumentacja architektury, planu i bezpieczeństwa.
- `workspace/` — lokalne materiały wejściowe, pośrednie, wyjściowe i do
  przeglądu; wszystkie wygenerowane materiały zapisuj wyłącznie w
  odpowiednich podkatalogach tego katalogu. Zawartość jest ignorowana przez
  Git, z wyjątkiem plików `.gitkeep`.

## Zasady bezpieczeństwa i akceptacji

Nie publikuj materiałów automatycznie ani nie wykonuj płatnych operacji bez
uprzedniej zgody użytkownika. Materiały wymagają kontroli jakości i ostatecznej
akceptacji użytkownika przed dalszym użyciem lub publikacją.

## Licencja

Copyright 2026 Mateusz Stańczyk

Własny kod projektu, do którego właściciel posiada prawa do udzielenia
licencji, jest objęty [Apache License 2.0](LICENSE) (`Apache-2.0`).
Wersjonowane materiały demonstracyjne są udostępniane za zgodą właściciela.
Warunki korzystania z zależności, modeli, fontów i usług określają ich dostawcy.
[Licencje i pochodzenie zasobów](docs/THIRD_PARTY_LICENSES.md)
