# Audyt wymowy i wersji językowych

## Końcowa ocena ręczna NAS vs. SAN

Właściciel projektu zaakceptował techniczną implementację Audio Production
Engine MVP oraz angielską wersję filmu po odsłuchu.

| Wersja i głos | Status techniczny | Ocena odsłuchu i decyzja |
| --- | --- | --- |
| `en-US`, `en_US-joe-medium` z bazy rdh | PASS | **Zaakceptowany jakościowo** w filmie NAS vs. SAN. Ocena dotyczy wskazanej rewizji głosu i tego materiału. |
| `pl-PL`, `pl_PL-darkman-medium` | PASS | **Funkcjonalny technicznie, wymaga poprawy wymowy.** Wymowa angielskich terminów informatycznych w polskiej narracji pozostaje niezadowalająca. Polska wersja nie jest zaakceptowana jakościowo. |

`review.json` zapisuje stan przekazania materiału do odsłuchu jako
`pending_manual_review`. Tabela dokumentuje późniejszą decyzję właściciela.
Brytyjski wariant `en-GB` sprawdzono w testach deterministycznych wyboru głosu.
Próba rzeczywistej syntezy i odsłuch `en-GB` pozostają poza tym zakresem.

## Dobór modeli Piper

W demonstracji en-US użyto **`en_US-joe-medium` z nowej linii rdh**.
Ma amerykański fonemizator `en-us`, umiarkowany rozmiar i udokumentowane
pochodzenie nagrań. Dla en-GB kandydatem pozostaje **`en_GB-cori-high`**.

| Model | Język, format źródłowy i rozmiar | Przesłanki wyboru i pochodzenie |
| --- | --- | --- |
| `en_US-joe-medium` | en-US, 22,05 kHz, medium, 63,2 MB | Wersja z bazą rdh korzysta w obu etapach z danych CC0. Karta opisuje dane i trening, a prawa do wag zależą od trenera. OHF-Voice klasyfikuje tę wersję jako opartą na danych dopuszczających użycie komercyjne. [Karta i pochodzenie](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/joe/medium/MODEL_CARD), [plik ONNX](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/joe/medium/en_US-joe-medium.onnx), [konfiguracja](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/joe/medium/en_US-joe-medium.onnx.json) |
| `en_GB-cori-high` | en-GB, 22,05 kHz, high, 114 MB | Głos lektorki LibriVox wytrenowany od podstaw. Autor deklaruje public domain dla głosu w tej wersji, karta podaje to samo dla nagrań. Większy model do porównania naturalności na CPU. [Autor modelu](https://brycebeattie.com/files/tts/), [karta Cori](https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_GB/cori/high/MODEL_CARD), [plik ONNX](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_GB/cori/high/en_GB-cori-high.onnx) |
| `en_US-ljspeech-high` | en-US, 22,05 kHz, high, 114 MB | Alternatywa z kobiecym głosem, trenowana od podstaw. Dane LJ Speech i model według jego autora są w domenie publicznej. Konfiguracja zawiera ogólny fonemizator `en`, więc regionalną wymowę należy sprawdzić w odsłuchu. [Autor modelu](https://brycebeattie.com/files/tts/), [karta LJSpeech](https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/ljspeech/high/MODEL_CARD), [plik ONNX](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ljspeech/high/en_US-ljspeech-high.onnx) |

Oczekiwane sumy SHA-256 to
`abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2` dla Joe
i `470b4dd634c98f8a4850d7626ffc3dfc90774628eeef6605a6dd8f88f30a5903`
dla Cori High. Po zatwierdzeniu głosu należy sprawdzić sumę, konfigurację i kartę
danej wersji. Nazwa modelu może pozostać taka sama po zmianie bazy treningowej.
Dotyczy to zwłaszcza modeli historycznie wywodzących się z Lessac, którego
warunki ograniczają komercyjne użycie syntezy. Licencja GPL-3.0-or-later
dotyczy kodu Piper. Ocena gotowych nagrań uwzględnia prawa do głosu,
scenariusza i pozostałych materiałów filmowych.
[Licencjonowanie modeli](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md),
[łańcuchy treningowe](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md)

Adapter uruchamia ONNX Runtime na CPU Windows x64 i ładuje jeden głos na scenę.
Modele `high` mają większy plik i mogą wymagać więcej pamięci i czasu niż
`medium`. Rozmiar ONNX nie określa zużycia RAM. Pomiary dla Joe podano
poniżej. Wydajność pozostałych kandydatów pozostaje do sprawdzenia. Wyjściowy WAV jest
standaryzowany do 48 kHz. [Piper CLI](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md)

## Słownik i próbki A/B

Manifest v1 może zawierać opcjonalne `tts.pronunciation_dictionary` ze
ścieżką JSON względem `workspace/input`. Brak pola zachowuje wcześniejszy sposób
syntezy. [Słownik demonstracyjny](../templates/audio/pronunciation/nas-san.json)
zawiera profile z polem `language`, opcjonalnym `voice` i tablicą `rules`.
Reguła zawiera `term` oraz pojedyncze pole `replacement` lub `piper_ipa`.

```json
{
  "schema_version": 1,
  "profiles": [
    {
      "language": "pl",
      "rules": [{"term": "SMB", "replacement": "es em be"}]
    },
    {
      "language": "pl-PL",
      "voice": "pl_PL-darkman-medium",
      "rules": [{"term": "Fibre Channel", "piper_ipa": "fˈaɪbɝ tʃˈænəl"}]
    }
  ]
}
```

Wcześniejszą regułę tego samego terminu zastępuje kolejno profil regionu,
profil języka z wybranym głosem i profil regionu z wybranym głosem. Dopasowanie
jest dosłowne, z uwzględnieniem wielkości liter i granic wyrazu. Dzięki temu
`NAS` nie zmienia polskiego `nas`. Dłuższa fraza wygrywa od tego samego miejsca,
a wstawiona wymowa nie uruchamia kolejnych reguł. IPA przechodzi wyłącznie
do Piper i wymaga wskazania konkretnego głosu. Zapis fonemów trzeba dobrać
w odsłuchu, ponieważ polski model może przybliżać głoski angielskie.
[Fonemy w CLI Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md#raw-phonemes)

Silnik waliduje profile przed uruchomieniem TTS i odrzuca duplikaty, nieznane
pola, znaki sterujące, nadmiarowe dane i surowe bloki Piper w `replacement`.
Zmienia wyłącznie tekst przekazany adapterowi. Raport techniczny podaje
nazwę słownika i liczbę zamian w każdej scenie. Scenariusz pozostaje źródłem
grafik, podpisów i napisów.

[Manifest odsłuchu PL](../templates/audio/nas-san-pronunciation-pl.json)
obejmuje NAS, SAN, SMB, NFS, LUN, Fibre Channel, Ethernet, iSCSI oraz
LAN, IP, FCP i SCSI. Próbki A i B używają tego samego tekstu, głosu i ustawień.
A pomija opcjonalny słownik, a B go stosuje. Oryginalny polski film zachowano.
W nowym wariancie polskiego filmu do kopii manifestu dopisano słownik,
zachowując tekst każdej sceny.

## Wersja angielska NAS vs. SAN

**NAS vs. SAN**

Follow a file request to a NAS server and a block request to a SAN array.
Three diagrams show how SMB, NFS, Fibre Channel and iSCSI fit into those two
approaches.

Przygotowano [manifest narracji en-US](../templates/audio/nas-san-en.json)
i [manifest trzech plansz en-US](../templates/infographics/nas-san-en.json).
Plansze są generowane w istniejącym motywie `educational-dark`. Oba manifesty
zachowują identyfikatory polskich scen. Dla en-GB ustaw `language` na `en-GB`
w obu manifestach i wybierz brytyjski głos oraz jego opis praw w manifeście
audio. Demo sprawdza zgodność języków indeksów przed montażem. Dla starszego
indeksu polskiej demonstracji bez znacznika zakłada `pl`. Angielską narrację
wygenerowano po zatwierdzeniu modelu Joe. Wynik odsłuchu właściciela projektu
opisano w końcowej ocenie ręcznej.

### Zweryfikowany model en-US

Zainstalowano tylko `en_US-joe-medium` z `rhasspy/piper-voices`, z rewizji
`0ca208afc2a2ee102b1e961e72e0a7e4907be3d0`. Pliki zapisano pod
`workspace/input/voices/`. Karta potwierdza dane CC0 w zbiorze Joe oraz
w modelu bazowym `nl_BE-rdh-medium`. Karta opisuje licencje danych.
[Drzewo plików przypiętej rewizji](https://huggingface.co/rhasspy/piper-voices/tree/0ca208afc2a2ee102b1e961e72e0a7e4907be3d0/en/en_US/joe/medium)

| Plik źródłowy | Bajty | SHA-256 |
| --- | ---: | --- |
| `en_US-joe-medium.onnx` | 63 221 984 | `abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2` |
| `en_US-joe-medium.onnx.json` | 6 284 | `9b91a652090ffa8a49e36569afa9acc8ead2b3a22a950e8e6ca11914f3e85d56` |
| `MODEL_CARD` | 423 | `4b319248135916e8f5433ce7a9fe5271026b05cb598bab05807b22cb17fd129b` |

SHA-256 pliku ONNX zweryfikowano względem obiektu LFS tej rewizji, a
konfigurację i kartę porównano z identyfikatorami ich obiektów Git.
Lokalny zapis `en_US-joe-medium.provenance.json` zawiera adresy źródłowe,
sumy i konfigurację. Syntezę wykonano w istniejącym Piper 1.9.2 na CPU.
Model jest jednomówcowy, używa `en-us` w eSpeak i oddaje sygnał 22,05 kHz.
Manifest filmu ustawia `length_scale=1.04` i `sentence_silence=0.25` s.

[Manifest odsłuchu EN](../templates/audio/nas-san-pronunciation-en.json)
obejmuje zwykłą narrację oraz NAS, SAN, SMB, NFS, LUN, FCP, SCSI, iSCSI,
Fibre Channel, Ethernet, Network Attached Storage i Storage Area Network.
Wersje A i B korzystają z identycznego tekstu. W A pominięto opcjonalny
słownik, w B włączono reguły wspólne dla angielskiego. Raporty wykazały
odpowiednio 0/0/0 i 3/5/3 zamian. Nazwy Fibre Channel i Ethernet oraz pełne
nazwy NAS i SAN pozostawiono do odczytu przez angielski fonemizator.

### Wynik filmu en-US

| Scena | Synteza Piper | Narracja | WAV | Głośność | True peak |
| --- | ---: | ---: | ---: | ---: | ---: |
| NAS architecture | 2,795 s | 20,800 s | 1 996 914 B | −22,99 LUFS | −3,70 dBTP |
| SAN architecture | 2,385 s | 17,108 s | 1 642 484 B | −23,00 LUFS | −3,38 dBTP |
| NAS vs. SAN | 2,312 s | 20,139 s | 1 933 384 B | −23,00 LUFS | −2,74 dBTP |

W tym przebiegu wywołania Piper trwały łącznie 7,492 s, wliczając start
procesu i załadowanie głosu dla każdej sceny. Cały przebieg audio z FFmpeg
i FFprobe trwał 11,086 s, a montaż wraz z kontrolą filmu 15,134 s.
Narracja trwa 58,047 s. Film zawiera 1744 klatki 1920 × 1080 przy 30 FPS,
trwa 58,133 s i ma 2 147 355 B. Strumienie to H.264 i AAC stereo 48 kHz.

Zweryfikowano pierwszą i ostatnią klatkę każdej planszy, a okna próbek audio
blisko początku i końca sceny porównano z odpowiadającym WAV przy oczekiwanym
przesunięciu. Cięcia wypadają na klatkach 625 i 1139. Uzupełnienie ścieżki
do pełnej klatki wynosi poniżej 34 ms w każdej scenie. Oba strumienie MP4
zdekodowano w całości. Zgodność przypisania sprawdzono po identyfikatorach scen,
języku `en-US` i sumach plików przekazanych do montażu. Scenariusz zachował
identyczne bajty i 64 wcześniej istniejące artefakty zachowały sumy SHA-256.

| Artefakt | Ścieżka lokalna względem workspace |
| --- | --- |
| Film, raport techniczny i pomiary `english-validation.json` | `output/<run_id>/` |
| Rekord do ręcznej akceptacji filmu | `review/<run_id>/review.json` |
| WAV i raport techniczny audio | `output/<run_id>/` |
| Indeks audio en-US | `input/audio/<run_id>/video-audio.json` |
| Próbki A bez słownika | `output/<run_id>/` |
| Próbki B ze słownikiem | `output/<run_id>/` |

## Wyniki audytu technicznego

| Obszar | Sprawdzenie |
| --- | --- |
| Zależności i licencje | `pip check` nie zgłosił braków. Zainstalowane są Piper 1.9.2 (GPL-3.0-or-later), ONNX Runtime 1.32.0 (MIT) i FFmpeg/FFprobe 9.1. Słownik korzysta z biblioteki standardowej. Warunki redystrybucji FFmpeg zależą od kompilacji. [Piper](https://pypi.org/project/piper-tts/1.9.2/), [ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/main/LICENSE), [FFmpeg](https://ffmpeg.org/legal.html) |
| Ścieżki | Manifest, słownik i modele są ograniczone do lokalnych ścieżek pod `workspace/input`. Odrzucane są ścieżki absolutne, UNC, adresy URL, ścieżki z `..` i przekierowania poza katalog wejściowy. Używaj wyłącznie zatwierdzonych modeli. |
| Procesy i błędy | Piper dostaje listę argumentów bez powłoki i tekst z lokalnego pliku UTF-8. Limit startu Piper i FFprobe wynosi 30 s, a syntezy każdej sceny oraz pojedynczego wywołania FFmpeg audio 300 s. Brak głosu zawiera w diagnostyce język i nazwę modelu. |
| Głośność i integralność | Przyjęcie wymaga pełnego dekodowania, WAV PCM 16-bit mono 48 kHz, głośności −23 LUFS ±1 LU i szczytu do −1 dBTP. Relatywny indeks przekazania ma format akceptowany przez Media Production Engine. Nowy test montuje angielskie plansze z deterministycznym dźwiękiem testowym. |
| Przebiegi i Git | Nowe UUID chronią starsze wyniki. Indeks jest udostępniany dopiero po przejściu wszystkich scen. `git check-ignore` potwierdził wykluczenie modeli, ścieżek WAV, PNG i filmów MP4 zapisanych w workspace. |

Polskie próbki B zawierają odpowiednio 5, 5 i 4 przekształcenia.
Zmierzone wartości od −23,00 do −22,99 LUFS i od −5,91 do −3,95 dBTP
spełniły kryteria techniczne. Wynik końcowego odsłuchu PL pozostaje
negatywny w zakresie wymowy angielskich terminów informatycznych.

### Wyniki historyczne przed zapisaniem regresji PR #4

Przed dodaniem testów regresji z przeglądu PR #4 zestaw podstawowy liczył
51 testów, w tym 41 dotychczasowych i 10 dodanych w etapie obsługi wielu
języków. Po instalacji Joe przeszło **51/51 na Pythonie 3.13.14** i
**51/51 na Pythonie 3.14.0**. Osobny zestaw Piper na Pythonie 3.14.0
przeszedł wtedy **2/2**, po jednym teście dla PL i EN.

W etapie końcowej oceny MVP zestaw podstawowy ponownie przeszedł **51/51**
na Pythonie 3.13.14 (21,036 s) i 3.14.0 (19,919 s).
`git diff --check` zakończył się poprawnie.

## Weryfikacja uwag z przeglądu audio

Weryfikacja nie potwierdziła dwóch uwag o wysokim priorytecie.
[Testy silnika audio](AUDIO_PRODUCTION_ENGINE.md#testy-i-zakres-zmian)

- **Ścieżka WAV w Piper.** Kod źródłowy wydania 1.9.2 odpowiada
  zainstalowanemu CLI po normalizacji końców wierszy. `--input-file`
  wybiera wejście UTF-8. Bez `--output-dir` i `--output-raw` Piper otwiera
  ścieżkę podaną w `-f`. Próby PL i EN w pustych katalogach utworzyły
  dokładnie wskazany plik WAV o nazwie różnej od nazwy wejścia. Próba PL
  obejmuje polskie znaki i blok IPA. Istniejące testy integracyjne również
  tworzą nowe katalogi, a indeks audio powstaje dopiero po weryfikacji WAV.
  [Atestacje Piper 1.9.2](https://pypi.org/project/piper-tts/1.9.2/#files)
- **Język starszego manifestu grafiki.** `fields()` odrzuca nadmiarowe
  klucze. Walidacja języka uruchamia się, gdy pole występuje. Niezmieniony
  manifest NAS vs. SAN z `main` wyrenderował plansze. Jego indeks zachował
  dotychczasową strukturę, a montaż demonstracyjny odczytał brak pola jako
  polski, równoważny `pl-PL`. Poprawne znaczniki `pl-PL`, `en-US`
  i `en-GB` przechodzą walidację, a błędne wartości i typy są odrzucane.

Sprawdzenie starszego manifestu włączono do istniejącego testu indeksu
PNG w `tests/test_graphic_engine.py`. Ten plik sprawdza też poprawne
i błędne wartości języka. `tests/test_audio_languages.py` sprawdza zgodność
starszego indeksu z narracją PL i odrzucenie połączenia z audio EN.
Testy podstawowe korzystają z lokalnych szablonów i działają offline.
`tests/real_tts/test_piper.py` zawiera oddzielne testy dokładnej ścieżki
wyjściowej CLI oraz dotychczasowe testy pełnego przebiegu PL i EN. Zestaw
rzeczywistej syntezy uruchamia się jawnie z istniejącymi modelami.

### Aktualne wyniki po zapisaniu regresji PR #4

Po przeglądzie dodano trzy testy podstawowe i dwa testy dokładnej ścieżki
wyjściowej CLI.

| Zestaw | Interpreter | Wynik |
| --- | --- | ---: |
| Podstawowy | Python 3.13.14 | **54/54** |
| Podstawowy | Python 3.14.0 | **54/54** |
| Rzeczywista synteza Piper 1.9.2 | Python 3.14.0 | **4/4** |

Wyniki potwierdzono ponownym uruchomieniem obu zestawów.
W zestawie Piper są po dwa testy dla PL i EN. Bez ustawienia
`AUDIO_TEST_PIPER_PYTHON` wszystkie cztery są pomijane.
