# Graphic Production Engine MVP

Silnik renderuje edukacyjne diagramy i porównania technologii do RGB PNG
1920 × 1080 (16:9). Działa lokalnie na Pythonie 3.13 lub 3.14 z Pillow 13.0.0.
Pillow 13 obsługuje obie wersje interpretera. [Tabela zgodności Pillow](https://pillow.readthedocs.io/en/stable/installation/python-support.html)

## Uruchomienie

Użyj polecenia `python` wskazującego na Python 3.13 lub 3.14.
Po zatwierdzeniu instalacji utwórz środowisko wirtualne i zainstaluj
zależności z `requirements.txt`. FFmpeg i FFprobe są potrzebne do
montażu i testu integracyjnego. W PowerShell, z katalogu głównego repozytorium:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m src.graphics.engine templates/infographics/nas-san.json
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

CLI przyjmuje ścieżkę do lokalnego JSON i opcjonalne `--workspace <katalog>`.
Jeśli wskazujesz własny katalog roboczy, użyj lokalizacji pod `workspace/`
lub poza repozytorium, żeby pliki wynikowe pozostały poza Gitem.
Zwraca ścieżkę indeksu `workspace/input/graphics/<run_id>/video-images.json`,
a w razie błędu wypisuje komunikat i zwraca kod 1. Każdy przebieg tworzy
katalog o osobnym identyfikatorze UUID. Kolizja kończy przebieg błędem.
Używaj wyników z przebiegów zakończonych powodzeniem. Przerwanie procesu
podczas zapisu może zostawić niekompletny katalog.

## Manifest v1

| Pole | Wymagania |
|---|---|
| `schema_version` | Liczba całkowita `1`. |
| `resolution` | `{"width": 1920, "height": 1080}`, wartości całkowite. |
| `branding` | `{"theme": "educational-dark"}`, ciemnogranatowe tło i niebiesko-turkusowe akcenty. |
| `boards` | Od 1 do 12 plansz w kolejności zapisu do indeksu. |
| `boards[].id` | Identyfikator 1–64 znaków ASCII. Pierwszy znak to litera lub cyfra, pozostałe dopuszczają także `_` i `-`. Unikalny bez uwzględniania wielkości liter. Zastrzeżone nazwy plików są odrzucane. |
| `boards[].title` | Tytuł do 120 znaków. |
| `boards[].template` | `technical_diagram` albo `technology_comparison`. |
| `boards[].text` | `subtitle` do 240 znaków i `takeaway` do 280 znaków. |
| `boards[].sources` | Od 1 do 3 obiektów z `title` do 80 znaków i `url` do 512 znaków. Użyj HTTPS bez danych logowania. Jeśli podasz port, musi się mieścić w zakresie 1–65535. Silnik zapisuje adresy w indeksie i wyświetla tytuły na planszy. |

Każde pole wymienione w kontrakcie jest wymagane. Wczytywanie odrzuca
nieznane i powtórzone pola oraz pliki większe niż 256 KiB. Użyj UTF-8.
Tekst może zawierać podziały wiersza `\n`. Renderer zawija tekst na granicach
słów i zmniejsza font w obrębie przedziału przewidzianego dla danego pola.
Jeśli tekst nadal się nie mieści, błąd wskazuje pole. Dotyczy to również
pojedynczego słowa szerszego niż pole. Limity znaków ograniczają dane
wejściowe, a zmierzony rozmiar rozstrzyga o dopasowaniu do planszy.

### Technical Diagram

`nodes` zawiera 2–4 obiekty `{"id", "title", "description"}` od lewej do
prawej. Identyfikatory są porównywane z uwzględnieniem wielkości liter i mają
ten sam format co identyfikator planszy. Tytuł ma do 80 znaków, a opis do 320.
`connections` zawiera po jednym połączeniu na każdą parę sąsiednich węzłów.
Pola `from` i `to` wskazują identyfikatory, `label` ma do 64 znaków,
a `direction` przyjmuje `forward` (strzałka od `from` do `to`) lub
`bidirectional` (strzałki w obu kierunkach).

```json
{
  "schema_version": 1,
  "resolution": {"width": 1920, "height": 1080},
  "branding": {"theme": "educational-dark"},
  "boards": [{
    "id": "nas-flow",
    "title": "Dostęp do plików w NAS",
    "template": "technical_diagram",
    "text": {
      "subtitle": "Dostęp do udziału przez sieć lokalną",
      "takeaway": "System plików obsługuje serwer NAS."
    },
    "nodes": [
      {"id": "host", "title": "Klient", "description": "Otwiera plik w udziale."},
      {"id": "storage", "title": "NAS", "description": "Udostępnia pliki."}
    ],
    "connections": [
      {"from": "host", "to": "storage", "label": "SMB", "direction": "bidirectional"}
    ],
    "sources": [
      {"title": "IBM Think · SAN vs. NAS", "url": "https://www.ibm.com/think/topics/san-vs-nas"}
    ]
  }]
}
```

### Technology Comparison

`subjects` zawiera dokładnie dwa obiekty z `title` (do 80 znaków) i
`description` (do 320 znaków). `rows` zawiera od 1 do 5 różnic. W każdej
różnicy `label` ma do 60 znaków, a `left` i `right` mają po 320 znaków
i odpowiadają obiektom w kolejności `subjects`.

```json
{
  "id": "nas-vs-san",
  "title": "NAS i SAN",
  "template": "technology_comparison",
  "text": {
    "subtitle": "Jak aplikacja uzyskuje dostęp do danych?",
    "takeaway": "NAS udostępnia pliki, a SAN udostępnia bloki."
  },
  "subjects": [
    {"title": "NAS", "description": "Network-attached storage"},
    {"title": "SAN", "description": "Storage area network"}
  ],
  "rows": [
    {"label": "Poziom dostępu", "left": "Pliki i katalogi", "right": "Bloki w jednostce logicznej"}
  ],
  "sources": [
    {"title": "IBM Think · SAN vs. NAS", "url": "https://www.ibm.com/think/topics/san-vs-nas"}
  ]
}
```

## Integracja z montażem

Pełny manifest demonstracyjny generuje `nas-architecture.png`,
`san-architecture.png` i `nas-vs-san.png`.
[Manifest NAS i SAN](../templates/infographics/nas-san.json)

Otwórz `video-images.json` i skopiuj obiekt `image` z odpowiedniego wpisu
`images[]` do sceny w manifeście montażu. Indeks zawiera także `id`,
`title` i `sources` każdej planszy. Dołącz obiekt `audio` wskazujący
lokalny WAV PCM i wypełnij pozostałe pola sceny. Przykład manifestu wideo
jest w dokumentacji silnika. [Media Production Engine](MEDIA_PRODUCTION_ENGINE.md)

## Decyzje i ograniczenia

- `src/graphics/manifest.py` waliduje JSON, `theme.py` określa motyw,
  `render.py` rysuje szablony, a `engine.py` zapisuje plansze i indeks.
- `templates/infographics/nas-san.json` przechowuje treść i źródła prezentacji.
  NAS pokazuje SMB/NFS w LAN, a przykład SAN używa Fibre Channel i LUN. W
  porównaniu ujęto również SAN przez iSCSI. [IBM Think · SAN vs. NAS](https://www.ibm.com/think/topics/san-vs-nas)
- `tests/test_graphic_engine.py` sprawdza PNG, kontrakt, tekst, ścieżki,
  kolizje i montaż. `README.md` oraz `docs/ARCHITECTURE.md` opisują
  uruchomienie i granicę między silnikami.
- Wersja 1 ma jeden motyw, poziomy układ diagramu i statyczny eksport.
  Rasteryzacja wymaga fontu Segoe UI w `%WINDIR%\Fonts`, DejaVu Sans
  w `/usr/share/fonts/truetype/dejavu` lub Arial w
  `/System/Library/Fonts/Supplemental`. Dobór fontu może zmienić
  łamanie wierszy między systemami. Jeśli pasujący font jest niedostępny,
  silnik kończy przebieg komunikatem o błędzie.

## Historyczny wynik audytu Graphic Production Engine

Na Windows przeszło 26 z 26 testów na każdym z interpreterów Python 3.13.14
i 3.14.0, z Pillow 13.0.0 oraz FFmpeg i FFprobe 9.1. Wyniki obejmują wszystkie
23 wcześniejsze testy i trzy testy regresji. Test integracyjny złożył film MP4
z trzema wygenerowanymi planszami i syntetycznym WAV.
[Aktualne wyniki zestawu projektowego](AUDIO_PRONUNCIATION_AUDIT.md#aktualne-wyniki-po-zapisaniu-regresji-pr-4)

Audyt uzupełnił `requirements.txt` i instrukcję tworzenia środowiska
wirtualnego w `README.md` oraz w tym dokumencie. Walidator odrzuca błędne
porty w adresach źródeł. Renderer zgłasza brak obsługiwanego fontu, a błąd
kodera wskazuje nazwę planszy. Ponownie wygenerowane PNG są identyczne
bajtowo z planszami poddanymi wcześniejszej inspekcji wizualnej.

`git diff --check` i kontrola formatowania nowych plików zakończyły się
pomyślnie. W plikach śledzonych i możliwych do dodania Git nie wykryto
artefaktów produkcyjnych ani dopasowań do sprawdzonych wzorców sekretów.

Każdy wygenerowany przebieg demonstracyjny trafia do
`workspace/input/graphics/<run_id>/`.
