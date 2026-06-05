"""
Secondary deep analysis: focused on the biggest leaks discovered.
1. River raise calling detail — what kind of two-pair are we hero-calling with?
2. BB river detail — why is BB river so bad?
3. Three-street call-down: opp bet sizes when we lose
4. Our river bet sizing when it gets raised
5. Opponent aggression that kills us (which opps raise our river bets?)
6. Auction bid cap analysis
7. River calling with/without auction info
"""
import os
import re
import glob
from collections import defaultdict, Counter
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


def two_pair_quality(hole, board):
    """Return 'top', 'bottom', or 'mid' two pair based on board"""
    all_ranks = [parse_card(c)[0] for c in hole] + \
        [parse_card(c)[0] for c in board]
    rank_counts = Counter(all_ranks)
    pair_ranks = sorted(
        [r for r, c in rank_counts.items() if c >= 2], reverse=True)
    board_ranks = sorted([parse_card(c)[0] for c in board], reverse=True)
    hole_ranks = sorted([parse_card(c)[0] for c in hole], reverse=True)
    if len(pair_ranks) < 2:
        return "unknown"
    top2 = pair_ranks[:2]
    # Check if both pairs involve our hole cards
    board_rank_set = set(board_ranks)
    hole_rank_set = set(hole_ranks)
    # If our top pair rank >= board top rank, it's strong
    if top2[0] >= board_ranks[0]:
        return "top_two"
    elif top2[1] >= board_ranks[0]:
        return "mid_two"
    else:
        return "bottom_two"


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
                'our_actions': [], 'opp_actions': [], 'actions_raw': [],
                'streets_seen': ['preflop'],
                'our_award': 0, 'we_fold': False, 'opp_fold': False, 'showdown': False,
                'our_auction_bid': 0, 'opp_auction_bid': 0,
                'we_won_auction': False, 'opp_won_auction': False,
                'revealed_card': None, 'our_position': None,
                'pot_by_street': defaultdict(int),
            }
            continue
        if not current_hand:
            continue
        our_name = OUR_BOT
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
    return {'opponent': opp_name, 'hands': hands, 'filepath': os.path.basename(filepath)}


# Parse
all_matches = []
files = sorted(glob.glob(os.path.join(LOG_DIR, "*.log")))
print(f"Parsing {len(files)} files...")
for idx, fp in enumerate(files):
    result = parse_log(fp)
    if result:
        all_matches.append(result)
    if (idx+1) % 50 == 0:
        print(f"  {idx+1}/{len(files)}...")
print(f"Done: {len(all_matches)} matches\n")

# Build opponent profiles
match_opp_profiles = {}
for m in all_matches:
    hands = m['hands']
    nh = len(hands)
    vpip = pfr = 0
    for h in hands:
        opp_pf = [a for a in h['opp_actions'] if a['street'] == 'preflop']
        if any(a['action'] in ('calls', 'raises to', 'raises', 'bets') for a in opp_pf):
            vpip += 1
        if any(a['action'] in ('raises to', 'raises') for a in opp_pf):
            pfr += 1
    v = vpip/max(nh, 1)
    p = pfr/max(nh, 1)
    tl = "LOOSE" if v > 0.70 else ("TIGHT" if v < 0.40 else "NORMAL")
    ta = "/AGG" if p > 0.30 else ("/PASSIVE" if p < 0.15 else "/MID")
    match_opp_profiles[m['filepath']] = {
        'vpip': v, 'pfr': p, 'type': tl+ta, 'name': m['opponent']}

all_hands = []
for m in all_matches:
    for h in m['hands']:
        h['_opponent'] = m['opponent']
        h['_opp_type'] = match_opp_profiles[m['filepath']]['type']
        h['_filepath'] = m['filepath']
        all_hands.append(h)

# ═══════════════════════════════════════════════════════════════════
# 1) RIVER RAISE CALLING — TWO-PAIR QUALITY
# ═══════════════════════════════════════════════════════════════════
print("="*90)
print("1) RIVER RAISE CALLING — TWO-PAIR QUALITY BREAKDOWN")
print("="*90)

for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'us' and a['action'] in ('bets', 'raises to') and a['street'] == 'river':
            our_bet = a['amount']
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'opp' and h['actions_raw'][j]['action'] in ('raises to', 'raises'):
                    opp_raise = h['actions_raw'][j]['amount']
                    # Did we call?
                    for k in range(j+1, len(h['actions_raw'])):
                        if h['actions_raw'][k]['who'] == 'us' and h['actions_raw'][k]['action'] == 'calls':
                            if h['our_cards'] and h['board'] and hand_category(h['our_cards'], h['board']) == 'two_pair':
                                q = two_pair_quality(
                                    h['our_cards'], h['board'])
                                h.setdefault('_tp_raise_call', []).append({
                                    'quality': q,
                                    'our_bet': our_bet,
                                    'opp_raise': opp_raise,
                                    'award': h['our_award'],
                                    'opp_type': h['_opp_type'],
                                })
                            break
                    break
            break

tp_raise_calls = []
for h in all_hands:
    tp_raise_calls.extend(h.get('_tp_raise_call', []))

for q in ['top_two', 'mid_two', 'bottom_two', 'unknown']:
    subset = [r for r in tp_raise_calls if r['quality'] == q]
    if not subset:
        continue
    wins = sum(1 for r in subset if r['award'] > 0)
    profit = sum(r['award'] for r in subset)
    print(f"  {q:12s}: {len(subset):4d} calls, wins={wins}/{len(subset)} ({100*wins/max(len(subset), 1):.0f}%), profit={profit:+d}")

# ═══════════════════════════════════════════════════════════════════
# 2) BB RIVER DETAIL — what exactly happens?
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("2) BB RIVER DETAIL")
print("="*90)

bb_river = [h for h in all_hands if h['our_position']
            == 'BB' and 'river' in h['streets_seen']]
print(f"  BB hands reaching river: {len(bb_river)}")

# Did we bet or face a bet?
bb_riv_we_bet = []
bb_riv_opp_bet = []
bb_riv_check_check = []
for h in bb_river:
    riv_actions = [a for a in h['actions_raw'] if a['street'] == 'river']
    we_bet = any(a['who'] == 'us' and a['action'] in (
        'bets', 'raises to') for a in riv_actions)
    opp_bet = any(a['who'] == 'opp' and a['action'] in (
        'bets', 'raises to') for a in riv_actions)
    if we_bet:
        bb_riv_we_bet.append(h)
    elif opp_bet:
        bb_riv_opp_bet.append(h)
    else:
        bb_riv_check_check.append(h)

print(
    f"  We bet on river: {len(bb_riv_we_bet)}, profit={sum(h['our_award'] for h in bb_riv_we_bet):+d}, avg={sum(h['our_award'] for h in bb_riv_we_bet)/max(len(bb_riv_we_bet), 1):.1f}")
print(
    f"  Opp bet (not us): {len(bb_riv_opp_bet)}, profit={sum(h['our_award'] for h in bb_riv_opp_bet):+d}, avg={sum(h['our_award'] for h in bb_riv_opp_bet)/max(len(bb_riv_opp_bet), 1):.1f}")
print(
    f"  Check-check: {len(bb_riv_check_check)}, profit={sum(h['our_award'] for h in bb_riv_check_check):+d}")

# When opp bets on BB river and we call — what are our hands?
bb_riv_call = []
for h in bb_riv_opp_bet:
    riv_actions = [a for a in h['actions_raw'] if a['street'] == 'river']
    for i, a in enumerate(riv_actions):
        if a['who'] == 'opp' and a['action'] in ('bets', 'raises to'):
            for j in range(i+1, len(riv_actions)):
                if riv_actions[j]['who'] == 'us':
                    if riv_actions[j]['action'] == 'calls':
                        cat = hand_category(
                            h['our_cards'], h['board']) if h['our_cards'] and h['board'] else 'unknown'
                        bb_riv_call.append(
                            {'hand': h, 'opp_bet': a['amount'], 'cat': cat})
                    break
            break

print(f"\n  BB river calls facing opp bet: {len(bb_riv_call)}")
cat_stats = defaultdict(lambda: {'n': 0, 'profit': 0, 'wins': 0})
for c in bb_riv_call:
    cat_stats[c['cat']]['n'] += 1
    cat_stats[c['cat']]['profit'] += c['hand']['our_award']
    if c['hand']['our_award'] > 0:
        cat_stats[c['cat']]['wins'] += 1
for cat in sorted(cat_stats.keys(), key=lambda x: cat_stats[x]['profit']):
    d = cat_stats[cat]
    print(
        f"    {cat:15s}: {d['n']:4d} calls, wins={d['wins']}/{d['n']} ({100*d['wins']/max(d['n'], 1):.0f}%), profit={d['profit']:+d}")

# ═══════════════════════════════════════════════════════════════════
# 3) THREE-STREET CALL-DOWN: OPP BET SIZING WHEN WE LOSE
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("3) THREE-STREET CALL-DOWN LOSSES — OPP BET SIZES & OUR HANDS")
print("="*90)

for h in all_hands:
    if 'river' not in h['streets_seen']:
        continue
    opp_bets = {}
    our_calls = set()
    for a in h['opp_actions']:
        if a['action'] in ('bets', 'raises to') and a['street'] in ('flop', 'turn', 'river'):
            opp_bets[a['street']] = max(
                opp_bets.get(a['street'], 0), a['amount'])
    for a in h['our_actions']:
        if a['action'] == 'calls' and a['street'] in ('flop', 'turn', 'river'):
            our_calls.add(a['street'])
    if len(opp_bets) == 3 and len(our_calls) == 3:
        increasing = opp_bets.get('turn', 0) > opp_bets.get(
            'flop', 0) and opp_bets.get('river', 0) > opp_bets.get('turn', 0)
        h['_3street_calldown'] = {
            'opp_bets': opp_bets, 'increasing': increasing}

calldowns_3 = [(h, h['_3street_calldown'])
               for h in all_hands if '_3street_calldown' in h]
losses_3 = [(h, d) for h, d in calldowns_3 if h['our_award'] < 0]
wins_3 = [(h, d) for h, d in calldowns_3 if h['our_award'] > 0]

print(f"  3-street call-downs: {len(calldowns_3)}")
print(f"  Wins: {len(wins_3)} ({sum(h['our_award'] for h, _ in wins_3):+d})")
print(
    f"  Losses: {len(losses_3)} ({sum(h['our_award'] for h, _ in losses_3):+d})")

# Our hand category in losses
loss_cats = Counter(hand_category(h['our_cards'], h['board'])
                    if h['our_cards'] and h['board'] else 'unknown' for h, _ in losses_3)
print(f"\n  Our hand when we LOSE 3-street calldown:")
for cat, cnt in loss_cats.most_common():
    prof = sum(h['our_award'] for h, _ in losses_3 if h['our_cards']
               and h['board'] and hand_category(h['our_cards'], h['board']) == cat)
    print(f"    {cat:15s}: {cnt:4d} ({prof:+d})")

# River bet size ranges when we lose
riv_sizes_loss = [d['opp_bets']['river'] for h, d in losses_3]
for lo, hi, label in [(1, 200, '1-200'), (201, 500, '201-500'), (501, 1000, '501-1000'), (1001, 9999, '1001+')]:
    cnt = sum(1 for x in riv_sizes_loss if lo <= x <= hi)
    if cnt:
        print(f"  River bet when we lose (3-street): {label}: {cnt}")

# ═══════════════════════════════════════════════════════════════════
# 4) OUR RIVER BET SIZE WHEN IT GETS RAISED — are we sizing tells?
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("4) OUR RIVER BET SIZE WHEN RAISED vs NOT RAISED")
print("="*90)

riv_bet_raised = []
riv_bet_not_raised = []
for h in all_hands:
    riv_actions = [a for a in h['actions_raw'] if a['street'] == 'river']
    for i, a in enumerate(riv_actions):
        if a['who'] == 'us' and a['action'] in ('bets',):
            was_raised = any(riv_actions[j]['who'] == 'opp' and riv_actions[j]['action'] in (
                'raises to', 'raises') for j in range(i+1, len(riv_actions)))
            if was_raised:
                riv_bet_raised.append(a['amount'])
            else:
                riv_bet_not_raised.append(a['amount'])
            break

print(f"  Our river bets that GOT raised: {len(riv_bet_raised)}")
if riv_bet_raised:
    print(f"    Avg size: {sum(riv_bet_raised)/len(riv_bet_raised):.0f}")
    for lo, hi, label in [(1, 100, '1-100'), (101, 300, '101-300'), (301, 600, '301-600'), (601, 9999, '601+')]:
        cnt = sum(1 for x in riv_bet_raised if lo <= x <= hi)
        if cnt:
            print(f"    {label}: {cnt} ({100*cnt/len(riv_bet_raised):.0f}%)")

print(f"\n  Our river bets NOT raised: {len(riv_bet_not_raised)}")
if riv_bet_not_raised:
    print(
        f"    Avg size: {sum(riv_bet_not_raised)/len(riv_bet_not_raised):.0f}")
    for lo, hi, label in [(1, 100, '1-100'), (101, 300, '101-300'), (301, 600, '301-600'), (601, 9999, '601+')]:
        cnt = sum(1 for x in riv_bet_not_raised if lo <= x <= hi)
        if cnt:
            print(f"    {label}: {cnt} ({100*cnt/len(riv_bet_not_raised):.0f}%)")

# ═══════════════════════════════════════════════════════════════════
# 5) RIVER CALLING — with vs without auction info
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("5) RIVER CALLING PERFORMANCE — AUCTION WINNER")
print("="*90)

riv_calls = {'we_won': {'calls': 0, 'wins': 0, 'profit': 0}, 'opp_won': {
    'calls': 0, 'wins': 0, 'profit': 0}, 'nobody': {'calls': 0, 'wins': 0, 'profit': 0}}
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'opp' and a['action'] in ('bets', 'raises to') and a['street'] == 'river':
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'us' and h['actions_raw'][j]['action'] == 'calls':
                    key = 'we_won' if h['we_won_auction'] else (
                        'opp_won' if h['opp_won_auction'] else 'nobody')
                    riv_calls[key]['calls'] += 1
                    riv_calls[key]['profit'] += h['our_award']
                    if h['our_award'] > 0:
                        riv_calls[key]['wins'] += 1
                    break
            break

for key in ['we_won', 'opp_won', 'nobody']:
    d = riv_calls[key]
    if d['calls'] == 0:
        continue
    print(f"  {key:10s}: {d['calls']:4d} calls, wins={d['wins']}/{d['calls']} ({100*d['wins']/max(d['calls'], 1):.0f}%), profit={d['profit']:+d}, avg={d['profit']/d['calls']:.0f}")

# ═══════════════════════════════════════════════════════════════════
# 6) WHICH OPPONENTS RAISE OUR RIVER BETS MOST?
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("6) OPPONENTS WHO RAISE OUR RIVER BETS MOST")
print("="*90)

opp_riv_raise = defaultdict(lambda: {'raises': 0, 'profit': 0})
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'us' and a['action'] in ('bets',) and a['street'] == 'river':
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'opp' and h['actions_raw'][j]['action'] in ('raises to', 'raises'):
                    opp_riv_raise[h['_opponent']]['raises'] += 1
                    opp_riv_raise[h['_opponent']]['profit'] += h['our_award']
                break
            break

for opp in sorted(opp_riv_raise.keys(), key=lambda x: opp_riv_raise[x]['raises'], reverse=True)[:15]:
    d = opp_riv_raise[opp]
    tp = [h['_opp_type'] for h in all_hands if h['_opponent'] == opp][0]
    print(
        f"  {opp:25s} ({tp:16s}): {d['raises']:3d} raises, our profit={d['profit']:+d}")

# ═══════════════════════════════════════════════════════════════════
# 7) FOLD TO C-BET DETAIL — are some sizes more profitable?
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("7) OUR C-BET SIZE vs FOLD RATE")
print("="*90)

cbet_sizes = defaultdict(lambda: {'total': 0, 'opp_fold': 0, 'profit': 0})
for h in all_hands:
    # We raised preflop
    our_pf = [a for a in h['our_actions'] if a['street'] == 'preflop']
    we_raised_pf = any(a['action'] in ('raises to', 'raises') for a in our_pf)
    if not we_raised_pf:
        continue
    if 'flop' not in h['streets_seen']:
        continue
    # First flop action is our bet?
    flop_actions = [a for a in h['actions_raw'] if a['street'] == 'flop']
    for a in flop_actions:
        if a['who'] == 'us' and a['action'] == 'bets':
            bet_size = a['amount']
            bucket = '1-60' if bet_size <= 60 else (
                '61-120' if bet_size <= 120 else ('121-200' if bet_size <= 200 else '201+'))
            cbet_sizes[bucket]['total'] += 1
            # Did opp fold?
            idx_in_raw = h['actions_raw'].index(a)
            for k in range(idx_in_raw+1, len(h['actions_raw'])):
                if h['actions_raw'][k]['who'] == 'opp':
                    if h['actions_raw'][k]['action'] == 'folds':
                        cbet_sizes[bucket]['opp_fold'] += 1
                    break
            cbet_sizes[bucket]['profit'] += h['our_award']
            break

for bucket in ['1-60', '61-120', '121-200', '201+']:
    d = cbet_sizes[bucket]
    if d['total'] == 0:
        continue
    print(
        f"  C-bet {bucket:8s}: {d['total']:5d} times, fold={100*d['opp_fold']/d['total']:.1f}%, profit={d['profit']:+d}")

# ═══════════════════════════════════════════════════════════════════
# 8) TURN FACING BET AFTER FLOP CALL — performance
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("8) TURN FACING BET AFTER WE CALLED FLOP BET")
print("="*90)

turn_after_flop_call = {'fold': 0, 'fold_profit': 0, 'call': 0,
                        'call_profit': 0, 'call_wins': 0, 'raise': 0, 'raise_profit': 0}
for h in all_hands:
    if 'turn' not in h['streets_seen']:
        continue
    # Did we call a flop bet?
    flop_our = [a for a in h['our_actions'] if a['street'] == 'flop']
    called_flop = any(a['action'] == 'calls' for a in flop_our)
    if not called_flop:
        continue
    # Did opp bet on turn?
    turn_actions = [a for a in h['actions_raw'] if a['street'] == 'turn']
    for i, a in enumerate(turn_actions):
        if a['who'] == 'opp' and a['action'] in ('bets', 'raises to'):
            # What did we do?
            for j in range(i+1, len(turn_actions)):
                if turn_actions[j]['who'] == 'us':
                    resp = turn_actions[j]['action']
                    if resp == 'folds':
                        turn_after_flop_call['fold'] += 1
                        turn_after_flop_call['fold_profit'] += h['our_award']
                    elif resp == 'calls':
                        turn_after_flop_call['call'] += 1
                        turn_after_flop_call['call_profit'] += h['our_award']
                        if h['our_award'] > 0:
                            turn_after_flop_call['call_wins'] += 1
                    elif resp in ('raises to', 'raises'):
                        turn_after_flop_call['raise'] += 1
                        turn_after_flop_call['raise_profit'] += h['our_award']
                    break
            break

t = turn_after_flop_call
total = t['fold']+t['call']+t['raise']
print(f"  Turn facing bet after calling flop: {total}")
print(
    f"  Fold: {t['fold']} ({100*t['fold']/max(total, 1):.0f}%), profit={t['fold_profit']:+d}")
print(f"  Call: {t['call']} ({100*t['call']/max(total, 1):.0f}%), profit={t['call_profit']:+d}, wins={t['call_wins']}/{t['call']}")
print(
    f"  Raise: {t['raise']} ({100*t['raise']/max(total, 1):.0f}%), profit={t['raise_profit']:+d}")

print("\n\nDone.")
