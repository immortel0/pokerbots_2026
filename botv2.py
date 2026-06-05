
from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState, STARTING_STACK, BIG_BLIND, SMALL_BLIND
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

import eval7
import random

RANK_ORDER = '23456789TJQKA'
RANK_VAL = {r: i for i, r in enumerate(RANK_ORDER)}
NUM_ROUNDS = 1000

class OpponentModel:

    def __init__(self):
        self.hands_seen = 0

        self.pf_fold = 0
        self.pf_call = 0
        self.pf_raise = 0

        self.known_bids = []
        self.bid_lower_bounds = []

        self.fold_to_bet = 0
        self.fold_to_bet_opp = 0
        self.showdown_count = 0

    @property
    def vpip(self):
        total = self.pf_fold + self.pf_call + self.pf_raise
        if total < 10:
            return 0.50
        return (self.pf_call + self.pf_raise) / total

    @property
    def pfr(self):
        total = self.pf_fold + self.pf_call + self.pf_raise
        if total < 10:
            return 0.25
        return self.pf_raise / total

    @property
    def fold_to_bet_rate(self):
        if self.fold_to_bet_opp < 10:
            return 0.40
        return self.fold_to_bet / self.fold_to_bet_opp

    @property
    def avg_bid(self):
        if len(self.known_bids) < 5:
            return 30
        return sum(self.known_bids) / len(self.known_bids)

    @property
    def median_bid(self):
        if len(self.known_bids) < 5:
            return 30
        s = sorted(self.known_bids)
        n = len(s)
        return s[n // 2]

    def record_bid(self, exact_bid=None, lower_bound=None):
        if exact_bid is not None:
            self.known_bids.append(exact_bid)
        elif lower_bound is not None:
            self.bid_lower_bounds.append(lower_bound)

    def record_preflop_action(self, action_type):
        if action_type == 'fold':
            self.pf_fold += 1
        elif action_type == 'call':
            self.pf_call += 1
        elif action_type == 'raise':
            self.pf_raise += 1

    def record_fold_to_bet(self, folded):
        self.fold_to_bet_opp += 1
        if folded:
            self.fold_to_bet += 1

class Player(BaseBot):

    def __init__(self):
        self.full_deck = [eval7.Card(r + s) for r in RANK_ORDER for s in 'dhsc']

        self.preflop_table = self._precompute_preflop_equity()

        self.opp = OpponentModel()

        self.my_bid = None
        self.pre_auction_chips = None
        self.auction_result_processed = False
        self.auction_lost = False
        self.is_bb = False
        self.street_action_count = 0
        self.opp_acted_preflop = None
        self.i_raised_preflop = False
        self.i_bet_this_street = False
        self.opp_folded = False
        self.last_street_seen = None
        self.time_per_round = 0.02

    def _precompute_preflop_equity(self):
        table = {}
        all_cards = list(self.full_deck)
        samples = 300

        for high_r in range(12, -1, -1):
            for low_r in range(high_r, -1, -1):
                suited_variants = [False]
                if high_r != low_r:
                    suited_variants.append(True)

                for suited in suited_variants:
                    high_ch = RANK_ORDER[high_r]
                    low_ch = RANK_ORDER[low_r]

                    if high_r == low_r:
                        c1 = eval7.Card(high_ch + 'h')
                        c2 = eval7.Card(low_ch + 's')
                    elif suited:
                        c1 = eval7.Card(high_ch + 'h')
                        c2 = eval7.Card(low_ch + 'h')
                    else:
                        c1 = eval7.Card(high_ch + 'h')
                        c2 = eval7.Card(low_ch + 's')

                    remaining = [c for c in all_cards if c != c1 and c != c2]
                    wins = 0.0

                    for _ in range(samples):
                        drawn = random.sample(remaining, 7)
                        opp = drawn[:2]
                        board = drawn[2:]
                        my_score = eval7.evaluate([c1, c2] + board)
                        opp_score = eval7.evaluate(opp + board)
                        if my_score > opp_score:
                            wins += 1.0
                        elif my_score == opp_score:
                            wins += 0.5

                    table[(high_r, low_r, suited)] = wins / samples

        return table

    def _hand_key(self, cards):
        r1 = RANK_VAL[cards[0][0]]
        r2 = RANK_VAL[cards[1][0]]
        suited = cards[0][1] == cards[1][1]
        return (max(r1, r2), min(r1, r2), suited)

    def _get_preflop_strength(self, cards):
        key = self._hand_key(cards)
        return self.preflop_table.get(key, 0.40)

    def _estimate_equity(self, my_hand, board, opp_revealed=None, num_samples=400):
        my_cards = [eval7.Card(c) for c in my_hand]
        board_cards = [eval7.Card(c) for c in board]
        known_opp = [eval7.Card(c) for c in (opp_revealed or [])]

        all_known = set()
        for c in my_cards + board_cards + known_opp:
            all_known.add(str(c))

        remaining = [c for c in self.full_deck if str(c) not in all_known]

        num_board_fill = 5 - len(board_cards)
        num_opp_fill = 2 - len(known_opp)
        total_needed = num_board_fill + num_opp_fill

        if total_needed > len(remaining):
            return 0.50

        wins = 0.0
        for _ in range(num_samples):
            sampled = random.sample(remaining, total_needed)
            opp_cards = known_opp + sampled[:num_opp_fill]
            extra_board = sampled[num_opp_fill:]
            full_board = board_cards + extra_board

            my_score = eval7.evaluate(my_cards + full_board)
            opp_score = eval7.evaluate(opp_cards + full_board)

            if my_score > opp_score:
                wins += 1.0
            elif my_score == opp_score:
                wins += 0.5

        return wins / num_samples

    def _safe_raise(self, state, target_amount):
        if not state.can_act(ActionRaise):
            if state.can_act(ActionCall):
                return ActionCall()
            if state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold()

        lo, hi = state.raise_bounds
        amount = max(lo, min(hi, int(target_amount)))
        return ActionRaise(amount)

    def _safe_default(self, state):
        if state.can_act(ActionCheck):
            return ActionCheck()
        if state.can_act(ActionCall):
            if state.cost_to_call <= state.pot * 0.3:
                return ActionCall()
        if state.can_act(ActionFold):
            return ActionFold()
        return ActionCheck()

    def _panic_action(self, state):
        if state.street == 'auction':
            return ActionBid(0)
        if state.can_act(ActionCheck):
            return ActionCheck()
        if state.can_act(ActionCall) and state.cost_to_call <= 40:
            return ActionCall()
        if state.can_act(ActionFold):
            return ActionFold()
        return ActionCheck()

    def _preflop_action(self, game_info, state):
        strength = self._get_preflop_strength(state.my_hand)

        if self.opp.hands_seen > 80:
            if self.opp.vpip < 0.35:
                strength += 0.04
            elif self.opp.vpip > 0.60:
                strength -= 0.03

        if not state.is_bb:
            if state.cost_to_call == SMALL_BLIND:
                if strength >= 0.58:
                    self.i_raised_preflop = True
                    return self._safe_raise(state, 50)
                elif strength >= 0.42:
                    return ActionCall()
                else:
                    return ActionFold()
            else:
                if strength >= 0.68:
                    target = int(state.opp_wager * 3)
                    self.i_raised_preflop = True
                    return self._safe_raise(state, target)
                elif strength >= 0.48:
                    return ActionCall()
                else:
                    return ActionFold()

        else:
            if state.cost_to_call == 0:
                self.opp_acted_preflop = 'call'
                if strength >= 0.60:
                    self.i_raised_preflop = True
                    return self._safe_raise(state, 60)
                else:
                    return ActionCheck()
            else:
                self.opp_acted_preflop = 'raise'
                if strength >= 0.68:
                    target = int(state.opp_wager * 3)
                    self.i_raised_preflop = True
                    return self._safe_raise(state, target)
                elif strength >= 0.45:
                    return ActionCall()
                else:
                    return ActionFold()

    def _auction_bid(self, game_info, state):
        self.pre_auction_chips = state.my_chips

        time_left = game_info.time_bank
        if time_left < 5.0:
            eq_samples = 60
        elif time_left < 10.0:
            eq_samples = 120
        else:
            eq_samples = 250

        equity = self._estimate_equity(state.my_hand, state.board, num_samples=eq_samples)

        pot = state.pot
        effective_stack = min(state.my_chips, state.opp_chips)

        info_value_factor = 4.0 * equity * (1.0 - equity)

        stack_depth_factor = min(effective_stack / max(pot, 1), 5.0)
        base_mvi = info_value_factor * pot * (1.0 + 0.25 * stack_depth_factor)

        bid = base_mvi

        if self.opp.hands_seen > 40 and len(self.opp.known_bids) > 15:
            opp_median = self.opp.median_bid
            if bid > opp_median * 0.5:
                bid = max(bid, opp_median + 5)
            elif bid < 10:
                bid = 1

        bid = int(max(1, min(bid, state.my_chips)))

        max_safe_bid = int(state.my_chips * 0.08)
        if self.opp.hands_seen < 50:
            bid = min(bid, max_safe_bid)

        bid = int(max(1, min(bid, state.my_chips)))

        self.my_bid = bid
        return ActionBid(bid)

    def _process_auction_result(self, state):
        if self.my_bid is None or self.pre_auction_chips is None:
            return

        chips_paid = self.pre_auction_chips - state.my_chips
        has_revealed = len(state.opp_revealed_cards) > 0

        if has_revealed:
            if self.my_bid > 0 and chips_paid == self.my_bid:
                self.opp.record_bid(exact_bid=self.my_bid)
                self.auction_lost = False
            elif chips_paid < self.my_bid:
                self.opp.record_bid(exact_bid=chips_paid)
                self.auction_lost = False
            else:
                self.opp.record_bid(exact_bid=chips_paid)
                self.auction_lost = False
        else:
            self.opp.record_bid(lower_bound=self.my_bid + 1)
            self.auction_lost = True

    def _postflop_action(self, game_info, state):

        if not self.auction_result_processed and state.street == 'flop':
            self.auction_result_processed = True
            self._process_auction_result(state)

        current_street = state.street
        if current_street != self.last_street_seen:
            self.last_street_seen = current_street
            self.street_action_count = 0
            self.i_bet_this_street = False
        self.street_action_count += 1

        pot = state.pot
        my_chips = state.my_chips
        opp_chips = state.opp_chips
        cost = state.cost_to_call

        if cost == 0 and pot <= 60:
            strength = self._get_preflop_strength(state.my_hand)
            if strength >= 0.62:
                if state.can_act(ActionRaise):
                    return self._safe_raise(state, state.my_wager + max(int(pot * 0.5), BIG_BLIND))
            return ActionCheck()

        if cost > pot * 0.8 and cost > 200:
            pass

        opp_info = state.opp_revealed_cards if state.opp_revealed_cards else None

        time_left = game_info.time_bank
        if time_left < 5.0:
            samples = 60
        elif time_left < 10.0:
            samples = 100
        elif pot > 400 or cost > 150:
            samples = 300
        elif pot > 150:
            samples = 200
        else:
            samples = 120

        equity = self._estimate_equity(state.my_hand, state.board, opp_info, samples)

        if cost > 0:
            pot_odds = cost / (pot + cost) if (pot + cost) > 0 else 0.5

            bluff_adj = 0.0
            if self.opp.hands_seen > 80:
                if self.opp.fold_to_bet_rate > 0.55:
                    bluff_adj = -0.03
                if self.opp.pfr > 0.35:
                    bluff_adj = 0.04

            effective_equity = equity + bluff_adj

            if effective_equity > 0.70 and state.can_act(ActionRaise):
                raise_amount = int(state.opp_wager + pot * 0.8)
                return self._safe_raise(state, raise_amount)
            elif effective_equity >= pot_odds + 0.05:
                return ActionCall()
            elif effective_equity >= pot_odds - 0.03 and cost <= pot * 0.35:
                return ActionCall()
            else:
                return ActionFold()

        else:
            should_bet = False
            bet_size = 0

            aggression_penalty = 0.05 if self.auction_lost else 0.0

            if equity >= 0.70 + aggression_penalty:
                should_bet = True
                bet_size = int(pot * 0.65)
            elif equity >= 0.55 + aggression_penalty:
                if self.i_raised_preflop or current_street in ('turn', 'river'):
                    should_bet = True
                    bet_size = int(pot * 0.50)
                elif not self.auction_lost and random.random() < 0.35:
                    should_bet = True
                    bet_size = int(pot * 0.45)
            elif equity < 0.25 and not self.auction_lost and current_street in ('turn', 'river') and random.random() < 0.15:
                if self.opp.hands_seen > 60 and self.opp.fold_to_bet_rate > 0.45:
                    should_bet = True
                    bet_size = int(pot * 0.40)

            if should_bet and state.can_act(ActionRaise):
                self.i_bet_this_street = True
                return self._safe_raise(state, state.my_wager + max(bet_size, BIG_BLIND))
            else:
                return ActionCheck()

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.my_bid = None
        self.pre_auction_chips = None
        self.auction_result_processed = False
        self.auction_lost = False
        self.is_bb = current_state.is_bb
        self.street_action_count = 0
        self.opp_acted_preflop = None
        self.i_raised_preflop = False
        self.i_bet_this_street = False
        self.opp_folded = False
        self.last_street_seen = 'pre-flop'

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.opp.hands_seen += 1

        terminal_street = current_state.street

        if terminal_street == 'pre-flop':
            payoff = current_state.payoff
            if self.is_bb:
                if payoff > 0:
                    self.opp.record_preflop_action('fold')
            else:
                if payoff > 0:
                    self.opp.record_preflop_action('fold')
        else:
            if self.opp_acted_preflop == 'raise':
                self.opp.record_preflop_action('raise')
            elif self.opp_acted_preflop == 'call':
                self.opp.record_preflop_action('call')
            else:
                self.opp.record_preflop_action('call')

        if self.i_bet_this_street and current_state.payoff > 0 and terminal_street != 'pre-flop':
            self.opp.record_fold_to_bet(True)
        elif self.i_bet_this_street and terminal_street != 'pre-flop':
            self.opp.record_fold_to_bet(False)

        if len(current_state.opp_revealed_cards) == 2:
            self.opp.showdown_count += 1

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        try:
            time_left = game_info.time_bank
            rounds_left = max(1, NUM_ROUNDS - game_info.round_num + 1)
            self.time_per_round = time_left / rounds_left

            if time_left < 2.0:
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
