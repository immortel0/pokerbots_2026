from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState, STARTING_STACK, BIG_BLIND, SMALL_BLIND
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot
import eval7
import random
RANK_ORDER = '23456789TJQKA'
RANK_VAL = {r: i for i, r in enumerate(RANK_ORDER)}
_DECK_52 = [eval7.Card(r + s) for r in RANK_ORDER for s in 'dhsc']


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


def mc_equity(my_hand, board, opp_revealed=None, num_samples=150):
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


def board_has_straight(board):
    if len(board) < 3:
        return False
    ranks = sorted(set(RANK_VAL[c[0]] for c in board))
    for i in range(len(ranks)):
        window = [r for r in ranks if ranks[i] <= r <= ranks[i] + 4]
        if len(window) >= 3:
            return True
    if 12 in ranks:
        low = [r for r in ranks if r <= 3]
        if len(low) >= 2:
            return True
    return False


def board_has_flush(board):
    if len(board) < 4:
        return False
    suits = [c[1] for c in board]
    return max(suits.count(s) for s in 'dhsc') >= 4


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


class OpponentProfiler:
    UNKNOWN = 0
    MANIAC = 1
    STATION = 2
    NIT = 3
    TAG = 4

    def __init__(self):
        self.profile = self.UNKNOWN
        self.hands_seen = 0
        self.next_eval = 25
        self.act_raise = 0
        self.act_call = 0
        self.act_fold = 0
        self.act_total = 0
        self.big_bet_cnt = 0
        self.pf_shove = 0
        self.pf_raise = 0
        self.auc_bids = []
        self.fold_to_bet = 0
        self.fold_to_bet_opp = 0
        self.postflop_bets = 0
        self.postflop_checks = 0
        self.triple_barrel_cnt = 0

    def observe_action(self, a):
        self.act_total += 1
        if a == 'raise':
            self.act_raise += 1
        elif a == 'call':
            self.act_call += 1
        elif a == 'fold':
            self.act_fold += 1

    def observe_big_bet(self): self.big_bet_cnt += 1

    def observe_auction_bid(self, bid):
        if bid > 0:
            self.auc_bids.append(bid)

    def observe_triple_barrel(self): self.triple_barrel_cnt += 1

    def observe_hand(self):
        self.hands_seen += 1
        if self.hands_seen >= self.next_eval and self.act_total >= 10:
            self._fit_profile()
            self.next_eval = self.hands_seen + 100

    def _fit_profile(self):
        if self.act_total == 0:
            return
        fold_r = self.act_fold / self.act_total
        raise_r = self.act_raise / self.act_total
        call_r = self.act_call / self.act_total
        bbrate = self.big_bet_cnt / max(1, self.hands_seen)
        if raise_r > 0.22 or bbrate > 0.30:
            self.profile = self.MANIAC
        elif fold_r < 0.22 and call_r > 0.40:
            self.profile = self.STATION
        elif fold_r > 0.50:
            self.profile = self.NIT
        elif fold_r >= 0.30 and raise_r >= 0.18:
            self.profile = self.TAG
        else:
            self.profile = self.UNKNOWN
    @property

    def is_shove_bot(self):
        if self.hands_seen <= 15:
            return self.pf_shove >= 3
        return self.pf_raise >= 8 and self.pf_shove / max(1, self.pf_raise) > 0.60
    @property

    def fold_to_bet_rate(self):
        return self.fold_to_bet / self.fold_to_bet_opp if self.fold_to_bet_opp >= 10 else 0.40
    @property

    def aggression(self):
        t = self.postflop_bets + self.postflop_checks
        return self.postflop_bets / t if t >= 12 else 0.40
    @property

    def is_heavy_bidder(self):
        return len(self.auc_bids) >= 3 and self.opp_avg_bid > 150
    @property

    def opp_avg_bid(self):
        return sum(self.auc_bids) / len(self.auc_bids) if self.auc_bids else 50.0
    @property

    def opp_median_bid(self):
        if len(self.auc_bids) < 3:
            return 50.0
        s = sorted(self.auc_bids)
        return s[int(len(s) * 0.65)]
    @property

    def opp_p75_bid(self):
        if len(self.auc_bids) < 5:
            return 80.0
        s = sorted(self.auc_bids)
        return s[int(len(s) * 0.75)]

    def threshold_mods(self):
        if self.profile == self.MANIAC:
            return (0.04, 0.05)
        elif self.profile == self.STATION:
            return (-0.04, -0.03)
        elif self.profile == self.NIT:
            return (-0.05, -0.04)
        elif self.profile == self.TAG:
            return (0.02, 0.02)
        return (0.0, 0.0)


class Player(BaseBot):

    def __init__(self):
        self.opp = OpponentProfiler()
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
        self.pf_total_raises = 0
        self.raises_this_street = 0
        self.i_bet_this_street = False
        self.last_street = None
        self.opp_preflop_action = None
        self.opp_bets_this_hand = 0
        self.opp_raises_this_hand = 0
        self.opp_revealed = []
        self.streets_we_bet = 0
        self.chips_invested_postflop = 0
        self.opp_streets_bet = 0
        self._last_opp_bet_street = None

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
        if not board:
            return False
        my_ranks = [c[0] for c in my_hand]
        board_ranks = [c[0] for c in board]
        matches = sum(1 for r in my_ranks if r in board_ranks)
        if matches >= 2:
            return True
        if my_ranks[0] == my_ranks[1] and my_ranks[0] in board_ranks:
            return True
        return False

    def _is_strong_two_pair(self, my_hand, board):
        if not board:
            return False
        my_vals = sorted([RANK_VAL[c[0]] for c in my_hand], reverse=True)
        board_vals = sorted([RANK_VAL[c[0]] for c in board], reverse=True)
        if len(board_vals) < 2:
            return False
        top2 = board_vals[:2]
        paired = [v for v in my_vals if v in board_vals]
        if len(paired) < 2:
            return False
        return max(paired) >= board_vals[0]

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

    def _investment_ceiling(self, has_two_pair, has_top_pair, has_pair, is_strong_2p):
        if has_two_pair:
            if is_strong_2p:
                return 4500
            return 2500
        if has_top_pair:
            return 800
        if has_pair:
            return 350
        return 180

    def _range_discount(self, is_river, is_turn):
        discount = 0.0
        if self.opp_streets_bet >= 1:
            discount += 0.05
        if self.opp_streets_bet >= 2:
            discount += 0.07
        if self.opp_streets_bet >= 3:
            discount += 0.10
        discount += 0.04 * min(self.opp_raises_this_hand, 3)
        if is_river and self.opp_bets_this_hand > 0:
            discount += 0.04
        if self.auction_lost:
            discount += 0.06
        elif self.auction_won and self.opp_card_brick:
            discount -= 0.04
        elif self.auction_won and self.opp_card_threat > 0.5:
            discount += 0.03
        if self.opp.profile == OpponentProfiler.MANIAC:
            discount *= 0.45
        elif self.opp.aggression > 0.55 and self.opp.hands_seen > 25:
            discount *= 0.60
        return min(discount, 0.35)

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
            samples = 40
        elif state.pot > 500 or state.cost_to_call > 300:
            samples = 200
        elif state.pot > 150:
            samples = 120
        else:
            samples = 70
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
                if adj >= 0.38:
                    self.i_raised_preflop = True
                    self.pf_total_raises += 1
                    return self._safe_raise(state, 50)
                return ActionFold()
            else:
                self.opp_preflop_action = 'raise'
                self.opp.observe_action('raise')
                self.pf_total_raises += 1
                if is_allin:
                    return self._handle_allin_call(state, strength)
                if self.pf_total_raises >= 4:
                    if strength >= 0.82 and state.can_act(ActionRaise):
                        self.pf_total_raises += 1
                        return self._safe_raise(state, min(int(state.opp_wager * 2.5), effective))
                    elif strength >= 0.62:
                        return ActionCall()
                    return ActionFold()
                if self.pf_total_raises >= 3:
                    if strength >= 0.75 and state.can_act(ActionRaise):
                        self.pf_total_raises += 1
                        return self._safe_raise(state, min(int(state.opp_wager * 2.8), effective))
                    elif strength >= 0.55:
                        return ActionCall()
                    return ActionFold()
                bet_frac = cost / max(1, effective)
                size_pen = bet_frac * 0.35
                if strength >= 0.68 + size_pen and state.can_act(ActionRaise):
                    self.i_raised_preflop = True
                    self.pf_total_raises += 1
                    return self._safe_raise(state, min(int(state.opp_wager * 2.8), effective))
                elif strength >= 0.46 + size_pen:
                    return ActionCall()
                return ActionFold()
        else:
            if cost == 0:
                self.opp_preflop_action = 'call'
                self.opp.observe_action('call')
                if strength >= 0.50:
                    self.i_raised_preflop = True
                    self.pf_total_raises += 1
                    return self._safe_raise(state, 60)
                return ActionCheck()
            else:
                self.opp_preflop_action = 'raise'
                self.opp.observe_action('raise')
                self.pf_total_raises += 1
                if is_allin:
                    return self._handle_allin_call(state, strength)
                if self.pf_total_raises >= 4:
                    if strength >= 0.82 and state.can_act(ActionRaise):
                        self.pf_total_raises += 1
                        return self._safe_raise(state, min(int(state.opp_wager * 2.5), effective))
                    elif strength >= 0.62:
                        return ActionCall()
                    return ActionFold()
                if self.pf_total_raises >= 3:
                    if strength >= 0.75 and state.can_act(ActionRaise):
                        self.pf_total_raises += 1
                        return self._safe_raise(state, min(int(state.opp_wager * 2.8), effective))
                    elif strength >= 0.55:
                        return ActionCall()
                    return ActionFold()
                bet_frac = cost / max(1, effective)
                size_pen = bet_frac * 0.35
                if strength >= 0.68 + size_pen and state.can_act(ActionRaise):
                    self.i_raised_preflop = True
                    self.pf_total_raises += 1
                    return self._safe_raise(state, min(int(state.opp_wager * 2.8), effective))
                elif strength >= 0.44 + size_pen:
                    return ActionCall()
                return ActionFold()

    def _handle_allin_call(self, state, strength):
        if self.opp.is_shove_bot:
            return ActionCall() if strength >= 0.54 else ActionFold()
        return ActionCall() if strength >= 0.62 else ActionFold()

    def _auction_bid(self, game_info, state):
        self.pre_auction_chips = state.my_chips
        if state.my_chips <= 0 or game_info.time_bank < 3.0:
            self.my_bid = 0
            return ActionBid(0)
        samples = 50 if game_info.time_bank > 8 else 25
        equity = mc_equity(state.my_hand, state.board, num_samples=samples)
        info_value = 4.0 * equity * (1.0 - equity)
        pot = state.pot
        if len(self.opp.auc_bids) >= 3:
            opp_med = self.opp.opp_median_bid
            opp_avg = self.opp.opp_avg_bid
            opp_p75 = self.opp.opp_p75_bid
            if self.opp.is_heavy_bidder:
                if info_value > 0.5:
                    bid = int(opp_p75 * 1.25) + random.randint(5, 20)
                elif info_value > 0.25:
                    bid = int(opp_p75 * 1.10) + random.randint(3, 15)
                else:
                    bid = int(opp_med * 0.80) + random.randint(1, 10)
            else:
                if info_value > 0.5:
                    bid = int(opp_med * 1.30) + random.randint(5, 20)
                elif info_value > 0.25:
                    bid = int(opp_avg * 1.15) + random.randint(3, 12)
                else:
                    bid = int(opp_avg * 0.70) + random.randint(1, 8)
        else:
            bid = int(info_value * pot * 0.55) + 15 + random.randint(0, 15)
        max_bid = min(state.my_chips, int(state.my_chips * 0.20))
        bid = max(1, min(bid, max_bid))
        self.my_bid = bid
        return ActionBid(bid)

    def _process_auction_result(self, state):
        if self.my_bid is None or self.pre_auction_chips is None:
            return
        chips_paid = self.pre_auction_chips - state.my_chips
        has_revealed = len(state.opp_revealed_cards) > 0
        if has_revealed:
            self.opp.observe_auction_bid(max(0, chips_paid))
            self.auction_won = True
            self.opp_revealed = list(state.opp_revealed_cards)
            self.opp_revealed_str = state.opp_revealed_cards[0] if state.opp_revealed_cards else None
            if self.opp_revealed_str and state.board:
                self.opp_card_brick, self.opp_card_threat = analyze_revealed_card(
                    self.opp_revealed_str, state.board)
        else:
            self.auction_lost = True
            if self.my_bid and self.my_bid > 0:
                self.opp.observe_auction_bid(
                    self.my_bid + random.randint(1, 15))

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
        is_strong_2p = self._is_strong_two_pair(
            state.my_hand, state.board) if has_two_pair else False
        has_draw = self._has_draw(state.my_hand, state.board)
        is_mono, is_flush_possible, is_paired, is_connected = analyze_board(
            state.board)
        scary_board = is_flush_possible or is_connected
        very_scary = is_mono or (is_paired and is_flush_possible)
        has_str = board_has_straight(state.board)
        has_fl = board_has_flush(state.board)
        danger_board = has_str or has_fl
        ceiling = self._investment_ceiling(
            has_two_pair, has_top_pair, has_pair, is_strong_2p)
        over_ceiling = self.chips_invested_postflop >= ceiling
        if cost > 0:
            pot_before = max(1, pot - cost)
            bet_ratio = cost / pot_before
            if is_river and bet_ratio >= 0.70 and not has_two_pair:
                return ActionFold()
            if self.raises_this_street > 0 and not has_two_pair:
                if has_top_pair and cost <= pot * 0.20:
                    pass
                elif has_draw and not is_river and cost <= pot * 0.25:
                    pass
                else:
                    return ActionFold()
            if is_river and self.opp_streets_bet >= 2 and not has_two_pair:
                if cost > 100:
                    return ActionFold()
            if over_ceiling and not has_two_pair:
                if cost > 50:
                    return ActionFold()
            if cost > effective * 0.50 and not has_top_pair:
                if not (has_draw and not is_river):
                    return ActionFold()
            if not has_pair and not has_draw and cost > 40:
                return ActionFold()
            if is_river and very_scary and has_pair and not has_two_pair and cost > 200:
                return ActionFold()
            if danger_board and has_two_pair and not is_strong_2p and bet_ratio >= 0.50:
                if self.raises_this_street > 0:
                    return ActionFold()
            if self.auction_lost and not has_two_pair:
                if has_pair and not has_top_pair and cost > 80:
                    return ActionFold()
                if has_top_pair and cost > pot * 0.50 and self.opp_streets_bet >= 1:
                    return ActionFold()
        if cost == 0 and pot <= 30:
            s = preflop_strength(state.my_hand)
            if s >= 0.52 and state.can_act(ActionRaise):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                self.streets_we_bet += 1
                return self._safe_raise(state, state.my_wager + max(int(pot * 0.60), BIG_BLIND))
            return ActionCheck()
        equity = self._get_equity(state, time_left)
        discount = self._range_discount(is_river, is_turn)
        adj_equity = max(0.05, equity - discount)
        rd, cd = self.opp.threshold_mods()
        if cost > 0:
            self.opp_bets_this_hand += 1
            if self.i_bet_this_street:
                self.opp_raises_this_hand += 1
            pot_odds = cost / (pot + cost)
            bet_frac = cost / max(1, effective)
            pot_before = max(1, pot - cost)
            bet_ratio = cost / pot_before
            if is_river:
                if bet_ratio >= 2.0:
                    call_t = max(0.70, pot_odds + 0.12)
                elif bet_ratio >= 1.0:
                    call_t = max(0.60, pot_odds + 0.08)
                elif bet_ratio >= 0.70:
                    call_t = max(0.54, pot_odds + 0.06)
                else:
                    call_t = max(0.50, pot_odds + 0.05)
                call_t += cd
                if self.auction_lost:
                    call_t += 0.04
                if adj_equity >= 0.82 and has_two_pair and is_strong_2p and not danger_board:
                    if state.can_act(ActionRaise):
                        self.raises_this_street += 1
                        self.i_bet_this_street = True
                        self.chips_invested_postflop += int(pot * 0.55)
                        return self._safe_raise(state, int(state.opp_wager + pot * 0.55))
                if has_two_pair and danger_board and not is_strong_2p:
                    if adj_equity >= call_t:
                        self.chips_invested_postflop += cost
                        return ActionCall()
                    return ActionFold()
                if adj_equity >= call_t:
                    self.chips_invested_postflop += cost
                    return ActionCall()
                return ActionFold()
            if bet_ratio <= 0.80:
                mdf_call_t = pot_odds + 0.06
            elif bet_ratio <= 1.5:
                mdf_call_t = pot_odds + 0.10
            else:
                mdf_call_t = pot_odds + 0.16
            mdf_call_t += cd
            if self.auction_lost:
                mdf_call_t += 0.06
            if bet_frac > 0.40:
                if adj_equity >= 0.58:
                    self.chips_invested_postflop += cost
                    return ActionCall()
                elif adj_equity >= 0.48 and has_draw:
                    self.chips_invested_postflop += cost
                    return ActionCall()
                return ActionFold()
            raise_t = 0.75 + min(bet_frac * 0.12, 0.10) + rd
            if adj_equity >= raise_t and has_two_pair and state.can_act(ActionRaise):
                if is_strong_2p or not danger_board:
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    self.streets_we_bet += 1
                    raise_cost = int(pot * 0.55)
                    self.chips_invested_postflop += raise_cost
                    return self._safe_raise(state, int(state.opp_wager + pot * 0.55))
            if adj_equity >= mdf_call_t:
                self.chips_invested_postflop += cost
                return ActionCall()
            if adj_equity >= pot_odds and cost <= 60 and cost <= pot * 0.25:
                self.chips_invested_postflop += cost
                return ActionCall()
            return ActionFold()
        else:
            penalty = 0.0
            if self.auction_lost:
                penalty = 0.08
            sneak_boost = 0.0
            if self.auction_won and self.opp_card_brick:
                sneak_boost = 0.10
            elif self.auction_won and self.opp_card_threat > 0.5:
                sneak_boost = -0.06
            if is_river:
                if has_two_pair and equity >= 0.60 + penalty - sneak_boost:
                    if state.can_act(ActionRaise):
                        self.raises_this_street += 1
                        self.i_bet_this_street = True
                        self.streets_we_bet += 1
                        if self.auction_won and self.opp_card_brick:
                            bet_mult = 0.55 + \
                                random.uniform(0.0, 0.15)
                        else:
                            bet_mult = 0.45 + random.uniform(0.0, 0.15)
                        bet_size = max(int(pot * bet_mult), BIG_BLIND)
                        self.chips_invested_postflop += bet_size
                        return self._safe_raise(state, state.my_wager + bet_size)
                if equity >= 0.78 and has_top_pair and not self.auction_lost:
                    if state.can_act(ActionRaise):
                        self.raises_this_street += 1
                        self.i_bet_this_street = True
                        self.streets_we_bet += 1
                        bet_size = max(int(pot * 0.25), BIG_BLIND)
                        self.chips_invested_postflop += bet_size
                        return self._safe_raise(state, state.my_wager + bet_size)
                if (not self.auction_lost
                        and equity < 0.15
                        and self.opp.fold_to_bet_rate > 0.48
                        and self.opp.hands_seen > 40
                        and self.opp.profile != OpponentProfiler.STATION
                        and random.random() < 0.08
                        and state.can_act(ActionRaise)):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    self.streets_we_bet += 1
                    bet_size = max(int(pot * 0.42), BIG_BLIND)
                    self.chips_invested_postflop += bet_size
                    return self._safe_raise(state, state.my_wager + bet_size)
                return ActionCheck()
            can_bet = True
            if has_pair and not has_two_pair and self.streets_we_bet >= 1:
                can_bet = False
            if over_ceiling:
                can_bet = False
            if self.auction_lost and not has_two_pair:
                if not has_top_pair:
                    can_bet = False
                elif equity < 0.60:
                    can_bet = False
            if has_two_pair and equity >= 0.58 + penalty - sneak_boost:
                if state.can_act(ActionRaise):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    self.streets_we_bet += 1
                    if self.auction_won and self.opp_card_brick:
                        bet_mult = 0.55 + random.uniform(0.0, 0.15)
                    else:
                        bet_mult = 0.45 + random.uniform(0.0, 0.12)
                    bet_size = max(int(pot * bet_mult), BIG_BLIND)
                    self.chips_invested_postflop += bet_size
                    return self._safe_raise(state, state.my_wager + bet_size)
            if equity >= 0.55 + penalty - sneak_boost and can_bet:
                if state.can_act(ActionRaise):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    self.streets_we_bet += 1
                    bet_mult = 0.35 + random.uniform(0.0, 0.12)
                    bet_size = max(int(pot * bet_mult), BIG_BLIND)
                    self.chips_invested_postflop += bet_size
                    return self._safe_raise(state, state.my_wager + bet_size)
                return ActionCheck()
            if is_flop and self.i_raised_preflop and equity >= 0.42 + penalty and can_bet:
                if state.can_act(ActionRaise):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    self.streets_we_bet += 1
                    bet_size = max(int(pot * 0.35), BIG_BLIND)
                    self.chips_invested_postflop += bet_size
                    return self._safe_raise(state, state.my_wager + bet_size)
            if is_flop and has_draw and not has_pair and not self.auction_lost:
                if self.i_raised_preflop or (self.opp.fold_to_bet_rate > 0.45 and self.opp.hands_seen > 30):
                    if random.random() < 0.30 and state.can_act(ActionRaise):
                        self.raises_this_street += 1
                        self.i_bet_this_street = True
                        self.streets_we_bet += 1
                        bet_size = max(int(pot * 0.35), BIG_BLIND)
                        self.chips_invested_postflop += bet_size
                        return self._safe_raise(state, state.my_wager + bet_size)
            if (self.auction_won and self.opp_card_brick
                    and equity >= 0.40 + penalty and can_bet
                    and not is_river
                    and state.can_act(ActionRaise)):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                self.streets_we_bet += 1
                bet_size = max(
                    int(pot * (0.45 + random.uniform(0.0, 0.10))), BIG_BLIND)
                self.chips_invested_postflop += bet_size
                return self._safe_raise(state, state.my_wager + bet_size)
            if (self.opp.profile == OpponentProfiler.NIT
                    and equity >= 0.40 + penalty and can_bet
                    and not self.auction_lost
                    and state.can_act(ActionRaise)):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                self.streets_we_bet += 1
                bet_size = max(int(pot * 0.30), BIG_BLIND)
                self.chips_invested_postflop += bet_size
                return self._safe_raise(state, state.my_wager + bet_size)
            return ActionCheck()

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.round_num += 1
        self._reset_hand_state()
        self.is_bb = current_state.is_bb

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.opp.observe_hand()
        terminal = current_state.street
        if terminal == 'pre-flop':
            if current_state.payoff > 0:
                self.opp.observe_action('fold')
        else:
            if self.opp_preflop_action == 'raise':
                self.opp.pf_raise += 1
                if current_state.opp_wager >= STARTING_STACK * 0.40:
                    self.opp.pf_shove += 1
            if self.opp_streets_bet >= 3:
                self.opp.observe_triple_barrel()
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
                if current_state.cost_to_call > 0:
                    if street != getattr(self, '_last_opp_bet_street', None):
                        self.opp_streets_bet += 1
                        self._last_opp_bet_street = street
                    if current_state.cost_to_call > (current_state.pot - current_state.cost_to_call) * 0.3:
                        self.opp.observe_big_bet()
                return self._postflop_action(game_info, current_state)
        except Exception:
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold() if current_state.can_act(ActionFold) else ActionCheck()
if __name__ == '__main__':
    run_bot(Player(), parse_args())
