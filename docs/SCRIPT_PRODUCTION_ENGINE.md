# Script Production Engine MVP

Silnik przekształca ręcznie przygotowane sceny w lokalny pakiet do
przeglądu. Łączy narrację i instrukcje wizualne z twierdzeniami i dowodami
z Research Engine. Korzysta z biblioteki standardowej Pythona 3.13 lub 3.14
i działa offline.

## Uruchamianie

1. Utwórz Research Package v2 z Research Manifest v1. Przejrzyj dowody
   i zapisz decyzje Research Approval v1 dla twierdzeń używanych w scenariuszu.
   [Instrukcja Research Engine](RESEARCH_ENGINE.md#research-approval-v1)
2. Zapisz Script Manifest v1 jako UTF-8 pod `workspace/input/`. Wpisz
   identyfikator przebiegu researchu i SHA-256 pliku `research-index.json`.
3. Utwórz pakiet, a przed jego ponownym użyciem sprawdź stan researchu.

```powershell
python -m src.script.engine produce my-script.json
python -m src.script.engine validate SCRIPT_RUN_ID
```

`produce` zwraca ścieżkę indeksu, a `SCRIPT_RUN_ID` to nazwa jego katalogu.
`validate` wypisuje `pending_manual_review` po pomyślnej kontroli. Błąd
zwraca kod 1 i krótką diagnostykę na stderr. Do obu poleceń można podać
`--workspace PATH` przed `produce` lub `validate`. W kodzie dostępne są
`src.script.engine.produce(workspace, manifest_name)` i
`src.script.package.validate_package(workspace, run_id)`.

## Script Manifest v1

| Pole | Kontrakt |
| --- | --- |
| `schema_version` | Liczba całkowita `1`. |
| `purpose` | `production` albo `demonstration`, zgodnie z przeznaczeniem pakietu Research Engine. |
| `research` | `run_id` przebiegu Research Engine i `bundle_sha256`, czyli 64 małe znaki szesnastkowe sumy jego indeksu. |
| `title`, `audience` | Tytuł i grupa docelowa. |
| `educational_goals`, `style_requirements` | Po 1–16 pozycji tekstowych. |
| `difficulty` | `beginner`, `intermediate` albo `advanced`. |
| `language` | `pl-PL`, `en-US` lub `en-GB` z listy `target_languages` badanego pakietu. |
| `target_format` | Opis formatu, np. `educational_video`. |
| `estimated_duration_seconds` | Orientacyjny czas materiału w sekundach, liczba całkowita od 1 do 3600. |
| `scenes` | 1–64 sceny, z co najmniej jedną sceną faktograficzną. |

Każda scena ma pola `id`, `order`, `title`, `kind`, `narration`,
`claim_ids`, `visual_instructions`, `estimated_narration_seconds`
i `language`. Dodatkowe pole `subtitle_notes` jest opcjonalne.
`order` wynika z pozycji na liście i zaczyna się od 1. Identyfikatory scen
mają do 64 znaków ASCII, zaczynają się literą lub cyfrą, a dalej dopuszczają
litery, cyfry, `-` i `_`. Unikalność ID i referencji jest sprawdzana bez
uwzględniania wielkości liter. Referencje muszą dokładnie odpowiadać ID
Research Engine. Język sceny jest zgodny z językiem manifestu, a szacowany
czas narracji to liczba całkowita od 1 do 3600 sekund. Suma szacunków dla
wszystkich scen musi być mniejsza od szacowanego czasu materiału lub mu
równa. Zapas można przeznaczyć na pauzy, przejścia i elementy wizualne.
Raport podaje sumę szacunków. Rzeczywista długość narracji wynika z
wygenerowanego audio. Synchronizacja audio i napisów pozostaje poza MVP.

- `factual` wymaga 1–32 powiązanych twierdzeń.
- `organizational` służy do zapowiedzi i przejść. Wymaga pustej listy
  `claim_ids`. Recenzent sprawdza klasyfikację i ewentualne twierdzenia
  zawarte w tekście.

Manifest ma limit 256 KiB. Walidator odrzuca m.in. dodatkowe pola, podwójne
klucze JSON, zbyt złożone dokumenty i nieprawidłowe typy. Narracja ma do
4000 znaków, a instrukcje wizualne obejmują 1–16 pozycji po maksymalnie
500 znaków. Uwagi do napisów mają maksymalnie 1000 znaków.

## Integracja z Research Engine

Silnik wczytuje bieżący stan przez `validate_package(workspace, run_id)`.
Porównuje SHA-256 indeksu z manifestem, sprawdza przeznaczenie i zakres
językowy. Dla produkcji korzysta z `approved_for_production`. Dla demonstracji
korzysta z zatwierdzonych decyzji demonstracyjnych zwalidowanych przez
Research Engine. Research Engine odrzuca zatwierdzenia twierdzeń obalonych,
bez kompletnych dowodów lub z nierozstrzygniętymi rozbieżnościami. Brak
decyzji i odrzucenie wykluczają twierdzenie z obu trybów.

`claim_working_copy(claim_id)` dostarcza referencje do cytowanych zakresów
i źródeł. Pakiet zapisuje sumę każdej wykorzystanej decyzji jako SHA-256
serializacji JSON z posortowanymi kluczami, ucieczkami ASCII i bez odstępów
strukturalnych. Walidacja wykrywa zmianę treści użytej decyzji, także przy
zachowaniu wartości `approved`. Usunięcie decyzji, cofnięcie akceptacji lub
niespójność Research Package również powodują błąd. Sprawdzenie potwierdza
stan lokalny w chwili odczytu. Decyzje mogą zmienić się po zakończeniu
walidacji. Każdy przyszły odbiorca musi ponownie zwalidować pakiet przed
użyciem.

## Script Package v1

Script Package v1 zachowuje autorstwo `manual` dla ręcznych manifestów.
Jawny import zaakceptowanej rewizji tworzy Script Package v2 z autorstwem
`simulated_ai`, pochodzeniem i śladem ludzkiej edycji. Obie wersje wymagają
bieżących decyzji Research i oczekują na osobny przegląd scenariusza.
[Script Package v2 i komenda importu](AI_PROVENANCE_ENGINE_HANDOFF.md)

Pliki są zapisywane pod `workspace/output/script/<run_id>/`. Każdy zawiera
`schema_version: 1` i identyfikator przebiegu scenariusza.

| Plik | Zawartość |
| --- | --- |
| `script-package.json` | Pełny manifest z uporządkowaną narracją, `authorship: manual`, pochodzenie researchu, referencje do twierdzeń, zakresów dowodów i kopii źródeł z sumami oraz wersje i sumy użytych decyzji. Ścieżki kopii są względne wobec katalogu wyniku Research Engine. |
| `technical-report.json` | Wynik techniczny, liczba scen, twierdzeń i źródeł oraz suma szacunków czasu narracji. |
| `review.json` | Rekord z `pending_manual_review`, listą scen i zakresem ręcznej kontroli. |
| `script-index.json` | Przeznaczenie, język, uporządkowane ID scen, odsyłacze do pozostałych plików, ich SHA-256 oraz statusy techniczny, redakcyjny i przekazania. |

Walidator używa stałych nazw plików, sprawdza sumy i porównuje zawartość
z kontraktem oraz bieżącym stanem researchu. Limit pojedynczego artefaktu
pakietu wynosi 2 MiB, a indeksu 1 MiB. Nowy przebieg zajmuje osobny katalog.
Przed udostępnieniem silnik ponownie odczytuje wszystkie cztery zapisane
pliki z katalogu tymczasowego. Ten sam walidator sprawdza pakiet, raport,
rekord przeglądu, indeks, sumy SHA-256 i aktualne decyzje badawcze przy
zapisie i przy późniejszym odczycie. Podczas zapisu silnik dodatkowo
porównuje odczytane dokumenty z pierwotnie przygotowaną zawartością.
Po pomyślnej kontroli atomowo zmienia nazwę katalogu na docelową w obrębie
tego samego systemu plików. Niespójność zatrzymuje przebieg przed udostępnieniem
pakietu. Wcześniejsze wyniki pozostają dostępne.
Przerwanie procesu może pozostawić katalog `.staging-*` poza ścieżką
odczytu gotowych pakietów. Atomowość dotyczy widoczności katalogu. Zapis
korzysta ze standardowych gwarancji systemu plików i nie wymusza zapisu
buforów na nośnik po każdym artefakcie.

Workspace wymaga zaufanych procesów z prawami zapisu. Sumy zapewniają
kontrolę spójności względem zapisanych danych. Pochodzenie decyzji
opiera się na lokalnej kontroli dostępu. [Model bezpieczeństwa](SECURITY.md)

## Demonstracja NAS vs. SAN

Uruchom `python -m src.research.demo`. Z odczytanej ścieżki weź ID katalogu
przebiegu. Przejrzyj dowody dla `access-model`, `file-protocols`,
`block-transports`, `lun`, `nas-uses` i `san-uses` w pakiecie researchu.
Zapisz decyzje `approved` z `--purpose demonstration` za pomocą
`src.research.approval`. Dla każdego twierdzenia podaj sumę indeksu
przejrzanego pakietu oraz własne dane recenzenta i uzasadnienie.

```powershell
python -m src.script.demo RESEARCH_RUN_ID
```

Polecenie wypełnia referencje badawcze w kopiach szablonów
`templates/script/nas-san-pl.json` i `nas-san-en.json`. Tworzy osobny
pakiet dla `pl-PL` i `en-US`. Przy powodzeniu wypisuje obie ścieżki
indeksów na stdout. Jeśli tworzenie wersji angielskiej zakończy się błędem
po utworzeniu polskiej, zachowuje polski pakiet i wypisuje jego ścieżkę na
stdout. Komunikat na stderr wskazuje nieudany język `en-US`, a polecenie
kończy się kodem 1 bez automatycznego ponowienia. Obie wersje mają ten sam
porządek scen.

| ID sceny | Temat | Twierdzenia |
| --- | --- | --- |
| `intro` | Wprowadzenie | zapowiedź tematu |
| `nas` | Zasada działania NAS | `access-model`, `file-protocols` |
| `san` | Zasada działania SAN | `access-model`, `block-transports`, `lun` |
| `differences` | Najważniejsze różnice | `access-model` |
| `use-cases` | Typowe zastosowania | `nas-uses`, `san-uses` |
| `summary` | Podsumowanie | `access-model` |

Obie wersje korzystają z dwóch źródeł demonstracyjnych. Angielska wersja
jest ręcznie opracowaną adaptacją. Obsługę `en-GB` sprawdza odrębny test
na syntetycznych danych w ścieżce produkcyjnej.

## Ręczny przegląd i przyszła produkcja

Walidacja wykazuje spójność techniczną i aktualność decyzji badawczych.
Recenzent ocenia zgodność narracji i grafiki z dowodami, jakość parafraz,
język i tempo. Każdy wynik MVP ma status `blocked_pending_script_review`.
Kontrakt zapisywania decyzji redakcyjnej i mechanizm zmiany tego statusu
są pracą przyszłą.

| Przyszły odbiorca | Dane ze scenariusza | Dane do uzupełnienia w manifeście odbiorcy |
| --- | --- | --- |
| Graphic Production Engine | ID, tytuł, język, instrukcje wizualne, referencje źródeł | Szablon planszy, jego pola, rozdzielczość i styl. W razie potrzeby mapowanie scen na osobny zestaw ID plansz. |
| Audio Production Engine | ID, język i narracja kolejnych scen | Głos, dostawca, warunki użycia i ustawienia wymowy. |
| Media Production Engine | Kolejność, język, ID scen i tytuł | Zatwierdzone pliki PNG i WAV z indeksów silników. Montaż korzysta z długości plików WAV. |
| Napisy | Narracja, język i opcjonalne uwagi | Rzeczywiste czasy narracji i podział tekstu. |

MVP kończy pracę na pakiecie scenariusza. Przyszły lokalny dostawca LLM
może działać przed tym silnikiem jako osobny etap proponujący sceny w
kontrakcie manifestu. Integracja wymaga jawnego pochodzenia propozycji,
ograniczenia udostępnianych fragmentów i oddzielenia danych źródłowych
od instrukcji. Walidację referencji i ręczny przegląd należy zachować.

## Zakres zmian i kontrola

- Implementacja w `src/script/{manifest,package,engine,demo}.py`.
- Przykłady PL/EN w `templates/script/nas-san-{pl,en}.json`.
- Testy kontraktu, integracji i awarii w `tests/test_script_engine.py`.
- Dokumentacja modułu, oba README i aktualizacje w `ARCHITECTURE.md`,
  `ROADMAP.md` oraz `SECURITY.md`.
- Sprawdzono demonstrację z CLI. Oba pakiety mają sześć wspólnych ID scen,
  sześć powiązanych twierdzeń, dwa źródła i status `pending_manual_review`.
  Sumy SHA-256 plików obu pakietów są zgodne z indeksami, a 73 sekundy
  szacowanej narracji mieszczą się w 80 sekundach szacowanego czasu materiału.
- Regresje 025B obejmują zmianę każdego z czterech plików przed udostępnieniem
  pakietu, zmianę sumy po zapisaniu indeksu i zachowanie wcześniejszych
  przebiegów. Sprawdzają też oba dopuszczalne przypadki szacunków czasu,
  przekroczenie czasu materiału oraz raportowanie awarii EN z zachowaniem
  wyniku PL.
- Python 3.14.0 na Windows. Przeszło 18 testów modułu. Pełna regresja poza
  sandboxem po poprawkach obejmowała 157 testów, z których 156 przeszło.
  Test dowiązania symbolicznego został pominięty z powodu uprawnień Windows.
  Nie uruchamiano opcjonalnych testów z rzeczywistymi głosami Piper.
- Kontrola składni dla Pythona 3.13 i `git diff --check` przeszły. Gitleaks
  był niedostępny. Lokalna kontrola wzorców sekretów i prywatnych ścieżek
  nie wykazała trafień.

## English quick reference

The offline Script Production Engine reads a manually authored Script
Manifest v1 under `workspace/input/`. Bind it to a reviewed Research Package
v2 with the research run ID and the SHA-256 of `research-index.json`. The
engine checks existing Research Approval v1 decisions and saves a Script
Package v1 and its index. Run `validate` with the script run ID before
reusing the package. Every script remains pending editorial review and
blocked for production handoff. The NAS vs. SAN example uses the same
demonstration research and six scene IDs for Polish and US English. If the
English run fails after the Polish run succeeds, the demo prints the Polish
index path, reports the failed language on stderr, and exits with code 1.
The estimated material duration must cover the sum of the narration estimates.
