# AI Proposal Review & Import MVP (030A.2)

Etap obsługuje ręczny przegląd symulowanych szkiców Research i Script
w językach `pl-PL` i `en-US`. Rejestruje edycje i decyzje operatora,
a z bieżącej zaakceptowanej rewizji tworzy lokalny pakiet do jawnego importu.
Akceptacja dotyczy treści szkicu. Research Approval, Script Approval
i końcowa decyzja właściciela mają własne bramki. Wszystkie artefakty 030A.2
zachowują `production_handoff_allowed: false`.

## Kontrakty v1

| Dokument | Zawartość |
| --- | --- |
| AI Proposal Revision v1 | `schema_version`, `proposal`, `revision_id`, `revision_number`, `parent_revision_id`, `content`, `content_sha256`, `dependencies`, `edit` i `changed_fields`. Rewizja 1 zachowuje treść symulowanej odpowiedzi. Każdy zapis zmienionej treści tworzy rewizję z nowym identyfikatorem i następnym numerem. |
| AI Proposal Review v1 | `schema_version`, bieżąca `revision`, historyczna `decision` tej rewizji lub `null`, wyliczony `status` i `stale_reason` lub `null`. Odpowiedzi API i CLI dodają zewnętrzne `state_sha256`, używane przy jawnych operacjach zapisu. |
| Reviewed Import Package v1 | `schema_version`, `format: reviewed_import_package`, `state_sha256`, kompletna `revision` i `decision`, `review_status`, `purpose`, `authorship` oraz `production_handoff_allowed`. Dane importowe są w `revision.content` w formacie propozycji. Pełna historia edycji jest dostępna przez `history`. |

`proposal` wiąże identyfikator oryginału, SHA-256 jego dokładnych bajtów,
rodzaj, projekt, język, przeznaczenie, autorstwo i pochodzenie AI
(dostawca, model, `origin: simulated`). Pola te pochodzą ze zwalidowanego
pakietu 030A. Operator edytuje wyłącznie `content` w formacie Research
Proposal albo Script Proposal. `changed_fields` to uporządkowana lista
kluczy najwyższego poziomu, których wartości JSON się zmieniły. Dla Research
zmiana jednego twierdzenia wskazuje pole `claims`. Dokładne różnice można
ustalić przez porównanie pełnych rewizji wskazanych przez `parent_revision_id`.

`dependencies` przechowuje identyfikator przebiegu, wersję Research Package,
SHA-256 indeksu, identyfikatory, ścieżki i SHA-256 kopii źródeł oraz wersje
i sumy aktualnych Research Approval. Rejestr wiąże wszystkie decyzje
z użytego pakietu Research, również dotyczące twierdzeń spoza szkicu.
Zmiana takiej decyzji także wymaga nowej propozycji i oceny.

Decyzja v1 zawiera osobny `decision_id`, dokładne `revision_id`,
`content_sha256`, kopię `dependencies`, `decision` (`approved`
lub `rejected`), `action` (`approve`, `reject` albo `revoke`)
i rekord `operator` z polami `operator_id`, `date` (RRRR-MM-DD),
`rationale`, `simulated`. Ten sam rekord opisuje edycję. Deklarowana
tożsamość opiera się na kontroli dostępu do zaufanego lokalnego workspace.
Kod adaptera działa w granicy zaufania 029. Przepływ danych adaptera
przyjmuje wyłącznie treść szkicu, a zapis decyzji ma osobne wejście
operatora.

Kontrakty mają zamknięte zestawy pól, całkowitą wersję 1, jawne typy i
wartości, walidację pochodzenia oraz sprawdzenie powiązań w historii.
Parser odrzuca zduplikowane klucze, liczby niecałkowite i przekroczenie
limitów JSON (1 MiB, głębokość 8). Wewnętrzny manifest służący
walidacji domenowej podlega limitowi wejściowemu silnika (256 KiB).
Sumy treści i Research Approval obejmują kanoniczny JSON z uporządkowanymi
kluczami, kodowaniem ASCII i zwartymi separatorami. Suma oryginalnego
pakietu i sumy plików źródłowych obejmują surowe bajty.

## Stany i przejścia

| Stan bieżący | Operacja | Stan po operacji |
| --- | --- | --- |
| Brak rejestru | Jawne `register` poprawnego oryginału | `pending_manual_review` w rewizji 1 |
| `pending_manual_review` | `approve` dla dokładnego identyfikatora, sumy treści i aktualnego stanu | `approved` |
| `pending_manual_review` | `reject` z tym samym powiązaniem | `rejected` |
| `approved` | `revoke` dla zatwierdzonej rewizji | `rejected`, z nową decyzją i akcją `revoke` |
| `pending_manual_review`, `approved`, `rejected` | Zapis faktycznej, poprawnej edycji z aktualnym tokenem | `pending_manual_review` nowej rewizji |
| `pending_manual_review`, `approved`, `rejected` | Wykrycie zmiany lub utraty oryginału albo zależności | `stale`, z zachowaniem ostatniej decyzji w historii |
| `stale` | Odczyt lub kolejna operacja dla tego identyfikatora | Stan pozostaje `stale`. Dalszy przegląd wymaga nowej propozycji. |

Przywrócenie dawnych bajtów jako nowej rewizji nadal wymaga nowej decyzji.
Zapis odrzucenia lub akceptacji dla starszej rewizji jest blokowany.
Operacje zapisu porównują `state_sha256` pod blokadą transakcji.
Stan `stale` odróżnia nadal zachowaną decyzję historyczną od jej aktualnej
skuteczności. Przyczyny to `dependencies_changed` i
`original_unavailable`. Niespójność historii lub treści rewizji
blokuje operację z błędem `INVALID_STATE`.

## Praca operatora

Użyj `python -m src.ai_proposals.review_cli --workspace workspace`
z jednym z poleceń poniżej. Każde polecenie przyjmuje `<proposal_id>`.
Propozycję przygotujesz według [instrukcji 030A](AI_PROPOSAL_INTEGRATION.md).

| Polecenie | Dodatkowe argumenty i wynik |
| --- | --- |
| `show` | Wyświetla oryginalny pakiet i sprawdza jego zależności. |
| `register` | Otwiera przegląd. Zwraca rewizję 1 i `state_sha256`. |
| `status`, `history` | Zwraca bieżący stan lub historię. Odczyt wykrytej nieaktualności utrwala `stale`. |
| `validate-revision` | `<content.json> --state-sha256 <sha>`. Sprawdza edytowaną treść i zwraca sumę oraz zmienione pola. |
| `revise` | `<content.json> --state-sha256 <sha>` i dane operatora. Zapisuje kolejną rewizję. |
| `approve`, `reject`, `revoke` | `--state-sha256 <sha> --revision-id <id> --content-sha256 <sha>` i dane operatora. |
| `prepare-import` | `--state-sha256 <sha>`. Zwraca ścieżkę nowego pliku pakietu. |
| `validate-import` | `<package.json>`. Zwraca cały pakiet po sprawdzeniu jego bieżącej zgodności. |

Przekaż dane operatora przez `--operator-id`, `--date` i `--rationale`.
Przy symulacji dodaj `--simulated`. Aby edytować szkic, zapisz wyłącznie
obiekt `review.revision.content` do osobnego pliku JSON, zmień treść,
zwaliduj ją i zapisz rewizję. Do decyzji przepisz identyfikator rewizji,
sumę treści i token z najnowszego odczytu.
Python API w `src.ai_proposals.review` udostępnia te same operacje.
`decide` przyjmuje jawną akcję i rekord operatora.

| Kod wyjścia CLI | Znaczenie |
| --- | --- |
| `0` | Operacja zakończona pomyślnie. |
| `1` | Błąd domenowy, w tym `IMPORT_BLOCKED`, albo błąd dostępu do plików workspace. |
| `2` | Błąd argumentów CLI. `argparse` wypisuje składnię i diagnostykę. |

## Zapis i granice ochrony

Autorytatywny stan leży w `workspace/review/ai-proposal-reviews/<proposal_id>/review-state.sqlite3`.
SQLite zapisuje pełne migawki stanu z łańcuchem SHA-256 oraz wskaźnik
bieżącego zdarzenia. Weryfikacja obejmuje rejestr, kolejność i sumy
zdarzeń, przejścia, zgodność wskaźnika z ostatnim zdarzeniem, unikalność
identyfikatorów rewizji i decyzji oraz kolejne numery i właściwych
poprzedników. Rewizja 1 musi być identyczna z kanoniczną treścią
zwalidowanego oryginału. Kolejne rewizje muszą zawierać metadane edycji
i poprawną listę faktycznie zmienionych pól najwyższego poziomu.
Gdy oryginał i przypięte zależności są aktualne, walidatory domenowe
sprawdzają każdą rewizję, także historyczną. Decyzje są sprawdzane
względem konkretnej rewizji i jej zależności. Jedna transakcja
`BEGIN IMMEDIATE` z trybem `synchronous=FULL` obejmuje zapis zdarzenia
i przesunięcie wskaźnika.
Brakujący lub uszkodzony rejestr blokuje operację. Odczyt wcześniejszej
rewizji w historii i zachowane eksporty nie przywracają akceptacji.
Nieudany zapis transakcji pozostawia poprzedni zatwierdzony stan.
Po niepewnym wyniku zapisu ponownie odczytaj `status`.

Eksport powstaje w katalogu tymczasowym na podstawie bieżącego
`approved`. Po synchronizacji pliku i sprawdzeniu jego bajtów komenda
ponownie pobiera blokadę zapisu SQLite i sprawdza bieżącą rewizję,
decyzję, SHA-256 treści, Research Package, decyzje Research Approval
i pozostałe przypięte zależności. Porównuje zapisane bajty z pakietem
odtworzonym z bieżącego stanu. Przy zgodności udostępnia plik przez
atomową zmianę nazwy katalogu pod `workspace/output/reviewed-ai-imports/<id>/`.
Blokada SQLite pozostaje aktywna podczas zmiany nazwy oraz odczytu
i porównania bajtów pod ścieżką docelową. Komenda zwraca ścieżkę po
zgodnym odczycie. Jeśli nie można potwierdzić zgodności, zwraca
`INVALID_IMPORT` z identyfikatorem eksportu w diagnostyce. Po zmianie
nazwy katalog docelowy pozostaje nietknięty. Wadliwy lub podstawiony
katalog może zostać na dysku. Poprzednie pakiety pozostają dostępne.

Automatyczne sprzątanie obejmuje wyłącznie losowo nazwany katalog
tymczasowy tej próby, włącznie z nieopublikowanym pakietem przy błędzie
przed zmianą nazwy. Zakłada to, że inne procesy nie zapisują do
katalogów tymczasowych eksportera ani ich nie podmieniają.
Przy błędzie po publikacji użyj identyfikatora z komunikatu, aby znaleźć
katalog pod `workspace/output/reviewed-ai-imports/`. Wstrzymaj zapisy
innych procesów do tej przestrzeni i sprawdź zawartość. Jeśli plik
pakietu istnieje, użyj `validate-import` do sprawdzenia jego zgodności
z aktualnym stanem. Katalog usuń ręcznie dopiero po potwierdzeniu,
że należy do nieudanej próby i nie zawiera cudzych danych.

SQLite i system plików mają osobne gwarancje. Odczyty Research Package,
kopii źródeł i decyzji nie tworzą wspólnej migawki. Proces spoza rejestru
może zmienić zależność po jej ostatnim odczycie, jeszcze przed zmianą
nazwy katalogu. Katalog docelowy staje się widoczny przed końcowym
odczytem. Proces z dostępem do zapisu może także zmienić plik po tym
odczycie, a przemijająca zmiana między odczytami może pozostać
niewykryta. Koordynuj zewnętrzne zapisy podczas walidacji, eksportu
i użycia pakietu. Przed każdym użyciem ponów walidację.

Tryb `xb` zapewnia wyłączne utworzenie pliku na Windows i Linuksie.
Blokada SQLite koordynuje operacje rejestru, a uprawnienia do workspace
kontrolują dostęp innych procesów. Na lokalnym systemie plików Linuksa
`flock` wymaga współpracy zapisujących procesów. Windows pozwala
ograniczyć współdzielenie przez `CreateFileW` na czas życia uchwytu.
Tryb współdzielenia wpływa również na operacje zmiany nazwy. Te
mechanizmy mają różne gwarancje. Eksport korzysta ze wspólnej ścieżki
opartej na zamknięciu pliku, zmianie nazwy katalogu na tym samym
systemie plików i odczycie pod ścieżką docelową. [Tryby otwarcia w Pythonie](https://docs.python.org/3/library/functions.html#open), [`flock` na Linuksie](https://man7.org/linux/man-pages/man2/flock.2.html), [`CreateFileW` na Windows](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)

Sumy i kontrole semantyczne wykrywają niespójności w zaufanym workspace.
Uwierzytelnienie historii i operatora wymagałoby niezależnego mechanizmu.
Samo przestawienie wskaźnika lub podanie starego eksportu przy bieżącym
rejestrze nie przywraca akceptacji. Przywrócenie całej zgodnej starszej
kopii rejestru wraz z odpowiadającym stanem oryginału i zależności
może ją przywrócić. Dotyczy to również podmiany samego rejestru, jeśli
oryginał i zależności wciąż pasują. MVP nie ma zewnętrznego licznika
ani niezależnego punktu odniesienia do wykrycia takiego rollbacku.

## Zakres importu i dalsza integracja

Rozpocznij każde użycie od `validate-import` albo `validate_import`.
Kontrola wymaga bieżącej decyzji `approved`, ponownie sprawdza oryginał,
źródła, dowody i decyzje Research oraz odtwarza cały pakiet wraz z jego
kanonicznym zapisem. Eksport wcześniej zatwierdzonego stanu traci
aktualność po edycji, cofnięciu decyzji albo wykryciu zmiany zależności.

Natywne manifesty Research i Script służą wyłącznie do wewnętrznej
walidacji w pamięci. Eksport i jego oficjalny odczyt zwracają pakiet
przygotowawczy, którego obwiednia, rewizja i treść propozycji nie
przechodzą walidacji wejścia silnika jako samodzielny manifest.
Eksporty wcześniejszego prototypu zawierające pole `manifest` są
odrzucane na ścieżce `validate-import`. Granica dotyczy oficjalnej
ścieżki. Plik natywnego manifestu wyodrębniony przed poprawką zachowuje
format rozpoznawany przez silnik. Zaufany użytkownik z dostępem do
treści nadal może celowo skonstruować osobny natywny manifest.

- **Research**. Walidacja weryfikuje zredagowane twierdzenia, dowody
  i przypięte kopie demonstracyjnych źródeł. Przyszła integracja
  utworzy odrębne wejście ze zweryfikowanymi kopiami i zachowa
  referencję do pakietu importu. Nowy przebieg wymaga świeżych decyzji
  Research Approval.
- **Script**. Weryfikowane są sceny i powiązania z aktualnie
  zatwierdzonymi twierdzeniami Research. Pakiet zachowuje
  `authorship: simulated_ai` i ślad edycji. Script Approval oraz
  bramki pipeline’u pozostają osobnymi krokami.

Pełny import do silników wymaga zgody właściciela na wersjonowane
rozszerzenia kontraktów pochodzenia i autorstwa oraz walidatorów
odpowiednich odbiorców. Research Package potrzebuje miejsca na
pochodzenie zaimportowanych twierdzeń, a Script Package jawnego
wariantu autorstwa AI. Odbiorcy obu pakietów muszą rozpoznawać te
wersje i weryfikować ich pochodzenie. Integracja zachowa referencję
do propozycji, rewizji, decyzji i zależności oraz ponownie sprawdzi
ich aktualność na oficjalnej ścieżce importu.

## Demonstracja i weryfikacja

```powershell
python -m src.ai_proposals.review_demo --workspace workspace/ai-review-030a2
python -m unittest discover -s tests -v
```

Pokaz tworzy szkice Research i Script dla PL i EN, edytuje je,
akceptuje rewizję 2, przygotowuje i sprawdza cztery pakiety podstawowe.
Dla każdego języka pokazuje blokadę po edycji, odrzuceniu, cofnięciu
akceptacji i zmianie Research Approval. Wszystkie działania operatora
w przykładzie mają jawny znacznik symulacji, także decyzje Research
w polach deklarowanego operatora i uzasadnienia. Dodatkowe pakiety
przygotowane na potrzeby prób pozostają lokalne i tracą aktualność.

Implementacja obejmuje moduły `review_contracts`, `review_storage`,
`review`, `review_cli`, `review_demo` i odczyt migawki w `engine`.
Dokumentację integracji uzupełniają oba README oraz dokumenty
architektury, roadmapy i bezpieczeństwa.

| Bloker audytu | Odtworzenie | Regresja po poprawce |
| --- | --- | --- |
| A | Script Engine przyjął manifest wyjęty z eksportu przed cofnięciem akceptacji i zapisał `authorship: manual`. | Oficjalny odczyt zwraca pakiet przygotowawczy. Research i Script odrzucają bezpośrednio podany pakiet, rewizję i treść. Cofnięcie akceptacji blokuje późniejsze użycie eksportu. |
| B | W trakcie zapisu Research Approval zmieniono na `rejected`. Eksport zwrócił ścieżkę, a późniejszy odczyt wykazał `stale`. | Kontrola przed zmianą nazwy blokuje udostępnienie po zmianie zależności, rewizji lub cofnięciu decyzji oraz po podmianie pliku tymczasowego. Wcześniejsze pliki pozostają dostępne. Walidacja wykrywa też zmianę po poprawnym udostępnieniu. |
| C | Rewizja 1 z podmienioną treścią, `edit: null` i przeliczonymi sumami została zaakceptowana przez odczyt stanu. | Odczyt i eksport odrzucają niezgodność z oryginałem. Testy obejmują też błędnego poprzednika, brak metadanych edycji, ponowne użycie identyfikatora oraz niepoprawne historyczne dane i powiązania decyzji. |
| P2 | Nadpisanie pliku przez `{}` tuż przed zmianą nazwy katalogu skutkowało zwróceniem ścieżki do niepoprawnego pakietu. W 030A.2-E potwierdzono też utratę pliku kontrolnego po podmianie katalogu między sprawdzeniem tożsamości a jego przeniesieniem do sprzątania. | Podmiana bajtów kończy się `INVALID_IMPORT`. Wadliwy eksport pozostaje do diagnostyki i jest odrzucany przez `validate-import`. Regresje potwierdzają zachowanie obcego katalogu i jego pliku kontrolnego oraz ponowną walidację wcześniejszego pakietu. |
| P3 | Opis CLI wymieniał jeden kod błędu. | Testy potwierdzają kod 0 dla sukcesu, kod 1 po cofnięciu akceptacji i kod 2 przy braku obowiązkowego argumentu. |

Po audycie pełna regresja na Pythonie 3.14.0 zaliczyła 325 testów
(317 bazowych i 8 nowych). Osobny przebieg zaliczył 24 testy
Review & Import i 28 testów AI Proposal Integration. Regresja korzystała
z lokalnych FFmpeg i Pillow oraz dostępu do dowiązań NTFS. Opcjonalna
rzeczywista synteza Piper była poza zakresem standardowego odkrywania.
Ponowiono pokaz PL/EN z zablokowanymi gniazdami i DNS oraz kontrolę CLI
w osobnym procesie, w tym odczyt po cofnięciu akceptacji z kodem 1.
Gramatykę Python 3.13 sprawdzono w 76 plikach przez `ast.parse`, bez
instalacji interpretera. Wszystkie 14 zmienionych plików przeszło
kontrolę UTF-8 bez BOM, LF, białych znaków i `git diff --check`.
Przegląd zakresu danych publicznych potwierdził, że wyniki demonstracji
i rejestr pozostają w ignorowanym `workspace/`.

Po poprawce 030A.2-C na Windows i Pythonie 3.14.0 przeszło 327
testów pełnej regresji, w tym 26 testów Review & Import i 28 testów
AI Proposal Integration, które uruchomiono również osobno. Kody
CLI 0, 1 i 2 potwierdzono w osobnych procesach. Ponowiono pokaz
PL/EN z zablokowanymi gniazdami i DNS. Gramatykę Python 3.13
sprawdzono w 76 plikach. Trzy zmienione pliki przeszły kontrolę
UTF-8, LF i `git diff --check`. Przegląd diffu objął sekrety
i prywatne ścieżki, a wygenerowane wyniki pozostały w ignorowanym
workspace. Zachowanie na Linuksie oceniono na podstawie semantyki
systemu plików i dokumentacji platformy.

Po 030A.2-F pełna regresja na Windows i Pythonie 3.14.0 zaliczyła
328 testów. W osobnych przebiegach zaliczono 27 testów Review & Import
i 28 testów AI Proposal Integration. Ponowiono pokaz PL/EN
z zablokowanymi gniazdami i DNS oraz sprawdzenie kodów CLI 0, 1 i 2
w osobnych procesach. Gramatykę Python 3.13 sprawdzono w 76 plikach.
Trzy zmienione pliki przeszły kontrolę UTF-8 bez BOM, LF,
`git diff --check` i przegląd zakresu danych publicznych.
