# Media Production Engine

## Manifest JSON w wersji 1

Zapisz manifest jako UTF-8 w katalogu `workspace/input/`. Ścieżki w polach
`path` są względne wobec tego katalogu, także gdy manifest leży w podkatalogu.
Kolejność obiektów w `scenes` określa kolejność montażu.

```json
{
  "schema_version": 1,
  "project_id": "proba-lokalna",
  "title": "Próba lokalna",
  "language": "pl",
  "video": {
    "width": 1920,
    "height": 1080,
    "fps": 30
  },
  "scenes": [
    {
      "id": "intro",
      "image": {
        "path": "proba/plansza.png",
        "provenance": {
          "source": "Plansza autora projektu",
          "rights": "Zgoda autora na użycie lokalne"
        }
      },
      "audio": {
        "path": "proba/nagranie.wav",
        "provenance": {
          "source": "Nagranie autora projektu",
          "rights": "Zgoda autora na użycie lokalne"
        }
      }
    }
  ]
}
```

| Pole | Wymagania |
| --- | --- |
| `schema_version` | Liczba całkowita `1`. |
| `project_id`, `scenes[].id` | Identyfikatory o długości od 1 do 64 znaków ASCII. Pierwszy znak to litera lub cyfra. Dalsze znaki mogą zawierać także `_` i `-`. Identyfikatory scen są unikalne w obrębie manifestu. |
| `title`, `language` | Niepusty tytuł i znacznik języka w postaci np. `pl` lub `en-US`. Walidacja sprawdza składnię znacznika. |
| `video` | Wymagane wartości całkowite `1920`, `1080`, `30`. |
| `scenes` | Niepusta tablica scen. Każda zawiera `id`, `image` i `audio`. |
| `image.path`, `audio.path` | Istniejące pliki PNG oraz WAV PCM mono lub stereo z dodatnią częstotliwością próbkowania. Używaj separatora `/` i pomijaj segmenty `.` oraz `..`. Walidacja odrzuca ścieżki absolutne, adresy URL, dyski, ścieżki UNC oraz odnośniki prowadzące poza katalog wejściowy. |
| `image.provenance`, `audio.provenance` | Pola `source` i `rights` zawierają niepusty opis pochodzenia i uprawnień dla każdego materiału. Ich weryfikacja merytoryczna należy do osoby akceptującej. |

Wszystkie wymienione pola są wymagane. Dodatkowe pola są pomijane.

## Renderowanie i przekazanie do przeglądu

Czas sceny wynika z liczby próbek przypisanej ścieżki WAV i jest zaokrąglany
w górę do pełnej klatki. FFmpeg skaluje grafikę proporcjonalnie, dodaje czarne
marginesy i uzupełnia końcówkę sceny ciszą w razie potrzeby. Film zawiera
jeden strumień H.264 w 1920 × 1080 przy 30 FPS i jeden strumień AAC stereo
48 kHz w kontenerze MP4 (`mp42`). FFprobe sprawdza te wartości, liczbę
klatek oraz czas trwania kontenera i audio z tolerancją jednej klatki.
Cięcia między planszami są bezpośrednie. Język i tytuł pozostają w metadanych
projektu w raportach.

| Ścieżka w `workspace/` | Zawartość |
| --- | --- |
| `processing/<run_id>/` | Katalog przebiegu z ewentualnym niedokończonym lub odrzuconym filmem. |
| `processing/<run_id>/filters.txt` | Graf filtrów odczytywany przez FFmpeg z katalogu roboczego przebiegu. |
| `processing/<run_id>/technical-report.json` | Diagnostyka po wykrytym błędzie. |
| `output/<run_id>/film.mp4` | Film po pozytywnej kontroli technicznej. |
| `output/<run_id>/technical-report.json` | Raport kontroli technicznej. |
| `review/<run_id>/review.json` | Dane do ręcznej akceptacji z odnośnikami do filmu i raportu. |

Identyfikator przebiegu to losowy UUID w zapisie szesnastkowym. Silnik używa
osobnego katalogu roboczego dla każdego uruchomienia. Po walidacji film
i raport trafiają razem do `output` przez zmianę nazwy katalogu
zawierającego wyłącznie te dwa artefakty. Dopiero potem silnik przenosi
przygotowany rekord do `review`. Przeniesienia wymagają
wspólnego systemu plików dla `processing`, `output` i `review`.

Przerwanie przed pierwszym przeniesieniem pozostawia artefakty w
`processing`. Przerwanie między przeniesieniami pozostawia w `output`
poprawny film i raport techniczny, a rekord przeglądu pozostaje w
`processing`. Taki wynik zachowuje status techniczny `passed` i pozostaje
poza kolejką ręcznej akceptacji. Obsługiwany błąd przeniesienia zapisywany
jest w osobnym raporcie diagnostycznym etapu `handoff`. Aby uzyskać wynik
z rekordem przeglądu, uruchom ponownie ten sam manifest. Powstanie oddzielny
przebieg z nowym identyfikatorem.

## Raport techniczny i ręczna akceptacja

Raport techniczny ma format JSON z `schema_version: 1`.

| Pole | Znaczenie |
| --- | --- |
| `run_id`, `manifest` | Identyfikator przebiegu i ścieżka manifestu względem katalogu wejściowego. |
| `status` | `passed` dla kompletnego wyniku po walidacji lub `failed` dla błędu przebiegu. |
| `project`, `scenes` | Identyfikator, tytuł i język projektu oraz uporządkowana lista scen z liczbą klatek, ścieżkami materiałów i pochodzeniem. Dostępne po walidacji manifestu. |
| `expected` | Kontener, kodeki, rozdzielczość, FPS i parametry audio. Po walidacji manifestu także oczekiwana liczba klatek i czas w sekundach. |
| `probe` | Zmierzone dane FFprobe, w tym `format` i `streams`, lub `null`, gdy inspekcja się nie odbyła albo nie zwróciła wyniku. |
| `errors`, `failed_stage` | Komunikaty o błędach oraz etap awarii, jeśli wystąpiła. Etapy to `manifest`, `render`, `probe` i `handoff`. |

`review.json` w wersji 1 zawiera `run_id`, `project`, status
`pending_manual_review` oraz ścieżki `film` i `technical_report` względem
katalogu workspace. Osoba akceptująca odtwarza film, sprawdza treść, dźwięk
i pochodzenie materiałów, po czym podejmuje decyzję ręcznie.

## Weryfikacja prototypu

Testy lokalne sprawdzają poprawny montaż z kolejnością plansz na granicach
scen, niekompletny manifest, brak pliku, niedozwolone ścieżki, odrzucenie
filmu o rozdzielczości 320 × 180, ponowny przebieg z zachowaniem bajtów
pierwszego wyniku i pozostawienie częściowego filmu w `processing`
po błędzie renderowania. Testy regresji po przeglądzie PR #2 weryfikują
brak rekordu przeglądu przy brakującym artefakcie, przerwanie przed każdym
przeniesieniem, zachowanie zweryfikowanego wyniku po błędzie przekazania
oraz raport dla nagłówka WAV z zerową częstotliwością. Dwa testy renderowania
sprawdzają zawartość katalogów `processing` i `output` oraz działanie
renderera z osobnymi katalogami roboczym i docelowym oraz ścieżkami
względnymi. Wszystkie 13 testów przeszło na Windows pod Pythonem 3.13.14
i 3.14.0, z FFmpeg i FFprobe 9.1. Zmiany po przeglądzie obejmują
`src/video/engine.py`, `src/video/manifest.py`, `src/video/render.py`,
`tests/test_media_engine.py` i niniejszą dokumentację.

FFprobe potwierdził dla filmu demonstracyjnego MP4, H.264, AAC stereo 48 kHz,
1920 × 1080 przy 30 FPS, 71 klatek i czas 2,366667 s. Pełne dekodowanie
strumieni wideo i audio przez FFmpeg zakończyło się poprawnie.

Zmienione pliki repozytorium

- `src/video/engine.py`, `src/video/manifest.py`, `src/video/render.py`
- `tests/generate_media_fixtures.py`, `tests/test_media_engine.py`
- `README.md`, `docs/ARCHITECTURE.md`, `docs/MEDIA_PRODUCTION_ENGINE.md`

Polecenia uruchomienia znajdują się w [README](../README.md).
