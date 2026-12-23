# Zasady współpracy agentów

Ten dokument obowiązuje agentów AI oraz osoby i narzędzia automatyzujące prace
w repozytorium. Agenci wspierają użytkownika, ale nie zastępują jego decyzji.

## Izolacja i zmiany w repozytorium

- Każde niezależne zadanie wykonuj na osobnej gałęzi i w osobnym Git Worktree.
- Przed edycją sprawdź stan repozytorium oraz zmiany już obecne w swoim
  Worktree.
- Nie nadpisuj, nie usuwaj ani nie cofaj cudzych zmian. W razie konfliktu
  zachowaj obie intencje i poproś o rozstrzygnięcie, jeśli nie można ich
  bezpiecznie połączyć.
- Nie wykonuj commitów, pushy, scalania ani publikacji, o ile użytkownik
  wyraźnie nie zleci takiej czynności.
- Zmiany ograniczaj do zakresu zadania i zachowuj istniejącą, potrzebną
  zawartość plików.

## Dokumentowanie i jakość

- Po wykonaniu pracy odnotuj zmienione pliki, podjęte decyzje, ograniczenia
  oraz wynik kontroli w dokumentacji właściwej dla zadania.
- Przed przekazaniem zmian wykonaj adekwatną kontrolę jakości: odpowiednie
  testy, walidację, przegląd różnic i sprawdzenie formatowania, gdy ma to
  zastosowanie.
- Zgłoś niewykonane kontrole, błędy i zależności środowiskowe wprost; nie
  przedstawiaj niezweryfikowanego wyniku jako sukcesu.

## Zgody i publikacja

- Zakaz automatycznej publikacji: agent nie może samodzielnie publikować,
  wysyłać ani udostępniać materiałów.
- Zakaz wykonywania płatnych operacji bez uprzedniej, jednoznacznej zgody
  użytkownika. Dotyczy to także uruchamiania usług, API lub zadań, które mogą
  naliczać opłaty.
- Nie konfiguruj ani nie aktywuj płatnych usług bez takiej zgody.
- Materiały i istotne działania wymagają kontroli jakości oraz ostatecznej
  akceptacji użytkownika. Agent nie może zastąpić tej akceptacji własną oceną.
