# Twitter Automation

**Otwartoźródłowa, modułowa platforma do tworzenia materiałów edukacyjnych z pomocą AI.**

[Read in English](README.md)

Twitter Automation rozwija otwartą infrastrukturę, która ma przekształcać jeden pomysł w materiał edukacyjny, który można zweryfikować, poprawić i wykorzystać ponownie. Docelowy proces obejmuje research, scenariusz, grafikę, narrację, napisy, montaż, kontrolę jakości i archiwizację. Człowiek ocenia materiał i podejmuje ostateczną decyzję o publikacji. Nazwa nawiązuje do pierwotnego przeznaczenia projektu związanego z Twitterem. Architektura jest projektowana z myślą o materiałach używanych na różnych platformach.

MVP obejmuje siedem niezależnie uruchamianych silników do researchu, scenariusza, grafiki, audio, napisów, montażu wideo i kontroli jakości. Lokalny Production Pipeline uruchamia je sekwencyjnie, zapisuje decyzje operatora o twierdzeniach i scenariuszu oraz wykonuje pełne techniczne QA przed przekazaniem materiału właścicielowi do przeglądu. Można uruchomić dwujęzyczną demonstrację NAS vs. SAN z danymi syntetycznymi.

Zapis końcowej decyzji właściciela i dalsze przekazanie zaakceptowanego materiału są planowane. Osobna warstwa dostawców LLM obsługuje syntetyczne demonstracje offline. Rzeczywista inferencja, OpenBot i agenci AI pozostają przyszłymi etapami. Zobacz [Stan implementacji](#stan-implementacji), [Uruchomienie lokalne](#uruchomienie-lokalne) i [dokumentację Production Pipeline](docs/PRODUCTION_PIPELINE.md).

## Motywacja

Ręczne przygotowanie filmu edukacyjnego zabiera czas na każdym etapie, od sprawdzenia źródeł po montaż i ocenę gotowego pliku. Praca z oddzielnymi asystentami, edytorami grafiki, narzędziami do syntezy mowy i programami do montażu wymaga przekazywania materiałów między nimi. W całej serii utrudnia to utrzymanie spójnej terminologii, stylu wizualnego i sposobu narracji.

Wygenerowane wyjaśnienia mogą zawierać przekonująco brzmiące błędy. Recenzent potrzebuje informacji o źródłach każdego twierdzenia, słabych punktach dowodów i zatwierdzonej wersji materiału. Gdy narzędzie udostępnia tylko wynik końcowy, poprawka może wymagać powtórzenia wykonanej pracy i ponownego opłacenia wywołań w chmurze. Proces związany z jednym dostawcą trudniej dostosować po zmianie cen, modeli lub warunków korzystania. Gdy scenariusze, źródła i pliki końcowe są rozproszone, trudniej odtworzyć wydanie, poprawić starszą lekcję lub odzyskać plik poddany recenzji.

## Odbiorcy

| Odbiorcy | Przykład |
| --- | --- |
| Nauczyciele i wykładowcy | Przygotowanie krótkiego wyjaśnienia przed zajęciami i aktualizacja po zmianie programu. |
| Uczniowie i studenci | Stworzenie materiału do powtórki ze wskazaniem źródeł dla poszczególnych twierdzeń. |
| Twórcy treści edukacyjnych | Opracowanie dwujęzycznej serii ze wspólną terminologią, szablonami grafiki i kryteriami oceny. |
| Specjaliści IT | Przygotowanie porównania technologii sieciowych lub pamięci masowych na potrzeby wdrażania pracowników. |
| Inżynierowie | Objaśnienie działania systemu za pomocą diagramu i narracji, które można sprawdzić w dokumentacji technicznej. |
| Organizacje | Utrzymywanie kolejnych wersji szkoleń wewnętrznych z ewidencją przeglądów i kontrolą dostępu. |
| Entuzjaści lokalnej infrastruktury AI, automatyzacji i open source | Lokalne uruchamianie etapów, analiza ich kontraktów i eksperymentowanie z adapterami. |

## Wartość projektu

- **Modułowa architektura.** Każdy silnik ma określone zadanie, kontrakty wejścia i wyjścia oraz kryteria walidacji. Obecne silniki grafiki i audio tworzą indeksy, które można wykorzystać w manifeście wideo. Ich wyniki można sprawdzić przed montażem.
- **Powtarzalność.** Wersjonowane manifesty i uporządkowane dane zapisują, z czego składał się przebieg. Zachowanie materiałów wejściowych i odpowiednich wersji narzędzi oraz modeli pozwala powtórzyć przebieg w kontrolowany sposób. Wyniki mogą zależeć od modelu, dostawcy i wersji narzędzia.
- **Poprawność merytoryczna.** Research Engine łączy dostarczone twierdzenia z kopiami źródeł, dokładnymi cytatami i decyzjami recenzenta. Kontrole integralności i cytatów sprawdzają zgodność zapisanych dowodów z lokalnymi materiałami. Recenzent ocenia jakość źródeł, interpretację oraz to, czy dowody uzasadniają twierdzenie.
- **Selektywne ponowne generowanie.** Pipeline śledzi zależności etapów, wykorzystuje aktualne wyniki i po zmianie wejść unieważnia zależne wyniki oraz gotowość do przeglądu. Planowanie ponownych przebiegów dla pojedynczych scen pozostaje przyszłym etapem.
- **Lokalna i hybrydowa AI.** Lokalne przetwarzanie obejmuje dziś research dostarczonych tekstów, grafikę, syntezę mowy Piper i montaż wideo. Docelowy projekt przewiduje lokalne modele językowe dostępne przez API inferencyjne i opcjonalne modele chmurowe do zatwierdzonych zastosowań.
- **Niezależność od dostawców.** Etapy produkcji wymieniają manifesty i artefakty. Wywołania charakterystyczne dla dostawcy pozostają w adapterach, tak jak w obsłudze Piper i ElevenLabs. Interfejs modeli językowych ma adapter testowy, a hybrydowy dobór modeli jest w planach.
- **Kontrola kosztów.** Przebiegi lokalne pozwalają uniknąć opłat za wywołania w chmurze. Adapter ElevenLabs może policzyć planowane żądania i oszacować zużycie kredytów offline. Rzeczywista synteza wymaga wyraźnej zgody i włączenia opcji w CLI. Szacunek służy do wstępnej kontroli, a limity klucza po stronie dostawcy pozostają ważne. MVP nie ma wspólnego mechanizmu budżetowego ani gwarantowanego limitu kosztu pojedynczego żądania.
- **Kontrola człowieka.** Recenzenci decydują o dopuszczeniu twierdzeń, oceniają poprawność i przydatność gotowego materiału oraz zezwalają na ewentualną publikację. Kontrole techniczne dostarczają informacji potrzebnych do tych decyzji.
- **Open source.** Kod projektu na licencji Apache-2.0 można przeglądać, audytować, modyfikować i wdrażać samodzielnie zgodnie z jej warunkami. Modele, głosy, fonty i usługi zewnętrzne mają odrębne warunki.

## Porównanie z typowymi procesami produkcji

Tabela opisuje typowe sposoby pracy. Możliwości zależą od produktu, konfiguracji i integracji. Ostatnia kolumna przedstawia docelowy projekt. Twitter Automation tworzy warstwę integracji i orkiestracji silników produkcyjnych, w której modele językowe i narzędzia wideo mogą działać jako komponenty.

| Obszar | Ręczna praca z ChatGPT, Claude i innymi asystentami | Specjalistyczne generatory wideo | Tradycyjne skrypty automatyzacyjne | Docelowa architektura Twitter Automation |
| --- | --- | --- | --- | --- |
| Powtarzalność | Zapisywanie promptów, ustawień i wyników | Projekty, presety i historia zadań zależą od produktu | Przypięcie wejść i narzędzi w skrypcie | Wersjonowane manifesty etapów i rejestry przebiegów |
| Kontrola źródeł | Zbieranie i sprawdzanie cytowań w toku pracy | Dołączanie źródeł lub dodatkowa weryfikacja scenariusza | Jawny zapis metadanych źródeł | Powiązanie twierdzeń z dowodami i decyzjami |
| Modułowość | Łączenie promptów, narzędzi lub integracji | Wykorzystanie dostępnych funkcji tworzenia i renderowania | Definiowanie zadań i interfejsów w kodzie | Odrębne silniki z walidowanymi kontraktami |
| Ponowne generowanie komponentów | Ponowienie promptu lub edycja fragmentu | Poprawianie obsługiwanych scen lub ścieżek | Ponawianie zadań udostępnionych przez skrypt | Ponawianie potrzebnych etapów i wykorzystanie poprawnych artefaktów |
| Spójność serii | Wspólne briefy, przykłady i zalecenia stylistyczne | Wspólne szablony i presety, jeśli produkt je udostępnia | Wspólne presety i schematy wejścia | Wspólna terminologia, motywy i kryteria oceny |
| Infrastruktura lokalna | Zależy od asystenta i sposobu wdrożenia | Zależy od produktu i sposobu wdrożenia | Użycie lokalnie zainstalowanych narzędzi i zasobów | Lokalna inferencja, synteza mowy, magazyn i renderowanie z opcjonalnymi adapterami chmurowymi |
| Kontrola kosztów | Limity konta i decyzje o wysłaniu żądań | Śledzenie kredytów lub kosztów renderowania | Dodanie szacunków i limitów według potrzeb | Szacunek wykorzystania usług i zgoda na płatne wywołania |
| Niezależność od dostawców | Przeniesienie promptów i dostosowanie integracji | Zależy od formatów eksportu i punktów integracji | Wymiana komponentów za interfejsami skryptu | Odrębne kontrakty produkcyjne i adaptery dostawców |
| Archiwizacja | Eksport rozmów i zebranie zasobów | Eksport dostępnych plików projektu i gotowych mediów | Dodanie retencji i kopii zapasowych | Archiwum zatwierdzonych zasobów, manifestów, źródeł i decyzji |
| Kontrola jakości | Ocena wyników z użyciem list kontrolnych i źródeł | Podgląd, sprawdzanie eksportu i przegląd redakcyjny | Asercje i testy akceptacyjne | Walidacja techniczna oraz ręczna ocena researchu i gotowego materiału |
| Dostępność kodu źródłowego | Zależy od asystenta, klienta i integracji | Zależy od produktu | Zależy od własności i licencji | Publiczny kod projektu na licencji Apache-2.0 |

## Architektura systemu

Węzły obrysowane linią ciągłą pokazują wdrożony lokalny pipeline i bramki przeglądu. Przerywany obrys oznacza etapy planowane. Pipeline uruchamia etapy sekwencyjnie, a każdy silnik można również uruchomić oddzielnie. CI dotyczy zmian w repozytorium i pozostaje poza procesem produkcji.

```mermaid
flowchart TD
    Inputs["Przygotowane dane wejściowe"] --> Pipeline["Lokalny Production Pipeline (MVP)"]
    Pipeline --> Research["Research Engine (MVP)"]
    Research --> ResearchReview["Akceptacja researchu przez człowieka (MVP)"]
    ResearchReview --> Script["Script Production Engine (MVP)"]
    Script --> ScriptReview["Ręczna akceptacja scenariusza (MVP)"]
    ScriptReview --> Graphics["Graphic Production Engine (MVP)"]
    ScriptReview --> Audio["Audio Production Engine (MVP)"]
    Graphics --> Assembly["Manifest montażu"]
    Audio --> Assembly
    Assembly --> Subtitles["Subtitle Engine (MVP)"]
    Assembly --> Media["Media Production Engine (MVP)"]
    Subtitles -->|Kolejność etapów| Media
    Media --> QA["Quality Assurance Engine (MVP)"]
    QA --> Review["Przegląd właściciela (MVP)"]
    Review -.-> Final["Zapis końcowej decyzji właściciela (planowany)"]
    Final -.-> Handoff["Przekazanie produkcyjne (planowane)"]
    Handoff -.-> Archive["Archiwum (planowane)"]
    CI["GitHub Actions CI (w trakcie wdrażania, PR #1)"]
    classDef mvp stroke-width:2px
    classDef planned stroke-dasharray:5 4
    classDef inProgress stroke-width:3px,stroke-dasharray:2 2
    class Pipeline,Research,ResearchReview,Script,ScriptReview,Graphics,Audio,Assembly,Subtitles,Media,QA,Review mvp
    class Final,Handoff,Archive planned
    class CI inProgress
```

Wspólny etap QA waliduje pakiet produkcyjny, zanim pipeline przedstawi MP4 i osobne pliki napisów do ręcznego przeglądu. Zapis końcowej decyzji właściciela i kontrola dalszego przekazania materiału są planowane. [Architektura i przepływ danych](docs/ARCHITECTURE.md)

## Stan implementacji

| Funkcja | Status | Zakres |
| --- | --- | --- |
| Research Engine i ręczna akceptacja researchu | Zaimplementowane MVP | Manifest i lokalne źródła tekstowe, twierdzenia i dowody, walidacja integralności Research Package v2 oraz lokalny zapis decyzji dla poszczególnych twierdzeń. [Research Engine](docs/RESEARCH_ENGINE.md) |
| Graphic Production Engine | Zaimplementowane MVP | Diagramy techniczne i plansze porównawcze z manifestu, pliki PNG 1920 × 1080 oraz indeks do montażu. [Grafika](docs/GRAPHIC_PRODUCTION_ENGINE.md) |
| Audio Production Engine | Zaimplementowane MVP | Narracja scen z lokalnym Piper lub opcjonalnym adapterem ElevenLabs, głosy i reguły wymowy dla poszczególnych języków, walidacja WAV oraz indeks do montażu. [Audio](docs/AUDIO_PRODUCTION_ENGINE.md) |
| Media Production Engine i przekazanie do przeglądu | Zaimplementowane MVP | Montaż PNG i WAV według manifestu, techniczne kontrole MP4, raport i rekord oczekujący na ręczny przegląd. [Wideo](docs/MEDIA_PRODUCTION_ENGINE.md) |
| GitHub Actions CI i kontrole bezpieczeństwa | W trakcie wdrażania | Implementacja i hardening na gałęzi PR są zakończone. Niezależny Code Review odbył się w osobnej sesji Codexa poza systemem recenzji pull requestów GitHuba. Integracja z `main` czeka na scalenie. [PR #1](https://github.com/matstanprojekty/Twitter_Automation_Public/pull/1) |
| Script Production Engine | Wdrożone MVP | Walidacja ręcznie napisanych scen względem zatwierdzonego researchu i zapis lokalnego pakietu oczekującego na przegląd. [Silnik scenariusza](docs/SCRIPT_PRODUCTION_ENGINE.md) |
| Subtitle Engine | Wdrożone MVP | Lokalne SRT i WebVTT z tekstów scen i plików WAV, z czasami szacowanymi lub podanymi przez operatora. Pakiet oczekuje na ręczny przegląd. [Silnik napisów](docs/SUBTITLE_ENGINE.md) |
| Orkiestracja OpenBot i integracja modeli | Planowane | Koordynacja etapów i akceptacji, obsługa lokalnej inferencji i API chmurowych oraz generowanie wspomagane wyszukiwaniem (RAG). |
| LLM Provider Abstraction | MVP offline | Waliduje wersjonowane kontrakty i obsługuje jawnie kierowane żądania na danych syntetycznych. [Kontrakty i demonstracja](docs/LLM_PROVIDER_ABSTRACTION.md) |
| AI Proposal Integration | MVP offline | Waliduje symulowane propozycje Research i Script w PL/EN oraz zapisuje odrębne szkice do ręcznej oceny. [Kontrakty i pokaz NAS vs. SAN](docs/AI_PROPOSAL_INTEGRATION.md) |
| AI Proposal Review & Import | MVP offline | Zapisuje edycje i decyzje operatora dla konkretnych rewizji, sprawdza zależności i przygotowuje demonstracyjne pakiety importu z pochodzeniem AI. [Obsługa i pokaz PL/EN](docs/AI_PROPOSAL_REVIEW_IMPORT.md) |
| AI Provenance & Engine Handoff | MVP offline | Importuje aktualną zaakceptowaną rewizję do Research lub Script z autorstwem symulowanego AI i danymi edycji. Research Approval, Script Approval i końcowa decyzja właściciela pozostają odrębne. [Kontrakty i pokaz NAS vs. SAN](docs/AI_PROVENANCE_ENGINE_HANDOFF.md) |
| Quality Assurance Engine | Wdrożone MVP | Kontroluje lokalne pakiety i wyrenderowane materiały, sprawdza ich integralność i aktualność oraz zapisuje ustalenia do ręcznego przeglądu. [Quality Assurance Engine](docs/QUALITY_ASSURANCE_ENGINE.md) |
| Production Pipeline | Wdrożone MVP | Uruchamia siedem lokalnych silników z decyzjami operatora, wznawianiem przebiegu i pełnym QA. [Production Pipeline](docs/PRODUCTION_PIPELINE.md) |
| Archiwum i walidacja end-to-end | Planowane | Archiwizacja zatwierdzonych pakietów w kontrolowanym magazynie lokalnym i sprawdzenie pełnego przepływu dwujęzycznego od pojedynczego pomysłu. [Roadmapa](docs/ROADMAP.md) |

Przy HEAD PR #1 `ca45cd9` ostatni przebieg Actions dla tego commita zaliczył cztery z pięciu zadań. Przeszły wszystkie cztery zadania testowe na Ubuntu i Windows z Pythonem 3.13 i 3.14. Zadanie bezpieczeństwa zakończyło się błędem z powodu znanej podatności Pillow. PR #1 pozostaje otwarty. Warunkiem scalenia jest usunięcie podatności Pillow, ponowienie audytu zależności oraz zaliczenie wymaganych kontroli CI. Workflow oczekuje na scalenie z `main`. [Przebieg Actions](https://github.com/matstanprojekty/Twitter_Automation_Public/actions/runs/51437957707) · [Zgłoszenie podatności Pillow](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)

## Przykłady zastosowań

### NAS vs. SAN po polsku i angielsku

1. **Research.** Zacznij od briefu, np. „Wyjaśnij początkującym studentom kierunków sieciowych różnicę między dostępem do plików przez NAS a dostępem blokowym przez SAN”. Przygotuj lokalne teksty źródłowe, proponowane twierdzenia i fragmenty dowodowe. Uruchom Research Engine, sprawdź dowody i zapisz decyzje o dopuszczeniu twierdzeń.
2. **Scenariusz.** Powiąż polski i angielski szkic z tym samym zatwierdzonym researchem demonstracyjnym. Obie wersje mają sześć scen o wspólnych identyfikatorach. Oceń narrację i instrukcje wizualne ręcznie. [Demonstracja scenariusza](docs/SCRIPT_PRODUCTION_ENGINE.md#demonstracja-nas-vs-san)
3. **Grafika i narracja.** Wyrenderuj plansze z polskiego i angielskiego manifestu. Uruchom każdy manifest audio z pasującym tekstem i głosem. Sprawdź wymowę terminów takich jak NAS, SAN i iSCSI w obu językach. Repozytorium zawiera przykłady grafiki i audio w obu wersjach. Angielską demonstrację z Piper zaakceptowano po ręcznym przeglądzie. Wymowa angielskich terminów w polskiej narracji wymaga dalszej pracy. [Audyt wymowy](docs/AUDIO_PRONUNCIATION_AUDIT.md)
4. **Napisy.** Uruchom dwujęzyczną demonstrację na syntetycznej ciszy WAV lub przygotuj lokalny pakiet do przeglądu z tekstu scen i odpowiadających im nagrań. [Demonstracja napisów](docs/SUBTITLE_ENGINE.md#demonstracja-nas-vs-san)
5. **Montaż, QA i przegląd.** Zmontuj każdy MP4 z indeksów grafiki i audio w tym samym języku. Przed przeglądem właściciela pipeline uruchamia wspólne QA dla MP4, oddzielnych napisów i wcześniejszych pakietów. Oceń wyjaśnienia, wymowę, synchronizację napisów, czytelność plansz i tempo w obu wersjach. Integracja napisów z rendererem i archiwizacja są w planach. Po końcowej akceptacji właściciel może opublikować materiał ręcznie.

Przykłady można uruchamiać jako poszczególne etapy lub lokalny pipeline z przygotowanymi danymi. Pełny przebieg od jednego pomysłu po planowane archiwum obu wersji językowych pozostaje przyszłym testem end-to-end.

### Inne przykłady

- **Seria szkoleń CCNA.** Użyj wspólnego słownika i motywu graficznego w lekcjach o VLAN-ach, routingu i podsieciach. Prowadź ewidencję źródeł i przeglądów dla każdej lekcji.
- **Infografiki IT.** Zamień udokumentowane porównanie techniczne w samodzielny diagram. Poprawioną planszę można wyrenderować ponownie i użyć z dotychczasowym audio.
- **Szkolenia dla organizacji.** Przygotuj moduły wdrożeniowe z kontrolowanymi źródłami, wyznaczonymi recenzentami i wersjonowanymi wydaniami do późniejszej aktualizacji.
- **Krótkie filmy edukacyjne do mediów społecznościowych.** Wykorzystaj zatwierdzone twierdzenia i grafiki w skrócie z układem dostosowanym do kanału. Oceń układ i przyszłe warianty napisów przed publikacją.

Wspólne manifesty, motywy i stałe identyfikatory scen ułatwiają zachowanie spójności rozbudowywanej serii. Po zmianie diagramu pipeline oznacza zależne etapy jako nieaktualne i przy jawnym ponowieniu może wykorzystać aktualną narrację.

## Infrastruktura, bezpieczeństwo i jakość

- **Inferencja i orkiestracja.** Lokalny pipeline koordynuje silniki i bramki akceptacji. Przyszłe integracje z OpenBot, agentami AI i API inferencyjnymi mogą dodać modele lokalne i zatwierdzone modele chmurowe, z doborem według wrażliwości danych, jakości i budżetu.
- **Mowa i multimedia.** Piper zapewnia lokalną syntezę mowy. Opcjonalny adapter REST ElevenLabs umożliwia oszacowanie zużycia offline i wymaga wyraźnego włączenia przed rzeczywistym wywołaniem. FFmpeg i FFprobe służą do konwersji, montażu i inspekcji technicznej mediów.
- **Przechowywanie.** Obecny workspace działa lokalnie i wymaga zaufanych procesów z prawami zapisu. Planowane archiwum może używać lokalnego magazynu lub NAS z kontrolą dostępu, kopiami zapasowymi, zasadami retencji i procedurą odtwarzania.
- **Kontrole jakości i bezpieczeństwa.** Lokalne testy automatyczne korzystają z syntetycznych materiałów i mocków HTTP. Uzupełnia je niezależny Code Review. PR #1 wprowadza na swojej gałęzi testy w GitHub Actions, skanowanie sekretów, audyt zależności i walidację workflow. Ocenę merytoryczną źródeł i gotowych materiałów prowadzą recenzenci na podstawie ustaleń z researchu i kontroli technicznych.
- **Zasady pracy.** Traktuj materiały wejściowe i wygenerowane jako niezaufane do czasu walidacji. Przechowuj sekrety poza Git i przed użyciem usługi zewnętrznej sprawdź, jakie dane opuszczą środowisko lokalne. Uzyskaj wyraźną zgodę właściciela na płatne operacje i dopilnuj końcowej akceptacji materiału przed wykorzystaniem lub ręczną publikacją. [Zasady bezpieczeństwa](docs/SECURITY.md)

## Uruchomienie lokalne

### Wymagania lokalne

- Python 3.13 lub 3.14. Silniki researchu, scenariusza i wideo korzystają z biblioteki standardowej.
- Pillow 13.0.0 do uruchomienia Graphic Production Engine i jego testów. Zobacz [stan CI](#stan-implementacji) w sprawie zgłoszonej podatności.
- Git.
- FFmpeg i FFprobe w `PATH`. Użyj kompilacji FFmpeg z enkoderami
  `libx264` i `aac`. Prototyp sprawdzono na FFmpeg i FFprobe 9.1.

W katalogu repozytorium utwórz i aktywuj lokalne środowisko. Przykład
dla Windows PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Przed samodzielnym kopiowaniem manifestów utwórz lokalny katalog wejścia.

```powershell
New-Item -ItemType Directory -Force workspace/input | Out-Null
```

### Uruchamianie Research Engine

Z głównego katalogu repozytorium uruchom demonstrację NAS vs. SAN na lokalnych
danych testowych albo przekaż własny manifest i źródła z `workspace/input/`.

```powershell
python -m src.research.demo
python -m src.research.engine moj-research.json
python -m unittest discover -s tests -p test_research_engine.py -v
```

Silnik sprawdza sumy SHA-256 źródeł i zgodność cytatów ze wskazanymi zakresami.
Po poprawnym przebiegu wypisuje ścieżkę do lokalnego indeksu pakietu.
Manifest v1 tworzy Research Package v2. Walidator odczytu sprawdza kompletność
i integralność pakietu, a operator zapisuje decyzję dla wybranego twierdzenia
przez `python -m src.research.approval` (Human-in-the-loop Approval).
Każde twierdzenie zaczyna bez decyzji o dopuszczeniu. Cytaty, deklarowany
werdykt i kolejka przeglądu pozostają dostępne dla operatora.
[Kontrakt pakietu i zapis decyzji](docs/RESEARCH_ENGINE.md#research-approval-v1)

### Uruchamianie Script Production Engine

Zapisz Script Manifest v1 w `workspace/input/` z identyfikatorem przebiegu researchu, sumą kontrolną pakietu badawczego i ręcznie przygotowanymi scenami.

```powershell
python -m src.script.engine produce my-script.json
python -m src.script.engine validate SCRIPT_RUN_ID
```

Indeks trafia do `workspace/output/script/`. Walidacja ponownie sprawdza pakiet badawczy i decyzje wykorzystane w scenariuszu. Pakiet scenariusza oczekuje na ręczny przegląd. W pipeline operator zapisuje decyzję poleceniem `decide-script`. [Kontrakt i dwujęzyczna demonstracja](docs/SCRIPT_PRODUCTION_ENGINE.md)

### Uruchamianie Media Production Engine

Z głównego katalogu repozytorium wygeneruj trzy plansze PNG, trzy syntetyczne
dźwięki WAV i manifest testowy. Następnie uruchom silnik i testy.

```powershell
python tests/generate_media_fixtures.py
python -m src.video.engine media-engine-demo/manifest.json
python -m unittest discover -s tests -p test_media_engine.py -v
```

W poleceniach użyj interpretera Python 3.13 lub 3.14 dostępnego w Twoim
środowisku. Generator tworzy `workspace/input/media-engine-demo/` przy
pierwszym uruchomieniu. Przy kolejnych renderach użyj tego samego manifestu.
Każdy przebieg otrzyma własny identyfikator i ścieżki wyjścia.

Silnik wypisuje ścieżkę do technicznie zweryfikowanego MP4. Raport leży obok
filmu w `workspace/output/<run_id>/`, a informacje do ręcznej akceptacji
w `workspace/review/<run_id>/`. W przypadku błędu silnik zwraca kod 1,
a diagnostyka trafia do `workspace/processing/<run_id>/`, jeśli katalog
przebiegu jest zapisywalny.

Aby użyć własnych materiałów, umieść je i manifest w `workspace/input/`,
a jako argument podaj ścieżkę manifestu względem tego katalogu. Opcja
`--workspace` pozwala wskazać inny katalog roboczy. Prototyp działa lokalnie,
bez pliku `.env`. [Kontrakt manifestu i raportu technicznego](docs/MEDIA_PRODUCTION_ENGINE.md)

### Uruchamianie Graphic Production Engine

Wygeneruj diagramy NAS i SAN oraz planszę porównawczą.

```powershell
python -m src.graphics.engine templates/infographics/nas-san.json
```

Polecenie wypisuje ścieżkę do indeksu `video-images.json` w katalogu
`workspace/input/graphics/<run_id>/`. W tym samym katalogu są plansze PNG
1920 × 1080. Pole `image` z indeksu można wstawić do sceny manifestu wideo.
[Instrukcja, format JSON i przykłady](docs/GRAPHIC_PRODUCTION_ENGINE.md)

### Uruchamianie Audio Production Engine

Po przygotowaniu zatwierdzonego środowiska Piper i lokalnego modelu głosu
uruchom syntezę trzech polskich narracji NAS vs. SAN.

```powershell
Copy-Item templates/audio/nas-san.json workspace/input/nas-san-audio.json
python -m src.audio.engine nas-san-audio.json --piper-python ./workspace/processing/piper-venv/Scripts/python.exe
```

Silnik wypisuje ścieżkę do `video-audio.json` w
`workspace/input/audio/<run_id>/`. Indeks zawiera ścieżki WAV PCM 16-bit,
48 kHz, mono po walidacji FFmpeg i FFprobe.
[Instalacja Piper, manifest, licencje i montaż demonstracji](docs/AUDIO_PRODUCTION_ENGINE.md)

Manifest może wskazywać głos osobno dla `pl-PL`, `en-US` i `en-GB`
oraz opcjonalny słownik wymowy. [Audyt wymowy, próbki i angielski NAS vs. SAN](docs/AUDIO_PRONUNCIATION_AUDIT.md)

#### Opcjonalna integracja ElevenLabs

Pole `tts.provider` wybiera `piper` lub `elevenlabs`. Manifesty demonstracyjne
pozwalają policzyć żądania i oszacować budżet w trybie `--dry-run` bez klucza
API. Rzeczywista synteza wymaga zatwierdzenia kosztu i zakresu, dostępu do
wybranego głosu oraz flagi `--allow-elevenlabs`. Ustaw limit kredytów
dedykowanego klucza także po stronie dostawcy.

```powershell
New-Item -ItemType Directory -Force workspace/input | Out-Null
Copy-Item templates/audio/nas-san-elevenlabs.json workspace/input/nas-san-elevenlabs.json
python -m src.audio.engine nas-san-elevenlabs.json --dry-run
```

[Konfiguracja klucza, limity, prawa i porównanie PL/EN](docs/ELEVENLABS_INTEGRATION.md)

### Quality Assurance Engine

```powershell
python -m src.qa.demo --workspace workspace/processing/qa-demo both
python -m src.qa.engine --workspace workspace --manifest qa.json
python -m src.qa.engine --workspace workspace --validate RUN_ID
```

Pierwsze polecenie uruchamia pokaz offline PL/EN. Dla istniejącego projektu
zapisz w `workspace/input/` manifest QA z zakresem i referencjami do wybranych
przebiegów. Wynik techniczny zachowuje ręczny przegląd i blokadę przekazania
produkcyjnego. [Manifest, pakiet i kody wyjścia](docs/QUALITY_ASSURANCE_ENGINE.md)

### Production Pipeline

Lokalny pipeline uruchamia siedem silników na przygotowanych wejściach.
Zatrzymuje się na decyzjach o twierdzeniach i scenariuszu, sprawdza aktualność
zależności przy wznowieniu i kieruje pakiet do właściciela po pełnym QA.

```powershell
python -m src.pipeline.engine --workspace workspace create production.json
python -m src.pipeline.engine --workspace workspace run RUN_ID
python -m src.pipeline.demo --workspace workspace/processing/pipeline-demo both --simulate-operator
```

Automatyczna demonstracja NAS vs. SAN używa syntetycznych WAV i symulowanych
decyzji. Raport pipeline’u pokazuje ponownie zweryfikowany status QA i flagi
kompletności. Gdy weryfikacja jest niedostępna, raport zwraca `qa: null`,
a kod etapu QA wyjaśnia blokadę.
[Kontrakty i polecenia operatora](docs/PRODUCTION_PIPELINE.md)

### Demonstracja dostawcy LLM

```powershell
python -B -m src.llm.demo
```

Osobny pokaz NAS vs. SAN wypisuje symulowane propozycje badawcze i
scenariuszowe w PL i EN. Działa offline z biblioteką standardową Pythona
i zapisuje wynik wyłącznie na standardowym wyjściu. [Polityka wykonania i scenariusze](docs/LLM_PROVIDER_ABSTRACTION.md)

### Konfiguracja

Demonstracje lokalne działają bez `.env`. Plik `.env.example` pokazuje nazwy
zmiennych z pustymi wartościami. Przy zatwierdzonej syntezie ElevenLabs
przekaż klucz w zmiennej środowiskowej procesu `ELEVENLABS_API_KEY`. Szczegóły środowiska i
materiały robocze przechowuj zgodnie z [zasadami bezpieczeństwa](docs/SECURITY.md).

### Testowanie

```powershell
python -m unittest discover -s tests -v
```

Zestaw testów używa lokalnego FFmpeg/FFprobe
oraz odpowiedzi HTTP z mocków. Na Windows test rzeczywistego dowiązania
symbolicznego może zostać pominięty z powodu uprawnień. Cztery testy
lokalnej syntezy Piper uruchamia się osobno po wskazaniu istniejącej
instalacji i modeli. [Testy Piper](docs/AUDIO_PRODUCTION_ENGINE.md#testy-i-zakres-zmian)

### Katalogi

- `agents/` — zakres odpowiedzialności i materiały dla ról agentów.
- `config/` — ustawienia projektu i środowisk.
- `workflows/` — definicje przyszłych, kontrolowanych przepływów.
- `src/` — siedem silników produkcyjnych, lokalny pipeline i osobna warstwa dostawców LLM.
- `templates/` — szablony infografik, filmów i miniaturek.
- `prompts/` — prompty i instrukcje agentów.
- `tests/` — testy automatyczne i generator lokalnych materiałów testowych.
- `docs/` — dokumentacja architektury, planu i bezpieczeństwa.
- `workspace/` — lokalne materiały wejściowe, pośrednie, wyjściowe i do
  przeglądu; wszystkie wygenerowane materiały zapisuj wyłącznie w
  odpowiednich podkatalogach tego katalogu. Zawartość jest ignorowana przez
  Git, z wyjątkiem plików `.gitkeep`.

## Licencja

Copyright 2026 Mateusz Stańczyk.

Własny kod projektu, do którego właściciel posiada prawa do udzielenia
licencji, jest objęty [Apache License 2.0](LICENSE) (`Apache-2.0`).
Wersjonowane materiały demonstracyjne są udostępniane za zgodą właściciela.
Warunki korzystania z zależności, modeli, fontów i usług określają ich dostawcy.
[Licencje i pochodzenie zasobów](docs/THIRD_PARTY_LICENSES.md)
