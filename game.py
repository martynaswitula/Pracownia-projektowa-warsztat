"""Warsztat 2 - gra "Narysuj to!".

Przebieg rundy (całość steruje serwer, więc wszyscy widzą to samo i zegar jest wspólny):
  prepare  - 5 s odliczania ("Przygotuj się!"), słowo jest już widoczne
  drawing  - czas na rysowanie (domyślnie 60 s); kończy się wcześniej, gdy wszyscy klikną "GOTOWE"
             albo prowadzący kliknie "ZAKOŃCZ TERAZ"
  judging  - serwer prosi uczestników o rysunki, a potem rozpoznaje każdy z nich
  results  - ranking: im większy procent dla zadanego słowa, tym wyższe miejsce;
             rysunki, które robot rozpoznał jako coś innego, trafiają na koniec

Gra może składać się z kilku rund (seria). Za miejsce w rundzie są punkty (im wyżej, tym więcej,
remis = tyle samo punktów), a po ostatniej rundzie jest ranking końcowy (phase "final").
"""
import asyncio
import base64
import io
import json
import time

from PIL import Image

from sketch_labels import all_polish_names, GAME_EASY

PREPARE_SECONDS = 5
MIN_DRAW_SECONDS = 10
MAX_DRAW_SECONDS = 300
DEFAULT_DRAW_SECONDS = 60
JUDGE_WAIT_SECONDS = 8        # tyle czekamy na rysunki po zakończeniu czasu
THUMB_SIZE = (400, 300)       # miniatura rysunku w rankingu
MAX_IMAGE_CHARS = 4_000_000
MAX_ROUNDS = 10


def points_for(place: int, players: int) -> int:
    """Punkty za miejsce w rundzie: 1. miejsce = tyle punktów, ilu jest uczestników, każde następne o 1 mniej.

    Remis daje tyle samo punktów (bo ma to samo miejsce). Kto nic nie narysował, dostaje 0.
    Chcesz inną punktację (np. 10, 8, 6, 5, 4, 3, 2, 1)? Zmień tylko tę funkcję.
    """
    return max(1, players - place + 1)


def rank_totals(scores: dict) -> list:
    """{'nick': suma punktów} -> lista {'username','total','place'} (remis = to samo miejsce, kolejne przeskakuje)."""
    ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0].casefold()))
    out, prev, shared = [], None, 0
    for i, (name, total) in enumerate(ordered, start=1):
        if total != prev:
            shared, prev = i, total
        out.append({"username": name, "total": total, "place": shared})
    return out


def make_thumb(img: Image.Image):
    """Rysunek (PNG z przezroczystością) -> mała miniatura JPEG jako data URL."""
    rgba = img.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    bg.alpha_composite(rgba)
    rgb = bg.convert("RGB")
    rgb.thumbnail(THUMB_SIZE, Image.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, "JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), rgb.width, rgb.height


def shown_pct(v) -> float:
    """Procent tak, jak widzi go dziecko (zaokrąglony; 0,1-0,9% pokazujemy jako "<1%")."""
    v = float(v or 0.0)
    if v <= 0:
        return 0
    if v < 1:
        return 0.5
    return int(v + 0.5)


def rank_entries(entries: list) -> list:
    """Sortuje wyniki i nadaje miejsca (z remisami).

    Najpierw rysunki, które robot rozpoznał jako zadane słowo (od największego procentu),
    potem te, które rozpoznał jako coś innego (też od największego procentu dla zadanego słowa),
    na końcu puste kartki i brak rysunku. Miejsca dostają tylko rysunki ze statusem "ok".

    Remis: ten sam widoczny procent (i ta sama "zgadł / nie zgadł") = to samo miejsce.
    Następne miejsce jest przesunięte, jak w sporcie: 1, 1, 1, 4, 5...
    """
    order = {"ok": 0, "empty": 1, "missing": 2}
    entries = sorted(
        entries,
        key=lambda e: (
            order.get(e["status"], 3),
            0 if e.get("correct") else 1,
            -shown_pct(e.get("target_conf")),
            e["username"].casefold(),
        ),
    )
    place = 0
    prev_key = None
    for e in entries:
        if e["status"] == "ok":
            place += 1
            key = (bool(e.get("correct")), shown_pct(e.get("target_conf")))
            if key != prev_key:
                shared_place = place
                prev_key = key
            e["place"] = shared_place
        else:
            e["place"] = None
    return entries


class SketchGame:
    def __init__(self, manager, sketch_module, get_sem):
        self.m = manager
        self.sketch = sketch_module
        self.get_sem = get_sem          # funkcja zwracająca semafor (tworzony przy starcie serwera)
        self.round = 0
        self.phase = "idle"             # idle | prepare | drawing | judging | results
        self.word = None
        self.draw_seconds = DEFAULT_DRAW_SECONDS
        self.phase_end = None           # czas serwera (epoch, s), kiedy kończy się obecna faza
        self.ready = set()              # kto kliknął "GOTOWE"
        self.subs = {}                  # nick -> rysunek (PNG jako data URL)
        self.results = None
        self.used = []                  # słowa już wykorzystane w tej sesji
        self.series_total = 0           # ile rund ma gra (0 = gra jeszcze nie rozpoczęta)
        self.series_round = 0           # numer rundy w grze: trwającej albo następnej (gdy wybieramy słowo)
        self.scores = {}                # nick -> suma punktów
        self.history = []               # wyniki ukończonych rund (do rankingu końcowego)
        self.final = None
        self.task = None
        self._early = asyncio.Event()
        self._all_in = asyncio.Event()

    # ------------------------------------------------------------------ słowa
    def words(self) -> list:
        return self.sketch.visible_labels() or all_polish_names()

    def easy_words(self) -> list:
        allowed = {w.casefold() for w in self.words()}
        return [w for w in GAME_EASY if w.casefold() in allowed]

    def resolve_word(self, word):
        """Zwraca słowo w pisowni z listy (bez względu na wielkość liter) albo None."""
        wanted = str(word or "").strip().casefold()
        for w in self.words():
            if w.casefold() == wanted:
                return w
        return None

    # ------------------------------------------------------------------ pomocnicze
    def participants(self) -> set:
        return {i["username"] for i in self.m.connections.values() if i["username"] != "ADMIN"}

    def _state_msg(self, you_ready=None) -> str:
        msg = {
            "type": "GAME_STATE",
            "round": self.round,
            "phase": self.phase,
            "word": self.word,
            "draw_seconds": self.draw_seconds,
            "prepare_seconds": PREPARE_SECONDS,
            "phase_end": self.phase_end,
            "server_now": time.time(),
            "used": self.used,
            "series_total": self.series_total,
            "series_round": self.series_round,
            "rounds_done": len(self.history),
            "scores": self.scores,
        }
        if you_ready is not None:
            msg["you_ready"] = you_ready
        if self.phase == "results":
            msg["results"] = self.results
        if self.phase == "final":
            msg["final"] = self.final
        return json.dumps(msg, ensure_ascii=False)

    async def broadcast(self):
        msg = self._state_msg()
        for ws in list(self.m.connections):
            try:
                await ws.send_text(msg)
            except Exception:
                pass
        await self._send_progress()

    async def sync(self, websocket, username=None):
        """Odpowiedź na GAME_SYNC (nowo załadowany slajd, powrót po zerwaniu połączenia)."""
        try:
            await websocket.send_text(self._state_msg(you_ready=(username in self.ready) if username else None))
        except Exception:
            pass
        await self._send_progress()

    async def _send_progress(self):
        subs = sorted(self.subs)
        await self.m.send_to_admins(json.dumps({
            "type": "GAME_PROGRESS",
            "phase": self.phase,
            "ready": sorted(self.ready),
            "submitted": subs,
            "total": len(self.participants()),
        }, ensure_ascii=False))

    async def send_error(self, text: str):
        await self.m.send_to_admins(json.dumps({"type": "GAME_ERROR", "message": text}, ensure_ascii=False))

    def _set_phase(self, phase: str, seconds=None):
        self.phase = phase
        self.phase_end = time.time() + seconds if seconds else None

    # ------------------------------------------------------------------ polecenia
    async def start(self, word, seconds, rounds=None) -> None:
        if self.phase in ("prepare", "drawing", "judging"):
            await self.send_error("Runda już trwa. Zakończ ją albo anuluj.")
            return
        if self.phase != "idle":
            await self.send_error("Najpierw przejdź dalej (następna runda albo nowa gra).")
            return
        chosen = self.resolve_word(word)
        if not chosen:
            await self.send_error("Nie znam takiego słowa. Wybierz je z listy podpowiedzi.")
            return
        if not self.sketch.status()["ready"]:
            await self.send_error("Model rozpoznawania rysunków jeszcze się ładuje. Spróbuj za chwilę.")
            return
        try:
            seconds = int(seconds)
        except (TypeError, ValueError):
            seconds = DEFAULT_DRAW_SECONDS
        seconds = max(MIN_DRAW_SECONDS, min(MAX_DRAW_SECONDS, seconds))

        if self.series_total == 0:   # pierwsza runda: zaczynamy nową grę z wybraną liczbą rund
            try:
                n = int(rounds)
            except (TypeError, ValueError):
                n = 1
            self.series_total = max(1, min(MAX_ROUNDS, n))
            self.series_round = 1
            self.scores = {}
            self.history = []
            self.final = None

        self.round += 1
        self.word = chosen
        self.draw_seconds = seconds
        self.ready = set()
        self.subs = {}
        self.results = None
        self._early = asyncio.Event()
        self._all_in = asyncio.Event()
        if chosen not in self.used:
            self.used.append(chosen)
        self.task = asyncio.create_task(self._run(self.round))
        # pierwsza zmiana fazy wysyła sam _run

    async def _stop_task(self):
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        self.task = None

    async def cancel_round(self):
        """Anuluje trwającą rundę (bez punktów) i wraca do wyboru słowa dla tej samej rundy."""
        if self.phase not in ("prepare", "drawing", "judging"):
            return
        await self._stop_task()
        self.phase = "idle"
        self.phase_end = None
        self.word = None
        self.results = None
        self.ready = set()
        self.subs = {}
        await self.broadcast()

    async def on_leave(self):
        """Prowadzący wyszedł ze slajdu gry: przerywamy trwającą rundę, ale zachowujemy punkty."""
        await self.cancel_round()

    async def next_round(self):
        """Po wynikach rundy: przejście do wyboru słowa dla następnej rundy."""
        if self.phase != "results":
            return
        if self.series_round >= self.series_total:
            await self.send_error("To była ostatnia runda. Pokaż ranking końcowy.")
            return
        self.series_round += 1
        self.phase = "idle"
        self.word = None
        self.results = None
        self.ready = set()
        self.subs = {}
        await self.broadcast()

    async def show_final(self):
        """Ranking końcowy (po ostatniej rundzie albo wcześniej, gdy skończył się czas)."""
        if self.phase not in ("results", "idle") or not self.history:
            await self.send_error("Nie ma jeszcze wyników żadnej rundy.")
            return
        self.final = self._build_final()
        self.phase = "final"
        self.word = None
        self.results = None
        await self.broadcast()

    async def reset(self):
        """Nowa gra: zeruje rundy i punkty."""
        await self._stop_task()
        self.phase = "idle"
        self.phase_end = None
        self.word = None
        self.results = None
        self.final = None
        self.series_total = 0
        self.series_round = 0
        self.scores = {}
        self.history = []
        self.ready = set()
        self.subs = {}
        await self.broadcast()

    async def end_now(self):
        if self.phase == "drawing":
            self._early.set()

    async def mark_ready(self, username: str):
        if self.phase != "drawing":
            return
        self.ready.add(username)
        await self._check_early_end()
        await self._send_progress()

    async def submit(self, username: str, image):
        if self.phase != "judging":
            return
        if not (isinstance(image, str) and image.startswith("data:image/png;base64,") and len(image) < MAX_IMAGE_CHARS):
            return
        self.subs[username] = image
        if self.participants() <= set(self.subs):
            self._all_in.set()
        await self._send_progress()

    async def on_users_changed(self):
        """Ktoś dołączył albo wyszedł - przelicz, czy nie można już kończyć etapu."""
        if self.phase == "drawing":
            await self._check_early_end()
            await self._send_progress()
        elif self.phase == "judging":
            if self.participants() <= set(self.subs):
                self._all_in.set()
            await self._send_progress()

    async def _check_early_end(self):
        people = self.participants()
        if people and people <= self.ready:
            self._early.set()

    # ------------------------------------------------------------------ przebieg rundy
    async def _run(self, round_id: int):
        try:
            self._set_phase("prepare", PREPARE_SECONDS)
            await self.broadcast()
            await asyncio.sleep(PREPARE_SECONDS)

            self._set_phase("drawing", self.draw_seconds)
            await self.broadcast()
            try:
                await asyncio.wait_for(self._early.wait(), timeout=self.draw_seconds)
            except asyncio.TimeoutError:
                pass

            self._set_phase("judging", JUDGE_WAIT_SECONDS)
            await self.broadcast()
            if not (self.participants() <= set(self.subs)):
                try:
                    await asyncio.wait_for(self._all_in.wait(), timeout=JUDGE_WAIT_SECONDS)
                except asyncio.TimeoutError:
                    pass

            self.results = await self._judge()
            self._set_phase("results")
            await self.broadcast()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.phase = "idle"
            self.phase_end = None
            self.word = None
            await self.broadcast()
            await self.send_error("Coś poszło nie tak przy sprawdzaniu rysunków: " + str(e))

    async def _judge(self) -> dict:
        word = self.word
        subs = dict(self.subs)
        names = list(dict.fromkeys(list(subs) + sorted(self.participants())))
        sem = self.get_sem() or asyncio.Semaphore(2)

        async def one(name):
            data = subs.get(name)
            if data is None:
                return {"username": name, "status": "missing"}
            try:
                img = self.sketch.decode_data_url(data)
                thumb, tw, th = await asyncio.to_thread(make_thumb, img)
                async with sem:
                    res = await asyncio.to_thread(self.sketch.predict, img, 3, None, word)
            except Exception as e:
                print(f"[game] nie udało się ocenić rysunku {name}: {e}")
                return {"username": name, "status": "missing"}
            if res.get("empty"):
                return {"username": name, "status": "empty", "image": thumb, "w": tw, "h": th}
            top = res["top"][0]
            tgt = res.get("target") or {"confidence": 0.0, "rank": 999}
            return {
                "username": name,
                "status": "ok",
                "image": thumb,
                "w": tw,
                "h": th,
                "top_label": top["label"],
                "top_conf": top["confidence"],
                "target_conf": tgt["confidence"],
                "target_rank": tgt["rank"],
                "correct": tgt["rank"] == 1,
            }

        entries = rank_entries(list(await asyncio.gather(*(one(n) for n in names))))

        # punkty za miejsca (remis = te same punkty) i dopisanie ich do sumy
        players = len(entries)
        round_points, images = {}, {}
        for e in entries:
            e["points"] = points_for(e["place"], players) if e["status"] == "ok" else 0
            round_points[e["username"]] = e["points"]
            self.scores[e["username"]] = self.scores.get(e["username"], 0) + e["points"]
            if e["status"] == "ok":
                images[e["username"]] = {"image": e["image"], "w": e["w"], "h": e["h"],
                                         "conf": e["target_conf"], "points": e["points"]}
        self.history.append({"word": word, "points": round_points, "images": images})
        standings = rank_totals(self.scores)
        totals = {s["username"]: s["total"] for s in standings}
        for e in entries:
            e["total"] = totals.get(e["username"], 0)

        return {
            "word": word,
            "entries": entries,
            "drawn_count": sum(1 for e in entries if e["status"] == "ok"),
            "correct_count": sum(1 for e in entries if e.get("correct")),
            "round": self.series_round,
            "rounds_total": self.series_total,
            "is_last": self.series_round >= self.series_total,
            "standings": standings,
        }

    def _build_final(self) -> dict:
        """Ranking końcowy: suma punktów ze wszystkich rund + najlepszy rysunek każdego z miejsc 1-3."""
        entries = rank_totals(self.scores)
        for e in entries:
            name = e["username"]
            e["by_round"] = [r["points"].get(name, 0) for r in self.history]
            if e["place"] <= 3:
                best = None
                for idx, r in enumerate(self.history):
                    img = r["images"].get(name)
                    if img and (best is None or (img["points"], img["conf"]) > (best[1]["points"], best[1]["conf"])):
                        best = (idx, img)
                if best:
                    e["best_image"], e["best_w"], e["best_h"] = best[1]["image"], best[1]["w"], best[1]["h"]
                    e["best_word"], e["best_round"] = self.history[best[0]]["word"], best[0] + 1
        return {
            "entries": entries,
            "rounds": len(self.history),
            "rounds_total": self.series_total,
            "words": [r["word"] for r in self.history],
        }
