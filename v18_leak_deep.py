"""
Targeted V17 leak analysis â€” re-uses the proven parser from deep_v16_analysis.py.
Focuses on the 5 biggest remaining profit sources.
"""
import os
import re
import glob
import math
from collections import defaultdict, Counter
import functools
print = functools.partial(print, flush=True)

LOG_DIR = r"C:\Users\harsh\Downloads\pokerbots_enginecode\v18_logs_extracted"
OUR_BOT = "Pocket_Aces_2"
SIGMOID_K, SIGMOID_NORM = 4.0, 50_000
card_rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7,
                 '8': 8, '9': 9, 'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}


def sigmoid(b): return 1.0/(1.0+math.exp(-SIGMOID_K*b/SIGMOID_NORM))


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
        hole_ranks = [parse_card(c)[0] for c in hole]
        board_ranks = sorted([parse_card(c)[0] for c in board], reverse=True)
        pair_rank = None
        for r in hole_ranks:
            if r in board_ranks:
                pair_rank = r
                break
        if pair_rank is None:
            pair_rank = hole_ranks[0]
        if board_ranks and pair_rank >= board_ranks[0]:
            return "top_pair"
        elif len(board_ranks) > 1 and pair_rank >= board_ranks[1]:
            return "mid_pair"
        else:
            return "low_pair"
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
    if current_hand:
        hands.append(current_hand)
    total = sum(h['our_award'] for h in hands)
    return {'opponent': opp_name, 'our_final': total, 'num_hands': len(hands), 'hands': hands}


# Parse all
all_matches = []
files = sorted(glob.glob(os.path.join(LOG_DIR, "*.log")))
print(f"Parsing {len(files)} log files...")
for fp in files:
    result = parse_log(fp)
    if result:
        all_matches.append(result)
print(f"Parsed {len(all_matches)} matches successfully")

all_hands = []
for m in all_matches:
    for h in m['hands']:
        h['_opp'] = m['opponent']
        all_hands.append(h)
print(f"Total hands: {len(all_hands)}\n")


def opp_bet_streets(h):
    return set(a['street'] for a in h['opp_actions'] if a['action'] in ('raises to', 'bets', 'raises'))


def our_call_streets(h):
    return set(a['street'] for a in h['our_actions'] if a['action'] == 'calls')


def last_street(h):
    return h['streets_seen'][-1]


def we_folded_on(h, street):
    return any(a['action'] == 'folds' and a['street'] == street for a in h['our_actions'])


def opp_last_bet_amt(h, street):
    amt = 0
    for a in h['opp_actions']:
        if a['action'] in ('raises to', 'bets', 'raises') and a['street'] == street:
            amt = a['amount']
    return amt


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("="*80)
print("ANALYSIS 1: 2-STREET CALLING LINE DEEP DIVE")
print("="*80)

two_street = []
for h in all_hands:
    cs = our_call_streets(h)
    if len(cs) == 2:
        cat = hand_category(h['our_cards'], h['board']) if h['our_cards'] and len(
            h['board']) >= 3 else 'unknown'
        two_street.append((h, cat, cs))

print(f"\n  Total 2-street call hands: {len(two_street)}")
total_pl = sum(h['our_award'] for h, _, _ in two_street)
wins = sum(1 for h, _, _ in two_street if h['our_award'] > 0)
print(
    f"  Total P&L: {total_pl:+d}  WR: {wins}/{len(two_street)} ({100*wins/max(1, len(two_street)):.1f}%)")

combos = Counter()
combo_pl = defaultdict(int)
for h, cat, cs in two_street:
    combo = '+'.join(sorted(cs))
    combos[combo] += 1
    combo_pl[combo] += h['our_award']
print("\n  By street combination:")
for combo, cnt in combos.most_common():
    pl = combo_pl[combo]
    print(
        f"    {combo:25s}: {cnt:4d} hands  P&L={pl:+8d}  ({pl/max(1, cnt):+.1f}/hand)")

cat_stats = defaultdict(lambda: [0, 0, 0])
for h, cat, cs in two_street:
    cat_stats[cat][0] += 1
    cat_stats[cat][1] += h['our_award']
    if h['our_award'] > 0:
        cat_stats[cat][2] += 1
print("\n  By hand category:")
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house', 'quads']:
    if cat in cat_stats:
        cnt, pl, w = cat_stats[cat]
        print(
            f"    {cat:16s}: {cnt:4d}  P&L={pl:+8d}  WR={100*w/max(1, cnt):.1f}%  ({pl/max(1, cnt):+.1f}/hand)")

# Worst combos
print("\n  Worst combos by streets+category:")
combo_cat = defaultdict(lambda: [0, 0])
for h, cat, cs in two_street:
    key = ('+'.join(sorted(cs)), cat)
    combo_cat[key][0] += 1
    combo_cat[key][1] += h['our_award']
for (combo, cat), (cnt, pl) in sorted(combo_cat.items(), key=lambda x: x[1][1])[:15]:
    print(
        f"    {combo:25s} {cat:16s}: {cnt:4d}  P&L={pl:+8d}  ({pl/max(1, cnt):+.1f}/hand)")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 2: RIVER STRONG-HAND FOLDS")
print("="*80)

river_folds = []
for h in all_hands:
    if not h['our_cards'] or len(h['board']) < 5:
        continue
    if not we_folded_on(h, 'river'):
        continue
    cat = hand_category(h['our_cards'], h['board'])
    if cat in ('trips', 'straight', 'flush', 'full_house', 'quads', 'straight_flush'):
        obs = opp_bet_streets(h)
        opp_amt = opp_last_bet_amt(h, 'river')
        river_folds.append((h, cat, opp_amt, len(obs)))

print(f"\n  River folds with strong+ hands: {len(river_folds)}")
by_cat = defaultdict(list)
for h, cat, bet, n in river_folds:
    by_cat[cat].append((h, bet, n))

for cat in ['trips', 'straight', 'flush', 'full_house', 'quads']:
    entries = by_cat.get(cat, [])
    if not entries:
        continue
    print(f"\n  {cat.upper()} ({len(entries)} folds):")
    barrels = Counter(e[2] for e in entries)
    print(f"    By opp barrel count: {dict(barrels)}")
    for h, bet, ns in sorted(entries, key=lambda x: -x[1])[:10]:
        cards = ' '.join(h['our_cards'])
        board = ' '.join(h['board'])
        print(
            f"      {cards:6s} | {board:20s} | opp_river_bet={bet:5d} | barrels={ns} | vs {h['_opp']}")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 3: LOSS PATTERN ANALYSIS")
print("="*80)

losses = [(m['opponent'], m['our_final'], sigmoid(m['our_final']), m['hands'])
          for m in all_matches if m['our_final'] < 0]
losses.sort(key=lambda x: x[1])

for opp, raw, sig, hands in losses:
    street_pl = defaultdict(int)
    big_pots_lost = 0
    river_folds_cnt = 0
    river_calls_cnt = 0
    river_call_wins = 0
    for h in hands:
        ls = last_street(h)
        street_pl[ls] += h['our_award']
        if h['our_award'] < -500:
            big_pots_lost += 1
        if we_folded_on(h, 'river'):
            river_folds_cnt += 1
        for a in h['our_actions']:
            if a['action'] == 'calls' and a['street'] == 'river':
                river_calls_cnt += 1
                if h['our_award'] > 0:
                    river_call_wins += 1

    opp_vpip = sum(1 for h in hands
                   for a in h['opp_actions'][:1]
                   if a['action'] in ('calls', 'raises to', 'bets', 'raises'))
    opp_pfr = sum(1 for h in hands
                  for a in h['opp_actions'][:1]
                  if a['action'] in ('raises to', 'bets', 'raises'))

    print(f"\n  vs {opp:25s}  raw={raw:+7d}  sig={sig:.3f}")
    print(
        f"    VPIP~{100*opp_vpip/max(1, len(hands)):.0f}%  PFR~{100*opp_pfr/max(1, len(hands)):.0f}%")
    print(f"    P&L: PF={street_pl.get('preflop', 0):+6d} F={street_pl.get('flop', 0):+6d} T={street_pl.get('turn', 0):+6d} R={street_pl.get('river', 0):+6d}")
    print(
        f"    Big pots lost(>500): {big_pots_lost}  River: folds={river_folds_cnt} calls={river_calls_cnt} wins={river_call_wins}")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 4: RIVER CHECK-THROUGHS (missed value)")
print("="*80)

river_checks_won = defaultdict(lambda: [0, 0])
river_checks_lost = defaultdict(lambda: [0, 0])
total_checks = 0
for h in all_hands:
    if not h['our_cards'] or len(h['board']) < 5:
        continue
    if last_street(h) != 'river':
        continue
    our_river_acts = [a for a in h['our_actions'] if a['street'] == 'river']
    if our_river_acts and our_river_acts[-1]['action'] == 'checks':
        total_checks += 1
        cat = hand_category(h['our_cards'], h['board'])
        if h['our_award'] > 0:
            river_checks_won[cat][0] += 1
            river_checks_won[cat][1] += h['our_award']
        elif h['our_award'] < 0:
            river_checks_lost[cat][0] += 1
            river_checks_lost[cat][1] += h['our_award']

print(f"\n  River check-throughs total: {total_checks}")
total_won = sum(v[0] for v in river_checks_won.values())
total_won_pl = sum(v[1] for v in river_checks_won.values())
print(f"  Won: {total_won}  P&L: {total_won_pl:+d}")

print("\n  Won check-throughs by hand (MISSED VALUE):")
for cat in ['full_house', 'flush', 'straight', 'trips', 'two_pair', 'top_pair', 'mid_pair', 'low_pair', 'high_card']:
    if cat in river_checks_won:
        cnt, pl = river_checks_won[cat]
        print(
            f"    {cat:16s}: {cnt:4d}  P&L={pl:+8d}  avg_missed={pl/max(1, cnt):+.0f}")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 5: OUR RIVER BET OUTCOMES")
print("="*80)

river_bets = []
for h in all_hands:
    if not h['our_cards'] or len(h['board']) < 5:
        continue
    for a in h['our_actions']:
        if a['action'] in ('raises to', 'bets', 'raises') and a['street'] == 'river':
            found = False
            opp_resp = None
            for ar in h['actions_raw']:
                if found and ar['who'] == 'opp' and ar['street'] == 'river':
                    opp_resp = ar['action']
                    break
                if ar['who'] == 'us' and ar['action'] in ('raises to', 'bets', 'raises') and ar['street'] == 'river':
                    found = True
            cat = hand_category(h['our_cards'], h['board'])
            river_bets.append((h, cat, a['amount'], opp_resp))
            break

print(f"\n  Total river bets by us: {len(river_bets)}")
opp_folds = sum(1 for _, _, _, r in river_bets if r == 'folds')
opp_calls = sum(1 for _, _, _, r in river_bets if r == 'calls')
opp_raises = sum(1 for _, _, _, r in river_bets if r and 'raises' in r)
print(f"  Opp folds: {opp_folds} ({100*opp_folds/max(1, len(river_bets)):.1f}%)  calls: {opp_calls}  raises: {opp_raises}")

fold_pl = sum(h['our_award'] for h, _, _, r in river_bets if r == 'folds')
call_pl = sum(h['our_award'] for h, _, _, r in river_bets if r == 'calls')
print(f"  P&L when fold: {fold_pl:+d}  P&L when call: {call_pl:+d}")

print("\n  When opp CALLS, by our hand:")
call_by_cat = defaultdict(lambda: [0, 0, 0])
for h, cat, amt, resp in river_bets:
    if resp == 'calls':
        call_by_cat[cat][0] += 1
        call_by_cat[cat][1] += h['our_award']
        if h['our_award'] > 0:
            call_by_cat[cat][2] += 1
for cat in ['full_house', 'flush', 'straight', 'trips', 'two_pair', 'top_pair', 'mid_pair', 'low_pair', 'high_card']:
    if cat in call_by_cat:
        cnt, pl, w = call_by_cat[cat]
        print(
            f"    {cat:16s}: {cnt:4d}  P&L={pl:+8d}  WR={100*w/max(1, cnt):.1f}%")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 6: OPP TRIPLE-BARREL ANALYSIS")
print("="*80)

triple = []
for h in all_hands:
    obs = opp_bet_streets(h)
    if obs >= {'flop', 'turn', 'river'}:
        our_river_act = None
        for a in h['our_actions']:
            if a['street'] == 'river':
                our_river_act = a['action']
                break
        cat = hand_category(h['our_cards'], h['board']) if h['our_cards'] and len(
            h['board']) >= 3 else 'unknown'
        triple.append((h, our_river_act, cat))

print(f"\n  Opp triple-barrel hands: {len(triple)}")
tb_fold = sum(1 for _, r, _ in triple if r == 'folds')
tb_call = sum(1 for _, r, _ in triple if r == 'calls')
tb_raise = sum(1 for _, r, _ in triple if r and r.startswith('raises'))
print(
    f"  We fold: {tb_fold} ({100*tb_fold/max(1, len(triple)):.1f}%)  call: {tb_call}  raise: {tb_raise}")
print(
    f"  P&L when fold: {sum(h['our_award'] for h, r, _ in triple if r == 'folds'):+d}")
print(
    f"  P&L when call: {sum(h['our_award'] for h, r, _ in triple if r == 'calls'):+d}")

print("\n  When we FOLD triple barrel:")
fold_cats = Counter(cat for _, r, cat in triple if r == 'folds')
for cat, cnt in fold_cats.most_common():
    print(f"    {cat:16s}: {cnt}")

print("\n  When we CALL triple barrel:")
call_cats = defaultdict(lambda: [0, 0, 0])
for h, r, cat in triple:
    if r == 'calls':
        call_cats[cat][0] += 1
        call_cats[cat][1] += h['our_award']
        if h['our_award'] > 0:
            call_cats[cat][2] += 1
for cat, (cnt, pl, w) in sorted(call_cats.items(), key=lambda x: -x[1][0]):
    print(f"    {cat:16s}: {cnt:3d}  P&L={pl:+8d}  WR={100*w/max(1, cnt):.1f}%")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 7: POT COMMITMENT FOLDS")
print("="*80)

commit_folds = []
for h in all_hands:
    if not h['we_fold']:
        continue
    invested = 0
    fold_street = None
    for a in h['our_actions']:
        if a['action'] == 'calls':
            invested += a['amount']
        elif a['action'] in ('raises to', 'bets', 'raises'):
            invested += a['amount']
        elif a['action'] == 'folds':
            fold_street = a['street']
    if invested > 200 and fold_street:
        cat = hand_category(h['our_cards'], h['board']) if h['our_cards'] and len(
            h['board']) >= 3 else 'unknown'
        commit_folds.append((h, invested, fold_street, cat))

print(f"\n  Folds after investing >200: {len(commit_folds)}")
total_dead = sum(h['our_award'] for h, _, _, _ in commit_folds)
print(f"  Total P&L: {total_dead:+d}")

for st in ['flop', 'turn', 'river']:
    subset = [(h, inv, s, cat) for h, inv, s, cat in commit_folds if s == st]
    if not subset:
        continue
    pl = sum(h['our_award'] for h, _, _, _ in subset)
    print(f"    Fold on {st:8s}: {len(subset):4d}  P&L={pl:+8d}")

print("\n  River commitment folds by hand:")
river_cf = [(h, inv, cat) for h, inv, st, cat in commit_folds if st == 'river']
cf_cats = defaultdict(lambda: [0, 0])
for h, inv, cat in river_cf:
    cf_cats[cat][0] += 1
    cf_cats[cat][1] += h['our_award']
for cat, (cnt, pl) in sorted(cf_cats.items(), key=lambda x: x[1][1]):
    print(f"    {cat:16s}: {cnt:4d}  P&L={pl:+8d}")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 8: FLOP FOLD RATE")
print("="*80)

flop_facing = 0
flop_fold = 0
for h in all_hands:
    opp_bet_flop = any(a['action'] in ('raises to', 'bets', 'raises')
                       and a['street'] == 'flop' for a in h['opp_actions'])
    if opp_bet_flop:
        flop_facing += 1
    if we_folded_on(h, 'flop'):
        flop_fold += 1

print(f"  Opp bets flop: {flop_facing}")
print(
    f"  We fold on flop: {flop_fold} ({100*flop_fold/max(1, flop_facing):.1f}% of flop bets)")

cbet_opp = 0
cbet_fold = 0
for h in all_hands:
    opp_raised_pf = any(a['action'] in ('raises to', 'raises')
                        and a['street'] == 'preflop' for a in h['opp_actions'])
    if not opp_raised_pf:
        continue
    if 'flop' not in h['streets_seen']:
        continue
    opp_bet_flop = any(a['action'] in ('raises to', 'bets', 'raises')
                       and a['street'] == 'flop' for a in h['opp_actions'])
    if opp_bet_flop:
        cbet_opp += 1
        if we_folded_on(h, 'flop'):
            cbet_fold += 1
print(
    f"  Opp c-bets: {cbet_opp}  We fold: {cbet_fold} ({100*cbet_fold/max(1, cbet_opp):.1f}%)")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 9: PER-STREET P&L BY OPPONENT TYPE (losses only)")
print("="*80)

for m in sorted(all_matches, key=lambda x: x['our_final']):
    hands = m['hands']
    opp_vpip = sum(1 for h in hands for a in h['opp_actions'][:1] if a['action'] in (
        'calls', 'raises to', 'bets', 'raises'))
    vpip_pct = opp_vpip / max(1, len(hands))
    opp_pfr = sum(1 for h in hands for a in h['opp_actions'][:1] if a['action'] in (
        'raises to', 'bets', 'raises'))
    pfr_pct = opp_pfr / max(1, len(hands))

    if vpip_pct > 0.65:
        otype = 'MANIAC'
    elif vpip_pct > 0.38:
        otype = 'LOOSE'
    elif vpip_pct > 0.18:
        otype = 'NORMAL'
    else:
        otype = 'TIGHT'

    spl = defaultdict(int)
    for h in hands:
        spl[last_street(h)] += h['our_award']

    raw = m['our_final']
    if raw >= 0:
        continue
    print(f"  [{otype:6s}] vs {m['opponent']:25s}  raw={raw:+7d}  VPIP={100*vpip_pct:.0f}% PFR={100*pfr_pct:.0f}%")
    print(
        f"           PF={spl.get('preflop', 0):+6d} F={spl.get('flop', 0):+6d} T={spl.get('turn', 0):+6d} R={spl.get('river', 0):+6d}")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
print("\n" + "="*80)
print("ANALYSIS 10: BIGGEST SHOWDOWN LOSSES")
print("="*80)

sd_losses = []
for h in all_hands:
    if h['showdown'] and h['our_award'] < -200 and h['our_cards'] and h['opp_cards'] and len(h['board']) >= 3:
        our_cat = hand_category(h['our_cards'], h['board'])
        opp_cat = hand_category(h['opp_cards'], h['board'])
        sd_losses.append((h, our_cat, opp_cat))

sd_losses.sort(key=lambda x: x[0]['our_award'])
print(f"\n  Showdown losses > 200: {len(sd_losses)}")
print(f"\n  Top 30:")
for h, our_cat, opp_cat in sd_losses[:30]:
    oc = ' '.join(h['our_cards'])
    oppc = ' '.join(h['opp_cards'])
    board = ' '.join(h['board'])
    print(f"    {h['our_award']:+6d}  us={oc:6s}({our_cat:12s})  opp={oppc:6s}({opp_cat:12s})  board={board}  vs {h['_opp']}")


print("\n" + "="*80)
print("ANALYSIS COMPLETE")
print("="*80)

