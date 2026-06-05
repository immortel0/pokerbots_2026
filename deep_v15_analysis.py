"""
Deep supplementary analysis of V15 tournament logs.
Covers areas the standard analyzer misses:
  A) River calling by opp type (not just bet size)
  B) Multi-street escalation patterns
  C) Passive call-down line profitability 
  D) Are we overfolding anywhere? (missed value)
  E) Auction strategy by opp bid strength
  F) Position-specific street-level breakdown
  G) Our bluff detection (bets that go to SD with junk)
  H) Turn/river check-raise patterns
  I) Specific nemesis analysis (worst opponents)
  J) Where exactly do big losses happen — which streets
  K) Our river bets that get raised (and what we do)
  L) How often opp folds to our bet by our hand strength
"""
import os
import re
import glob
import sys
from collections import defaultdict, Counter

# Force flush on every print
import functools
print = functools.partial(print, flush=True)

LOG_DIR = r"C:\Users\harsh\Downloads\pokerbots_enginecode\v15_logs_extracted"
OUR_BOT = "Pocket_Aces_2"

card_rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7,
                 '8': 8, '9': 9, 'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}


def parse_card(s):
    s = s.strip()
    if len(s) == 2:
        return (card_rank_map.get(s[0], 0), s[1])
    elif len(s) == 3:
        return (10, s[2])
    return (0, '?')


def hand_category(hole, board):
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
    # Check straight
    sorted_unique = sorted(set(all_ranks))
    has_straight = False
    for i in range(len(sorted_unique)-4):
        if sorted_unique[i+4]-sorted_unique[i] == 4:
            has_straight = True
    # Ace-low straight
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
            action_record = {'who': 'us' if who == our_name else 'opp', 'action': action_type,
                             'amount': amount, 'street': current_hand['streets_seen'][-1]}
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
    if current_hand:
        hands.append(current_hand)
    if hands:
        last = hands[-1]
        our_final = (last['p1_bank'] if last['p1'] ==
                     OUR_BOT else last['p2_bank']) + last.get('our_award', 0)
    else:
        our_final = 0
    return {'opponent': opp_name, 'our_final': our_final, 'num_hands': len(hands), 'hands': hands, 'filepath': os.path.basename(filepath)}


# Parse
all_matches = []
files = sorted(glob.glob(os.path.join(LOG_DIR, "*.log")))
print(f"Found {len(files)} log files, parsing...")
for idx, fp in enumerate(files):
    result = parse_log(fp)
    if result:
        all_matches.append(result)
    if (idx+1) % 25 == 0:
        print(f"  Parsed {idx+1}/{len(files)}...")
print(f"Parsed {len(all_matches)} matches")

# Build opp profile per match
match_opp_profiles = {}
for m in all_matches:
    opp = m['opponent']
    hands = m['hands']
    nh = len(hands)
    vpip = 0
    pfr = 0
    folds = 0
    for h in hands:
        opp_pf = [a for a in h['opp_actions'] if a['street'] == 'preflop']
        if any(a['action'] in ('calls', 'raises to', 'raises', 'bets') for a in opp_pf):
            vpip += 1
        if any(a['action'] in ('raises to', 'raises') for a in opp_pf):
            pfr += 1
    v = vpip/max(nh, 1)
    p = pfr/max(nh, 1)
    if v > 0.70:
        tl = "LOOSE"
    elif v < 0.40:
        tl = "TIGHT"
    else:
        tl = "NORMAL"
    if p > 0.30:
        ta = "/AGG"
    elif p < 0.15:
        ta = "/PASSIVE"
    else:
        ta = "/MID"
    match_opp_profiles[m['filepath']] = {
        'vpip': v, 'pfr': p, 'type': tl+ta, 'name': opp}

all_hands = []
for m in all_matches:
    for h in m['hands']:
        h['_opponent'] = m['opponent']
        h['_match_result'] = 'W' if m['our_final'] > 0 else 'L'
        h['_opp_type'] = match_opp_profiles[m['filepath']]['type']
        h['_opp_vpip'] = match_opp_profiles[m['filepath']]['vpip']
        h['_opp_pfr'] = match_opp_profiles[m['filepath']]['pfr']
        all_hands.append(h)

n = len(all_hands)
print(f"Total hands: {n}\n")

# ═══════════════════════════════════════════════════════════════════
# A) RIVER CALLING BY OPPONENT TYPE
# ═══════════════════════════════════════════════════════════════════
print("="*90)
print("A) RIVER HUGE-BET (601+) CALLING BY OPPONENT TYPE")
print("="*90)
river_huge_by_type = defaultdict(
    lambda: {'calls': 0, 'wins': 0, 'profit': 0, 'folds': 0})
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'opp' and a['action'] in ('bets', 'raises to') and a['street'] == 'river' and a['amount'] > 600:
            our_resp = None
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'us':
                    our_resp = h['actions_raw'][j]
                    break
            if our_resp:
                tp = h['_opp_type']
                if our_resp['action'] == 'calls':
                    river_huge_by_type[tp]['calls'] += 1
                    river_huge_by_type[tp]['profit'] += h['our_award']
                    if h['our_award'] > 0:
                        river_huge_by_type[tp]['wins'] += 1
                elif our_resp['action'] == 'folds':
                    river_huge_by_type[tp]['folds'] += 1
            break

for tp in sorted(river_huge_by_type.keys(), key=lambda x: river_huge_by_type[x]['profit']):
    d = river_huge_by_type[tp]
    total = d['calls']+d['folds']
    wr = 100*d['wins']/max(d['calls'], 1)
    cr = 100*d['calls']/max(total, 1)
    avg = d['profit']/max(d['calls'], 1)
    print(
        f"  {tp:20s}  faced={total:4d}  call%={cr:4.0f}%  call_wins={d['wins']}/{d['calls']} ({wr:.0f}%)  avg/call={avg:+.0f}  total_profit={d['profit']:+d}")

# ═══════════════════════════════════════════════════════════════════
# B) MULTI-STREET ESCALATION — opp bets all 3 streets
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("B) OPP BETS ALL 3 STREETS (escalation)")
print("="*90)

escalation_hands = []
for h in all_hands:
    if 'river' not in h['streets_seen']:
        continue
    opp_bet_streets = set()
    opp_bet_sizes = {}
    for a in h['opp_actions']:
        if a['action'] in ('bets', 'raises to', 'raises') and a['street'] in ('flop', 'turn', 'river'):
            opp_bet_streets.add(a['street'])
            opp_bet_sizes[a['street']] = max(
                opp_bet_sizes.get(a['street'], 0), a['amount'])
    if len(opp_bet_streets) == 3:  # opp bet on all 3 streets
        # Did we call all 3?
        our_calls = set()
        for a in h['our_actions']:
            if a['action'] == 'calls' and a['street'] in ('flop', 'turn', 'river'):
                our_calls.add(a['street'])
        escalation_hands.append({
            'hand': h,
            'opp_sizes': opp_bet_sizes,
            'we_called_all': len(our_calls) == 3,
            'we_called_river': 'river' in our_calls,
            'increasing': opp_bet_sizes.get('turn', 0) > opp_bet_sizes.get('flop', 0) and opp_bet_sizes.get('river', 0) > opp_bet_sizes.get('turn', 0)
        })

total_esc = len(escalation_hands)
called_all = [e for e in escalation_hands if e['we_called_all']]
called_river = [e for e in escalation_hands if e['we_called_river']]
increasing_esc = [e for e in escalation_hands if e['increasing']]
inc_called_all = [e for e in increasing_esc if e['we_called_all']]

print(f"  Opp bet all 3 streets: {total_esc} hands")
print(
    f"  We called all 3:      {len(called_all)} ({100*len(called_all)/max(total_esc, 1):.0f}%)")
print(
    f"    Profit when we call all 3: {sum(e['hand']['our_award'] for e in called_all):+d}")
print(
    f"    Avg: {sum(e['hand']['our_award'] for e in called_all)/max(len(called_all), 1):.1f}")
print(
    f"    Wins: {sum(1 for e in called_all if e['hand']['our_award'] > 0)}/{len(called_all)}")
print(f"  With INCREASING sizing: {len(increasing_esc)}")
print(f"    We called all 3: {len(inc_called_all)}")
if inc_called_all:
    print(
        f"    Profit: {sum(e['hand']['our_award'] for e in inc_called_all):+d}")
    print(
        f"    Avg: {sum(e['hand']['our_award'] for e in inc_called_all)/max(len(inc_called_all), 1):.1f}")
    print(
        f"    Wins: {sum(1 for e in inc_called_all if e['hand']['our_award'] > 0)}/{len(inc_called_all)}")

# What hands do we call down with and lose?
calldown_losses = [e for e in called_all if e['hand']['our_award']
                   < 0 and e['hand']['our_cards'] and e['hand']['board']]
calldown_cats = Counter(hand_category(
    e['hand']['our_cards'], e['hand']['board']) for e in calldown_losses)
print(f"\n  When we call all 3 and LOSE ({len(calldown_losses)} hands):")
for cat, cnt in calldown_cats.most_common():
    print(f"    {cat:15s}: {cnt}")

# ═══════════════════════════════════════════════════════════════════
# C) PASSIVE CALL-DOWN LINE — we only call postflop, never bet
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("C) PASSIVE CALL-DOWN LINE ANALYSIS")
print("="*90)

passive_lines = []
for h in all_hands:
    postflop_our = [a for a in h['our_actions'] if a['street'] != 'preflop']
    if not postflop_our:
        continue
    has_call = any(a['action'] == 'calls' for a in postflop_our)
    only_passive = all(a['action'] in ('calls', 'checks')
                       for a in postflop_our)
    if only_passive and has_call:
        passive_lines.append(h)

passive_total = sum(h['our_award'] for h in passive_lines)
passive_wins = sum(1 for h in passive_lines if h['our_award'] > 0)
print(f"  Hands where we only check/call postflop: {len(passive_lines)}")
print(
    f"  Total profit: {passive_total:+d}  Avg: {passive_total/max(len(passive_lines), 1):.1f}")
print(f"  Wins: {passive_wins}/{len(passive_lines)} ({100*passive_wins/max(len(passive_lines), 1):.0f}%)")

# By number of calls
for nc in [1, 2, 3]:
    subset = [h for h in passive_lines if sum(
        1 for a in h['our_actions'] if a['street'] != 'preflop' and a['action'] == 'calls') == nc]
    if not subset:
        continue
    prof = sum(h['our_award'] for h in subset)
    wins = sum(1 for h in subset if h['our_award'] > 0)
    print(f"  {nc} call(s): {len(subset)} hands, profit={prof:+d}, avg={prof/max(len(subset), 1):.1f}, wins={wins}/{len(subset)}")

# ═══════════════════════════════════════════════════════════════════
# D) ARE WE OVERFOLDING? (Opp bluff profit)
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("D) OVERFOLDING CHECK — OPP BETTING SUCCESS")
print("="*90)

# How often does opp bet and we fold, by street
opp_bet_results = defaultdict(
    lambda: {'total': 0, 'we_fold': 0, 'we_call': 0, 'we_raise': 0})
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'opp' and a['action'] in ('bets', 'raises to', 'raises') and a['street'] != 'preflop':
            opp_bet_results[a['street']]['total'] += 1
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'us':
                    resp = h['actions_raw'][j]['action']
                    if resp == 'folds':
                        opp_bet_results[a['street']]['we_fold'] += 1
                    elif resp == 'calls':
                        opp_bet_results[a['street']]['we_call'] += 1
                    elif resp in ('raises to', 'raises'):
                        opp_bet_results[a['street']]['we_raise'] += 1
                    break
            break  # only first opp bet per street per hand to avoid double-counting

print(f"  When OPP bets/raises on each street, our response:")
for street in ['flop', 'turn', 'river']:
    d = opp_bet_results[street]
    if d['total'] == 0:
        continue
    print(
        f"  {street.capitalize():6s}: total={d['total']:5d}  fold={100*d['we_fold']/d['total']:.1f}%  call={100*d['we_call']/d['total']:.1f}%  raise={100*d['we_raise']/d['total']:.1f}%")

# How often do THEY fold to OUR bets
our_bet_results = defaultdict(
    lambda: {'total': 0, 'opp_fold': 0, 'opp_call': 0, 'opp_raise': 0})
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'us' and a['action'] in ('bets', 'raises to', 'raises') and a['street'] != 'preflop':
            our_bet_results[a['street']]['total'] += 1
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'opp':
                    resp = h['actions_raw'][j]['action']
                    if resp == 'folds':
                        our_bet_results[a['street']]['opp_fold'] += 1
                    elif resp == 'calls':
                        our_bet_results[a['street']]['opp_call'] += 1
                    elif resp in ('raises to', 'raises'):
                        our_bet_results[a['street']]['opp_raise'] += 1
                    break
            break

print(f"\n  When WE bet/raise on each street, OPP response:")
for street in ['flop', 'turn', 'river']:
    d = our_bet_results[street]
    if d['total'] == 0:
        continue
    print(
        f"  {street.capitalize():6s}: total={d['total']:5d}  fold={100*d['opp_fold']/d['total']:.1f}%  call={100*d['opp_call']/d['total']:.1f}%  raise={100*d['opp_raise']/d['total']:.1f}%")

# Opp auto-profit from our folds: if we fold > 50% on a street, opp profits from any two cards
print(f"\n  Our fold rate to bets: Flop={100*opp_bet_results['flop']['we_fold']/max(opp_bet_results['flop']['total'], 1):.1f}%  Turn={100*opp_bet_results['turn']['we_fold']/max(opp_bet_results['turn']['total'], 1):.1f}%  River={100*opp_bet_results['river']['we_fold']/max(opp_bet_results['river']['total'], 1):.1f}%")
print(f"  (If fold% > 67%: opp profits from any-two-cards pot-sized bluffing)")

# ═══════════════════════════════════════════════════════════════════
# E) AUCTION DEEP DIVE — bid ROI by bid range
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("E) AUCTION ROI BY OUR BID SIZE")
print("="*90)

bid_buckets = [(1, 30, '1-30'), (31, 60, '31-60'), (61, 100,
                                                    '61-100'), (101, 200, '101-200'), (201, 9999, '201+')]
for lo, hi, label in bid_buckets:
    subset = [h for h in all_hands if h['we_won_auction']
              and lo <= h['our_auction_bid'] <= hi]
    if not subset:
        continue
    profit = sum(h['our_award'] for h in subset)
    spend = sum(h['our_auction_bid'] for h in subset)
    avg_profit = profit/len(subset)
    roi = 100*profit/max(spend, 1)
    print(f"  Bid {label:8s}: {len(subset):5d} won, spent={spend:+8d}, profit={profit:+8d}, avg/hand={avg_profit:+6.1f}, ROI={roi:+.1f}%")

# OPP won auction impact by their bid size
print(f"\n  When OPP wins auction by their bid size:")
for lo, hi, label in [(1, 30, '1-30'), (31, 60, '31-60'), (61, 100, '61-100'), (101, 300, '101-300'), (301, 9999, '301+')]:
    subset = [h for h in all_hands if h['opp_won_auction']
              and lo <= h['opp_auction_bid'] <= hi]
    if not subset:
        continue
    profit = sum(h['our_award'] for h in subset)
    print(
        f"  Opp bid {label:8s}: {len(subset):5d} times, our profit={profit:+8d}, avg={profit/len(subset):+.1f}")

# ═══════════════════════════════════════════════════════════════════
# F) POSITION-SPECIFIC STREET BREAKDOWN
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("F) POSITION + STREET PROFIT BREAKDOWN")
print("="*90)

for pos in ['SB', 'BB']:
    pos_hands = [h for h in all_hands if h['our_position'] == pos]
    print(f"\n  === {pos} ({len(pos_hands)} hands) ===")
    # Preflop fold
    pf_fold = [h for h in pos_hands if any(
        a['action'] == 'folds' and a['street'] == 'preflop' for a in h['our_actions'])]
    pf_other_count = len(pos_hands) - len(pf_fold)
    print(
        f"  PF fold: {len(pf_fold)} hands, profit={sum(h['our_award'] for h in pf_fold):+d}")

    # Saw flop
    saw_flop = [h for h in pos_hands if 'flop' in h['streets_seen']]
    saw_turn = [h for h in pos_hands if 'turn' in h['streets_seen']]
    saw_river = [h for h in pos_hands if 'river' in h['streets_seen']]

    for street_name, street_hands in [('Flop', saw_flop), ('Turn', saw_turn), ('River', saw_river)]:
        if not street_hands:
            continue
        st_lower = street_name.lower()
        # Ended on this street
        ended_here = [h for h in street_hands if h['streets_seen'][-1] == st_lower or
                      (h['we_fold'] and any(a['street'] == st_lower and a['action'] == 'folds' for a in h['our_actions'])) or
                      (h['opp_fold'] and any(a['street'] == st_lower and a['action'] == 'folds' for a in h['opp_actions']))]
        profit_here = sum(h['our_award'] for h in street_hands)
        print(
            f"  Saw {street_name}: {len(street_hands)} hands, profit={profit_here:+d}, avg={profit_here/len(street_hands):.1f}")

# ═══════════════════════════════════════════════════════════════════
# G) OUR RIVER BETS THAT GET RAISED
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("G) OUR RIVER BETS THAT GET RAISED BY OPP")
print("="*90)

river_bet_raised = []
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'us' and a['action'] in ('bets', 'raises to') and a['street'] == 'river':
            our_bet_size = a['amount']
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'opp' and h['actions_raw'][j]['action'] in ('raises to', 'raises'):
                    opp_raise_size = h['actions_raw'][j]['amount']
                    # Did we call?
                    our_resp = None
                    for k in range(j+1, len(h['actions_raw'])):
                        if h['actions_raw'][k]['who'] == 'us':
                            our_resp = h['actions_raw'][k]
                            break
                    river_bet_raised.append({
                        'hand': h,
                        'our_bet': our_bet_size,
                        'opp_raise': opp_raise_size,
                        'ratio': opp_raise_size/max(our_bet_size, 1),
                        'we_called': our_resp and our_resp['action'] == 'calls',
                        'we_folded': our_resp and our_resp['action'] == 'folds',
                    })
                break
            break

print(f"  Total times our river bet got raised: {len(river_bet_raised)}")
called = [r for r in river_bet_raised if r['we_called']]
folded = [r for r in river_bet_raised if r['we_folded']]
print(f"  We called: {len(called)}")
if called:
    profit = sum(r['hand']['our_award'] for r in called)
    wins = sum(1 for r in called if r['hand']['our_award'] > 0)
    print(
        f"    Profit: {profit:+d}  Avg: {profit/len(called):.1f}  Wins: {wins}/{len(called)} ({100*wins/len(called):.0f}%)")
print(f"  We folded: {len(folded)}")

# By raise multiplier
for lo, hi, label in [(1, 2, '1-2x'), (2, 4, '2-4x'), (4, 8, '4-8x'), (8, 999, '8x+')]:
    subset = [r for r in called if lo <= r['ratio'] < hi]
    if not subset:
        continue
    prof = sum(r['hand']['our_award'] for r in subset)
    wins = sum(1 for r in subset if r['hand']['our_award'] > 0)
    print(f"  Raise {label}: {len(subset)} calls, profit={prof:+d}, avg={prof/len(subset):.1f}, wins={wins}/{len(subset)}")

# What hands do we call raises with?
if called:
    call_cats = Counter()
    for r in called:
        h = r['hand']
        if h['our_cards'] and h['board']:
            call_cats[hand_category(h['our_cards'], h['board'])] += 1
    print(f"\n  Hand categories when we CALL a river raise:")
    for cat, cnt in call_cats.most_common():
        # profit for this cat
        cat_profit = sum(r['hand']['our_award'] for r in called if r['hand']['our_cards'] and r['hand']
                         ['board'] and hand_category(r['hand']['our_cards'], r['hand']['board']) == cat)
        print(f"    {cat:15s}: {cnt:4d} calls  profit={cat_profit:+d}")

# ═══════════════════════════════════════════════════════════════════
# H) NEMESIS ANALYSIS — worst 10 opponents detailed breakdown
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("H) NEMESIS ANALYSIS — OUR WORST OPPONENTS")
print("="*90)

opp_totals = defaultdict(
    lambda: {'profit': 0, 'hands': 0, 'matches': 0, 'match_wins': 0})
for m in all_matches:
    opp_totals[m['opponent']]['matches'] += 1
    if m['our_final'] > 0:
        opp_totals[m['opponent']]['match_wins'] += 1
    for h in m['hands']:
        opp_totals[m['opponent']]['profit'] += h['our_award']
        opp_totals[m['opponent']]['hands'] += 1

worst_opps = sorted(opp_totals.items(), key=lambda x: x[1]['profit'])[:10]
for opp, st in worst_opps:
    opp_hands = [h for h in all_hands if h['_opponent'] == opp]
    sd_hands = [h for h in opp_hands if h['showdown']]
    sd_wins = sum(1 for h in sd_hands if h['our_award'] > 0)
    big_losses = [h for h in opp_hands if h['our_award'] < -400]
    big_wins = [h for h in opp_hands if h['our_award'] > 400]

    # How do we lose? Fold/showdown
    fold_loss = sum(h['our_award']
                    for h in opp_hands if h['we_fold'] and h['our_award'] < 0)
    sd_loss = sum(h['our_award']
                  for h in opp_hands if h['showdown'] and h['our_award'] < 0)
    opp_fold_gain = sum(h['our_award']
                        for h in opp_hands if h['opp_fold'] and h['our_award'] > 0)

    print(
        f"\n  vs {opp} ({st['profit']:+d}, {st['matches']}M/{st['match_wins']}W, type={opp_hands[0]['_opp_type']}):")
    print(
        f"    SD WR: {sd_wins}/{len(sd_hands)} ({100*sd_wins/max(len(sd_hands), 1):.0f}%)")
    print(
        f"    Fold losses: {fold_loss:+d}  SD losses: {sd_loss:+d}  Opp fold gains: {opp_fold_gain:+d}")
    print(
        f"    Big losses (>400): {len(big_losses)} ({sum(h['our_award'] for h in big_losses):+d})")
    print(
        f"    Big wins (>400): {len(big_wins)} ({sum(h['our_award'] for h in big_wins):+d})")

# ═══════════════════════════════════════════════════════════════════
# I) PREFLOP ALL-IN ANALYSIS — detailed
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("I) PREFLOP ALL-IN CALLING ANALYSIS")
print("="*90)

pf_allin_calls = []
for h in all_hands:
    opp_pf = [a for a in h['opp_actions'] if a['street'] == 'preflop']
    our_pf = [a for a in h['our_actions'] if a['street'] == 'preflop']
    # Check if opp shoved (raise >= 2000)
    opp_shoved = any(a['action'] in ('raises to', 'raises')
                     and a['amount'] >= 2000 for a in opp_pf)
    if opp_shoved:
        we_called = any(a['action'] == 'calls' for a in our_pf)
        we_folded = any(a['action'] == 'folds' for a in our_pf)
        if we_called:
            pf_allin_calls.append({'hand': h, 'result': 'call'})
        elif we_folded:
            pf_allin_calls.append({'hand': h, 'result': 'fold'})

calls_only = [p for p in pf_allin_calls if p['result'] == 'call']
folds_only = [p for p in pf_allin_calls if p['result'] == 'fold']
print(f"  Opp shoved preflop: {len(pf_allin_calls)} times")
print(f"  We called: {len(calls_only)}  We folded: {len(folds_only)}")
if calls_only:
    profit = sum(p['hand']['our_award'] for p in calls_only)
    wins = sum(1 for p in calls_only if p['hand']['our_award'] > 0)
    print(
        f"  Call profit: {profit:+d}  Avg: {profit/len(calls_only):.1f}  Wins: {wins}/{len(calls_only)} ({100*wins/len(calls_only):.0f}%)")

# By opp type
pf_shove_by_type = defaultdict(
    lambda: {'calls': 0, 'wins': 0, 'profit': 0, 'folds': 0})
for p in pf_allin_calls:
    tp = p['hand']['_opp_type']
    if p['result'] == 'call':
        pf_shove_by_type[tp]['calls'] += 1
        pf_shove_by_type[tp]['profit'] += p['hand']['our_award']
        if p['hand']['our_award'] > 0:
            pf_shove_by_type[tp]['wins'] += 1
    else:
        pf_shove_by_type[tp]['folds'] += 1

print(f"\n  PF shove response by opp type:")
for tp in sorted(pf_shove_by_type.keys(), key=lambda x: pf_shove_by_type[x]['profit']):
    d = pf_shove_by_type[tp]
    total = d['calls']+d['folds']
    print(
        f"    {tp:20s}  faced={total:4d}  called={d['calls']:3d}  wins={d['wins']}/{d['calls']}  profit={d['profit']:+d}")

# Show our hole cards when we call and lose
print(f"\n  Our hole cards when we CALL a PF shove and LOSE:")
call_losses = [p for p in calls_only if p['hand']['our_award'] < 0]
for p in sorted(call_losses, key=lambda x: x['hand']['our_award'])[:20]:
    h = p['hand']
    print(f"    {h['our_award']:+6d} vs {h['_opponent'][:20]:20s} type={h['_opp_type']:15s}  us={h['our_cards']}  opp={h['opp_cards']}  board={h['board']}")

# ═══════════════════════════════════════════════════════════════════
# J) OUR TWO-PAIR AT SHOWDOWN — biggest volume loser
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("J) TWO-PAIR SHOWDOWN DEEP DIVE (our biggest SD category)")
print("="*90)

tp_showdowns = [h for h in all_hands if h['showdown'] and h['our_cards']
                and h['board'] and hand_category(h['our_cards'], h['board']) == 'two_pair']
tp_wins = [h for h in tp_showdowns if h['our_award'] > 0]
tp_losses = [h for h in tp_showdowns if h['our_award'] < 0]
print(f"  Two-pair showdowns: {len(tp_showdowns)}")
print(f"  Wins: {len(tp_wins)} ({sum(h['our_award'] for h in tp_wins):+d})")
print(
    f"  Losses: {len(tp_losses)} ({sum(h['our_award'] for h in tp_losses):+d})")

# What beats us?
opp_cats_vs_tp = Counter()
for h in tp_losses:
    if h['opp_cards'] and h['board']:
        opp_cats_vs_tp[hand_category(h['opp_cards'], h['board'])] += 1
print(f"\n  What beats our two-pair at showdown:")
for cat, cnt in opp_cats_vs_tp.most_common():
    print(f"    {cat:15s}: {cnt}")

# ═══════════════════════════════════════════════════════════════════
# K) FLOP CHECK-RAISE EFFECTIVENESS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("K) CHECK-RAISE ANALYSIS")
print("="*90)

# Opp check-raises us
opp_cr = []
our_cr = []
for h in all_hands:
    for street in ['flop', 'turn', 'river']:
        actions_on_street = [(a['who'], a['action'], a['amount'])
                             for a in h['actions_raw'] if a['street'] == street]
        # Opp checks, we bet, opp raises
        for i in range(len(actions_on_street)-2):
            if actions_on_street[i][0] == 'opp' and actions_on_street[i][1] == 'checks':
                if actions_on_street[i+1][0] == 'us' and actions_on_street[i+1][1] in ('bets', 'raises to'):
                    if actions_on_street[i+2][0] == 'opp' and actions_on_street[i+2][1] in ('raises to', 'raises'):
                        opp_cr.append(
                            {'hand': h, 'street': street, 'raise_size': actions_on_street[i+2][2]})
        # We check, opp bets, we raise
        for i in range(len(actions_on_street)-2):
            if actions_on_street[i][0] == 'us' and actions_on_street[i][1] == 'checks':
                if actions_on_street[i+1][0] == 'opp' and actions_on_street[i+1][1] in ('bets', 'raises to'):
                    if actions_on_street[i+2][0] == 'us' and actions_on_street[i+2][1] in ('raises to', 'raises'):
                        our_cr.append({'hand': h, 'street': street})

print(f"  Opp check-raised us: {len(opp_cr)} times")
if opp_cr:
    cr_profit = sum(r['hand']['our_award'] for r in opp_cr)
    cr_by_street = Counter(r['street'] for r in opp_cr)
    print(
        f"    Our profit vs opp check-raises: {cr_profit:+d}  avg={cr_profit/len(opp_cr):.1f}")
    print(f"    By street: {dict(cr_by_street)}")
print(f"  WE check-raised: {len(our_cr)} times")
if our_cr:
    our_cr_profit = sum(r['hand']['our_award'] for r in our_cr)
    our_cr_by_street = Counter(r['street'] for r in our_cr)
    print(
        f"    Our profit: {our_cr_profit:+d}  avg={our_cr_profit/len(our_cr):.1f}")
    print(f"    By street: {dict(our_cr_by_street)}")

# ═══════════════════════════════════════════════════════════════════
# L) LOSS TIMING — early vs late in match
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("L) LOSS TIMING — EARLY vs LATE IN MATCH")
print("="*90)

early = [h for h in all_hands if h['round'] <= 250]
mid = [h for h in all_hands if 251 <= h['round'] <= 750]
late = [h for h in all_hands if h['round'] > 750]
for label, subset in [("R1-250 (early)", early), ("R251-750 (mid)", mid), ("R751-1000 (late)", late)]:
    profit = sum(h['our_award'] for h in subset)
    print(f"  {label:20s}: {len(subset):5d} hands, profit={profit:+8d}, avg={profit/max(len(subset), 1):.2f}")

# ═══════════════════════════════════════════════════════════════════
# M) LOW-PAIR/HIGH-CARD — HOW ARE WE REACHING SHOWDOWN?
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("M) LOW-PAIR/HIGH-CARD SHOWDOWN PATH — HOW DO WE GET THERE?")
print("="*90)

junk_sd = [h for h in all_hands if h['showdown'] and h['our_cards'] and h['board']
           and hand_category(h['our_cards'], h['board']) in ('low_pair', 'high_card')]
junk_sd_losses = [h for h in junk_sd if h['our_award'] < 0]

# How did we get to showdown with junk?
initiated_by_us = 0  # we bet at some point
passive_to_sd = 0  # we only checked/called
for h in junk_sd_losses:
    postflop = [a for a in h['our_actions'] if a['street'] != 'preflop']
    if any(a['action'] in ('bets', 'raises to', 'raises') for a in postflop):
        initiated_by_us += 1
    else:
        passive_to_sd += 1

print(f"  Low-pair/high-card showdown losses: {len(junk_sd_losses)}")
print(
    f"  We bet/raised postflop (active): {initiated_by_us} ({100*initiated_by_us/max(len(junk_sd_losses), 1):.0f}%)")
print(
    f"  Only checked/called (passive):    {passive_to_sd} ({100*passive_to_sd/max(len(junk_sd_losses), 1):.0f}%)")

# What bet sizes are we calling with low_pair on the river?
lp_river_calls = []
for h in junk_sd_losses:
    if hand_category(h['our_cards'], h['board']) == 'low_pair':
        for i, a in enumerate(h['actions_raw']):
            if a['street'] == 'river' and a['who'] == 'opp' and a['action'] in ('bets', 'raises to'):
                for j in range(i+1, len(h['actions_raw'])):
                    if h['actions_raw'][j]['who'] == 'us' and h['actions_raw'][j]['action'] == 'calls':
                        lp_river_calls.append(a['amount'])
                        break
                break

if lp_river_calls:
    print(
        f"\n  River bet sizes we called with low_pair and lost ({len(lp_river_calls)} calls):")
    for lo, hi, label in [(1, 100, '1-100'), (101, 300, '101-300'), (301, 600, '301-600'), (601, 9999, '601+')]:
        cnt = sum(1 for x in lp_river_calls if lo <= x <= hi)
        if cnt:
            print(f"    {label}: {cnt}")

print("\n\nDone.")
