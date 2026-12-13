"""Rus shashkasi 8×8 — 2 kishi, bot bilan.

Qoidalar: oddiy dona oldinga diagonal yuradi, urish oldinga ham, orqaga ham.
Urish majburiy, ketma-ket urish davom ettiriladi. Oxirgi qatorga yetgan dona damaga aylanadi
(urish paytida yetsa — dama bo'lib urishni davom ettiradi). Dama diagonal bo'ylab istalgan
masofaga yuradi va uzoqdan uradi. Urilgan donalar yurish tugagach olinadi (bir donani ikki marta urib bo'lmaydi).
Yurish qolmagan yoki donasi tugagan tomon yutqazadi.
"""
import random

from cards import GameError

DIRS = [(-1, -1), (-1, 1), (1, -1), (1, 1)]
LETTERS = "abcdefgh"


def inb(r, c):
    return 0 <= r < 8 and 0 <= c < 8


def sq(r, c):
    return f"{LETTERS[c]}{8 - r}"


def color_of(p):
    return p.lower() if p else None


def start_board():
    b = [[None] * 8 for _ in range(8)]
    for r in range(8):
        for c in range(8):
            if (r + c) % 2 == 1:
                if r < 3:
                    b[r][c] = "b"
                elif r > 4:
                    b[r][c] = "w"
    return b


def _promote_row(color):
    return 0 if color == "w" else 7


def _captures_from(board, r, c, piece, captured, path, out):
    """Ketma-ket urishlarni topadi. out ga (path, captured, final_piece) qo'shadi."""
    color = color_of(piece)
    king = piece.isupper()
    found = []
    for dr, dc in DIRS:
        if king:
            i = 1
            while inb(r + dr * i, c + dc * i) and board[r + dr * i][c + dc * i] is None:
                i += 1
            er, ec = r + dr * i, c + dc * i
            if not inb(er, ec) or color_of(board[er][ec]) == color or (er, ec) in captured:
                continue
            lands = []
            j = 1
            while inb(er + dr * j, ec + dc * j) and board[er + dr * j][ec + dc * j] is None:
                lands.append((er + dr * j, ec + dc * j))
                j += 1
            if lands:
                found.append(((er, ec), lands))
        else:
            er, ec = r + dr, c + dc
            lr, lc = r + 2 * dr, c + 2 * dc
            if (inb(lr, lc) and board[lr][lc] is None and board[er][ec] is not None
                    and color_of(board[er][ec]) != color and (er, ec) not in captured):
                found.append(((er, ec), [(lr, lc)]))
    any_found = False
    for enemy, lands in found:
        cap2 = captured + [enemy]
        conts = []
        for (lr, lc) in lands:
            p2 = piece
            if not king and lr == _promote_row(color):
                p2 = piece.upper()
            sub = []
            _captures_from(board, lr, lc, p2, cap2, path + [(lr, lc)], sub)
            conts.append(((lr, lc), p2, sub))
        # davom ettirish mumkin bo'lgan joy bo'lsa — faqat o'sha joylarga tushish mumkin
        if any(sub for _, _, sub in conts):
            conts = [x for x in conts if x[2]]
        for (lr, lc), p2, sub in conts:
            any_found = True
            if sub:
                out.extend(sub)
            else:
                out.append((path + [(lr, lc)], cap2, p2))
    return any_found


def legal_moves(board, color):
    caps, simple = [], []
    for r in range(8):
        for c in range(8):
            p = board[r][c]
            if color_of(p) != color:
                continue
            board[r][c] = None          # yuruvchi dona o'z joyini bo'shatadi
            _captures_from(board, r, c, p, [], [(r, c)], caps)
            board[r][c] = p
            if caps:
                continue
            if p.isupper():
                for dr, dc in DIRS:
                    i = 1
                    while inb(r + dr * i, c + dc * i) and board[r + dr * i][c + dc * i] is None:
                        simple.append(([(r, c), (r + dr * i, c + dc * i)], [], p))
                        i += 1
            else:
                fwd = -1 if color == "w" else 1
                for dc in (-1, 1):
                    nr, nc = r + fwd, c + dc
                    if inb(nr, nc) and board[nr][nc] is None:
                        p2 = p.upper() if nr == _promote_row(color) else p
                        simple.append(([(r, c), (nr, nc)], [], p2))
    return caps if caps else simple


def apply_move(board, move):
    path, captured, final = move
    b = [row[:] for row in board]
    (r0, c0), (r1, c1) = path[0], path[-1]
    b[r0][c0] = None
    for (er, ec) in captured:
        b[er][ec] = None
    b[r1][c1] = final
    return b


def evaluate(board):
    """Oq uchun baho (musbat — oq yaxshi)."""
    s = 0
    for r in range(8):
        for c in range(8):
            p = board[r][c]
            if not p:
                continue
            v = 3.0 if p.isupper() else 1.0 + (0.06 * ((7 - r) if p == "w" else r) if p.islower() else 0)
            if 2 <= c <= 5 and 2 <= r <= 5:
                v += 0.05
            s += v if p.lower() == "w" else -v
    return s


def _search(board, color, depth, alpha, beta):
    moves = legal_moves(board, color)
    if not moves:
        return -1000 - depth
    if depth == 0:
        e = evaluate(board)
        return e if color == "w" else -e
    best = -10 ** 9
    other = "b" if color == "w" else "w"
    for m in moves:
        v = -_search(apply_move(board, m), other, depth - 1, -beta, -alpha)
        if v > best:
            best = v
        if best > alpha:
            alpha = best
        if alpha >= beta:
            break
    return best


class Shashka:
    kind = "shashka"
    MIN, MAX = 2, 2

    def __init__(self, names, **_):
        self.names = list(names)
        self.n = 2
        self.board = start_board()
        self.turn = 0            # 0 — oq (pastda), 1 — qora
        self.last = None
        self.quiet = 0           # urishsiz va oddiy dona yurmagan yurishlar soni
        self.finished = False
        self.outcome = None
        self.msg = f"{self.names[0]} (oq) boshlaydi"
        self._moves = legal_moves(self.board, "w")

    @staticmethod
    def color(seat):
        return "w" if seat == 0 else "b"

    def act(self, seat, a):
        if self.finished:
            raise GameError("O'yin tugagan")
        if seat != self.turn:
            raise GameError("Hozir raqib navbati")
        if a.get("type") != "move":
            raise GameError("Noma'lum harakat")
        path = [tuple(x) for x in (a.get("path") or []) if isinstance(x, (list, tuple)) and len(x) == 2]
        move = next((m for m in self._moves if m[0] == path), None)
        if not move:
            raise GameError("Bunday yurish yo'q")
        piece = self.board[path[0][0]][path[0][1]]
        self.board = apply_move(self.board, move)
        self.last = {"path": [list(p) for p in path], "captured": [list(p) for p in move[1]]}
        if move[1] or piece.islower():
            self.quiet = 0
        else:
            self.quiet += 1
        n = len(move[1])
        self.msg = f"{self.names[seat]}: {sq(*path[0])}→{sq(*path[-1])}" + (f" (urdi: {n})" if n else "")
        if piece.islower() and move[2].isupper():
            self.msg += " 👑 dama!"
        self.turn = 1 - seat
        self._moves = legal_moves(self.board, self.color(self.turn))
        if not self._moves:
            self.finished = True
            self.outcome = ["win" if s == seat else "lose" for s in range(2)]
            self.msg = f"{self.names[seat]} yutdi! 🏆"
        elif self.quiet >= 30:
            self.finished = True
            self.outcome = ["draw", "draw"]
            self.msg = "30 yurish davomida urish bo'lmadi — durang 🤝"

    def view(self, seat):
        my = (not self.finished) and self.turn == seat
        counts = {"w": 0, "b": 0}
        for row in self.board:
            for p in row:
                if p:
                    counts[p.lower()] += 1
        mine, theirs = self.color(seat), self.color(1 - seat)
        players = [{"name": self.names[s], "count": counts[self.color(s)],
                    "info": "⚪ oq" if s == 0 else "⚫ qora", "turn": not self.finished and self.turn == s,
                    "out": False} for s in range(2)]
        return {
            "game": "shashka", "seat": seat, "players": players,
            "board": ["".join(p or "." for p in row) for row in self.board],
            "color": mine, "my_turn": my,
            "moves": [[list(p) for p in m[0]] for m in self._moves] if my else [],
            "must_capture": my and bool(self._moves and self._moves[0][1]),
            "last": self.last, "mine": counts[mine], "theirs": counts[theirs],
            "buttons": [], "msg": self.msg, "finished": self.finished,
            "result": self.outcome[seat] if self.outcome else None,
        }

    def bot_action(self, seat, depth=4):
        if self.finished or seat != self.turn:
            return None
        color = self.color(seat)
        other = "b" if color == "w" else "w"
        scored = []
        for m in self._moves:
            v = -_search(apply_move(self.board, m), other, depth - 1, -10 ** 9, 10 ** 9)
            scored.append((v, m))
        top = max(v for v, _ in scored)
        choice = random.choice([m for v, m in scored if v >= top - 0.01])
        return {"type": "move", "path": [list(p) for p in choice[0]]}
