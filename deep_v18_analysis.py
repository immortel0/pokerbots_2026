"""
Deep analysis of V18 tournament logs (57 matches on the server).
Comprehensive breakdown to find every edge for a top-10 finish in 415-team tournament.

Sections:
  1) Match-level overview: W/L, sigmoid scores, opponent names
  2) Position analysis: SB vs BB profitability per street
  3) Preflop strategy: Open rates, 3bet, fold to raise by position
  4) Auction analysis: Bid frequency, bid amounts, ROI when won/lost
  5) Street-by-street P&L: Where do we make/lose money?
  6) River analysis (critical): Call/fold/raise decisions, WR by action
  7) Showdown analysis: What hands do we show down, win rates by category
  8) Opponent adaptation: How do different opponent types exploit us?
  9) Bluff detection: Opponent bluffs we catch vs miss
  10) Bet sizing analysis: Our sizing and opponent sizing patterns
  11) Big pot analysis: Hands worth >200 chips - patterns
  12) Leak detection: Specific patterns where we lose the most
  13) Three-street aggression: Multi-street calling lines
  14) Check-raise patterns: Ours and theirs
  15) Fold equity: How often opponents fold to our bets by street
"""
import os
import re
import glob
import sys
import math
from collections import defaultdict, Counter
import functools
print = functools.partial(print, flush=True)

LOG_DIR = r"C:\Users\harsh\Downloads\pokerbots_enginecode\v18_logs_extracted"
OUR_BOT = "Pocket_Aces_2"

SIGMOID_K = 4.0
SIGMOID_NORM = 50_000

card_rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7,
                 '8': 8, '9': 9, 'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}


def sigmoid(bankroll):
    x = SIGMOID_K * bankroll / SIGMOID_NORM
    return 1.0 / (1.0 + math.exp(-x))


def parse_card(s):
    s = s.strip()
    if len(s) == 2:
        return (card_rank_map.get(s[0], 0), s[1])
    elif len(s) == 3:
        return (10, s[2])
    return (0, '?')


def hand_category(hole, board):
    """Classify a hand given hole cards and board."""
    all_ranks = [parse_card(c)[0] for c in hole] + \
        [parse_card(c)[0] for c in board]
    all_suits = [parse_card(c)[1] for c in hole] + \
        [parse_card(c)[1] for c in board]
    rank_counts = Counter(all_ranks)
    suit_counts = Counter(all_suits)
    pairs = sum(1 for v in rank_counts.values() if v == 2)
    trips = sum(1 for v in rank_counts.values() if v == 3)
    quads = sum(1 for v in rank_counts.values() if v == 4)
    if quads > 0:
        return "quads"
    if trips > 0 and pairs > 0:
        return "full_house"
    sorted_unique = sorted(set(all_ranks))
    has_straight = False
    for i in range(len(sorted_unique)-4):
        if sorted_unique[i+4]-sorted_unique[i] == 4:
            has_straight = True
    if set([14, 2, 3, 4, 5]).issubset(set(all_ranks)):
        has_straight = True
    if any(v >= 5 for v in suit_counts.values()):
        return "straight_flush" if has_straight else "flush"
    if has_straight:
        return "straight"
    if trips > 0:
        return "trips"
    if pairs >= 2:
        return "two_pair"
    if pairs == 1:
        pair_rank = [r for r, c in rank_counts.items() if c == 2]
        board_ranks = sorted([parse_card(c)[0] for c in board], reverse=True)
        if pair_rank and board_ranks:
            if pair_rank[0] >= board_ranks[0]:
                return "top_pair"
            elif len(board_ranks) > 1 and pair_rank[0] >= board_ranks[1]:
                return "mid_pair"
            else:
                return "low_pair"
        return "pair"
    return "high_card"


def hole_card_strength(cards):
    """Simple preflop hand strength: 0-1 scale."""
    if len(cards) < 2:
        return 0.5
    r1, s1 = parse_card(cards[0])
    r2, s2 = parse_card(cards[1])
    hi, lo = max(r1, r2), min(r1, r2)
    suited = s1 == s2
    # Simple ranking
    score = (hi + lo) / 28.0  # max is 28/28 = 1.0 for AA
    if hi == lo:  # pair
        score += 0.15
    if suited:
        score += 0.05
    if hi - lo <= 2 and hi != lo:  # connectors
        score += 0.03
    return min(score, 1.0)


def parse_log(filepath):
    with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
        lines = f.readlines()
    if not lines:
        return None
    m = re.match(
        r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} (.+?) vs (.+)', lines[0].strip())
    if not m:
        return None
    p1, p2 = m.group(1).strip(), m.group(2).strip()
    if p1 == OUR_BOT:
        our_seat, opp_name = 1, p2
    elif p2 == OUR_BOT:
        our_seat, opp_name = 2, p1
    else:
        return None

    hands = []
    current_hand = None
    for line in lines[1:]:
        line = line.rstrip()
        if not line:
            continue
        rm = re.match(
            r'Round #(\d+), (.+?) \((-?\d+)\), (.+?) \((-?\d+)\)', line)
        if rm:
            if current_hand:
                hands.append(current_hand)
            current_hand = {
                'round': int(rm.group(1)),
                'p1': rm.group(2), 'p1_bank': int(rm.group(3)),
                'p2': rm.group(4), 'p2_bank': int(rm.group(5)),
                'our_cards': [], 'opp_cards': [], 'board': [],
                'our_actions': [], 'opp_actions': [],
                'streets_seen': ['preflop'],
                'our_award': 0, 'we_fold': False, 'opp_fold': False, 'showdown': False,
                'our_auction_bid': 0, 'opp_auction_bid': 0,
                'we_won_auction': False, 'opp_won_auction': False,
                'revealed_card': None, 'our_position': None,
                'actions_raw': [], 'our_preflop_raise': False,
            }
            continue
        if not current_hand:
            continue
        our_name = OUR_BOT
        opp_name_h = current_hand['p2'] if current_hand['p1'] == OUR_BOT else current_hand['p1']

        blind_m = re.match(r'(.+?) posts blind: (\d+)', line)
        if blind_m:
            who, amount = blind_m.group(1), int(blind_m.group(2))
            if who == our_name:
                current_hand['our_position'] = 'SB' if amount == 10 else 'BB'
            continue
        cards_m = re.match(r'(.+?) received \[(.+?)\]', line)
        if cards_m:
            who, cards = cards_m.group(1), cards_m.group(2).split()
            if who == our_name:
                current_hand['our_cards'] = cards
            else:
                current_hand['opp_cards'] = cards
            continue
        board_m = re.match(r'(Flop|Turn|River) \[(.+?)\]', line)
        if board_m:
            street = board_m.group(1).lower()
            current_hand['board'] = board_m.group(2).split()
            if street not in current_hand['streets_seen']:
                current_hand['streets_seen'].append(street)
            continue
        bid_m = re.match(r'(.+?) bids (\d+)', line)
        if bid_m:
            who, amount = bid_m.group(1), int(bid_m.group(2))
            if who == our_name:
                current_hand['our_auction_bid'] = amount
            else:
                current_hand['opp_auction_bid'] = amount
            continue
        auction_m = re.match(
            r'(.+?) won the auction and was revealed \[(.+?)\]', line)
        if auction_m:
            who = auction_m.group(1)
            current_hand['revealed_card'] = auction_m.group(2).strip()
            if who == our_name:
                current_hand['we_won_auction'] = True
            else:
                current_hand['opp_won_auction'] = True
            continue
        action_m = re.match(
            r'(.+?) (raises to|bets|calls|checks|folds|raises)(.*)', line)
        if action_m:
            who, action_type, rest = action_m.group(
                1), action_m.group(2), action_m.group(3).strip()
            amount = 0
            if action_type in ('raises to', 'bets', 'raises'):
                amt_m = re.search(r'(\d+)', rest)
                if amt_m:
                    amount = int(amt_m.group(1))
            action_record = {
                'who': 'us' if who == our_name else 'opp',
                'action': action_type, 'amount': amount,
                'street': current_hand['streets_seen'][-1]
            }
            current_hand['actions_raw'].append(action_record)
            if who == our_name:
                current_hand['our_actions'].append(action_record)
                if action_type == 'folds':
                    current_hand['we_fold'] = True
                if action_type in ('raises to', 'raises') and action_record['street'] == 'preflop':
                    current_hand['our_preflop_raise'] = True
            else:
                current_hand['opp_actions'].append(action_record)
                if action_type == 'folds':
                    current_hand['opp_fold'] = True
            continue
        shows_m = re.match(r'(.+?) shows \[(.+?)\]', line)
        if shows_m:
            current_hand['showdown'] = True
            who, cards = shows_m.group(1), shows_m.group(2).split()
            if who == our_name:
                current_hand['our_cards'] = cards
            else:
                current_hand['opp_cards'] = cards
            continue
        award_m = re.match(r'(.+?) awarded (-?\d+)', line)
        if award_m:
            who, award = award_m.group(1), int(award_m.group(2))
            if who == our_name:
                current_hand['our_award'] = award
            continue
        final_m = re.match(
            r'Final, (.+?) \((-?\d+)\), (.+?) \((-?\d+)\)', line)
        if final_m:
            pass

    if current_hand:
        hands.append(current_hand)
    if hands:
        last = hands[-1]
        our_final = (last['p1_bank'] if last['p1'] ==
                     OUR_BOT else last['p2_bank']) + last.get('our_award', 0)
    else:
        our_final = 0
    return {
        'opponent': opp_name, 'our_final': our_final,
        'num_hands': len(hands), 'hands': hands,
        'filepath': os.path.basename(filepath)
    }


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# PARSE ALL LOGS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
all_matches = []
files = sorted(glob.glob(os.path.join(LOG_DIR, "*.log")))
print(f"Found {len(files)} log files, parsing...")
for idx, fp in enumerate(files):
    result = parse_log(fp)
    if result:
        all_matches.append(result)
print(f"Parsed {len(all_matches)} matches successfully\n")

all_hands = []
for m in all_matches:
    for h in m['hands']:
        h['_opponent'] = m['opponent']
        h['_match_result'] = m['our_final']
        all_hands.append(h)

print(f"Total hands analyzed: {len(all_hands)}")
print(f"Total matches: {len(all_matches)}")

# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 1: MATCH-LEVEL OVERVIEW WITH SIGMOID SCORES
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 1: MATCH-LEVEL OVERVIEW (SIGMOID-WEIGHTED)")
print("="*80)

wins, losses = 0, 0
sigmoid_scores = []
match_data = []
for m in sorted(all_matches, key=lambda x: x['our_final']):
    s = sigmoid(m['our_final'])
    sigmoid_scores.append(s)
    w = "W" if m['our_final'] > 0 else "L"
    if m['our_final'] > 0:
        wins += 1
    else:
        losses += 1
    match_data.append((m['opponent'], m['our_final'], s, w))

for opp, raw, sig, w in match_data:
    print(f"  {w} vs {opp:25s}  raw={raw:+7d}  sig={sig:.4f}")

avg_sig = sum(sigmoid_scores) / len(sigmoid_scores) if sigmoid_scores else 0
print(f"\n  Record: {wins}W - {losses}L")
print(f"  Avg Sigmoid Score: {avg_sig:.4f}  (0.50 = break-even)")
print(f"  Total Raw Bankroll: {sum(m['our_final'] for m in all_matches):+d}")
print(
    f"  Median Raw: {sorted([m['our_final'] for m in all_matches])[len(all_matches)//2]:+d}")

# Sigmoid distribution
sig_bins = {'<0.20': 0, '0.20-0.35': 0, '0.35-0.50': 0,
            '0.50-0.65': 0, '0.65-0.80': 0, '>0.80': 0}
for s in sigmoid_scores:
    if s < 0.20:
        sig_bins['<0.20'] += 1
    elif s < 0.35:
        sig_bins['0.20-0.35'] += 1
    elif s < 0.50:
        sig_bins['0.35-0.50'] += 1
    elif s < 0.65:
        sig_bins['0.50-0.65'] += 1
    elif s < 0.80:
        sig_bins['0.65-0.80'] += 1
    else:
        sig_bins['>0.80'] += 1
print(f"\n  Sigmoid Distribution:")
for k, v in sig_bins.items():
    print(f"    {k}: {v} matches  {'Ã¢â€“Ë†' * v}")

# Worst 10 losses - these are the matches that hurt us most under sigmoid
print(f"\n  WORST 10 LOSSES (most damaging under sigmoid):")
for opp, raw, sig, w in match_data[:10]:
    damage = 0.5 - sig  # how much below break-even
    print(
        f"    vs {opp:25s}  raw={raw:+7d}  sig={sig:.4f}  sigmoid_damage={damage:+.4f}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 2: POSITION ANALYSIS (SB vs BB)
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 2: POSITION ANALYSIS (SB vs BB)")
print("="*80)

pos_stats = {'SB': {'total': 0, 'pnl': 0, 'vpip': 0, 'pfr': 0, 'folds_pf': 0},
             'BB': {'total': 0, 'pnl': 0, 'vpip': 0, 'pfr': 0, 'folds_pf': 0}}

for h in all_hands:
    pos = h.get('our_position')
    if pos not in ('SB', 'BB'):
        continue
    pos_stats[pos]['total'] += 1
    pos_stats[pos]['pnl'] += h['our_award']
    our_pf = [a for a in h['our_actions'] if a['street'] == 'preflop']
    if any(a['action'] in ('calls', 'raises to', 'raises', 'bets') for a in our_pf):
        pos_stats[pos]['vpip'] += 1
    if any(a['action'] in ('raises to', 'raises') for a in our_pf):
        pos_stats[pos]['pfr'] += 1
    if h['we_fold'] and all(a['street'] == 'preflop' for a in h['our_actions'] if a['action'] == 'folds'):
        pos_stats[pos]['folds_pf'] += 1

for pos in ['SB', 'BB']:
    s = pos_stats[pos]
    if s['total'] == 0:
        continue
    avg_pnl = s['pnl'] / s['total']
    vpip_pct = s['vpip'] / s['total'] * 100
    pfr_pct = s['pfr'] / s['total'] * 100
    fold_pf_pct = s['folds_pf'] / s['total'] * 100
    print(f"\n  {pos}:")
    print(f"    Hands: {s['total']}")
    print(f"    Total P&L: {s['pnl']:+d}  ({avg_pnl:+.2f}/hand)")
    print(
        f"    VPIP: {vpip_pct:.1f}%  PFR: {pfr_pct:.1f}%  PF Fold: {fold_pf_pct:.1f}%")

# Per-street P&L by position
print(f"\n  Per-street P&L by position:")
for pos in ['SB', 'BB']:
    street_pnl = {'preflop': 0, 'flop': 0, 'turn': 0, 'river': 0}
    street_count = {'preflop': 0, 'flop': 0, 'turn': 0, 'river': 0}
    for h in all_hands:
        if h.get('our_position') != pos:
            continue
        last_street = h['streets_seen'][-1]
        # Attribute the entire hand P&L to the last street seen
        street_pnl[last_street] += h['our_award']
        street_count[last_street] += 1
    print(f"  {pos} - hands ending on each street:")
    for st in ['preflop', 'flop', 'turn', 'river']:
        if street_count[st] > 0:
            avg = street_pnl[st] / street_count[st]
            print(
                f"    {st:8s}: {street_count[st]:5d} hands  P&L={street_pnl[st]:+8d}  ({avg:+.2f}/hand)")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 3: PREFLOP STRATEGY ANALYSIS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 3: PREFLOP STRATEGY")
print("="*80)

pf_stats = {
    'open_raise': 0, 'limp': 0, 'fold_sb': 0,
    '3bet': 0, 'call_raise': 0, 'fold_to_raise': 0,
    'total_sb': 0, 'total_bb': 0,
    'all_in_pf': 0, 'all_in_pf_won': 0, 'all_in_pf_pnl': 0,
}

for h in all_hands:
    pos = h.get('our_position')
    our_pf = [a for a in h['our_actions'] if a['street'] == 'preflop']
    opp_pf = [a for a in h['opp_actions'] if a['street'] == 'preflop']

    if pos == 'SB':
        pf_stats['total_sb'] += 1
        if our_pf and our_pf[0]['action'] == 'folds':
            pf_stats['fold_sb'] += 1
        elif our_pf and our_pf[0]['action'] == 'calls':
            pf_stats['limp'] += 1
            # If opp then raises and we have to act again
            if len(our_pf) > 1:
                if our_pf[1]['action'] in ('raises to', 'raises'):
                    pf_stats['3bet'] += 1
                elif our_pf[1]['action'] == 'calls':
                    pf_stats['call_raise'] += 1
                elif our_pf[1]['action'] == 'folds':
                    pf_stats['fold_to_raise'] += 1
        elif our_pf and our_pf[0]['action'] in ('raises to', 'raises'):
            pf_stats['open_raise'] += 1

    elif pos == 'BB':
        pf_stats['total_bb'] += 1
        # Check if opp raised first
        opp_raised = any(a['action'] in ('raises to', 'raises')
                         for a in opp_pf)
        if opp_raised:
            if our_pf and our_pf[0]['action'] == 'folds':
                pf_stats['fold_to_raise'] += 1
            elif our_pf and our_pf[0]['action'] == 'calls':
                pf_stats['call_raise'] += 1
            elif our_pf and our_pf[0]['action'] in ('raises to', 'raises'):
                pf_stats['3bet'] += 1

    # Track PF all-ins
    max_bet = max((a['amount'] for a in h['actions_raw']
                  if a['street'] == 'preflop' and a['amount'] > 0), default=0)
    if max_bet >= 4000 and h['our_award'] != 0:
        # This was likely a PF all-in (near starting stack)
        pf_stats['all_in_pf'] += 1
        pf_stats['all_in_pf_pnl'] += h['our_award']
        if h['our_award'] > 0:
            pf_stats['all_in_pf_won'] += 1

if pf_stats['total_sb'] > 0:
    print(f"  SB: {pf_stats['total_sb']} hands")
    print(
        f"    Open-raise: {pf_stats['open_raise']}  ({pf_stats['open_raise']/pf_stats['total_sb']*100:.1f}%)")
    print(
        f"    Limp:       {pf_stats['limp']}  ({pf_stats['limp']/pf_stats['total_sb']*100:.1f}%)")
    print(
        f"    Fold SB:    {pf_stats['fold_sb']}  ({pf_stats['fold_sb']/pf_stats['total_sb']*100:.1f}%)")

if pf_stats['total_bb'] > 0:
    print(f"\n  BB: {pf_stats['total_bb']} hands")
    print(f"    3-bet:        {pf_stats['3bet']}")
    print(f"    Call raise:   {pf_stats['call_raise']}")
    print(f"    Fold to raise:{pf_stats['fold_to_raise']}")

if pf_stats['all_in_pf'] > 0:
    print(f"\n  PF All-ins: {pf_stats['all_in_pf']}")
    wr = pf_stats['all_in_pf_won'] / pf_stats['all_in_pf'] * 100
    print(
        f"    Won: {pf_stats['all_in_pf_won']} ({wr:.1f}%)  P&L: {pf_stats['all_in_pf_pnl']:+d}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 4: AUCTION ANALYSIS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 4: AUCTION ANALYSIS")
print("="*80)

auction_data = {
    'we_bid': 0, 'we_won': 0, 'we_lost': 0,
    'won_pnl': 0, 'lost_pnl': 0,
    'our_bids': [], 'opp_bids': [],
    'won_auction_hands': 0, 'won_auction_showdown_wins': 0,
    'opp_won_auction_hands': 0, 'opp_won_showdown_wins': 0,
    'won_auction_hands_data': [],
    'bid_ranges': defaultdict(lambda: {'count': 0, 'won': 0, 'pnl': 0}),
}

for h in all_hands:
    if h['our_auction_bid'] > 0 or h['opp_auction_bid'] > 0:
        auction_data['we_bid'] += 1
        auction_data['our_bids'].append(h['our_auction_bid'])
        auction_data['opp_bids'].append(h['opp_auction_bid'])

        if h['we_won_auction']:
            auction_data['we_won'] += 1
            auction_data['won_pnl'] += h['our_award']
            auction_data['won_auction_hands_data'].append(h)
            # Bid range analysis
            bid = h['our_auction_bid']
            if bid <= 50:
                br = '0-50'
            elif bid <= 100:
                br = '51-100'
            elif bid <= 150:
                br = '101-150'
            elif bid <= 200:
                br = '151-200'
            else:
                br = '200+'
            auction_data['bid_ranges'][br]['count'] += 1
            auction_data['bid_ranges'][br]['pnl'] += h['our_award']
            if h['our_award'] > 0:
                auction_data['bid_ranges'][br]['won'] += 1

        if h['opp_won_auction']:
            auction_data['we_lost'] += 1
            auction_data['lost_pnl'] += h['our_award']

print(f"  Total auction hands: {auction_data['we_bid']}")
print(
    f"  We won auction: {auction_data['we_won']}  P&L: {auction_data['won_pnl']:+d}")
print(
    f"  Opp won auction: {auction_data['we_lost']}  P&L: {auction_data['lost_pnl']:+d}")
if auction_data['our_bids']:
    print(
        f"  Our avg bid: {sum(auction_data['our_bids'])/len(auction_data['our_bids']):.1f}")
    print(
        f"  Opp avg bid: {sum(auction_data['opp_bids'])/len(auction_data['opp_bids']):.1f}")
    print(
        f"  Our bid range: {min(auction_data['our_bids'])}-{max(auction_data['our_bids'])}")
    print(
        f"  Opp bid range: {min(auction_data['opp_bids'])}-{max(auction_data['opp_bids'])}")

print(f"\n  Auction won - P&L by bid range:")
for br in ['0-50', '51-100', '101-150', '151-200', '200+']:
    d = auction_data['bid_ranges'][br]
    if d['count'] > 0:
        wr = d['won']/d['count']*100 if d['count'] > 0 else 0
        avg = d['pnl']/d['count']
        print(
            f"    Bid {br:10s}: {d['count']:4d} hands  P&L={d['pnl']:+8d}  WR={wr:.1f}%  Avg={avg:+.1f}")

# Auction: how do we perform when OPP wins auction?
opp_won_auction_won = sum(
    1 for h in all_hands if h['opp_won_auction'] and h['our_award'] > 0)
opp_won_auction_total = sum(1 for h in all_hands if h['opp_won_auction'])
if opp_won_auction_total > 0:
    print(f"\n  When OPP wins auction:")
    print(f"    Hands: {opp_won_auction_total}")
    print(
        f"    We still win: {opp_won_auction_won} ({opp_won_auction_won/opp_won_auction_total*100:.1f}%)")
    print(
        f"    P&L: {auction_data['lost_pnl']:+d} ({auction_data['lost_pnl']/opp_won_auction_total:+.1f}/hand)")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 5: STREET-BY-STREET P&L
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 5: STREET-BY-STREET P&L (where hands end)")
print("="*80)

street_ending = defaultdict(
    lambda: {'count': 0, 'pnl': 0, 'we_fold': 0, 'opp_fold': 0, 'showdown': 0})

for h in all_hands:
    last_st = h['streets_seen'][-1]
    street_ending[last_st]['count'] += 1
    street_ending[last_st]['pnl'] += h['our_award']
    if h['we_fold']:
        street_ending[last_st]['we_fold'] += 1
    if h['opp_fold']:
        street_ending[last_st]['opp_fold'] += 1
    if h['showdown']:
        street_ending[last_st]['showdown'] += 1

for st in ['preflop', 'flop', 'turn', 'river']:
    d = street_ending[st]
    if d['count'] == 0:
        continue
    avg = d['pnl'] / d['count']
    print(f"\n  {st.upper()}:")
    print(
        f"    Hands ending: {d['count']}  ({d['count']/len(all_hands)*100:.1f}%)")
    print(f"    Total P&L: {d['pnl']:+d}  ({avg:+.2f}/hand)")
    print(
        f"    We fold: {d['we_fold']}  Opp fold: {d['opp_fold']}  Showdown: {d['showdown']}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 6: RIVER ANALYSIS (Critical leak area)
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 6: RIVER ANALYSIS (CRITICAL)")
print("="*80)

river_stats = {
    'we_call': {'count': 0, 'pnl': 0, 'won': 0, 'amounts': []},
    'we_fold': {'count': 0, 'pnl': 0},
    'we_bet': {'count': 0, 'pnl': 0, 'opp_folds': 0, 'opp_calls': 0, 'opp_raises': 0},
    'we_raise': {'count': 0, 'pnl': 0, 'won': 0},
    'we_check': {'count': 0, 'pnl': 0},
    'opp_raises_us': {'count': 0, 'pnl': 0, 'we_call': 0, 'we_fold': 0, 'we_call_pnl': 0},
    'by_position': {'SB': {'call_count': 0, 'call_pnl': 0, 'call_won': 0},
                    'BB': {'call_count': 0, 'call_pnl': 0, 'call_won': 0}},
    'by_pot_size': defaultdict(lambda: {'call_count': 0, 'call_pnl': 0, 'call_won': 0}),
}

for h in all_hands:
    if 'river' not in h['streets_seen']:
        continue
    our_river = [a for a in h['our_actions'] if a['street'] == 'river']
    opp_river = [a for a in h['opp_actions'] if a['street'] == 'river']
    pos = h.get('our_position', '??')

    for a in our_river:
        if a['action'] == 'calls':
            river_stats['we_call']['count'] += 1
            river_stats['we_call']['pnl'] += h['our_award']
            river_stats['we_call']['amounts'].append(a.get('amount', 0))
            if h['our_award'] > 0:
                river_stats['we_call']['won'] += 1
            if pos in ('SB', 'BB'):
                river_stats['by_position'][pos]['call_count'] += 1
                river_stats['by_position'][pos]['call_pnl'] += h['our_award']
                if h['our_award'] > 0:
                    river_stats['by_position'][pos]['call_won'] += 1
            # Pot size bucket
            total_actions = [a2 for a2 in h['actions_raw'] if a2['amount'] > 0]
            pot_est = sum(a2['amount'] for a2 in total_actions)
            if pot_est < 100:
                bucket = 'small(<100)'
            elif pot_est < 300:
                bucket = 'medium(100-300)'
            elif pot_est < 800:
                bucket = 'large(300-800)'
            else:
                bucket = 'huge(800+)'
            river_stats['by_pot_size'][bucket]['call_count'] += 1
            river_stats['by_pot_size'][bucket]['call_pnl'] += h['our_award']
            if h['our_award'] > 0:
                river_stats['by_pot_size'][bucket]['call_won'] += 1

        elif a['action'] == 'folds':
            river_stats['we_fold']['count'] += 1
            river_stats['we_fold']['pnl'] += h['our_award']

        elif a['action'] in ('bets',):
            river_stats['we_bet']['count'] += 1
            river_stats['we_bet']['pnl'] += h['our_award']
            # Did opponent fold, call, or raise?
            opp_after = [
                a2 for a2 in opp_river if opp_river.index(a2) > 0 or True]
            if h['opp_fold']:
                river_stats['we_bet']['opp_folds'] += 1
            elif any(a2['action'] == 'calls' for a2 in opp_river):
                river_stats['we_bet']['opp_calls'] += 1
            elif any(a2['action'] in ('raises to', 'raises') for a2 in opp_river):
                river_stats['we_bet']['opp_raises'] += 1

        elif a['action'] in ('raises to', 'raises'):
            river_stats['we_raise']['count'] += 1
            river_stats['we_raise']['pnl'] += h['our_award']
            if h['our_award'] > 0:
                river_stats['we_raise']['won'] += 1

        elif a['action'] == 'checks':
            river_stats['we_check']['count'] += 1
            river_stats['we_check']['pnl'] += h['our_award']

    # Track opponent river raises on us
    for i, a in enumerate(h['actions_raw']):
        if a['street'] == 'river' and a['who'] == 'opp' and a['action'] in ('raises to', 'raises'):
            river_stats['opp_raises_us']['count'] += 1
            river_stats['opp_raises_us']['pnl'] += h['our_award']
            # What did we do after?
            later = [a2 for a2 in h['actions_raw'][i+1:]
                     if a2['who'] == 'us' and a2['street'] == 'river']
            if later and later[0]['action'] == 'calls':
                river_stats['opp_raises_us']['we_call'] += 1
                river_stats['opp_raises_us']['we_call_pnl'] += h['our_award']
            elif later and later[0]['action'] == 'folds':
                river_stats['opp_raises_us']['we_fold'] += 1

print(
    f"  River hands total: {sum(1 for h in all_hands if 'river' in h['streets_seen'])}")

rc = river_stats['we_call']
if rc['count'] > 0:
    wr = rc['won']/rc['count']*100
    print(f"\n  We CALL on river: {rc['count']} times")
    print(
        f"    Win rate: {wr:.1f}%  P&L: {rc['pnl']:+d}  ({rc['pnl']/rc['count']:+.1f}/call)")

rf = river_stats['we_fold']
print(f"\n  We FOLD on river: {rf['count']} times  P&L: {rf['pnl']:+d}")

rb = river_stats['we_bet']
if rb['count'] > 0:
    print(
        f"\n  We BET on river: {rb['count']} times  P&L: {rb['pnl']:+d}  ({rb['pnl']/rb['count']:+.1f}/bet)")
    print(
        f"    Opp folds: {rb['opp_folds']}  Opp calls: {rb['opp_calls']}  Opp raises: {rb['opp_raises']}")
    if rb['opp_folds'] + rb['opp_calls'] + rb['opp_raises'] > 0:
        fold_pct = rb['opp_folds'] / \
            (rb['opp_folds'] + rb['opp_calls'] + rb['opp_raises']) * 100
        print(f"    Fold equity: {fold_pct:.1f}%")

rr = river_stats['we_raise']
if rr['count'] > 0:
    wr = rr['won']/rr['count']*100
    print(
        f"\n  We RAISE on river: {rr['count']} times  P&L: {rr['pnl']:+d}  WR: {wr:.1f}%")

ro = river_stats['opp_raises_us']
if ro['count'] > 0:
    print(f"\n  OPP RAISES us on river: {ro['count']} times")
    print(f"    We call: {ro['we_call']}  We fold: {ro['we_fold']}")
    if ro['we_call'] > 0:
        print(
            f"    Call P&L: {ro['we_call_pnl']:+d}  ({ro['we_call_pnl']/ro['we_call']:+.1f}/call)")

# River calls by position
print(f"\n  River CALLS by position:")
for pos in ['SB', 'BB']:
    d = river_stats['by_position'][pos]
    if d['call_count'] > 0:
        wr = d['call_won']/d['call_count']*100
        print(
            f"    {pos}: {d['call_count']} calls  P&L={d['call_pnl']:+d}  WR={wr:.1f}%  ({d['call_pnl']/d['call_count']:+.1f}/call)")

# River calls by pot size
print(f"\n  River CALLS by pot size:")
for bucket in ['small(<100)', 'medium(100-300)', 'large(300-800)', 'huge(800+)']:
    d = river_stats['by_pot_size'][bucket]
    if d['call_count'] > 0:
        wr = d['call_won']/d['call_count']*100
        print(
            f"    {bucket:20s}: {d['call_count']} calls  P&L={d['call_pnl']:+d}  WR={wr:.1f}%")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 7: SHOWDOWN ANALYSIS BY HAND CATEGORY
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 7: SHOWDOWN ANALYSIS BY HAND CATEGORY")
print("="*80)

sd_cats = defaultdict(lambda: {'count': 0, 'won': 0, 'pnl': 0})

for h in all_hands:
    if not h['showdown'] or not h['our_cards'] or not h['board']:
        continue
    cat = hand_category(h['our_cards'], h['board'])
    sd_cats[cat]['count'] += 1
    sd_cats[cat]['pnl'] += h['our_award']
    if h['our_award'] > 0:
        sd_cats[cat]['won'] += 1

print(f"  {'Category':<16} {'Count':>6} {'Won':>6} {'WR%':>6} {'P&L':>9} {'Avg':>8}")
print(f"  {'-'*55}")
total_sd = sum(v['count'] for v in sd_cats.values())
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'pair', 'two_pair',
            'trips', 'straight', 'flush', 'full_house', 'quads', 'straight_flush']:
    d = sd_cats[cat]
    if d['count'] == 0:
        continue
    wr = d['won']/d['count']*100
    avg = d['pnl']/d['count']
    print(
        f"  {cat:<16} {d['count']:>6} {d['won']:>6} {wr:>5.1f}% {d['pnl']:>+9d} {avg:>+8.1f}")
print(f"  {'TOTAL':<16} {total_sd:>6}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 8: OPPONENT TYPE ANALYSIS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 8: OPPONENT TYPE ANALYSIS")
print("="*80)

opp_profiles = {}
for m in all_matches:
    opp = m['opponent']
    hands = m['hands']
    nh = len(hands)
    vpip = pfr = agg_bets = agg_checks = 0
    for h in hands:
        opp_pf = [a for a in h['opp_actions'] if a['street'] == 'preflop']
        if any(a['action'] in ('calls', 'raises to', 'raises', 'bets') for a in opp_pf):
            vpip += 1
        if any(a['action'] in ('raises to', 'raises') for a in opp_pf):
            pfr += 1
        for a in h['opp_actions']:
            if a['action'] in ('bets', 'raises to', 'raises'):
                agg_bets += 1
            elif a['action'] == 'checks':
                agg_checks += 1

    vpip_pct = vpip / nh * 100 if nh > 0 else 0
    pfr_pct = pfr / nh * 100 if nh > 0 else 0
    af = agg_bets / max(agg_checks, 1)

    if vpip_pct > 65:
        opp_type = 'MANIAC'
    elif vpip_pct > 45:
        opp_type = 'LOOSE'
    elif vpip_pct > 30:
        opp_type = 'NORMAL'
    else:
        opp_type = 'TIGHT'

    opp_profiles[opp] = {
        'vpip': vpip_pct, 'pfr': pfr_pct, 'af': af, 'type': opp_type,
        'result': m['our_final'], 'sig': sigmoid(m['our_final'])
    }

# Group by type
type_results = defaultdict(lambda: {
                           'matches': 0, 'wins': 0, 'total_pnl': 0, 'sigmoid_total': 0, 'opponents': []})
for opp, p in opp_profiles.items():
    t = p['type']
    type_results[t]['matches'] += 1
    type_results[t]['total_pnl'] += p['result']
    type_results[t]['sigmoid_total'] += p['sig']
    type_results[t]['opponents'].append(opp)
    if p['result'] > 0:
        type_results[t]['wins'] += 1

print(f"  {'Type':<8} {'#':>3} {'W':>3} {'L':>3} {'WR%':>6} {'Raw P&L':>10} {'Avg Sig':>8}")
print(f"  {'-'*50}")
for t in ['TIGHT', 'NORMAL', 'LOOSE', 'MANIAC']:
    d = type_results[t]
    if d['matches'] == 0:
        continue
    wr = d['wins']/d['matches']*100
    avg_sig = d['sigmoid_total']/d['matches']
    print(f"  {t:<8} {d['matches']:>3} {d['wins']:>3} {d['matches']-d['wins']:>3} {wr:>5.1f}% {d['total_pnl']:>+10d} {avg_sig:>8.4f}")

# Per-opponent breakdown
print(f"\n  Per-opponent breakdown (sorted by our sigmoid):")
for opp, p in sorted(opp_profiles.items(), key=lambda x: x[1]['sig']):
    w = 'W' if p['result'] > 0 else 'L'
    print(
        f"    {w} vs {opp:25s}  VPIP={p['vpip']:.0f}% PFR={p['pfr']:.0f}% AF={p['af']:.1f} [{p['type']:6s}]  raw={p['result']:+7d}  sig={p['sig']:.4f}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 9: BIG POT ANALYSIS (>200 chips)
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 9: BIG POT ANALYSIS (award > Ã‚Â±200)")
print("="*80)

big_wins = []
big_losses = []

for h in all_hands:
    if abs(h['our_award']) > 200:
        entry = {
            'award': h['our_award'],
            'cards': h['our_cards'],
            'board': h['board'],
            'position': h.get('our_position', '??'),
            'streets': h['streets_seen'],
            'we_fold': h['we_fold'],
            'opp_fold': h['opp_fold'],
            'showdown': h['showdown'],
            'auction_won': h['we_won_auction'],
            'opp_auction_won': h['opp_won_auction'],
            'opp': h['_opponent'],
        }
        if h['our_award'] > 0:
            big_wins.append(entry)
        else:
            big_losses.append(entry)

print(
    f"  Big wins (>200):  {len(big_wins)}  Total: {sum(e['award'] for e in big_wins):+d}")
print(
    f"  Big losses (<-200): {len(big_losses)}  Total: {sum(e['award'] for e in big_losses):+d}")

# Categorize big pots
big_pot_patterns = defaultdict(lambda: {'count': 0, 'pnl': 0})
for entry in big_wins + big_losses:
    last_street = entry['streets'][-1]
    if entry['opp_fold']:
        pat = f"{last_street}_opp_fold"
    elif entry['we_fold']:
        pat = f"{last_street}_we_fold"
    elif entry['showdown']:
        pat = f"{last_street}_showdown"
    else:
        pat = f"{last_street}_other"
    big_pot_patterns[pat]['count'] += 1
    big_pot_patterns[pat]['pnl'] += entry['award']

print(f"\n  Big pot patterns:")
for pat, d in sorted(big_pot_patterns.items(), key=lambda x: x[1]['pnl']):
    print(f"    {pat:25s}: {d['count']:4d} hands  P&L={d['pnl']:+8d}")

# Top 15 biggest losses detail
print(f"\n  TOP 15 BIGGEST LOSSES:")
for entry in sorted(big_losses, key=lambda x: x['award'])[:15]:
    cat = hand_category(entry['cards'], entry['board']
                        ) if entry['cards'] and entry['board'] else 'unknown'
    action = 'folded' if entry['we_fold'] else (
        'showdown' if entry['showdown'] else 'other')
    print(f"    {entry['award']:+6d}  {' '.join(entry['cards']):6s} | {''.join(entry['board']):15s} | {cat:12s} | {action:10s} | {entry['streets'][-1]:8s} | vs {entry['opp']}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 10: THREE-STREET AGGRESSION / MULTI-STREET CALLING
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 10: MULTI-STREET CALLING LINES")
print("="*80)

call_streets_data = defaultdict(lambda: {'count': 0, 'pnl': 0, 'won': 0})

for h in all_hands:
    # Count streets where we called
    our_call_streets = set()
    for a in h['our_actions']:
        if a['action'] == 'calls':
            our_call_streets.add(a['street'])
    n_call_streets = len(our_call_streets)
    if n_call_streets >= 1:
        label = f"{n_call_streets}_street_call"
        call_streets_data[label]['count'] += 1
        call_streets_data[label]['pnl'] += h['our_award']
        if h['our_award'] > 0:
            call_streets_data[label]['won'] += 1

    # Also track call-call-call (3 street calling)
    if n_call_streets >= 3:
        cat = hand_category(h['our_cards'], h['board']
                            ) if h['our_cards'] and h['board'] else 'unknown'
        call_streets_data[f'3sc_{cat}']['count'] += 1
        call_streets_data[f'3sc_{cat}']['pnl'] += h['our_award']
        if h['our_award'] > 0:
            call_streets_data[f'3sc_{cat}']['won'] += 1

for label in ['1_street_call', '2_street_call', '3_street_call']:
    d = call_streets_data[label]
    if d['count'] > 0:
        wr = d['won']/d['count']*100
        print(
            f"  {label}: {d['count']} hands  P&L={d['pnl']:+d}  WR={wr:.1f}%  ({d['pnl']/d['count']:+.1f}/hand)")

# 3-street call breakdown by hand category
print(f"\n  3-street call-down by hand category:")
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips',
            'straight', 'flush', 'full_house']:
    d = call_streets_data[f'3sc_{cat}']
    if d['count'] > 0:
        wr = d['won']/d['count']*100
        print(
            f"    {cat:16s}: {d['count']:4d} hands  P&L={d['pnl']:+d}  WR={wr:.1f}%")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 11: BET SIZING ANALYSIS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 11: BET SIZING ANALYSIS")
print("="*80)

# Our bet sizes by street
our_sizing = defaultdict(list)
opp_sizing = defaultdict(list)

for h in all_hands:
    for a in h['our_actions']:
        if a['action'] in ('bets', 'raises to', 'raises') and a['amount'] > 0:
            our_sizing[a['street']].append(a['amount'])
    for a in h['opp_actions']:
        if a['action'] in ('bets', 'raises to', 'raises') and a['amount'] > 0:
            opp_sizing[a['street']].append(a['amount'])

print(f"  Our bet/raise sizing by street:")
for st in ['preflop', 'flop', 'turn', 'river']:
    if our_sizing[st]:
        sizes = our_sizing[st]
        avg = sum(sizes)/len(sizes)
        med = sorted(sizes)[len(sizes)//2]
        print(
            f"    {st:8s}: {len(sizes):5d} bets  avg={avg:.0f}  median={med}  min={min(sizes)}  max={max(sizes)}")

print(f"\n  Opponent bet/raise sizing by street:")
for st in ['preflop', 'flop', 'turn', 'river']:
    if opp_sizing[st]:
        sizes = opp_sizing[st]
        avg = sum(sizes)/len(sizes)
        med = sorted(sizes)[len(sizes)//2]
        print(
            f"    {st:8s}: {len(sizes):5d} bets  avg={avg:.0f}  median={med}  min={min(sizes)}  max={max(sizes)}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 12: FOLD EQUITY - HOW OFTEN OPPS FOLD TO US BY STREET
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 12: FOLD EQUITY BY STREET")
print("="*80)

fold_eq = defaultdict(
    lambda: {'bet_count': 0, 'fold_count': 0, 'pnl_when_fold': 0, 'pnl_when_call': 0})

for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'us' and a['action'] in ('bets', 'raises to', 'raises'):
            st = a['street']
            fold_eq[st]['bet_count'] += 1
            # Check if opp folds right after
            later_opp = [a2 for a2 in h['actions_raw']
                         [i+1:] if a2['who'] == 'opp']
            if later_opp and later_opp[0]['action'] == 'folds':
                fold_eq[st]['fold_count'] += 1
                fold_eq[st]['pnl_when_fold'] += h['our_award']
            else:
                fold_eq[st]['pnl_when_call'] += h['our_award']

for st in ['preflop', 'flop', 'turn', 'river']:
    d = fold_eq[st]
    if d['bet_count'] > 0:
        fp = d['fold_count']/d['bet_count']*100
        print(
            f"  {st:8s}: {d['bet_count']:5d} bets  Opp folds: {d['fold_count']:4d} ({fp:.1f}%)")
        print(
            f"           P&L when fold: {d['pnl_when_fold']:+d}  P&L when continue: {d['pnl_when_call']:+d}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 13: CHECK-RAISE ANALYSIS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 13: CHECK-RAISE ANALYSIS")
print("="*80)

cr_data = {'ours': defaultdict(lambda: {'count': 0, 'pnl': 0}),
           'theirs': defaultdict(lambda: {'count': 0, 'pnl': 0, 'we_fold': 0, 'we_call': 0})}

for h in all_hands:
    actions = h['actions_raw']
    for i in range(len(actions) - 2):
        # Pattern: check -> opp bet -> raise
        if (actions[i]['action'] == 'checks' and
            actions[i+1]['action'] in ('bets', 'raises to', 'raises') and
                actions[i+2]['action'] in ('raises to', 'raises')):

            st = actions[i]['street']
            if actions[i]['who'] == 'us' and actions[i+2]['who'] == 'us':
                # OUR check-raise
                cr_data['ours'][st]['count'] += 1
                cr_data['ours'][st]['pnl'] += h['our_award']
            elif actions[i]['who'] == 'opp' and actions[i+2]['who'] == 'opp':
                # THEIR check-raise
                cr_data['theirs'][st]['count'] += 1
                cr_data['theirs'][st]['pnl'] += h['our_award']
                # What did we do?
                later = [a for a in actions[i+3:] if a['who'] == 'us']
                if later:
                    if later[0]['action'] == 'folds':
                        cr_data['theirs'][st]['we_fold'] += 1
                    elif later[0]['action'] == 'calls':
                        cr_data['theirs'][st]['we_call'] += 1

print(f"  Our check-raises:")
for st in ['flop', 'turn', 'river']:
    d = cr_data['ours'][st]
    if d['count'] > 0:
        print(
            f"    {st}: {d['count']} times  P&L={d['pnl']:+d}  ({d['pnl']/d['count']:+.1f}/cr)")

print(f"\n  Opponent check-raises on us:")
for st in ['flop', 'turn', 'river']:
    d = cr_data['theirs'][st]
    if d['count'] > 0:
        print(
            f"    {st}: {d['count']} times  P&L={d['pnl']:+d}  We fold: {d['we_fold']}  We call: {d['we_call']}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 14: LOSS CONCENTRATION ANALYSIS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 14: LOSS CONCENTRATION & TILT ANALYSIS")
print("="*80)

# For each match, find the worst 5-hand stretch and the worst 20-hand stretch
print(f"  Worst stretches per match (variance/tilt detection):")
for m in sorted(all_matches, key=lambda x: x['our_final'])[:15]:
    hands = m['hands']
    awards = [h['our_award'] for h in hands]
    # Worst 20-hand window
    worst_20 = min(sum(awards[i:i+20]) for i in range(len(awards)-19)
                   ) if len(awards) >= 20 else sum(awards)
    worst_5 = min(sum(awards[i:i+5]) for i in range(len(awards)-4)
                  ) if len(awards) >= 5 else sum(awards)
    pct_from_worst5 = abs(
        worst_5) / max(abs(m['our_final']), 1) * 100 if m['our_final'] < 0 else 0
    w = 'W' if m['our_final'] > 0 else 'L'
    print(f"  {w} vs {m['opponent']:25s}  final={m['our_final']:+7d}  worst5={worst_5:+6d}  worst20={worst_20:+7d}  worst5/total={pct_from_worst5:.0f}%")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 15: OPPONENT BETTING PATTERN EXPLOITATION
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 15: HOW OPPONENTS EXPLOIT US")
print("="*80)

exploit_patterns = {
    'river_bluff_success': 0,
    'river_bluff_total': 0,
    'river_bluff_pnl': 0,
    'opp_3bet_count': 0,
    'opp_3bet_we_fold': 0,
    'opp_cbet_count': 0,
    'opp_cbet_we_fold': 0,
    'opp_double_barrel': 0,
    'opp_double_barrel_we_fold': 0,
    'opp_triple_barrel': 0,
    'opp_triple_barrel_we_fold': 0,
}

for h in all_hands:
    actions = h['actions_raw']

    # Opponent c-bet (opp raises PF, then bets flop)
    opp_pf_raise = any(a['who'] == 'opp' and a['action'] in (
        'raises to', 'raises') and a['street'] == 'preflop' for a in actions)
    opp_flop_bet = any(a['who'] == 'opp' and a['action'] in (
        'bets', 'raises to', 'raises') and a['street'] == 'flop' for a in actions)
    opp_turn_bet = any(a['who'] == 'opp' and a['action'] in (
        'bets', 'raises to', 'raises') and a['street'] == 'turn' for a in actions)
    opp_river_bet = any(a['who'] == 'opp' and a['action'] in (
        'bets', 'raises to', 'raises') and a['street'] == 'river' for a in actions)

    if opp_pf_raise and opp_flop_bet:
        exploit_patterns['opp_cbet_count'] += 1
        # Did we fold on flop?
        our_flop_fold = any(a['who'] == 'us' and a['action'] ==
                            'folds' and a['street'] == 'flop' for a in actions)
        if our_flop_fold:
            exploit_patterns['opp_cbet_we_fold'] += 1

    if opp_pf_raise and opp_flop_bet and opp_turn_bet:
        exploit_patterns['opp_double_barrel'] += 1
        our_turn_fold = any(a['who'] == 'us' and a['action'] ==
                            'folds' and a['street'] == 'turn' for a in actions)
        if our_turn_fold:
            exploit_patterns['opp_double_barrel_we_fold'] += 1

    if opp_pf_raise and opp_flop_bet and opp_turn_bet and opp_river_bet:
        exploit_patterns['opp_triple_barrel'] += 1
        our_river_fold = any(a['who'] == 'us' and a['action'] ==
                             'folds' and a['street'] == 'river' for a in actions)
        if our_river_fold:
            exploit_patterns['opp_triple_barrel_we_fold'] += 1

    # River bluffs: opp bets river and shows weak hand at showdown
    if h['showdown'] and h['opp_cards'] and h['board'] and 'river' in h['streets_seen']:
        opp_river_action = any(a['who'] == 'opp' and a['action'] in (
            'bets', 'raises to', 'raises') and a['street'] == 'river' for a in actions)
        if opp_river_action:
            opp_cat = hand_category(h['opp_cards'], h['board'])
            if opp_cat in ('high_card', 'low_pair'):
                exploit_patterns['river_bluff_total'] += 1
                exploit_patterns['river_bluff_pnl'] += h['our_award']
                if h['our_award'] < 0:
                    exploit_patterns['river_bluff_success'] += 1

if exploit_patterns['opp_cbet_count'] > 0:
    print(
        f"  Opp c-bet (raise PF + bet flop): {exploit_patterns['opp_cbet_count']}")
    print(
        f"    We fold to c-bet: {exploit_patterns['opp_cbet_we_fold']} ({exploit_patterns['opp_cbet_we_fold']/exploit_patterns['opp_cbet_count']*100:.1f}%)")

if exploit_patterns['opp_double_barrel'] > 0:
    print(f"  Opp double barrel: {exploit_patterns['opp_double_barrel']}")
    print(
        f"    We fold on turn: {exploit_patterns['opp_double_barrel_we_fold']} ({exploit_patterns['opp_double_barrel_we_fold']/exploit_patterns['opp_double_barrel']*100:.1f}%)")

if exploit_patterns['opp_triple_barrel'] > 0:
    print(f"  Opp triple barrel: {exploit_patterns['opp_triple_barrel']}")
    print(
        f"    We fold on river: {exploit_patterns['opp_triple_barrel_we_fold']} ({exploit_patterns['opp_triple_barrel_we_fold']/exploit_patterns['opp_triple_barrel']*100:.1f}%)")

if exploit_patterns['river_bluff_total'] > 0:
    print(f"\n  Opp river bluffs (bet river with high_card/low_pair at showdown):")
    print(f"    Total: {exploit_patterns['river_bluff_total']}")
    print(
        f"    Successful (we lose): {exploit_patterns['river_bluff_success']}")
    print(f"    P&L for us: {exploit_patterns['river_bluff_pnl']:+d}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 16: AGGRESSION FACTOR & INITIATIVE
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 16: AGGRESSION & INITIATIVE")
print("="*80)

our_agg = defaultdict(
    lambda: {'bets': 0, 'calls': 0, 'checks': 0, 'folds': 0, 'raises': 0})
opp_agg = defaultdict(
    lambda: {'bets': 0, 'calls': 0, 'checks': 0, 'folds': 0, 'raises': 0})

for h in all_hands:
    for a in h['our_actions']:
        st = a['street']
        if a['action'] in ('bets', 'raises to', 'raises'):
            our_agg[st]['bets'] += 1
        elif a['action'] == 'calls':
            our_agg[st]['calls'] += 1
        elif a['action'] == 'checks':
            our_agg[st]['checks'] += 1
        elif a['action'] == 'folds':
            our_agg[st]['folds'] += 1
    for a in h['opp_actions']:
        st = a['street']
        if a['action'] in ('bets', 'raises to', 'raises'):
            opp_agg[st]['bets'] += 1
        elif a['action'] == 'calls':
            opp_agg[st]['calls'] += 1
        elif a['action'] == 'checks':
            opp_agg[st]['checks'] += 1
        elif a['action'] == 'folds':
            opp_agg[st]['folds'] += 1

print(f"  {'Street':<10} {'Our Bets/R':>10} {'Our Calls':>10} {'Our Checks':>10} {'Our AF':>8} {'Opp AF':>8}")
for st in ['preflop', 'flop', 'turn', 'river']:
    ob = our_agg[st]['bets']
    oc = our_agg[st]['calls']
    och = our_agg[st]['checks']
    our_af = ob / max(oc + och, 1)
    oppb = opp_agg[st]['bets']
    oppc = opp_agg[st]['calls']
    oppch = opp_agg[st]['checks']
    opp_af = oppb / max(oppc + oppch, 1)
    print(f"  {st:<10} {ob:>10} {oc:>10} {och:>10} {our_af:>8.2f} {opp_af:>8.2f}")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 17: MISSED VALUE DETECTION (opp folds when we check)
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 17: MISSED VALUE / OVERFOLDING DETECTION")
print("="*80)

# Hands where we fold and had a decent hand
fold_with_hand = defaultdict(lambda: {'count': 0, 'pnl_lost': 0})

for h in all_hands:
    if h['we_fold'] and h['our_cards'] and h['board'] and len(h['board']) >= 3:
        cat = hand_category(h['our_cards'], h['board'])
        fold_with_hand[cat]['count'] += 1
        fold_with_hand[cat]['pnl_lost'] += h['our_award']

print(f"  Hands where we FOLD with a made hand:")
for cat in ['top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house', 'mid_pair']:
    d = fold_with_hand[cat]
    if d['count'] > 0:
        print(f"    {cat:16s}: {d['count']:4d} folds  P&L={d['pnl_lost']:+d}")

# Hands where we check river and win at showdown (missed bet?)
river_check_win = 0
river_check_win_pnl = 0
river_check_total = 0
for h in all_hands:
    if 'river' not in h['streets_seen']:
        continue
    our_river = [a for a in h['our_actions'] if a['street'] == 'river']
    if any(a['action'] == 'checks' for a in our_river) and not any(a['action'] in ('bets', 'raises to', 'raises') for a in our_river):
        river_check_total += 1
        if h['showdown'] and h['our_award'] > 0:
            river_check_win += 1
            river_check_win_pnl += h['our_award']

print(f"\n  River check-through (no bet):")
print(f"    Total: {river_check_total}")
print(
    f"    Won at showdown: {river_check_win} ({river_check_win/max(river_check_total, 1)*100:.1f}%)")
print(
    f"    P&L of those wins: {river_check_win_pnl:+d} (potential missed value)")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 18: HAND STRENGTH AT FOLD (are we over-folding good hands?)
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 18: HAND STRENGTH WHEN WE FOLD BY STREET")
print("="*80)

fold_by_street = defaultdict(lambda: defaultdict(int))

for h in all_hands:
    if h['we_fold']:
        fold_street = None
        for a in h['our_actions']:
            if a['action'] == 'folds':
                fold_street = a['street']
                break
        if fold_street and h['our_cards'] and h['board'] and len(h['board']) >= 3:
            cat = hand_category(h['our_cards'], h['board'])
            fold_by_street[fold_street][cat] += 1

for st in ['flop', 'turn', 'river']:
    if fold_by_street[st]:
        total = sum(fold_by_street[st].values())
        print(f"\n  Folds on {st.upper()} ({total} total):")
        for cat, count in sorted(fold_by_street[st].items(), key=lambda x: -x[1]):
            pct = count/total*100
            print(f"    {cat:16s}: {count:4d} ({pct:.1f}%)")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 19: TIMING / MOMENTUM ANALYSIS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 19: EARLY vs MIDDLE vs LATE GAME PERFORMANCE")
print("="*80)

phases = {'early(1-333)': {'pnl': 0, 'hands': 0},
          'middle(334-666)': {'pnl': 0, 'hands': 0},
          'late(667-1000)': {'pnl': 0, 'hands': 0}}

for h in all_hands:
    r = h.get('round', 500)
    if r <= 333:
        phase = 'early(1-333)'
    elif r <= 666:
        phase = 'middle(334-666)'
    else:
        phase = 'late(667-1000)'
    phases[phase]['pnl'] += h['our_award']
    phases[phase]['hands'] += 1

for phase, d in phases.items():
    if d['hands'] > 0:
        avg = d['pnl'] / d['hands']
        print(
            f"  {phase:20s}: {d['hands']:6d} hands  P&L={d['pnl']:+8d}  ({avg:+.2f}/hand)")


# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
# SECTION 20: SUMMARY & STRATEGIC RECOMMENDATIONS
# Ã¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢ÂÃ¢â€¢Â
print("\n" + "="*80)
print("SECTION 20: KEY METRICS SUMMARY")
print("="*80)

total_hands = len(all_hands)
total_matches = len(all_matches)
total_pnl = sum(m['our_final'] for m in all_matches)
showdown_hands = sum(1 for h in all_hands if h['showdown'])
showdown_wins = sum(
    1 for h in all_hands if h['showdown'] and h['our_award'] > 0)

print(f"  Matches: {total_matches}  ({wins}W-{losses}L)")
print(f"  Total Hands: {total_hands}")
print(f"  Avg Sigmoid: {avg_sig:.4f}")
print(f"  Raw P&L: {total_pnl:+d}  ({total_pnl/total_matches:+.0f}/match)")
print(f"  Showdown: {showdown_hands} ({showdown_hands/total_hands*100:.1f}%)  WR: {showdown_wins/max(showdown_hands, 1)*100:.1f}%")
print(
    f"  Went to river: {sum(1 for h in all_hands if 'river' in h['streets_seen'])} ({sum(1 for h in all_hands if 'river' in h['streets_seen'])/total_hands*100:.1f}%)")
print(
    f"  We fold: {sum(1 for h in all_hands if h['we_fold'])} ({sum(1 for h in all_hands if h['we_fold'])/total_hands*100:.1f}%)")
print(
    f"  Opp fold: {sum(1 for h in all_hands if h['opp_fold'])} ({sum(1 for h in all_hands if h['opp_fold'])/total_hands*100:.1f}%)")

print(f"\n{'='*80}")
print(f"ANALYSIS COMPLETE Ã¢â‚¬â€ {total_matches} matches, {total_hands} hands")
print(f"{'='*80}")


