# Bezpieczeństwo

## Sekrety i konfiguracja

- Nie zapisuj tokenów, kluczy API, haseł ani danych dostępowych w Git.
- `.env.example` zawiera wyłącznie puste wartości przykładowe; lokalny `.env`
  jest ignorowany przez `.gitignore`.
- `.gitignore` ignoruje pliki na podstawie ich nazw i ścieżek; nie analizuje
  zawartości i nie zapewnia pełnej ochrony przed ujawnieniem sekretów. Przed
  commitem sprawdzaj zmiany i używaj zatwierdzonego skanowania sekretów.
- Przekazuj agentom tylko minimalny zestaw danych i uprawnień potrzebny do
  zatwierdzonego zadania. Nie umieszczaj sekretów w promptach, logach ani
  materiałach testowych.
- Rotuj ujawnione poświadczenia i unieważniaj je u dostawcy; samo usunięcie
  pliku z bieżącej wersji nie usuwa go z historii Git.

### Klucze ElevenLabs

Dla zatwierdzonych prób używaj pełnego API Key z uprawnieniami tylko do
Text to Speech, limitem kredytów i datą wygaśnięcia. Key ID identyfikuje
klucz w panelu. Adapter odczytuje `ELEVENLABS_API_KEY` ze środowiska
i wysyła go w nagłówku `xi-api-key` do stałego hosta przez HTTPS.
Procesy FFmpeg, FFprobe i Piper dostają kopię środowiska pomijającą
`ELEVENLABS_API_KEY`. Raporty błędów używają lokalnych opisów i rozpoznanych
kodów API. Przekazuj wyłącznie zaufane adaptery Python. Kod działający
wewnątrz tego samego procesu ma dostęp do jego zasobów.
[Procedura konfiguracji i limity](ELEVENLABS_INTEGRATION.md#klucz-i-dane)

## Materiały i prywatność

- Zawartość `workspace/` jest lokalna i ignorowana przez Git. Nie zakładaj, że
  ignorowanie katalogu zastępuje kopię zapasową lub kontrolę dostępu.
- Zapisuj lokalne materiały robocze i wszystkie wygenerowane materiały wyłącznie
  w odpowiednich podkatalogach `workspace/`; nie zapisuj ich w `templates/`
  ani `tests/`, które są przeznaczone do wersjonowania.
- Przed użyciem zewnętrznych narzędzi sprawdź, jakie dane są wysyłane i gdzie
  są przechowywane. Nie przesyłaj danych poufnych bez zgody i właściwej
  podstawy.
- Materiały wejściowe, źródła i treści wygenerowane powinny być traktowane
  jako niezaufane do czasu walidacji.
- Ustal prawa do materiałów, cytowania i licencji przed wykorzystaniem lub
  archiwizacją.

## Agenci i operacje zewnętrzne

### Research Engine

- Katalog roboczy powinien znajdować się na lokalnym dysku. Workspace oraz
  odpowiednie katalogi nadrzędne muszą pozostawać pod kontrolą zaufanych
  procesów z uprawnieniami zapisu. Silnik odrzuca ścieżki bezwzględne
  wejścia, segmenty nadrzędne, dowiązania symboliczne, dowiązania twarde
  plików i punkty połączenia Windows. Sprawdza typ pliku przed otwarciem
  i jego tożsamość po otwarciu. Założenie o zaufanym katalogu dotyczy także
  równoległych operacji systemowych zmieniających drzewo plików. Przed
  obsługą niezaufanego współdzielonego zapisu trzeba oprzeć przechodzenie
  po katalogach na zweryfikowanych uchwytach.
- Manifesty i źródła podlegają limitom rozmiaru, kodowania oraz złożoności.
  Treść dokumentów i wymagania raportowania są odczytywane jako dane.
  Adresy URL stanowią metadane. Raport techniczny zawiera liczby lub kody
  błędów. Kopie źródeł i cytaty w pakiecie mogą zawierać dane poufne i
  wymagają kontroli dostępu oraz przeglądu przed dalszym użyciem.
- Odbiorca zaczyna od walidacji całego pakietu i zapisanych decyzji.
  SHA-256 pomaga wykryć niespójność danych i wiąże decyzję z konkretną
  wersją pakietu. Tożsamość w polu `reviewer` jest deklarowana, a wiarygodność
  decyzji zależy od kontroli dostępu do workspace. W architekturze
  wieloużytkownikowej potrzebne jest uwierzytelnianie operatorów i ich decyzji.
- Przed integracją modelu oddzielić instrukcje systemu od treści pobranej,
  ograniczyć liczbę i długość przekazywanych fragmentów, wyłączyć narzędzia
  modelu i sprawdzać jego odpowiedź ścisłym schematem. Weryfikować każdy
  proponowany cytat w lokalnej kopii i zachować ręczne zatwierdzenie.
  Testy powinny obejmować polecenia wprost, obfuskację, żądania ujawnienia
  danych i nakłanianie do wywołania narzędzi.
  [Kontrakt i granice bezpieczeństwa](RESEARCH_ENGINE.md)

### Script Production Engine

- Obowiązuje model zaufanego lokalnego workspace z Research Engine.
  Manifest jest wczytywany z `workspace/input/` z kontrolą ścieżki,
  kodowania i limitów. Treść scen i źródeł pozostaje danymi.
- Zapis i odczyt pakietu sprawdzają Research Package i decyzje dla
  użytych twierdzeń. Pakiet demonstracyjny wymaga decyzji demonstracyjnych
  i zachowuje przeznaczenie `demonstration`.
- Wynik techniczny i ręczny przegląd mają osobne statusy. Człowiek ocenia
  zgodność narracji i instrukcji wizualnych z dowodami, w tym parafrazy
  i adaptacje językowe. Każdy pakiet pozostaje w stanie
  `blocked_pending_script_review`. [Kontrakt i ograniczenia](SCRIPT_PRODUCTION_ENGINE.md)

### Subtitle Engine

- Walidacja ogranicza wejście do lokalnego workspace, sprawdza typ i rozmiar
  plików, ścieżki, strukturę PCM oraz SHA-256 źródeł. Dane napisów przechodzą
  normalizację i ucieczkę znaków znaczników przed zapisem SRT i WebVTT.
- Każdy przebieg jest izolowany. Atomowa zmiana nazwy katalogu następuje po
  sprawdzeniu zapisanych bajtów i aktualnego stanu źródeł. Walidacja wykrywa
  późniejsze zmiany źródeł i plików wynikowych.
- Raport techniczny i stan ręcznego przeglądu są odrębne. Źródło Script
  zachowuje blokadę scenariusza. Dane demonstracyjne służą wyłącznie do
  przeglądu. [Kontrakt i model zaufania](SUBTITLE_ENGINE.md)

### Quality Assurance Engine

QA odczytuje jawne referencje i zależności przewidziane przez kontrakty,
z ograniczeniem ścieżek do zaufanego lokalnego workspace. Odrzuca
przekierowania, dowiązania twarde, niepoprawny JSON i powtórzone klucze.
Stosuje limity liczby, rozmiaru i złożoności plików. Procesy QA FFmpeg
i FFprobe używają wyłącznie protokołu plikowego, limitów czasu i listy
dozwolonych zmiennych środowiska. Raporty QA zawierają stałe komunikaty
bez narracji, treści źródeł i diagnostyki zewnętrznych procesów. Indeks
zawiera identyfikatory, względne ścieżki i SHA-256, więc pozostaje częścią
lokalnego pakietu.

Publikacja katalogu pakietu QA w workspace następuje przez atomową zmianę
nazwy po sprawdzeniu danych. Ponowny pomiar wykrywa obserwowalne zmiany, ale
QA nie blokuje równoległego zapisu i zakłada uczciwego lokalnego operatora.
Sumy referencyjne PNG pochodzą ze źródła wskazanego przez operatora.
Wyniki są przeznaczone do ręcznego przeglądu.
[Limity, aktualność i model zaufania QA](QUALITY_ASSURANCE_ENGINE.md)

### Production Pipeline

- Uruchamiaj go w zaufanym lokalnym workspace. Procesy pipeline’u blokują
  współbieżne komendy dla tego samego Production Run ID. Podczas walidacji
  i wykonania wstrzymaj zapisy innych procesów do używanych wejść i decyzji.
- Używaj bieżącego raportu po rewalidacji. Historyczne rewizje utrwalają
  stan w chwili zapisu. SHA-256 wiąże artefakty i decyzje z ich
  zaobserwowanymi wersjami, a tożsamość operatora opiera się na lokalnej
  kontroli dostępu. Import Research zachowuje osobne oznaczenie pochodzenia.
- Rejestruj decyzję redakcyjną jawnym poleceniem z SHA-256 przejrzanego
  indeksu. Zmiany zatwierdzonych wejść lub decyzji blokują zależne wyniki.
  Pakiet po pełnym QA pozostaje w ręcznym przeglądzie właściciela.
- Pipeline dopuszcza lokalnego Piper i syntetyczne WAV na danych
  demonstracyjnych. Przekazuje procesom multimedialnym ograniczony zestaw
  zmiennych środowiska. Diagnostykę oraz dane wejściowe przechowuj lokalnie.
  [Integralność, bramki i granice MVP](PRODUCTION_PIPELINE.md)

### LLM Provider Abstraction

- Przed wywołaniem dyspozytor sprawdza deklaracje żądania i zarejestrowaną
  konfigurację. Wymaga zakresu `offline_test`, klasy `synthetic` i jawnie
  wybranego dostawcy testowego, który deklaruje brak sieci i opłat.
  Niespełnienie tych warunków blokuje wywołanie.
- Klient odpowiada za poprawne sklasyfikowanie danych. Dyspozytor
  sprawdza pole klasyfikacji, a ocena rzeczywistej wrażliwości treści
  należy do klienta.
- Rejestruj jawnie wyłącznie zaufany kod adapterów. Adapter działa
  w tym samym procesie. Kopiowanie i rewalidacja zabezpieczają dane
  kontraktu przed zmianami przez współdzielone referencje. Izolacja
  niezaufanego lub celowo złośliwego kodu wymaga osobnego mechanizmu.
- Dyspozytor ocenia upływ limitu po powrocie adaptera i odrzuca spóźniony
  wynik. Zablokowane wywołanie może nadal trwać. MVP nie zapewnia
  twardego anulowania.
- Moduł nie odczytuje kluczy ani nie loguje treści. Kody błędów nie zawierają
  szczegółów wyjątków. Poświadczenia przyszłych adapterów przechowuj poza
  repozytorium i poza danymi przesyłanymi do modelu.
- Wyniki to propozycje dla przyszłych klientów. Research Approval,
  Script Approval i akceptacja właściciela pozostają decyzjami człowieka.
  [Polityka i granice wykonania](LLM_PROVIDER_ABSTRACTION.md)

### AI Proposal Integration

- Uruchamiaj przepływ na danych syntetycznych w zaufanym lokalnym workspace.
  Jawnie rejestruj adaptery testowe offline. Dyspozytor egzekwuje Execution
  Policy etapu 029, a kontrola klasyfikacji źródeł opiera się na metadanych
  dostarczonych wraz ze zwalidowanym Research Package.
- Ścisły parser odrzuca zduplikowane klucze, nadmiarowe i brakujące pola,
  błędne typy, odpowiedzi zakończone limitem oraz przekroczenia limitów JSON.
  Tekst odpowiedzi jest przetwarzany jako dane. Wynik techniczny i ręczna
  ocena mają osobne statusy.
- Pakiet lokalny zapisuje zawartość symulowanej odpowiedzi i sumy kontrolne.
  Przechowuj go w ignorowanym workspace. SHA-256 wiąże zaobserwowane wersje
  danych. Aktualność jest sprawdzana przed udostępnieniem katalogu i po
  odczycie, przy założeniu zaufanych zapisujących procesów.
- Szkic ma `production_handoff_allowed: false`. Decyzje o twierdzeniach i
  scenariuszu oraz bramki QA pozostają w odpowiednich silnikach.
  [Kontrakty, limity i model zaufania](AI_PROPOSAL_INTEGRATION.md)

### AI Proposal Review & Import

- Decyzje zapisuj jawnym poleceniem dla identyfikatora rewizji, sumy
  treści i aktualnego tokena stanu. Identyfikator operatora jest deklaracją
  w zaufanym workspace. Ochrona dostępu do plików pozostaje obowiązkiem
  operatora.
- Rejestr SQLite wiąże historię i aktualny stan. Sprawdza zgodność
  rewizji 1 z oryginałem, następstwo rewizji oraz powiązania decyzji.
  Kontrole spójności opierają się na zaufanym workspace. Przywrócenie
  zgodnej starszej kopii rejestru i zależności może odtworzyć dawny stan.
- Po zapisie tymczasowym eksport ponownie sprawdza aktualny stan,
  oryginał i zależności przed zmianą nazwy katalogu. SQLite blokuje
  współbieżny zapis rejestru w końcowej fazie. Zewnętrzny zapis
  zależności po jej odczycie pozostaje możliwy. Koordynuj takie zapisy
  i ponawiaj walidację przed każdym użyciem.
- Pakiet importu zawiera treść w formacie propozycji, autorstwo AI
  i `production_handoff_allowed: false`. Natywne manifesty istnieją
  wyłącznie w pamięci walidatora. Operator z dostępem do treści
  nadal może ręcznie skonstruować odrębny manifest.
  [Stany, import i granice ochrony](AI_PROPOSAL_REVIEW_IMPORT.md)

### AI Provenance & Engine Handoff

- Silniki sprawdzają bieżącą decyzję i dokładną rewizję przed przekazaniem,
  po udostępnieniu i przy odczycie. Research źródła i metadane pobiera
  z przypiętego pakietu, a decyzje zapisuje osobną ścieżką. Script sprawdza
  bieżące decyzje dla wszystkich użytych twierdzeń. Autorstwo pozostaje
  `simulated_ai` po edycji.
- Używaj zaufanego lokalnego workspace i koordynuj zapisy podczas
  walidacji. SQLite blokuje zmianę przeglądu konkretnej propozycji.
  Atomowe zmiany nazw katalogów nie tworzą transakcji z niezależnymi
  plikami zależności. Przy przerwanym zapisie Research indeks pojawia
  się na końcu. Jeżeli istnieje, ponów jego walidację przed użyciem.
  Zachowaj istniejące katalogi do diagnozy i ponów import z nowym ID przebiegu.
- Kontrole spójności mają granicę zaufanego workspace. Odtworzenie całego
  spójnego starszego stanu może przywrócić skuteczność starszej decyzji.
  Produkcyjne przekazanie pozostaje zablokowane.
  [Kontrakt, odzyskiwanie i granice ochrony](AI_PROVENANCE_ENGINE_HANDOFF.md)

### Uprawnienia i zatwierdzenia

- Ograniczaj uprawnienia agentów i rozdzielaj zadania na osobne gałęzie i Git
  Worktrees.
- Nie pozwalaj agentom nadpisywać cudzych zmian ani samodzielnie wykonywać
  publikacji.
- Operacje mogące naliczać opłaty wymagają uprzedniej, jednoznacznej zgody
  użytkownika.
- Kontrola jakości jest obowiązkowa; ostateczną akceptację materiału podejmuje
  użytkownik.

## Przechowywanie i logi

- Integracja lokalnego archiwum jest w planach. Przed jej wdrożeniem określ uprawnienia, szyfrowanie,
  retencję, kopie zapasowe i procedurę odtwarzania.
- Logi powinny zawierać informacje diagnostyczne, nie sekrety ani zbędne
  dane osobowe; lokalne logi są wykluczone z kontroli wersji.
- Zgłaszaj podejrzenia ujawnienia danych i incydenty właścicielowi projektu;
  wstrzymaj operację, która może pogłębić incydent.

## Dokumentacja publiczna i operacyjna

Dokumentacja publiczna obejmuje architekturę, kontrakty, instalację,
neutralne przykłady konfiguracji, opisy API, zanonimizowane wyniki testów
i roadmapę. Przykładowy lokalny endpoint można zapisać jako
`https://inference.example.invalid`, a identyfikator głosu jako symbol
zastępczy taki jak `VOICE_ID`.

Rzeczywiste adresy urządzeń i usług, topologię, konfigurację kont i
infrastruktury, źródła prywatne, raporty produkcyjne oraz opis zarządzania
sekretami przechowuj w zaszyfrowanym magazynie dokumentów poza checkoutem,
z uprawnieniami dla operatorów i kontrolowaną kopią zapasową. Klucze, tokeny
i hasła przechowuj w dedykowanym menedżerze sekretów. W dokumentacji
zapisuj wyłącznie odniesienia do wpisów w tym menedżerze.

Dane robocze umieszczaj w ignorowanym `workspace/`. Jeśli narzędzie wymaga
lokalnych plików konfiguracji obok checkoutu, użyj ignorowanego
`config/local/` lub właściwego katalogu lokalnego narzędzia. Przed dodaniem
pliku do Git sprawdź jego treść i wynik `git check-ignore`. Wykluczenia
`.gitignore` dotyczą nowych plików. Prywatność starszej wersji wymaga
sprawdzenia commitów, pozostałych referencji i treści na GitHubie.
