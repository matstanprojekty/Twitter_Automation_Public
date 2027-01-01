# AI Proposal Integration MVP (030A)

`src.ai_proposals.engine.generate` przyjmuje identyfikator lokalnego
Research Package v2 (a dla propozycji Script również v3), rodzaj propozycji, język i jawnie wybrany model
z rejestru zaufanych adapterów testowych. Obsługiwane języki to
`pl-PL` i `en-US`. Oba rodzaje szkicu wymagają pakietu demonstracyjnego
z co najmniej jednym źródłem. Każde źródło musi mieć
`provenance.kind: demonstration`. Za rzeczywistą klasyfikację danych
syntetycznych odpowiada lokalny operator.

## Od żądania do przeglądu

1. Research Engine sprawdza indeks, dokumenty, lokalne kopie źródeł,
   sumy SHA-256, dowody i istniejące decyzje. Kontekst żądania Research
   zawiera pytania i teksty tych kopii. Kontekst żądania Script zawiera
   teksty aktualnie zatwierdzonych twierdzeń oraz wersje i sumy decyzji.
2. Moduł buduje LLM Request v1 z klasyfikacją `synthetic` i zakresem
   `offline_test`. Dyspozytor etapu 029 sprawdza politykę, możliwości
   adaptera oraz LLM Response v1. Odpowiedź ma pochodzenie `simulated`.
3. Walidator interpretuje JSON i kieruje dane do walidatorów Research
   albo Script. `status: success` opisuje wynik wykonania LLM.
   `technical_status: passed` oznacza zgodność szkicu z kontraktem i
   zaobserwowanymi zależnościami.
4. Pakiet trafia do ręcznej oceny ze statusem `pending_manual_review`.
   Człowiek ocenia poprawność merytoryczną, adekwatność dowodów, narrację
   i instrukcje wizualne. [Etap 030A.2](AI_PROPOSAL_REVIEW_IMPORT.md)
   zapisuje edycje i decyzje dla konkretnych rewizji w odrębnym rejestrze
   oraz przygotowuje demonstracyjny pakiet importu. Decyzje Research Approval
   i Script Approval wymagają jawnych czynności operatora w odpowiednich silnikach.
5. Przyszłe przekazanie do produkcji wymaga odrębnej integracji i
   istniejących bramek. Pakiet 030A ma zawsze
   `production_handoff_allowed: false`. Moduł działa poza Production Pipeline.

## Kontrakty v1

Odpowiedź strukturalna jest jednym obiektem z polami `schema_version`
(liczba całkowita 1), `kind` (`research_proposal` lub `script_proposal`)
i `content`. Rodzaj musi odpowiadać żądaniu. Podwójne klucze,
dodatkowe lub brakujące pola, błędne typy, liczby niecałkowite, otoczki
Markdown i niepełny JSON są odrzucane. Parser stosuje limit LLM Response
v1 wynoszący 16 000 znaków, limit 64 000 bajtów UTF-8, maksymalną
głębokość 8 i limit 2048 węzłów łącznie z kluczami. Obowiązują też
limity kolekcji i tekstów w walidatorach domenowych. `finish_reason: length`
blokuje nawet poprawny składniowo prefiks. Tekst pozostaje danymi.

### Research Proposal v1

`content` zawiera wyłącznie niepustą tablicę `claims`. Każde twierdzenie
ma `claim_id`, `text`, `question_id`, `source_ids`, `evidence`, `notes`
i `discrepancies`. Dowód zawiera `source_id`, `start`, `end` i `quote`.
Zakres to indeksy znaków Unicode z końcem wyłącznym w zwalidowanej
kopii tekstowej. Research Engine sprawdza pytania, źródła, unikalność
identyfikatorów i dowody. Propozycja otrzymuje `assessment: null`,
`verification_status: unverified` i wynik dowodowy `available`,
`partial` lub `missing`. Szkic obejmuje referencje do źródeł i listę
kwestii do przeglądu. Pochodzenie, metadane i prawa do materiału
pozostają w referencjonowanym Research Package.

### Script Proposal v1

`content` obejmuje `title`, `audience`, `educational_goals`,
`difficulty`, `target_format`, `estimated_duration_seconds`,
`style_requirements` i `scenes`. Obowiązują reguły Script Manifest v1
dla tych pól, scen, kolejności, języka, czasu i referencji. Zaufana
warstwa dostarcza wersję, język, przeznaczenie i powiązanie z Research
Package do walidatora manifestu. Walidator referencji Script sprawdza
aktualne decyzje dla wszystkich przywołanych twierdzeń. Szkic przechowuje
identyfikatory źródeł, zakresy dowodów, wersje i sumy użytych decyzji.
Semantyczne powiązanie narracji z dowodami należy do oceny redakcyjnej.
Dokument zapisuje `authorship: simulated_ai` i pozostaje w AI Proposal
Package. Etap 030A.2 zachowuje autorstwo i ślad edycji w osobnych
rewizjach i pakiecie importu. Jawne przekazanie do Script Production
Engine wymaga uzgodnienia wersjonowanego kontraktu autorstwa.

### AI Proposal Package v1

Pakiet zawiera `schema_version` i `proposal` z wersją, identyfikatorem,
rodzajem, projektem, językiem, przeznaczeniem, autorstwem, statusami,
blokadą przekazania i danymi szkicu. `research` zawiera wersję,
identyfikator przebiegu i SHA-256 indeksu Research Package. `llm_response`
utrwala zwalidowaną odpowiedź, w tym identyfikator żądania równy
identyfikatorowi propozycji, dostawcę, model i pochodzenie. `sha256`
wiąże kontekst wejściowy, pełne odtwarzalne żądanie, odpowiedź i bajty
jej treści. Obiekty wejścia, żądania i odpowiedzi haszowane są jako
kanoniczny JSON z uporządkowanymi kluczami i kodowaniem ASCII.
Blok `content` odpowiedzi haszowany jest jako tekst UTF-8.
Żądanie odtwarza się z danych lokalnych i kontraktu 030A. Pakiet
przechowuje odpowiedź, referencje i znormalizowany szkic. Treść
promptów, poświadczenia i prywatna konfiguracja pozostają poza zapisem.

## Zapis, aktualność i błędy

Każdy szkic dostaje losowy identyfikator. Moduł zapisuje
`ai-proposal-package.json` i `ai-proposal-index.json` w katalogu
tymczasowym pod `workspace/processing/ai-proposals/`. Indeks zawiera
SHA-256 bajtów pakietu. Po ponownym odczycie, odtworzeniu i porównaniu
szkicu moduł atomowo przenosi kompletny katalog do
`workspace/output/ai-proposals/<proposal_id>/`. `load` powtarza
walidację bez wywoływania dostawcy. Stosuje ograniczenia ścieżek i
plików Research Engine, w tym wykrywanie przekierowań i dowiązań
twardych, oraz limit 512 KiB na plik pakietu. Przy błędach zapisu
katalog tymczasowy jest sprzątany.

Przy tworzeniu i odczycie szkicu moduł wymaga odpowiedzi LLM ze
statusem `success` oraz metryki `duration_ns` ze statusem `measured`.
Czas musi być poprawną liczbą całkowitą według LLM Response v1 i
spełniać warunek `duration_ns.value < timeout_ms * 1_000_000` dla
odtworzonego żądania. Porównanie odbywa się w nanosekundach. Dyspozytor
sprawdza upływ limitu po powrocie adaptera. Twarde anulowanie adaptera
pozostaje poza zakresem MVP.

Zmiana indeksu, dokumentów lub kopii źródeł użytego Research Package
blokuje odczyt. W przypadku Script zmiana zestawu zaakceptowanych
twierdzeń przekazanych w żądaniu lub wersji którejkolwiek z ich decyzji
również blokuje odczyt. Dotyczy to cofnięcia decyzji przez usunięcie
rekordu lub zastąpienie go decyzją `rejected`. Zmiany oryginału źródła
w katalogu wejściowym nabierają znaczenia po jego ponownym
spakowaniu przez Research Engine. Propozycja nadal wskazuje konkretny
przebieg i wersję kopii.

Odczyty zależności i zmiana nazwy katalogu są osobnymi operacjami.
Kontrola aktualności dotyczy wersji widocznych podczas odczytów.
Na czas przeglądu i walidacji operator powinien koordynować równoległe
zapisy. Zaufanie do autorstwa i decyzji opiera się na kontroli dostępu
do lokalnego workspace. Sumy SHA-256 pomagają wykryć niespójności.
Autentyczność pomiaru czasu zależy od zaufania do zapisu dyspozytora
i kontroli dostępu do plików.

| Kod | Znaczenie |
| --- | --- |
| `llm_execution` | Dyspozytor lub adapter zwrócił kontrolowany błąd LLM |
| `truncated` | Dostawca przerwał odpowiedź po osiągnięciu limitu |
| `invalid_json` | Składnia, powtórzone klucze lub limity parsera |
| `invalid_contract` | Niezgodny schemat, typ lub wartość pola |
| `invalid_reference` | Niedopuszczalne zależności wejściowe lub odwołania w szkicu |
| `stale_dependencies` | Inny lub niedostępny stan zależności przy ponownej walidacji |
| `package_integrity` | Niespójność zapisanego pakietu lub indeksu |
| `storage_error` | Błąd ścieżki lub zapisu w workspace |

## Demonstracja NAS vs. SAN

Użyj nowego Research Package, aby `lun` pozostało bez decyzji. Poniższe
polecenia PowerShell tworzą lokalne, jawne decyzje demonstracyjne przez
interfejs Research Engine. Moduł propozycji tylko je odczytuje.

```powershell
$researchIndex = python -m src.research.demo
$researchRun = Split-Path (Split-Path $researchIndex -Parent) -Leaf
$bundle = (Get-FileHash -Algorithm SHA256 $researchIndex).Hash.ToLowerInvariant()
foreach ($claim in 'access-model', 'file-protocols') {
    python -m src.research.approval $researchRun $claim --bundle-sha256 $bundle --purpose demonstration --reviewer 'Operator demonstracji' --decision approved --rationale 'Jawna decyzja demonstracyjna' --date 2026-12-30
}
python -m src.ai_proposals.demo run $researchRun
```

Wyniki obejmują cztery szkice, po jednym badawczym i scenariuszowym
dla każdego języka. Pokaz odrzuca błędny cytat, zmyślone źródło,
niezatwierdzone twierdzenie, błędny JSON i uciętą odpowiedź.
Skopiuj identyfikator jednego z wypisanych szkiców Script do
`$scriptProposal`, a następnie wykonaj kontrolę przed i po zmianie
decyzji.

```powershell
python -m src.ai_proposals.demo check $scriptProposal
python -m src.research.approval $researchRun access-model --bundle-sha256 $bundle --purpose demonstration --reviewer 'Operator demonstracji' --decision rejected --rationale 'Cofnięcie decyzji demonstracyjnej' --date 2026-12-30
python -m src.ai_proposals.demo check $scriptProposal
```

Ostatnia komenda powinna zwrócić `simulated: stale_dependencies` i kod
wyjścia 1. Do odczytu poprawnego szkicu służy również funkcja `load`.

## Weryfikacja zmian

Testy 030A obejmują oba języki, schemat, dowody, decyzje, ponowną
walidację, uszkodzenie pliku, atomowy zapis, granicę produkcyjną i brak
operacji sieciowych. Jedyna zmiana w istniejącym kodzie domenowym to
podtyp `ResearchError` dla błędów referencji twierdzeń, z zachowaniem
dotychczasowych komunikatów i kontraktów plików. Plik
`src/research/claims.py` używa teraz zakończeń LF. Moduł korzysta
z biblioteki standardowej.

W pokazie w lokalnym workspace powstały cztery szkice, po dwa dla
każdego rodzaju. Wszystkie wymagane próby negatywne zostały odrzucone.
Po cofnięciu decyzji ponowna walidacja obu szkiców Script zwróciła
`stale_dependencies`. Git potwierdził ignorowanie plików pokazu.

Pełna regresja na Pythonie 3.14.0 zaliczyła 301 testów, w tym 28 testów
030A. Cztery regresje czasu wykonania obejmują tworzenie i odczyt
szkiców Research i Script, próg z dokładnością do nanosekundy oraz
przeliczenie sum po zmianie metryki. Niezależne próby po poprawce
odrzuciły trzy przypadki wykryte w audycie. Pokaz PL/EN przeszedł także
z zablokowanymi gniazdami i DNS.
Uruchomienie wymagało dostępu do operacji na dowiązaniach NTFS,
blokowanych przez sandbox Windows. Regresja korzystała z lokalnego
FFmpeg i Pillow. Opcjonalny test rzeczywistej syntezy Piper był poza
zakresem standardowego odkrywania testów. Sprawdzono gramatykę Python
3.13 w 70 plikach bez instalowania interpretera. Zmienione pliki
przeszły kontrolę UTF-8, LF, `git diff --check` i przegląd zakresu
danych publicznych.
