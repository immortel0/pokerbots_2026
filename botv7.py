
from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState, STARTING_STACK, BIG_BLIND, SMALL_BLIND
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

import eval7
import random

RANK_ORDER = '23456789TJQKA'
RANK_VAL = {r: i for i, r in enumerate(RANK_ORDER)}

class OpponentModel:
    def __init__(self):
        self.hands_seen = 0
        self.pf_fold = 0
        self.pf_call = 0
        self.pf_raise = 0
        self.pf_shove = 0
        self.known_bids = []
        self.fold_to_bet = 0
        self.fold_to_bet_opp = 0
        self.postflop_bets = 0
        self.postflop_checks = 0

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
        return self.pf_shove / max(1, self.pf_raise) > 0.60 if self.pf_raise >= 8 else False

    @property
    def aggression(self):
        t = self.postflop_bets + self.postflop_checks
        return self.postflop_bets / t if t >= 15 else 0.40

    def estimated_bid(self):
        if len(self.known_bids) < 5:
            return 20
        s = sorted(self.known_bids)
        return s[int(len(s) * 0.65)]

    def avg_bid(self):
        return sum(self.known_bids) / len(self.known_bids) if len(self.known_bids) >= 3 else 20

class Player(BaseBot):

    def __init__(self):
        self.full_deck = [eval7.Card(r + s)
                          for r in RANK_ORDER for s in 'dhsc']
        self.preflop_table = self._precompute_preflop_equity()
        self.opp = OpponentModel()

        self.my_bid = None
        self.pre_auction_chips = None
        self.auction_processed = False
        self.auction_lost = False
        self.is_bb = False
        self.i_raised_preflop = False
        self.raises_this_street = 0
        self.i_bet_this_street = False
        self.last_street = None
        self.opp_preflop_action = None
        self.calls_this_hand = 0
        self.opp_bets_this_hand = 0

    def _precompute_preflop_equity(self):
        table = {}
        all_cards = list(self.full_deck)
        samples = 400
        for hi in range(12, -1, -1):
            for lo in range(hi, -1, -1):
                variants = [False] if hi == lo else [False, True]
                for suited in variants:
                    h_ch, l_ch = RANK_ORDER[hi], RANK_ORDER[lo]
                    if hi == lo:
                        c1, c2 = eval7.Card(h_ch+'h'), eval7.Card(l_ch+'s')
                    elif suited:
                        c1, c2 = eval7.Card(h_ch+'h'), eval7.Card(l_ch+'h')
                    else:
                        c1, c2 = eval7.Card(h_ch+'h'), eval7.Card(l_ch+'s')
                    remaining = [c for c in all_cards if c != c1 and c != c2]
                    wins = 0.0
                    for _ in range(samples):
                        drawn = random.sample(remaining, 7)
                        my_s = eval7.evaluate([c1, c2] + drawn[2:])
                        op_s = eval7.evaluate(drawn[:2] + drawn[2:])
                        if my_s > op_s:
                            wins += 1.0
                        elif my_s == op_s:
                            wins += 0.5
                    table[(hi, lo, suited)] = wins / samples
        return table

    def _hand_key(self, cards):
        r1 = RANK_VAL[cards[0][0]]
        r2 = RANK_VAL[cards[1][0]]
        suited = cards[0][1] == cards[1][1]
        return (max(r1, r2), min(r1, r2), suited)

    def _preflop_strength(self, cards):
        return self.preflop_table.get(self._hand_key(cards), 0.40)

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
        top_rank_ch = RANK_ORDER[top_board]
        if top_rank_ch in my_ranks:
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

    def _has_draw(self, my_hand, board):
        all_suits = [c[1] for c in my_hand] + [c[1] for c in board]
        all_ranks = sorted([RANK_VAL[c[0]]
                           for c in my_hand] + [RANK_VAL[c[0]] for c in board])
        for s in 'dhsc':
            if all_suits.count(s) >= 4:
                return True
        unique = sorted(set(all_ranks))
        for i in range(len(unique) - 3):
            if unique[i+3] - unique[i] <= 4:
                return True
        return False

    def _board_is_scary(self, board):
        if len(board) < 3:
            return False
        suits = [c[1] for c in board]
        if max(suits.count(s) for s in 'dhsc') >= 3:
            return True
        vals = sorted([RANK_VAL[c[0]] for c in board])
        for i in range(len(vals) - 2):
            if vals[i+2] - vals[i] <= 4:
                return True
        return False

    def _board_is_paired(self, board):
        ranks = [c[0] for c in board]
        return len(ranks) != len(set(ranks))

    def _estimate_equity(self, my_hand, board, opp_revealed=None, num_samples=200):
        my_cards = [eval7.Card(c) for c in my_hand]
        board_cards = [eval7.Card(c) for c in board]
        known_opp = [eval7.Card(c) for c in (opp_revealed or [])]
        known_set = set(str(c) for c in my_cards + board_cards + known_opp)
        remaining = [c for c in self.full_deck if str(c) not in known_set]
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

    def _safe_raise(self, state, target):
        if not state.can_act(ActionRaise):
            return ActionCall() if state.can_act(ActionCall) else (
                ActionCheck() if state.can_act(ActionCheck) else ActionFold())
        lo, hi = state.raise_bounds
        return ActionRaise(max(lo, min(hi, int(target))))

    def _safe_default(self, state):
        if state.can_act(ActionCheck):
            return ActionCheck()
        return ActionFold() if state.can_act(ActionFold) else ActionCheck()

    def _panic_action(self, state):
        if state.street == 'auction':
            return ActionBid(0)
        if state.can_act(ActionCheck):
            return ActionCheck()
        return ActionFold() if state.can_act(ActionFold) else ActionCheck()

    def _preflop_action(self, game_info, state):
        strength = self._preflop_strength(state.my_hand)
        cost = state.cost_to_call
        effective = min(state.my_chips, state.opp_chips)
        is_allin = cost >= effective * 0.35

        if not state.is_bb:
            if cost == SMALL_BLIND:
                adj = strength
                if self.opp.hands_seen > 40:
                    if self.opp.vpip < 0.35:
                        adj += 0.04
                    elif self.opp.vpip > 0.60:
                        adj -= 0.02
                if adj >= 0.40:
                    self.i_raised_preflop = True
                    return self._safe_raise(state, 50)
                return ActionFold()
            else:
                self.opp_preflop_action = 'raise'
                if is_allin:
                    return self._handle_allin_call(state, strength)
                bet_frac = cost / max(1, effective)
                size_pen = bet_frac * 0.35
                if strength >= 0.68 + size_pen and state.can_act(ActionRaise):
                    self.i_raised_preflop = True
                    return self._safe_raise(state, min(int(state.opp_wager * 2.8), effective))
                elif strength >= 0.48 + size_pen:
                    self.calls_this_hand += 1
                    return ActionCall()
                return ActionFold()
        else:
            if cost == 0:
                self.opp_preflop_action = 'call'
                adj = strength
                if self.opp.hands_seen > 40 and self.opp.vpip > 0.60:
                    adj += 0.03
                if adj >= 0.50:
                    self.i_raised_preflop = True
                    return self._safe_raise(state, 60)
                return ActionCheck()
            else:
                self.opp_preflop_action = 'raise'
                if is_allin:
                    return self._handle_allin_call(state, strength)
                bet_frac = cost / max(1, effective)
                size_pen = bet_frac * 0.35
                if strength >= 0.68 + size_pen and state.can_act(ActionRaise):
                    self.i_raised_preflop = True
                    return self._safe_raise(state, min(int(state.opp_wager * 2.8), effective))
                elif strength >= 0.46 + size_pen:
                    self.calls_this_hand += 1
                    return ActionCall()
                return ActionFold()

    def _handle_allin_call(self, state, strength):
        if self.opp.is_shove_bot:
            return ActionCall() if strength >= 0.52 else ActionFold()
        else:
            return ActionCall() if strength >= 0.60 else ActionFold()

    def _auction_bid(self, game_info, state):
        self.pre_auction_chips = state.my_chips
        if state.my_chips <= 0:
            self.my_bid = 0
            return ActionBid(0)
        time_left = game_info.time_bank
        if time_left < 3.0:
            self.my_bid = 0
            return ActionBid(0)

        samples = 80 if time_left > 8 else 40
        equity = self._estimate_equity(
            state.my_hand, state.board, num_samples=samples)
        info_value = 4.0 * equity * (1.0 - equity)
        pot = state.pot

        if len(self.opp.known_bids) >= 6:
            opp_p65 = self.opp.estimated_bid()
            opp_avg = self.opp.avg_bid()
            if info_value > 0.6:
                bid = int(opp_p65 * 1.1) + random.randint(3, 12)
            elif info_value > 0.35:
                bid = int(opp_avg) + random.randint(1, 8)
            else:
                bid = max(1, int(opp_avg * 0.5))
        else:
            bid = int(info_value * pot * 0.4) + 5

        max_bid = min(state.my_chips, int(state.my_chips * 0.08))
        bid = max(1, min(bid, max_bid))
        self.my_bid = bid
        return ActionBid(bid)

    def _process_auction_result(self, state):
        if self.my_bid is None or self.pre_auction_chips is None:
            return
        chips_paid = self.pre_auction_chips - state.my_chips
        has_revealed = len(state.opp_revealed_cards) > 0
        if has_revealed:
            self.opp.known_bids.append(max(0, chips_paid))
            self.auction_lost = False
        else:
            self.auction_lost = True
            if self.my_bid and self.my_bid > 0:
                self.opp.known_bids.append(self.my_bid + random.randint(1, 8))

    def _track_street(self, state):
        cur = state.street
        if cur != self.last_street:
            self.last_street = cur
            self.raises_this_street = 0
            self.i_bet_this_street = False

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

        if time_left < 1.5:
            return self._panic_action(state)

        has_pair = self._has_pair_or_better(state.my_hand, state.board)
        has_top_pair = self._has_top_pair_or_better(state.my_hand, state.board)
        has_two_pair = self._has_two_pair_or_better(state.my_hand, state.board)
        has_draw = self._has_draw(state.my_hand, state.board)
        scary_board = self._board_is_scary(state.board)
        paired_board = self._board_is_paired(state.board)

        is_big_bet = cost > 200 or (cost > pot * 0.4 and cost > 50)

        if is_river and is_big_bet and not has_pair:
            return ActionFold()

        if is_big_bet and not has_pair and not has_draw:
            return ActionFold()

        if is_river and cost > 0 and self.opp_bets_this_hand >= 2:
            if not has_two_pair and cost > 300:
                return ActionFold()
            if not has_top_pair and cost > 100:
                return ActionFold()

        if cost > effective * 0.50 and not has_top_pair:
            if not (has_draw and not is_river):
                return ActionFold()

        if cost == 0 and pot <= 30:
            s = self._preflop_strength(state.my_hand)
            if s >= 0.55 and state.can_act(ActionRaise):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                return self._safe_raise(state, state.my_wager + max(int(pot * 0.60), BIG_BLIND))
            return ActionCheck()

        if time_left < 4.0:
            samples = 40
        elif pot > 500 or cost > 300:
            samples = 200
        elif pot > 100:
            samples = 120
        else:
            samples = 80

        opp_info = state.opp_revealed_cards if state.opp_revealed_cards else None
        equity = self._estimate_equity(
            state.my_hand, state.board, opp_info, samples)

        if cost > 0:
            self.opp_bets_this_hand += 1
            pot_odds = cost / (pot + cost)
            bet_frac = cost / max(1, effective)

            if is_river:
                bet_discount = 0.10 + 0.03 * min(self.opp_bets_this_hand, 3)
            else:
                bet_discount = 0.05 + 0.02 * min(self.opp_bets_this_hand, 3)

            if self.auction_lost:
                bet_discount += 0.05

            if self.opp.aggression > 0.55 and self.opp.hands_seen > 30:
                bet_discount *= 0.65

            if scary_board and not has_two_pair:
                bet_discount += 0.04
            if paired_board and not has_two_pair:
                bet_discount += 0.03

            adj_equity = max(0.05, equity - bet_discount)

            if self.raises_this_street > 0:
                if adj_equity >= 0.88:
                    self.raises_this_street += 1
                    return self._safe_raise(state, int(state.opp_wager + pot * 0.75))
                elif adj_equity >= pot_odds + 0.12:
                    self.calls_this_hand += 1
                    return ActionCall()
                return ActionFold()

            if is_river:
                if adj_equity < 0.50:
                    return ActionFold()
                if adj_equity >= 0.75 and has_two_pair and state.can_act(ActionRaise):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    return self._safe_raise(state, int(state.opp_wager + pot * 0.60))
                if adj_equity >= pot_odds + 0.08:
                    self.calls_this_hand += 1
                    return ActionCall()
                return ActionFold()

            if bet_frac > 0.40:
                if adj_equity >= 0.60:
                    self.calls_this_hand += 1
                    return ActionCall()
                elif adj_equity >= 0.50 and has_draw:
                    self.calls_this_hand += 1
                    return ActionCall()
                return ActionFold()

            size_adj = min(bet_frac * 0.12, 0.10)

            if adj_equity >= 0.73 + size_adj and state.can_act(ActionRaise):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                bet_mult = 0.60 + random.uniform(-0.05, 0.10)
                return self._safe_raise(state, int(state.opp_wager + pot * bet_mult))

            if adj_equity >= pot_odds + 0.06 + size_adj:
                self.calls_this_hand += 1
                return ActionCall()

            if adj_equity >= pot_odds and cost <= 60 and cost <= pot * 0.25:
                self.calls_this_hand += 1
                return ActionCall()

            return ActionFold()

        else:
            penalty = 0.04 if self.auction_lost else 0.0

            if equity >= 0.58 + penalty:
                if state.can_act(ActionRaise):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    bet_mult = 0.50 + random.uniform(0.0, 0.15)
                    return self._safe_raise(state, state.my_wager + max(int(pot * bet_mult), BIG_BLIND))
                return ActionCheck()

            if equity >= 0.46 + penalty:
                should_bet = (
                    self.i_raised_preflop or
                    state.street in ('turn', 'river') or
                    (self.opp.fold_to_bet_rate > 0.42 and self.opp.hands_seen > 40)
                )
                if should_bet and state.can_act(ActionRaise):
                    self.raises_this_street += 1
                    self.i_bet_this_street = True
                    bet_mult = 0.33 + random.uniform(0.0, 0.12)
                    return self._safe_raise(state, state.my_wager + max(int(pot * bet_mult), BIG_BLIND))
                return ActionCheck()

            if (equity < 0.18 and not self.auction_lost
                    and is_river and self.raises_this_street == 0
                    and self.opp.fold_to_bet_rate > 0.48
                    and self.opp.hands_seen > 50
                    and random.random() < 0.10
                    and state.can_act(ActionRaise)):
                self.raises_this_street += 1
                self.i_bet_this_street = True
                return self._safe_raise(state, state.my_wager + max(int(pot * 0.50), BIG_BLIND))

            return ActionCheck()

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.my_bid = None
        self.pre_auction_chips = None
        self.auction_processed = False
        self.auction_lost = False
        self.is_bb = current_state.is_bb
        self.i_raised_preflop = False
        self.raises_this_street = 0
        self.i_bet_this_street = False
        self.last_street = 'pre-flop'
        self.opp_preflop_action = None
        self.calls_this_hand = 0
        self.opp_bets_this_hand = 0

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.opp.hands_seen += 1
        terminal = current_state.street
        if terminal == 'pre-flop':
            if current_state.payoff > 0:
                self.opp.pf_fold += 1
        else:
            if self.opp_preflop_action == 'raise':
                self.opp.pf_raise += 1
                if current_state.opp_wager >= STARTING_STACK * 0.40:
                    self.opp.pf_shove += 1
            elif self.opp_preflop_action == 'call':
                self.opp.pf_call += 1
            else:
                self.opp.pf_call += 1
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
                return self._postflop_action(game_info, current_state)
        except Exception:
            return self._safe_default(current_state)

if __name__ == '__main__':
    run_bot(Player(), parse_args())
