# Integracja ElevenLabs z Audio Production Engine

## Model i plan Free

Na pierwszy odsłuch polskiej narracji z angielskimi terminami technicznymi
wybierz `eleven_multilingual_v2`. Obsługuje polski i angielski, a ElevenLabs
opisuje go jako stabilny model do dłuższej narracji. Dobierz głos o naturalnym
polskim akcencie dla PL i angielskim dla EN, spośród głosów dostępnych przez
API na koncie. Model rozpoznaje język z tekstu i ignoruje `language_code`,
dlatego adapter pomija to pole. Wymowa skrótów i przejścia między językami
wymagają odsłuchu. Flash v2.5 stanowi szybszy wariant do ewentualnego
późniejszego porównania. [Modele i języki](https://elevenlabs.io/docs/overview/models)
[Referencja Create speech](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)

| Model obsługiwany przez adapter | PL i EN | Kredyty za znak w API | Znaki na żądanie |
| --- | --- | ---: | ---: |
| `eleven_multilingual_v2` | Tak | 1 | 10 000 |
| `eleven_flash_v2_5` | Tak | 0,5 | 40 000 |
| `eleven_turbo_v2_5` | Tak | 0,5 | 40 000 |

Dokumentacja wymienia też wielojęzyczne Eleven v4 i v3, w tym warianty
o mniejszym opóźnieniu. MVP obsługuje trzy powyższe modele ze zdefiniowanymi
stawkami. Free obejmuje 10 000 kredytów na cykl i ogranicza dostęp przez API
do głosów z Voice Library. Zweryfikuj dostępność wybranego głosu w swoim
planie przed zatwierdzeniem próby. [Cennik i zasady kredytów](https://elevenlabs.io/pricing)
[Cennik API i dostępność głosów](https://elevenlabs.io/pricing/api)

Adapter pobiera `mp3_44100_128`, czyli domyślny MP3 44,1 kHz przy 128 kb/s.
API oferuje też MP3 o niższym bitrate, np. `mp3_22050_32`. MP3 192 kb/s wymaga
Creator lub wyższego planu, a PCM i WAV 44,1 kHz wymagają Pro lub wyższego
planu. Docelowy WAV 48 kHz powstaje lokalnie.
[Formaty Create speech](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)

## Przebieg i manifest

`tts.provider: "elevenlabs"` wybiera `ElevenLabsProvider`. Piper pozostaje
lokalnym dostawcą w istniejących manifestach. Adapter implementuje
`TTSProvider.prepare` i `TTSProvider.synthesize`. Orkiestracja wylicza plan dla
wszystkich scen po zastosowaniu reguł wymowy. Każda scena oznacza co najwyżej
jeden HTTPS POST do `api.elevenlabs.io/v1/text-to-speech/{voice_id}`. JSON
zawiera tekst, model i opcjonalne ustawienia głosu. Biblioteka standardowa
Pythona weryfikuje certyfikat serwera. Adapter odrzuca przekierowania i nie
ponawia żądań. Waliduje status, typ, rozmiar i dane odpowiedzi. FFmpeg dekoduje
MP3 do WAV, po czym istniejący silnik normalizuje i sprawdza PCM 16-bit mono
48 kHz, −23 LUFS ±1 LU i szczyt do −1 dBTP. Indeks `video-audio.json`
zachowuje kontrakt Media Production Engine. Raport i indeks oznaczają dostawcę,
model, głos oraz warunki Free.
[Uwierzytelnianie](https://elevenlabs.io/docs/api-reference/authentication)
[Create speech](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)

W manifeście v1 pole `tts.voice` jest identyfikatorem głosu, a
`tts.parameters` przyjmuje następujące pola.

| Pole | Działanie |
| --- | --- |
| `model_id` | Domyślnie `eleven_multilingual_v2`. Dostępne modele podano powyżej. |
| `voice_settings` | Opcjonalne `stability`, `similarity_boost` i `style` w zakresie 0–1, `speed` w zakresie 0,7–1,2 oraz logiczne `use_speaker_boost`. Pominięte pola pozostają w gestii API. |
| `max_credits` | Lokalny próg zatrzymania dla przebiegu, od 1 do 2 000. Domyślnie 2 000. |
| `max_requests` | Domyślnie 10, dozwolony zakres 1–50. Manifesty demonstracyjne ustawiają 3. |
| `timeout_seconds` | Domyślnie 60 s na połączenie lub operację odczytu, dozwolony zakres 1–300 s. |

`tts.rights` pozostaje wymagane przez kontrakt v1. Dla ElevenLabs Free
wpisz dokładnie `ElevenLabs Free — wyłącznie testy niekomercyjne.`
Deklaracje komercyjne i niejednoznaczne zatrzymują przebieg przed
przygotowaniem adaptera. Raport zapisuje ograniczenia dostawcy w `rights`,
wynik w `rights_validation` i przyczynę w `rights_rejection_reason`.
Pole `requested_rights` zachowuje do 256 znaków deklaracji. Raport oznacza
skrócenie i pomija tekst ze znakami sterującymi lub rozpoznanym wzorcem
poświadczeń. Indeks montażowy zachowuje zaakceptowaną deklarację.
[Ustawienia głosu](https://elevenlabs.io/docs/api-reference/voices/settings/get)
[Zakres prędkości](https://elevenlabs.io/docs/help-center/product/core-capabilities/text-to-speech/can-i-change-the-pace-of-the-voice)

## Dry-run i budżet

```powershell
Copy-Item templates/audio/nas-san-elevenlabs.json workspace/input/nas-san-elevenlabs.json
Copy-Item templates/audio/nas-san-elevenlabs-en.json workspace/input/nas-san-elevenlabs-en.json
python -m src.audio.engine nas-san-elevenlabs.json --dry-run
python -m src.audio.engine nas-san-elevenlabs-en.json --dry-run
```

CLI wypisuje ścieżkę `workspace/processing/<run_id>/technical-report.json`.
Raport pokazuje liczbę znaków Unicode po podstawieniach oraz liczbę żądań.
Dry-run działa bez klucza, Internetu i narzędzi audio. Pozostawia wyłącznie
raport planu lub diagnostykę błędu. Tryb zdalny wymaga flagi
`--allow-elevenlabs`, którą stosuje się po zatwierdzeniu przebiegu.
W API Pythona przekaż `allow_elevenlabs=True` do `produce` albo do
`ElevenLabsProvider.prepare` przy bezpośrednim użyciu adaptera. Standardowy
adapter ponownie sprawdza zgodę i zaakceptowane prawa przed POST.
`produce` planuje dry-run na osobnej instancji wbudowanego adaptera bez
wywoływania metod adaptera przekazanego przez klienta.

Nazwa `elevenlabs` jest zarezerwowana dla `ElevenLabsProvider` i jego
podklas. Podklasy używane do syntezy przyjmują parametr `allow_elevenlabs`
w `prepare` i zachowują kontrolę transportu, gdy delegują do standardowej
implementacji. Dla każdego przebiegu używaj osobnej instancji. Przekazuj
wyłącznie zaufany kod. Rejestr i `local_provider_names` są deklaracjami
wywołującego. Izolacja niezaufanego kodu Pythona wymaga granicy poza procesem.

- `estimated_credits` oblicza koszt według stawki bazowej modelu.
  `reserved_credits` odkłada lokalnie 1 kredyt za znak również dla modeli ze
  zniżką. Przekroczenie budżetu albo liczby żądań zatrzymuje cały przebieg
  przed pierwszym żądaniem. ElevenLabs dopuszcza mnożniki dla głosów.
  Górną rezerwę można oprzeć na potwierdzonej maksymalnej stawce dla modelu
  i głosu, z uwzględnieniem zasad zaokrąglania. Adapter nie ma takich danych.
  Raport oznacza zakres `local_run`, nieustaloną maksymalną stawkę i limit
  klucza bez weryfikacji. MVP oferuje lokalny próg zatrzymania.
  [Mnożniki kosztu głosów](https://elevenlabs.io/docs/help-center/account/general/have-characters-changed)
- `reported_credits` sumuje prawidłowe koszty z nagłówków `character-cost`
  odpowiedzi HTTP 200, także wartości zerowe. `requests_without_reported_cost`
  liczy próby bez prawidłowo raportowanej wartości. Rozliczenie nieudanej
  syntezy trzeba sprawdzić w panelu konta przed ręczną próbą ponowną.
- `credits_counted_against_budget` obciąża budżet przed POST w wysokości
  1 kredytu za znak. Jeśli koszt raportowany jest wyższy, obciążenie rośnie
  o różnicę. Zero, niższy koszt, nieprawidłowy nagłówek i przerwanie żądania
  pozostawiają rezerwę. Adapter sprawdza limit przed następną próbą i
  przerywa, jeśli koszt raportowany przekroczy budżet. Pojedynczy POST może
  zużyć więcej kredytów niż lokalna rezerwa, zanim adapter odbierze odpowiedź.
  Przed zatwierdzeniem syntezy ustaw u dostawcy limit dedykowanego klucza
  zgodny z zatwierdzoną pulą. Limit klucza obejmuje użycie także między
  przebiegami. [Nagłówek kosztu](https://elevenlabs.io/docs/api-reference/introduction/#tracking-generation-costs)
  [Limity kluczy](https://elevenlabs.io/docs/overview/administration/workspaces/api-keys)

## Klucz i dane

1. Po zaakceptowaniu próby otwórz **API Keys** w panelu ElevenLabs i utwórz
   osobny klucz użytkownika. Ogranicz go do **Text to Speech**, ustaw limit
   kredytów do 2 000 i wybierz termin wygaśnięcia. Panel obsługuje także
   ograniczanie adresów IP. [Zarządzanie kluczami](https://elevenlabs.io/docs/overview/administration/workspaces/api-keys)
2. W **My Voices** skopiuj ID głosu dostępnego dla Twojego konta. W lokalnym
   pliku w `workspace/input` zastąp `voice-id-from-my-voices` tym ID.
   Przykładowy identyfikator działa do planowania. Synteza wymaga realnego
   ID obsługiwanego przez API na koncie Free.
   [Identyfikatory głosów](https://elevenlabs.io/docs/help-center/product/voices/my-voices/how-do-i-access-eleven-labs-default-voices)
3. W PowerShell 7.2 lub nowszym ustaw klucz tylko dla bieżącej sesji.
   `Read-Host -MaskInput` ukrywa wpisywaną wartość. Proces Pythona odczyta
   ją z `ELEVENLABS_API_KEY` i użyje wyłącznie w nagłówku `xi-api-key`.
   `.env.example` zawiera pustą deklarację, a CLI czyta środowisko procesu.

   ```powershell
   $env:ELEVENLABS_API_KEY = Read-Host -Prompt 'Klucz API ElevenLabs' -MaskInput
   ```

   Po zatwierdzeniu konkretnej syntezy użyj `--allow-elevenlabs` z wybranym
   manifestem i usuń zmienną poleceniem
   `Remove-Item Env:ELEVENLABS_API_KEY` po zakończeniu.

W trybie zdalnym tekst narracji jest przesyłany do ElevenLabs wraz z wyborem
głosu i ustawieniami. Do prób używaj tekstów, które wolno przekazać usłudze.
W **Terms and privacy → Data use** można wyłączyć **Improve the models for
everyone** dla danych przesyłanych od tego momentu. Dane są nadal
przetwarzane na potrzeby usługi zgodnie z polityką prywatności. Tryb zerowej
retencji API jest dostępny dla Enterprise.
[Polityka prywatności](https://elevenlabs.io/privacy-policy)
[Ustawienia wykorzystania danych](https://elevenlabs.io/docs/help-center/legal/is-my-data-used-to-improve-eleven-labs-ai-models)
[Retencja w Create speech](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)

Dźwięk z Free jest w tym projekcie przeznaczony do prywatnych prób
niekomercyjnych. Zasady ElevenLabs dla ewentualnego późniejszego
niekomercyjnego udostępnienia wymagają atrybucji `elevenlabs.io` albo `11.ai`
w tytule. Publikacja pozostaje poza zakresem demonstracji.
[Warunki EOG](https://elevenlabs.io/terms-of-use-eu)
[Warunki publikowania i licencja](https://elevenlabs.io/docs/help-center/legal/can-i-publish-the-content-i-generate-on-the-platform)

## Porównanie NAS vs. SAN

| Manifest | Sceny | Znaki | Szacunek Multilingual v2 |
| --- | ---: | ---: | ---: |
| [PL](../templates/audio/nas-san-elevenlabs.json) | 3 | 879 | 879 kredytów |
| [EN](../templates/audio/nas-san-elevenlabs-en.json) | 3 | 862 | 862 kredyty |
| Łącznie | 6 | 1 741 | 1 741 kredytów |

1. Zacznij od PL. W kopii manifestu ustaw blok `tts` z lokalnego manifestu
   [Piper PL](../templates/audio/nas-san.json). Zachowaj identyczne pola
   `language` i `scenes`, w tym interpunkcję. Dla EN użyj głosu z
   [manifestu Piper EN](../templates/audio/nas-san-en.json) i pomiń pole
   `pronunciation_dictionary`. W próbie bazowej oba silniki dostają
   ten sam tekst bez reguł wymowy.
2. Po zaakceptowaniu próby porównaj znormalizowane ścieżki parami według
   identyfikatorów scen, z wyrównaną głośnością odsłuchu. Zapisz ocenę
   wymowy NAS, SAN, SMB, NFS, Ethernet, Fibre Channel i iSCSI oraz tempo,
   pauzy, naturalność i zrozumiałość. Zachowaj raporty i indeksy montażowe.
3. Jeżeli odsłuch wykaże problem, zapisz oddzielną próbkę z uzgodnioną
   korektą wymowy. Każde kolejne wywołanie ElevenLabs wymaga odrębnego
   oszacowania kosztu i akceptacji.

## Zakres zmian i weryfikacja

`src/audio/elevenlabs.py` zawiera adapter
i rozliczanie. `src/audio/engine.py` rejestruje dostawcę i obsługuje plan, a
`src/audio/processing.py` udostępnia dekodowanie jawnie wskazanego formatu
wejściowego. `tests/test_elevenlabs.py` pokrywa kontrakt API, raporty i
lokalny montaż z odpowiedzią MP3 z mocka. Adapter korzysta z biblioteki
standardowej Pythona.

Historyczny wynik dla MVP przed poprawkami Code Review PR #5.

| Interpreter silnika | Zestaw podstawowy | W tym ElevenLabs z mockami HTTP | Rzeczywista synteza Piper |
| --- | ---: | ---: | ---: |
| Python 3.13.14 | 69/69 | 15/15 | 4/4 |
| Python 3.14.0 | 69/69 | 15/15 | 4/4 |

W obu zestawach testów rzeczywistą syntezę PL i EN wykonywał istniejący
Piper 1.9.2 na Pythonie 3.14.0, uruchamiany przez badany interpreter
silnika. Pełny zestaw podstawowy uruchomiono poza piaskownicą z uwagi na
istniejący test złącza katalogowego Windows. Testy ElevenLabs używały
mocków HTTPS, lokalnego FFmpeg i FFprobe 9.1. Przed testami usunięto
`ELEVENLABS_API_KEY` ze środowiska uruchomienia bez odczytu i zablokowano
połączenia oraz rozwiązywanie nazw w Pythonie. Sprawdzenie Git
`git diff --check` zakończyło się poprawnie.

Dry-run obu manifestów wykazał 0 żądań i 0 zużytych kredytów.
Weryfikacja dokumentacji API z 21 grudnia 2026 r.

## Diagnostyka błędów HTTP

Raport zapisuje status, etap, liczbę prób i informację o rozliczeniu.
Zerowa wartość `reported_credits` przy wykonanym żądaniu może oznaczać brak
zgłoszonego kosztu. W przypadku HTTP 400 sprawdź format żądania oraz dostęp
klucza do głosu w swoim środowisku. Przed kolejną syntezą uzyskaj osobną
zgodę. [Dokumentacja API](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)

Pole `api_error` zawiera `http_status`, `code`, `description` i opcjonalne
`parameter`. Adapter obsługuje `detail.code` oraz starsze `detail.status`.
Kod i parametr pochodzą z list dozwolonych, a opis z lokalnego słownika.
Nierozpoznany kod jest zapisywany jako `null`. Odczyt diagnostyki jest
ograniczony do 8 KiB plus bajt kontrolny. Raport pomija surowe pola odpowiedzi,
w tym `detail.message`, i nie zapisuje danych uwierzytelniających.

Testy offline objęły oba formaty kodu, nieprawidłowe i zbyt duże odpowiedzi
oraz brak danych odbitych przez serwer w raportach i konsoli. Historycznie
zaliczono 69/69 testów, w tym 15 testów ElevenLabs, na obu interpreterach.
Sprawdzenie `git diff --check` przeszło poprawnie.

## Wynik kontroli próbki PL

Krótka próbka z opcjonalnego adaptera przeszła pełne dekodowanie i kontrolę
formatu WAV PCM 16-bit, 48 kHz, mono, głośności oraz true peak. Indeks
przeszedł kontrolę kontraktu Media Production Engine. W odsłuchu próbka
została zaakceptowana do dalszych testów niekomercyjnych. Jedno wcześniejsze
żądanie zakończyło się HTTP 400, a jego przyczyna i koszt pozostały
niepotwierdzone. Pomiary wywołania CLI i HTTPS obejmowały różne etapy
przetwarzania, więc nie dają porównania samej inferencji. Pełny test PL i EN
pozostaje w [roadmapie](ROADMAP.md#pełny-test-end-to-end).

## Audyt bezpieczeństwa i architektury

- Klucz jest pobierany ze środowiska procesu wyłącznie przy syntezie.
  `.env.example` zawiera pustą deklarację. Do zatwierdzonej próby używaj
  osobnego klucza TTS z ograniczeniami i datą wygaśnięcia.
- Adapter używa `HTTPSConnection` ze standardową weryfikacją certyfikatu
  i stałym hostem. Jeden POST na scenę, bez przekierowań i automatycznych
  ponowień. Walidacja obejmuje ID głosu, model, ustawienia, tekst oraz
  limity. Timeout dotyczy operacji gniazda, a limit treści audio wynosi
  16 MiB. Ograniczony odczyt diagnostyki odrzuca surowe pola i nagłówki.
- Dry-run zlicza wszystkie sceny przed syntezą. Tryb zdalny wymaga jawnego
  wyboru dostawcy i `--allow-elevenlabs`. Limity są egzekwowane na przebieg,
  a pulę między przebiegami zabezpiecza limit klucza po stronie dostawcy.
  Niepotwierdzone rozliczenie pozostaje oznaczone w raporcie.
- Piper pozostaje głównym dostawcą lokalnym w istniejących manifestach.
  Rejestr wybiera adapter zgodnie z kontraktem `TTSProvider`. Awaria zdalna
  kończy dany przebieg, a osobny przebieg Piper jest dostępny lokalnie.
  Obie ścieżki korzystają ze wspólnej normalizacji i kontroli audio, zaś
  indeks WAV zachowuje format wymagany przez Media Production Engine.
- MVP obsługuje dostępne modele z ustalonymi stawkami i licencję Free
  do prób niekomercyjnych. Użycie komercyjne wymaga odrębnej licencji
  i weryfikacji praw do głosu oraz materiału. Limit całkowitego czasu HTTP,
  pełne testy PL/EN i orkiestracja kosztów wielu przebiegów pozostają
  odrębnymi zagadnieniami. [Licencja i publikacja](https://elevenlabs.io/docs/help-center/legal/can-i-publish-the-content-i-generate-on-the-platform)

W audycie nie wykryto regresji wymagającej zmiany kodu. Wcześniejszy
brak szczegółów HTTP został rozwiązany przez `api_error` i testy mocków.

## Poprawki Code Review PR #5

Podstawą weryfikacji był `4c1119c`. Wszystkie cztery uwagi potwierdzono.

| Uwaga | Reprodukcja offline i poprawka |
| --- | --- |
| HIGH, zwalnianie rezerwy kredytów | Trzy sceny po 10 znaków, budżet 30. Odpowiedzi z kosztami 0 i 20 pozwalały wysłać trzeci POST. Po poprawce trzecie żądanie zostaje zablokowane przed połączeniem. Testy obejmują też koszt niższy od rezerwy, brak nagłówka, wartość ujemną, uszkodzony nagłówek, koszt przekraczający limit i przerwanie połączenia. |
| HIGH, autoryzacja adapterów | Zastępczy adapter pod nazwą `elevenlabs` otrzymywał wywołania `prepare` i `synthesize` bez zgody. Silnik sprawdza zarezerwowaną nazwę, typ adaptera i flagę przed jego wywołaniem. Własna podklasa działa po autoryzacji, a dodatkowy adapter lokalny wymaga kwalifikacji przez wywołującego. |
| MEDIUM, deklaracja praw | Próba z prawami komercyjnymi albo niejednoznacznymi docierała do mocka HTTPS. Kontrakt Free wymaga konkretnej deklaracji niekomercyjnej i odrzuca pozostałe przed syntezą. Raport rozdziela deklarację wejściową od praw dostawcy. |
| LOW, dokumentacja manifestu | Tabela w opisie Audio Production Engine wymieniała wyłącznie Piper. README i kontrakt opisują oba adaptery, parametry, budżet oraz prawa Free. |

Historyczna weryfikacja po pierwszych poprawkach adaptera.

| Interpreter silnika | Zestaw podstawowy | W tym ElevenLabs z mockami HTTP | Rzeczywista synteza Piper |
| --- | ---: | ---: | ---: |
| Python 3.13.14 | 77/77 | 23/23 | 4/4 |
| Python 3.14.0 | 77/77 | 23/23 | 4/4 |

Wynik obejmuje 69 wcześniejszych testów i 8 nowych regresji. Testy
uruchomiono bez klucza i z blokadą połączeń w Pythonie. Istniejące
manifesty v1 zachowały zgodność. Dry-runy PL, EN i krótkiej próbki
oszacowały odpowiednio 879, 862 i 121 kredytów. Wszystkie wykonały 0 żądań
i zużyły 0 kredytów.

## Weryfikacja 021C

| Interpreter silnika | Zestaw podstawowy | W tym ElevenLabs z mockami HTTP | Rzeczywista synteza Piper |
| --- | ---: | ---: | ---: |
| Python 3.13.14 | 83/83 | 28/28 | 4/4 |
| Python 3.14.0 | 83/83 | 28/28 | 4/4 |

Wynik obejmuje 77 wcześniejszych testów i sześć nowych regresji. Testy
uruchomiono na Windows z Pillow 13.0.0, blokadą sieci w Pythonie i bez
rzeczywistego klucza. Próby Piper użyły istniejącego środowiska Piper 1.9.2
i dostępnych modeli PL i EN-US. Testy grafiki, audio i montażu korzystały
z krótkich danych testowych.

Sześć szablonów audio w wersji 1 załadowało się poprawnie. Dry-run PL, EN-US
i EN-GB oszacował odpowiednio 879, 862 i 862 kredyty. Testy i dry-runy
wykonały 0 rzeczywistych żądań ElevenLabs i zużyły 0 kredytów.

Zmiany obejmują adapter i orkiestrację TTS, środowisko procesów multimedialnych,
raporty praw i przekazania indeksu oraz regresje w trzech modułach testowych.
Limit klucza pozostaje ustawieniem po stronie ElevenLabs. Testy nie potwierdzają
warunków konkretnego konta ani stawki wybranego głosu. `git diff --check`
przeszedł poprawnie.
