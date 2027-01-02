# 030A.3 — AI Provenance & Engine Handoff MVP

Jawny import działa offline na danych demonstracyjnych. Operator wybiera
identyfikator propozycji i plik Reviewed Import Package v1. Silnik porównuje
plik bajt w bajt z eksportem odtworzonym z bieżącego stanu SQLite. Weryfikuje
oryginalny szkic, historię, decyzję dla dokładnej rewizji, pakiet Research,
kopie źródeł i decyzje Research Approval. Silnik składa własne wejście v1
w pamięci i wykonuje walidację domenową. Import tworzy nowy przebieg.

| Zdarzenie | Skutek |
| --- | --- |
| Symulacja LLM | Autorstwo `simulated_ai` i ślad dostawcy, modelu, żądania i odpowiedzi. |
| Edycja człowieka i przegląd propozycji | Metadane edycji i osobna decyzja operatora dla rewizji. Pełna historia pozostaje w SQLite. |
| Research Approval v1 | Osobna decyzja dla konkretnego twierdzenia powiązana z sumą nowego indeksu Research. Stan merytoryczny importowanego twierdzenia zaczyna się jako `unverified`. |
| Script Approval v1 | Osobna decyzja redakcyjna pipeline’u, związana z indeksem scenariusza i próbą bramki Research. Importowany Script oczekuje na tę bramkę, a pipeline 030A.3 obsługuje wyłącznie swój dotychczasowy etap tworzenia scenariusza. |
| Końcowa decyzja produkcyjna | Właściciel ocenia komplet po QA. Import pozostawia `production_handoff_allowed: false`. |

## Kontrakty

Research Package **v3** i Script Package **v2** używają tej samej wersji
w dokumentach i indeksie danego przebiegu. W obiekcie głównym pakietu
dodają `ai_provenance` v1 i `production_handoff_allowed: false`.
Script Package v2 jawnie deklaruje `authorship: simulated_ai`. Research
Package v3 stosuje pochodzenie pakietu do wszystkich jego twierdzeń.
Research Manifest v1, Script Manifest v1, Research Approval v1 i Script
Approval v1 zachowują dotychczasowe znaczenie. Ręczne przebiegi nadal
tworzą Research Package v2 i Script Package v1.

| Pole `ai_provenance` | Powiązanie |
| --- | --- |
| `schema_version`, `authorship`, `origin` | Obwiednia v1, `simulated_ai` i pochodzenie odpowiedzi LLM `simulated`. |
| `proposal_id`, `proposal_schema_version`, `proposal_package_sha256` | Identyfikator, wersja i suma zapisanych bajtów oryginału. |
| `provider_id`, `model_id`, `llm_request_id`, `llm_request_schema_version`, `llm_request_sha256`, `llm_response_schema_version`, `llm_response_sha256` | Dostawca, model, wspólny identyfikator żądania i odpowiedzi oraz wersje i sumy ich kanonicznego zapisu. |
| `reviewed_import_schema_version`, `reviewed_import_sha256`, `state_sha256` | Wersja i SHA-256 kanonicznego eksportu oraz suma bieżącego zdarzenia rejestru. |
| `revision`, `revision_sha256` | Wersja, identyfikator, numer, poprzednik, SHA-256 treści, zmienione pola i metadane edycji lub `null`. Druga suma obejmuje kompletną rewizję z rejestru. |
| `decision` | Rekord operatora, akcja, wynik, wersja i identyfikator decyzji oraz identyfikator i suma treści rewizji. Zależności decyzji są zapisane raz w `dependencies`. |
| `dependencies` | Wersja, identyfikator i suma indeksu bazowego Research, sumy kopii źródeł i wersje oraz sumy decyzji Research Approval. |

Research generuje `assessment: null` i kopiuje przypięte źródła wraz
z metadanymi. Treść propozycji może zmienić twierdzenia i ich odwołania
do dowodów. Metadane źródeł i decyzje badawcze pochodzą z odrębnych
kontraktów. Baza propozycji Research to demonstracyjny Research Package v2.
Propozycje Script mogą korzystać również z Research Package v3.

Walidatory silników rekonstruują pochodzenie i natywne wejście przy każdym
odczycie. Porównują je z zapisanym pakietem i wymagają aktualnych decyzji
Research dla scen faktograficznych. Po imporcie wystarczą oryginał, rejestr
i przypięte zależności w workspace. Eksport użyty przez operatora jest związany
przez sumę kanonicznego dokumentu odtworzonego z rejestru.

### Odbiorcy

- Research Approval sprawdza aktualny pakiet przed zapisem. Nowy przebieg
  Research rozpoczyna z pustym zestawem decyzji.
- AI Proposal Integration i Review akceptują Research v3 jako zależność
  propozycji Script. Script Engine, Subtitle Engine i QA korzystają
  ze wspólnych walidatorów. QA zapisuje `AI_PROVENANCE_CURRENT` po
  pomyślnym sprawdzeniu danego pakietu i ponawia kontrolę przy walidacji QA.
- Production Pipeline może jawnie wczytać Research v3 przez dotychczasowy
  `import_run_id` w przebiegu demonstracyjnym. Obserwacja zapisuje rzeczywistą
  wersję pakietu, a wznowienie sprawdza jego żywe pochodzenie. Nadal wymaga
  Research Approval oraz osobnej decyzji dla scenariusza utworzonego w jego
  etapie Script. Kandydat ze statusem `production_handoff_allowed: false`
  pozostaje dostępny do przeglądu poza pipeline’em.

## Demonstracja NAS vs. SAN PL/EN

```powershell
python -m src.ai_proposals.handoff_demo --workspace workspace/processing/ai-handoff-demo
```

W obu językach pokaz generuje symulowany szkic Research, zapisuje edycję
i akceptację rewizji 2, po czym importuje pakiet. Próba przygotowania
propozycji Script przed Research Approval kończy się `invalid_reference`.
Po osobnym Research Approval pokaz generuje scenariusz, edytuje go,
akceptuje rewizję 2 i importuje pakiet oczekujący na Script Approval.
Sprawdza pochodzenie obu wyników, flagę blokującą przekazanie i brak przebiegu
pipeline’u. Próby negatywne obejmują sumę podmienionej rewizji, zły rodzaj
pakietu, cofnięcie akceptacji po imporcie i zmianę decyzji Research.
Pokaz celowo pozostawia pakiety Script z prób negatywnych w lokalnym
workspace. Ich walidacja zgłasza utratę aktualności.

Osobny import i kontrola zapisanych przebiegów

```powershell
python -m src.research.engine --workspace workspace --import-reviewed <proposal-id> <reviewed-import-package.json>
python -m src.script.engine --workspace workspace import-reviewed <proposal-id> <reviewed-import-package.json>
python -m src.script.engine --workspace workspace validate <run-id>
```

## Zapis, odzyskiwanie i granica zaufania

Silniki zapisują wersjonowane artefakty w katalogach tymczasowych. Przed
udostępnieniem ponawiają walidację eksportu, rewizji, decyzji i zależności
pod blokadą rejestru propozycji. Script publikuje cały katalog atomową
zmianą nazwy. Research przenosi osobno katalog wynikowy, rekord przeglądu
i na końcu katalog indeksu, który wyznacza gotowy przebieg. Po przeniesieniu
silnik ponownie sprawdza gotowy pakiet. Błąd może pozostawić lokalne
artefakty. Zachowaj je do diagnozy, użyj identyfikatora przebiegu do
znalezienia plików i powtórz import do nowego przebiegu po ustaleniu
aktualnego stanu. Odzyskiwanie pozostawia wcześniejsze przebiegi i nie usuwa
katalogu docelowego po błędzie. Inne procesy powinny respektować nazwy
katalogów zarezerwowane przez trwający przebieg.

Model zakłada zaufany lokalny workspace z kontrolą dostępu i koordynacją
zapisów zewnętrznych. Blokada SQLite obejmuje rejestr konkretnej propozycji.
Pliki innych przebiegów oraz decyzje Research mają osobne granice zapisu.
Zmiana między odczytami może się wymknąć kontroli. Zapis całego przebiegu
Research nie jest transakcją obejmującą wiele niezależnych katalogów.
Sumy wiążą konkretne bajty i wykrywają niespójności, bez uwierzytelniania
operatora czy odporności na odtworzenie całego spójnego starszego stanu.
Zaufany użytkownik z prawem zapisu może ręcznie przepisać tekst do
osobnego manifestu v1. Ochrona autorstwa dotyczy oficjalnej ścieżki
przekazania i walidacji artefaktów.

## English operator summary

Run the demo command above to exercise both Polish and English NAS vs. SAN
flows. Accept an exact edited Research revision, import it, then record
separate Research Approval for its claim. Generate and edit a Script proposal
using that current approval, approve its exact revision, and import it into
Script Engine. Both runs preserve simulated AI authorship, human edits and
operator decisions. Script remains pending separate editorial approval.
QA rechecks live provenance. The demo also exercises a false revision
digest, a wrong engine, revocation and changed Research Approval. The import
commands only create local engine runs. The production flag remains false.

## Zakres zmian 030A.3

| Obszar | Pliki |
| --- | --- |
| Pochodzenie, przegląd i demonstracja | `src/ai_proposals/engine.py`, `review.py`, `review_contracts.py`, `handoff.py`, `handoff_demo.py` |
| Silniki i kontrakty | `src/research/engine.py`, `src/research/package.py`, `src/script/engine.py`, `src/script/package.py` |
| Odbiorcy | `src/qa/checks.py`, `src/qa/evidence.py`, `src/pipeline/adapters.py`, `src/pipeline/engine.py` |
| Regresje | `tests/test_ai_provenance_handoff.py` |
| Dokumentacja | `README.md`, `README.pl.md`, `docs/AI_PROPOSAL_INTEGRATION.md`, `docs/AI_PROPOSAL_REVIEW_IMPORT.md`, `docs/AI_PROVENANCE_ENGINE_HANDOFF.md`, `docs/ARCHITECTURE.md`, `docs/PRODUCTION_PIPELINE.md`, `docs/QUALITY_ASSURANCE_ENGINE.md`, `docs/RESEARCH_ENGINE.md`, `docs/ROADMAP.md`, `docs/SCRIPT_PRODUCTION_ENGINE.md`, `docs/SECURITY.md`, `docs/SUBTITLE_ENGINE.md` |

## Weryfikacja 030A.3

- Pełne odkrywanie `unittest` na Windows i Pythonie 3.14.0 zakończyło się
  wynikiem 343/343 (328 bazowych i 15 nowych) przy blokadzie połączeń i DNS
  w procesie testowym. Wymagało lokalnego dostępu do dowiązań NTFS.
  Opcjonalna rzeczywista synteza Piper pozostaje poza standardowym zestawem.
- Demonstracja PL/EN przeszła przy blokadzie gniazd. Wyniki, logi i rejestry
  pozostały w ignorowanym `workspace/`.
- Gramatykę Python 3.13 sprawdzono przez `ast.parse` w 79 plikach bez
  instalacji interpretera. Wszystkie 27 zmienionych plików sprawdzono
  pod kątem UTF-8 bez BOM, LF, białych znaków i zakresu danych publicznych.
  `git diff --check` zakończył się pomyślnie.

## 030A.3-A1 — rewalidacja u odbiorców

| Ustalenie audytu | Punkt kontroli po poprawce |
| --- | --- |
| Subtitle zatwierdzał zapis po cofnięciu akceptacji Script. | Końcowe sprawdzenie plików wywołuje walidator Script, który sprawdza jego żywe zależności i pochodzenie. |
| QA w zakresie wyłącznie Subtitle mogło zapisać pozytywny wynik po cofnięciu decyzji w pośredniej zależności. | QA rejestruje kontrolę Script także przez Subtitle. Rozróżnia niedostępność wymaganej kontroli i potwierdzoną nieaktualność. Zmiana wykryta po pozytywnej inspekcji zatrzymuje zapis. |
| Pipeline uruchamiał Media po cofnięciu akceptacji Research między etapami. | Pipeline sprawdza bieżące pochodzenie wymaganych poprzedników przy przygotowaniu etapu, przed wykonaniem i przed uznaniem wyniku. Ukończone zależne etapy stają się `stale`, a etap bez bieżącego wyniku pozostaje zablokowany przy nieaktualnych zależnościach. |

Odbiorcy ponawiają walidację przez istniejące kontrakty Research i Script.
Przejściowa odmowa dostępu lub zajęty rejestr SQLite oznacza brak podstaw do
kontroli. Taki błąd nie zmienia decyzji operatora. Kontrole działają
w zaufanym workspace i nie synchronizują równoległych operacji na wszystkich
plikach. Po ostatnim odczycie może nastąpić kolejna zmiana. Artefakty
wcześniejszych prób pozostają do diagnostyki i nie odzyskują ważności
przez samo wznowienie pipeline’u.

### Pliki zmienione w 030A.3-A1

| Obszar | Pliki |
| --- | --- |
| Walidacja pochodzenia i dostępność danych | `src/ai_proposals/demo.py`, `src/ai_proposals/engine.py`, `src/ai_proposals/review.py`, `src/ai_proposals/review_contracts.py`, `src/ai_proposals/review_storage.py`, `src/research/package.py`, `src/research/providers.py`, `src/research/validation.py`, `src/script/package.py` |
| Subtitle i QA | `src/subtitles/package.py`, `src/qa/checks.py`, `src/qa/evidence.py` |
| Pipeline | `src/pipeline/adapters.py`, `src/pipeline/engine.py` |
| Regresje | `tests/test_ai_provenance_handoff.py` |
| Dokumentacja | `docs/AI_PROVENANCE_ENGINE_HANDOFF.md`, `docs/PRODUCTION_PIPELINE.md`, `docs/QUALITY_ASSURANCE_ENGINE.md`, `docs/SUBTITLE_ENGINE.md` |

### Weryfikacja 030A.3-A1

- Przed zmianami odtworzono zapis nieaktualnych napisów, wynik
  `WARNING` częściowego QA i uruchomienie Media po cofnięciu decyzji.
  Powtórzenie tych samych prób potwierdziło blokadę zapisu Subtitle
  i QA oraz brak wywołania adaptera Media.
- Pięć nowych regresji potwierdziło też obsługę Script v1 i v2 przy
  pośrednim odczycie Research v3, odróżnienie zajętego rejestru od
  cofniętej decyzji oraz blokadę wznowienia bez `--retry` po utracie
  aktualności. Cofnięcie wstrzyknięte po utrwaleniu Subtitle pozostawiło
  wcześniejsze artefakty i oznaczyło ukończone etapy zależne jako `stale`.
- Pełna regresja na Windows i Pythonie 3.14.0 przeszła **348/348**
  (343 dotychczasowe i pięć nowych) z blokadą połączeń i DNS w procesie
  testowym. Demonstracja NAS vs. SAN PL/EN przeszła z blokadą gniazd.
- `ast.parse` sprawdził gramatykę Python 3.13 w 79 plikach bez instalacji
  interpretera. Wszystkie 32 zmienione pliki łącznie przeszły kontrolę
  UTF-8 bez BOM, LF, białych znaków i zakresu danych publicznych.
  `git diff --check` przeszedł. Logi i artefakty pozostają w ignorowanym
  `workspace/`.

## 030A.3-C — końcowa bramka wykonania i klasyfikacja błędów

- **P1.** Po utrwaleniu `RUNNING` pipeline sprawdza pełną obserwację
  wejść bieżącego etapu, w tym skróty zależności bezpośrednich i pośrednich,
  Research Approval, Script Approval i żywe pochodzenie AI. Wszystkie
  wywołania adapterów wykonawczych przechodzą tę bramkę. Wstępny import
  istniejącego Research odczytuje ścieżkę indeksu, a wywołanie wykonawcze
  następuje po bramce. Wykryta nieaktualność kończy rozpoczętą próbę,
  unieważnia ukończone etapy zależne i zachowuje ich artefakty.
  Odzyskanie po zmianie zależności korzysta z jawnego `--retry`.
- **P3.** Warstwa rejestru klasyfikuje błędy sprawdzania jego pliku i
  operacji SQLite. Błąd systemu plików podczas zapisu pakietu pod
  blokadą wraca do obsługi błędów silnika. Zamknięcie połączenia
  wycofuje niezatwierdzony zapis rejestru. Wcześniejsze pakiety
  pozostają dostępne do walidacji lub diagnostyki.

Bramka zawęża okres między sprawdzeniem zależności a wywołaniem adaptera.
Pliki i SQLite nadal mają osobne granice zapisu. Równoległy zapis może
zmienić zależność po ostatniej kontroli.

Zmienione pliki 030A.3-C

- `src/pipeline/engine.py`
- `src/pipeline/adapters.py`
- `src/ai_proposals/review_storage.py`
- `tests/test_ai_provenance_handoff.py`
- `tests/test_ai_proposal_review.py`
- `tests/test_production_pipeline.py`
- `docs/AI_PROVENANCE_ENGINE_HANDOFF.md`
- `docs/PRODUCTION_PIPELINE.md`

Weryfikacja 030A.3-C

- W niezależnej próbie zmiana Research Approval po trwałym zapisie
  `RUNNING` wywołała adapter Media raz przed poprawką i ani razu po
  poprawce. Po blokadzie wcześniejsze indeksy pozostały bajtowo zgodne.
  Próby A–C z poprzedniego audytu nadal zakończyły się blokadą nieaktualnych
  wejść przy udostępnianiu Subtitle i QA oraz przed Media.
- Symulowane błędy zmiany nazwy katalogu Script były raportowane przed
  poprawką jako awarie rejestru. Po poprawce trafiły do diagnostyki zapisu
  pakietu. Regresje potwierdziły odrębną obsługę odmowy dostępu do rejestru
  i błędu COMMIT, rollback oraz poprawne ponowienie.
- Pełna regresja na Windows i Pythonie 3.14.0 przeszła **353/353**
  (348 dotychczasowych i pięć nowych) z blokadą połączeń i DNS w procesie
  testowym. Demonstracja NAS vs. SAN PL/EN przeszła z blokadą gniazd.
- W 79 plikach sprawdzono gramatykę Python 3.13 przez `ast.parse`.
  Osiem zmienionych plików przeszło kontrolę UTF-8 bez BOM, LF,
  `git diff --check` i przegląd zakresu danych publicznych.
