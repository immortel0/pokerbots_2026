"""
best_bot.py — V10 Enhanced

Based on V10's proven core (simplicity, aggression, accurate equity) with
five targeted improvements informed by tournament data & V11 failure analysis:

CHANGES FROM V10:
  1. EVAL7 HAND STRENGTH — Use actual hand ranking to detect straights,
     flushes, sets, full houses. V10's _has_two_pair_or_better misses these.
  2. SCALED RIVER THRESHOLDS — River call threshold scales with bet size
     instead of flat ≥0.50. Small bets need ~0.50, overbets need ~0.65.
  3. LIGHT RANGE DISCOUNT — Track opponent streets bet and apply a gentle
     discount (much lighter than V11's which over-folded).
  4. SOFT INVESTMENT CEILING — With one pair, limit multi-street barreling.
     Two-pair+ can barrel freely. Ceiling is generous (not V11's rigid caps).
  5. HARD RIVER FILTER — Big river bet (≥70% pot) + less than two pair → FOLD.
     This single rule saved V11 ~42k chips over 1000 hands in data analysis.

KEPT FROM V10 (not broken, don't fix):
  - Simple OpponentModel (no archetypes — they misfire)
  - Preflop thresholds (0.40 SB open, 0.50 BB raise)
  - Aggressive betting when checked to (0.58/0.46 thresholds)
  - High MC sample counts (200 default)
  - Auction bidding strategy
  - Continuation bet + semi-bluff logic
"""

from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState, STARTING_STACK, BIG_BLIND, SMALL_BLIND
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

import eval7
import random

RANK_ORDER = '23456789TJQKA'
RANK_VAL = {r: i for i, r in enumerate(RANK_ORDER)}
_DECK_52 = [eval7.Card(r + s) for r in RANK_ORDER for s in 'dhsc']

# ── Preflop Table ──────────────────────────────────────────────────────────


def _build_preflop_table():
    table = {}
    for hi in range(2, 15):
        for lo in range(2, hi + 1):
            for suited in (True, False):
                if hi == lo:
                    vals = {14: 0.852, 13: 0.823, 12: 0.795, 11: 0.773, 10: 0.752,
                            9: 0.721, 8: 0.692, 7: 0.663, 6: 0.633, 5: 0.604,
                            4: 0.575, 3: 0.546, 2: 0.517}
                    s = vals[hi]
                else:
                    gap = hi - lo
                    s = 0.15 + 0.022 * hi + 0.010 * lo
                    if suited:
                        s += 0.04
                    if gap == 1:
                        s += 0.04
                    elif gap == 2:
                        s += 0.02
                    elif gap == 3:
                        s += 0.005
                    elif gap >= 5:
                        s -= 0.035
                    if hi == 14:
                        s += 0.05
                        if lo >= 13:
                            s += 0.04
                        elif lo >= 12:
                            s += 0.02
                        elif lo >= 11:
                            s += 0.01
                    elif hi == 13 and lo >= 12:
                        s += 0.025
                table[(hi, lo, suited)] = max(0.0, min(1.0, s))
    overrides = {
        (14, 14, False): 0.852, (13, 13, False): 0.823, (12, 12, False): 0.795,
        (11, 11, False): 0.773, (10, 10, False): 0.752, (9, 9, False): 0.721,
        (14, 13, True): 0.667, (14, 13, False): 0.655, (14, 12, True): 0.640,
        (14, 12, False): 0.627, (14, 11, True): 0.627, (14, 11, False): 0.614,
        (14, 10, True): 0.615, (14, 10, False): 0.601, (13, 12, True): 0.598,
        (13, 12, False): 0.585, (13, 11, True): 0.583, (13, 11, False): 0.569,
        (12, 11, True): 0.574, (12, 11, False): 0.560, (11, 10, True): 0.568,
        (11, 10, False): 0.553, (10, 9, True): 0.561, (10, 9, False): 0.546,
        (9, 8, True): 0.554, (9, 8, False): 0.539, (8, 7, True): 0.546,
        (8, 7, False): 0.531, (7, 6, True): 0.537, (7, 6, False): 0.522,
        (14, 2, True): 0.584, (14, 2, False): 0.570,
    }
    table.update(overrides)
    return table


PREFLOP_TABLE = _build_preflop_table()


def preflop_strength(hand):
    r1 = RANK_VAL[hand[0][0]] + 2
    r2 = RANK_VAL[hand[1][0]] + 2
    hi, lo = max(r1, r2), min(r1, r2)
    suited = hand[0][1] == hand[1][1]
    return PREFLOP_TABLE.get((hi, lo, suited), 0.50)

# ── Equity Calculations ───────────────────────────────────────────────────


def exact_river_equity(hole, board, opp_revealed):
    known = set(hole + board + opp_revealed)
    remaining = [c for c in _DECK_52 if c not in known]
    my_score = eval7.evaluate(hole + board)
    wins, total = 0.0, 0
    if len(opp_revealed) == 1:
        rev = opp_revealed[0]
        for c in remaining:
            s = eval7.evaluate([rev, c] + board)
            total += 1
            if my_score > s:
                wins += 1.0
            elif my_score == s:
                wins += 0.5
    else:
        n = len(remaining)
        for i in range(n):
            for j in range(i + 1, n):
                s = eval7.evaluate([remaining[i], remaining[j]] + board)
                total += 1
                if my_score > s:
                    wins += 1.0
                elif my_score == s:
                    wins += 0.5
    return wins / total if total > 0 else 0.5


def exact_turn_equity_known(hole, board, opp_revealed):
    known = set(hole + board + opp_revealed)
    remaining = [c for c in _DECK_52 if c not in known]
    rev = opp_revealed[0]
    wins, total = 0.0, 0
    for ri, river_card in enumerate(remaining):
        full_board = board + [river_card]
        my_score = eval7.evaluate(hole + full_board)
        for ui in range(len(remaining)):
            if ui == ri:
                continue
            s = eval7.evaluate([rev, remaining[ui]] + full_board)
            total += 1
            if my_score > s:
                wins += 1.0
            elif my_score == s:
                wins += 0.5
    return wins / total if total > 0 else 0.5


def mc_equity(my_hand, board, opp_revealed=None, num_samples=200):
    my_cards = [eval7.Card(c) for c in my_hand]
    board_cards = [eval7.Card(c) for c in board]
    known_opp = [eval7.Card(c) for c in (opp_revealed or [])]
    known_set = set(str(c) for c in my_cards + board_cards + known_opp)
    remaining = [c for c in _DECK_52 if str(c) not in known_set]
    board_fill = 5 - len(board_cards)
    opp_fill = 2 - len(known_opp)
    total_need = board_fill + opp_fill
    if total_need > len(remaining):
        return 0.50
    wins = 0.0
    for _ in range(num_samples):
        drawn = random.sample(remaining, total_need)
        opp_cards = known_opp + drawn[:opp_fill]
        full_board = board_cards + drawn[opp_fill:]
        my_s = eval7.evaluate(my_cards + full_board)
        op_s = eval7.evaluate(opp_cards + full_board)
        if my_s > op_s:
            wins += 1.0
        elif my_s == op_s:
            wins += 0.5
    return wins / num_samples

# ── Board Analysis ─────────────────────────────────────────────────────────


def analyze_board(board):
    if len(board) < 3:
        return False, False, False, False
    suits = [c[1] for c in board]
    ranks = [RANK_VAL[c[0]] for c in board]
    max_suit = max(suits.count(s) for s in 'dhsc')
    is_flush_possible = max_suit >= 3
    is_monotone = max_suit >= 4
    is_paired = len(ranks) != len(set(ranks))
    vals = sorted(set(ranks))
    is_connected = any(vals[i+2] - vals[i] <= 4 for i in range(len(vals)-2))
    return is_monotone, is_flush_possible, is_paired, is_connected


def analyze_revealed_card(rev_str, board):
    r = RANK_VAL[rev_str[0]]
    s = rev_str[1]
    board_ranks = [RANK_VAL[c[0]] for c in board]
    board_suits = [c[1] for c in board]
    threat = 0.0
    if r in board_ranks:
        threat += 0.45
    if board_suits.count(s) >= 2:
        threat += 0.25
    connected = sum(1 for br in board_ranks if abs(r - br) <= 2 and br != r)
    threat += 0.15 if connected >= 2 else (0.08 if connected == 1 else 0.0)
    if r >= 11:
        threat += 0.10
    return (threat < 0.30), min(1.0, threat)

# ── Hand Strength via eval7 (NEW) ─────────────────────────────────────────
# eval7 hand rank categories: high card=0, pair=1, two pair=2, trips=3,
# straight=4, flush=5, full house=6, quads=7, straight flush=8
# The score's top bits encode category. We extract it.


def _hand_category(my_hand, board):
    """Returns hand rank category 0-8 using eval7.
    Only valid when board has >= 3 cards."""
    if len(board) < 3:
        return -1
    hole = [eval7.Card(c) for c in my_hand]
    board_cards = [eval7.Card(c) for c in board]
    # eval7 needs exactly 5-7 cards
    all_cards = hole + board_cards
    score = eval7.evaluate(all_cards)
    # eval7 score: higher is better. The category is in the top bits.
    # Hand type can be extracted by evaluating against known benchmarks,
    # but eval7 provides a hand_type function.
    return eval7.handtype(score)

# ── Opponent Model (V10's simple model — proven to work) ──────────────────


class OpponentModel:
    def __init__(self):
        self.hands_seen = 0
        self.pf_fold = 0
        self.pf_call = 0
        self.pf_raise = 0
        self.pf_shove = 0
        self.auc_bids = []
        self.fold_to_bet = 0
        self.fold_to_bet_opp = 0
        self.postflop_bets = 0
        self.postflop_checks = 0
        self.big_bet_cnt = 0

    @property
    def vpip(self):
        t = self.pf_fold + self.pf_call + self.pf_raise
        return (self.pf_call + self.pf_raise) / t if t >= 15 else 0.50

    @property
    def pfr(self):
        t = self.pf_fold + self.pf_call + self.pf_raise
        return self.pf_raise / t if t >= 15 else 0.25

    @property
    def fold_to_bet_rate(self):
        return self.fold_to_bet / self.fold_to_bet_opp if self.fold_to_bet_opp >= 12 else 0.40

    @property
    def is_shove_bot(self):
        if self.hands_seen <= 15:
            return self.pf_shove >= 3
        return self.pf_raise >= 8 and self.pf_shove / max(1, self.pf_raise) > 0.60

    @property
    def aggression(self):
        t = self.postflop_bets + self.postflop_checks
        return self.postflop_bets / t if t >= 15 else 0.40

    @property
    def opp_avg_bid(self):
        return sum(self.auc_bids) / len(self.auc_bids) if self.auc_bids else 20.0

    @property
    def opp_median_bid(self):
        if len(self.auc_bids) < 3:
            return 20.0
        s = sorted(self.auc_bids)
        return s[int(len(s) * 0.65)]

# ── Player ─────────────────────────────────────────────────────────────────


class Player(BaseBot):

    def __init__(self):
        self.opp = OpponentModel()
        self.round_num = 0
        self._reset_hand_state()

    def _reset_hand_state(self):
        self.my_bid = None
        self.pre_auction_chips = None
        self.auction_processed = False
        self.auction_won = False
        self.auction_lost = False
        self.opp_card_brick = True
        self.opp_card_threat = 0.0
        self.opp_revealed_str = None
        self.is_bb = False
        self.i_raised_preflop = False
        self.raises_this_street = 0
        self.i_bet_this_street = False
        self.last_street = None
        self.opp_preflop_action = None
        self.opp_bets_this_hand = 0
        self.opp_revealed = []
        # NEW: multi-street tracking
        self.streets_we_bet = 0
        self.opp_streets_bet = 0
        self._last_opp_bet_street = None

    # ── Hand Classification ────────────────────────────────────────────────

    def _has_pair_or_better(self, my_hand, board):
        my_ranks = [c[0] for c in my_hand]
        board_ranks = [c[0] for c in board]
        if my_ranks[0] == my_ranks[1]:
            return True
        return any(r in board_ranks for r in my_ranks)

    def _has_top_pair_or_better(self, my_hand, board):
        if not board:
            return False
        my_ranks = [c[0] for c in my_hand]
        board_ranks = [c[0] for c in board]
        board_vals = sorted([RANK_VAL[r] for r in board_ranks], reverse=True)
        top_board = board_vals[0]
        if my_ranks[0] == my_ranks[1] and RANK_VAL[my_ranks[0]] >= top_board:
            return True
        if RANK_ORDER[top_board] in my_ranks:
            return True
        matches = sum(1 for r in my_ranks if r in board_ranks)
        if matches >= 2:
            return True
        if my_ranks[0] == my_ranks[1] and my_ranks[0] in board_ranks:
            return True
        return False

    def _has_two_pair_or_better(self, my_hand, board):
        """NEW: Use eval7 to properly detect two pair, trips, straights,
        flushes, full houses, quads. Falls back to manual check pre-flop."""
        if not board or len(board) < 3:
            return False
        ht = _hand_category(my_hand, board)
        if ht in ('Two Pair', 'Trips', 'Straight', 'Flush',
                  'Full House', 'Quads', 'Straight Flush'):
            return True
        return False

    def _has_strong_made_hand(self, my_hand, board):
        """Trips+ (excludes two pair). Used for premium commitment decisions."""
        if not board or len(board) < 3:
            return False
        ht = _hand_category(my_hand, board)
        if ht in ('Trips', 'Straight', 'Flush',
                  'Full House', 'Quads', 'Straight Flush'):
            return True
        return False

    def _has_draw(self, my_hand, board):
        all_suits = [c[1] for c in my_hand] + [c[1] for c in board]
        all_ranks = sorted([RANK_VAL[c[0]]
                           for c in my_hand] + [RANK_VAL[c[0]] for c in board])
        for s in 'dhsc':
            if all_suits.count(s) >= 4:
                return True
        unique = sorted(set(all_ranks))
        for i in range(len(unique) - 3):
            if unique[i + 3] - unique[i] <= 4:
                return True
        return False

    # ── Equity Engine (same as V10) ────────────────────────────────────────

    def _get_equity(self, state, time_left):
        my_hand = state.my_hand
        board = state.board
        opp_rev = state.opp_revealed_cards if state.opp_revealed_cards else []
        hole = [eval7.Card(c) for c in my_hand]
        board_cards = [eval7.Card(c) for c in board]
        opp_cards = [eval7.Card(c) for c in opp_rev]

        if state.street == 'river' and len(board_cards) == 5:
            if len(opp_cards) >= 1 or time_left > 5.0:
                return exact_river_equity(hole, board_cards, opp_cards)

        if state.street == 'turn' and len(board_cards) == 4 and len(opp_cards) >= 1:
            if time_left > 3.0:
                return exact_turn_equity_known(hole, board_cards, opp_cards)

        if time_left < 4.0:
            samples = 50
        elif state.pot > 500 or state.cost_to_call > 300:
            samples = 250
        elif state.pot > 150:
            samples = 150
        else:
            samples = 100
        return mc_equity(my_hand, board, opp_rev, samples)

    def _safe_raise(self, state, target):
        if not state.can_act(ActionRaise):
            return ActionCall() if state.can_act(ActionCall) else (
                ActionCheck() if state.can_act(ActionCheck) else ActionFold())
        lo, hi = state.raise_bounds
        return ActionRaise(max(lo, min(hi, int(target))))

    def _panic_action(self, state):
        if state.street == 'auction':
            return ActionBid(0)
        if state.can_act(ActionCheck):
            return ActionCheck()
        return ActionFold() if state.can_act(ActionFold) else ActionCheck()

    # ── Preflop (same as V10) ──────────────────────────────────────────────

    def _preflop_action(self, game_info, state):
        strength = preflop_strength(state.my_hand)
        cost = state.cost_to_call
        effective = min(state.my_chips, state.opp_chips)
        is_allin = cost >= effective * 0.35

        if not state.is_bb:
            if cost == SMALL_BLIND:
                adj = strength
                if self.opp.hands_seen > 30:
                    if self.opp.fold_to_bet_rate > 0.50:
                        adj += 0.04
                    elif self.opp.fold_to_bet_rate < 0.25:
                        adj -= 0.02
                if adj >= 0.40:
                    self.i_raised_preflop = True
                    return self._safe_raise(state, 50)
                return ActionFold()
            else:
                self.opp_preflop_action = 'raise'
                self.opp.pf_raise += 1
                if is_allin:
                    return self._handle_allin_call(state, strength)
                bet_frac = cost / max(1, effective)
                size_pen = bet_frac * 0.35
                if strength >= 0.68 + size_pen and state.can_act(ActionRaise):
                    self.i_raised_preflop = True
                    return self._safe_raise(state, min(int(state.opp_wager * 2.8), effective))
                elif strength >= 0.46 + size_pen:
                    return ActionCall()
                return ActionFold()
        else:
            if cost == 0:
                self.opp_preflop_action = 'call'
                self.opp.pf_call += 1
                adj = strength
                if self.opp.hands_seen > 40 and self.opp.vpip > 0.60:
                    adj += 0.03
                if adj >= 0.50:
                    self.i_raised_preflop = True
                    return self._safe_raise(state, 60)
                return ActionCheck()
            else:
                self.opp_preflop_action = 'raise'
                self.opp.pf_raise += 1
                if is_allin:
                    return self._handle_allin_call(state, strength)
                bet_frac = cost / max(1, effective)
                size_pen = bet_frac * 0.35
                if strength >= 0.68 + size_pen and state.can_act(ActionRaise):
                    self.i_raised_preflop = True
                    return self._safe_raise(state, min(int(state.opp_wager * 2.8), effective))
                elif strength >= 0.46 + size_pen:
                    return ActionCall()
                return ActionFold()

    def _handle_allin_call(self, state, strength):
        if self.opp.is_shove_bot:
            return ActionCall() if strength >= 0.52 else ActionFold()
        return ActionCall() if strength >= 0.60 else ActionFold()

    # ── Auction (same as V10) ──────────────────────────────────────────────

    def _auction_bid(self, game_info, state):
        self.pre_auction_chips = state.my_chips
        if state.my_chips <= 0 or game_info.time_bank < 3.0:
            self.my_bid = 0
            return ActionBid(0)

        samples = 60 if game_info.time_bank > 8 else 30
        equity = mc_equity(state.my_hand, state.board, num_samples=samples)
        info_value = 4.0 * equity * (1.0 - equity)
        pot = state.pot

        if len(self.opp.auc_bids) >= 3:
            opp_med = self.opp.opp_median_bid
            opp_avg = self.opp.opp_avg_bid
            if info_value > 0.6:
                bid = int(opp_med * 1.15) + random.randint(3, 15)
            elif info_value > 0.35:
                bid = int(opp_avg * 1.05) + random.randint(1, 10)
            else:
                bid = max(1, int(opp_avg * 0.5))
        else:
            bid = int(info_value * pot * 0.40) + 5

        max_bid = min(state.my_chips, int(state.my_chips * 0.09))
        bid = max(1, min(bid, max_bid))
        self.my_bid = bid
        return ActionBid(bid)

    # ── Auction Result Processing ──────────────────────────────────────────

    def _process_auction_result(self, state):
        if self.my_bid is None or self.pre_auction_chips is None:
            return
        chips_paid = self.pre_auction_chips - state.my_chips
        has_revealed = len(state.opp_revealed_cards) > 0
        if has_revealed:
            self.opp.auc_bids.append(max(0, chips_paid))
            self.auction_won = True
            self.opp_revealed = list(state.opp_revealed_cards)
            self.opp_revealed_str = state.opp_revealed_cards[0] if state.opp_revealed_cards else None
            if self.opp_revealed_str and state.board:
                self.opp_card_brick, self.opp_card_threat = analyze_revealed_card(
                    self.opp_revealed_str, state.board)
        else:
            self.auction_lost = True
            if self.my_bid and self.my_bid > 0:
                self.opp.auc_bids.append(self.my_bid + random.randint(1, 8))

    def _reeval_revealed_card(self, state):
        if self.opp_revealed_str and state.board:
            self.opp_card_brick, self.opp_card_threat = analyze_revealed_card(
                self.opp_revealed_str, state.board)

    def _track_street(self, state):
        cur = state.street
        if cur != self.last_street:
            self.last_street = cur
            self.raises_this_street = 0
            self.i_bet_this_street = False
            if self.auction_won:
                self._reeval_revealed_card(state)

    # ── Postflop Engine ────────────────────────────────────────────────────

    def _postflop_action(self, game_info, state):
        if not self.auction_processed and state.street == 'flop':
            self.auction_processed = True
            self._process_auction_result(state)

        self._track_street(state)

        pot = state.pot
        cost = state.cost_to_call
        my_chips = state.my_chips
        opp_chips = state.opp_chips
        effective = min(my_chips, opp_chips)
        time_left = game_info.time_bank
        is_river = state.street == 'river'
        is_turn = state.street == 'turn'
        is_flop = state.street == 'flop'

        if time_left < 1.5:
            return self._panic_action(state)

        has_pair = self._has_pair_or_better(state.my_hand, state.board)
        has_top_pair = self._has_top_pair_or_better(state.my_hand, state.board)
        has_two_pair = self._has_two_pair_or_better(state.my_hand, state.board)
        has_strong = self._has_strong_made_hand(state.my_hand, state.board)
        has_draw = self._has_draw(state.my_hand, state.board)

        is_mono, is_flush_possible, is_paired, is_connected = analyze_board(
            state.board)
        scary_board = is_flush_possible or is_connected

        # ═══ HARD FILTERS (NEW — from data analysis) ═══

        if cost > 0:
            pot_before = max(1, pot - cost)
            bet_ratio = cost / pot_before

            # FILTER: River ≥70% pot bet + less than two pair → FOLD
            # Data: one-pair river calls net -42k chips over 1000 hands
            if is_river and bet_ratio >= 0.70 and not has_two_pair:
                return ActionFold()

            # FILTER: We bet, opp raised, we don't have two pair → FOLD
            # Exception: top pair calling tiny raises, draws calling cheap
            if self.raises_this_street > 0 and not has_two_pair:
                if has_top_pair and cost <= pot * 0.20:
                    pass
                elif has_draw and not is_river and cost <= pot * 0.25:
                    pass
                else:
                    return ActionFold()

            # FILTER: Opp bet 2+ streets on river + less than two pair + big bet
            if is_river and self.opp_streets_bet >= 2 and not has_two_pair:
                if cost > 120:
                    return ActionFold()

        # V10's original hard filters (kept)
        if cost > 0 and not has_pair and not has_draw and cost > 40:
            return ActionFold()

        if cost > effective * 0.50 and not has_top_pair:
            if not (has_draw and not is_river):
                return ActionFold()

        # ═══ TINY POT FAST PATH (same as V10) ═══
        if cost == 0 and pot <= 30:
            s = preflop_strength(state.my_hand)
            if s >= 0.52 and state.can_act(ActionRaise):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                self.streets_we_bet += 1
                return self._safe_raise(state, state.my_wager + max(int(pot * 0.60), BIG_BLIND))
            return ActionCheck()

        # ═══ EQUITY CALCULATION ═══
        equity = self._get_equity(state, time_left)

        # ═══ LIGHT RANGE DISCOUNT (NEW — gentler than V11) ═══
        if cost > 0:
            # V10's base discount
            if is_river:
                bet_discount = 0.10 + 0.03 * min(self.opp_bets_this_hand, 3)
            else:
                bet_discount = 0.05 + 0.02 * min(self.opp_bets_this_hand, 3)

            # NEW: small extra discount for multi-street aggression
            if self.opp_streets_bet >= 2:
                bet_discount += 0.04
            if self.opp_streets_bet >= 3:
                bet_discount += 0.05

            if self.auction_lost:
                bet_discount += 0.05

            # Aggressive opps get discount reduced (V10 logic)
            if self.opp.aggression > 0.55 and self.opp.hands_seen > 30:
                bet_discount *= 0.65

            if scary_board and not has_two_pair:
                bet_discount += 0.04
            if is_paired and not has_two_pair:
                bet_discount += 0.03

            if self.auction_won and self.opp_card_brick:
                bet_discount -= 0.04
            elif self.auction_won and self.opp_card_threat > 0.5:
                bet_discount += 0.03

            adj_equity = max(0.05, equity - bet_discount)
        else:
            adj_equity = equity

        # ═══ FACING A BET ═══
        if cost > 0:
            self.opp_bets_this_hand += 1
            pot_odds = cost / (pot + cost)
            bet_frac = cost / max(1, effective)

            # Facing a raise after our bet (same as V10)
            if self.raises_this_street > 0:
                if adj_equity >= 0.88:
                    self.raises_this_street += 1
                    return self._safe_raise(state, int(state.opp_wager + pot * 0.75))
                elif adj_equity >= pot_odds + 0.12:
                    return ActionCall()
                return ActionFold()

            # ─── RIVER FACING BET (NEW: scaled thresholds) ───
            if is_river:
                pot_before = max(1, pot - cost)
                bet_ratio = cost / pot_before

                # Scale call threshold with bet size
                if bet_ratio >= 1.5:
                    call_t = max(0.65, pot_odds + 0.10)
                elif bet_ratio >= 0.70:
                    call_t = max(0.55, pot_odds + 0.07)
                elif bet_ratio >= 0.40:
                    call_t = max(0.50, pot_odds + 0.06)
                else:
                    call_t = max(0.48, pot_odds + 0.05)

                # Value raise with monsters
                if adj_equity >= 0.75 and has_two_pair and state.can_act(ActionRaise):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    return self._safe_raise(state, int(state.opp_wager + pot * 0.60))

                if adj_equity >= call_t:
                    return ActionCall()
                return ActionFold()

            # ─── FLOP/TURN FACING BET ───
            if bet_frac > 0.40:
                if adj_equity >= 0.60:
                    return ActionCall()
                elif adj_equity >= 0.50 and has_draw:
                    return ActionCall()
                return ActionFold()

            size_adj = min(bet_frac * 0.12, 0.10)

            if adj_equity >= 0.73 + size_adj and state.can_act(ActionRaise):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                self.streets_we_bet += 1
                bet_mult = 0.55 + random.uniform(-0.05, 0.10)
                return self._safe_raise(state, int(state.opp_wager + pot * bet_mult))

            if adj_equity >= pot_odds + 0.06 + size_adj:
                return ActionCall()

            if adj_equity >= pot_odds and cost <= 60 and cost <= pot * 0.25:
                return ActionCall()

            return ActionFold()

        # ═══ CHECKED TO US ═══
        else:
            penalty = 0.04 if self.auction_lost else 0.0

            sneak_boost = 0.0
            if self.auction_won and self.opp_card_brick:
                sneak_boost = 0.06
            elif self.auction_won and self.opp_card_threat > 0.5:
                sneak_boost = -0.04

            # NEW: soft barrel control — one pair can bet at most 1 street
            can_barrel = True
            if has_pair and not has_two_pair and self.streets_we_bet >= 1:
                can_barrel = False

            # Strong betting — two pair+ always free to barrel
            if equity >= 0.58 + penalty - sneak_boost:
                if has_two_pair or can_barrel:
                    if state.can_act(ActionRaise):
                        self.raises_this_street += 1
                        self.i_bet_this_street = True
                        self.streets_we_bet += 1
                        bet_mult = 0.50 + random.uniform(0.0, 0.15)
                        return self._safe_raise(state, state.my_wager + max(int(pot * bet_mult), BIG_BLIND))
                return ActionCheck()

            if equity >= 0.46 + penalty - sneak_boost:
                should_bet = (
                    self.i_raised_preflop or
                    state.street in ('turn', 'river') or
                    (self.opp.fold_to_bet_rate > 0.42 and self.opp.hands_seen > 40)
                )
                if should_bet and can_barrel and state.can_act(ActionRaise):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    self.streets_we_bet += 1
                    bet_mult = 0.33 + random.uniform(0.0, 0.12)
                    return self._safe_raise(state, state.my_wager + max(int(pot * bet_mult), BIG_BLIND))
                return ActionCheck()

            # Semi-bluff draws on flop
            if is_flop and has_draw and not has_pair and not self.auction_lost:
                if self.i_raised_preflop or (self.opp.fold_to_bet_rate > 0.45 and self.opp.hands_seen > 30):
                    if random.random() < 0.25 and state.can_act(ActionRaise):
                        self.raises_this_street += 1
                        self.i_bet_this_street = True
                        self.streets_we_bet += 1
                        return self._safe_raise(state, state.my_wager + max(int(pot * 0.35), BIG_BLIND))

            # River bluff (same as V10)
            if (is_river and equity < 0.18 and not self.auction_lost
                    and self.raises_this_street == 0
                    and self.opp.fold_to_bet_rate > 0.48
                    and self.opp.hands_seen > 50
                    and random.random() < 0.10
                    and state.can_act(ActionRaise)):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                self.streets_we_bet += 1
                return self._safe_raise(state, state.my_wager + max(int(pot * 0.50), BIG_BLIND))

            return ActionCheck()

    # ── Engine Interface ───────────────────────────────────────────────────

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.round_num += 1
        self._reset_hand_state()
        self.is_bb = current_state.is_bb

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.opp.hands_seen += 1
        terminal = current_state.street
        if terminal == 'pre-flop':
            if current_state.payoff > 0:
                self.opp.pf_fold += 1
        else:
            if self.opp_preflop_action == 'raise':
                if current_state.opp_wager >= STARTING_STACK * 0.40:
                    self.opp.pf_shove += 1
            elif self.opp_preflop_action == 'call':
                pass
        if terminal != 'pre-flop':
            if current_state.opp_wager > 0:
                self.opp.postflop_bets += 1
            else:
                self.opp.postflop_checks += 1
        if self.i_bet_this_street:
            self.opp.fold_to_bet_opp += 1
            if current_state.payoff > 0 and terminal != 'pre-flop':
                self.opp.fold_to_bet += 1

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        try:
            if game_info.time_bank < 1.0:
                return self._panic_action(current_state)
            street = current_state.street
            if street == 'auction':
                return self._auction_bid(game_info, current_state)
            elif street == 'pre-flop':
                return self._preflop_action(game_info, current_state)
            else:
                # Track opponent multi-street betting (NEW)
                if current_state.cost_to_call > 0:
                    if street != self._last_opp_bet_street:
                        self.opp_streets_bet += 1
                        self._last_opp_bet_street = street
                    if current_state.cost_to_call > (current_state.pot - current_state.cost_to_call) * 0.3:
                        self.opp.big_bet_cnt += 1
                return self._postflop_action(game_info, current_state)
        except Exception:
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold() if current_state.can_act(ActionFold) else ActionCheck()


if __name__ == '__main__':
    run_bot(Player(), parse_args())
