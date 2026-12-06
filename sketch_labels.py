"""Polskie nazwy klas modelu rozpoznającego rysunki (zbiór TU-Berlin, 250 kategorii).

Klucze to angielskie nazwy klas (pisownia nie musi być idealna - przed porównaniem
nazwy są normalizowane: małe litery, bez myślników, podkreśleń i nawiasów).
Jeśli jakaś klasa modelu nie ma tu tłumaczenia, aplikacja pokaże jej angielską nazwę,
a test_sketch.py wypisze takie klasy.
"""
import re

# Klasy, których NIE pokazujemy dzieciom (model nigdy ich nie zwróci).
# Możesz dowolnie edytować tę listę - np. zostawić ją pustą: BLOCKED_RAW = []
BLOCKED_RAW = [
    "cigarette", "ashtray", "pipe (for smoking)", "lighter",
    "revolver", "rifle", "grenade", "syringe",
    "beer-mug", "wine-bottle", "wineglass",
]

PL_RAW = {
    "airplane": "samolot",
    "alarm clock": "budzik",
    "angel": "anioł",
    "ant": "mrówka",
    "apple": "jabłko",
    "arm": "ręka",
    "armchair": "fotel",
    "ashtray": "popielniczka",
    "axe": "siekiera",
    "backpack": "plecak",
    "banana": "banan",
    "barn": "stodoła",
    "baseball bat": "kij bejsbolowy",
    "basket": "koszyk",
    "bathtub": "wanna",
    "bear (animal)": "niedźwiedź",
    "bed": "łóżko",
    "bee": "pszczoła",
    "beer-mug": "kufel",
    "bell": "dzwonek",
    "bench": "ławka",
    "bicycle": "rower",
    "binoculars": "lornetka",
    "blimp": "sterowiec",
    "book": "książka",
    "bookshelf": "regał",
    "boomerang": "bumerang",
    "bottle opener": "otwieracz do butelek",
    "bowl": "miska",
    "brain": "mózg",
    "bread": "chleb",
    "bridge": "most",
    "bulldozer": "buldożer",
    "bus": "autobus",
    "bush": "krzak",
    "butterfly": "motyl",
    "cabinet": "szafka",
    "cactus": "kaktus",
    "cake": "ciasto",
    "calculator": "kalkulator",
    "camel": "wielbłąd",
    "camera": "aparat fotograficzny",
    "candle": "świeczka",
    "cannon": "armata",
    "canoe": "kajak",
    "car (sedan)": "samochód",
    "carrot": "marchewka",
    "castle": "zamek",
    "cat": "kot",
    "cell phone": "telefon komórkowy",
    "chair": "krzesło",
    "chandelier": "żyrandol",
    "church": "kościół",
    "cigarette": "papieros",
    "cloud": "chmura",
    "comb": "grzebień",
    "computer monitor": "monitor",
    "computer-mouse": "myszka komputerowa",
    "couch": "kanapa",
    "cow": "krowa",
    "crab": "krab",
    "crane (machine)": "dźwig",
    "crane (bird)": "żuraw",
    "crocodile": "krokodyl",
    "crown": "korona",
    "cup": "filiżanka",
    "diamond": "diament",
    "dog": "pies",
    "dolphin": "delfin",
    "donut": "pączek",
    "door": "drzwi",
    "door handle": "klamka",
    "dragon": "smok",
    "duck": "kaczka",
    "ear": "ucho",
    "elephant": "słoń",
    "envelope": "koperta",
    "eye": "oko",
    "eyeglasses": "okulary",
    "face": "twarz",
    "fan": "wentylator",
    "feather": "pióro",
    "fire hydrant": "hydrant",
    "fish": "ryba",
    "flashlight": "latarka",
    "floor lamp": "lampa stojąca",
    "flower with stem": "kwiatek",
    "flying bird": "ptak w locie",
    "flying saucer": "latający talerz (UFO)",
    "foot": "stopa",
    "fork": "widelec",
    "frog": "żaba",
    "frying-pan": "patelnia",
    "giraffe": "żyrafa",
    "grapes": "winogrona",
    "grenade": "granat",
    "guitar": "gitara",
    "hamburger": "hamburger",
    "hammer": "młotek",
    "hand": "dłoń",
    "harp": "harfa",
    "hat": "kapelusz",
    "head": "głowa",
    "head-phones": "słuchawki",
    "hedgehog": "jeż",
    "helicopter": "helikopter",
    "helmet": "kask",
    "horse": "koń",
    "hot air balloon": "balon",
    "hot-dog": "hot dog",
    "hourglass": "klepsydra",
    "house": "dom",
    "human-skeleton": "szkielet",
    "ice-cream-cone": "lody w rożku",
    "ipod": "odtwarzacz muzyki",
    "kangaroo": "kangur",
    "key": "klucz",
    "keyboard": "klawiatura",
    "knife": "nóż",
    "ladder": "drabina",
    "laptop": "laptop",
    "leaf": "liść",
    "lightbulb": "żarówka",
    "lighter": "zapalniczka",
    "lion": "lew",
    "lobster": "homar",
    "loudspeaker": "głośnik",
    "mailbox": "skrzynka pocztowa",
    "megaphone": "megafon",
    "mermaid": "syrena",
    "microphone": "mikrofon",
    "microscope": "mikroskop",
    "monkey": "małpa",
    "moon": "księżyc",
    "mosquito": "komar",
    "motorbike": "motocykl",
    "mouse (animal)": "mysz",
    "mouth": "usta",
    "mug": "kubek",
    "mushroom": "grzyb",
    "nose": "nos",
    "octopus": "ośmiornica",
    "owl": "sowa",
    "palm tree": "palma",
    "panda": "panda",
    "paper clip": "spinacz",
    "parachute": "spadochron",
    "parking meter": "parkomat",
    "parrot": "papuga",
    "pear": "gruszka",
    "pen": "długopis",
    "penguin": "pingwin",
    "person sitting": "siedząca osoba",
    "person walking": "idąca osoba",
    "piano": "pianino",
    "pickup truck": "pickup",
    "pig": "świnia",
    "pigeon": "gołąb",
    "pineapple": "ananas",
    "pipe (for smoking)": "fajka",
    "pizza": "pizza",
    "potted plant": "roślina doniczkowa",
    "power outlet": "gniazdko",
    "present": "prezent",
    "pretzel": "precel",
    "pumpkin": "dynia",
    "purse": "torebka",
    "rabbit": "królik",
    "race car": "samochód wyścigowy",
    "radio": "radio",
    "rainbow": "tęcza",
    "revolver": "rewolwer",
    "rifle": "karabin",
    "rollerblades": "rolki",
    "rooster": "kogut",
    "sailboat": "żaglówka",
    "santa claus": "Święty Mikołaj",
    "satellite": "satelita",
    "satellite dish": "antena satelitarna",
    "saxophone": "saksofon",
    "scissors": "nożyczki",
    "scorpion": "skorpion",
    "screwdriver": "śrubokręt",
    "sea turtle": "żółw morski",
    "seagull": "mewa",
    "shark": "rekin",
    "sheep": "owca",
    "ship": "statek",
    "shoe": "but",
    "shovel": "łopata",
    "skateboard": "deskorolka",
    "skull": "czaszka",
    "skyscraper": "wieżowiec",
    "snail": "ślimak",
    "snake": "wąż",
    "snowboard": "snowboard",
    "snowman": "bałwan",
    "socks": "skarpetki",
    "space shuttle": "prom kosmiczny",
    "speed-boat": "motorówka",
    "spider": "pająk",
    "sponge bob": "SpongeBob",
    "spoon": "łyżka",
    "squirrel": "wiewiórka",
    "standing bird": "ptak (stojący)",
    "stapler": "zszywacz",
    "strawberry": "truskawka",
    "streetlight": "latarnia uliczna",
    "submarine": "łódź podwodna",
    "suitcase": "walizka",
    "sun": "słońce",
    "suv": "SUV",
    "swan": "łabędź",
    "sword": "miecz",
    "syringe": "strzykawka",
    "t-shirt": "koszulka",
    "table": "stół",
    "tablelamp": "lampka na biurko",
    "teacup": "filiżanka do herbaty",
    "teapot": "czajniczek",
    "teddy-bear": "miś pluszowy",
    "telephone": "telefon",
    "tennis-racket": "rakieta tenisowa",
    "tent": "namiot",
    "tiger": "tygrys",
    "tire": "opona",
    "toilet": "toaleta",
    "tomato": "pomidor",
    "tooth": "ząb",
    "toothbrush": "szczoteczka do zębów",
    "tractor": "traktor",
    "traffic light": "sygnalizacja świetlna",
    "train": "pociąg",
    "tree": "drzewo",
    "trombone": "puzon",
    "trousers": "spodnie",
    "truck": "ciężarówka",
    "trumpet": "trąbka",
    "tv": "telewizor",
    "umbrella": "parasol",
    "van": "furgonetka",
    "vase": "wazon",
    "violin": "skrzypce",
    "walkie talkie": "krótkofalówka",
    "wheel": "koło",
    "wheelbarrow": "taczka",
    "wheelchair": "wózek inwalidzki",
    "windmill": "wiatrak",
    "wine-bottle": "butelka wina",
    "wineglass": "kieliszek",
    "wrist-watch": "zegarek",
    "zebra": "zebra",
}


# Klasy TU-Berlin, które dla dziecka znaczą to samo - łączymy je w jedną odpowiedź
# (prawdopodobieństwa się sumują), np. model często zgaduje "roślina doniczkowa" dla kwiatka.
# Możesz dopisać własne grupy albo usunąć wszystkie: GROUPS_RAW = {}
GROUPS_RAW = {
    "kwiatek": ["flower with stem", "potted plant"],
    "ptak": ["flying bird", "standing bird"],
    "samochód": ["car (sedan)", "race car", "suv"],
    "telefon": ["cell phone", "telephone"],
    "kubek": ["mug", "cup", "teacup"],
    "człowiek": ["person sitting", "person walking"],
}


# Słowa, z których losuje gra "Narysuj to!" (rzeczy, które dzieci umieją narysować).
# Pełna lista (233 pozycje) jest dostępna w polu wyboru - tu tylko "łatwa" pula do losowania.
GAME_EASY = [
    "kot", "pies", "słońce", "dom", "drzewo", "ryba", "kwiatek", "motyl", "samochód", "rower",
    "księżyc", "jabłko", "banan", "ptak", "krowa", "świnia", "żaba", "kaczka", "koń", "słoń",
    "żyrafa", "rekin", "pająk", "ślimak", "wąż", "ananas", "truskawka", "pizza", "hamburger",
    "tęcza", "chmura", "namiot", "parasol", "krzesło", "stół", "łóżko", "książka", "klucz",
    "gitara", "kapelusz", "korona", "okulary", "zegarek", "budzik", "żarówka", "telewizor",
    "żaglówka", "statek", "samolot", "helikopter", "autobus", "pociąg", "balon", "bałwan",
    "grzyb", "kaktus", "palma", "liść", "marchewka", "pomidor", "gruszka", "winogrona", "dynia",
    "lody w rożku", "ciasto", "prezent", "dzwonek", "drabina", "oko", "ucho", "nos", "dłoń",
    "stopa", "twarz", "miś pluszowy", "pingwin", "sowa", "żółw morski", "krab", "ośmiornica",
    "delfin", "kangur", "lew", "tygrys", "małpa", "królik", "jeż", "wiewiórka", "kubek",
    "łyżka", "widelec", "nożyczki", "młotek", "laptop", "telefon", "zamek", "most", "wiatrak",
    "kościół", "latarka", "plecak", "torebka", "skarpetki", "koszulka", "spodnie", "but",
]


def normalize(name: str) -> str:
    """'Frying-Pan' -> 'frying pan', 'bear (animal)' -> 'bear animal'."""
    s = re.sub(r"[-_()]", " ", str(name).lower())
    return re.sub(r"\s+", " ", s).strip()


PL = {normalize(k): v for k, v in PL_RAW.items()}
BLOCKED = {normalize(k) for k in BLOCKED_RAW}
GROUP_OF = {normalize(m): name for name, members in GROUPS_RAW.items() for m in members}


def group_key(label: str) -> str:
    """Klucz grupy klas (klasy z jednej grupy łączymy w jedną odpowiedź)."""
    key = normalize(label)
    return "grupa:" + GROUP_OF[key] if key in GROUP_OF else key


def display_name(label: str) -> str:
    """Nazwa pokazywana dziecku: nazwa grupy albo polska nazwa klasy."""
    return GROUP_OF.get(normalize(label)) or polish_name(label)


def has_translation(label: str) -> bool:
    return normalize(label) in PL


def polish_name(label: str) -> str:
    """Polska nazwa klasy; gdy brak tłumaczenia - angielska nazwa."""
    key = normalize(label)
    if key in PL:
        return PL[key]
    return str(label).replace("_", " ").replace("-", " ")


def is_blocked(label: str) -> bool:
    return normalize(label) in BLOCKED


def all_polish_names() -> list[str]:
    """Posortowana lista polskich nazw klas widocznych dla dzieci."""
    names = [GROUP_OF.get(k, v) for k, v in PL.items() if k not in BLOCKED]
    return sorted(set(names), key=str.casefold)
