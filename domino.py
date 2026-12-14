"""Domino — 28 tosh (0:0 dan 6:6 gacha).

Ikki turi bor:
  bozor  — Bozorli domino, 2–4 kishi. Har kimga 7 tosh, qolgani bozor.
           Mos tosh bo'lmasa bozordan olinadi, bozor tugasa — pas.
           Raund yutganidan boshqalarga qo'lidagi ochkolar yoziladi.
           101 ga yetgan o'yinchi chiqib ketadi, oxirgi qolgan yutadi.
  kozyol — "Kozyol", 4 kishi, 2 ga 2 (1+3 va 2+4 sherik). Bozor yo'q, har kimga 7 tosh.
           Mos tosh bo'lmasa — pas. Yutqazgan jamoaga ikkala o'yinchining ochkosi yoziladi.
           101 ga yetgan jamoa yutqazadi.
Hamma o'yinchi ketma-ket pas qilsa — "baliq" (yo'l yopildi): eng kam ochkoli tomon raundni yutadi.
Birinchi raundni eng katta dubl (6:6, 5:5 …) egasi boshlaydi, keyingisini raund g'olibi.
"""
import random

from cards import GameError

LIMIT = 101


def tid(t):
    return f"{t[0]}{t[1]}"


def parse(s):
    s = str(s)
    if len(s) != 2 or not s.isdigit():
        raise GameError("Tosh noto'g'ri")
    a, b = int(s[0]), int(s[1])
    return (min(a, b), max(a, b))


def pips(t):
    return t[0] + t[1]


class Domino:
    kind = "domino"
    MIN, MAX = 2, 4
    VARIANTS = ("bozor", "kozyol")

    def __init__(self, names, variant="bozor", **_):
        self.names = list(names)
        self.n = len(names)
        self.variant = variant if variant in self.VARIANTS else "bozor"
        if self.variant == "kozyol" and self.n != 4:
            self.variant = "bozor"
        self.teams = self.variant == "kozyol"
        self.scores = [0] * self.n          # kozyol'da jamoa hisobi ikkala sherikda bir xil
        self.out = [False] * self.n
        self.round_no = 0
        self.finished = False
        self.outcome = None
        self.summary = None
        self._first_round = True
        self._new_round(None)

    def team(self, s):
        return s % 2 if self.teams else s

    def _new_round(self, starter):
        self.round_no += 1
        tiles = [(a, b) for a in range(7) for b in range(a, 7)]
        random.shuffle(tiles)
        self.hands = [[] for _ in range(self.n)]
        for _ in range(7):
            for s in range(self.n):
                if not self.out[s]:
                    self.hands[s].append(tiles.pop())
        self.bazaar = tiles if self.variant == "bozor" else []
        self.chain = []                     # [(a, b)] chapdan o'ngga, yo'nalishi to'g'rilangan
        self.passes = 0
        self.drawn = 0                       # shu navbatda bozordan olinganlar
        self.phase = "play"
        self.summary = None
        self.last = None
        if starter is None:
            starter = self._highest_double_holder()
        self.turn = starter
        self.msg = f"{self.round_no}-raund. {self.names[starter]} boshlaydi"

    def _highest_double_holder(self):
        for d in range(6, -1, -1):
            for s in range(self.n):
                if (d, d) in self.hands[s]:
                    return s
        best = max((s for s in range(self.n) if not self.out[s]),
                   key=lambda s: max(pips(t) for t in self.hands[s]))
        return best

    def _next(self, s):
        for k in range(1, self.n + 1):
            j = (s + k) % self.n
            if not self.out[j]:
                return j
        return s

    @property
    def ends(self):
        if not self.chain:
            return None
        return self.chain[0][0], self.chain[-1][1]

    def moves(self, seat):
        """[(tosh, tomon)] — tomon: 'L' chap, 'R' o'ng (birinchi yurishda 'R')."""
        h = self.hands[seat]
        if not self.chain:
            return [(t, "R") for t in h]
        l, r = self.ends
        out = []
        for t in h:
            if l in t:
                out.append((t, "L"))
            if r in t:
                out.append((t, "R"))
        return out

    def act(self, seat, a):
        if self.finished:
            raise GameError("O'yin tugagan")
        t = a.get("type")
        if t == "next":
            if self.phase != "round_end":
                raise GameError("Raund hali tugamagan")
            self._new_round(self._round_winner)
            return
        if self.phase != "play":
            raise GameError("Raund tugadi")
        if seat != self.turn:
            raise GameError("Hozir sizning navbatingiz emas")
        if t == "play":
            tile = parse(a.get("tile"))
            side = "R" if a.get("side") == "R" else "L"
            if tile not in self.hands[seat]:
                raise GameError("Bunday tosh yo'q")
            if (tile, side) not in self.moves(seat):
                alt = "R" if side == "L" else "L"
                if (tile, alt) in self.moves(seat):
                    side = alt
                else:
                    raise GameError("Bu tosh mos kelmaydi")
            self.hands[seat].remove(tile)
            a_, b_ = tile
            if not self.chain:
                self.chain = [(a_, b_)]
            elif side == "L":
                l = self.chain[0][0]
                self.chain.insert(0, (a_, b_) if b_ == l else (b_, a_))
            else:
                r = self.chain[-1][1]
                self.chain.append((a_, b_) if a_ == r else (b_, a_))
            self.last = {"seat": seat, "tile": tid(tile), "side": side}
            self.passes = 0
            self.drawn = 0
            self.msg = f"{self.names[seat]} {a_}:{b_} qo'ydi"
            if not self.hands[seat]:
                self._end_round([seat], f"{self.names[seat]} toshlarini tugatdi! 🎉")
                return
            self.turn = self._next(seat)
        elif t == "draw":
            if self.variant != "bozor":
                raise GameError("Bu turda bozor yo'q")
            if self.moves(seat):
                raise GameError("Sizda qo'yadigan tosh bor")
            if not self.bazaar:
                raise GameError("Bozor bo'sh — pas qiling")
            self.hands[seat].append(self.bazaar.pop())
            self.drawn += 1
            self.msg = f"{self.names[seat]} bozordan oldi"
        elif t == "pass":
            if self.moves(seat):
                raise GameError("Sizda qo'yadigan tosh bor")
            if self.variant == "bozor" and self.bazaar:
                raise GameError("Avval bozordan oling")
            self.passes += 1
            self.drawn = 0
            self.msg = f"{self.names[seat]} pas"
            active = sum(1 for s in range(self.n) if not self.out[s])
            if self.passes >= active:
                self._fish()
                return
            self.turn = self._next(seat)
        else:
            raise GameError("Noma'lum harakat")

    def _hand_pips(self, s):
        return sum(pips(t) for t in self.hands[s])

    def _side_pips(self, s):
        if self.teams:
            return sum(self._hand_pips(x) for x in range(self.n) if self.team(x) == self.team(s))
        return self._hand_pips(s)

    def _fish(self):
        act = [s for s in range(self.n) if not self.out[s]]
        low = min(self._side_pips(s) for s in act)
        winners = [s for s in act if self._side_pips(s) == low]
        self._end_round(winners, "🐟 Baliq! Yo'l yopildi — eng kam ochkoli tomon yutdi")

    def _end_round(self, winners, msg):
        if self.teams:
            wt = {self.team(w) for w in winners}
            winners = [s for s in range(self.n) if self.team(s) in wt]
        rows = []
        if self.teams:
            for t in (0, 1):
                mem = [s for s in range(self.n) if self.team(s) == t]
                add = 0 if mem[0] in winners else sum(self._hand_pips(x) for x in mem)
                for x in mem:
                    self.scores[x] += add
                rows.append({"name": " + ".join(self.names[x] for x in mem), "add": add,
                             "total": self.scores[mem[0]],
                             "note": "raundni yutdi" if not add else f"{add} ochko qoldi"})
        else:
            for s in range(self.n):
                if self.out[s]:
                    continue
                add = 0 if s in winners else self._hand_pips(s)
                self.scores[s] += add
                note = ""
                if self.scores[s] >= LIMIT:
                    self.out[s] = True
                    note = "chiqib ketdi ❌"
                rows.append({"name": self.names[s], "add": add, "total": self.scores[s], "note": note})
        self.summary = rows
        self.phase = "round_end"
        self._round_winner = winners[0]
        if self.teams:
            lost = [t for t in (0, 1) if self.scores[t] >= LIMIT]
            if lost:
                self.finished = True
                lt = lost[0] if len(lost) == 1 else (0 if self.scores[0] > self.scores[1] else 1)
                self.outcome = ["lose" if self.team(s) == lt else "win" for s in range(self.n)]
                self.msg = f"{msg}. " + " va ".join(self.names[s] for s in range(self.n) if self.team(s) == lt) + " — kozyol! 🐐"
                return
        else:
            active = [s for s in range(self.n) if not self.out[s]]
            if len(active) <= 1:
                self.finished = True
                if active:
                    self.outcome = ["win" if s in active else "lose" for s in range(self.n)]
                    msg += f". {self.names[active[0]]} g'olib! 🏆"
                else:
                    self.outcome = ["draw"] * self.n
                self.msg = msg
                return
            if self.out[self._round_winner]:
                self._round_winner = active[0]
        self.msg = msg

    def view(self, seat):
        my = (not self.finished) and self.phase == "play" and self.turn == seat
        mv = self.moves(seat) if my else []
        players = [{"name": self.names[s], "count": len(self.hands[s]), "info": "",
                    "turn": self.phase == "play" and s == self.turn, "out": self.out[s],
                    "mate": self.teams and s != seat and self.team(s) == self.team(seat)}
                   for s in range(self.n)]
        buttons = []
        if my and not mv:
            if self.variant == "bozor" and self.bazaar:
                buttons.append({"id": "draw", "label": "🀫 Bozordan olish", "cls": "warn"})
            else:
                buttons.append({"id": "pass", "label": "⏭ Pas", "cls": "ok"})
        if self.phase == "round_end" and not self.finished:
            buttons.append({"id": "next", "label": "▶️ Keyingi raund", "cls": "ok"})
        if self.teams:
            rows = [{"name": " + ".join(self.names[x] for x in range(self.n) if self.team(x) == t),
                     "val": self.scores[t], "me": t == self.team(seat)} for t in (0, 1)]
        else:
            rows = [{"name": self.names[s], "val": self.scores[s], "me": s == seat, "out": self.out[s]}
                    for s in range(self.n)]
        return {
            "game": "domino", "seat": seat, "players": players, "variant": self.variant,
            "teams": self.teams,
            "hand": [tid(t) for t in sorted(self.hands[seat], key=lambda t: (t[0] != t[1], -pips(t)))],
            "chain": [tid(t) for t in self.chain],
            "ends": list(self.ends) if self.chain else None,
            "moves": [[tid(t), side] for t, side in mv],
            "bazaar": len(self.bazaar), "my_turn": my, "buttons": buttons,
            "phase": self.phase, "summary": self.summary, "round_no": self.round_no,
            "last": self.last,
            "board": {"title": f"Ochko · {LIMIT} gacha", "rows": rows},
            "msg": self.msg, "finished": self.finished,
            "result": self.outcome[seat] if self.outcome else None,
        }

    def bot_action(self, seat):
        if self.finished or self.phase != "play" or seat != self.turn:
            return None
        mv = self.moves(seat)
        if mv:
            h = self.hands[seat]
            counts = {}
            for t in h:
                for v in set(t):
                    counts[v] = counts.get(v, 0) + 1

            def score(m):
                t, side = m
                # og'ir toshlarni tashlash, dubllarni erta qo'yish, o'zida ko'p bo'lgan sonni ochiq qoldirish
                if self.chain:
                    end = self.chain[0][0] if side == "L" else self.chain[-1][1]
                    newv = t[1] if t[0] == end else t[0]
                else:
                    newv = t[1]
                return pips(t) + (6 if t[0] == t[1] else 0) + 2 * counts.get(newv, 0) + random.random()
            t, side = max(mv, key=score)
            return {"type": "play", "tile": tid(t), "side": side}
        if self.variant == "bozor" and self.bazaar:
            return {"type": "draw"}
        return {"type": "pass"}
