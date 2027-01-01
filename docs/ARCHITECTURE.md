# Architektura docelowa

## Cel i stan

Projekt ma dostarczać modularne środowisko do tworzenia edukacyjnych filmów,
infografik i postów. Pierwszy prototyp Media Production Engine obsługuje
lokalny montaż filmu, walidację techniczną i przekazanie do ręcznego przeglądu.
Kontrakt i uruchomienie opisuje [dokumentacja silnika](MEDIA_PRODUCTION_ENGINE.md).
Graphic Production Engine obsługuje lokalne renderowanie diagramów i porównań
technologii z wersjonowanego manifestu.
[Kontrakt i obsługa silnika grafiki](GRAPHIC_PRODUCTION_ENGINE.md)

Audio Production Engine zamienia tekst scen na nagrania, sprawdza
je technicznie i przygotowuje indeks ścieżek do montażu.
[Kontrakt i obsługa silnika audio](AUDIO_PRODUCTION_ENGINE.md)

Research Engine przyjmuje brief, lokalne źródła oraz twierdzenia powiązane
z pytaniami badawczymi. Obsługuje przebieg offline i przygotowuje
wersjonowany pakiet dla Script Production Engine.
[Kontrakt manifestu i pakietu](RESEARCH_ENGINE.md)

Script Production Engine przyjmuje ręcznie opracowane sceny lub jawnie
importowaną propozycję i wiąże sceny
z aktualnie zatwierdzonymi twierdzeniami. Zapisuje wersjonowany pakiet
oczekujący na ręczny przegląd. [Kontrakt scenariusza](SCRIPT_PRODUCTION_ENGINE.md)

Subtitle Engine przygotowuje lokalny pakiet SRT i WebVTT do ręcznego
przeglądu na podstawie tekstu scen, próbek WAV i osi klatkowej.
[Kontrakt napisów i demonstracja PL/EN](SUBTITLE_ENGINE.md)

Quality Assurance Engine przyjmuje jawny zakres i referencje do istniejących
przebiegów. Sprawdza kontrakty, integralność, zależności i media. Zapisuje
wersjonowany indeks, raport, ustalenia i rekord przeglądu.
[Kontrakt QA i demonstracja PL/EN](QUALITY_ASSURANCE_ENGINE.md)

Production Pipeline spina siedem silników stałym lokalnym grafem.
Rejestruje wejścia, wyniki i decyzje w osobnych rewizjach przebiegu.
[Kontrakt i mapa przepływu](PRODUCTION_PIPELINE.md)

LLM Provider Abstraction udostępnia kontrakty żądań, odpowiedzi i konfiguracji
oraz rejestr dostawców. Obecny adapter obsługuje syntetyczne scenariusze
testowe offline poza grafem produkcyjnym. [Kontrakty i demonstracja](LLM_PROVIDER_ABSTRACTION.md)

AI Proposal Integration buduje syntetyczne żądania na podstawie zwalidowanego
Research Package v2 lub, dla scenariusza, Research Package v3.
Interpretuje symulowane odpowiedzi JSON, używa walidatorów
dowodów Research oraz scen i decyzji Script. Gotowy szkic z pochodzeniem
trafia do osobnego katalogu `workspace/output/ai-proposals/`. Przy odczycie
moduł ponownie sprawdza pakiet Research i decyzje wykorzystane w żądaniu
scenariusza. Szkic oczekuje na ręczny przegląd z
`production_handoff_allowed: false`. [Przepływ i kontrakty v1](AI_PROPOSAL_INTEGRATION.md)

AI Proposal Review & Import otwiera osobny przegląd oryginalnego szkicu.
SQLite wiąże aktualną rewizję i jawną decyzję operatora z sumami treści
i zależności. Bieżąca akceptacja pozwala przygotować odrębny demonstracyjny
pakiet importu z pochodzeniem AI i treścią propozycji sprawdzaną wewnętrznie
przez walidatory Research lub Script.
Proces działa poza grafem produkcyjnym. [Kontrakty i obsługa](AI_PROPOSAL_REVIEW_IMPORT.md)

AI Provenance & Engine Handoff przyjmuje jawnie wskazany eksport i
ponawia walidację przed zapisem. Research Package v3 i Script Package v2
wiążą treść silnika z konkretną rewizją, decyzją i zależnościami. Wspólne
walidatory ponownie przechodzą ten łańcuch przy odczycie, także w QA,
Subtitle Engine i Production Pipeline. Import pozostawia osobne bramki
Research Approval, Script Approval i decyzji właściciela.
[Kontrakty, odbiorcy i granice zaufania](AI_PROVENANCE_ENGINE_HANDOFF.md)

## Komponenty i odpowiedzialności

- **OpenBot** — docelowy koordynator wyspecjalizowanych agentów i przepływów.
- **Agenci domenowi** — role dyrektora, badacza, scenarzysty, projektanta
  wizualnego, producenta audio, producenta wideo oraz recenzenta jakości;
  każdy powinien mieć ograniczony zakres odpowiedzialności.
- **Python (`src/`)** — warstwa logiki produkcyjnej, walidacji i
  integracji narzędzi multimedialnych.
- **FFmpeg / FFprobe** — narzędzia do konwersji, montażu i inspekcji
  plików audio/wideo.
- **Pillow** — lokalna rasteryzacja plansz w Graphic Production Engine.
- **Piper CLI** — lokalna synteza narracji w Audio Production Engine.
- **ElevenLabs REST API** — opcjonalna synteza po sprawdzeniu budżetu i potwierdzeniu przebiegu.
- **GitHub Copilot i Codex** — narzędzia wspierające rozwój, utrzymanie i
  automatyzację prac programistycznych, a nie samodzielna zgoda na publikację.
- **GitHub** — repozytorium, przegląd zmian i kontrola wersji.
- **Lokalne archiwum** — planowane archiwum zatwierdzonych materiałów; integracja
  i polityka dostępu wymagają osobnego projektu.

## Przepływ materiału

Docelowy przepływ: wejście użytkownika i źródła → planowanie → badanie i
weryfikacja faktów → scenariusz → projekt wizualny i audio → renderowanie →
walidacja techniczna i merytoryczna → przegląd użytkownika → ręczna akceptacja
i ewentualne archiwizowanie. Publikacja pozostaje poza automatycznym
przepływem i wymaga wyraźnej decyzji użytkownika.

Pliki tymczasowe i wygenerowane powinny trafiać do `workspace/processing/`,
materiały dostarczone do `workspace/input/`, wyniki do
`workspace/output/`, a materiały oczekujące na ocenę do `workspace/review/`.
Wszystkie wygenerowane materiały zapisuj wyłącznie w przeznaczonych do tego
katalogach `workspace/`; `templates/` i `tests/` pozostają przeznaczone na
wersjonowane szablony i małe materiały testowe. Zawartość `workspace/` jest
lokalna i ignorowana przez Git, z wyjątkiem plików `.gitkeep`.

### Przekazanie researchu do scenariusza

`src.research.manifest` sprawdza manifest v1. `LocalSourceProvider` odczytuje
ograniczone rozmiarem pliki tekstowe. Rejestr źródeł sprawdza SHA-256 i zapisuje
kopię bajtową dla każdego źródła. Rejestr twierdzeń sprawdza cytaty znak po
znaku względem tych kopii. Silnik umieszcza pakiet w `workspace/output/<run_id>/`
i rekord przeglądu w `workspace/review/<run_id>/`. Indeks
`workspace/input/research/<run_id>/research-index.json` pojawia się po obu
zapisach. Przepływ prowadzi od Research Manifest v1 przez Research Engine
i Research Package v2 do walidacji integralności, jawnej akceptacji operatora
i Script Production Engine.

Walidator sprawdza sumy niezmiennych artefaktów, identyfikatory przebiegu,
referencje i kopie źródeł. Osobny rekord Research Approval v1 wiąże decyzję
operatora z twierdzeniem i sumą indeksu, która obejmuje wersję całego pakietu.
Zadeklarowana ocena merytoryczna i wynik walidacji technicznej zachowują
odrębne znaczenie. Odbiorca produkcyjny może pobrać twierdzenia dopuszczone
z aktualnych decyzji dla danych produkcyjnych. Pakiet demonstracyjny pozwala
przećwiczyć taki przegląd w osobnym trybie.

Interfejs `SourceProvider` służy do odczytu materiału. Osobny interfejs
`LLMProvider` przyjmuje wiadomości tekstowe i zwraca propozycje powiązane
z żądaniem. Przyszłe integracje Research i Script mogą wywołać
`src.llm.provider.execute` przed przygotowaniem szkicu. Walidatory
silników i ręczne decyzje pozostają obowiązkowe dla każdego szkicu
używanego w produkcji.

### Scenariusz i przyszłe przekazanie do produkcji

Script Manifest v1 wiąże brief i uporządkowane sceny z sumą indeksu
badawczego. Script Production Engine korzysta z aktualnego walidatora
researchu i zapisuje w Script Package v1 sumy użytych decyzji. Ponowna
walidacja sprawdza aktualny stan researchu. Silnik zapisuje scenariusz,
indeks, raport i rekord ręcznego przeglądu w jednym katalogu przebiegu
`workspace/output/script/<run_id>/`, przenoszonym atomowo po zakończeniu
zapisu. Identyfikatory, język i kolejność scen przygotowują dane dla
manifestów grafiki, audio i montażu. Pakiet zachowuje status
`blocked_pending_script_review`. Production Pipeline zapisuje odrębną
decyzję redakcyjną powiązaną z wersją pakietu i decyzjami Research.

### Przekazanie plansz do montażu

`src.graphics.manifest` sprawdza strukturę i zależności w manifeście v1.
Renderer mierzy tekst w polach obu szablonów, a `src.graphics.theme`
definiuje paletę, fonty i podstawowe odstępy. Po wyrenderowaniu wszystkich
plansz silnik zapisuje RGB PNG 1920 × 1080 w nowym katalogu
`workspace/input/graphics/<run_id>/`. Ostatnim plikiem jest
`video-images.json` z pochodzeniem plansz i ścieżkami względem
`workspace/input/`. Pole `image` z indeksu jest zgodne z kontraktem sceny
silnika wideo v1. Manifest montażu nadal wskazuje dodatkowo WAV dla każdej
sceny i określa ich kolejność.

### Przekazanie narracji do montażu

`src.audio.manifest` waliduje manifest narracji v1. `TTSProvider` w
`src.audio.providers` definiuje `prepare(manifest, input_root)` oraz
`synthesize(text, destination)`. `produce` dobiera adapter z mapy dostawców
według `tts.provider`. Testy uruchamiają cały przepływ z niezależnym dostawcą
deterministycznym. Każdy adapter zapisuje PCM WAV sceny, który przechodzi te
same etapy normalizacji, walidacji i raportowania. Piper uruchamia lokalny
CLI i obsługuje reguły słownika `piper_ipa`. ElevenLabs jest wybierany
jawnie w manifeście. Silnik planuje wszystkie żądania na podstawie tekstu po
regułach wymowy. Dry-run zapisuje wynik planowania w katalogu przetwarzania.
Synteza wymaga flagi `--allow-elevenlabs` i pobiera MP3 przez HTTPS.
Adapter dekoduje odpowiedź do PCM WAV przed normalizacją. Raport techniczny
przechowuje oznaczenie Free, model, głos i informacje o kredytach. Raport
błędu HTTP zapisuje oczyszczoną diagnostykę w `api_error`. Błąd zatrzymuje
bieżący przebieg i pozostawia raport w katalogu przetwarzania. Lokalny
Piper pozostaje dostępny w osobnym przebiegu na swoim manifeście.
[Kontrakt i limity ElevenLabs](ELEVENLABS_INTEGRATION.md)

Po udanej kontroli wszystkich scen silnik zapisuje raport i WAV w
`workspace/output/<run_id>/` oraz rekord do odsłuchu w `workspace/review/<run_id>/`.
Ostatnim etapem jest przekazanie indeksu `video-audio.json` wraz z kopiami WAV
do `workspace/input/audio/<run_id>/`. Pole `audio` jest zgodne z kontraktem
sceny silnika wideo v1. Identyfikatory scen pozwalają połączyć indeks audio
z indeksem grafiki. Ręczna ocena obejmuje wymowę, treść i prawa do materiału.

### Przygotowanie napisów do przeglądu

`src.subtitles` sprawdza Subtitle Manifest v1, sumy WAV i dostępne
referencje do `video-audio.json`, Script Package v1 lub v2 oraz manifestu montażu.
Używa dokładnych czasów próbek i dopełnienia do klatek zgodnego z Media
Production Engine. Tekst i znaczniki z trybu ręcznego przechodzą walidację
struktury. Tryb szacowany wylicza czasy bloków proporcjonalnie do tekstu.
Pakiet w `workspace/output/subtitles/<run_id>/` zawiera obydwa formaty,
indeks, raport i rekord ręcznego przeglądu. Gotowość do produkcji wymaga
bramki scenariusza oraz akceptacji napisów. Renderer nadal montuje film
z plansz i WAV.

### Przekazanie do kontroli jakości

Operator wskazuje zakres częściowy lub pełny, oczekiwaną kolejność scen
i referencje produkcyjne. QA ponownie używa walidatorów źródłowych oraz
porównuje metadane między silnikami. Wyniki trafiają do
`workspace/output/qa/<run-id>/` po walidacji zapisu i ponownym sprawdzeniu
zależności. Zmiana źródeł lub decyzji wymaga ponownej walidacji. QA zachowuje
bieżące blokady przeglądu i nie przyznaje uprawnień do produkcji.

Pipeline dostarcza pełny zakres referencji QA, w tym SHA-256 plansz z chwili
ich wytworzenia i wspólny manifest montażu dla Subtitle oraz Media. Przed
ręcznym przeglądem ponawia walidację pełnego pakietu. Niezależne silniki
zachowują swoje kontrakty i własną diagnostykę.

### Wersje językowe treści

Temat, zweryfikowane źródła i identyfikatory scen mogą być wspólne dla
wersji polskiej i angielskiej. Każda wersja ma własny scenariusz i komplet
artefaktów w wybranym języku.

| Etap | Dane wspólne | Dane konkretnej wersji |
| --- | --- | --- |
| Przygotowanie | Temat, fakty, źródła i identyfikatory scen | Tekst narracji oraz tytuły i opisy dla `pl-PL`, `en-US` lub `en-GB` |
| Produkcja | Szablony, motyw graficzny i standard techniczny WAV oraz MP4 | Grafiki, dobór głosu, słownik wymowy, nagrania i film z własnymi indeksami |
| Przegląd | Kryteria jakości i pochodzenie źródeł | Odsłuch, napisy oparte na oryginalnym scenariuszu wersji językowej i opis publikacji |

Manifest audio v1 wskazuje język i głos niezależnie dla każdego przebiegu.
Grafiki mogą przekazać język w indeksie. W demonstracji NAS vs. SAN używa się
wspólnych ID scen, a montaż wymaga zgodności języków. Słownik zmienia tylko
tekst na wejściu TTS, więc pisownia terminów w scenariuszu i napisach pozostaje
oryginalna. Napisy i opis publikacji są odrębnymi artefaktami docelowego
przepływu. Lokalizacja w demonstracji jest przygotowana ręcznie.
[Kontrakt słownika i audyt modeli](AUDIO_PRONUNCIATION_AUDIT.md)

## Tryby pracy

- **AI Studio** — przygotowuje materiały na podstawie uzgodnionego briefu,
  źródeł i szablonów, z kontrolą jakości oraz akceptacją użytkownika.
- **Creator Studio** — pomaga użytkownikowi przekształcać i dopracowywać jego
  własne treści; zmiany powinny być możliwe do przejrzenia i odrzucenia.

Tryby mają współdzielić komponenty produkcyjne, lecz różnić się punktem
wyjścia, zakresem autonomii i sposobem prezentacji propozycji. Szczegóły
zostaną doprecyzowane przed implementacją.

## Mapa repozytorium

| Ścieżka | Przeznaczenie |
|---|---|
| `agents/director/` | planowanie zadań i koordynacja etapów |
| `agents/researcher/` | wyszukiwanie i weryfikacja źródeł |
| `agents/scriptwriter/` | struktura i tekst materiałów |
| `agents/visual_designer/` | kierunek wizualny, grafiki i infografiki |
| `agents/audio_producer/` | planowanie i opracowanie warstwy audio |
| `agents/video_producer/` | składanie i przygotowanie materiałów wideo |
| `agents/quality_reviewer/` | kontrola jakości, kompletności i zgodności |
| `config/` | jawna konfiguracja projektu bez sekretów |
| `workflows/` | definicje etapów i przekazywania zadań |
| `src/research/` | lokalne źródła, twierdzenia, dowody i pakiet researchu |
| `src/llm/` | kontrakty LLM, rejestr, polityka wykonania i demonstracja offline |
| `src/ai_proposals/` | propozycje offline, walidacja, pochodzenie i zapis szkiców |
| `src/script/` | walidacja scen, powiązanie z researchem i pakiet scenariusza |
| `src/graphics/` | walidacja manifestu i renderowanie plansz PNG |
| `src/audio/` | manifest narracji, dostawcy TTS, normalizacja, kontrola i raportowanie |
| `src/video/` | logika wideo i narzędzi FFmpeg |
| `src/validation/` | walidacja materiałów i wyników |
| `templates/infographics/` | szablony infografik |
| `templates/script/` | scenariusze demonstracyjne NAS vs. SAN |
| `templates/videos/` | szablony filmów |
| `templates/thumbnails/` | szablony miniaturek |
| `prompts/` | wersjonowane prompty i instrukcje |
| `tests/` | testy automatyczne i generator materiałów testowych |
| `docs/` | dokumentacja projektu |
| `workspace/input/` | lokalne materiały wejściowe, w tym plansze w `graphics/` i ścieżki montażowe w `audio/` |
| `workspace/processing/` | lokalne pliki pośrednie |
| `workspace/output/` | lokalnie wygenerowane wyniki |
| `workspace/review/` | materiały oczekujące na przegląd |

## Zasady projektowe

Moduły powinny mieć jawne granice, wejścia i wyjścia oraz być możliwe do
testowania bez uruchamiania całego przepływu. Integracje zewnętrzne powinny
być odseparowane od logiki domenowej i konfigurowane przez środowisko. Każdy
przepływ musi zatrzymywać się przed publikacją i płatnymi działaniami, dopóki
użytkownik ich jednoznacznie nie zatwierdzi.
