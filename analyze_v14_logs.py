"""
Deep analysis of Pocket_Aces_2 (botv14) tournament logs.
Parses all match logs and produces strategic insights.
Enhanced from V10 analysis with additional sections.
"""
import os
import re
import glob
import json
from collections import defaultdict, Counter

LOG_DIR = r"C:\Users\harsh\Downloads\pokerbots_enginecode\v14_logs_extracted"
OUR_BOT = "Pocket_Aces_2"

# ─── Data structures ───
match_results = []
hand_details = []

# ─── Helpers ───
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
    if any(v >= 5 for v in suit_counts.values()):
        return "flush"
    if trips > 0:
        return "trips"
    if pairs >= 2:
        return "two_pair"
    if pairs == 1:
        pair_rank = [r for r, c in rank_counts.items() if c == 2]
        if pair_rank:
            board_ranks = sorted([parse_card(c)[0]
                                 for c in board], reverse=True)
            if board_ranks and pair_rank[0] >= board_ranks[0]:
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
        our_seat = 1
        opp_name = p2
    elif p2 == OUR_BOT:
        our_seat = 2
        opp_name = p1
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
                'our_cards': [], 'opp_cards': [],
                'board': [],
                'our_actions': [], 'opp_actions': [],
                'streets_seen': ['preflop'],
                'pot_invested_by_us': 0,
                'our_award': 0,
                'we_fold': False, 'opp_fold': False,
                'showdown': False,
                'our_auction_bid': 0, 'opp_auction_bid': 0,
                'we_won_auction': False, 'opp_won_auction': False,
                'revealed_card': None,
                'our_position': None,
                'actions_raw': [],
                'our_preflop_raise': False,
                'opp_preflop_raise': False,
            }
            continue

        if not current_hand:
            continue

        if current_hand['p1'] == OUR_BOT:
            our_name = OUR_BOT
            opp_name_h = current_hand['p2']
        else:
            our_name = OUR_BOT
            opp_name_h = current_hand['p1']

        blind_m = re.match(r'(.+?) posts blind: (\d+)', line)
        if blind_m:
            who, amount = blind_m.group(1), int(blind_m.group(2))
            if who == our_name:
                current_hand['our_position'] = 'SB' if amount == 10 else 'BB'
            continue

        cards_m = re.match(r'(.+?) received \[(.+?)\]', line)
        if cards_m:
            who = cards_m.group(1)
            cards = cards_m.group(2).split()
            if who == our_name:
                current_hand['our_cards'] = cards
            else:
                current_hand['opp_cards'] = cards
            continue

        board_m = re.match(r'(Flop|Turn|River) \[(.+?)\]', line)
        if board_m:
            street = board_m.group(1).lower()
            cards = board_m.group(2).split()
            current_hand['board'] = cards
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
            revealed = auction_m.group(2).strip()
            current_hand['revealed_card'] = revealed
            if who == our_name:
                current_hand['we_won_auction'] = True
            else:
                current_hand['opp_won_auction'] = True
            continue

        action_m = re.match(
            r'(.+?) (raises to|bets|calls|checks|folds|raises)(.*)', line)
        if action_m:
            who = action_m.group(1)
            action_type = action_m.group(2)
            rest = action_m.group(3).strip()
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
                if action_type in ('raises to', 'raises') and action_record['street'] == 'preflop':
                    current_hand['opp_preflop_raise'] = True
            continue

        shows_m = re.match(r'(.+?) shows \[(.+?)\]', line)
        if shows_m:
            current_hand['showdown'] = True
            who = shows_m.group(1)
            cards = shows_m.group(2).split()
            if who == our_name:
                current_hand['our_cards'] = cards
            else:
                current_hand['opp_cards'] = cards
            continue

        award_m = re.match(r'(.+?) awarded (-?\d+)', line)
        if award_m:
            who = award_m.group(1)
            award = int(award_m.group(2))
            if who == our_name:
                current_hand['our_award'] = award
            continue

    if current_hand:
        hands.append(current_hand)

    if hands:
        last = hands[-1]
        if last['p1'] == OUR_BOT:
            our_final = last['p1_bank'] + last.get('our_award', 0)
        else:
            our_final = last['p2_bank'] + last.get('our_award', 0)
    else:
        our_final = 0

    return {
        'opponent': opp_name,
        'our_final': our_final,
        'num_hands': len(hands),
        'hands': hands,
        'filepath': os.path.basename(filepath),
    }


# ═══════════════════════════════════════════════════════════════════
# Parse all logs
# ═══════════════════════════════════════════════════════════════════
all_matches = []
for fp in sorted(glob.glob(os.path.join(LOG_DIR, "*.log"))):
    result = parse_log(fp)
    if result:
        all_matches.append(result)

print(f"Parsed {len(all_matches)} matches\n")

# ═══════════════════════════════════════════════════════════════════
# 1. MATCH RESULTS OVERVIEW
# ═══════════════════════════════════════════════════════════════════
print("=" * 90)
print("MATCH RESULTS OVERVIEW")
print("=" * 90)
wins, losses = 0, 0
for m in sorted(all_matches, key=lambda x: x['our_final']):
    result = "WIN" if m['our_final'] > 0 else "LOSS"
    if m['our_final'] > 0:
        wins += 1
    else:
        losses += 1
    print(
        f"  vs {m['opponent']:30s}  {result:4s}  bankroll={m['our_final']:+8d}  hands={m['num_hands']}")

total_br = sum(m['our_final'] for m in all_matches)
print(
    f"\nOverall: {wins}W - {losses}L ({100*wins/max(wins+losses, 1):.1f}% win rate)")
print(f"Total bankroll: {total_br:+d}")
print(f"Avg bankroll per match: {total_br/max(len(all_matches), 1):.1f}")

# ═══════════════════════════════════════════════════════════════════
# 2. AGGREGATE STATS
# ═══════════════════════════════════════════════════════════════════
all_hands = []
for m in all_matches:
    for h in m['hands']:
        h['_opponent'] = m['opponent']
        h['_match_result'] = 'W' if m['our_final'] > 0 else 'L'
        all_hands.append(h)

n = len(all_hands)
print(f"\n{'='*90}")
print(f"AGGREGATE STATS ({n} total hands)")
print(f"{'='*90}")

sb_hands = [h for h in all_hands if h['our_position'] == 'SB']
bb_hands = [h for h in all_hands if h['our_position'] == 'BB']
print(f"\nPosition breakdown: SB={len(sb_hands)} BB={len(bb_hands)}")
sb_profit = sum(h['our_award'] for h in sb_hands)
bb_profit = sum(h['our_award'] for h in bb_hands)
print(
    f"  SB profit: {sb_profit:+d} ({sb_profit/max(len(sb_hands), 1):.1f}/hand)")
print(
    f"  BB profit: {bb_profit:+d} ({bb_profit/max(len(bb_hands), 1):.1f}/hand)")

# ═══════════════════════════════════════════════════════════════════
# 3. PREFLOP ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("PREFLOP ANALYSIS")
print(f"{'='*90}")

vpip_count = 0
pfr_count = 0
fold_to_raise_count = 0
raised_pots = 0

for h in all_hands:
    preflop_actions = [a for a in h['our_actions'] if a['street'] == 'preflop']
    opp_preflop = [a for a in h['opp_actions'] if a['street'] == 'preflop']
    vol_action = False
    raised = False
    for a in preflop_actions:
        if a['action'] in ('calls', 'raises to', 'raises', 'bets'):
            vol_action = True
        if a['action'] in ('raises to', 'raises'):
            raised = True
    if h['our_position'] == 'BB':
        if all(a['action'] == 'checks' for a in preflop_actions):
            vol_action = False
    if vol_action:
        vpip_count += 1
    if raised:
        pfr_count += 1
    opp_raised = any(a['action'] in ('raises to', 'raises')
                     for a in opp_preflop)
    if opp_raised:
        raised_pots += 1
        if any(a['action'] == 'folds' for a in preflop_actions):
            fold_to_raise_count += 1

print(f"  VPIP:             {vpip_count}/{n} = {100*vpip_count/n:.1f}%")
print(f"  PFR:              {pfr_count}/{n} = {100*pfr_count/n:.1f}%")
print(
    f"  Fold to PF raise: {fold_to_raise_count}/{raised_pots} = {100*fold_to_raise_count/max(raised_pots, 1):.1f}%")

sb_open = sum(1 for h in sb_hands if any(a['action'] in (
    'calls', 'raises to', 'raises') for a in h['our_actions'] if a['street'] == 'preflop'))
sb_fold = sum(1 for h in sb_hands if any(
    a['action'] == 'folds' for a in h['our_actions'] if a['street'] == 'preflop'))
print(
    f"  SB open rate:     {sb_open}/{len(sb_hands)} = {100*sb_open/max(len(sb_hands), 1):.1f}%")
print(
    f"  SB fold rate:     {sb_fold}/{len(sb_hands)} = {100*sb_fold/max(len(sb_hands), 1):.1f}%")

# ═══════════════════════════════════════════════════════════════════
# 4. AUCTION ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("AUCTION ANALYSIS")
print(f"{'='*90}")

we_won_auction = [h for h in all_hands if h['we_won_auction']]
opp_won_auction = [h for h in all_hands if h['opp_won_auction']]
no_auction = [h for h in all_hands if not h['we_won_auction']
              and not h['opp_won_auction']]
auction_hands = [h for h in all_hands if h['our_auction_bid']
                 > 0 or h['opp_auction_bid'] > 0]

print(
    f"  Times we won auction:  {len(we_won_auction)} ({100*len(we_won_auction)/max(len(auction_hands), 1):.1f}%)")
print(
    f"  Times opp won auction: {len(opp_won_auction)} ({100*len(opp_won_auction)/max(len(auction_hands), 1):.1f}%)")
print(f"  No auction/both 0:     {len(no_auction)}")

our_nonzero = [h['our_auction_bid']
               for h in all_hands if h['our_auction_bid'] > 0]
opp_nonzero = [h['opp_auction_bid']
               for h in all_hands if h['opp_auction_bid'] > 0]
print(
    f"\n  Our avg bid (when >0):   {sum(our_nonzero)/max(len(our_nonzero), 1):.1f} (n={len(our_nonzero)})")
print(
    f"  Opp avg bid (when >0):   {sum(opp_nonzero)/max(len(opp_nonzero), 1):.1f} (n={len(opp_nonzero)})")

our_auction_profit = sum(h['our_award'] for h in we_won_auction)
opp_auction_profit = sum(h['our_award'] for h in opp_won_auction)
no_auction_profit = sum(h['our_award'] for h in no_auction)
print(
    f"\n  Profit when WE won auction:  {our_auction_profit:+d} ({our_auction_profit/max(len(we_won_auction), 1):.1f}/hand, n={len(we_won_auction)})")
print(
    f"  Profit when OPP won auction: {opp_auction_profit:+d} ({opp_auction_profit/max(len(opp_won_auction), 1):.1f}/hand, n={len(opp_won_auction)})")
print(
    f"  Profit when NO auction:      {no_auction_profit:+d} ({no_auction_profit/max(len(no_auction), 1):.1f}/hand, n={len(no_auction)})")

# Auction bid distribution
our_bid_ranges = defaultdict(int)
opp_bid_ranges = defaultdict(int)
for h in all_hands:
    if h['our_auction_bid'] > 0:
        if h['our_auction_bid'] <= 50:
            our_bid_ranges['1-50'] += 1
        elif h['our_auction_bid'] <= 100:
            our_bid_ranges['51-100'] += 1
        elif h['our_auction_bid'] <= 200:
            our_bid_ranges['101-200'] += 1
        elif h['our_auction_bid'] <= 300:
            our_bid_ranges['201-300'] += 1
        else:
            our_bid_ranges['301+'] += 1
    if h['opp_auction_bid'] > 0:
        if h['opp_auction_bid'] <= 50:
            opp_bid_ranges['1-50'] += 1
        elif h['opp_auction_bid'] <= 100:
            opp_bid_ranges['51-100'] += 1
        elif h['opp_auction_bid'] <= 200:
            opp_bid_ranges['101-200'] += 1
        elif h['opp_auction_bid'] <= 300:
            opp_bid_ranges['201-300'] += 1
        else:
            opp_bid_ranges['301+'] += 1
print(f"\n  Our bid distribution:  {dict(our_bid_ranges)}")
print(f"  Opp bid distribution:  {dict(opp_bid_ranges)}")

# Auction ROI: profit per chip spent on auction
our_total_auction_spend = sum(h['our_auction_bid'] for h in we_won_auction)
print(f"\n  Total chips we spent winning auctions: {our_total_auction_spend}")
print(f"  Profit from those hands: {our_auction_profit:+d}")
if our_total_auction_spend > 0:
    print(
        f"  Auction ROI: {100*(our_auction_profit)/our_total_auction_spend:.1f}% (profit per chip spent)")

# ═══════════════════════════════════════════════════════════════════
# 5. POSTFLOP ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("POSTFLOP ANALYSIS")
print(f"{'='*90}")

saw_flop = [h for h in all_hands if 'flop' in h['streets_seen']]
saw_turn = [h for h in all_hands if 'turn' in h['streets_seen']]
saw_river = [h for h in all_hands if 'river' in h['streets_seen']]
print(f"  Saw flop:  {len(saw_flop)}/{n} = {100*len(saw_flop)/n:.1f}%")
print(f"  Saw turn:  {len(saw_turn)}/{n} = {100*len(saw_turn)/n:.1f}%")
print(f"  Saw river: {len(saw_river)}/{n} = {100*len(saw_river)/n:.1f}%")

for street in ['flop', 'turn', 'river']:
    street_hands = [h for h in all_hands if street in h['streets_seen']]
    our_folds = sum(1 for h in street_hands if any(
        a['action'] == 'folds' and a['street'] == street for a in h['our_actions']))
    opp_folds = sum(1 for h in street_hands if any(
        a['action'] == 'folds' and a['street'] == street for a in h['opp_actions']))
    print(f"  {street.capitalize():6s} fold rate: Us={our_folds}/{len(street_hands)} ({100*our_folds/max(len(street_hands), 1):.1f}%)  Opp={opp_folds}/{len(street_hands)} ({100*opp_folds/max(len(street_hands), 1):.1f}%)")

showdowns = [h for h in all_hands if h['showdown']]
showdown_wins = sum(1 for h in showdowns if h['our_award'] > 0)
showdown_profit = sum(h['our_award'] for h in showdowns)
print(
    f"\n  Showdowns: {len(showdowns)} ({100*len(showdowns)/n:.1f}% of hands)")
print(
    f"  Showdown win rate: {showdown_wins}/{len(showdowns)} = {100*showdown_wins/max(len(showdowns), 1):.1f}%")
print(f"  Showdown total profit: {showdown_profit:+d}")

# ═══════════════════════════════════════════════════════════════════
# 6. BIG POT ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("BIG POT ANALYSIS (|award| > 200)")
print(f"{'='*90}")

big_pots = [h for h in all_hands if abs(h['our_award']) > 200]
big_wins = [h for h in big_pots if h['our_award'] > 200]
big_losses = [h for h in big_pots if h['our_award'] < -200]
print(f"  Big pot hands:  {len(big_pots)}")
print(
    f"  Big wins:       {len(big_wins)} (total: {sum(h['our_award'] for h in big_wins):+d})")
print(
    f"  Big losses:     {len(big_losses)} (total: {sum(h['our_award'] for h in big_losses):+d})")

# ═══════════════════════════════════════════════════════════════════
# 7. HUGE POT ANALYSIS (|AWARD| > 500)
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("HUGE POT ANALYSIS (top 20 losses, top 20 wins)")
print(f"{'='*90}")

huge_pots = sorted([h for h in all_hands if abs(
    h['our_award']) > 500], key=lambda x: x['our_award'])
print(f"  {len(huge_pots)} huge pots")
print(f"\n  --- WORST 20 ---")
for h in huge_pots[:20]:
    streets = '/'.join(h['streets_seen'])
    fold_info = " (we folded)" if h['we_fold'] else (
        " (opp folded)" if h['opp_fold'] else " (showdown)")
    auction_info = ""
    if h['we_won_auction']:
        auction_info = f" [we won auc bid={h['our_auction_bid']}]"
    elif h['opp_won_auction']:
        auction_info = f" [opp won auc bid={h['opp_auction_bid']}]"
    cat = hand_category(h['our_cards'], h['board']
                        ) if h['our_cards'] and h['board'] else "?"
    opp_cat = hand_category(h['opp_cards'], h['board']
                            ) if h['opp_cards'] and h['board'] else "?"
    print(f"    {h['our_award']:+6d} vs {h['_opponent'][:20]:20s} R#{h['round']:4d}  us={h['our_cards']} [{cat}]  opp={h['opp_cards']} [{opp_cat}]  board={h['board']}  {streets}{fold_info}{auction_info}")

print(f"\n  --- BEST 20 ---")
for h in huge_pots[-20:]:
    streets = '/'.join(h['streets_seen'])
    fold_info = " (we folded)" if h['we_fold'] else (
        " (opp folded)" if h['opp_fold'] else " (showdown)")
    auction_info = ""
    if h['we_won_auction']:
        auction_info = f" [we won auc bid={h['our_auction_bid']}]"
    elif h['opp_won_auction']:
        auction_info = f" [opp won auc bid={h['opp_auction_bid']}]"
    cat = hand_category(h['our_cards'], h['board']
                        ) if h['our_cards'] and h['board'] else "?"
    opp_cat = hand_category(h['opp_cards'], h['board']
                            ) if h['opp_cards'] and h['board'] else "?"
    print(f"    {h['our_award']:+6d} vs {h['_opponent'][:20]:20s} R#{h['round']:4d}  us={h['our_cards']} [{cat}]  opp={h['opp_cards']} [{opp_cat}]  board={h['board']}  {streets}{fold_info}{auction_info}")

# ═══════════════════════════════════════════════════════════════════
# 8. CALLING PATTERN ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("CALLING PATTERN ANALYSIS")
print(f"{'='*90}")

passive_postflop_losses = []
for h in all_hands:
    postflop_our = [a for a in h['our_actions'] if a['street'] != 'preflop']
    if not postflop_our:
        continue
    only_passive = all(a['action'] in ('calls', 'checks')
                       for a in postflop_our)
    has_call = any(a['action'] == 'calls' for a in postflop_our)
    if only_passive and has_call and h['our_award'] < 0:
        passive_postflop_losses.append(h)

print(
    f"  Hands where we only call/check postflop and lose: {len(passive_postflop_losses)}")
print(
    f"  Total lost in passive postflop lines: {sum(h['our_award'] for h in passive_postflop_losses):+d}")

# River call analysis
river_call_losses = [h for h in all_hands if any(
    a['street'] == 'river' and a['action'] == 'calls' for a in h['our_actions']) and h['our_award'] < 0]
river_call_wins = [h for h in all_hands if any(
    a['street'] == 'river' and a['action'] == 'calls' for a in h['our_actions']) and h['our_award'] > 0]
print(
    f"\n  River calls that WON:  {len(river_call_wins)} (total: {sum(h['our_award'] for h in river_call_wins):+d})")
print(
    f"  River calls that LOST: {len(river_call_losses)} (total: {sum(h['our_award'] for h in river_call_losses):+d})")

# ═══════════════════════════════════════════════════════════════════
# 9. AGGRESSION ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("AGGRESSION ANALYSIS")
print(f"{'='*90}")

our_bets_postflop = 0
our_checks_postflop = 0
for h in all_hands:
    for a in h['our_actions']:
        if a['street'] != 'preflop':
            if a['action'] in ('bets', 'raises to', 'raises'):
                our_bets_postflop += 1
            elif a['action'] == 'checks':
                our_checks_postflop += 1

opp_bets_postflop = 0
opp_checks_postflop = 0
for h in all_hands:
    for a in h['opp_actions']:
        if a['street'] != 'preflop':
            if a['action'] in ('bets', 'raises to', 'raises'):
                opp_bets_postflop += 1
            elif a['action'] == 'checks':
                opp_checks_postflop += 1

print(f"  Our postflop aggr%:  {100*our_bets_postflop/max(our_bets_postflop+our_checks_postflop, 1):.1f}% ({our_bets_postflop} bets, {our_checks_postflop} checks)")
print(f"  Opp postflop aggr%:  {100*opp_bets_postflop/max(opp_bets_postflop+opp_checks_postflop, 1):.1f}% ({opp_bets_postflop} bets, {opp_checks_postflop} checks)")

fold_to_bet_counts = defaultdict(lambda: [0, 0])
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'opp' and a['action'] in ('bets', 'raises to', 'raises') and a['street'] != 'preflop':
            fold_to_bet_counts[a['street']][1] += 1
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'us':
                    if h['actions_raw'][j]['action'] == 'folds':
                        fold_to_bet_counts[a['street']][0] += 1
                    break

print(f"\n  Our fold-to-bet by street:")
for street in ['flop', 'turn', 'river']:
    folds, total = fold_to_bet_counts[street]
    print(
        f"    {street.capitalize()}: {folds}/{total} = {100*folds/max(total, 1):.1f}%")

# OPP fold to OUR bet
opp_fold_to_bet_counts = defaultdict(lambda: [0, 0])
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'us' and a['action'] in ('bets', 'raises to', 'raises') and a['street'] != 'preflop':
            opp_fold_to_bet_counts[a['street']][1] += 1
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'opp':
                    if h['actions_raw'][j]['action'] == 'folds':
                        opp_fold_to_bet_counts[a['street']][0] += 1
                    break

print(f"\n  Opp fold-to-OUR-bet by street:")
for street in ['flop', 'turn', 'river']:
    folds, total = opp_fold_to_bet_counts[street]
    print(
        f"    {street.capitalize()}: {folds}/{total} = {100*folds/max(total, 1):.1f}%")

# ═══════════════════════════════════════════════════════════════════
# 10. PER-OPPONENT BREAKDOWN
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("PER-OPPONENT BREAKDOWN (sorted by our profit)")
print(f"{'='*90}")

opp_stats = defaultdict(lambda: {'profit': 0, 'hands': 0, 'showdown_wins': 0, 'showdowns': 0,
                                 'their_vpip': 0, 'their_pfr': 0, 'their_auction_bids': [],
                                 'matches': 0, 'match_wins': 0})

for m in all_matches:
    opp = m['opponent']
    opp_stats[opp]['matches'] += 1
    if m['our_final'] > 0:
        opp_stats[opp]['match_wins'] += 1

for h in all_hands:
    opp = h['_opponent']
    opp_stats[opp]['profit'] += h['our_award']
    opp_stats[opp]['hands'] += 1
    if h['showdown']:
        opp_stats[opp]['showdowns'] += 1
        if h['our_award'] > 0:
            opp_stats[opp]['showdown_wins'] += 1
    opp_pf = [a for a in h['opp_actions'] if a['street'] == 'preflop']
    if any(a['action'] in ('calls', 'raises to', 'raises', 'bets') for a in opp_pf):
        opp_stats[opp]['their_vpip'] += 1
    if any(a['action'] in ('raises to', 'raises') for a in opp_pf):
        opp_stats[opp]['their_pfr'] += 1
    if h['opp_auction_bid'] > 0:
        opp_stats[opp]['their_auction_bids'].append(h['opp_auction_bid'])

sorted_opps = sorted(opp_stats.items(), key=lambda x: x[1]['profit'])
for opp, st in sorted_opps:
    sd_wr = f"{100*st['showdown_wins']/max(st['showdowns'], 1):.0f}%" if st['showdowns'] > 0 else "N/A"
    avg_bid = f"{sum(st['their_auction_bids'])/max(len(st['their_auction_bids']), 1):.0f}" if st['their_auction_bids'] else "N/A"
    vpip = 100*st['their_vpip']/max(st['hands'], 1)
    pfr = 100*st['their_pfr']/max(st['hands'], 1)
    print(f"  vs {opp:30s}  profit={st['profit']:+7d}  matches={st['matches']}({st['match_wins']}W)  hands={st['hands']:4d}  SD_WR={sd_wr:>4s}  opp_VPIP={vpip:.0f}%  opp_PFR={pfr:.0f}%  opp_avg_bid={avg_bid}")

# ═══════════════════════════════════════════════════════════════════
# 11. LOSS PATTERN ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("LOSS PATTERN ANALYSIS")
print(f"{'='*90}")

preflop_fold_loss = 0
preflop_fold_count = 0
postflop_fold_loss = 0
postflop_fold_count = 0
showdown_loss = 0
showdown_loss_count = 0
preflop_fold_profit = 0
preflop_fold_win_count = 0
postflop_fold_profit = 0
postflop_fold_win_count = 0
showdown_win_total = 0
showdown_win_count = 0

for h in all_hands:
    if h['we_fold']:
        preflop_folds = [a for a in h['our_actions']
                         if a['street'] == 'preflop' and a['action'] == 'folds']
        if preflop_folds:
            if h['our_award'] < 0:
                preflop_fold_loss += h['our_award']
                preflop_fold_count += 1
            else:
                preflop_fold_profit += h['our_award']
                preflop_fold_win_count += 1
        else:
            if h['our_award'] < 0:
                postflop_fold_loss += h['our_award']
                postflop_fold_count += 1
            else:
                postflop_fold_profit += h['our_award']
                postflop_fold_win_count += 1
    elif h['showdown']:
        if h['our_award'] < 0:
            showdown_loss += h['our_award']
            showdown_loss_count += 1
        else:
            showdown_win_total += h['our_award']
            showdown_win_count += 1

print(
    f"  Preflop fold losses:      {preflop_fold_loss:+7d}  ({preflop_fold_count} hands, avg {preflop_fold_loss/max(preflop_fold_count, 1):.1f})")
print(
    f"  Postflop fold losses:     {postflop_fold_loss:+7d}  ({postflop_fold_count} hands, avg {postflop_fold_loss/max(postflop_fold_count, 1):.1f})")
print(
    f"  Showdown losses:          {showdown_loss:+7d}  ({showdown_loss_count} hands, avg {showdown_loss/max(showdown_loss_count, 1):.1f})")
print(
    f"  Showdown wins:            {showdown_win_total:+7d}  ({showdown_win_count} hands, avg {showdown_win_total/max(showdown_win_count, 1):.1f})")

# ═══════════════════════════════════════════════════════════════════
# 12. RIVER BET SIZING ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("RIVER BET SIZING ANALYSIS (Facing River Bets)")
print(f"{'='*90}")

river_facing_bets = []
for h in all_hands:
    for i, a in enumerate(h['actions_raw']):
        if a['who'] == 'opp' and a['action'] in ('bets', 'raises to') and a['street'] == 'river':
            our_resp = None
            for j in range(i+1, len(h['actions_raw'])):
                if h['actions_raw'][j]['who'] == 'us':
                    our_resp = h['actions_raw'][j]
                    break
            if our_resp:
                river_facing_bets.append({
                    'opp_bet': a['amount'],
                    'our_response': our_resp['action'],
                    'award': h['our_award'],
                    'hand': h,
                })
                break

print(f"\n  Total river bet situations faced: {len(river_facing_bets)}")
for bucket_name, low, high in [("Small (1-100)", 1, 100), ("Medium (101-300)", 101, 300),
                               ("Large (301-600)", 301, 600), ("Huge (601+)", 601, 99999)]:
    bucket = [r for r in river_facing_bets if low <= r['opp_bet'] <= high]
    if not bucket:
        continue
    calls = [r for r in bucket if r['our_response'] == 'calls']
    folds = [r for r in bucket if r['our_response'] == 'folds']
    raises = [r for r in bucket if r['our_response']
              in ('raises to', 'raises')]
    call_profit = sum(r['award'] for r in calls)
    call_wins = sum(1 for r in calls if r['award'] > 0)
    print(f"\n  {bucket_name}: {len(bucket)} times")
    print(f"    Call: {len(calls)} ({100*len(calls)/max(len(bucket), 1):.0f}%)  profit={call_profit:+d}  avg={call_profit/max(len(calls), 1):.1f}  wins={call_wins}/{len(calls)}")
    print(
        f"    Fold: {len(folds)} ({100*len(folds)/max(len(bucket), 1):.0f}%)")
    print(
        f"    Raise: {len(raises)} ({100*len(raises)/max(len(bucket), 1):.0f}%)")

# ═══════════════════════════════════════════════════════════════════
# 13. CONTINUATION BET ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("CONTINUATION BET ANALYSIS")
print(f"{'='*90}")

our_pfr_hands = [h for h in all_hands if h['our_preflop_raise']
                 and 'flop' in h['streets_seen']]
cbet_count = 0
cbet_fold_won = 0
cbet_profit = 0
for h in our_pfr_hands:
    flop_acts = [a for a in h['our_actions'] if a['street'] == 'flop']
    if any(a['action'] in ('bets', 'raises to') for a in flop_acts):
        cbet_count += 1
        cbet_profit += h['our_award']
        if h['opp_fold'] and any(a['action'] == 'folds' and a['street'] == 'flop' for a in h['opp_actions']):
            cbet_fold_won += 1

print(f"  Raised PF + saw flop: {len(our_pfr_hands)}")
print(
    f"  C-bet on flop: {cbet_count}/{len(our_pfr_hands)} = {100*cbet_count/max(len(our_pfr_hands), 1):.1f}%")
print(
    f"  C-bet got fold: {cbet_fold_won}/{cbet_count} = {100*cbet_fold_won/max(cbet_count, 1):.1f}%")
print(f"  C-bet total profit: {cbet_profit:+d}")

# ═══════════════════════════════════════════════════════════════════
# 14. ALL-IN ANALYSIS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("ALL-IN / HUGE POT SHOWDOWN ANALYSIS")
print(f"{'='*90}")

huge_showdowns = [h for h in all_hands if h['showdown']
                  and abs(h['our_award']) > 400]
huge_sd_wins = [h for h in huge_showdowns if h['our_award'] > 0]
huge_sd_losses = [h for h in huge_showdowns if h['our_award'] < 0]
print(f"  Showdowns with |award|>400: {len(huge_showdowns)}")
print(
    f"  Won: {len(huge_sd_wins)} (total: {sum(h['our_award'] for h in huge_sd_wins):+d})")
print(
    f"  Lost: {len(huge_sd_losses)} (total: {sum(h['our_award'] for h in huge_sd_losses):+d})")

# ═══════════════════════════════════════════════════════════════════
# 15. OPPONENT TYPE vs OUR PERFORMANCE
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("OPPONENT TYPE vs OUR PERFORMANCE")
print(f"{'='*90}")

type_profit = defaultdict(
    lambda: {'profit': 0, 'hands': 0, 'matches': 0, 'match_wins': 0})
for opp, st in sorted_opps:
    vpip = 100*st['their_vpip']/max(st['hands'], 1)
    pfr = 100*st['their_pfr']/max(st['hands'], 1)
    if vpip > 70:
        otype = "LOOSE"
    elif vpip < 40:
        otype = "TIGHT"
    else:
        otype = "NORMAL"
    if pfr > 30:
        otype += "/AGG"
    elif pfr < 15:
        otype += "/PASSIVE"
    else:
        otype += "/MID"
    print(f"  {opp:30s} [{otype:15s}] VPIP={vpip:4.0f}% PFR={pfr:4.0f}%  profit={st['profit']:+7d}  matches={st['matches']}({st['match_wins']}W)")
    type_profit[otype]['profit'] += st['profit']
    type_profit[otype]['hands'] += st['hands']
    type_profit[otype]['matches'] += st['matches']
    type_profit[otype]['match_wins'] += st['match_wins']

print(f"\n  --- BY TYPE ---")
for tp, d in sorted(type_profit.items(), key=lambda x: x[1]['profit']):
    print(
        f"  {tp:15s}  profit={d['profit']:+7d}  hands={d['hands']:5d}  matches={d['matches']}({d['match_wins']}W)  profit/hand={d['profit']/max(d['hands'], 1):.2f}")

# ═══════════════════════════════════════════════════════════════════
# 16. HAND CATEGORY WIN/LOSS AT SHOWDOWN
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("SHOWDOWN HAND CATEGORY ANALYSIS")
print(f"{'='*90}")

cat_stats = defaultdict(lambda: {'wins': 0, 'losses': 0, 'profit': 0})
for h in showdowns:
    if h['our_cards'] and h['board']:
        cat = hand_category(h['our_cards'], h['board'])
        if h['our_award'] > 0:
            cat_stats[cat]['wins'] += 1
        else:
            cat_stats[cat]['losses'] += 1
        cat_stats[cat]['profit'] += h['our_award']

for cat in ['quads', 'full_house', 'flush', 'trips', 'two_pair', 'top_pair', 'mid_pair', 'low_pair', 'high_card']:
    if cat in cat_stats:
        st = cat_stats[cat]
        total = st['wins'] + st['losses']
        print(
            f"  {cat:12s}  W={st['wins']:4d}  L={st['losses']:4d}  WR={100*st['wins']/max(total, 1):.0f}%  profit={st['profit']:+7d}")

# ═══════════════════════════════════════════════════════════════════
# 17. COMPARISON: WINS vs LOSSES MATCHES - WHAT'S DIFFERENT
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("WIN vs LOSS MATCH COMPARISON")
print(f"{'='*90}")

win_hands = [h for h in all_hands if h['_match_result'] == 'W']
loss_hands = [h for h in all_hands if h['_match_result'] == 'L']

for label, subset in [("WINNING matches", win_hands), ("LOSING matches", loss_hands)]:
    n_sub = len(subset)
    if n_sub == 0:
        continue
    sd = [h for h in subset if h['showdown']]
    sd_wins = sum(1 for h in sd if h['our_award'] > 0)
    our_folds_pf = sum(1 for h in subset if any(
        a['action'] == 'folds' and a['street'] == 'preflop' for a in h['our_actions']))
    our_folds_post = sum(1 for h in subset if h['we_fold'] and not any(
        a['action'] == 'folds' and a['street'] == 'preflop' for a in h['our_actions']))
    opp_folds = sum(1 for h in subset if h['opp_fold'])
    avg_award = sum(h['our_award'] for h in subset) / n_sub
    auc_won = sum(1 for h in subset if h['we_won_auction'])
    auc_won_profit = sum(h['our_award'] for h in subset if h['we_won_auction'])
    auc_lost = sum(1 for h in subset if h['opp_won_auction'])
    auc_lost_profit = sum(h['our_award']
                          for h in subset if h['opp_won_auction'])

    print(f"\n  {label} ({n_sub} hands):")
    print(f"    Avg award/hand: {avg_award:.1f}")
    print(
        f"    Showdown WR: {100*sd_wins/max(len(sd), 1):.1f}% ({sd_wins}/{len(sd)})")
    print(
        f"    We fold PF: {100*our_folds_pf/n_sub:.1f}%  We fold postflop: {100*our_folds_post/n_sub:.1f}%  Opp folds: {100*opp_folds/n_sub:.1f}%")
    print(
        f"    Auction won: {auc_won} (profit={auc_won_profit:+d})  Auction lost: {auc_lost} (profit={auc_lost_profit:+d})")

# ═══════════════════════════════════════════════════════════════════
# 18. TURN/RIVER BET PROFIT - When WE bet on each street
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("OUR BETTING PROFIT BY STREET")
print(f"{'='*90}")

for street in ['flop', 'turn', 'river']:
    bet_hands = [h for h in all_hands if any(a['who'] == 'us' and a['action'] in (
        'bets', 'raises to', 'raises') and a['street'] == street for a in h['actions_raw'])]
    profit = sum(h['our_award'] for h in bet_hands)
    wins = sum(1 for h in bet_hands if h['our_award'] > 0)
    print(f"  {street.capitalize():6s}: {len(bet_hands)} hands we bet, profit={profit:+d}, avg={profit/max(len(bet_hands), 1):.1f}, wins={wins}/{len(bet_hands)}")

# ═══════════════════════════════════════════════════════════════════
# 19. BLUFF vs VALUE - When we bet and it goes to showdown
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("OUR BETS THAT GO TO SHOWDOWN (spot bluffs)")
print(f"{'='*90}")

for street in ['flop', 'turn', 'river']:
    bet_showdown_hands = []
    for h in all_hands:
        if not h['showdown']:
            continue
        if any(a['who'] == 'us' and a['action'] in ('bets', 'raises to', 'raises') and a['street'] == street for a in h['actions_raw']):
            if h['our_cards'] and h['board']:
                cat = hand_category(h['our_cards'], h['board'])
                bet_showdown_hands.append((h, cat))
    if not bet_showdown_hands:
        continue
    wins = sum(1 for h, _ in bet_showdown_hands if h['our_award'] > 0)
    profit = sum(h['our_award'] for h, _ in bet_showdown_hands)
    cat_count = Counter(cat for _, cat in bet_showdown_hands)
    print(f"  {street.capitalize()}: {len(bet_showdown_hands)} bets went to SD, won {wins}, profit={profit:+d}")
    print(f"    Hand cats: {dict(cat_count)}")

# ═══════════════════════════════════════════════════════════════════
# 20. DETAILED WORST 30 HANDS
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("OUR 30 WORST HANDS (detailed)")
print(f"{'='*90}")

worst = sorted(all_hands, key=lambda h: h['our_award'])[:30]
for h in worst:
    print(
        f"\n  --- R#{h['round']} vs {h['_opponent']} ({h['our_position']}) award={h['our_award']:+d} ---")
    print(f"  Our cards: {h['our_cards']}  Board: {h['board']}")
    print(f"  Opp cards: {h['opp_cards']}")
    if h['our_cards'] and h['board']:
        print(f"  Our hand: {hand_category(h['our_cards'], h['board'])}")
    if h['opp_cards'] and h['board']:
        print(f"  Opp hand: {hand_category(h['opp_cards'], h['board'])}")
    auction_str = ""
    if h['we_won_auction']:
        auction_str = f"We won auction (bid {h['our_auction_bid']} vs {h['opp_auction_bid']})"
    elif h['opp_won_auction']:
        auction_str = f"Opp won auction (bid {h['opp_auction_bid']} vs {h['our_auction_bid']})"
    if auction_str:
        print(f"  Auction: {auction_str}")
    print(f"  Actions: ", end="")
    for a in h['actions_raw']:
        who = "US" if a['who'] == 'us' else "OPP"
        amt = f" {a['amount']}" if a['amount'] > 0 else ""
        print(f"[{a['street'][:1].upper()} {who} {a['action']}{amt}] ", end="")
    print()

# ═══════════════════════════════════════════════════════════════════
# 21. SUMMARY COMPARISON vs V10
# ═══════════════════════════════════════════════════════════════════
print(f"\n{'='*90}")
print("V14 SUMMARY (compare with V10 analysis)")
print(f"{'='*90}")
print(f"  Matches: {wins}W-{losses}L ({100*wins/max(wins+losses, 1):.1f}%)")
print(f"  Total bankroll: {total_br:+d}")
print(f"  Avg bankroll/match: {total_br/max(len(all_matches), 1):.1f}")
print(f"  Total hands: {n}")
print(f"  SB profit/hand: {sb_profit/max(len(sb_hands), 1):.1f}")
print(f"  BB profit/hand: {bb_profit/max(len(bb_hands), 1):.1f}")
print(f"  Showdown WR: {100*showdown_wins/max(len(showdowns), 1):.1f}%")
print(
    f"  River calls won: {len(river_call_wins)}  lost: {len(river_call_losses)}")

print("\n\nDone.")
