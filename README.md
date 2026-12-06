# Code Quest

**CodeQuest** to interaktywna, webowa platforma edukacyjna zaprojektowana z myślą o festiwalach nauki i dniach otwartych. Projekt łączy w sobie edukację, grywalizację oraz rywalizację w postaci ~~czytelnej~~ kodu spaghetti Full-Stack monolit.

## 🌟 Kluczowe Funkcjonalności
- **Zbieranie danych:** Uczestnicy przesyłają do systemu zdjęcia dłoni (lewa/prawa) wspomagane detekcją MediaPipe.
- **Trening AI i Testowanie:** Automatyczny proces trenowania modelu (MLPClassifier) w tle oraz widok testowy na żywo z obsługą braku dłoni w kadrze.
- **Zarządzanie zbiorem w Panelu Admina:**
  - Płynne powroty do kroków zbierania danych i automatyczne odświeżanie stanu.
  - Pływający tooltip z opóźnieniem (*hover intent*) umożliwiający podgląd pełnowymiarowej wersji zdjęcia wraz z pseudonimem autora.
  - Usuwanie pojedynczych próbek (za pomocą dyskretnego przycisku z krzyżykiem) oraz opcja czyszczenia całego zbioru.

## 🚀 Wymagania

Zanim uruchomisz projekt lokalnie, upewnij się, że masz zainstalowane:
- Python 3.x
- Menedżer pakietów `pip`
- Opcjonalnie: Docker (jeśli chcesz uruchamiać w kontenerze)

## 🛠️ Instalacja i Uruchomienie (Lokalnie - Python)

1. Sklonuj repozytorium:
   ```bash
   git clone https://gitlab.com/radoslaw.dlugolecki/codequest-rd.git
   ```
2. Przejdź do folderu projektu.
3. Zainstaluj wymagane zależności:
   ```bash
   pip install -r requirements.txt
   ```
4. Uruchom aplikację:
   ```bash
   python main.py
   ```

## 🐳 Uruchomienie przez Dockera

Jeśli wolisz uruchomić aplikację w kontenerze Docker:

1. Zbuduj lokalny obraz:
   ```bash
   docker build -t warsztat-app:latest .
   ```
2. Uruchom kontener, mapując port 8000:
   ```bash
   docker run -p 8000:8000 warsztat-app:latest
   ```

## 💻 Użycie

1. Po załadowaniu aplikacji przejdź w przeglądarce pod adres:
   `http://127.0.0.1:8000/admin`
2. Zaloguj się do panelu administratora: `admin/admin12` 🙈
3. Użytkownicy dołączają za pomocą adresu `http://127.0.0.1:8000/` – wystarczy podać imię lub pseudonim i kliknąć „Dołącz teraz”.
   W panelu administratora od razu widoczna jest liczba połączonych osób, a po najechaniu na miniaturę w galerii wyświetli się pełny podgląd zdjęcia i nick autora.

   ![Połączeni gracze](https://i.ibb.co/RGngP2ZF/Zrzut-ekranu-2026-10-21-171331.png)

4. Administrator może sterować przebiegiem warsztatów za pomocą przycisków w panelu lub włączyć automatyczne przełączanie slajdów zgodnie z konfiguracją w pliku `steps.json`.
   ![Panel admina](https://i.ibb.co/yBpMs7LG/Zrzut-ekranu-2026-10-21-171944.png)
   ![steps](https://i.ibb.co/S425pgp7/Zrzut-ekranu-2026-10-21-172327.png)