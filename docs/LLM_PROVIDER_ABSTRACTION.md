# LLM Provider Abstraction MVP

Etap 029 wprowadza tekstowy interfejs do dostawców LLM oraz deterministyczny
Mock Provider. Testowa warstwa działa w pamięci, z biblioteką standardową
Pythona. Demonstracja używa syntetycznych przykładów NAS vs. SAN.

## Przepływ

```mermaid
flowchart LR
    Caller["Jawny klient lub demo"] --> Request["LLM Request v1"]
    Request --> Registry["Odszukaj wskazanego dostawcę"]
    Registry --> Policy["Sprawdź zakres, wrażliwość i możliwości"]
    Policy -->|Dopuszczono| Adapter["Jedno wywołanie LLMProvider"]
    Policy -->|Odmowa| Error["LLM Response v1 z błędem"]
    Adapter --> Check["Sprawdź powiązanie, pochodzenie i limity"]
    Check --> Response["LLM Response v1 z propozycją lub błędem"]
```

`LLMProvider` to protokół z deklaracją `configuration` i metodą
`generate(request) -> LLMResponse`. `ProviderRegistry.register(provider)`
zapamiętuje zwalidowaną konfigurację i metodę. Duplikat identyfikatora,
także z identyczną konfiguracją, powoduje błąd. Deklaracja musi dać się
odczytać bez wykonywania inferencji lub otwierania połączenia. Odczyt
`configuration(provider_id)` dla nieznanego identyfikatora zgłasza
`ContractError`. `execute(request, registry)` wymaga jawnego identyfikatora
dostawcy i modelu. Po dopuszczeniu wywołuje adapter najwyżej raz.

Rejestr synchronizuje sprawdzanie duplikatu, zapis i odczyt wpisu za pomocą
`threading.Lock`. Przy równoczesnej rejestracji tego samego identyfikatora
jedno wywołanie zapisuje parę konfiguracji i metody, a kolejne zgłaszają
`ContractError("duplicate provider_id")`. Odczyt widzi cały zapisany wpis
albo zgłasza brak identyfikatora. Dostęp do atrybutów adaptera i wywołanie
`generate` odbywają się poza blokadą.

Gwarancja dotyczy wątków korzystających z tej samej instancji rejestru
w jednym procesie. Synchronizacja przyszłych agentów między procesami lub
maszynami oraz bezpieczeństwo i współbieżność samego adaptera wymagają
odrębnych mechanizmów.

### Integralność danych na granicy adaptera

Rejestr rekonstruuje i waliduje niezależną kopię konfiguracji przed
zapisem. Publiczny odczyt zwraca kolejną kopię. Zmiany obiektu dostawcy
lub zwróconej deklaracji nie zmieniają zarejestrowanych możliwości.

Dyspozytor przed oceną polityki rekonstruuje i waliduje żądanie, w tym
wiadomości i parametry generowania. Adapter otrzymuje osobną kopię.
Zatwierdzona migawka zachowuje identyfikatory i limity używane do
pomiaru czasu oraz oceny wyniku.

Odpowiedź i wszystkie metryki są rekonstruowane i walidowane przed
zastosowaniem zmierzonego czasu dyspozytora. Wadliwy stan zwraca
`invalid_response` bez treści i szczegółów wyjątku. Odpowiedź dla
klienta ma niezależne metadane. Te gwarancje chronią przed zmianami
przez współdzielone referencje i wadliwym stanem kontraktów. Adaptery
pozostają zaufanym kodem działającym we wspólnym procesie, bez izolacji
od celowo złośliwego kodu. Producent danych powinien przekazać obiekt
o ustalonym stanie na czas kopiowania.

## LLM Request v1

Kontrakty są klasami danych Pythona z `frozen=True` i walidacją przy
tworzeniu. Wersja każdego z trzech głównych kontraktów to liczba całkowita
`schema_version=1`. Konstruktor odrzuca brakujące pola wymagane, pola
nadmiarowe oraz typy wymagające konwersji. Wartości wyliczeniowe przekazuje
się jako elementy odpowiednich klas `StrEnum`. JSON demonstracji jest
formatem prezentacji. MVP udostępnia interfejs Python bez parsera wejścia JSON.

| Pole | Znaczenie i walidacja |
| --- | --- |
| `request_id`, `provider_id`, `model_id` | Od 1 do 64 znaków ASCII. Pierwszy znak to litera lub cyfra. Pozostałe mogą dodatkowo zawierać kropkę, podkreślenie i łącznik. Identyfikatory są porównywane z uwzględnieniem wielkości liter. |
| `purpose` | `research_proposal` lub `script_proposal`. |
| `language` | `pl-PL` lub `en-US`. |
| `messages` | Uporządkowana krotka od 1 do 32 wiadomości z rolą `system`, `user` lub `assistant`, z co najmniej jedną wiadomością `user`. Łącznie do 32 000 znaków treści. |
| `generation` | Opcjonalne parametry. `temperature` od 0 do 2, `top_p` powyżej 0 do 1. Liczby skończone. Każde pole można pominąć. |
| `timeout_ms` | Liczba całkowita od 1 do 60 000 ms. |
| `max_output_chars` | Liczba całkowita od 1 do 16 000 znaków Unicode. Dostawca może deklarować niższy limit. |
| `sensitivity` | `synthetic`, `public`, `internal` lub `restricted`. |
| `execution_scope` | Żądany zakres `offline_test`, `local_inference` lub `cloud_inference`. To deklaracja zamiaru. Dopuszczenie wynika z reguł dyspozytora. |

Treść wiadomości i udanej odpowiedzi musi zawierać niebiałe znaki. Dopuszczone
są drukowalne znaki Unicode oraz tabulator, LF i CR. Liczby całkowite
w kontraktach mają ścisły typ `int`.

## Provider Configuration v1

`provider_id` identyfikuje adapter. `kind` rozróżnia `test`, `local`
i `cloud`. `model_ids`, `languages` i `purposes` zawierają po 1–32
różnych wartości z odpowiednich dziedzin. `requires_network`, `paid`
i `supports_generation_parameters` są wymaganymi wartościami logicznymi.
Typ testowy wymaga `requires_network=false` i `paid=false`. Typ chmurowy
wymaga `requires_network=true`. Typ lokalny może reprezentować bibliotekę
działającą w procesie albo lokalny serwer sieciowy. `max_timeout_ms`
i `max_output_chars` domyślnie przyjmują górne limity kontraktu i mogą je
zawęzić. Konfiguracja nie przyjmuje endpointów, poświadczeń ani dowolnych
opcji specyficznych dla dostawcy.

## LLM Response v1

Odpowiedź wiąże `request_id`, `provider_id` i `model_id` z żądaniem.
`origin` oznacza `simulated` dla wyniku testowego, `dispatcher` dla
błędu warstwy wykonania lub `inference` zarezerwowane dla przyszłych
adapterów. `status=success` zawiera `content`, `finish_reason`
(`stop` lub `length`) i puste `error`. `status=error` zawiera kod
`error` bez treści i bez powodu zakończenia.

`metadata` zawiera niezależne metryki `input_tokens`, `output_tokens`,
`duration_ns` i `cost_micros`. Każda ma `status` i `value`.
`measured` oznacza pomiar, `estimated` szacunek, a `unavailable`
wymaga wartości `null`. Wartości pomiarów i szacunków to nieujemne
liczby całkowite do 2⁶³−1. `cost_micros` jest liczbą milionowych
części jednostki waluty. Jeśli koszt jest dostępny, `cost_currency`
zawiera trzy wielkie litery ASCII. Przy niedostępnym koszcie oba pola
wartości pozostają puste. Symulacja może podać szacunkowe tokeny i
pozostawia koszt niedostępny.

Dyspozytor mierzy monotoniczny czas pojedynczego wywołania adaptera,
także przy błędzie. Odmowa przed wywołaniem ma niedostępny czas.
Mock Provider zwraca deterministyczny wynik. Zmierzony czas dodawany
przez dyspozytor może się różnić między przebiegami.

| Kod | Znaczenie |
| --- | --- |
| `invalid_request` | Model, cel, język lub parametry są poza możliwościami wskazanego dostawcy. Adapter może także zwrócić ten kod dla nieprawidłowego wejścia. |
| `unknown_provider` | Identyfikator nie został zarejestrowany. |
| `policy_denied` | Polityka odrzuciła wykonanie przed wywołaniem adaptera. |
| `limit_exceeded` | Żądanie wykracza poza limity konfiguracji, odpowiedź przekracza `max_output_chars` albo adapter zgłosił przekroczenie limitu. |
| `unavailable` | Adapter zgłosił niedostępność. |
| `timeout` | Adapter zgłosił timeout lub upłynął limit czasu wywołania. |
| `invalid_response` | Nieprawidłowy kontrakt, pochodzenie, powiązanie identyfikatorów lub użycie kodu zarezerwowanego dla dyspozytora. |
| `execution_failed` | Pozostałe błędy wykonania. |

Nieprawidłowy obiekt żądania powoduje `ContractError` przed wykonaniem.
Komunikat walidacji wskazuje pole. Dyspozytor nie przekazuje wyjątków
dostawcy ani częściowego wyniku w błędach.

## Polityka wykonania i granice

Dopuszczenie wymaga jednocześnie `offline_test`, `synthetic`, dostawcy
testowego i deklaracji braku połączeń oraz opłat. Deklaracja wrażliwości
pochodzi od zaufanego klienta. Klient odpowiada za poprawne sklasyfikowanie
danych. Rejestr jest granicą zaufania dla kodu Pythona w tym samym procesie.
Do rejestru dopuszcza się sprawdzone adaptery. Deklaracja możliwości i
polityka nie zapewniają izolacji systemowej niezaufanych wtyczek.

Dyspozytor odrzuca spóźnioną odpowiedź po powrocie z funkcji. Synchroniczny
pomiar nie przerywa zablokowanego adaptera. Przyszłe użycie rzeczywistej
inferencji wymaga osobnej autoryzacji oraz mechanizmu timeoutu i anulowania
w transporcie lub izolowanym procesie. Operacja płatna wymaga osobnej zgody
i mechanizmów egzekwowania limitów u dostawcy. Polityka MVP odmawia
działań sieciowych, rzeczywistej inferencji i operacji płatnych nawet po
ich zadeklarowaniu w żądaniu. Dyspozytor nie wykonuje ponowień, zmiany
modelu ani przejścia do chmury.

Kod nie odczytuje sekretów i nie prowadzi logów promptów ani odpowiedzi.
Przyszłe poświadczenia powinny być pobierane poza repozytorium z
zatwierdzonego magazynu sekretów. Treść wiadomości i wyników wyłączono z
`repr`. Jawna serializacja zawiera treść, więc wymaga kontroli odbiorcy.
Demonstracja wypisuje wyłącznie przygotowane dane syntetyczne.

## Demonstracja PL i EN

```powershell
python -B -m src.llm.demo
python -B -m src.llm.demo --scenario missing_usage
python -B -m src.llm.demo --scenario invalid_result
```

CLI zwraca JSON z `simulation: true`, nazwą scenariusza i czterema
odpowiedziami dla propozycji badawczej i scenariuszowej w obu językach.
W scenariuszach błędów kod jest w polu `error` każdej odpowiedzi.
Kod wyjścia 0 oznacza poprawne ukończenie demonstracji, również
w zamierzonym scenariuszu błędu adaptera. Dostępne scenariusze obejmują
`success`, `invalid_result` (błędny identyfikator modelu),
`unavailable`, `timeout`, `limit`, `missing_usage` i `execution_error`.
Szacunki tokenów w scenariuszu domyślnym pochodzą z liczby słów w
fixture. Demonstracja używa standardowego wyjścia i nie tworzy pakietów
ani decyzji.

## Punkty integracji

Przyszły klient Research lub Script może wywołać `execute(request, registry)`
poza przebiegiem produkcyjnym. Powinien zachować pochodzenie i powiązanie z
żądaniem, przekształcić tekst do osobnego szkicu oraz sprawdzić wynik
walidatorem odpowiedniego silnika. Propozycje Research wymagają dowodów
z istniejącego `SourceProvider`, weryfikacji cytatów i Research Approval.
Propozycje Script przechodzą walidację scen, powiązanie z zatwierdzonymi
twierdzeniami i Script Approval. Decyzję końcową podejmuje właściciel.
Production Pipeline korzysta z siedmiu dotychczasowych kontraktów i
raportuje `production_handoff_allowed: false`.

Proponowany etap 030 to osobny przepływ szkicu Research lub Script na
danych syntetycznych, z utrwaleniem pochodzenia i testami odrzucania
błędnych propozycji przez istniejące walidatory. Osobne etapy obejmą
rzeczywisty lokalny serwer inferencji, Hybrid Model Routing, OpenBot,
pozyskiwanie dokumentów i RAG.

## Zakres zmian i kontrola jakości

- `src/llm/contracts.py` definiuje kontrakty, a `src/llm/provider.py`
  zawiera protokół, rejestr i kontrolę wykonania.
- `src/llm/mock.py` i `src/llm/demo.py` zawierają adapter testowy i
  dwujęzyczną demonstrację. `tests/test_llm_provider.py` testuje kontrakty,
  odmowę przed wykonaniem, scenariusze offline i izolację demonstracji.
- Dokumentacja obejmuje ten plik, `README.md`, `README.pl.md`,
  `docs/ARCHITECTURE.md`, `docs/ROADMAP.md` i `docs/SECURITY.md`.

```powershell
python -B -m unittest discover -s tests -p test_llm_provider.py -v
python -B -m unittest discover -s tests -q
```

Na Windows z Pythonem 3.14.0, Pillow 13.0.0 i lokalnymi FFmpeg oraz
FFprobe 9.1 przeszło 19 testów LLM i pełna regresja 263 testów
(244 bazowe i 19 nowych). Pełny przebieg wykonano poza sandboxem, ponieważ
sandbox Windows blokował tworzenie tymczasowych dowiązań w istniejących
testach. Test pipeline’u PL/EN potwierdził `production_handoff_allowed: false`.
Sprawdzono gramatykę Python 3.13 w 66 plikach bez instalowania interpretera,
`git diff --check`, końce linii LF i wzorce sekretów, prywatnych ścieżek
oraz adresów w nowych i zmienionych danych.

Poprawka po audycie 029A obejmuje `src/llm/provider.py`,
`tests/test_llm_provider.py` i ten dokument. Przed poprawką kontrolowane
zatrzymanie dwóch wątków po sprawdzeniu duplikatu pozwoliło obu zgłosić
sukces i nadpisać jeden wpis. Po poprawce testy obejmują konflikt wpisów
o różnych konfiguracjach, zachowanie zwycięskiej pary oraz rejestrację
różnych identyfikatorów z odczytami z kodu adaptera. Oba testy używają
barier z ograniczonym czasem oczekiwania.

Na Pythonie 3.14.0 przeszło 21 testów LLM i pełna regresja 265 testów.
Pełny przebieg wykonano poza sandboxem Windows ze względu na wymagane
dowiązania testowe. Sprawdzono również demonstrację offline, gramatykę
Python 3.13 w 66 plikach oraz LF, `git diff --check` i wzorce danych
prywatnych w zakresie wszystkich 11 plików etapu 029.

Poprawka po Code Review 029B obejmuje `src/llm/contracts.py`,
`src/llm/provider.py`, `tests/test_llm_provider.py`, `docs/SECURITY.md`
i ten dokument. Przed poprawką odtworzenie stanu żądania mogło zmienić
powiązanie odpowiedzi, a zmiana obiektu dostawcy wpływała na rejestr.
Zmieniona wersja odpowiedzi powodowała wyjątek poza granicą obsługi
błędów, a ujemna metryka mogła przejść walidację. Regresje sprawdzają
kopie na granicach, niezmienność zatwierdzonych limitów oraz odrzucanie
wadliwych wersji, stanów, identyfikatorów i metryk.

Na Pythonie 3.14.0 przeszło 29 testów LLM i pełna regresja 273 testów
(265 bazowych i 8 nowych). Oba testy współbieżności przeszły po 25
powtórzeń. Demonstracja PL/EN działała z zablokowanymi gniazdami i DNS.
Sprawdzono gramatykę Python 3.13 w 66 plikach oraz LF,
`git diff --check` i wzorce danych prywatnych w pięciu zmienionych plikach.
