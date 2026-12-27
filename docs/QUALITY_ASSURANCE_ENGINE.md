# Quality Assurance Engine MVP

## PL — uruchomienie

Zapisz Quality Assurance Manifest v1 w `workspace/input/`. Podaj identyfikatory
przebiegów i ścieżkę do manifestu montażowego wytworzonych wcześniej przez
odpowiednie silniki. QA pracuje lokalnie i odczytuje jawne referencje oraz ich
zależności kontraktowe. Używa istniejących walidatorów Research, Script,
Subtitle i Media oraz istniejącej kontroli Audio z Pillow, FFprobe i FFmpeg.
Moduł nie wymaga nowych zależności.

```powershell
python -m src.qa.engine --workspace workspace --manifest qa.json
python -m src.qa.engine --workspace workspace --validate RUN_ID
python -m src.qa.demo --workspace workspace/processing/qa-demo both
python -m unittest discover -s tests -p test_quality_assurance_engine.py -v
```

Szablony [PL](../templates/qa/nas-san-pl.json) i [EN](../templates/qa/nas-san-en.json)
pokazują zakres demonstracyjny. Wstaw faktyczne identyfikatory i ścieżki przed
użyciem szablonu poza demonstracją. Pokaz tworzy własne dane w podanym
workspace. Dla każdej wersji korzysta z jednej sceny NAS vs. SAN, istniejącego
szablonu planszy i napisów, syntetycznego WAV z szumem oraz krótkiego MP4
z Media Production Engine. Daje kolejno `PASS`, `WARNING` bez wcześniejszego
SHA-256 PNG, `FAIL` bez wymaganego pakietu napisów i `FAIL` po podmianie
planszy na poprawny PNG o tych samych wymiarach. Ponowna walidacja pierwszego
wyniku wykrywa nieaktualność. Wszystkie przebiegi zachowują ręczny przegląd.
Pełny zakres sprawdza osobny test integracyjny.

## EN — usage

Save a Quality Assurance Manifest v1 under `workspace/input/`. Provide
the run identifiers and assembly manifest produced by the relevant engines.
QA follows explicit references and their contract dependencies locally.
It reuses the Research, Script, Subtitle and Media validators and the Audio
acceptance checks, with Pillow, FFprobe and FFmpeg. It adds no dependencies.
Use the commands above. The PL and EN templates illustrate a demonstration
scope. Replace their run identifiers and paths before using them independently.

The bilingual demo uses one NAS vs. SAN scene, existing graphics and subtitle
templates, a WAV of synthetic noise, and a short MP4 from Media Production
Engine. Each language demonstrates `PASS`, `WARNING` without a prior PNG
digest, `FAIL` without required subtitles, and `FAIL` after replacement with
a valid PNG of the same dimensions. Revalidation flags the original package as
stale. Every run remains pending manual review. A separate integration test
covers full scope.

## Quality Assurance Manifest v1

| Pole / Field | PL | EN |
| --- | --- | --- |
| `schema_version` | Liczba całkowita `1`. | Integer `1`. |
| `project_id`, `language`, `purpose` | Identyfikator projektu, `pl-PL`, `en-US` lub `en-GB`, przeznaczenie `demonstration` albo `production`. | Project identifier, `pl-PL`, `en-US` or `en-GB`, and `demonstration` or `production` purpose. |
| `scope`, `scenes` | `partial` albo `full` i uporządkowana lista 1–64 identyfikatorów scen. | `partial` or `full` and an ordered list of 1–64 scene IDs. |
| `required_components` | Niepusta lista wymaganych komponentów. `full` wymaga wszystkich siedmiu. | Nonempty list of required components. `full` requires all seven. |
| `references` | Obiekt mapujący komponenty na referencje wskazane poniżej. Brak wymaganego wpisu daje `FAIL` w raporcie. | Object mapping components to references below. Missing required references produce a report with `FAIL`. |
| `criteria` | Obiekt, może być pusty. Opcjonalne `png_dimensions` z `width` i `height` oraz `png_sha256` mapujące ścieżki PNG względem `input/` na istniejące sumy w zapisie małymi literami. | Object, possibly empty. Optional `png_dimensions` with `width` and `height`, and `png_sha256` mapping PNG paths relative to `input/` to existing lowercase digests. |

| Komponent / Component | Referencja / Reference | QA |
| --- | --- | --- |
| `research` | Research Run ID | Research Package v2, indeks, raport, pakiet, migawki źródeł i bieżące decyzje / index, technical report, package, source snapshots and current decisions |
| `script` | Script Run ID | Script Package v1 oraz twierdzenia, źródła i decyzje bieżącego Research / Script Package v1 with current Research claims, sources and decisions |
| `graphics` | Graphic Run ID | `video-images.json`, identyfikatory i kolejność, dekodowanie i wymiary PNG, sumy porównawcze / IDs, order, PNG decode and dimensions, reference hashes |
| `audio` | Audio Run ID | `video-audio.json`, raport, przegląd, zgodność kopii WAV, rzeczywiste parametry, głośność i czas / report, review, WAV copy comparison, current format, loudness and duration |
| `video_manifest` | JSON względem `input/` / JSON relative to `input/` | Manifest Media v1, ścieżki PNG i WAV, liczba klatek scen / Media v1 manifest, PNG and WAV paths, scene frame counts |
| `subtitles` | Subtitle Run ID | Subtitle Package v1, SRT, WebVTT, granice i kolejność bloków, sumy WAV i czytelność / Subtitle Package v1, SRT, WebVTT, cue bounds and order, WAV digests and readability |
| `film` | Media Run ID | Bieżący MP4 z raportem i przeglądem, FFprobe i pełne dekodowanie dwóch strumieni / current MP4 with report and review, FFprobe and full decoding of both streams |

QA porównuje dostępne identyfikatory projektu, język, przeznaczenie i kolejność
scen. Wiąże wybrany Research ze scenariuszem, wejściowy tekst do Audio z tekstem
scenariusza oraz referencje scenariusza, audio i montażu z Subtitle Package.
Porównuje ścieżki i pochodzenie artefaktów w indeksach z manifestem montażowym.
Porównuje też klatki montażu i napisów z długością pliku wynikowego. Brakujące
powiązania wymagane w pełnym zakresie mają status `NOT_CHECKED`. Gdy
kryterium jest nieosiągalne w częściowym zakresie, raport wskazuje ograniczenie.

QA compares available project IDs, language, purpose, and scene order. It ties
the selected Research run to the script, Audio input text to the script, and
Subtitle Package provenance to the selected script, audio, and assembly. It
compares paths and provenance in source indexes with the assembly manifest
and checks assembly and subtitle frame counts against the result. Unavailable
links required by full scope are `NOT_CHECKED`. Scope limitations are reported.

### Tolerancje / Tolerances

- **PL.** Montaż używa 1920 × 1080 przy 30 FPS. Liczba klatek sceny to sufit
  z liczby próbek pomnożonej przez FPS i podzielonej przez częstotliwość
  próbkowania. Obowiązuje dokładna zgodność liczby klatek i tolerancja
  jednej klatki dla czasów kontenera i strumieni MP4. Subtitle Engine
  ogranicza bloki do granic scen z zaokrągleniem do milisekund.
- **EN.** Assembly uses 1920 × 1080 at 30 FPS. Scene frame counts round
  samples × FPS / sample rate up. Frame counts must match exactly.
  MP4 container and stream durations allow one frame. Subtitle Engine
  bounds cues within each scene using millisecond rounding.
- **PL.** Audio stosuje kontrakt Audio Engine (PCM signed 16-bit, 48 kHz mono,
  minimum 0,4 s, −23 LUFS ±1, szczyt do −1 dBTP). Porównanie pomiaru z zapisanym
  raportem dopuszcza jedną próbkę czasu oraz 0,1 jednostki dla LUFS i dBTP,
  odpowiadające porównaniu raportowanych wartości dziesiętnych.
- **EN.** Audio uses the Audio Engine contract (signed 16-bit PCM, 48 kHz mono,
  minimum 0.4 s, −23 LUFS ±1, peak at most −1 dBTP). Comparing fresh measurements
  with the report allows one audio sample for time and 0.1 units for LUFS
  and dBTP when comparing the reported decimal values.

### SHA-256 plansz / PNG SHA-256

**PL.** Podaj wartość zapisaną i zweryfikowaną wcześniej przez zaufane źródło.
QA raportuje `reference_matched` lub `mismatch` przy porównaniu. Bez takiej
referencji zapisuje bieżącą sumę jako `observed_only` i stan referencji
`not_supplied`. W trybie częściowym daje to ostrzeżenie, a w pełnym obowiązkowa
kontrola integralności pozostaje `NOT_CHECKED`. SHA-256 obliczone podczas QA
przydaje się do wykrycia kolejnych zmian i nie potwierdza historii pliku.
QA opiera się na pochodzeniu referencji ustalonym przez operatora. Nie zapisuje
sum do wcześniejszych pakietów.

**EN.** Supply a digest previously recorded and verified by a trusted source.
QA records `reference_matched` or `mismatch` after comparison. Without a trusted
reference, it records the current digest as `observed_only` and the reference
as `not_supplied`. This is a warning in partial scope. In full scope the required
integrity check remains `NOT_CHECKED`. A digest first measured during QA
supports detecting later changes. It cannot establish the file's history.
The operator establishes the provenance of the reference. QA does not rewrite
upstream packages.

## Quality Assurance Package v1

| Plik / File | Zawartość / Content |
| --- | --- |
| `qa-index.json` | Wynik, kompletność, bezpośrednie i pośrednie referencje, SHA-256 zależności i wyników, stan referencji PNG / result, completeness, direct and indirect references, dependency and output digests, PNG reference state |
| `technical-report.json` | Projekt, zakres, wymagane komponenty i liczba ustaleń według statusu / project, scope, required components and finding counts per status |
| `findings.json` | Stabilny kod, komponent, status, istotność, obowiązkowość, bezpieczny opis i czynność operatora / stable code, component, status, severity, requirement, safe description and operator action |
| `review.json` | `pending_manual_review`, blokada przekazania, status Script jeśli dostępny i lista zadań do przeglądu / pending review, blocked handoff, Script status when available and a manual checklist |

| Wynik / Result | PL | EN |
| --- | --- | --- |
| `FAIL` | Co najmniej jedna niezgodność, także w dobrowolnie zgłoszonym komponencie. | At least one failure, including in an optionally submitted component. |
| `NOT_CHECKED` | Bez `FAIL`, gdy nie wykonano obowiązkowej kontroli lub żadna obowiązkowa kontrola nie ma `PASS`. | No failure, but a mandatory check could not run or no mandatory check passed. |
| `WARNING` | Bez `FAIL` i obowiązkowych niewykonanych kontroli, z co najmniej jednym ostrzeżeniem i co najmniej jednym obowiązkowym `PASS`. | No failure or skipped mandatory check, with at least one warning and a mandatory pass. |
| `PASS` | Spełnione wymagane kontrole, z co najmniej jednym obowiązkowym `PASS`, bez błędów i ostrzeżeń. | Required checks passed, with at least one mandatory pass and no failures or warnings. |

**PL.** Raport powstaje również po błędzie jakościowym. CLI zwraca `0` dla
`PASS` i `WARNING`, `2` dla `FAIL`, `3` dla `NOT_CHECKED` i `1` przy
błędzie wykonania, zapisu, walidacji pakietu lub nieaktualnym wyniku. Integracja
powinna odczytywać także status w indeksie. Brak wymaganej referencji daje
`FAIL`, a niewykonane dalsze kontrole obniżają kompletność. `full_scope_checked`
wymaga zakresu `full`, wykonania wymaganych kontroli i wyniku bez blokady
technicznej. Przekazanie pozostaje zablokowane we wszystkich stanach QA.
Pakiet pojawia się atomowo w `output/qa/<run-id>/` po sprawdzeniu zapisu
i ponownym pomiarze zależności. `--validate` ponawia obliczenia oraz
walidatory na aktualnych danych i porównuje dokumenty bajtowo. Nieaktualny
pakiet pozostaje dostępny do diagnostyki.

**EN.** A negative QA result still produces a package. CLI exits are `0` for
`PASS` or `WARNING`, `2` for `FAIL`, `3` for `NOT_CHECKED`, and `1`
for execution, write, or package validation errors and stale results.
Integrations should also read the status in the index. Missing required
references cause `FAIL` and mark dependent checks incomplete.
`full_scope_checked` requires full scope, completed mandatory checks,
and a nonblocking technical result. Every QA state blocks production handoff.
The package appears atomically under `output/qa/<run-id>/` after staged bytes
and dependency digests are rechecked. `--validate` reruns checks on current
inputs and compares package bytes. Stale packages remain available for diagnosis.

## Granice i model zaufania / Boundaries and trust model

- **PL.** Ręczna ocena obejmuje fakty, narrację, wymowę, tłumaczenie, prawa i zgodność
  z mową. QA zachowuje `pending_manual_review` i
  `blocked_pending_script_review`, nie zatwierdza twierdzeń ani materiałów.
  Dane jawnie demonstracyjne są odrzucane w zgłoszeniach produkcyjnych.
  Graphics, Audio i Media v1 nie mają ogólnego strukturalnego pola przeznaczenia.
- **EN.** Manual review covers factual accuracy, narration, pronunciation,
  translation, rights, and speech agreement. QA preserves
  `pending_manual_review` and `blocked_pending_script_review` and grants no
  research or material approval. Declared demonstration data fails production
  checks. Graphics, Audio, and Media v1 lack a general structured purpose field.
- **PL.** Research weryfikuje zachowane kopie źródeł i aktualne decyzje, bez
  badania bieżącej zawartości stron lub oryginału poza zachowanymi kopiami.
  Audio i Media v1 nie wiążą historycznej normalizacji i renderu z sumą
  wejściową. QA ponawia pomiary aktualnych danych. Dekodowanie filmu i zgodna
  oś nie potwierdzają treści jego strumieni ani osadzenia napisów.
- **EN.** Research verifies retained source snapshots and current decisions,
  with no web or original-source freshness check beyond those snapshots.
  Audio and Media v1 do not bind old normalization and rendering to source
  digests. QA measures current files. Successful film decoding and timing
  do not establish stream content or embedded subtitles.
- **PL.** Limit manifestu QA to 128 KiB, plików wynikowych 4 MiB na dokument,
  2 GiB zależności i 2048 jawnych artefaktów na przebieg. Limity plików to
  maksymalnie 8 MiB dla JSON/SRT/VTT, 1 MiB dla tekstu, 32 MiB i 40 mln
  pikseli dla PNG (wymiar do 8192), 64 MiB dla WAV i 512 MiB dla MP4.
  Walidatory źródłowe mogą stosować niższe limity. FFprobe ma limit 30 s,
  dekodowanie MP4 120 s, a pomiar FFmpeg WAV 300 s na proces.
- **EN.** Limits are 128 KiB for the QA manifest, 4 MiB per output document,
  2 GiB of dependencies, and 2,048 explicit artifacts per run. Per-file limits
  are 8 MiB for JSON/SRT/VTT, 1 MiB for text, 32 MiB and 40 million pixels
  for PNG (8,192 per axis), 64 MiB for WAV, and 512 MiB for MP4. Upstream
  validators may apply lower limits. FFprobe has a 30 s timeout, MP4 decoding
  has 120 s, and FFmpeg WAV measurements have 300 s per process.
- **PL.** Używaj zaufanego lokalnego workspace i wstrzymaj równoległy zapis
  wejść podczas audytu. Ponowne odczyty pomagają wykryć zmiany, lecz
  nie ustanawiają blokady zapisu, transakcyjnej migawki ani odporności na
  podmianę i przywrócenie pliku pomiędzy odczytami. SHA-256 nie uwierzytelnia
  odwołań przed osobą z pełnym dostępem do workspace.
- **EN.** Use a trusted local workspace and pause concurrent input writes during
  QA. Rechecks detect changes without a writer lock or transactional snapshot
  and may miss a replacement reverted between reads. SHA-256 does not
  authenticate references against a party with full workspace write access.

## Production Pipeline

**PL.** Przyszły pipeline powinien przekazywać jawne identyfikatory i SHA-256
z momentu wytworzenia PNG, WAV i MP4, wiązać render z konkretną wersją
wejść, zapisywać strukturalne przeznaczenie, walidować pakiet QA
przed przekazaniem i wymagać osobnej decyzji właściciela.

**EN.** The future pipeline should carry explicit run IDs and generation-time
PNG, WAV, and MP4 digests, tie renders to specific source versions, propagate
structured purpose, revalidate QA before handoff, and require a separate
owner decision.

## Walidacja wdrożenia / Implementation verification

**PL.** Implementacja znajduje się w `src/qa/`, szablony w `templates/qa/`,
a testy w `tests/test_quality_assurance_engine.py`. Lokalne narzędzia Audio
i Media przyjmują opcjonalne ograniczone środowisko procesów QA. Opis modułu
uzupełnia oba README, architekturę, roadmapę i dokument bezpieczeństwa.
Na Pythonie 3.14 przeszło 197 testów, w tym 16 testów QA. Pełny przebieg
wymagał uruchomienia poza sandboxem ze względu na dotychczasowe testy
dowiązań systemu Windows. Kontrolę składni 3.13 wykonano przez `ast.parse`.
Pokaz PL/EN potwierdził cztery oczekiwane wyniki, blokadę ręczną i wykrycie
nieaktualności.

**EN.** Implementation is in `src/qa/`, templates in `templates/qa/`, and
tests in `tests/test_quality_assurance_engine.py`. The local Audio and Media
tools accept an optional restricted environment for QA subprocesses. Both
READMEs, architecture, roadmap, and security docs describe the module.
Python 3.14 ran 197 passing tests, including 16 QA tests. The full suite ran
outside the sandbox to allow its existing Windows link tests. Python 3.13
syntax was checked with `ast.parse`. The PL/EN demo confirmed the four
expected results, the manual review block, and stale-result detection.

## Audyt 027A-A / Audit 027A-A

| Ustalenie / Finding | Przed poprawką / Before | Po poprawce / After |
| --- | --- | --- |
| A. Awarie FFmpeg / FFprobe | Wymuszony `PermissionError` przy pomiarze głośności dał `COMPONENT_INVALID`, `FAIL` i kod 2. / An injected launch error during loudness measurement produced `COMPONENT_INVALID`, `FAIL`, and exit 2. | **RESOLVED.** Brak programu, awaria startu, timeout lub niejednoznaczny wynik dają `COMPONENT_CHECK_UNAVAILABLE` oraz `NOT_CHECKED` z kodem 3, jeśli obowiązkowa kontrola pozostała nierozstrzygnięta i nie ma potwierdzonego błędu. / A missing executable, launch failure, timeout, or inconclusive result produces `COMPONENT_CHECK_UNAVAILABLE` and `NOT_CHECKED` with exit 3 when a mandatory check remains unresolved and no independent failure was confirmed. |
| B. Procesy demonstracyjne / Demo subprocesses | Syntetyczny znacznik odziedziczyło 6 z 6 procesów tworzenia próbek w każdej wersji językowej. Właściwe QA przekazało go do 0 z 4 procesów. / All six fixture-creation subprocesses per language inherited the synthetic marker. None of the four QA subprocesses did. | **RESOLVED.** Obie demonstracje korzystają z listy dozwolonych zmiennych QA także przy tworzeniu WAV i MP4. Test przechwycił wywołania obu narzędzi bez znaczników i bez zmian środowiska rodzica. / Both demos use the QA allowlist while creating WAV and MP4 fixtures. Instrumented tests captured calls to both tools with no markers and no parent environment changes. |
| C. Końce linii / Line endings | Kontrola białych znaków z ustawieniami Linux wskazała dodane linie CRLF w czterech plikach. / The Linux-style whitespace check flagged added CRLF lines in four files. | **RESOLVED.** Na LF zmieniono wyłącznie `src/audio/processing.py`, `src/audio/quality.py`, `src/media_process.py` i `src/video/render.py`. Oba sprawdzenia Git przeszły. / Only the four approved files were normalized to LF. Both Git checks passed. |

**PL.** Potwierdzona wada materiału nadal daje `FAIL` z kodem 2, także
przy niezależnej niedostępności narzędzia. Niejednoznaczny kod wyjścia
narzędzia lub nieczytelna odpowiedź trafiają do diagnostyki bez treści
`stderr`. Awaria udostępnienia pakietu nadal kończy się kodem 1.
QA nie ponawia procesów. Demonstracja stosuje izolację w lokalnym zakresie
wywołań producentów. Zachowuje protokół `file` i limity 300 s dla operacji
WAV, 120 s dla renderowania próbki MP4 i 30 s dla FFprobe. Pakiety QA
zachowują blokady ręcznego przeglądu.

**EN.** A confirmed material defect still produces `FAIL` with exit 2
even if an unrelated tool is unavailable. Ambiguous exits or unusable
tool output produce safe diagnostics without raw stderr. Package publication
errors still exit 1. QA does not retry multimedia processes. Isolation applies
within the demo producer calls, with the `file` protocol and time limits of
300 s for WAV operations, 120 s for demo MP4 rendering, and 30 s for FFprobe.
QA packages retain manual review holds.

**PL.** Poza czterema plikami powyżej iteracja zmieniła `src/qa/checks.py`,
`src/qa/demo.py`, `tests/test_quality_assurance_engine.py` i tę dokumentację.
Przy późniejszym uzgadnianiu PR #1 z `main` uwzględnij normalizację czterech
plików na gałęzi QA. Gitleaks był niedostępny w lokalnym środowisku.
Kontrola zmian korzystała z lokalnych wzorców poświadczeń i prywatnych ścieżek.

**EN.** Besides the four files above, this iteration updated `src/qa/checks.py`,
`src/qa/demo.py`, `tests/test_quality_assurance_engine.py` and this document.
Account for the four QA-branch line-ending changes when reconciling PR #1
with `main`. Gitleaks was unavailable in the local environment. Changed
files were checked with local credential and private-path patterns.

**PL.** Na Windows z Pythonem 3.14 przeszły 24 testy QA (16 istniejących
i 8 nowych) oraz pełna regresja 205 testów. Regresja sprawdziła też
odrzucenie uszkodzonego MP4 przez FFmpeg z kodem AVERROR raportowanym
na Windows jako duża liczba bez znaku. Demonstracje PL i EN ponownie
potwierdziły wynik `PASS`, ostrzeżenie, dwie blokady i nieaktualność
po podmianie PNG. Sprawdzenie składni 3.13 objęło 54 pliki. Kontrolę
białych znaków z ustawieniami Linux wykonano na Windows.

**EN.** On Windows with Python 3.14, all 24 QA tests (16 existing and 8 new)
and all 205 regression tests passed. Regression also checked FFmpeg's
rejection of a corrupt MP4 with AVERROR reported as a large unsigned exit
code on Windows. The PL and EN demos again confirmed a pass, a warning,
two blocking results, and stale-result detection after PNG substitution.
The Python 3.13 syntax check covered 54 files. The Linux-style whitespace
check ran on Windows.

## Spójność kontroli 027C / Check consistency 027C

| Obszar / Area | PL | EN |
| --- | --- | --- |
| Powiązania / Links | QA porównuje sceny, ścieżki i pochodzenie artefaktów z indeksów Audio i Graphics również wtedy, gdy manifest montażu wskazał raport filmu. Gdy zgłoszono obie referencje, QA zgłasza ich rozbieżność i sprawdza dostępne powiązania obu manifestów. | QA compares scene IDs, asset paths, and provenance from the Audio and Graphics indexes even when the film report supplies the assembly manifest. When both references are supplied, QA reports a conflict and checks the available links from both manifests. |
| Kolejność / Check order | QA sprawdza zapisane metadane filmu przed wywołaniem dekodera. Timeout pozostawia osobne ustalenie i nie usuwa potwierdzonej niespójności raportu. | QA checks stored film measurements before decoding. A decoder timeout produces a separate finding and preserves any confirmed report mismatch. |
| FFprobe | QA sprawdza obecność i typ pól potrzebnych do oceny strumieni. Niepełna odpowiedź daje `COMPONENT_CHECK_UNAVAILABLE`. Potwierdzony brak strumienia lub inny błąd pozostaje w raporcie także przy częściowej odpowiedzi. | QA checks the presence and type of fields required to assess streams. An incomplete response produces `COMPONENT_CHECK_UNAVAILABLE`. A confirmed missing stream or other defect remains in the report even if the response is partial. |
| Dostęp / Access | Odmowa odczytu daje `NOT_CHECKED` dla niedostępnej kontroli. Brak lub wada wymaganego artefaktu, naruszenie kontraktu i niedozwolona ścieżka pozostają błędami. Utrata dostępu do wcześniej odczytanej zależności przerywa sprawdzanie migawki. | Permission denial leaves the affected check `NOT_CHECKED`. Missing or invalid required artifacts, contract violations, and prohibited paths remain failures. Losing access to a previously read dependency interrupts snapshot verification. |
| Raporty / Reports | QA porównuje wymagane pola raportu WAV z aktualnym nagraniem. Obejmuje to kodek, częstotliwość próbkowania, kanały, głębię i czasy. Dla zapisanego i bieżącego MP4 stosuje tę samą tolerancję jednej klatki do czasów, w tym czasu strumienia wideo. | QA compares required WAV report fields with the current recording, including codec, sample rate, channels, bit depth, and durations. For stored and current MP4 measurements, it applies the same one-frame tolerance to durations, including the video stream duration. |

**PL.** Pola opcjonalne, takie jak bitrate raportowany przez FFprobe, nie są
wymagane. Kontrole badają zgodność dostępnych raportów z bieżącymi plikami
i referencjami. Kontrakty Audio i Media nadal nie dowodzą historycznego
pochodzenia normalizacji lub renderu.

**EN.** Optional fields such as the bit rate reported by FFprobe can be
omitted. These checks assess the available reports against current files
and references. The Audio and Media contracts still lack evidence of
historical normalization and render provenance.

**PL.** Iteracja 027C zmieniła `src/qa/checks.py`, `src/qa/evidence.py`,
`src/qa/probe.py`, `src/audio/quality.py`, `src/media_process.py`,
`tests/test_quality_assurance_engine.py` i ten dokument. Na Windows,
na Pythonie 3.14, przeszły 34 testy QA i pełna regresja 215 testów.
Pokazy PL i EN wykryły podmianę PNG oraz nieaktualność wcześniejszego
pakietu. Niezależnie przeliczono SHA-256 pakietów i zależności. Kontrola
`en-GB` przeszła w zakresie Research. Kontrola składni Pythona 3.13
objęła 55 plików. Obie kontrole białych znaków Git przeszły. Gitleaks
był niedostępny, więc sprawdzono lokalne wzorce sekretów i prywatnych ścieżek.

**EN.** Iteration 027C updated the QA checks, evidence and probe handling,
shared Audio and multimedia probe helpers, QA tests, and this document.
On Windows with Python 3.14, 34 QA tests and all 215 regression tests passed.
Both demos detected PNG replacement and a stale earlier result. Package and
dependency SHA-256 values were independently recomputed. The `en-GB`
Research-scope check passed. Python 3.13 syntax was checked in 55 files.
Both Git whitespace checks passed. Gitleaks was unavailable, so local
credential and private-path patterns were checked.
