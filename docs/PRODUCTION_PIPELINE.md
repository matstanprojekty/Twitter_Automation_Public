# Production Pipeline MVP

Pipeline uruchamia lokalnie siedem silników z przygotowanych przez operatora
danych. Kolejność i bramki są deterministyczne. Identyfikatory nowych pakietów
przydzielają silniki, a bajty multimediów zależą od lokalnych narzędzi i modeli.
Temat identyfikuje materiał. Research, scenariusz i projekt plansz wymagają
osobnych danych wejściowych.

## Mapa przepływu

```mermaid
flowchart TD
    R[Research] --> RA[Decyzje o użytych twierdzeniach]
    RA --> S[Script]
    S --> SA[Decyzja redakcyjna]
    SA --> G[Graphics]
    SA --> A[Audio]
    G --> M[Manifest montażu]
    A --> M
    M --> T[Subtitle]
    M --> V[Media]
    T --> V
    V --> Q[QA w pełnym zakresie]
    Q --> F[Ręczny przegląd materiału]
```

Wykonanie jest sekwencyjne, z Graphics przed Audio. Media używa PNG i WAV
z manifestu montażowego. Kolejność Subtitle → Media porządkuje produkcję,
podczas gdy pliki SRT i WebVTT pozostają osobnymi artefaktami do przeglądu.

| Etap | Wejście i zależności | Wynik i walidacja |
| --- | --- | --- |
| Research | Research Manifest v1 i lokalne TXT, opcjonalnie jawny import Research Run ID | Research Package v2 lub demonstracyjny v3 z indeksem, raportem, przeglądem i kopiami źródeł. Pipeline sprawdza projekt i przeznaczenie, a dla v3 ponawia także walidację pochodzenia. |
| Research review | Pakiet Research, szkic Script i bieżące Research Approval v1 | Wszystkie twierdzenia użyte w scenariuszu muszą mieć decyzję `approved` dla właściwego przeznaczenia. Pipeline zapisuje ścieżki i sumy rekordów decyzji. |
| Script | Ręczny szkic v1, aktualny Research Run ID i suma indeksu | Script Package v1 wiąże sceny z twierdzeniami i wersjami decyzji. Walidator Script ponawia walidację Research. |
| Script review | Zweryfikowany Script Package v1 i bieżąca bramka Research | Script Approval v1 pipeline’u wiąże decyzję z sumą indeksu, celem i próbą bramki Research. Historyczny status pakietu Script pozostaje `blocked_pending_script_review`. |
| Graphics | Graphic Manifest v1 i kolejność zatwierdzonych scen | Indeks `video-images.json` i PNG. Walidator Graphics sprawdza manifest, QA dekoduje PNG i porównuje referencyjne sumy. |
| Audio | Ustawienia TTS oraz tekst i kolejność scen z Script | Indeks `video-audio.json`, WAV, raport i przegląd. Audio normalizuje i sprawdza PCM, czas, LUFS i dBTP. QA ponawia pomiary. |
| Assembly | Indeksy Graphics i Audio | Media Manifest v1 ze wspólną kolejnością scen. Walidator Media sprawdza PNG, WAV i oś klatkową. |
| Subtitle | Zatwierdzony tekst, ustawienia napisów, SHA-256 WAV, indeks Audio i Media Manifest | Subtitle Package v1, SRT, WebVTT, raport i przegląd. Walidator Subtitle sprawdza referencje, treść, czasy i czytelność. |
| Media | Media Manifest v1. Pipeline wymaga też ukończonego etapu Subtitle | MP4, raport techniczny i przegląd. Media sprawdza strumienie, format i oś obrazu. |
| QA | Identyfikatory poprzednich przebiegów, Media Manifest i zapisane po renderze sumy PNG | QA Package v1 i ustalenia dla pełnego zakresu. Walidator QA ponawia kontrole na aktualnych wejściach. |
| Final review | Aktualny pełny pakiet QA | Stan `pending_manual_review` i flaga `ready_for_manual_review`. Przegląd obejmuje treść, prawa, wymowę, tłumaczenie i zgodność napisów z obrazem i dźwiękiem. |

Pipeline uzupełnia powiązania między kontraktami przez jawne referencje i dane
z zatwierdzonego scenariusza. Render Graphics opiera się na ręcznym projekcie
plansz. Audio i Media v1 nie zapisują pełnego historycznego powiązania
renderu z wejściem. Dla nowych wykonań pipeline rejestruje obserwacje przed
i po wywołaniu silnika.

Pipeline wywołuje funkcje silników, a wyjątki wejścia, wykonania i walidacji
przekłada na kody przebiegu. Samodzielne CLI Research, Script, Graphics,
Audio, Subtitle i Media zwracają `0` po udanym wykonaniu lub walidacji i
`1` po błędzie. CLI QA rozróżnia `0` dla `PASS` i `WARNING`, `2` dla
`FAIL`, `3` dla `NOT_CHECKED` i `1` dla błędu wykonania albo walidacji.
Stan bramki wynika z indeksu QA i jego aktualności.

## Production Manifest v1

Manifest JSON w UTF-8 zapisuje się względem `workspace/input/`. Wszystkie
pola są wymagane. [Przykład PL](../templates/pipeline/nas-san-pl.json) i
[przykład EN](../templates/pipeline/nas-san-en.json) pokazują strukturę.

| Pole | Wartość |
| --- | --- |
| `schema_version` | Liczba całkowita `1`. |
| `project_id`, `run_id` | Identyfikator projektu i unikalny identyfikator przebiegu złożony z 32 małych znaków szesnastkowych. |
| `topic`, `audience`, `target_format` | Temat równy tematowi Research, grupa odbiorców równa grupie ze Script, format `educational_video`. |
| `language`, `purpose` | `pl-PL`, `en-US`, `en-GB` i odpowiednio `production` lub `demonstration`. |
| `required_stages` | `research`, `script`, `graphics`, `audio`, `subtitles`, `media`, `qa` w tej kolejności. |
| `required_approvals` | `research_review`, `script_review`, `final_review` w tej kolejności. |
| `inputs` | Dokładnie pola `research`, `script`, `graphics`, `audio`, `subtitles`. Ścieżki JSON są względne wobec `input/`. |

- `research` wskazuje manifest v1 lub obiekt `{"import_run_id":"<research-run-id>"}`.
- `script` wskazuje szkic Script Manifest v1 z polem `research` ustawionym
  na `null`. Adapter wstawia rzeczywisty identyfikator i SHA-256 indeksu.
- `graphics` wskazuje natywny manifest v1 z jawnym językiem i planszami
  uporządkowanymi według identyfikatorów scen w scenariuszu.
- `audio` wskazuje obiekt `{"schema_version":1,"tts":{...}}` z konfiguracją
  Audio Engine. Pipeline dostarcza metadane projektu i tekst scen. Użyj
  lokalnego Piper z plikami w `input/voices`. W trybie demonstracji
  `qa-fixture` z opcją `--demo-fixture` dostarcza krótkie WAV z szumem.
- `subtitles` wskazuje obiekt z `schema_version`, `timing_mode` i
  `readability`. Dla `manual` dodaj `cues` jako mapę identyfikatorów scen
  na tablice bloków z `start_ms`, `end_ms` i `text`. Pipeline dostarcza
  tekst scen, ścieżki i sumy WAV oraz skojarzenia ze Script i Media.

## Polecenia i decyzje operatora

```powershell
python -m src.pipeline.engine --workspace workspace create production.json
python -m src.pipeline.engine --workspace workspace run RUN_ID
python -m src.pipeline.engine --workspace workspace status RUN_ID
```

Po zatrzymaniu na `research_review` przejrzyj twierdzenia, dowody i pakiet
Research. Użyj identyfikatora oraz sumy `research-index.json` wskazanych
przez `status`. Zapisz osobną decyzję dla każdego twierdzenia przy użyciu
interfejsu Research Approval v1. [Instrukcja Research Approval](RESEARCH_ENGINE.md#research-approval-v1)

```powershell
python -m src.research.approval RESEARCH_RUN_ID CLAIM_ID --workspace workspace --bundle-sha256 RESEARCH_INDEX_SHA256 --purpose production --reviewer "Operator" --decision approved --rationale "Wynik przeglądu dowodów"
python -m src.pipeline.engine --workspace workspace resume RUN_ID
```

W demonstracji użyj `--purpose demonstration`. Przy `script_review`
przejrzyj scenariusz i użyj SHA-256 jego `script-index.json` z
`stages.script.result.sha256`. Zapis decyzji wymaga jawnego polecenia.

```powershell
python -m src.pipeline.engine --workspace workspace decide-script RUN_ID --script-sha256 SCRIPT_INDEX_SHA256 --decision approved --reviewer "Operator" --rationale "Wynik przeglądu scenariusza"
python -m src.pipeline.engine --workspace workspace resume RUN_ID
python -m src.pipeline.engine --workspace workspace validate RUN_ID
python -m src.pipeline.engine --workspace workspace report RUN_ID
```

Script Approval v1 obejmuje datę, operatora, uzasadnienie, `decision`,
przeznaczenie, Production Run ID, Script Run ID, SHA-256 indeksu Script
i identyfikator próby bramki Research. Rekord i jego suma są w indeksie
produkcyjnym. Suma obejmuje rekord jako JSON UTF-8 z dwoma spacjami wcięcia,
w kolejności zapisanych pól, zakończony LF. Wspólny walidator przy zapisie
i użyciu wymaga wersji 1, dokładnego zestawu pól, poprawnych typów, daty
kalendarzowej, metadanych i zgodności z bieżącym celem decyzji. Przy ponownym
użyciu ukończonej bramki porównuje także aktualny rekord z rekordem dopuszczenia.
Operator podaje deklarowaną tożsamość w zaufanym workspace. `rejected` i `revoked`
blokują bramkę Script. W Research
zapisanie `rejected` zastępuje bieżącą decyzję o twierdzeniu przez interfejs
Research Approval. Zmiana zaobserwowanych danych Research lub Script
unieważnia zależne wyniki. Decyzje demonstracyjne są ograniczone do
przebiegów demonstracyjnych.

`status` i `validate` zwracają pełny bieżący indeks. `report` zwraca
zbiorczy raport po rewalidacji. `run` i `resume` wykonują dostępne etapy.
Przy błędzie albo nieaktualności użyj `resume RUN_ID --retry` po usunięciu
przyczyny i wydaniu aktualnych decyzji. Opcjonalne `--piper-python` wskazuje
lokalny interpreter środowiska Piper.

## Production Package v1 i odzyskiwanie

Każda rewizja jest osobnym katalogiem pod
`workspace/output/pipeline/<run_id>/<revision>/`. `production-index.json`
zawiera kopię manifestu, jego pierwotną ścieżkę i sumę, decyzję redakcyjną,
stany prób, zależności, wejścia i wyniki. `production-report.json` zawiera
podsumowanie statusów i gotowości do ręcznego przeglądu w chwili zapisu.
Pole `revision` jest rosnące. Jedynym źródłem bieżącego stanu jest rejestr
`production-state.sqlite3` w katalogu przebiegu. SQLite, przez moduł
standardowy `sqlite3`, zapisuje identyfikator przebiegu, numer bieżącej
rewizji i listę zatwierdzonych rewizji z SHA-256 obu dokumentów. Katalog
bez wpisu na liście służy wyłącznie do diagnostyki przerwanego zapisu.
Odczyt sprawdza wersję i spójność rejestru, powiązanie aktualnego wpisu
z przebiegiem, obie sumy i zgodność raportu z indeksem. Brak lub
uszkodzenie rejestru albo wskazanej rewizji blokuje odczyt i wznowienie.
Bieżącą gotowość odczytuj poleceniem `report`.

Przebiegi ze starszego MVP, w tym demonstracje ze wskaźnikiem
`production-current.json`, pozostają do wglądu jako archiwum. Utwórz nowy
przebieg z nowym Production Run ID lub ponownie uruchom demonstrację.
Decyzję Script Approval trzeba zapisać dla nowego przebiegu. Odczyt nie
odtwarza rejestru z katalogów ani ze starszego wskaźnika JSON.

| Stan | Znaczenie |
| --- | --- |
| `pending` | Etap może oczekiwać na wykonanie. |
| `running` | Zapisano rozpoczęcie próby i wejścia przed wywołaniem silnika. |
| `completed` | Etap przeszedł kontrole i ma zapisany wynik z sumami. |
| `pending_manual_review` | Potrzebna jest jawna decyzja albo kompletny materiał czeka na właściciela. |
| `blocked_dependency` | Wymagana zależność jest niedostępna lub czeka na decyzję. |
| `failed` | Błąd wejścia, wykonania, walidacji, przerwanie lub blokujący wynik QA. |
| `stale` | Zmieniło się wejście, wynik, wersja zależności, decyzja lub aktualność QA. |

CLI zwraca `0` również przy zatrzymaniu na zwykłej bramce operatora, `1`
przy błędzie polecenia lub zapisu, `2` przy etapie `failed` i `3` przy
`stale`, jeśli brak błędu etapu. Indeks rozróżnia m.in.
`INVALID_OR_MISSING_INPUT`, `EXECUTION_OR_VALIDATION_FAILED`, `INTERRUPTED`,
`EVIDENCE_CHANGED`, `DEPENDENCY_NOT_CURRENT`, `QA_TECHNICAL_GATE`,
`QA_PIPELINE_BINDING_MISMATCH` i `QA_RESULT_MISMATCH`. Własne
kody i raporty silników pozostają w ich katalogach. `diagnostic_entrypoint`
jest dostępny po zwróceniu ścieżki przez silnik, także po późniejszym
błędzie kontynuacji.

Zapis rezerwuje transakcję SQLite przez `BEGIN IMMEDIATE` i porównuje
wersję odczytaną przez komendę z bieżącą. Nieaktualna próba zapisu kończy
się błędem `STALE_STATE`. Pipeline zapisuje i synchronizuje indeks oraz
raport, po czym publikuje katalog rewizji przez zmianę nazwy. Następnie
w jednej transakcji dodaje wpis i przesuwa bieżącą rewizję. Dopiero
`COMMIT` zatwierdza nowy stan. Przerwanie przed zatwierdzeniem pozostawia
poprzedni stan i może pozostawić katalog bez wpisu w rejestrze. Po
zatwierdzeniu następny odczyt używa nowej rewizji. Następny zapis wybiera
wolny numer, zachowując istniejące katalogi. SQLite i system plików
mają osobne gwarancje. Gdy zatwierdzone pliki są niedostępne, odczyt
zostaje zablokowany zamiast wybierać starszą rewizję.

Po błędzie lub przerwaniu zapisu decyzji odczytaj bieżący stan, aby
potwierdzić, czy decyzja została zastosowana. Zapis `running`
poprzedza wykonanie etapu. Po awarii procesu usuń pusty katalog `.lock` danego
przebiegu dopiero po potwierdzeniu, że proces zakończył pracę. Następna
komenda oznaczy zapisane `running` kodem `INTERRUPTED`. Wyniki pod
identyfikatorami silników pozostają dostępne. Wznowienie korzysta z
aktualnych ukończonych etapów. Wznowienie nieudanej lub nieaktualnej
generacji wymaga `--retry` i tworzy nową próbę. Utwórz nowy Production Run ID,
jeśli zmieniasz sam kontrakt wejściowy zarejestrowany przy `create`.

## Integralność i QA

Pipeline przypina jawne wejścia i wyjścia przez SHA-256, zapisuje wersję
kontraktu, identyfikatory prób, zależności i wynik walidacji. Po utrwaleniu
`running`, bezpośrednio przed wywołaniem adaptera, ponownie sprawdza
przypięte sumy i decyzje Research Approval. Ta sama kontrola weryfikuje
Script Approval i żywe pochodzenie AI w bezpośrednich i pośrednich
zależnościach. Sprawdzenie następuje również przed uznaniem wyniku etapu.
Utrata aktualności wykryta przed wykonaniem kończy próbę bez wywołania
adaptera. Ukończone etapy zależne tracą aktualność, dalsze etapy zostają
zablokowane, a wcześniejsze artefakty pozostają. Odzyskiwanie korzysta z istniejącego
`--retry` po usunięciu przyczyny. Oznaczenie `produced` dotyczy
wyniku z bieżącego wywołania silnika. `imported_observed` oznacza istniejący
zweryfikowany pakiet Research z sumami zmierzonymi przy imporcie. Historyczne
pochodzenie importu wymaga odrębnych dowodów. Pomiar zakłada zaufany dysk
lokalny i stabilne pliki podczas działania komendy. Wieloplikowe
obserwacje zależności są wykonywane w kolejnych odczytach. Równoległy zapis
może nastąpić po ostatnim sprawdzeniu. Zależności i
stan pozostają lokalne. Rejestr i sumy wykrywają niespójności w zaufanym
workspace. Celowe odtworzenie całego spójnego starszego workspace wraz
z bazą SQLite może cofnąć decyzje. Zaufanie obejmuje plik rejestru.
Zastąpienie go starszą kopią może przywrócić starszy stan, jeśli zgodne
dokumenty rewizji nadal istnieją. Gwarancje po zaniku zasilania zależą
od systemu plików i urządzenia.

Pipeline dopuszcza do ręcznego przeglądu wynik `PASS` albo `WARNING`
z `full_scope_checked` i `required_checks_complete` ustawionymi na `true`.
Ostrzeżenia pozostają w raporcie QA. `FAIL`, `NOT_CHECKED`, częściowy
`PASS` i nieaktualne QA blokują gotowość. Po otrzymaniu wyniku i przed
wystawieniem gotowości pipeline waliduje pełny pakiet QA oraz zgodność
z konkretną próbą. Sprawdza ścieżkę i SHA-256 manifestu QA, projekt, język,
przeznaczenie, komplet referencji i sumy artefaktów silników. Obejmuje to
manifest montażu, MP4 i bieżące rekordy Research Approval. Indeks
produkcyjny zapisuje także sumę dopuszczającego Script Approval i próbę
bramki Research. Po ponownej walidacji pipeline porównuje zapisany status
techniczny i flagi z wynikiem walidatora QA. Każda rozbieżność daje
`QA_RESULT_MISMATCH`, oznacza QA jako `stale` i blokuje gotowość. Bieżąca
rewizja pokazuje zweryfikowane wartości, a poprzednia zachowuje rozbieżny
zapis do diagnostyki. `production_handoff_allowed` pozostaje `false`.
Właściciel wykonuje przegląd poza pipeline’em. Rejestrowanie jego decyzji
końcowej i dalsze przekazanie zaakceptowanego materiału są planowane.

## Demonstracja PL i EN

```powershell
python -m src.pipeline.demo --workspace workspace/processing/pipeline-demo both
python -m src.pipeline.demo --workspace workspace/processing/pipeline-demo both --simulate-operator
```

Pierwsze polecenie przygotowuje manifesty. Użyj ich ścieżek z `create`
i wykonaj kroki ręcznej akceptacji. Przy etapie Audio użyj
`resume RUN_ID --demo-fixture`. Drugie polecenie uruchamia testowy scenariusz
ze sztucznymi decyzjami i szumem PCM. Scenariusz przerywa wykonanie na obu
bramkach, wywołuje błąd Subtitle, wznawia pracę z zachowaniem Audio,
obserwuje `stale` po podmianie PNG, zapisuje dodatkowy raport QA `FAIL`
i odzyskuje kompletny pakiet do ręcznego przeglądu. Sztuczne decyzje służą
wyłącznie demonstracji.

## Granice MVP i dalsza integracja

MVP koordynuje przygotowane dane i wykonuje stały graf. Przyszłe agenty AI
mogą proponować twierdzenia, sceny i plany, a pipeline zweryfikuje je przez
wersjonowane kontrakty i decyzje operatora. Lokalny serwer LLM może w
przyszłości dostarczać propozycje przez izolowany interfejs z limitami
zasobów. OpenBot może zlecać przebiegi i przekazywać powiadomienia o
bramkach z kontrolą tożsamości operatora. NAS może przechowywać zatwierdzone,
zweryfikowane pakiety zgodnie z osobną polityką dostępu i retencji. Zakres
tej wersji obejmuje lokalne pliki, procesy i przegląd.

## Zakres zmian i kontrola jakości

- `src/pipeline/manifest.py` definiuje kontrakt wejściowy i graf.
  `src/pipeline/adapters.py` wiąże artefakty istniejących silników.
- `src/pipeline/engine.py` zawiera orkiestrator, decyzje i CLI.
  `src/pipeline/storage.py` zapisuje atomowe rewizje pakietu.
- `src/pipeline/demo.py` przygotowuje dane NAS vs. SAN i uruchamia
  scenariusz demonstracyjny. Manifesty są w `templates/pipeline/nas-san-pl.json`
  i `templates/pipeline/nas-san-en.json`.
- `tests/test_production_pipeline.py` obejmuje kontrakty, izolację, bramki,
  wznowienie, awarie, QA i przebiegi obydwu języków.
- Dokumentacja obejmuje ten plik, `README.md`, `README.pl.md`,
  `docs/ARCHITECTURE.md`, `docs/ROADMAP.md` i `docs/SECURITY.md`.

Demonstracje PL i EN osiągnęły pełny wynik `PASS` i gotowość do ręcznego
przeglądu z flagą `production_handoff_allowed: false`. Oba przebiegi
zachowały Audio po błędzie napisów i wykryły `stale` po zmianie planszy.
Dodatkowy audyt podmienionej planszy dał `FAIL` w obu językach.

Poprawki 028A i 028B sprawdzono w 16 testach pipeline’u. Próby przerwania
procesu przed i po `COMMIT` potwierdziły odpowiednio zachowanie wcześniejszego
stanu i dostępność nowej rewizji. Testy obejmują też równoległą próbę
nadpisania stanu, starszy wskaźnik po cofnięciu decyzji i rozbieżności QA
po przeliczeniu sum. Pełna regresja na Pythonie 3.14.0 zaliczyła 242 testy.
Test CLI objął obie decyzje operatora, pełne QA, blokadę rozbieżnego wyniku,
jawne ponowienie, cofnięcie decyzji oraz odrzucenie uszkodzonej bazy.
Sprawdzono gramatykę Pythona 3.13 w 61 plikach,
`git diff --check`, końce linii LF oraz wzorce sekretów i prywatnych
ścieżek w zmienionych plikach. Wyniki demonstracji znajdują się w
ignorowanym przez Git katalogu `workspace/processing/`.
