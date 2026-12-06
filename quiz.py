"""Finał: "Quiz Robotów" - quiz z wiedzy o AI (pytania, układanki, parowanie, segregowanie, zgadywanie liczb).

Całość steruje serwer (jak w grze "Narysuj to!"), a odpowiedzi ocenia serwer, więc nikt nie podejrzy dobrej odpowiedzi.

Fazy:
  lobby    - czekamy na start
  prepare  - 3 s "Pytanie k z N"
  question - czas na odpowiedź (kończy się wcześniej, gdy wszyscy odpowiedzą albo prowadzący kliknie "ZAKOŃCZ PYTANIE")
  reveal   - poprawna odpowiedź, punkty i ranking po pytaniu; prowadzący klika "NASTĘPNE PYTANIE"
  between  - prowadzący wyszedł ze slajdu w trakcie pytania (pytanie zostanie zadane od nowa)
  final    - ranking końcowy
Punkty za pytanie: ułamek poprawności (0-1) * (500 + 500 * pozostały czas / czas na pytanie); pytanie "double" daje x2.
"""
import asyncio
import copy
import json
import random
import time

from quiz_questions import QUESTIONS

PREPARE_SECONDS = 3
DEFAULT_SECONDS = {"choice": 20, "tf": 15, "order": 40, "match": 45, "sort": 45, "estimate": 25}
MIN_POINTS = 500          # tyle dostaje się za poprawną odpowiedź udzieloną w ostatniej chwili
SPEED_POINTS = 500        # a tyle maksymalnie można dorobić za szybkość
MAX_NAME = 20


def rank_totals(scores: dict) -> list:
    """[{username,total,place}] - miejsca z remisami (1,1,3...)."""
    arr = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0].casefold()))
    out, prev, shared = [], None, 0
    for i, (name, total) in enumerate(arr):
        if total != prev:
            shared, prev = i + 1, total
        out.append({"username": name, "total": total, "place": shared})
    return out


def _validate_bank(bank):
    """Sprawdza pytania przy starcie serwera (żeby literówka w pytaniu nie wyszła dopiero w trakcie quizu)."""
    good = []
    for n, q in enumerate(bank, 1):
        try:
            t = q["type"]
            assert isinstance(q["prompt"], str) and q["prompt"].strip()
            if t == "choice":
                assert 2 <= len(q["options"]) <= 4 and 0 <= int(q["answer"]) < len(q["options"])
            elif t == "tf":
                assert isinstance(q["answer"], bool)
            elif t == "order":
                assert 2 <= len(q["items"]) <= 7
            elif t == "match":
                assert 2 <= len(q["pairs"]) <= 6 and all(len(p) == 2 for p in q["pairs"])
            elif t == "sort":
                assert len(q["bins"]) == 2 and 2 <= len(q["items"]) <= 10 and all(len(i) == 2 and i[1] in (0, 1) for i in q["items"])
            elif t == "estimate":
                assert q["min"] < q["max"] and q["min"] <= q["answer"] <= q["max"] and q["step"] > 0 and q["tolerance"] > 0
            else:
                raise AssertionError("nieznany typ")
            good.append(q)
        except Exception as e:
            print(f"[quiz] pytanie nr {n} pominięte (błąd w quiz_questions.py): {e!r}")
    return good


def _shuffled(n, avoid_identity=True):
    idx = list(range(n))
    for _ in range(20):
        random.shuffle(idx)
        if not avoid_identity or idx != list(range(n)):
            break
    return idx


class QuizGame:
    def __init__(self, manager):
        self.m = manager
        self.bank = _validate_bank(QUESTIONS)
        self.task = None
        self._early = asyncio.Event()
        self._fresh()

    def _fresh(self):
        self.phase = "lobby"
        self.order = []            # numery pytań z banku w kolejności quizu
        self.qi = -1               # numer bieżącego pytania w quizie
        self.q = None              # bieżące pytanie (dane robocze)
        self.answers = {}          # nick -> {frac, points, ms}
        self.phase_end = None
        self.q_started = None
        self.reveal = None
        self.final = None
        self.scores = {}
        self.correct = {}          # nick -> ile pytań w pełni dobrze
        self.last_points = {}
        self.qid = 0
        self.started = False

    # ------------------------------------------------------------------ pomocnicze
    def participants(self) -> set:
        return {i["username"] for i in self.m.connections.values() if i["username"] != "ADMIN"}

    def _public_q(self):
        q = self.q
        if not q:
            return None
        pub = {"type": q["type"], "prompt": q["prompt"], "seconds": q["seconds"], "double": q["double"], "tf": q["orig"] == "tf"}
        for k in ("options", "shown", "left", "right", "bins", "min", "max", "step", "unit"):
            if k in q:
                pub[k] = q[k]
        return pub

    def _standings(self):
        st = rank_totals(self.scores)
        for e in st:
            e["delta"] = self.last_points.get(e["username"], 0)
            e["correct"] = self.correct.get(e["username"], 0)
        return st

    def _state_msg(self, you=None) -> str:
        msg = {
            "type": "QUIZ_STATE",
            "phase": self.phase,
            "qid": self.qid,
            "q_index": self.qi,
            "q_total": len(self.order),
            "started": self.started,
            "question": self._public_q() if self.phase in ("prepare", "question", "reveal") else None,
            "phase_end": self.phase_end,
            "server_now": time.time(),
            "scores": {e["username"]: e["total"] for e in rank_totals(self.scores)},
            "bank_size": len(self.bank),
        }
        if you is not None:
            msg["you_answered"] = you in self.answers
        if self.phase == "reveal":
            msg["reveal"] = self.reveal
            msg["standings"] = self._standings()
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
        try:
            await websocket.send_text(self._state_msg(you=username))
        except Exception:
            pass
        await self._send_progress()

    async def _send_progress(self):
        await self.m.send_to_admins(json.dumps({
            "type": "QUIZ_PROGRESS",
            "answered": len(self.answers),
            "total": len(self.participants()),
            "names": sorted(self.answers),
        }, ensure_ascii=False))

    async def _error(self, text):
        await self.m.send_to_admins(json.dumps({"type": "QUIZ_ERROR", "message": text}, ensure_ascii=False))

    async def _stop_task(self):
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        self.task = None

    # ------------------------------------------------------------------ polecenia admina
    async def start(self, count=None, shuffle=False):
        if self.phase != "lobby" or self.started:
            await self._error("Quiz już trwa. Najpierw zakończ poprzedni.")
            return
        if not self.bank:
            await self._error("Brak poprawnych pytań w pliku quiz_questions.py.")
            return
        try:
            count = int(count)
        except (TypeError, ValueError):
            count = len(self.bank)
        count = max(1, min(len(self.bank), count))
        idx = list(range(len(self.bank)))
        if shuffle:
            random.shuffle(idx)
        self.order = idx[:count]
        if not shuffle:
            self.order = sorted(self.order)
        self.started = True
        self.scores = {n: 0 for n in self.participants()}
        self.correct = {n: 0 for n in self.participants()}
        self.qi = -1
        await self._advance()

    async def _advance(self):
        """Przygotowuje następne pytanie i uruchamia jego przebieg."""
        await self._stop_task()
        self.qi += 1
        src = copy.deepcopy(self.bank[self.order[self.qi]])
        t = src["type"]
        q = {"type": "choice" if t == "tf" else t, "prompt": src["prompt"], "explain": src.get("explain", ""),
             "double": bool(src.get("double")), "orig": t}
        q["seconds"] = max(5, int(src.get("seconds") or DEFAULT_SECONDS.get(t, 30)))
        if t == "tf":
            q["options"] = ["Prawda", "Fałsz"]
            q["correct"] = 0 if src["answer"] else 1
        elif t == "choice":
            q["options"] = list(src["options"])
            q["correct"] = int(src["answer"])
        elif t == "order":
            n = len(src["items"])
            perm = _shuffled(n)                       # perm[j] = który element (w dobrej kolejności) stoi na pozycji j
            q["shown"] = [src["items"][perm[j]] for j in range(n)]
            q["correct"] = [perm.index(k) for k in range(n)]   # indeksy w "shown" w dobrej kolejności
        elif t == "match":
            n = len(src["pairs"])
            perm = _shuffled(n)
            q["left"] = [p[0] for p in src["pairs"]]
            q["right"] = [src["pairs"][perm[j]][1] for j in range(n)]
            q["correct"] = [perm.index(i) for i in range(n)]    # dla lewego i: indeks pasującego w "right"
        elif t == "sort":
            items = list(src["items"])
            random.shuffle(items)
            q["bins"] = list(src["bins"])
            q["shown"] = [i[0] for i in items]
            q["correct"] = [i[1] for i in items]
        elif t == "estimate":
            for k in ("min", "max", "step"):
                q[k] = src[k]
            q["unit"] = src.get("unit", "")
            q["tolerance"] = src["tolerance"]
            q["correct"] = src["answer"]
        self.q = q
        self.answers = {}
        self.reveal = None
        self.last_points = {}
        self.qid += 1
        self._early = asyncio.Event()
        self.task = asyncio.create_task(self._run(self.qid))

    async def next(self):
        if self.phase not in ("reveal", "between"):
            return
        if self.phase == "reveal" and self.qi + 1 >= len(self.order):
            await self.show_final()
            return
        await self._advance()

    async def end_question(self):
        if self.phase == "question":
            self._early.set()

    async def show_final(self):
        if self.phase not in ("reveal", "between", "lobby") or not self.started:
            return
        await self._stop_task()
        st = rank_totals(self.scores)
        for e in st:
            e["correct"] = self.correct.get(e["username"], 0)
        self.final = {"entries": st, "q_total": len(self.order)}
        self.phase = "final"
        self.phase_end = None
        await self.broadcast()

    async def reset(self):
        await self._stop_task()
        self._fresh()
        await self.broadcast()

    async def on_leave(self):
        """Prowadzący wyszedł ze slajdu: przerywamy bieżące pytanie (punkty zostają)."""
        if self.phase in ("prepare", "question"):
            await self._stop_task()
            self.qi -= 1                  # to samo pytanie zostanie zadane jeszcze raz
            self.q = None
            self.answers = {}
            self.phase = "between"
            self.phase_end = None
            await self.broadcast()

    async def on_users_changed(self):
        if self.phase == "question":
            self._check_early()
        if self.phase in ("question", "prepare"):
            await self._send_progress()

    def _check_early(self):
        people = self.participants()
        if people and people <= set(self.answers):
            self._early.set()

    # ------------------------------------------------------------------ odpowiedzi uczestników
    def _grade(self, q, a):
        """Zwraca ułamek poprawności 0..1 albo None, gdy odpowiedź ma zły format."""
        t = q["type"]
        try:
            if t == "choice":
                i = int(a["i"])
                if not 0 <= i < len(q["options"]):
                    return None
                return 1.0 if i == q["correct"] else 0.0
            if t == "order":
                seq = [int(x) for x in a["seq"]]
                n = len(q["shown"])
                if len(seq) != n or sorted(seq) != list(range(n)):
                    return None
                return sum(1 for k in range(n) if seq[k] == q["correct"][k]) / n
            if t == "match":
                m = [int(x) for x in a["m"]]
                n = len(q["left"])
                if len(m) != n or any(not 0 <= x < n for x in m):
                    return None
                return sum(1 for i in range(n) if m[i] == q["correct"][i]) / n
            if t == "sort":
                b = [int(x) for x in a["b"]]
                n = len(q["shown"])
                if len(b) != n or any(x not in (0, 1) for x in b):
                    return None
                return sum(1 for i in range(n) if b[i] == q["correct"][i]) / n
            if t == "estimate":
                v = float(a["v"])
                if not q["min"] <= v <= q["max"]:
                    return None
                return max(0.0, 1.0 - abs(v - q["correct"]) / q["tolerance"])
        except (KeyError, TypeError, ValueError):
            return None
        return None

    async def answer(self, username: str, payload):
        if self.phase != "question" or not self.q or username in self.answers or not isinstance(payload, dict):
            return
        frac = self._grade(self.q, payload)
        if frac is None:
            return
        elapsed = max(0.0, time.time() - self.q_started)
        left = max(0.0, 1.0 - elapsed / self.q["seconds"])
        pts = round(frac * (MIN_POINTS + SPEED_POINTS * left))
        if self.q["double"]:
            pts *= 2
        self.answers[username] = {"frac": frac, "points": pts, "raw": payload}
        self._check_early()
        await self._send_progress()

    # ------------------------------------------------------------------ przebieg pytania
    async def _run(self, qid):
        try:
            self.phase = "prepare"
            self.phase_end = time.time() + PREPARE_SECONDS
            await self.broadcast()
            await asyncio.sleep(PREPARE_SECONDS)

            self.phase = "question"
            self.q_started = time.time()
            self.phase_end = self.q_started + self.q["seconds"]
            self._check_early()
            await self.broadcast()
            try:
                await asyncio.wait_for(self._early.wait(), timeout=self.q["seconds"])
            except asyncio.TimeoutError:
                pass

            self._build_reveal()
            self.phase = "reveal"
            self.phase_end = None
            await self.broadcast()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.phase = "between"
            self.qi -= 1
            self.phase_end = None
            await self.broadcast()
            await self._error("Coś poszło nie tak w quizie: " + str(e))

    def _build_reveal(self):
        q = self.q
        for name in self.participants():
            self.scores.setdefault(name, 0)
            self.correct.setdefault(name, 0)
        results = {}
        for name in list(self.scores):
            a = self.answers.get(name)
            if a:
                self.scores[name] += a["points"]
                full = a["frac"] >= 0.999
                if full:
                    self.correct[name] = self.correct.get(name, 0) + 1
                results[name] = {"p": a["points"], "f": round(a["frac"], 3), "ok": full}
                self.last_points[name] = a["points"]
            else:
                results[name] = {"p": 0, "f": 0, "ok": False, "none": True}
                self.last_points[name] = 0
        dist = None
        if q["type"] == "choice":
            dist = [0] * len(q["options"])
            for a in self.answers.values():
                dist[a["raw"]["i"]] += 1
        self.reveal = {
            "correct": q["correct"],
            "explain": q["explain"],
            "results": results,
            "dist": dist,
            "answered": len(self.answers),
            "right": sum(1 for r in results.values() if r["ok"]),
            "players": len(results),
            "show": q.get("shown"),
        }
