# GitHub Actions CI

Workflow [CI](../.github/workflows/ci.yml) uruchamia się dla pull requestów
do `main`, pushy na `main` i ręcznych uruchomień przez `workflow_dispatch`.
PR testuje commit scalający zmiany z aktualną bazą, który GitHub przygotowuje
na potrzeby przebiegu. Nowszy przebieg tego samego PR lub pushu na tę samą
gałąź anuluje starszy. Ręczne przebiegi mają własne grupy współbieżności.

## Zadania i wyniki

| Standardowy runner x64 | Python | Nazwa kontroli |
| --- | --- | --- |
| `ubuntu-latest` (Ubuntu 26.04) | 3.13 | `Tests (ubuntu-latest, Python 3.13)` |
| `ubuntu-latest` (Ubuntu 26.04) | 3.14 | `Tests (ubuntu-latest, Python 3.14)` |
| `windows-2025` | 3.13 | `Tests (windows-2025, Python 3.13)` |
| `windows-2025` | 3.14 | `Tests (windows-2025, Python 3.14)` |

Każda z czterech pozycji ma limit 20 minut i kończy się niezależnie.
Instalacja korzysta z publicznych wheelów z `requirements.txt`, FFmpeg
z pakietu Ubuntu lub wydania Gyan 9.1 na Windows. Ubuntu instaluje też
DejaVu Sans. CI sprawdza FFmpeg, FFprobe, `libx264`, `aac` oraz
`libmp3lame` używany do syntetycznej próbki MP3. Przed testami przetwarza też
jedną syntetyczną klatkę z filtrem wczytanym z pliku. Etykieta
`ubuntu-latest` wskazuje obecnie Ubuntu 26.04 i jest rozpoznawana przez
przypięty actionlint 1.7.12. Ubuntu 26.04
dostarcza FFmpeg 8.0.1, który obsługuje składnię `-/filter_complex`
używaną przez silnik wideo. Ubuntu 24.04 dostarcza FFmpeg 6.1,
który tej składni nie obsługuje.
[Zmiana obrazu `ubuntu-latest`](https://github.com/actions/runner-images/issues/14748) ·
[Pakiet Ubuntu 26.04](https://packages.ubuntu.com/uk/resolute/ffmpeg) ·
[Składnia FFmpeg](https://ffmpeg.org/ffmpeg-filters.html) ·
[Binaria Windows i sumy SHA-256](https://github.com/GyanD/codexffmpeg/releases/expanded_assets/9.1)

Program uruchamiający wymaga wykrycia co najmniej 139 testów podstawowych.
`unittest` wypisuje nazwy testów, błędy i przyczyny pominięć. Windows może
pominąć test tworzenia dowiązania symbolicznego przy braku uprawnień. Ubuntu
pomija test połączenia katalogów Windows (junction). Cztery testy realnej
syntezy Piper są w oddzielnym katalogu `tests/real_tts/`.
[Lokalne testy Piper](AUDIO_PRODUCTION_ENGINE.md#testy-i-zakres-zmian)

Piąte zadanie, `Security and workflow checks`, działa na `ubuntu-24.04`
i ma limit 10 minut. Sprawdza
śledzone ścieżki, puste wpisy w `.env.example` oraz format zależności.
Gitleaks skanuje historię osiągalną z `HEAD` i pliki checkoutu. Używa
wbudowanych reguł i redaguje wyniki. Actionlint waliduje workflow, a
pip-audit sprawdza przypięte zależności w publicznej bazie PyPI. Każda
nieudana kontrola powoduje błąd zadania. `git diff --check` porównuje
scalenie PR z jego pierwszym rodzicem, push z jego poprzednim SHA,
a przy uruchomieniu ręcznym używa wspólnego przodka z `origin/main`
lub pierwszego rodzica, jeśli uruchamiany commit należy już do `main`.
Dla pierwszego commita punktem odniesienia jest puste drzewo.

## Narzędzia i koszty

| Narzędzie | Wersja i pochodzenie |
| --- | --- |
| Checkout | [actions/checkout v7.0.1](https://github.com/actions/checkout/releases/tag/v7.0.1), [`3d3c42e5aac5ba805825da76410c181273ba90b1`](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1) |
| Python | [actions/setup-python v7.1.0](https://github.com/actions/setup-python/releases/tag/v7.1.0), [`6d4fd22b20465ccc0f7354476588e8df7c9ca0e0`](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0) |
| Gitleaks | [8.30.1, CLI na licencji MIT](https://github.com/gitleaks/gitleaks/blob/v8.30.1/LICENSE), [sumy wydania](https://github.com/gitleaks/gitleaks/releases/expanded_assets/v8.30.1) |
| actionlint | [1.7.12, CLI na licencji MIT](https://github.com/rhysd/actionlint/blob/v1.7.12/LICENSE.txt), [sumy wydania](https://github.com/rhysd/actionlint/releases/expanded_assets/v1.7.12) |
| pip-audit | [2.10.1, CLI na licencji Apache-2.0](https://pypi.org/project/pip-audit/2.10.1/) |

Workflow używa wyłącznie standardowych runnerów GitHub-hosted, które są
bezpłatne dla repozytoriów publicznych. Gitleaks działa jako lokalny
program CLI bez klucza licencyjnego. Skanery oraz publiczne zapytania
pip-audit nie wymagają płatnej subskrypcji. CI nie publikuje materiałów
i nie przesyła wygenerowanych plików do magazynu artefaktów. Jeśli
repozytorium stanie się prywatne, wykorzystanie runnerów może podlegać
limitom i opłatom planu GitHub. [Standardowe runnery i rozliczenia](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)

## Bezpieczeństwo i ograniczenia MVP

- Token ma tylko `contents: read`, a checkout nie zachowuje poświadczeń.
  CI używa zdarzenia `pull_request`. Kroki testów nie dostają sekretów.
  Dane zdarzenia potrzebne do porównania Git są odczytywane ze zmiennych
  runnera lub JSON i przekazywane w cudzysłowach jako argumenty poleceń.
  PR może zmieniać workflow i skrypty kontrolne, dlatego przed
  zatwierdzeniem przebiegu z forka należy przejrzeć te zmiany i nowe
  zależności. [Zasady bezpieczeństwa GitHub Actions](https://docs.github.com/en/actions/reference/security/secure-use)
- Instalacja jest osobnym etapem. `requirements.txt` przyjmuje wyłącznie
  komentarze, puste wiersze i wpisy `pakiet==wersja` z PyPI. Wszystkie
  przyszłe zależności pośrednie potrzebne w podstawowym CI trzeba jawnie
  przypiąć w tym pliku. Workflow instaluje wheele bez automatycznego
  dociągania zależności i sprawdza środowisko przez `pip check`.
- Przed wykryciem testów program usuwa klucz ElevenLabs ze środowiska
  procesu i blokuje operacje sieciowe biblioteki `socket`. Testy ElevenLabs
  używają mocka `HTTPSConnection`. Ubuntu uruchamia testy i procesy potomne
  w osobnej przestrzeni nazw sieci bez interfejsu do sieci zewnętrznej.
  Przed startem testów sprawdza zmianę przestrzeni nazw oraz brak
  interfejsu poza loopbackiem.
  Windows zakłada reguły blokujące ruch wychodzący znanych programów
  używanych przez testy, czyli Pythona, FFmpeg, FFprobe i `cmd.exe`.
  Skrypt używa ścieżki z `setup-python`, plików z katalogu zweryfikowanego
  archiwum Gyan i systemowego `cmd.exe`. W sprawdzonej konfiguracji
  zapory porównuje `sys.executable` oraz wyniki `shutil.which` dla
  narzędzi multimedialnych z programami przypisanymi do reguł. Następnie
  uruchamia po ścieżkach z reguł `ffmpeg -version`, `ffprobe -version`
  i `cmd /d /c ver`. Błąd weryfikacji zatrzymuje testy. Ochrona obejmuje
  cztery wskazane pliki wykonywalne. Inne programy potomne wymagają
  osobnej oceny, a nieufny kod wymaga kontroli egress poza procesami PR.
- Testy tworzą krótkie syntetyczne materiały. Uruchomienie podstawowego
  zestawu nie wymaga modeli Piper, LLM, OpenBota, połączeń z prywatną
  infrastrukturą ani kredytów ElevenLabs.
- Kontrola ścieżek korzysta z wersjonowanych reguł ignorowania oraz
  dodatkowej listy typowych plików lokalnej konfiguracji, archiwów
  i formatów multimedialnych. Gitleaks wykrywa wzorce poświadczeń.
  Przegląd treści przed publikacją nadal jest potrzebny, zwłaszcza w
  przypadku materiałów pod niewyróżniającą się nazwą i plików binarnych.
  Wykrycie sekretu w publicznym PR wymaga reakcji opisanej w
  [SECURITY.md](SECURITY.md).
- Audyt dotyczy znanych podatności zależności wymienionych w
  `requirements.txt`. Wersje poprawek Pythona, pakietu FFmpeg na Ubuntu
  i obrazów runnerów mogą się zmieniać. Wersje i sumy pobieranych
  binariów należy aktualizować po sprawdzeniu kolejnych oficjalnych wydań.

### Weryfikacja reguł Windows i pomiar ruchu

Drugi przebieg potwierdził odczyt reguł z `ActiveStore` i dopasowanie
ścieżek na obu runnerach Windows. Lokalne regresje sprawdzają logikę
na atrapach cmdletów zapory. Kontrola efektywnej konfiguracji i uruchomienie
programów po właściwych ścieżkach nie mierzą przepływu pakietów.

Obecna macierz nie ma osiągalnego, odizolowanego odbiornika ruchu
testowego. Kontenery usług GitHub Actions wymagają runnera Linux,
a zagnieżdżona wirtualizacja nie ma gwarancji wsparcia na standardowych
runnerach. Punkt na tej samej maszynie badałby lokalny ruch loopback,
który Windows Filtering Platform odróżnia od ruchu do innego hosta.
Workflow pozostaje przy weryfikacji konfiguracji i nie wysyła próbnych
żądań do publicznych usług.
[Kontenery usług GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax) ·
[Runnery hostowane przez GitHub](https://docs.github.com/en/actions/concepts/runners/github-hosted-runners) ·
[Flagi Windows Filtering Platform](https://learn.microsoft.com/en-us/windows/win32/fwp/filtering-condition-flags-)

Do osobno zatwierdzonego pomiaru na jednorazowej maszynie Windows użyj
kontrolowanego odbiornika w odizolowanej sieci. Odbiornik ma zwracać
wyłącznie syntetyczną próbkę. Dla każdej badanej aplikacji potwierdź
odpowiedź przed utworzeniem blokady, po jej zastosowaniu potwierdź
odrzucenie połączenia i sprawdź niezależnym klientem, czy odbiornik dalej
odpowiada. Powiąż próbę z wpisem blokady WFP dla dokładnej aplikacji,
adresu i portu. Sam timeout nie wystarcza. Próbę należy ograniczyć do
programów, które same inicjują połączenie. Uruchomienie klienta przez
`cmd.exe` mierzy klienta, więc dla samego `cmd.exe` utrzymujemy
kontrolę reguły i uruchomienia pliku.

Skrypt zapamiętuje początkowy stan tylko tych profili, które skutecznie
włączył. Przy sprzątaniu usuwa reguły utworzone przez ten przebieg
i przywraca zmienione profile. Każda operacja ma osobną obsługę błędu.
Skrypt zgłasza wszystkie dodatkowe błędy sprzątania i zachowuje
pierwotny błąd kroku. Błąd samego sprzątania również kończy krok błędem.

### Powtarzalność instalacji i zakres audytu

`requirements.txt` przypina Pillow przez `==`. Instalacja jawnie wybiera
publiczne PyPI, dopuszcza tylko wheele i wyłącza automatyczne pobieranie
zależności pośrednich. Pin wersji pozwala pobrać różne wheele dla
wspieranych systemów i wersji Pythona. PyPI udostępnia SHA-256 każdego
pliku w metadanych wydania. Osobny etap hardeningu powinien zweryfikować
wheele dla czterech pozycji macierzy, zapisać ich sumy w przeglądanym
pliku blokady i instalować przy użyciu `pip --require-hashes`.
Zmiana formatu wymaga równoczesnej aktualizacji walidatora zależności.
[Instalacja z weryfikacją sum pip](https://pip.pypa.io/en/stable/topics/secure-installs/)

`pip-audit` ma przypiętą wersję, a jego zależności pośrednie są rozwiązywane
przy instalacji narzędzia. Dla narzędzi CI warto przygotować oddzielną
blokadę wraz z sumami, łącznie z zależnościami pośrednimi. Archiwa Gitleaks,
actionlint i FFmpeg dla Windows mają przypięte sumy. Pakiety FFmpeg i
fontów w APT są pobierane z bieżących indeksów Ubuntu. Przed przypięciem
konkretnych pakietów APT warto ustalić procedurę odświeżania poprawek
bezpieczeństwa i wybrać źródło umożliwiające odtworzenie wersji.

Obowiązkowy audyt obejmuje `requirements.txt`. Opcjonalny
`requirements-audio.txt` z Piperem i jego zależności pozostają poza
podstawowym CI. Włączenie osobnego audytu tego środowiska wymaga
osobnego przeglądu zakresu. Modele głosowe są poza audytem pakietów Python.

## Odtworzenie lokalne

Uruchom w katalogu worktree na Pythonie 3.13 albo 3.14, z FFmpeg i FFprobe
w `PATH`. Przykład używa Bash, również dostępnego w Git for Windows.

```bash
python .github/scripts/check_repository.py
python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: --no-deps -r requirements.txt
python -m pip check
ffmpeg -version
ffprobe -version
ffmpeg -hide_banner -encoders
python .github/scripts/run_tests.py
actionlint
git diff --check origin/main
```

`git diff` pomija jeszcze nieśledzone pliki. Dla każdego z nich można
użyć `git diff --no-index --check -- /dev/null ścieżka` przed dodaniem.
Lokalny program uruchamiający sprawdza blokadę połączeń Pythona bez zmian
w zaporze systemu. W CI obowiązują dodatkowe ograniczenia systemowe.

Do skanowania przygotuj oddzielny, czysty checkout testowanej wersji,
bez lokalnych materiałów. Użyj Gitleaks z oficjalnego wydania i sprawdź
sumę binariów przed użyciem. Audyt PyPI uruchom w osobnym środowisku
wirtualnym, z dostępem do publicznego indeksu.

```bash
scan_dir=$(mktemp -d)
printf '[extend]\nuseDefault = true\n' > "$scan_dir/defaults.toml"
touch "$scan_dir/.gitleaksignore"
opts=(--no-banner --redact=100 --config "$scan_dir/defaults.toml" --gitleaks-ignore-path "$scan_dir/.gitleaksignore" --ignore-gitleaks-allow)
gitleaks git "${opts[@]}" --log-opts='--full-history --diff-merges=first-parent HEAD' .
gitleaks dir "${opts[@]}" .
python -m pip --isolated install --index-url https://pypi.org/simple --only-binary=:all: pip-audit==2.10.1
python -m pip_audit --strict --disable-pip --no-deps -r requirements.txt
```

## Pierwsze uruchomienie i ochrona `main`

1. Po akceptacji właściciela przygotuj PR i sprawdź, czy repozytorium jest
   publiczne oraz dopuszcza przypięte GitHub Actions. W pierwszym przebiegu
   sprawdź wszystkie pięć zadań, w tym dostęp do narzędzi i izolację
   procesów na runnerach. Ręczne uruchamianie będzie dostępne, gdy
   definicja workflow znajdzie się na domyślnej gałęzi.
2. Przed scaleniem rozwiąż wykryte problemy, w tym zgłoszenie Pillow opisane
   poniżej. Po pierwszym zielonym przebiegu właściciel może ręcznie ustawić
   wszystkie pięć kontroli jako wymagane dla `main` i wybrać GitHub Actions
   jako źródło, jeśli GitHub udostępnia taki wybór. Wymagaj aktualności PR
   względem `main`, ponownej akceptacji po zmianie i zablokuj wymuszone
   pushe oraz usuwanie głównej gałęzi.
3. Przed scaleniem przejrzyj niezależnie kod, workflow i zależności.
   Zatwierdzanie przebiegów z forków i ostateczna akceptacja zmian
   pozostają decyzjami właściciela.

[Ochrona gałęzi](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) ·
[Ręczne uruchomienie workflow](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)

## Wyniki przebiegów GitHub

Drugi przebieg PR #1 zakończył się wynikiem **4/5**. Obie pozycje Ubuntu
zaliczyły po 138 testów, z jednym pominiętym testem punktu połączenia
katalogu Windows. Obie pozycje Windows zaliczyły po 139 testów i sześć
ówczesnych regresji zapory. Na Ubuntu potwierdzono osobną przestrzeń nazw
sieci. Na Windows potwierdzono konfigurację reguł dla czterech programów.
Gitleaks, actionlint, kontrola ścieżek i `git diff --check` przeszły.
Jedyny błąd pochodził z `pip-audit`.
[Drugi przebieg CI](https://github.com/matstanprojekty/Twitter_Automation_Public/actions/runs/51431468332)

Workflow wywołuje cztery skrypty z `.github/scripts/`. Python sprawdza
zawartość checkoutu i uruchamia podstawową regresję. Dwa skrypty PowerShell
ustawiają blokady Windows i testują ich logikę na atrapach. Dwa istniejące
testy silników wywołują FFmpeg i `cmd.exe` po rozwiązanych ścieżkach.
Kod i kontrakty silników zachowują dotychczasowe zachowanie.

## Status Pillow

Audyt lokalny wykrył CVE-2026-137940 w `Pillow==13.0.0`. Zgłoszenie
dotyczy operacji dzielenia całkowitego i modulo w `PIL.ImageMath`
na obrazach w trybie `I`. Przegląd importów i ścieżek przetwarzania
w `src/` i `tests/` nie wykazał wywołań tego modułu ani podatnych
operacji. Renderer tworzy obrazy RGB w pamięci, rysuje tekst i kształty
za pomocą `ImageDraw` i `ImageFont`, a następnie zapisuje PNG.
Testy graficzne otwierają wygenerowane PNG, a silnik wideo przekazuje
obrazy do FFmpeg. W sprawdzonym kodzie nie znaleziono ścieżki do
podatnych operacji. Ocena dotyczy wyłącznie tego zgłoszenia i
opiera się na przeglądzie kodu.

W dniu weryfikacji, 23 grudnia 2026, poprawionego wydania 13.1.0 wskazanego
w advisory nie było jeszcze na PyPI. Przypięcie pozostaje w repozytorium,
a kontrola blokuje przyjęcie zmian do czasu usunięcia zgłoszonej podatności.
Po opublikowaniu wydania z poprawką zaktualizuj zależność i ponów audyt
oraz testy macierzy. [Zgłoszenie Pillow](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) ·
[Wydania Pillow w PyPI](https://pypi.org/project/pillow/#history)

## Poprawki po przeglądzie 024C

Przygotowano osobny zestaw zmian 57 historycznych plików CRLF zgodnie
z `.gitattributes`. Każdy plik porównano bajtowo z odpowiednim blobem
sprzed normalizacji po zastosowaniu wyłącznie zamiany CRLF na LF.
`requirements.txt` przeszedł tę samą konwersję za zgodą właściciela.
Przypięcia pozostały identyczne. Licencja i oba pliki źródłowe Research
Engine zachowały bajty, a ich sumy SHA-256 nadal odpowiadają manifestowi.

Zaliczono wszystkie 11 regresji PowerShell, w tym przywrócenie zmienionych
profili, błąd włączania, niewykonywalne narzędzie i współwystępujące
błędy pracy oraz sprzątania. Pełny przebieg na Pythonie 3.14.0 dał 138
zaliczonych testów i jedno pominięcie symlinku z powodu uprawnień.
Uruchomił rzeczywiste pliki wykonywalne przy ograniczonym PATH i użył
atrap zapory. Actionlint, Gitleaks, kontrola ścieżek i `git diff --check`
z ustawieniami Linux przeszły. Świeżo wyeksportowane drzewo w osobnym
indeksie nie wykazało zmian przy `core.autocrlf=false` i `true`.
Macierz GitHub nadal obejmuje Pythona 3.13 i 3.14. Zmiany po 024C wymagają
kontrolowanego przebiegu na hostowanych runnerach.
