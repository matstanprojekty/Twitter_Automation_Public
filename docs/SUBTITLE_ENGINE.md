# Subtitle Engine MVP

Silnik przygotowuje lokalne napisy edukacyjne z tekstu scen i rzeczywistych
długości WAV. Działa na standardowej bibliotece Pythona. Oba tryby kończą się
rekordem `pending_manual_review`. Operator ocenia tekst, synchronizację,
czytelność, zgodność z docelowym montażem i prawa do materiału.

## Uruchamianie

```powershell
python -m src.subtitles.demo --workspace workspace/subtitle-demo-026
python -m src.subtitles.engine --workspace workspace produce subtitles.json
python -m src.subtitles.engine --workspace workspace validate <run_id>
python -m unittest discover -s tests -p test_subtitle_engine.py -v
```

`produce` zwraca ścieżkę indeksu pakietu. `validate` ponownie sprawdza jego
źródła i artefakty oraz wypisuje status przeglądu. Obie komendy sygnalizują
błąd kodem wyjścia 1. Manifest wejściowy i wpisane w nim ścieżki do plików
audio, indeksu audio i manifestu montażu są względne wobec `workspace/input/`.

## Subtitle Manifest v1

Obiekt JSON w UTF-8 bez BOM. Wszystkie pola są wymagane. Warianty demonstracyjne
z obydwoma trybami są w [templates/subtitles](../templates/subtitles).

| Pole | Kontrakt |
| --- | --- |
| `schema_version` | Liczba całkowita `1`. |
| `project_id`, `title`, `language` | Identyfikator zgodny z regułą `[A-Za-z0-9][A-Za-z0-9_-]{0,63}`, tytuł do 200 znaków oraz `pl-PL`, `en-US` lub `en-GB`. |
| `purpose` | `demonstration`, `draft` lub `production`. Ostatnia wartość opisuje przeznaczenie źródła i wymaga produkcyjnego Script Package v1. |
| `provenance` | `kind` to `operator`, `test_fixture` lub `script_package`. `script_run_id` wskazuje przebieg Script tylko dla `script_package`. W pozostałych przypadkach ma wartość `null`. `test_fixture` wymaga `purpose: demonstration`. |
| `timing_mode` | `estimated` lub `manual`. |
| `readability` | Pięć całkowitych parametrów czytelności opisanych poniżej. |
| `audio_index`, `video_manifest` | Ścieżki do lokalnego indeksu Audio Production Engine v1 oraz manifestu Media Production Engine v1, każda osobno opcjonalna przez `null`. |
| `scenes` | Od 1 do 64 scen w kolejności montażu. Każda zawiera unikatowy `id`, `narration` do 4000 znaków i `audio` z polami `path`, `sha256` oraz `provenance` zawierającym `source` i `rights`. W trybie ręcznym scena dodatkowo wymaga `cues`. |
| `scenes[].cues[]` | `start_ms`, `end_ms` i `text`. Czasy całkowite w milisekundach od początku WAV sceny, z końcem włącznie z granicą nagrania. Po połączeniu tekst bloków musi odpowiadać narracji. |

Wpisz do `sha256` 64 małe znaki szesnastkowe z wyniku obliczonego dla pełnego
pliku WAV. W PowerShell można użyć `(Get-FileHash -Algorithm SHA256 <WAV>).Hash.ToLowerInvariant()`.

Indeks `video-audio.json` powiązuje WAV z uporządkowanymi scenami. Silnik
porównuje liczbę i ID scen, kolejność i ścieżki. Porównuje też pochodzenie
i sumy ścieżek, jeśli indeks je zawiera, oraz ID projektu i język z sekcji
`project`, jeśli występuje. Historyczny tag `pl` oznacza tu `pl-PL`.
Same WAV są zawsze przypięte sumą z manifestu napisów i sprawdzane technicznie.

Odwołanie do Script Package v1 lub demonstracyjnego v2 korzysta z walidatora scenariusza
i Research Package. Sprawdza ID projektu z pochodzenia researchu, tytuł, język,
przeznaczenie i uporządkowane teksty scen. `draft` może odwołać się do
produkcyjnego scenariusza. Pakiet demonstracyjny wymaga przeznaczenia
demonstracyjnego w manifeście napisów. Blokada `blocked_pending_script_review`
jest przenoszona do pakietu napisów. MVP udostępnia lokalne szkice do przeglądu
i nie posiada polecenia zatwierdzenia ani przekazania do produkcji.

## Synchronizacja i czytelność

Scena o `N` próbkach na kanał przy częstotliwości `R` trwa dokładnie
`N/R` sekund. Media Production Engine przy 30 FPS przydziela jej
`ceil(30 × N/R)` klatek. Miejsce sceny na osi to suma liczby klatek
wszystkich wcześniejszych scen podzielona przez 30. Dopełnienie po dźwięku
pozostaje bez napisów. Raport zapisuje próbki, częstotliwość, klatkę
początkową, liczbę klatek i dopuszczalne granice bloków w milisekundach.

Początek bloku jest zaokrąglany w górę, a koniec w dół na wyjściu
milisekundowym, aby żaden blok nie przekraczał granic nagrania. Ułamkowe
granice mogą tworzyć jedną milisekundę odstępu między stykającymi się
blokami ręcznymi. Silnik odrzuca blok, który utraci dodatni czas po
zaokrągleniu.

- **Estimated Timing** dzieli narrację na słowach i preferuje koniec
  zdania przy podziale. Uwzględnia m.in. `np.`, `e.g.`, `i.e.` i inicjały.
  Proporcjonalnie rozdziela dostępny czas według liczby znaków, po
  przydzieleniu bloku czasu minimalnego w granicach możliwości. Jeśli
  przydzielone okno przekracza zalecane maksimum, blok kończy się
  wcześniej i zostawia odstęp. Wynik to przybliżony czas wyświetlania
  bloków. Silnik nie dopasowuje słów do nagrania.
- **Manual Timing** zachowuje podział i znaczniki dostarczone przez
  operatora, przelicza je na oś filmu i zawija tekst na granicach słów.
  Luki w adnotacjach są dozwolone. Bloki muszą mieć dodatni czas, występować
  w kolejności i mieścić się w audio bez nakładania. Walidacja sprawdza
  strukturę danych, a zgodność z nagraniem pozostaje do odsłuchu.

| Zalecenie | Ustawienie | Przykład |
| --- | --- | ---: |
| Znaki w wierszu | `max_line_chars` (10–120) | 42 |
| Wiersze w bloku | `max_lines` (1–4) | 2 |
| Minimalny czas | `min_duration_ms` (1–30 000) | 1000 |
| Maksymalny czas | `max_duration_ms` (1–30 000) | 7000 |
| Znaki na sekundę | `max_chars_per_second` (1–100) | 20 |

Licznik uwzględnia znaki Unicode i pojedynczą spację między słowami.
Długość wizualna zależy od fontu i odtwarzacza. Narracja zachowuje słowa,
interpunkcję i zapis diakrytyczny, a odstępy wejściowe są normalizowane
przy podziale. Długie pojedyncze słowo pozostaje w całości. Przekroczone
zalecenia zapisują ostrzeżenia na poziomie bloków. Błąd zatrzymuje przebieg
przy zbyt krótkim WAV na dodatni czas wszystkich bloków lub po podaniu
nieprawidłowych czasów albo tekstu ręcznego.

`matched_video_manifest` oznacza, że istniejący `load_manifest` silnika
Media zaakceptował manifest montażu i wskazane zasoby, a Subtitle Engine
potwierdził zgodność projektu, języka, kolejności i identyfikatorów scen,
ścieżek i pochodzenia WAV oraz liczby klatek każdej sceny z własnymi
obliczeniami z WAV sprawdzonych sumą SHA-256. Walidator Media sprawdza
między innymi niepusty tytuł, wersję, parametry wideo, ścieżki zasobów,
sygnaturę PNG i nagłówki WAV.

Subtitle Engine dodatkowo ogranicza rozmiar i strukturę JSON oraz
sprawdza ścieżki i typy plików. Porównuje SHA-256 manifestu sprzed i po
odczycie przez Media. Odrzucenie manifestu, zmiana sumy lub niezgodność
osi zatrzymują tworzenie pakietu. Status dotyczy walidacji wejścia
i wyliczonej osi, a pomyślny render trzeba zweryfikować osobno. Sumy
pakietu obejmują WAV oraz wskazane pliki JSON. Plansze PNG nie mają
własnych sum w tym kontrakcie. Podmiana poprawnego PNG pod tą samą
ścieżką może więc pozostawić pakiet ważny. Pełna kontrola integralności
grafik i pozostałych artefaktów produkcyjnych należy do planowanej
integracji Quality Assurance Engine. Bez manifestu wynik ma
`calculated_from_audio` oraz `target_video_timeline_unconfirmed`.

## Subtitle Package v1

| Plik w `workspace/output/subtitles/<run_id>/` | Zawartość |
| --- | --- |
| `subtitle-package.json` | Wersja, projekt, język, pochodzenie i statusy. Referencje i SHA-256 manifestu, WAV oraz dostępnych indeksów i manifestu wideo. Mapa SHA-256 wszystkich plików poniżej. |
| `subtitles.srt` | Numerowane bloki, czas `HH:MM:SS,mmm`, tekst i puste linie między blokami. |
| `subtitles.vtt` | Nagłówek `WEBVTT`, identyfikatory bloków, czas `HH:MM:SS.mmm` i tekst bez ustawień pozycji. |
| `subtitle-index.json` | Uporządkowane bloki z ID sceny, granicami na osi, wierszami i szacowanym tempem czytania `estimated_cps_x100` w setnych znaków/s, zaokrąglonym w górę. |
| `technical-report.json` | Oś klatkowa, tryb, limity, ostrzeżenia i ograniczenia, w tym `speech_match_status: unverified`. |
| `review.json` | Rekord z kolejką kontroli i statusem `pending_manual_review`. |

Pliki są zapisane w UTF-8 bez BOM, z LF. Tekst jest danymi. Po
normalizacji białych znaków generator ucieka `&`, `<` i `>` jako encje,
więc narracja nie może wprowadzić znaczników, dodatkowej linii czasowej
ani pustej linii kończącej blok. Indeks przechowuje tekst jawnie jako dane
JSON. W SRT sposób wyświetlania encji zależy od odtwarzacza. Przy tekście
z tymi znakami warto sprawdzić podgląd w docelowym odtwarzaczu. SRT używa
encji także dla nawiasów klamrowych i ukośnika odwrotnego, ponieważ część
odtwarzaczy interpretuje je jako sterowanie z formatu ASS.

Każdy przebieg używa prywatnego katalogu tymczasowego w katalogu docelowym.
Silnik ponownie odczytuje źródła i porównuje zapisane bajty wszystkich
plików z odtworzonym pakietem i planem sprzed zapisu. Czasy są obliczane
z tych samych bajtów WAV, z których powstał wynik kontroli SHA-256.
Po walidacji Media oraz bezpośrednio przed atomową zmianą nazwy katalogu
silnik powtarza kontrolę sum wejść i walidację zależności Script, w tym
aktualnej akceptacji propozycji oraz decyzji Research. Wykryta zmiana
przerywa przebieg bez automatycznego ponowienia. Późniejsze `validate`
również sprawdza aktualność źródeł. Błąd pozostawia wcześniejsze przebiegi
dostępne. Pakiet zakłada zaufany lokalny workspace. Między końcowym
odczytem źródła a zmianą nazwy pozostaje okno, w którym równoległy zapis
może zmienić plik.

Manifest ma limit 512 KiB, pozostałe indeksy wejściowe do 1 MiB,
WAV do 64 MiB na plik i 512 MiB łącznie, do jednej godziny na scenę.
Limit przebiegu wynosi 8192 bloki i 8 MiB na artefakt wyjściowy.
Dozwolone są lokalne PCM WAV mono lub stereo, w klasycznym formacie
PCM i w poprawnym WAVE_FORMAT_EXTENSIBLE z podtypem PCM. Dla rozszerzenia
silnik sprawdza spójność `cbSize` (co najmniej 22 bajty), podtyp oraz
liczbę ważnych bitów od 1 do rozmiaru kontenera. Odczyt odrzuca m.in.
przekierowania ścieżek, wielokrotne dowiązania plików, zduplikowane klucze
JSON, niedozwolone znaki sterujące i niespójny rozmiar danych WAV.

## Demonstracja NAS vs. SAN

`nas-san-pl.json` uruchamia Estimated Timing dla `pl-PL`, a
`nas-san-en.json` Manual Timing dla `en-US`. Oba szablony są oznaczone
jako dane testowe i zachowują kolejność `intro`, `nas`, `san`,
`differences`, `use-cases`, `summary` z demonstracji scenariusza.
Skrypt tworzy ścieżki ciszy PCM i odpowiadający im indeks audio,
po czym wypisuje ścieżki gotowych pakietów z oboma formatami i raportem.

Każda ścieżka ma 96 321 próbek przy 16 000 Hz, czyli 6,0200625 s.
Każda scena otrzymuje 181 klatek. Klatki początkowe to
`0, 181, 362, 543, 724, 905`, co daje granice startu w pełnych
milisekundach `0, 6034, 12067, 18100, 24134, 30167`. Film według tej osi
miałby 1086 klatek, czyli 36,2 s. Ręczne bloki EN mają dodatkowo początek
200 ms i koniec 5800 ms względem sceny przed zaokrągleniem.

Pierwszy blok SRT w wariancie PL.

```srt
1
00:00:00,000 --> 00:00:06,020
Porównajmy dwa sposoby udostępniania
pamięci masowej.
```

Pierwszy blok WebVTT w wariancie EN.

```vtt
WEBVTT

1
00:00:00.200 --> 00:00:05.800
Compare two ways to provide access to
storage.
```

## Dalszy rozwój

Planowany forced alignment wymagałby jawnego wyboru lokalnego narzędzia,
walidacji na nagraniach referencyjnych PL i EN i udokumentowania pewności
dopasowania. Rozpoznawanie mowy, zatwierdzenie napisów, integracja z
nagranym filmem i przekazanie do publikacji pozostają przyszłymi etapami.

## Zakres zmian i kontrola

- `src/subtitles/` zawiera walidację manifestu i źródeł, segmentację i oś,
  formatowanie, walidację pakietu, CLI i demonstrację.
- `templates/subtitles/` zawiera dwa manifesty testowe. Program tworzy
  wygenerowane wyniki w ignorowanym `workspace/`.
- `tests/test_subtitle_engine.py` sprawdza obydwa tryby, zgodność z audio,
  osią Media i pakietem Script, ostrzeżenia, bezpieczeństwo i awarie zapisu.
- Oba README oraz `ARCHITECTURE.md`, `ROADMAP.md` i `SECURITY.md`
  opisują dostępny etap i ograniczenia integracji.

Kontrola na Pythonie 3.14.0 zakończyła się wynikiem 14/14 dla testów
napisów. Pełny zestaw zgłosił 171 testów, 170 zaliczonych i jeden
pominięty test dowiązania symbolicznego przez uprawnienia Windows.
Sprawdzono składnię modułu i testów w trybie gramatyki 3.13. Wykonanie
testów na interpreterze 3.13 pozostaje niezweryfikowane.

Walidator zwrócił `pending_manual_review` dla obu demonstracji.
FFprobe odczytał po sześć bloków z każdego SRT i WebVTT. Raporty pokazują
po 1086 klatek i zero ostrzeżeń czytelności dla użytych danych testowych.

### Audyt 026A

Ponownie sprawdzono 15 plików, oba pakiety demonstracyjne i czasy
wszystkich bloków odczytanych przez FFprobe. Wyniki testów na Pythonie
3.14.0 powtórzyły się. Kontrola LF, składnia 3.13, kontrola danych
prywatnych i `git diff --check` z ustawieniami LF przeszły. Gitleaks
był niedostępny w środowisku.

Commit wstrzymano, ponieważ manifest montażu z `title: null` przechodził
kontrolę Subtitle Engine ze statusem `matched_video_manifest`, choć
Media Production Engine go odrzucał.

### Poprawka 026A-A

`src/subtitles/sources.py` korzysta z istniejącego walidatora Media i
porównuje wynik z danymi Subtitle. `src/subtitles/package.py` przekazuje
do porównania liczbę klatek z wcześniej sprawdzonych WAV.
`tests/test_subtitle_engine.py` obejmuje odrzucanie niepoprawnych
manifestów, rozbieżności zasobów i osi, zmianę manifestu podczas
walidacji i po zapisie oraz brak udostępnienia błędnego pakietu.

Na Pythonie 3.14.0 przeszło 19/19 testów Subtitle Engine. Pełny zestaw
zgłosił 176 testów, 175 zaliczonych i jeden pominięty z powodu uprawnień
Windows do tworzenia dowiązań symbolicznych. Oba pakiety demonstracyjne
przeszły ponowną walidację, a czasy wszystkich bloków odczytane przez
FFprobe są zgodne z indeksami. Kontrola LF, składni 3.13, danych
prywatnych i `git diff --check` przeszła.

### Końcowy audyt 026A-B

Ponowna kontrola potwierdziła odrzucanie niepoprawnego manifestu Media
przed udostępnieniem pakietu. Na Pythonie 3.14.0 zaliczono wszystkie
19 testów napisów oraz wszystkie 176 testów pełnego zestawu. Obie
demonstracje przeszły walidację, kontrolę SHA-256 i odczyt sześciu
bloków w obu formatach przez FFprobe. Kontrola LF, zakresu zmian,
danych prywatnych i `git diff --check` przeszła. Gitleaks był
niedostępny, a wyniki demonstracji pozostały w ignorowanym `workspace/`.

### Kontrola integralności 026C

- **A — RESOLVED.** Przed poprawką zmiana jednej próbki podczas drugiej
  walidacji Media pozostawiała stary SHA-256 w udostępnionym pakiecie.
  Natychmiastowe `validate` odrzucało ten wynik. Dodatkowe kontrole
  zatrzymują przebieg po zmianie WAV podczas walidacji lub po kontroli
  zapisanych artefaktów. Wcześniejszy pakiet i jego źródła zachowują
  poprawność w teście z osobnymi plikami wejściowymi.
- **B — RESOLVED.** Przed poprawką rozszerzenie z `cbSize = 0` i 17
  ważnymi bitami w kontenerze 16-bitowym przechodziło `produce` i
  `validate`. Walidacja nagłówka odrzuca ten przypadek. Poprawne
  warianty mono i stereo zachowują zgodność osi z Media.
- **C — RESOLVED.** Podmiana poprawnego PNG pod tą samą ścieżką
  pozostawia ważny pakiet. Dokumentacja opisuje zakres statusu i sum,
  a roadmapa przypisuje pełną kontrolę grafiki do Quality Assurance
  Engine. Regresja utrwala obecny zakres kontraktu.

Zmieniono `src/subtitles/engine.py`, `src/subtitles/package.py`,
`src/subtitles/sources.py`, `tests/test_subtitle_engine.py`, ten dokument
oraz `ROADMAP.md`. Na Pythonie 3.14.0 zaliczono 24 testy modułu
(19 wcześniejszych i 5 nowych) oraz wszystkie 181 testów pełnej regresji.
Pakiety PL i EN przeszły walidację, kontrolę SHA-256 i porównanie czasów
wszystkich 24 bloków SRT i WebVTT odczytanych przez FFprobe. Sprawdzono
LF, składnię w gramatyce 3.13, `git diff --check` oraz dane prywatne
i zakres plików. Gitleaks był niedostępny. Wyniki demonstracji
pozostały w ignorowanym `workspace/`.
