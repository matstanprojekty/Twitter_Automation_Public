# Research Engine MVP

Research Engine zapisuje brief, lokalne materiały źródłowe i twierdzenia
powiązane z pytaniami badawczymi. Działa offline w Pythonie 3.13 i 3.14
przy użyciu biblioteki standardowej.

## Uruchomienie

```powershell
python -m src.research.demo
python -m src.research.engine moj-research.json --workspace workspace
python -m unittest discover -s tests -p test_research_engine.py -v
```

Własny manifest i pliki `.txt` umieść w `workspace/input/` lub w jego
podkatalogach. Argument CLI i wszystkie `local_path` odnoszą się do
`workspace/input/`. Przygotuj sumę SHA-256 z oryginalnych bajtów każdego
pliku. W PowerShell można użyć `(Get-FileHash -Algorithm SHA256 <plik>).Hash.ToLowerInvariant()`.

Demonstracja kopiuje wersjonowane dane do osobnego katalogu wejściowego
i wypisuje ścieżkę indeksu. Szablon [nas-san.json](../templates/research/nas-san.json)
jest kompletnym przykładem manifestu.

## Research Manifest v1

Wszystkie pola z tabeli i opisów obiektów są wymagane. Wartość `null` jest
dozwolona w miejscach wymienionych poniżej. Walidator odrzuca zduplikowane
nazwy pól, pola nadmiarowe i niezgodne typy. Maksymalna wielkość manifestu
to 256 KiB, a głębokość JSON wynosi osiem poziomów. Identyfikatory mają
1–64 znaki ASCII, zaczynają się literą lub cyfrą i mogą zawierać także
`_` oraz `-`. Odwołania zachowują wielkość liter, a identyfikatory
w obrębie rejestru są unikalne także po jej pominięciu.

| Pole | Kontrakt |
| --- | --- |
| `schema_version` | Liczba całkowita `1`. |
| `project_id` | Identyfikator projektu. |
| `topic`, `educational_goal`, `audience` | Tekst do 1000 znaków w każdym polu. |
| `target_languages` | Od jednego do trzech różnych kodów spośród `pl-PL`, `en-US`, `en-GB`. |
| `research_questions` | Od 1 do 32 obiektów `question_id`, `text`. Tekst pytania do 1000 znaków. |
| `scope` | `include` od 1 do 32 pozycji i `exclude` od 0 do 32 pozycji. Każda pozycja do 500 znaków. |
| `sources` | Od 0 do 32 rekordów źródeł. |
| `claims` | Od 0 do 128 rekordów twierdzeń. |
| `reporting` | `language` z zestawu języków docelowych oraz `requirements` od 0 do 16 pozycji, do 500 znaków każda. Preferencje przechodzą do pakietu jako dane dla odbiorcy. Format zautomatyzowanego raportu technicznego pozostaje stały. |

### Rekord źródła

| Pole | Kontrakt |
| --- | --- |
| `source_id`, `title`, `author` | Identyfikator oraz tytuł i autor lub organizacja do 240 znaków. Nieznany autor ma wartość `null`. |
| `source_type` | `article`, `documentation`, `book`, `standard`, `notes` lub `other`. |
| `language` | Znacznik językowy do 35 znaków, składnia literowego kodu i opcjonalnych podtagów. Może różnić się od języków docelowych. |
| `url` | `null` lub metadane HTTP(S) do 2048 znaków, bez danych logowania, parametrów zapytania i fragmentu. |
| `published_on`, `acquired_on` | Daty kalendarzowe `YYYY-MM-DD`. Nieznana data publikacji ma wartość `null`. |
| `local_path`, `sha256` | Względna ścieżka `.txt` z separatorami `/` i SHA-256 w postaci 64 małych cyfr szesnastkowych. Ścieżka ma do 240 znaków i 12 segmentów, do 100 znaków na segment. |
| `rights`, `provenance` | Opis praw do 1000 znaków lub `null`. Pochodzenie zawiera `kind` równy `user_supplied` albo `demonstration` i `description` do 1000 znaków. |
| `metadata_review` | `null` lub udokumentowana ocena zawierająca `reviewer` do 160 znaków, `date` w formacie `YYYY-MM-DD` i `rationale` do 2000 znaków. W pakiecie `metadata_status` przyjmuje odpowiednio `declared` lub `reviewed`. Nieznane pola zachowują wartość `null`. |

Każde źródło ma limit 1 MiB, a wszystkie źródła w jednym przebiegu razem
8 MiB. Pliki tekstowe i manifest muszą być poprawnym UTF-8 bez BOM.
Pliki źródłowe muszą zawierać co najmniej jeden bajt. Znaki sterujące ASCII
poza tabulatorem i znakami końca wiersza są odrzucane.

### Rekord twierdzenia i dowodu

| Pole | Kontrakt |
| --- | --- |
| `claim_id`, `text`, `question_id` | Identyfikator, treść do 2000 znaków i identyfikator istniejącego pytania. |
| `source_ids` | Od 0 do 32 identyfikatorów źródeł z manifestu, bez powtórzeń. |
| `evidence` | Od 0 do 16 obiektów `source_id`, `start`, `end`, `quote`. Źródło musi znajdować się w `source_ids`. Każdy zakres jest unikalny w obrębie twierdzenia. |
| `assessment` | `null` lub udokumentowana ocena człowieka z tymi samymi polami co `metadata_review` oraz `verdict` równym `verified`, `refuted` lub `inconclusive`. Dwa rozstrzygające statusy wymagają cytatów dla wszystkich powiązanych źródeł. |
| `notes`, `discrepancies` | Po 0–16 opisów, do 1000 znaków każdy. Flaga rozbieżności wynika z niepustej listy `discrepancies`. |

Zakres `[start, end)` liczy punkty kodowe Unicode od zera w całym
zdekodowanym tekście i zachowuje oryginalne końce wierszy. `quote` ma od
1 do 4096 znaków i musi dokładnie odpowiadać zakresowi. `evidence_status`
w rejestrze oznacza `missing` bez cytatów, `partial` gdy cytatów zabrakło
dla części wskazanych źródeł lub `available` gdy każde ma cytat.
`verification_status` przyjmuje `unverified` przy braku oceny albo
odzwierciedla jawnie dostarczony `verdict`. Użytkownik odpowiada za
autentyczność dostarczonej oceny. Cytat potwierdza zgodność z lokalną kopią.

## Research Package v2 i przekazanie

Research Package v2 pozostaje formatem przebiegów z natywnego manifestu.
Jawny import Reviewed Import Package tworzy Research Package v3, zachowuje
pochodzenie AI i rozpoczyna z twierdzeniami `unverified` oraz bez decyzji
Research Approval. Metadane i bajty źródeł są przypięte do zwalidowanego
pakietu wejściowego. [Research Package v3 i komenda importu](AI_PROVENANCE_ENGINE_HANDOFF.md)

1. Silnik rezerwuje katalog UUID4 w `processing/` i waliduje manifest.
2. Dostawca lokalny odczytuje ograniczone rozmiarem źródła. Rejestr sprawdza
   SHA-256, kodowanie i zapisuje kopie źródeł. Rejestr twierdzeń sprawdza
   zakresy i buduje listę kwestii do ręcznej oceny.
3. Silnik zapisuje komplet artefaktów w katalogu przetwarzania. Po walidacji
   przenosi przygotowane katalogi do `output/<run_id>/` i `review/<run_id>/`,
   następnie udostępnia indeks przez zmianę nazwy katalogu przygotowanego
   indeksu na `input/research/<run_id>/`.

Każdy z sześciu niezmiennych plików JSON przebiegu ma `schema_version: 2`
i ten sam `run_id`. Manifest wejściowy pozostaje w wersji 1. Pakiety
wygenerowane wcześniej jako v1 wymagają nowego przebiegu z tego samego
manifestu przed użyciem przez odbiorcę v2.

Indeks `input/research/<run_id>/research-index.json` wskazuje pakiet
względem katalogu głównego workspace. Odwołania w pakiecie i ścieżki kopii
`snapshot` są względne wobec katalogu pakietu. Brak indeksu oznacza brak
przekazania. Indeks i pakiet przechowują `technical_status: passed`,
`handoff_status: ready_for_review` i `review_status: pending_manual_review`.
Kolejka przeglądu dokumentuje stan w chwili wytworzenia pakietu.

| Plik | Zawartość |
| --- | --- |
| `research-package.json` | Brief, pytania, zakres, wymagania raportowania, odnośniki do rejestrów i raportu, ograniczenia, lista `manual_review` i `purpose`. |
| `sources.json` | Lista `sources` z metadanymi, sumą kontrolną, rozmiarem, oceną metadanych i ścieżką `snapshot` do kopii bajtowej w `snapshots/`. |
| `claims.json` | Lista `claims` z twierdzeniami, pytaniami, źródłami, cytatami, statusem dowodów, oceną i rozbieżnościami. |
| `technical-report.json` | Status przebiegu, liczniki pytań, źródeł i bajtów, twierdzeń, dowodów oraz kwestii do przeglądu. |
| `review/<run_id>/review.json` | Lokalna kolejka przeglądu dla właściciela z odnośnikiem do pakietu i listą kwestii. |
| `input/research/<run_id>/research-index.json` | Odnośnik do pakietu, statusy techniczne i przekazania oraz mapa `sha256` pozostałych pięciu plików JSON. |

`manual_review` zawiera kody i identyfikatory rekordów do odczytu.
Kody obejmują `no_claims`, `metadata_review_required`, `rights_unknown`,
`evidence_missing`, `evidence_partial`, `assessment_required` oraz
`declared_discrepancy`. Brak źródeł lub twierdzeń jest dopuszczalny
podczas wstępnego opracowania tematu. Zadeklarowane, błędne powiązanie
zatrzymuje przebieg.

### Walidacja integralności odczytu

`src.research.package.validate_package(workspace, run_id)` sprawdza kanoniczne
położenie indeksu i pozostałych artefaktów w obrębie workspace. Odrzuca
brakujące pliki, nieobsługiwane wersje, niezgodne identyfikatory i niewłaściwe
statusy. Przelicza SHA-256 z dokładnych zapisanych bajtów pakietu, rejestrów,
raportu technicznego i kolejki. Sprawdza kopie według sum z rejestru źródeł,
ponownie waliduje strukturę, referencje oraz zgodność cytatów z kopiami.
Sprawdza także decyzje zapisane dla danego przebiegu. Niespójność skutkuje
błędem `ResearchError`.

Kierunek zależności sum to indeks → pięć artefaktów JSON, rejestr źródeł →
kopie. Suma całego indeksu wiąże późniejszą decyzję z kompletem artefaktów.
Pakiet i indeks zamyka się przed zapisaniem jakiejkolwiek decyzji. Żaden
z tych plików nie przechowuje sumy samego siebie ani sum zmiennych decyzji.

### Research Approval v1

Proces obejmuje Research Manifest → Research Engine → Research Package →
walidację integralności → ręczną decyzję → przyszły Script Production Engine.
Poprawność techniczna oznacza spełnienie kontraktów danych i zgodność cytatów
z przechowywaną kopią. `verification_status` odzwierciedla deklarowaną ocenę
merytoryczną z manifestu albo `unverified`. Prawdziwość twierdzenia pozostaje
przedmiotem przeglądu człowieka. O użyciu materiału rozstrzyga osobna decyzja
właściciela.

Każde twierdzenie zaczyna ze statusem `pending`. Operator świadomie zapisuje
`approved` albo `rejected` w `review/<run_id>/approvals/claim-<claim_id>.json`.
Rekord ma `schema_version: 1`, `run_id`, `claim_id`, `bundle_sha256` (sumę
przejrzanego indeksu), `purpose`, deklarowane `reviewer`, `decision`,
`date` w formacie `YYYY-MM-DD` i `rationale`. Ponowny poprawny zapis
zastępuje decyzję dla tego twierdzenia. Tożsamość w rekordzie jest deklarowana.
SHA-256 służy wykrywaniu zmian. Wiarygodność decyzji opiera się na
uprawnieniach zapisu w zaufanym workspace.

Zapis wymaga zgodnej sumy przejrzanego indeksu i aktualnego pakietu. Zmiana
twierdzenia, źródła, rejestru lub innego artefaktu objętego indeksem powoduje
błąd integralności albo nieaktualność wcześniejszej decyzji. Nowy przebieg
ma własny `run_id` i wymaga własnych decyzji. Przy błędzie walidacji odbiorca
wstrzymuje użycie pakietu.

Ocena merytoryczna pochodzi z manifestu. Stan `pending` oznacza brak decyzji
operatora, `approved` oznacza jego zgodę na zadeklarowany cel, a `rejected`
oznacza odmowę. Każde `approved` wymaga pełnych dowodów
(`evidence_status: available`) i pustej listy `discrepancies`.

| `verification_status` | Znaczenie | Dopuszczalny stan decyzji |
| --- | --- | --- |
| `unverified` | Brak deklarowanej oceny merytorycznej. | `pending`, `rejected` lub `approved` po spełnieniu warunków. |
| `verified` | Oceniający potwierdził twierdzenie. | `pending`, `rejected` lub `approved` po spełnieniu warunków. |
| `inconclusive` | Ocena merytoryczna pozostaje nierozstrzygająca. | `pending`, `rejected` lub `approved` po spełnieniu warunków. |
| `refuted` | Oceniający obalił twierdzenie. | `pending` lub `rejected`. |

Aby dopuścić wcześniej obalone twierdzenie, skoryguj treść lub ocenę w
manifeście, wygeneruj nowy pakiet i zapisz decyzję dla jego sumy indeksu.
Walidator odrzuca pakiet zawierający wcześniejszy rekord `approved` dla
twierdzenia `refuted`. Wstrzymaj użycie takiego pakietu i przygotuj nowy
przebieg z poprawionym manifestem.

Pakiet z choć jednym źródłem demonstracyjnym ma `purpose: demonstration`
i pozwala zapisywać wyłącznie decyzje demonstracyjne. Odbiorca waliduje
pakiet przy każdym ponownym pobraniu danych, odczytuje `approval_statuses`
i wybiera twierdzenia produkcyjne przez `approved_for_production`.

Przykład zapisu decyzji po obejrzeniu pakietu demonstracyjnego

```powershell
$index = python -m src.research.demo
$run = Split-Path -Leaf (Split-Path -Parent $index)
$digest = (Get-FileHash -LiteralPath $index -Algorithm SHA256).Hash.ToLowerInvariant()
# Przed zapisaniem decyzji przejrzyj pakiet i powiązane dowody.
python -m src.research.approval $run access-model `
  --bundle-sha256 $digest --purpose demonstration --decision approved `
  --reviewer "Operator lokalny" --rationale "Przejrzano twierdzenie i cytaty demonstracyjne."
```

### Zweryfikowany odczyt i kopie robocze

`validate_package` zwraca niemutowalny stan danych i decyzji z chwili odczytu.
Zagnieżdżone obiekty są mapowaniami tylko do odczytu, a kolekcje sekwencyjne
są krotkami. Dotyczy to również dowodów, metadanych źródeł i rekordów
zwróconych przez `approved_for_production`. `bundle_sha256` identyfikuje
wersję pakietu, dla której odczytano decyzje.

Przyszły Script Production Engine wybiera twierdzenia z
`approved_for_production` i przygotowuje dane robocze przez
`package.claim_working_copy(claim_id)`. Ta niezależna kopia składa się ze
zwykłych typów zgodnych z `json.dumps`. Zawiera treść, cytaty i powiązania
twierdzenia, bez werdyktu, decyzji, statusów walidacji i sumy pakietu. Jej
edycja nie zmienia zweryfikowanego odczytu. Do lokalnego lub chmurowego LLM
przekazuj wyłącznie potrzebne fragmenty jako niezaufane dane po spełnieniu
warunków opisanych w sekcji bezpieczeństwa.

### Obsługa awarii zapisu

Zapisuj decyzje dla tego samego twierdzenia kolejno. Pomyślna atomowa
podmiana ustala aktualny rekord. Gdy zapis się nie powiedzie, CLI kończy
się z kodem 1. Poprzedni poprawny rekord pozostaje dostępny, o ile inny
proces nie zastąpił go niezależnie. Po konflikcie lub awarii ponownie
zwaliduj pakiet i odczytaj aktualny status przed podjęciem kolejnej
decyzji. Polecenie nie ponawia zapisu automatycznie.

Błąd daje kod wyjścia 1 i raport z etapem i kodem błędu w
`processing/<run_id>/technical-report.json`, jeśli zapis jest możliwy.
Raport i pozostałe pliki JSON są zapisywane do plików tymczasowych obok
celu. Po zamknięciu pliku następuje atomowa zmiana nazwy. Obsłużona awaria
usuwa plik tymczasowy, a nieudana aktualizacja zachowuje poprzednią
poprawną wersję. Nagłe przerwanie procesu może zostawić osierocony plik
tymczasowy. Można go usunąć po potwierdzeniu, że zapis już nie trwa.
Przerwany przebieg może zostawić dane w katalogu przetwarzania lub kompletne
dane aktualnego przebiegu w `output/` lub `review/` bez indeksu.
Poprzednie przebiegi mają odrębne katalogi. Walidacja i treść wyników są
deterministyczne dla tych samych wejść poza identyfikatorem, ścieżkami
przebiegu i zależnymi od nich sumami artefaktów. Zmiany nazw zapewniają
atomową widoczność na tym samym woluminie. Silnik nie wymusza synchronizacji
danych i katalogów na dysk, więc trwałość przy utracie zasilania zależy
od systemu plików.

## Bezpieczeństwo i dalsza integracja

Używaj zaufanego katalogu roboczego na lokalnym dysku. Kontroluj uprawnienia
zapisu w workspace i odpowiednich katalogach nadrzędnych. Względne nazwy
wykluczają wyjście poza katalog i składnię urządzeń Windows. Silnik odrzuca
dowiązania symboliczne, punkty połączenia i pliki z wieloma dowiązaniami.
Kontrola ścieżek zakłada, że inny niezaufany proces nie modyfikuje
równolegle drzewa katalogów. Raport techniczny i komunikaty o błędach
pomijają treść plików, adresy URL, ścieżki z manifestu i wyjątki systemowe.
Rejestry i kopie źródeł celowo zachowują treść, dlatego wymagają lokalnej
kontroli dostępu. [Zasady bezpieczeństwa](SECURITY.md)

`SourceProvider` ma jeden kontrakt odczytu oryginalnych bajtów z limitem.
Dostawcy dokumentów i wyszukiwania mogą później dostarczać tekst razem z
jawnym pochodzeniem. Propozycje LLM należy obsłużyć w osobnym interfejsie
analitycznym, z użyciem tego samego walidatora. Pierwszą próbę zaplanowano
z lokalnym dostawcą inferencji przez uwierzytelniony interfejs API.
Routing lokalny lub chmurowy powinien uwzględniać zgodę, poufność i koszt.

Przed włączeniem analizy modelowej przekazuj tylko potrzebne fragmenty
oznaczone jako niezaufane dane. Ogranicz rozmiar kontekstu i odpowiedzi,
wyłącz dostęp do narzędzi, sekretów i sieci, sprawdzaj odpowiedzi schematem,
a cytaty porównuj znak po znaku z kopią źródła. Przetestuj źródła z
fałszywymi poleceniami i żądaniami ujawnienia danych. RAG powinien zwracać
identyfikatory i zakresy źródeł, a OpenBot korzystać z lokalnego indeksu
i punktów akceptacji. Archiwizację na NAS należy wdrożyć jako osobny etap.
[Plan integracji](ROADMAP.md)

## Wynik demonstracji i kontrola jakości

Pakiet NAS vs. SAN obejmuje trzy pytania, dwa lokalne źródła demonstracyjne,
sześć twierdzeń i siedem dopasowanych cytatów. Obejmuje model dostępu
plikowego i blokowego, SMB, NFS, Fibre Channel, iSCSI, LUN i przykładowe
zastosowania. Wszystkie twierdzenia mają status `unverified`. Osiem
pozycji w kolejce przeglądu dotyczy metadanych dwóch źródeł i sześciu
twierdzeń. Materiały przygotowano na potrzeby przykładu projektu.

Dodano moduły w `src/research/`, dane demonstracyjne w `templates/research/`,
testy w `tests/test_research_engine.py` i ten kontrakt. Zaktualizowano
`README.md`, `ARCHITECTURE.md`, `ROADMAP.md` oraz `SECURITY.md`.

Na Pythonie 3.13.14 i 3.14.0 przeszły wszystkie 83 testy podstawowe i 27
z 28 testów Research Engine. Testy ElevenLabs używały mocków HTTP, a audyt
nie zarejestrował prób połączenia. W obu środowiskach test integracyjny
dowiązania symbolicznego pominięto z powodu braku uprawnienia Windows.
Przeszły testy wykrywania dowiązania symbolicznego na podstawie metadanych
oraz testy na rzeczywistych punktach połączeń i dowiązaniach twardych.

`git diff --check` oraz kontrola nowych plików przez
`git diff --no-index --check` przeszły bez błędów.

Audyt przed przekazaniem gałęzi potwierdził wyniki na obu interpreterach
i objął cztery dodatkowe testy syntezy Piper w każdym środowisku. Przeszły
wszystkie próby Piper na wcześniej zainstalowanych modelach PL i EN.
W demonstracji porównano identyfikatory sześciu plików JSON, dwie sumy
kontrolne SHA-256 i siedem cytatów. Dziesięć prób awarii zapisu oraz
przenoszenia katalogów zakończyło się bez udostępnienia nowego indeksu
i z zachowaniem wcześniejszego pakietu.

### Kontrola zmian 023B

Zmieniono generator pakietu, demonstrację, kontrolę workspace i zapis
raportów. Dodano moduły `src.research.package` i `src.research.approval`,
18 regresji w `tests/test_research_hardening.py` i sprawdzenie wersji v2
w dotychczasowym teście demonstracji. Zaktualizowano też README, architekturę,
zasady bezpieczeństwa i plan prac.

Na Pythonie 3.13.14 i 3.14.0 wykonano po 83 testy podstawowe, 28
dotychczasowych testów Research Engine, 18 nowych regresji oraz cztery
próby lokalnej syntezy Piper. Na każdym interpreterze zaliczono 132 testy.
Pominięto jeden test rzeczywistego symlinku z powodu uprawnień Windows.
Sprawdzono rzeczywiste junctions i dowiązania twarde oraz osiem równoległych
przebiegów researchu w jednej przestrzeni roboczej.

Próby częściowego zapisu raportów i nieudanej podmiany potwierdziły brak
nowego indeksu, sprzątanie plików tymczasowych po obsłużonej awarii
i zachowanie wcześniejszych danych. Polecenia demonstracyjne zapisały
decyzję lokalną, pozostawiając listę twierdzeń dopuszczonych produkcyjnie
pustą. Testy ElevenLabs używały mocków HTTP. Audyt procesu testowego
zarejestrował zero prób połączenia. `git diff --check` i kontrola białych
znaków nowych plików przeszły bez błędów.

### Kontrola zmian 023E

W module pakietu dodano warunek dopuszczenia dla oceny refuted, niemutowalny
odczyt i kopię roboczą twierdzenia. CLI akceptacji kieruje operatora do
ponownej walidacji po błędzie zapisu. Rozszerzono testy hardeningu o 10
regresji, w tym dwa deterministyczne scenariusze konfliktu. Wersje kontraktów
Manifest v1, Package v2 i Approval v1 zachowano.

Na Pythonie 3.13.14 i 3.14.0 zaliczono po 142 testy: 83 podstawowe,
27 Research Engine, 18 wcześniejszych regresji, 10 nowych oraz 4 lokalne
próby Piper. Na każdym interpreterze pominięto test rzeczywistego symlinka
ze względu na uprawnienia Windows. Próby junctions i dowiązań twardych
przeszły. W procesach testowych zarejestrowano zero prób połączenia.
