# Plan rozwoju

Roadmapa opisuje kolejność prac. Nie oznacza zgody na instalację bibliotek,
uruchomienie usług, ponoszenie kosztów ani publikację materiałów.

## Etap 1 — inicjalizacja

- Przygotować strukturę katalogów oraz dokumentację projektu.
- Określić role agentów, zasady bezpieczeństwa i granice przyszłych modułów.
- Zweryfikować dostępność Python, Git, FFmpeg i FFprobe w środowisku.

## Etap 2 — wymagania i prototyp przepływu

- Doprecyzować odbiorców, formaty, kanały docelowe i kryteria jakości.
- Opisać kontrakty wejść/wyjść agentów oraz model akceptacji użytkownika.
- Zaprojektować prototyp testowany na danych przykładowych, bez integracji
  płatnych i bez publikowania treści.

## Etap 3 — podstawowe moduły

- Zweryfikować Research Engine MVP z właścicielem projektu.
  [Kontrakt i demonstracja NAS vs. SAN](RESEARCH_ENGINE.md)
- Wdrożyć GitHub Actions CI przed integracją modeli. Macierz Python 3.13
  i 3.14 powinna uruchamiać testy
  offline, z mockami HTTP dla ElevenLabs i z wymaganymi lokalnymi zależnościami.
- Script Production Engine MVP korzysta z Research Package v2 i Research
  Approval v1. Waliduje ręczne szkice i przygotowuje pakiet oczekujący na
  ręczny przegląd. [Kontrakt i demonstracja PL/EN](SCRIPT_PRODUCTION_ENGINE.md)
- Production Pipeline MVP zapisuje wersjonowaną decyzję redakcyjną i
  warunkuje nią wykonanie grafiki, audio i montażu.
  [Kontrakt decyzji i wznowienie](PRODUCTION_PIPELINE.md)
- Rozbudować rejestr sprzeczności o strukturalne relacje między
  twierdzeniami i dowodami.
- Przed współdzielonym zapisem przez niezaufane procesy przechodzić po
  katalogach na podstawie zweryfikowanych uchwytów. Uwierzytelniać operatorów
  i ich decyzje przed wdrożeniem wieloużytkownikowym.
- Zaprojektować Quality Assurance Engine do wspólnej kontroli artefaktów
  i zebrania ustaleń do ręcznej akceptacji.
- Objąć kontrolą integralności Quality Assurance Engine wszystkie
  artefakty produkcyjne, w tym plansze PNG. Subtitle Package v1 sprawdza
  ścieżki plansz przez Media, a sumy obejmują audio, wskazane pliki JSON
  i artefakty napisów.

## Etap 4 — multimedia i przepływy

- Zaprojektować lokalne przetwarzanie grafiki, audio i wideo.
- Zweryfikować FFmpeg/FFprobe i dodać testy na krótkich, niekomercyjnych
  materiałach przykładowych.
- Opracować przepływy AI Studio i Creator Studio z obowiązkowymi punktami
  przeglądu użytkownika.
- Audio Production Engine MVP przeszedł akceptację techniczną. Właściciel
  zaakceptował anglojęzyczny film NAS vs. SAN z Piper Joe. Polski Piper
  Darkman działa technicznie, a wymowa angielskich terminów w polskiej
  narracji wymaga poprawy. [Ocena ręczna](AUDIO_PRONUNCIATION_AUDIT.md)
- Subtitle Engine MVP tworzy lokalne SRT, WebVTT i pakiet do ręcznego
  przeglądu w trybie szacowanym lub ręcznym. [Kontrakt i demonstracja](SUBTITLE_ENGINE.md)
- Quality Assurance Engine MVP sprawdza wybrane przebiegi, zapisuje lokalny
  pakiet QA i może ponowić kontrolę po zmianie zależności.
  [Kontrakt i demonstracja](QUALITY_ASSURANCE_ENGINE.md)
- Lokalny Production Pipeline MVP przekazuje identyfikatory i sumy artefaktów,
  ponawia walidację pełnego QA i kieruje kompletny pakiet do ręcznego przeglądu.
  [Demonstracja PL/EN](PRODUCTION_PIPELINE.md#demonstracja-pl-i-en)
- Zaprojektować lokalny forced alignment i ocenić dokładność na referencyjnych
  nagraniach PL i EN. Rozpoznawanie mowy i podłączenie zatwierdzonych
  napisów do montażu wymagają osobnych etapów.

## Etap 5 — integracje i archiwizacja

- Ocenić integrację OpenBot, GitHub i lokalnego archiwum, w tym model dostępu,
  przechowywania i odzyskiwania danych.
- Uzyskać osobną zgodę przed konfiguracją usług płatnych lub operacjami
  generującymi koszty.
- Wprowadzać integracje stopniowo, z logowaniem i możliwością wyłączenia.

### Lokalna i hybrydowa infrastruktura AI

- Etap 029 wprowadza wersjonowane kontrakty, rejestr dostawców, domyślną
  politykę offline i symulacje NAS vs. SAN PL/EN poza pipeline’em.
  [LLM Provider Abstraction MVP](LLM_PROVIDER_ABSTRACTION.md)
- Etap 030A dodaje osobne szkice Research i Script na danych syntetycznych,
  z walidacją domenową i kontrolą aktualności. [AI Proposal Integration MVP](AI_PROPOSAL_INTEGRATION.md)
- Etap 030A.2 dodaje ręczny przegląd, rewizje, decyzje operatora i
  demonstracyjne pakiety importu z zachowaniem pochodzenia AI.
  [AI Proposal Review & Import MVP](AI_PROPOSAL_REVIEW_IMPORT.md)
- Etap 030A.3 dodaje jawny import do Research i Script z pochodzeniem AI,
  świeżymi bramkami domenowymi i ponowną walidacją przez odbiorców.
  [AI Provenance & Engine Handoff MVP](AI_PROVENANCE_ENGINE_HANDOFF.md)

- Ocenić lokalnego dostawcę inferencji przez udokumentowany interfejs API.
  Przed integracją określić uwierzytelnianie, izolację i limity zasobów.
- Zaprojektować Hybrid Model Routing z wyborem modelu według jakości,
  wrażliwości danych, zgody użytkownika i budżetu. Przejście do chmury
  powinno wymagać autoryzacji i kontroli limitów po stronie dostawcy.
- Zaplanować OpenBot Integration z kontrolowanym przekazywaniem pakietów,
  dostawców wyszukiwania i dokumentów oraz RAG odwołujący się do zakresów źródeł.
  Zachować obowiązkowe bramki Production Pipeline przy zlecaniu przebiegów
  przez OpenBot.
- Wydzielić pozyskiwanie dokumentów z zewnętrznych systemów, wraz z zapisem
  pochodzenia i kontrolą dostępu. Zachować interfejs analityczny LLM osobno
  od `SourceProvider`.
- Zaprojektować lokalny magazyn danych i archiwum zaakceptowanych
  pakietów, z kontrolą dostępu, kopii zapasowych i odtwarzania.

### ElevenLabs API Integration MVP

Adapter przeszedł techniczną kontrolę próbki PL. Odsłuch potwierdził
przydatność próbki do dalszych testów niekomercyjnych.
Przed następną syntezą wymagane jest osobne zatwierdzenie kosztu i zakresu.
[Wyniki audytu i porównanie audio](ELEVENLABS_INTEGRATION.md)

- Lokalny próg budżetowy pozostaje prognozą. Maksymalny koszt pojedynczego
  żądania wymaga osobnego mechanizmu gwarancji.
- Wydzielić finalny zapis raportu jako osobny etap przebiegu.
- Dodać całkowity limit czasu żądania.
- Przeprowadzić pełne testy przepływu PL i EN po integracji modułów.

### Pełny test end-to-end

Pełny test produkcyjny odbędzie się po ukończeniu i zintegrowaniu modułów:

- Research Engine
- Script Production Engine
- Graphic Production Engine
- Audio Production Engine
- Subtitle Engine
- Media Production Engine
- Quality Assurance Engine
- OpenBot Orchestrator
- Integracja lokalnego archiwum

Test rozpocznie się od pojedynczego pomysłu użytkownika. Przepływ przygotuje
zweryfikowane materiały edukacyjne PL i EN, z kontrolą kosztów, ręczną
akceptacją i archiwizacją. Pełna demonstracja NAS vs. SAN z narracją ElevenLabs
pozostaje częścią tego przyszłego testu.

## Etap 6 — pilotaż

- Uruchomić ograniczony pilotaż z kontrolą jakości i akceptacją każdej
  publikacji przez użytkownika.
- Ocenić niezawodność, jakość materiałów, koszty oraz zabezpieczenia.
- Dopiero po przeglądzie wyników zdecydować o zakresie dalszej automatyzacji.

## Plan utrzymania kodu publicznego

- Publiczne repozytorium ma być głównym miejscem rozwoju udostępnionego kodu.
  Prywatne archiwum zachowuje dotychczasową historię i dokumentację roboczą.
- Ustawienia lokalnej inferencji, materiały użytkownika i raporty operacyjne
  pozostają w prywatnym środowisku. Przenoszenie zmian z archiwum wymaga
  świadomego wyboru i przeglądu plików.
- Planowany proces przewiduje implementację z pomocą Codex,
  niezależny przegląd zmian i akceptację właściciela. GitHub Actions ma
  w przyszłości sprawdzać publiczny kod na jawnych, syntetycznych danych
  i mockach HTTP. Publikacja materiałów wymaga osobnej decyzji człowieka.
