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
  narzędzi multimedialnych z programami przypisanymi do reguł.
  Błąd weryfikacji zatrzymuje testy. Nowe programy potomne wymagają
  ponownego przeglądu zabezpieczeń.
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

## Weryfikacja wdrożenia

Zmiana dodaje workflow i dwa skrypty kontrolne w `.github/` oraz tę
instrukcję. Aktualizuje też `README.md`, `SECURITY.md` i `ROADMAP.md`.
Kod i zestawy testów silników pozostały w wersji bazowej.

Lokalnie na Windows oba interpretery, Python 3.13.17 i 3.14.0, wykryły
po 139 testów. W każdym przebiegu 138 zaliczono, a test symlinku pominięto
z powodu uprawnień. Actionlint zweryfikował workflow, a Git Bash i
PowerShell sprawdziły składnię kroków. Sprawdzono cztery pozycje macierzy
oraz FFmpeg 9.1, FFprobe i trzy wymagane enkodery. Próba w piaskownicy
Windows zakończyła się błędami tworzenia dowiązań. Właściwe wyniki testów
pochodzą z powtórzeń poza tym ograniczeniem z aktywnym audytem operacji
sieciowych w Pythonie. Ubuntu, reguły zapory na runnerze Windows i pełny
przebieg GitHub Actions wymagają weryfikacji po otwarciu PR.

Gitleaks zakończył skan historii i proponowanego drzewa bez wykrycia
sekretów. W tym samym drzewie kontrola ścieżek i `git diff --check`
przeszły poprawnie. Próba z dwoma syntetycznymi wpisami w tymczasowym
indeksie potwierdziła blokadę prywatnych ścieżek, a próba DNS została
przerwana przez audyt Pythona przed wyszukaniem adresu.

W audycie 024A ponowiono oba przebiegi lokalne i otrzymano te same
wyniki. Actionlint potwierdził końcową macierz, a lokalny FFmpeg 9.1
przetworzył klatkę z filtrem wczytanym z pliku. Symulacja kroku Windows
potwierdziła, że wyłączony profil lub reguła dla niewłaściwego programu
przerywa krok przed uruchomieniem testów. Symulacja użyła atrap poleceń
zapory. Pierwszy przebieg na GitHubie ma potwierdzić rzeczywiste reguły
zapory, osobną przestrzeń nazw na Ubuntu i działanie pakietu FFmpeg
z obrazu Ubuntu. Klucze ElevenLabs ani LLM nie są potrzebne do kontroli.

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

## Poprawki po pierwszym przebiegu

W obu zadaniach Windows `Get-Command -CommandType Application` zwrócił
wiele dopasowań, a `New-NetFirewallRule` odrzucił tablicę jako wartość
`Program`. Skrypt `windows_offline.ps1` waliduje ścieżki plików i reguły
efektywne. Dwa testy modułów używają teraz jawnie rozwiązanych ścieżek
FFmpeg i `cmd.exe`, zgodnych z regułami w CI. Regresje uruchamiane przez
`test_windows_offline.ps1` obejmują wiele interpreterów w PATH, brak
pliku, katalog zamiast programu, ścieżkę względną, nieaktywną regułę
i filtr przypisany do innej ścieżki. Posługują się atrapami cmdletów
zapory i uruchamiają wyłącznie mały lokalny skrypt kontrolny.

Ubuntu wykryło CRLF w zmienionych liniach `README.md`, `docs/ROADMAP.md`
i `docs/SECURITY.md`. Lokalna konfiguracja Git traktowała końcowe CR jako
poprawne. Główne `.gitattributes` określa LF dla tekstu i chroni formaty
binarne. W tej zmianie przekonwertowano trzy wskazane dokumenty i dwa
edytowane pliki testów. Pozostałe historyczne bloby CRLF zostają w swoich
obecnych wersjach. Szerszą migrację warto wykonać osobno i skontrolować
przy niej dane, których sumy zależą od bajtów. Szczegółowa reguła dla
źródeł demonstracyjnych Research Engine i ich bajty pozostały bez zmian.

Lokalna regresja jest wykonywana na Pythonie 3.14. Obie wersje
interpretera nadal należą do macierzy GitHub Actions. Lokalne atrapy
sprawdzają dobór plików i zatrzymanie przed testami w razie błędu
konfiguracji. W lokalnym przebiegu na Pythonie 3.14.0 zaliczono 138
testów, pominięto test symlinku z powodu uprawnień, a sześć regresji
zapory przeszło. Sprawdzono składnię, Gitleaks, ścieżki, sumy źródeł
demonstracyjnych i `git diff --check` z ustawieniami Linux dla całego PR.
Pierwsze wykonanie nowego skryptu na rzeczywistych runnerach
ma potwierdzić reguły zapory. Oczekiwany błąd audytu Pillow pozostaje
blokujący do czasu zweryfikowania poprawionego wydania.
