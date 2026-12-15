"""Karta o'yinlari: Durak, Bura, 108 — 2..4 o'yinchi, bot (sun'iy raqib) bilan.

Karta formati: "<qiymat><mast>", masalan "14S" = pika tuzi, "10H" = chervi o'nlik.
Qiymatlar: 6..10, 11=valet (J), 12=dama (Q), 13=korol (K), 14=tuz (A).
Mastlar: S ♠ pika, H ♥ chervi, D ♦ bubi, C ♣ chillak.

Har bir o'yin klassi:
    Game(names)              — names: o'yinchilar ismlari (o'rin tartibida)
    act(seat, action)        — harakat (xato bo'lsa GameError)
    view(seat)               — shu o'yinchi ko'radigan holat (JSON)
    bot_action(seat)         — bot uchun harakat yoki None
    finished                 — o'yin tugadimi
"""
import random
from itertools import combinations, permutations

SUITS = "SHDC"
RANKS = range(6, 15)
SYM = {"S": "♠", "H": "♥", "D": "♦", "C": "♣"}
RNAME = {11: "J", 12: "Q", 13: "K", 14: "A"}


class GameError(Exception):
    pass


def new_deck():
    deck = [f"{r}{s}" for s in SUITS for r in RANKS]
    random.shuffle(deck)
    return deck


def rank(c):
    return int(c[:-1])


def suit(c):
    return c[-1]


def cname(c):
    return f"{RNAME.get(rank(c), rank(c))}{SYM[suit(c)]}"


def beats(attack, defense, trump):
    """defense karta attack kartani uradimi?"""
    if suit(defense) == suit(attack):
        return rank(defense) > rank(attack)
    return suit(defense) == trump


def sort_hand(hand, trump=None):
    return sorted(hand, key=lambda c: (suit(c) == trump, SUITS.index(suit(c)), rank(c)))


def _btn(id_, label, cls=""):
    return {"id": id_, "label": label, "cls": cls}


# =================================================================== DURAK

class Durak:
    """Podkidnoy durak, 2–4 kishi, 36 karta. Har kimga 4 yoki 6 ta karta."""
    kind = "durak"
    MIN, MAX = 2, 4
    HANDS = (4, 6)

    def __init__(self, names, hand=6, teams=False, **_):
        self.hand = hand if hand in self.HANDS else 6
        self.names = list(names)
        self.n = len(names)
        self.teams = bool(teams) and self.n == 4     # 2 ga 2: 0+2 va 1+3 sheriklar
        self.deck = new_deck()
        self.trump_card = self.deck[0]          # eng pastdagi karta — kozir, oxirida olinadi
        self.trump = suit(self.trump_card)
        self.hands = [[] for _ in range(self.n)]
        for s in range(self.n):
            self._refill(s)
        low = [min([rank(c) for c in h if suit(c) == self.trump] or [99]) for h in self.hands]
        self.attacker = low.index(min(low)) if min(low) < 99 else random.randrange(self.n)
        self.defender = self._next_defender(self.attacker)
        self.table = []          # [[hujum, himoya yoki None], ...]
        self.taking = False
        self.passed = set()
        self.late_rounds = 0
        self.last_out = {}       # o'yinchi qaysi karta bilan qo'lini tugatdi (Pogon uchun)
        self.keep = {}           # bot saqlab turadigan karta: {o'rin: 6..11 yoki "12S"}
        self.finished = False
        self.outcome = None
        self.msg = f"{self.names[self.attacker]} birinchi yuradi (eng kichik kozir)"

    # ---- yordamchilar
    def _active(self, s):
        return bool(self.hands[s]) or bool(self.deck)

    def _next_active(self, s):
        for k in range(1, self.n):
            j = (s + k) % self.n
            if self._active(j):
                return j
        return None

    def _opp(self, a, b):
        return not self.teams or (a % 2) != (b % 2)

    def _next_defender(self, att):
        """Hujumchidan keyingi faol raqib (2 ga 2 da sherik o'tkazib yuboriladi)."""
        for k in range(1, self.n):
            j = (att + k) % self.n
            if self._active(j) and self._opp(att, j):
                return j
        return None

    def _refill(self, seat):
        h = self.hands[seat]
        while len(h) < self.hand and self.deck:
            h.append(self.deck.pop())

    def _undefended(self):
        return [i for i, p in enumerate(self.table) if p[1] is None]

    def _can_throw(self, seat, card):
        if seat == self.defender or not self._opp(seat, self.defender):
            return False
        if not self.table:
            return seat == self.attacker
        if len(self.table) >= self.hand:
            return False
        if len(self._undefended()) >= len(self.hands[self.defender]):
            return False
        ranks = {rank(c) for p in self.table for c in p if c}
        return rank(card) in ranks

    def _target(self, card):
        for i in self._undefended():
            if beats(self.table[i][0], card, self.trump):
                return i
        return None

    def legal_cards(self, seat):
        if self.finished:
            return []
        h = self.hands[seat]
        if seat == self.defender:
            if self.taking:
                return []
            return [c for c in h if self._target(c) is not None]
        return [c for c in h if self._can_throw(seat, c)]

    def _waiting_attackers(self):
        """Hujumchilar qaror qilishi kerakmi (karta qo'shish yoki Bito)?"""
        return bool(self.table) and (self.taking or not self._undefended())

    # ---- harakatlar
    def act(self, seat, a):
        if self.finished:
            raise GameError("O'yin tugagan")
        t = a.get("type")
        if t == "play":
            card = a.get("card")
            if card not in self.hands[seat]:
                raise GameError("Bunday karta yo'q")
            if seat == self.defender:
                if self.taking:
                    raise GameError("Siz olishni tanladingiz")
                i = self._target(card)
                if i is None:
                    raise GameError("Bu karta bilan urib bo'lmaydi")
                self.hands[seat].remove(card)
                self.table[i][1] = card
                self.msg = f"{self.names[seat]} urdi"
                if not self.hands[seat] and not self.deck:
                    self.last_out[seat] = card
            else:
                if not self._can_throw(seat, card):
                    raise GameError("Bu kartani tashlab bo'lmaydi")
                self.hands[seat].remove(card)
                self.table.append([card, None])
                self.msg = f"{self.names[seat]} karta tashladi"
                if not self.hands[seat] and not self.deck:
                    self.last_out[seat] = card
            self.passed = set()
        elif t == "take":
            if seat != self.defender or self.taking or not self._undefended():
                raise GameError("Hozir olib bo'lmaydi")
            self.taking = True
            self.passed = set()
            self.msg = f"{self.names[seat]} oladi — yana karta qo'shish mumkin"
        elif t == "done":
            if seat == self.defender or not self._waiting_attackers():
                raise GameError("Hozir bo'lmaydi")
            self.passed.add(seat)
        else:
            raise GameError("Noma'lum harakat")
        self._auto()

    def _auto(self):
        if self.finished or not self._waiting_attackers():
            return
        others = [s for s in range(self.n) if s != self.defender]
        for s in others:
            if not self.legal_cards(s):
                self.passed.add(s)
        if all(s in self.passed for s in others):
            self._end_round()

    def _end_round(self):
        took = self.taking
        if took:
            self.hands[self.defender] += [c for p in self.table for c in p if c]
            self.msg = f"{self.names[self.defender]} kartalarni oldi"
        else:
            self.msg = "Bito! ✅"
        self.table, self.taking, self.passed = [], False, set()
        if not self.deck:
            self.late_rounds += 1
        order = [(self.attacker + k) % self.n for k in range(self.n)]
        order.remove(self.defender)
        order.append(self.defender)
        for s in order:
            self._refill(s)
        active = [s for s in range(self.n) if self._active(s)]
        if self.teams and len(active) > 1 and len({s % 2 for s in active}) == 1:
            lose_t = active[0] % 2          # faqat bir jamoa qoldi — u yutqazadi
            self.finished = True
            self.outcome = ["lose" if s % 2 == lose_t else "win" for s in range(self.n)]
            self.msg = " va ".join(self.names[s] for s in range(self.n) if s % 2 == lose_t) + " — durak bo'ldi 😅"
            return
        if len(active) > 1 and self.late_rounds > 80:
            self.finished = True
            self.outcome = ["draw"] * self.n
            self.msg = "O'yin juda cho'zildi — durang 🤝"
            return
        if len(active) <= 1:
            self.finished = True
            if active:
                d = active[0]
                if self.teams:
                    self.outcome = ["lose" if s % 2 == d % 2 else "win" for s in range(self.n)]
                else:
                    self.outcome = ["lose" if s == d else "win" for s in range(self.n)]
                self.msg = f"{self.names[d]} durak bo'ldi 😅"
            else:
                self.outcome = ["draw"] * self.n
                self.msg = "Durak yo'q — durang 🤝"
            return
        if took:
            nxt = self._next_active(self.defender)
        else:
            nxt = self.defender if self._active(self.defender) else self._next_active(self.defender)
        if self._next_defender(nxt) is None:          # 2 ga 2: bu o'yinchining raqibi qolmagan
            nxt = next(j for j in ((nxt + k) % self.n for k in range(1, self.n))
                       if self._active(j) and self._next_defender(j) is not None)
        self.attacker = nxt
        self.defender = self._next_defender(nxt)

    # ---- ko'rinish
    def view(self, seat):
        undef = self._undefended()
        if self.finished:
            turns = set()
        elif self._waiting_attackers():
            turns = {s for s in range(self.n) if s != self.defender and s not in self.passed}
        elif not self.table:
            turns = {self.attacker}
        else:
            turns = {self.defender}
        players = []
        for s in range(self.n):
            tag = "⚔️" if s == self.attacker else "🛡" if s == self.defender else ""
            players.append({"name": self.names[s], "count": len(self.hands[s]), "info": tag,
                            "turn": s in turns, "out": not self._active(s),
                            "mate": self.teams and s != seat and s % 2 == seat % 2})
        buttons = []
        if not self.finished:
            if seat == self.defender and undef and not self.taking:
                buttons.append(_btn("take", "📥 Olaman", "warn"))
            if seat != self.defender and self._waiting_attackers() and seat not in self.passed:
                label = "✅ Bo'ldi" if self.taking else ("✅ Bito" if seat == self.attacker else "✋ Pas")
                buttons.append(_btn("done", label, "ok"))
        role = ("⚔️ hujum" if seat == self.attacker else "🛡 himoya" if seat == self.defender
                else ("🤝 sherik" if not self._opp(seat, self.defender) else "➕ qo'shadi"))
        return {
            "game": "durak", "seat": seat, "players": players,
            "hand": sort_hand(self.hands[seat], self.trump),
            "playable": self.legal_cards(seat),
            "deck": len(self.deck), "trump": self.trump,
            "trump_card": self.trump_card if self.deck else None,
            "table": self.table, "role": role, "teams": self.teams,
            "my_turn": seat in turns, "buttons": buttons,
            "msg": self.msg, "finished": self.finished,
            "result": self.outcome[seat] if self.outcome else None,
        }

    # ---- bot
    def _is_keep(self, seat, c):
        k = self.keep.get(seat)
        return k is not None and (c == k if isinstance(k, str) else rank(c) == k)

    def bot_action(self, seat):
        if self.finished:
            return None
        h = self.hands[seat]
        key = lambda c: (self._is_keep(seat, c) and len(h) > 1, suit(c) == self.trump, rank(c))
        if seat == self.defender:
            undef = self._undefended()
            if self.taking or not undef:
                return None
            sim = list(h)
            for j in undef:
                opts = sorted([c for c in sim if beats(self.table[j][0], c, self.trump)], key=key)
                if not opts:
                    return {"type": "take"}
                sim.remove(opts[0])
            att = self.table[undef[0]][0]
            best = min([c for c in h if beats(att, c, self.trump)], key=key)
            if self._is_keep(seat, best) and len(h) > 1 and len(self.deck) > 0:
                return {"type": "take"}
            if (suit(best) == self.trump and suit(att) != self.trump and rank(best) >= 12
                    and len(self.deck) > 12 and len(self.table) <= 2):
                return {"type": "take"}
            return {"type": "play", "card": best}
        if not self.table:
            if seat == self.attacker and h:
                if not self.deck and random.random() < 0.5:     # oxirida tsikl bo'lmasligi uchun
                    return {"type": "play", "card": random.choice(h)}
                return {"type": "play", "card": min(h, key=key)}
            return None
        if not self._waiting_attackers() or seat in self.passed:
            return None
        legal = self.legal_cards(seat)
        if not self.deck:
            cand = legal
        elif self.taking:
            cand = [c for c in legal if suit(c) != self.trump]
        else:
            cand = [c for c in legal if suit(c) != self.trump and rank(c) <= 11]
        if cand:
            return {"type": "play", "card": min(cand, key=key)}
        return {"type": "done"}


# =================================================================== BURA

BURA_POINTS = {14: 11, 10: 10, 13: 4, 12: 3, 11: 2}


def bpts(c):
    return BURA_POINTS.get(rank(c), 0)


BURA_RULES = {           # Bura qo'shimcha qoidalari (standart qiymatlari)
    "majburiy": False,   # urish mumkin bo'lsa, pas qilib bo'lmaydi
    "navbatsiz": True,   # hamma kartasi bir xil mastli ("pishgan qo'l") — navbatsiz birinchi yuradi
    "moskva": False,     # 3 ta tuz, biri kozir tuzi — navbatsiz birinchi yuradi
    "konca": False,      # hamma kartasi tuz yoki 10 — navbatsiz birinchi yuradi
    "almashuv": True,    # ochiq kozir tagida yana 1 yopiq karta: oxirida u chiqadi va kozir o'shanga almashadi
}


class Bura:
    """Bura, 2–4 kishi. Har kimda 4 (yoki 6) ta karta. Qo'l 36 karta tugaguncha o'ynaladi,
    oxirida eng ko'p ochko to'plagan qo'lni yutadi.
    Ochkolar: tuz 11, o'nlik 10, korol 4, dama 3, valet 2.
    Yuruvchi bir mastdagi 1–3 karta tashlaydi; har bir keyingi o'yinchi shuncha karta beradi.
    Hozirgi eng kuchli kombinatsiyani to'liq ursa — u yetakchi bo'ladi. Oxirgi yetakchi hammasini oladi.
    Qo'lidagi hamma karta kozir bo'lsa (4 yoki 6 ta) — BURA, qo'lni darhol yutadi.
    Partiya (target 12 yoki 16): har qo'ldan keyin qolganlarga jarima —
      31+ ochko → +2, 1–30 ochko → +4, 0 ochko → +6. BURA chiqsa qolganlarga +4.
      Jarimasi chegaraga yetgan o'yinchi bo'lsa partiya tugaydi: eng kam jarimali yutadi.
    target 0 — bitta qo'l (tez o'yin)."""
    kind = "bura"
    MIN, MAX = 2, 4
    TARGETS = (12, 16, 0)
    HANDS = (4, 6)

    def __init__(self, names, target=12, hand=4, rules=None, teams=False, **_):
        self.hand = hand if hand in self.HANDS else 4
        self.names = list(names)
        self.n = len(names)
        self.target = target if target in self.TARGETS else 12
        rules = rules if isinstance(rules, dict) else {}
        self.rules = {k: bool(rules.get(k, d)) for k, d in BURA_RULES.items()}
        self.teams = bool(teams) and self.n == 4      # 2 ga 2: 0+2 va 1+3 sheriklar
        self.pen = [0] * self.n
        self.hand_no = 0
        self.finished = False
        self.outcome = None
        self.summary = None
        self._next_leader = random.randrange(self.n)
        self._new_hand(self._next_leader)

    def _new_hand(self, leader):
        self.hand_no += 1
        self.deck = new_deck()
        if self.rules["almashuv"]:
            # eng tagida yopiq karta (hech kim bilmaydi), uning ustida — hamma ko'radigan ochiq kozir
            self.hidden = self.deck[0]
            self.trump_card = self.deck[1]
        else:
            self.hidden = None
            self.trump_card = self.deck[0]
        self.trump = suit(self.trump_card)
        self.switched = False
        self.switch_note = None
        self._noted = False
        self.hands = [[] for _ in range(self.n)]
        self.leader = leader
        self._deal_round(self.leader)
        self.points = [0] * self.n
        self.taken = [0] * self.n      # olingan kartalar (faqat taxlam ko'rinadi, soni emas)
        self.taken_cards = [[] for _ in range(self.n)]   # qo'l oxirida ochib sanash uchun
        self.trick_no = 0
        self.plays = []          # [{"seat", "cards", "beat"}]
        self.best = None
        self.last = None
        self.phase = "play"
        self.summary = None
        pre = f"{self.hand_no}-qo'l. " if self.target else ""
        self.msg = f"{pre}{self.names[self.leader]} birinchi yuradi"
        self._check_bura()
        if self.phase == "play":
            self._out_of_turn(pre)

    def team(self, s):
        return s % 2 if self.teams else s

    def _special(self, h):
        """Navbatsiz yurish huquqini beradigan qo'l (sababi) yoki None."""
        if len(h) < self.hand:
            return None
        r = self.rules
        if r["navbatsiz"] and len({suit(c) for c in h}) == 1:
            return "pishgan qo'l"
        if r["moskva"] and sum(rank(c) == 14 for c in h) >= 3 and f"14{self.trump}" in h:
            return "Moskva"
        if r["konca"] and all(rank(c) in (14, 10) for c in h):
            return f"{self.hand} konca"
        return None

    def _out_of_turn(self, pre=""):
        for s in self._order(self.leader):
            why = self._special(self.hands[s])
            if why:
                self.leader = s
                self.msg = f"{pre}{self.names[s]}: {why} — navbatsiz yuradi ⚡"
                return

    def _order(self, s):
        return [(s + k) % self.n for k in range(self.n)]

    def _deal_round(self, start):
        """Haqiqiy tarqatish kabi: yutgandan boshlab navbat bilan BITTADAN karta.
        Koloda yetmasa ham qolgan kartalar teng bo'linadi — hammada karta baravar qoladi."""
        while self.deck:
            gave = False
            for s in self._order(start):
                if self.deck and len(self.hands[s]) < self.hand:
                    self.hands[s].append(self.deck.pop())
                    gave = True
            if not gave:
                break
        self._check_switch()

    def _check_switch(self):
        if self.hidden and not self.deck and not self.switched:
            # oxirgi (yopiq) karta chiqdi — kozir unga almashadi
            self.switched = True
            old = self.trump
            self.trump = suit(self.hidden)
            c = self.hidden
            lab = {11: "J", 12: "Q", 13: "K", 14: "A"}.get(rank(c), str(rank(c)))
            self.switch_note = (f"Oxirgi karta {lab}{SYM[self.trump]} — kozir almashdi: endi kozir {SYM[self.trump]}"
                                if self.trump != old else f"Oxirgi karta {lab}{SYM[self.trump]} — kozir o'zgarmadi ({SYM[old]})")

    @property
    def turn(self):
        if self.finished or self.phase != "play":
            return None
        return self._order(self.leader)[len(self.plays)]

    def _best_cards(self):
        return next(p["cards"] for p in self.plays if p["seat"] == self.best and p["beat"])

    def _win(self, seat, msg, bura=False):
        self._end_hand([seat], msg, bura)

    def _team_points(self, s):
        return sum(self.points[x] for x in range(self.n) if self.team(x) == self.team(s))

    def _end_hand(self, winners, msg, bura=False):
        if self.teams:          # sherik ham yutgan hisoblanadi
            wt = {self.team(w) for w in winners}
            winners = [s for s in range(self.n) if self.team(s) in wt]
        if not self.target:                       # bitta qo'l
            self.finished = True
            self.phase = "done"
            if len(winners) == 1:
                self.outcome = ["win" if s in winners else "lose" for s in range(self.n)]
            else:
                self.outcome = ["draw" if s in winners else "lose" for s in range(self.n)]
            self.msg = msg
            return
        rows = []
        for s in range(self.n):
            p = self._team_points(s) if self.teams else self.points[s]
            if s in winners:
                add = 0
            elif bura:
                add = 4
            else:
                add = 2 if p >= 31 else (4 if p > 0 else 6)   # 31+ → 2, 1–30 → 4, 0 → 6
            self.pen[s] += add
            rows.append({"name": self.names[s], "add": add, "total": self.pen[s],
                         "note": "BURA" if (bura and s in winners) else f"{p} ochko"})
        self.summary = rows
        self.phase = "hand_end"
        self._next_leader = winners[0]
        if any(p >= self.target for p in self.pen):
            low = min(self.pen)
            best = [s for s in range(self.n) if self.pen[s] == low]
            self.finished = True
            single = len({self.team(b) for b in best}) == 1
            self.outcome = [("win" if single else "draw") if s in best else "lose" for s in range(self.n)]
            out = ", ".join(self.names[s] for s in range(self.n) if self.pen[s] >= self.target)
            self.msg = f"{msg}. {out} {self.target} jarimaga yetdi — partiya tugadi"
        else:
            self.msg = msg

    def _check_bura(self):
        for s in self._order(self.leader):
            h = self.hands[s]
            if len(h) == self.hand and all(suit(c) == self.trump for c in h):
                self._win(s, f"BURA! 🔥 {self.names[s]}da {self.hand} ta kozir", bura=True)
                return

    def _beats_all(self, lead, resp):
        return any(all(beats(a, d, self.trump) for a, d in zip(lead, p))
                   for p in permutations(resp))

    def act(self, seat, a):
        if self.finished:
            raise GameError("O'yin tugagan")
        t = a.get("type")
        if t == "next":
            if self.phase != "hand_end":
                raise GameError("Qo'l hali tugamagan")
            self._new_hand(self._next_leader)
            return
        if seat != self.turn:
            raise GameError("Hozir sizning navbatingiz emas")
        cards = a.get("cards") or []
        if (not isinstance(cards, list) or len(set(cards)) != len(cards)
                or any(c not in self.hands[seat] for c in cards)):
            raise GameError("Kartalar noto'g'ri")
        if t == "lead":
            if self.plays:
                raise GameError("Hozir javob berish kerak")
            if not 1 <= len(cards) <= self.hand:
                raise GameError(f"1 tadan {self.hand} tagacha karta tanlang")
            if len({suit(c) for c in cards}) != 1:
                raise GameError("Kartalar bir xil mastda bo'lishi kerak")
            if len(cards) > min(len(self.hands[s]) for s in range(self.n) if s != seat):
                raise GameError("Boshqalarda shuncha karta yo'q")
            for c in cards:
                self.hands[seat].remove(c)
            self.plays.append({"seat": seat, "cards": cards, "beat": True})
            self.best = seat
            self.msg = f"{self.names[seat]} {len(cards)} ta karta bilan yurdi"
        elif t == "respond":
            if not self.plays:
                raise GameError("Avval yurish kerak")
            k = len(self.plays[0]["cards"])
            if len(cards) != k:
                raise GameError(f"{k} ta karta tanlang")
            target = self._best_cards()
            beat = self._beats_all(target, cards)
            if (not beat and self.rules["majburiy"]
                    and any(self._beats_all(target, c) for c in combinations(self.hands[seat], k))):
                raise GameError("Urish majburiy: ura oladigan kartalaringiz bor")
            for c in cards:
                self.hands[seat].remove(c)
            self.plays.append({"seat": seat, "cards": cards, "beat": beat})
            if beat:
                self.best = seat
                self.msg = f"{self.names[seat]} urdi!"
            else:
                self.msg = f"{self.names[seat]} tashladi"
            if len(self.plays) == self.n:
                self._resolve()
        else:
            raise GameError("Noma'lum harakat")

    def _resolve(self):
        w = self.best
        gained = sum(bpts(c) for p in self.plays for c in p["cards"])
        self.points[w] += gained
        self.taken[w] += sum(len(p["cards"]) for p in self.plays)
        self.taken_cards[w] += [c for p in self.plays for c in p["cards"]]
        self.trick_no += 1
        self.last = {"plays": self.plays, "winner": w, "gained": gained}
        self.msg = f"{self.names[w]} kartalarni oldi"
        self.plays, self.best = [], None
        self.leader = w
        self._deal_round(w)
        if self.switch_note and self.switched and not self.deck and self.trick_no and not getattr(self, "_noted", False):
            self._noted = True
            self.msg += " · " + self.switch_note
        if not self.deck and any(not h for h in self.hands):
            pts = [self._team_points(s) for s in range(self.n)] if self.teams else self.points
            top = max(pts)
            winners = [s for s in range(self.n) if pts[s] == top]
            who = " va ".join(self.names[s] for s in winners)
            self._end_hand(winners, f"Kartalar tugadi. Eng ko'p ochko: {who} ({top}) 🏆")
            return

    def _plays_view(self, plays):
        return [{"name": self.names[p["seat"]],
                 "cards": p["cards"] if p["beat"] else None,
                 "n": len(p["cards"])} for p in plays]

    def view(self, seat):
        turn = self.turn
        fin = self.finished or self.phase != "play"
        # taxlam balandligi: 0 — bo'sh, 1..4 — taxminiy (aniq son ko'rsatilmaydi)
        pile = [0 if t == 0 else min(4, 1 + t // 7) for t in self.taken]
        players = [{"name": self.names[s], "count": len(self.hands[s]),
                    "info": "" if self.target else (f"{self.points[s]} ochko" if fin else ""),
                    "turn": s == turn, "out": False, "pile": pile[s],
                    "mate": self.teams and s != seat and self.team(s) == self.team(seat)}
                   for s in range(self.n)]
        buttons = []
        if self.phase == "hand_end" and not self.finished:
            buttons.append(_btn("next", "▶️ Keyingi qo'l", "ok"))
        last = None
        if self.last:
            last = {"plays": self._plays_view(self.last["plays"]),
                    "winner": self.names[self.last["winner"]], "winner_seat": self.last["winner"],
                    "won": self.last["winner"] == seat, "n": f"{self.hand_no}.{self.trick_no}"}
        return {
            "game": "bura", "seat": seat, "players": players,
            "hand": sort_hand(self.hands[seat], self.trump),
            "deck": len(self.deck), "trump": self.trump,
            "trump_card": self.trump_card if len(self.deck) > (1 if self.hidden else 0) else None,
            "hidden": bool(self.hidden) and not self.switched,
            "switch_note": self.switch_note,
            "plays": self._plays_view(self.plays),
            "mode": "lead" if not self.plays else "respond",
            "need": len(self.plays[0]["cards"]) if self.plays else 0,
            "my_turn": turn == seat, "buttons": buttons,
            "points": self.points[seat] if fin else None, "pile": pile[seat], "last": last,
            "phase": self.phase, "summary": self.summary, "target": self.target,
            "pen": self.pen[seat], "hand_no": self.hand_no,
            "reveal": [{"name": self.names[s], "seat": s, "cards": self.taken_cards[s], "points": self.points[s]}
                       for s in range(self.n)] if fin else None,
            "board": ({"title": f"Jarima · {self.target} gacha", "rows": [
                {"name": " + ".join(self.names[x] for x in range(self.n) if self.team(x) == t),
                 "val": self.pen[t], "me": t == self.team(seat)} for t in (0, 1)]} if self.teams else
                {"title": f"Jarima · {self.target} gacha", "rows": [
                    {"name": self.names[s], "val": self.pen[s], "me": s == seat} for s in range(self.n)]}) if self.target else None,
            "teams": self.teams, "rules": self.rules,
            "must_beat": self.rules["majburiy"],
            "msg": self.msg, "finished": self.finished,
            "result": self.outcome[seat] if self.outcome else None,
        }

    def bot_action(self, seat):
        if self.finished or self.phase != "play" or seat != self.turn:
            return None
        h = self.hands[seat]
        tr = self.trump
        if not self.plays:
            groups = {}
            for c in h:
                if suit(c) != tr:
                    groups.setdefault(suit(c), []).append(c)
            limit = min(len(self.hands[s]) for s in range(self.n) if s != seat)
            for g in sorted(groups.values(), key=lambda g: -sum(bpts(c) for c in g)):
                if 2 <= len(g) <= limit and sum(bpts(c) for c in g) >= 14:
                    return {"type": "lead", "cards": g}
            non = [c for c in h if suit(c) != tr] or h
            return {"type": "lead", "cards": [min(non, key=lambda c: (bpts(c), rank(c)))]}
        target = self._best_cards()
        k = len(target)
        best, best_cost = None, None
        for combo in combinations(h, k):
            if self._beats_all(target, combo):
                cost = sum((20 if suit(c) == tr else 0) + bpts(c) + rank(c) * 0.1 for c in combo)
                if best is None or cost < best_cost:
                    best, best_cost = list(combo), cost
        table_pts = sum(bpts(c) for p in self.plays for c in p["cards"])
        uses_trump = best is not None and any(suit(c) == tr for c in best)
        if best and self.rules["majburiy"]:
            return {"type": "respond", "cards": best}
        partner_wins = self.teams and self.team(self.best) == self.team(seat)
        if best and not partner_wins and (table_pts > 0 or not uses_trump or not self.deck):
            return {"type": "respond", "cards": best}
        if partner_wins:          # sherik yutyapti — unga ochkoli kartalarni "qo'shib" beramiz
            give = sorted(h, key=lambda c: (suit(c) == tr, -bpts(c)))[:k]
            if self._beats_all(target, give) and self.rules["majburiy"]:
                return {"type": "respond", "cards": give}
            return {"type": "respond", "cards": give}
        disc = sorted(h, key=lambda c: (suit(c) == tr, bpts(c), rank(c)))[:k]
        return {"type": "respond", "cards": disc}


# =================================================================== 108

VAL108 = {6: 6, 7: 7, 8: 8, 9: 0, 10: 10, 11: 2, 12: 3, 13: 4, 14: 11}


class G108:
    """108 (101 ga o'xshash), 2–4 kishi, 36 karta, har kimga 4 yoki 6 tadan.
    Ochiq kartaga mast yoki qiymati mos karta tashlanadi. Dama — istalgan kartaga, mastni o'zi tanlaydi.
      6 — o'sha o'yinchi uni yopishi kerak (yana karta tashlaydi, bo'lmasa oladi)
      7 — keyingi o'yinchi 1 ta karta oladi
      8 — keyingi o'yinchi 2 ta karta oladi va yurmaydi
      Pika korol (K♠) — keyingi o'yinchi 4 ta karta oladi va yurmaydi
      Tuz (A) — keyingi o'yinchi yurmaydi
    Mos karta bo'lmasa — 1 ta olinadi, baribir bo'lmasa — pas.
    Kartasi birinchi tugagan raundni yutadi, qolganlarga qo'lidagi kartalar ochkosi yoziladi:
      6=6, 7=7, 8=8, 9=0, 10=10, J=2, Q=3, K=4, A=11.
    Raundni dama bilan tugatsa: −20 (pika dama bilan −40).
    Ochko roppa-rosa 108 bo'lsa — 0 ga qaytadi. 108 dan oshsa — o'yindan chiqadi.
    Oxirgi qolgan o'yinchi yutadi."""
    kind = "108"
    MIN, MAX = 2, 4
    HANDS = (4, 6)

    def __init__(self, names, hand=6, **_):
        self.hand = hand if hand in self.HANDS else 6
        self.names = list(names)
        self.n = len(names)
        self.scores = [0] * self.n
        self.out = [False] * self.n
        self.round_no = 0
        self.finished = False
        self.outcome = None
        self.summary = None
        self._new_round(random.randrange(self.n))

    def _new_round(self, starter):
        self.round_no += 1
        self.deck = new_deck()
        self.hands = [[] for _ in range(self.n)]
        for _ in range(self.hand):
            for s in range(self.n):
                if not self.out[s]:
                    self.hands[s].append(self.deck.pop())
        self.discard = [self.deck.pop()]
        self.suit_now = suit(self.discard[-1])
        self.turn = starter
        self.drawn = False
        self.cover = False
        self.phase = "play"
        self.summary = None
        self.msg = f"{self.round_no}-raund. {self.names[starter]} boshlaydi"

    def _next(self, s):
        for k in range(1, self.n + 1):
            j = (s + k) % self.n
            if not self.out[j]:
                return j
        return s

    def _draw(self, s, k):
        got = 0
        for _ in range(k):
            if not self.deck:
                top = self.discard[-1]
                self.deck = self.discard[:-1]
                random.shuffle(self.deck)
                self.discard = [top]
            if not self.deck:
                break
            self.hands[s].append(self.deck.pop())
            got += 1
        return got

    def can_play(self, c):
        top = self.discard[-1]
        return rank(c) == 12 or suit(c) == self.suit_now or rank(c) == rank(top)

    def _no_cards_left(self):
        return not self.deck and len(self.discard) <= 1

    def act(self, seat, a):
        if self.finished:
            raise GameError("O'yin tugagan")
        t = a.get("type")
        if t == "next":
            if self.phase != "round_end":
                raise GameError("Raund hali tugamagan")
            self._new_round(self._last_winner)
            return
        if self.phase != "play":
            raise GameError("Raund tugadi")
        if seat != self.turn:
            raise GameError("Hozir sizning navbatingiz emas")
        if t == "play":
            c = a.get("card")
            if c not in self.hands[seat]:
                raise GameError("Bunday karta yo'q")
            if not self.can_play(c):
                raise GameError("Bu karta mos kelmaydi")
            self.hands[seat].remove(c)
            self.discard.append(c)
            r = rank(c)
            if r == 12:
                ch = a.get("suit")
                self.suit_now = ch if ch in SUITS else suit(c)
            else:
                self.suit_now = suit(c)
            self.drawn = False
            if r == 6:
                self.cover = True
                self.msg = f"{self.names[seat]}: 6 — yopishi kerak"
                return
            self.cover = False
            if not self.hands[seat]:
                self._end_round(seat, c)
                return
            nxt = self._next(seat)
            if r == 7:
                self._draw(nxt, 1)
                self.msg = f"{cname(c)}: {self.names[nxt]} 1 ta karta oldi"
                self.turn = nxt
            elif r == 8:
                self._draw(nxt, 2)
                self.msg = f"{cname(c)}: {self.names[nxt]} 2 ta oldi va yurmaydi"
                self.turn = self._next(nxt)
            elif r == 13 and suit(c) == "S":
                self._draw(nxt, 4)
                self.msg = f"K♠: {self.names[nxt]} 4 ta oldi va yurmaydi"
                self.turn = self._next(nxt)
            elif r == 14:
                self.msg = f"Tuz: {self.names[nxt]} yurmaydi"
                self.turn = self._next(nxt)
            elif r == 12:
                self.msg = f"{self.names[seat]} damani tashladi: mast {SYM[self.suit_now]}"
                self.turn = nxt
            else:
                self.msg = f"{self.names[seat]} {cname(c)} tashladi"
                self.turn = nxt
        elif t == "draw":
            if self.drawn and not self.cover:
                raise GameError("Siz allaqachon karta oldingiz")
            got = self._draw(seat, 1)
            self.drawn = True
            if not got:
                self.cover = False      # karta qolmadi — pas qilishga ruxsat
            self.msg = f"{self.names[seat]} karta oldi"
        elif t == "pass":
            if self.cover or not self.drawn:
                raise GameError("Avval karta oling")
            self.drawn = False
            self.turn = self._next(seat)
            self.msg = f"{self.names[seat]} pas"
        else:
            raise GameError("Noma'lum harakat")

    def _end_round(self, w, last_card):
        rows = []
        for s in range(self.n):
            if self.out[s]:
                continue
            if s == w:
                add = (-40 if last_card == "12S" else -20) if rank(last_card) == 12 else 0
            else:
                add = sum(VAL108[rank(c)] for c in self.hands[s])
            self.scores[s] += add
            note = ""
            if self.scores[s] == 108:
                self.scores[s] = 0
                note = "108 — 0 ga qaytdi! 🎯"
            elif self.scores[s] > 108:
                self.out[s] = True
                note = "chiqib ketdi ❌"
            rows.append({"name": self.names[s], "add": add, "total": self.scores[s], "note": note})
        self.summary = rows
        self._last_winner = w
        self.phase = "round_end"
        active = [s for s in range(self.n) if not self.out[s]]
        if len(active) <= 1:
            self.finished = True
            self.outcome = ["win" if s in active else "lose" for s in range(self.n)]
            self.msg = f"{self.names[active[0]]} g'olib! 🏆"
        else:
            self.msg = f"{self.names[w]} raundni yutdi"

    def view(self, seat):
        my = (not self.finished) and self.phase == "play" and self.turn == seat
        players = [{"name": self.names[s], "count": len(self.hands[s]),
                    "info": "", "turn": self.phase == "play" and s == self.turn,
                    "out": self.out[s]} for s in range(self.n)]
        buttons = []
        if my:
            if self.cover or not self.drawn:
                buttons.append(_btn("draw", "🂠 Karta olish", "warn"))
            if self.drawn and not self.cover:
                buttons.append(_btn("pass", "⏭ Pas", "ok"))
        if self.phase == "round_end" and not self.finished:
            buttons.append(_btn("next", "▶️ Keyingi raund", "ok"))
        return {
            "game": "108", "seat": seat, "players": players,
            "hand": sort_hand(self.hands[seat]),
            "playable": [c for c in self.hands[seat] if self.can_play(c)] if my else [],
            "deck": len(self.deck), "top": self.discard[-1], "suit_now": self.suit_now,
            "cover": self.cover and my,
            "my_turn": my, "buttons": buttons,
            "score": self.scores[seat], "out": self.out[seat],
            "board": {"title": "Ochko · 108 gacha", "rows": [
                {"name": self.names[s], "val": self.scores[s], "me": s == seat, "out": self.out[s]}
                for s in range(self.n)]},
            "summary": self.summary, "phase": self.phase,
            "msg": self.msg, "finished": self.finished,
            "result": self.outcome[seat] if self.outcome else None,
        }

    def bot_action(self, seat):
        if self.finished or self.phase != "play" or seat != self.turn:
            return None
        h = self.hands[seat]
        playable = [c for c in h if self.can_play(c)]
        if playable:
            def key(c):
                r = rank(c)
                spare_six = r == 6 and len(h) > 1
                return (r != 12, r != 6 or spare_six, VAL108[r], r)
            c = max(playable, key=key)
            act = {"type": "play", "card": c}
            if rank(c) == 12:
                rest = [x for x in h if x != c]
                counts = {s: sum(1 for x in rest if suit(x) == s) for s in SUITS}
                act["suit"] = max(SUITS, key=lambda s: counts[s])
            return act
        if self.cover or not self.drawn:
            return {"type": "draw"}
        return {"type": "pass"}


# =================================================================== POGON

POGON_STAGES = [6, 7, 8, 9, 10, 11, "12S"]
POGON_LABEL = {6: "6", 7: "7", 8: "8", 9: "9", 10: "10", 11: "J", "12S": "Q♠"}


class Pogon:
    """Pogon — durak o'yinlari ketma-ket o'ynaladi. Har tomonning bosqichi bor:
    6 → 7 → 8 → 9 → 10 → valet → pika dama. Durakdan chiqayotganda oxirgi tashlagan kartangiz
    bosqich qiymatida bo'lsa (oxirgi bosqichda — aynan pika dama), keyingi bosqichga o'tasiz.
    Pika damadan birinchi o'tgan tomon yutadi. 2 ga 2 rejimida bosqich jamoaniki."""
    kind = "pogon"
    MIN, MAX = 2, 4
    HANDS = (4, 6)

    def __init__(self, names, hand=6, teams=False, **_):
        self.names = list(names)
        self.n = len(names)
        self.hand = hand if hand in self.HANDS else 6
        self.teams = bool(teams) and self.n == 4
        self.stage = [0] * self.n          # tomon (jamoa) bo'yicha: team(s) indeksida
        self.round_no = 0
        self.finished = False
        self.outcome = None
        self.summary = None
        self._new_round()

    def team(self, s):
        return s % 2 if self.teams else s

    def target(self, s):
        i = self.stage[self.team(s)]
        return POGON_STAGES[i] if i < len(POGON_STAGES) else None

    def _new_round(self):
        self.round_no += 1
        self.d = Durak(self.names, hand=self.hand, teams=self.teams)
        self.d.keep = {s: self.target(s) for s in range(self.n)}
        self.phase = "play"
        self.summary = None
        self.msg = f"{self.round_no}-raund. " + self.d.msg

    @property
    def deck(self):
        return self.d.deck

    def act(self, seat, a):
        if self.finished:
            raise GameError("O'yin tugagan")
        if a.get("type") == "next":
            if self.phase != "round_end":
                raise GameError("Raund hali tugamagan")
            self._new_round()
            return
        if self.phase != "play":
            raise GameError("Raund tugadi")
        self.d.act(seat, a)
        self.msg = self.d.msg
        if self.d.finished:
            self._end_round()

    def _end_round(self):
        rows, advanced = [], set()
        sides = sorted({self.team(s) for s in range(self.n)})
        for t in sides:
            mem = [s for s in range(self.n) if self.team(s) == t]
            before = self.stage[t]
            tgt = POGON_STAGES[before] if before < len(POGON_STAGES) else None
            hit = None
            for s in mem:
                c = self.d.last_out.get(s)
                if c and tgt is not None and (c == tgt if isinstance(tgt, str) else rank(c) == tgt):
                    hit = (s, c)
            if hit and t not in advanced:
                self.stage[t] += 1
                advanced.add(t)
            name = " + ".join(self.names[x] for x in mem)
            lastc = ", ".join(cname(self.d.last_out[s]) for s in mem if s in self.d.last_out)
            if hit:
                note = f"{cname(hit[1])} bilan chiqdi — pogon! ⭐"
            elif lastc:
                note = f"oxirgi karta {lastc} — bosqich {POGON_LABEL[tgt] if tgt else ''} emas"
            else:
                note = "chiqa olmadi"
            rows.append({"name": name, "add": "⬆" if hit else "·",
                         "total": self._label(t), "note": note})
        self.summary = rows
        self.phase = "round_end"
        champs = [t for t in sides if self.stage[t] >= len(POGON_STAGES)]
        if champs:
            self.finished = True
            win_t = champs[0]
            self.outcome = ["win" if self.team(s) == win_t else "lose" for s in range(self.n)]
            self.msg = " va ".join(self.names[s] for s in range(self.n) if self.team(s) == win_t) + \
                " pika damagacha yetdi — Pogon g'olibi! 🏆"
        else:
            self.msg = self.d.msg + (" · Bosqichdan o'tdi: " + ", ".join(
                " + ".join(self.names[x] for x in range(self.n) if self.team(x) == t) for t in advanced)
                if advanced else " · Hech kim bosqichdan o'tmadi")

    def _label(self, t):
        i = self.stage[t]
        return POGON_LABEL[POGON_STAGES[i]] if i < len(POGON_STAGES) else "✓"

    def view(self, seat):
        v = self.d.view(seat)
        sides = sorted({self.team(s) for s in range(self.n)})
        v.update({
            "game": "pogon", "round_no": self.round_no, "phase": self.phase,
            "summary": self.summary, "msg": self.msg,
            "finished": self.finished, "result": self.outcome[seat] if self.outcome else None,
            "goal": self._label(self.team(seat)),
            "board": {"title": "Pogon bosqichi", "rows": [
                {"name": " + ".join(self.names[x] for x in range(self.n) if self.team(x) == t),
                 "val": self._label(t), "me": t == self.team(seat)} for t in sides]},
        })
        if self.phase == "round_end":
            v["buttons"] = [] if self.finished else [_btn("next", "▶️ Keyingi raund", "ok")]
            v["my_turn"] = False
            v["playable"] = []
        return v

    def bot_action(self, seat):
        if self.finished or self.phase != "play":
            return None
        return self.d.bot_action(seat)


GAMES = {"durak": Durak, "bura": Bura, "108": G108, "pogon": Pogon}
