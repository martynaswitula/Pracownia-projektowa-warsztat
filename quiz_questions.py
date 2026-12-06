# -*- coding: utf-8 -*-
"""Pytania do finałowego quizu "Quiz Robotów" (slajd 13).

TU MOŻESZ ŁATWO ZMIENIAĆ, DODAWAĆ I USUWAĆ PYTANIA. Każde pytanie to słownik. Typy:

  "choice"   - wybierz jedną odpowiedź (2-4 opcje):
               {"type": "choice", "prompt": "...", "options": ["A", "B", "C", "D"], "answer": 1, "explain": "..."}
               answer = numer poprawnej opcji (liczone od 0)
  "tf"       - prawda czy fałsz:
               {"type": "tf", "prompt": "...", "answer": True, "explain": "..."}
  "order"    - ułóż w kolejności (podaj elementy w POPRAWNEJ kolejności, serwer sam je pomiesza):
               {"type": "order", "prompt": "...", "items": ["pierwszy", "drugi", "trzeci"], "explain": "..."}
  "match"    - połącz w pary (lewa strona i pasująca do niej prawa; serwer miesza prawą stronę):
               {"type": "match", "prompt": "...", "pairs": [["lewa 1", "prawa 1"], ["lewa 2", "prawa 2"]], "explain": "..."}
  "sort"     - posegreguj elementy do dwóch koszyków:
               {"type": "sort", "prompt": "...", "bins": ["Koszyk A", "Koszyk B"],
                "items": [["element", 0], ["inny element", 1]], "explain": "..."}      (0 = koszyk A, 1 = koszyk B)
  "estimate" - zgadnij liczbę (im bliżej, tym więcej punktów):
               {"type": "estimate", "prompt": "...", "answer": 250, "min": 0, "max": 1000, "step": 10,
                "tolerance": 250, "unit": "rzeczy", "explain": "..."}
               tolerance = o ile można się pomylić, żeby dostać jeszcze choć trochę punktów

Opcjonalnie w każdym pytaniu:  "seconds": 30  (czas na odpowiedź)   "double": True  (podwójne punkty)
Kolejność pytań w quizie = kolejność na tej liście (chyba że prowadzący zaznaczy "losowa kolejność").
"""

QUESTIONS = [
    {
        "type": "choice",
        "prompt": "Skąd sztuczna inteligencja wie, jak wygląda lewa i prawa dłoń?",
        "options": [
            "Ktoś opowiedział jej to słowami",
            "Uczy się na wielu przykładowych zdjęciach",
            "Ma w środku małego człowieka",
            "Zgaduje zupełnie losowo",
        ],
        "answer": 1,
        "explain": "Robot uczy się z przykładów. Im więcej zdjęć obejrzy, tym lepiej odróżnia lewą dłoń od prawej.",
    },
    {
        "type": "tf",
        "prompt": "Im więcej różnych przykładów dostanie robot do nauki, tym zwykle lepiej się nauczy.",
        "answer": True,
        "explain": "Dlatego zbieraliśmy zdjęcia wszyscy razem - dużo różnych dłoni to lepsza nauka!",
    },
    {
        "type": "order",
        "prompt": "Ułóż kroki uczenia robota w dobrej kolejności",
        "items": [
            "Zbieramy zdjęcia dłoni",
            "Przygotowujemy zdjęcia",
            "Trenujemy model",
            "Sprawdzamy, czy działa",
        ],
        "explain": "Najpierw dane, potem ich przygotowanie, trening, a na końcu test na nowych zdjęciach.",
    },
    {
        "type": "choice",
        "prompt": "Co robimy ze zdjęciami w kroku „przygotowanie danych”?",
        "options": [
            "Kolorujemy je kredkami",
            "Wycinamy samą dłoń i zmniejszamy zdjęcie",
            "Wysyłamy je e-mailem",
            "Wyrzucamy te ładne",
        ],
        "answer": 1,
        "explain": "Robot ma patrzeć na dłoń, a nie na tło - dlatego wycinamy dłoń i robimy z niej małe, równe obrazki.",
    },
    {
        "type": "match",
        "prompt": "Połącz pojęcie z jego znaczeniem",
        "pairs": [
            ["Dane", "Zdjęcia, z których robot się uczy"],
            ["Trening", "Robot szuka wzorców w danych"],
            ["Model", "Gotowy „mózg”, który potrafi zgadywać"],
            ["Test", "Sprawdzamy robota na nowych zdjęciach"],
        ],
        "explain": "Dane → trening → model → test. Tak powstaje każda sztuczna inteligencja.",
    },
    {
        "type": "estimate",
        "prompt": "Ile różnych rzeczy potrafi rozpoznać robot od rysunków?",
        "answer": 250, "min": 0, "max": 1000, "step": 10, "tolerance": 250, "unit": "rzeczy",
        "explain": "250 kategorii - od kota po ananasa. Wszystko spoza listy będzie dla niego zagadką!",
    },
    {
        "type": "choice",
        "prompt": "Robot napisał: „kot 87%”. Co to znaczy?",
        "options": [
            "Jest w 87% pewny, że to kot",
            "Kot ma 87% wąsów",
            "Rysunek jest skończony w 87%",
            "Narysowano 87 kresek",
        ],
        "answer": 0,
        "explain": "Procent to pewność robota. Robot nigdy nie mówi „na 100% wiem”, tylko „jestem pewny w tylu procentach”.",
    },
    {
        "type": "sort",
        "prompt": "Co pomaga, a co przeszkadza robotowi w rozpoznaniu rysunku?",
        "bins": ["Pomaga robotowi", "Przeszkadza robotowi"],
        "items": [
            ["Duży rysunek na całej kartce", 0],
            ["Wyraźne cechy (np. uszy i wąsy kota)", 0],
            ["Malutki rysunek w rogu", 1],
            ["Bazgroły bez kształtu", 1],
            ["Narysowane wszystkie ważne części", 0],
            ["Rysunek zupełnie innej rzeczy", 1],
        ],
        "explain": "Duży, wyraźny rysunek z charakterystycznymi częściami jest najłatwiejszy do rozpoznania.",
    },
    {
        "type": "tf",
        "prompt": "Robot rozumie, czym jest kot, tak jak człowiek.",
        "answer": False,
        "explain": "Robot nie wie, czym jest kot. Patrzy na linie, krzywe i proporcje i sprawdza, do którego wzoru rysunek pasuje.",
    },
    {
        "type": "estimate",
        "prompt": "Z ilu rysunków uczył się robot, zanim go poznaliście?",
        "answer": 20000, "min": 0, "max": 100000, "step": 1000, "tolerance": 25000, "unit": "rysunków",
        "explain": "Około 20 000 rysunków! Człowiek nie obejrzałby tylu przez całe wakacje.",
    },
    {
        "type": "choice",
        "prompt": "Narysowałeś dom, a robot odpowiedział „zamek”. Co to znaczy?",
        "options": [
            "Robot się zepsuł",
            "Robot się pomylił - czasem tak bywa",
            "Twój rysunek jest na pewno zły",
            "Dom i zamek to to samo",
        ],
        "answer": 1,
        "explain": "Robot zgaduje na podstawie wzorców, więc czasem się myli. Pomyłki są normalne, także u sztucznej inteligencji!",
    },
    {
        "type": "order",
        "prompt": "Ułóż kolejne etapy gry „Narysuj to!”",
        "items": [
            "Prowadzący wybiera, co rysujemy",
            "Odliczanie 5, 4, 3, 2, 1",
            "Wszyscy rysują",
            "Robot sprawdza rysunki",
            "Pokazujemy ranking",
        ],
        "explain": "Tak właśnie wyglądała nasza gra!",
    },
    {
        "type": "choice",
        "prompt": "Uczymy robota tylko na zdjęciach dłoni jednej osoby. Co może się stać?",
        "options": [
            "Będzie rozpoznawał wszystkie dłonie idealnie",
            "Gorzej rozpozna dłonie innych osób",
            "Zacznie rozpoznawać koty",
            "Nic, bo dłonie są takie same",
        ],
        "answer": 1,
        "explain": "Robot zna tylko to, co zobaczył. Dlatego dane powinny być różnorodne - dłonie różnych osób, w różnych miejscach.",
    },
    {
        "type": "match",
        "prompt": "Połącz robota z jego zadaniem",
        "pairs": [
            ["Robot od rysunków", "Rozpoznaje szkice"],
            ["Robot od dłoni", "Odróżnia lewą dłoń od prawej"],
            ["Asystent głosowy", "Rozumie, co do niego mówisz"],
            ["Auto, które jedzie samo", "Widzi znaki i pieszych"],
        ],
        "explain": "Sztuczna inteligencja jest wszędzie, ale każdy robot uczy się jednego konkretnego zadania.",
    },
    {
        "type": "choice",
        "double": True,
        "prompt": "PODWÓJNE PUNKTY! Narysujesz coś, czego nie ma na liście 250 rzeczy. Co zrobi robot?",
        "options": [
            "Powie „nie wiem” i się obrazi",
            "Wskaże to, co jest najbardziej podobne",
            "Sam dorysuje brakującą rzecz",
            "Wyłączy się",
        ],
        "answer": 1,
        "explain": "Robot zawsze wybiera z tego, co zna - więc wskaże rzecz najbardziej podobną. Dlatego bywa zabawnie!",
    },
]
