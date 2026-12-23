# Licencje komponentów zewnętrznych

Zakres licencji kodu projektu opisuje [README](../README.md#licencja).
Repozytorium zawiera pliki wymagań, adaptery, szablony i testy. Poniższe
środowiska wykonawcze, binaria, wagi i fonty są dostarczane osobno.

## Środowisko wykonawcze

| Komponent i wersja | Użycie i dostarczenie | Licencja i wymagania |
| --- | --- | --- |
| CPython 3.13 i 3.14 | Interpreter i biblioteka standardowa, instalowane oddzielnie. | Licencja PSF oraz licencje składników danej dystrybucji. Przed dołączeniem dystrybucji zachowaj jej informacje licencyjne. [Python 3.13](https://docs.python.org/3.13/license.html), [Python 3.14](https://docs.python.org/3.14/license.html) |
| Pillow 13.0.0 | Rasteryzacja grafiki i generator danych testowych. Instalowane z `requirements.txt`. | MIT-CMU. Przy redystrybucji zachowaj noty oraz sprawdź licencje bibliotek natywnych danego koła. [Licencja 13.0.0](https://github.com/python-pillow/Pillow/blob/13.0.0/LICENSE) |
| FFmpeg i FFprobe 9.1 | Osobne procesy wykorzystywane do dekodowania, renderowania oraz kontroli audio i wideo. Instalowane oddzielnie. | FFmpeg typowo stosuje LGPL-2.1-or-later, a opcje kompilacji zmieniają warunki. Testowany Gyan Full z `--enable-gpl`, `--enable-version3` i `libx264` podlega GPLv3 lub nowszej. Przed dystrybucją sprawdź źródła, noty, skład kompilacji i możliwe obowiązki patentowe dotyczące kodeków. [FFmpeg Legal](https://ffmpeg.org/legal.html), [Kompilacje Gyan](https://www.gyan.dev/ffmpeg/builds/) |
| Piper TTS 1.9.2 | Opcjonalna lokalna synteza przez osobno instalowany CLI z `requirements-audio.txt`. | GPL-3.0-or-later dla kodu Piper. Przed dołączeniem binariów, obrazu lub instalatora ustal obowiązki dotyczące kodu źródłowego i not dla konkretnej dystrybucji. [Wydanie 1.9.2](https://pypi.org/project/piper-tts/1.9.2/), [Licencjonowanie Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md) |
| ONNX Runtime i pathvalidate | Zależności Piper instalowane razem z nim. Piper deklaruje odpowiednio zakresy 1.x i 3.x. ONNX Runtime 1.32.0 odnotowano w środowisku testowym. | Oba projekty na MIT. Przy redystrybucji sprawdź licencje i noty dokładnych wersji oraz ich zależności. [Metadane Piper](https://github.com/OHF-Voice/piper1-gpl/blob/d38c23a6bfcd8f35341a01f44136883a622402bd/setup.py), [ONNX Runtime](https://github.com/microsoft/onnxruntime/blob/v1.32.0/LICENSE), [pathvalidate](https://github.com/thombashi/pathvalidate/blob/master/LICENSE) |
| eSpeak NG i g2pW | Składniki związane z fonemizacją w dystrybucji Piper. Projekt nie instaluje ich niezależnie. | eSpeak NG korzysta z GPLv3 lub nowszej, a konfiguracja budowy Piper zawiera notę Apache-2.0 dla g2pW. Przed redystrybucją sprawdź zawartość konkretnego koła, dołączone dane, wersje i noty. [eSpeak NG](https://github.com/espeak-ng/espeak-ng/blob/master/COPYING), [Metadane Piper](https://github.com/OHF-Voice/piper1-gpl/blob/d38c23a6bfcd8f35341a01f44136883a622402bd/setup.py) |

## Modele głosowe

Modele Piper i towarzyszące konfiguracje ONNX instaluje operator w
`workspace/input/voices/`. Oba głosy są używane w demonstracjach lokalnych.

| Głos i wersja | Dane treningowe | Wagi i materiały wynikowe |
| --- | --- | --- |
| `pl_PL-darkman-medium`, wariant medium, artefakt z sumą w dokumentacji audio | Karta wskazuje CC0 dla zbioru nagrań i bazę `nl_BE-rdh-medium`, również z danymi CC0. | Potwierdź warunki dla konkretnych wag u źródła przed ich redystrybucją. Publikacja nagrań wymaga osobnego sprawdzenia praw do głosu i tekstu. [Karta Darkman](https://huggingface.co/rhasspy/piper-voices/raw/main/pl/pl_PL/darkman/medium/MODEL_CARD), [Suma artefaktu](AUDIO_PRODUCTION_ENGINE.md#licencja-i-pochodzenie) |
| `en_US-joe-medium`, rewizja `0ca208afc2a2ee102b1e961e72e0a7e4907be3d0` | Karta przypiętej rewizji wskazuje CC0 dla zbioru oraz bazę `nl_BE-rdh-medium` z danymi CC0. Pobrany tekst karty zgadza się z udokumentowaną sumą. | Przed dystrybucją potwierdź uprawnienia do wag dokładnej rewizji i odrębne prawa do rezultatu. [Karta Joe](https://huggingface.co/rhasspy/piper-voices/raw/0ca208afc2a2ee102b1e961e72e0a7e4907be3d0/en/en_US/joe/medium/MODEL_CARD), [Rewizja i sumy](AUDIO_PRONUNCIATION_AUDIT.md#zweryfikowany-model-en-us) |

Zestawienie dostawcy opisuje łańcuch licencji danych treningowych.
Oznaczenie MIT dla kolekcji modeli oraz CC0 danych treningowych mają
osobny zakres od praw do konkretnego pliku wag i do publikacji narracji.
Cori i LJSpeech są w dokumentacji wariantami porównawczymi.
[Zestawienie OHF-Voice](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md)

## ElevenLabs

Opcjonalny adapter używa interfejsu REST v1 i biblioteki standardowej
Pythona. Zależność od usługi i identyfikatora modelu określa manifest.
SDK, modele, dane treningowe i wygenerowane próbki dostawcy nie są
dołączane do kodu. Uprawnienia do usługi, głosu i materiału wynikowego
wynikają z właściwego regulaminu, planu i praw do przekazanych treści.

Plan Free dopuszcza zastosowania niekomercyjne. W przypadku dopuszczonej
publikacji dostawca wymaga odpowiedniej atrybucji w tytule. Przed oceną
konkretnej próbki potwierdź warunki z chwili jej wygenerowania. Próba Free
pozostaje materiałem prywatnym. Licencja adaptera obejmuje uprawnienia
do jego kodu. [Warunki EOG](https://elevenlabs.io/terms-of-use-eu),
[Zasady publikacji ElevenLabs](https://elevenlabs.io/docs/help-center/legal/can-i-publish-the-content-i-generate-on-the-platform)

## Fonty, źródła i demonstracje

| Materiał | Użycie i dostarczenie | Prawa do potwierdzenia |
| --- | --- | --- |
| Segoe UI, Arial i DejaVu Sans | Grafikę renderuje Pillow z dostępnych fontów systemowych. Wersja zależy od systemu użytkownika. Fonty nie są dołączone. | Dla Segoe UI i Arial obowiązują warunki Microsoft właściwe dla danego pliku. Dla DejaVu obowiązują noty Bitstream Vera i Arev w odpowiednim zakresie. Sprawdź dozwolone użycie, osadzanie i redystrybucję przed dodaniem fontu do wydania. [Microsoft Font FAQ](https://learn.microsoft.com/en-us/typography/fonts/font-faq), [Licencja DejaVu](https://dejavu-fonts.github.io/License.html) |
| Materiały NAS vs. SAN i źródła IBM Think | Wersjonowane szablony zawierają teksty PL/EN, diagramy opisane danymi oraz odnośniki do zewnętrznych źródeł. Testy tworzą syntetyczne PNG i WAV. Wynikowe multimedia pozostają lokalne. | Potwierdź autorstwo i prawa do wersjonowanych tekstów i szablonów. Odnośniki do źródeł pozostają atrybucją, a cudze materiały podlegają warunkom danego źródła. Przed udostępnieniem nagrania lub renderu sprawdź także prawa do użytych cytatów, grafik, znaków, fontów i narracji. [IBM Think](https://www.ibm.com/think/topics/san-vs-nas) |
