"""
V20 Targeted Deep-Dive Analysis
Answers specific strategic questions to pick the single best fix for V21.

QUESTIONS:
  Q1: Auction ROI by bid bucket (0-25, 26-50, 51-75, 76-100) — where exactly does EV go negative?
  Q2: Match-level correlation: Do we win more when we bid less?
  Q3: BB river calls — breakdown by hand tier, call size, and opp type
  Q4: Low_pair river betting — full P&L including fold equity per bet
  Q5: River folds with two_pair — what's the actual cost vs calling?
  Q6: Opponent-type-specific strategies — which types exploit us and how?
  Q7: What changed V18→V20? Side-by-side key metrics per match
  Q8: EV of each candidate fix with confidence intervals
"""
import os
import re
import glob
import math
import random
from collections import defaultdict, Counter
import functools
print = functools.partial(print, flush=True)

LOG_DIR = r"C:\Users\harsh\Downloads\pokerbots_enginecode\v20_logs"
OUR_BOT = "Pocket_Aces_2"
SIGMOID_K, SIGMOID_NORM = 4.0, 50_000

card_rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7,
                 '8': 8, '9': 9, 'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}


def sigmoid(b):
    return 1.0/(1.0+math.exp(-SIGMOID_K*b/SIGMOID_NORM))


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
        board_ranks = sorted([parse_card(c)[0] for c in board], reverse=True)
        hole_ranks = [parse_card(c)[0] for c in hole]
        pair_rank = None
        for r in hole_ranks:
            if r in [parse_card(c)[0] for c in board]:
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

# ── Parsing ──


def parse_all_logs():
    files = glob.glob(os.path.join(LOG_DIR, "*.log"))
    print(f"Parsing {len(files)} log files...")
    matches = []
    for fp in files:
        with open(fp, 'r', errors='replace') as f:
            text = f.read()
        m = re.search(r'players\s*=\s*\[([^\]]+)\]', text)
        if not m:
            continue
        raw_names = m.group(1).replace("'", "").replace('"', '').split(',')
        names = [n.strip() for n in raw_names]
        if OUR_BOT not in names:
            continue
        our_idx = names.index(OUR_BOT)
        opp_name = names[1 - our_idx]

        hands = re.split(r'---\s*Round\s+#(\d+)', text)
        match_data = {
            'opp': opp_name, 'hands': [], 'file': os.path.basename(fp),
            'our_idx': our_idx
        }
        for i in range(1, len(hands)-1, 2):
            rnum = int(hands[i])
            htext = hands[i+1]
            hd = parse_hand(htext, our_idx, names)
            if hd:
                hd['round'] = rnum
                match_data['hands'].append(hd)
        if match_data['hands']:
            final = match_data['hands'][-1]
            match_data['bankroll'] = final.get('our_chips', 5000) - 5000
            matches.append(match_data)
    print(f"Parsed {len(matches)} matches successfully")
    return matches


def parse_hand(text, our_idx, names):
    hd = {}
    # Position
    bb_match = re.search(r'(\w+)\s+posts\s+big\s+blind', text)
    if bb_match:
        hd['we_are_bb'] = (bb_match.group(1) == OUR_BOT)
    else:
        hd['we_are_bb'] = False

    # Hole cards
    hc_pat = re.compile(r'dealt\s+to\s+' +
                        re.escape(OUR_BOT) + r'\s*\[([^\]]+)\]', re.I)
    hc_m = hc_pat.search(text)
    if hc_m:
        hd['hole'] = hc_m.group(1).strip().split()
    else:
        hd['hole'] = []

    # Board
    board_m = re.findall(r'(?:flop|turn|river)\s*\[([^\]]+)\]', text, re.I)
    board_cards = []
    for bm in board_m:
        board_cards = bm.strip().split()
    hd['board'] = board_cards

    # Final street
    if 'river' in text.lower() and re.search(r'river\s*\[', text, re.I):
        hd['final_street'] = 'river'
    elif 'turn' in text.lower() and re.search(r'turn\s*\[', text, re.I):
        hd['final_street'] = 'turn'
    elif 'flop' in text.lower() and re.search(r'flop\s*\[', text, re.I):
        hd['final_street'] = 'flop'
    else:
        hd['final_street'] = 'preflop'

    # Payoff
    award_pat = re.compile(r'awarded\s+(\d+)\s+to\s+(\w+)', re.I)
    awards = award_pat.findall(text)
    our_award = sum(int(a) for a, n in awards if n == OUR_BOT)
    opp_name = names[1 - our_idx]
    opp_award = sum(int(a) for a, n in awards if n == opp_name)

    # Chips at end
    chip_pat = re.compile(re.escape(OUR_BOT) + r'\s*:\s*(\d+)')
    chip_matches = chip_pat.findall(text)
    if chip_matches:
        hd['our_chips'] = int(chip_matches[-1])

    # Auction
    bid_pat = re.compile(r'(\w+)\s+bids?\s+(\d+)', re.I)
    bids = bid_pat.findall(text)
    our_bid = 0
    opp_bid = 0
    for name, bid_amt in bids:
        if name == OUR_BOT:
            our_bid = int(bid_amt)
        else:
            opp_bid = int(bid_amt)
    hd['our_bid'] = our_bid
    hd['opp_bid'] = opp_bid
    hd['auction_won'] = our_bid > opp_bid if (
        our_bid > 0 or opp_bid > 0) else None

    # Revealed card
    reveal_pat = re.compile(r'reveals?\s*\[([^\]]+)\]', re.I)
    reveals = reveal_pat.findall(text)
    hd['revealed'] = reveals[0].strip().split() if reveals else []

    # Actions by street
    hd['actions'] = extract_actions(text, OUR_BOT, opp_name)

    # Hand category
    if hd['hole'] and hd['board'] and len(hd['board']) >= 3:
        hd['hand_cat'] = hand_category(hd['hole'], hd['board'])
    else:
        hd['hand_cat'] = 'unknown'

    # P&L for this hand
    hd['payoff'] = our_award - opp_award if our_award or opp_award else 0
    # Better: use chips difference
    return hd


def extract_actions(text, our_bot, opp_name):
    """Extract actions per street"""
    streets = {}
    current_street = 'preflop'
    lines = text.split('\n')
    for line in lines:
        line = line.strip()
        if re.match(r'flop\s*\[', line, re.I):
            current_street = 'flop'
        elif re.match(r'turn\s*\[', line, re.I):
            current_street = 'turn'
        elif re.match(r'river\s*\[', line, re.I):
            current_street = 'river'

        action_m = re.match(
            r'(\w+)\s+(folds?|checks?|calls?\s*\d*|bets?\s*\d+|raises?\s*(?:to\s*)?\d+)', line, re.I)
        if action_m:
            actor = action_m.group(1)
            action_str = action_m.group(2).lower()
            if current_street not in streets:
                streets[current_street] = []
            who = 'us' if actor == our_bot else 'opp'
            amt = 0
            amt_m = re.search(r'(\d+)', action_str)
            if amt_m:
                amt = int(amt_m.group(1))
            if 'fold' in action_str:
                act = 'fold'
            elif 'check' in action_str:
                act = 'check'
            elif 'call' in action_str:
                act = 'call'
            elif 'bet' in action_str:
                act = 'bet'
            elif 'raise' in action_str:
                act = 'raise'
            else:
                act = action_str
            streets[current_street].append(
                {'who': who, 'act': act, 'amt': amt})
    return streets


def compute_hand_pnl(hands):
    """Given a list of hands in a match, compute per-hand P&L from chip changes"""
    pnls = []
    prev_chips = 5000
    for h in hands:
        if 'our_chips' in h:
            pnl = h['our_chips'] - prev_chips
            h['pnl'] = pnl
            prev_chips = h['our_chips']
            pnls.append(pnl)
    return pnls


# ════════════════════════════════════════════════════════════════
# MAIN ANALYSIS
# ════════════════════════════════════════════════════════════════
matches = parse_all_logs()
for m in matches:
    compute_hand_pnl(m['hands'])

total_hands = sum(len(m['hands']) for m in matches)
print(f"Total hands: {total_hands}")
print()

# ════════════════════════════════════════════════════════════════
# Q1: AUCTION ROI BY BID BUCKET
# ════════════════════════════════════════════════════════════════
print("=" * 80)
print("Q1: AUCTION ROI BY BID BUCKET")
print("=" * 80)

buckets = [(0, 10), (11, 25), (26, 50), (51, 75), (76, 100)]
for lo, hi in buckets:
    hands_in = []
    for m in matches:
        for h in m['hands']:
            if h.get('our_bid', 0) >= lo and h.get('our_bid', 0) <= hi and h.get('auction_won') is not None:
                if 'pnl' in h:
                    hands_in.append(h)
    if not hands_in:
        continue
    won = [h for h in hands_in if h.get('auction_won')]
    lost = [h for h in hands_in if not h.get('auction_won')]
    won_pnl = sum(h['pnl'] for h in won)
    lost_pnl = sum(h['pnl'] for h in lost)
    total_pnl = sum(h['pnl'] for h in hands_in)
    pcts = f"{len(won)}/{len(hands_in)}" if hands_in else "0/0"
    print(f"  Bid {lo:>3}-{hi:>3}: {len(hands_in):>6} hands  won={len(won):>5}({pcts})  "
          f"P&L_won={won_pnl:>+8.0f}({won_pnl/max(1, len(won)):>+6.1f}/h)  "
          f"P&L_lost={lost_pnl:>+8.0f}({lost_pnl/max(1, len(lost)):>+6.1f}/h)  "
          f"Total={total_pnl:>+8.0f}({total_pnl/max(1, len(hands_in)):>+6.1f}/h)")

# Auction-specific: what we pay vs what we gain
print("\n  Auction cost analysis:")
won_auction_hands = []
lost_auction_hands = []
for m in matches:
    for h in m['hands']:
        if h.get('auction_won') is True:
            won_auction_hands.append(h)
        elif h.get('auction_won') is False:
            lost_auction_hands.append(h)

if won_auction_hands:
    avg_bid_won = sum(h['our_bid']
                      for h in won_auction_hands) / len(won_auction_hands)
    avg_pnl_won = sum(h.get('pnl', 0)
                      for h in won_auction_hands) / len(won_auction_hands)
    print(
        f"  When WE win auction: {len(won_auction_hands)} hands, avg bid={avg_bid_won:.1f}, avg P&L={avg_pnl_won:+.1f}")
if lost_auction_hands:
    avg_bid_lost = sum(h['our_bid']
                       for h in lost_auction_hands) / len(lost_auction_hands)
    avg_pnl_lost = sum(h.get('pnl', 0)
                       for h in lost_auction_hands) / len(lost_auction_hands)
    print(
        f"  When OPP wins auction: {len(lost_auction_hands)} hands, avg bid={avg_bid_lost:.1f}, avg P&L={avg_pnl_lost:+.1f}")

# What if we had bid 0 on all 51-100 bids?
high_bids = [h for h in won_auction_hands if h['our_bid'] > 50]
if high_bids:
    wasted = sum(h['our_bid'] - 50 for h in high_bids)
    avg_waste = wasted / len(high_bids)
    high_pnl = sum(h.get('pnl', 0) for h in high_bids)
    print(f"\n  High bids (>50) that WON: {len(high_bids)} hands")
    print(
        f"  Extra chips spent (over 50): {wasted} total, {avg_waste:.1f}/hand")
    print(
        f"  P&L of these hands: {high_pnl:+.0f} ({high_pnl/len(high_bids):+.1f}/hand)")

    # Hands where opp bid < 50 and we bid > 50 (would have won with 50 too)
    could_cap = [h for h in high_bids if h['opp_bid'] < 50]
    cant_cap = [h for h in high_bids if h['opp_bid'] >= 50]
    print(
        f"  Would still win with cap=50: {len(could_cap)} hands (opp bid < 50)")
    print(f"  Would LOSE with cap=50: {len(cant_cap)} hands (opp bid >= 50)")
    if could_cap:
        saved = sum(h['our_bid'] - 50 for h in could_cap)
        print(
            f"  Chips saved by capping (still winning): {saved} ({saved/len(could_cap):.1f}/hand)")
    if cant_cap:
        # These would flip from won to lost
        lost_info_pnl = sum(h.get('pnl', 0) for h in cant_cap)
        print(f"  Hands that would flip to opp-wins: {len(cant_cap)}")
        print(
            f"  Their current P&L: {lost_info_pnl:+.0f} ({lost_info_pnl/max(1, len(cant_cap)):+.1f}/hand)")
        # Estimate P&L if we had lost those auctions
        # Using avg P&L when we lose auction as baseline
        if lost_auction_hands:
            est_pnl_if_lost = avg_pnl_lost * len(cant_cap)
            print(
                f"  Estimated P&L if we'd lost those: {est_pnl_if_lost:+.0f} ({avg_pnl_lost:+.1f}/hand)")
            delta = est_pnl_if_lost - lost_info_pnl + \
                saved if could_cap else est_pnl_if_lost - lost_info_pnl
            print(
                f"  Net EV change from cap=50: {delta:+.0f} (chips saved + EV shift)")

print()

# ════════════════════════════════════════════════════════════════
# Q2: MATCH-LEVEL CORRELATION — AUCTION SPEND VS OUTCOME
# ════════════════════════════════════════════════════════════════
print("=" * 80)
print("Q2: MATCH-LEVEL AUCTION SPEND vs OUTCOME")
print("=" * 80)

for m in matches:
    total_bid = sum(h.get('our_bid', 0) for h in m['hands'])
    auctions_won = sum(1 for h in m['hands'] if h.get('auction_won') is True)
    m['total_bid'] = total_bid
    m['auctions_won'] = auctions_won

wins = sorted([m for m in matches if m['bankroll'] > 0],
              key=lambda x: x['bankroll'])
losses = sorted([m for m in matches if m['bankroll'] <= 0],
                key=lambda x: x['bankroll'])

print(f"\n  Wins ({len(wins)} matches):")
print(
    f"    Avg total bid/match: {sum(m['total_bid'] for m in wins)/max(1, len(wins)):.0f}")
print(
    f"    Avg auctions won/match: {sum(m['auctions_won'] for m in wins)/max(1, len(wins)):.0f}")

print(f"\n  Losses ({len(losses)} matches):")
print(
    f"    Avg total bid/match: {sum(m['total_bid'] for m in losses)/max(1, len(losses)):.0f}")
print(
    f"    Avg auctions won/match: {sum(m['auctions_won'] for m in losses)/max(1, len(losses)):.0f}")

# Quartile analysis
sorted_by_bid = sorted(matches, key=lambda x: x['total_bid'])
q_size = len(sorted_by_bid) // 4
for qi in range(4):
    q = sorted_by_bid[qi*q_size:(qi+1) *
                      q_size] if qi < 3 else sorted_by_bid[qi*q_size:]
    if not q:
        continue
    avg_bid = sum(m['total_bid'] for m in q) / len(q)
    avg_bank = sum(m['bankroll'] for m in q) / len(q)
    avg_sig = sum(sigmoid(m['bankroll']) for m in q) / len(q)
    w = sum(1 for m in q if m['bankroll'] > 0)
    print(f"  Q{qi+1} (avg bid {avg_bid:>6.0f}): avg bankroll={avg_bank:>+8.0f}  avg sig={avg_sig:.4f}  WR={w}/{len(q)}")

print()

# ════════════════════════════════════════════════════════════════
# Q3: BB RIVER CALLS — FULL BREAKDOWN
# ════════════════════════════════════════════════════════════════
print("=" * 80)
print("Q3: BB RIVER CALLS — DETAILED BREAKDOWN")
print("=" * 80)

bb_river_calls = []
sb_river_calls = []
for m in matches:
    for h in m['hands']:
        if h.get('final_street') != 'river':
            continue
        if 'pnl' not in h:
            continue
        acts = h.get('actions', {}).get('river', [])
        our_call_on_river = any(
            a['who'] == 'us' and a['act'] == 'call' for a in acts)
        if not our_call_on_river:
            continue
        entry = {'pnl': h['pnl'], 'cat': h.get('hand_cat', 'unknown'),
                 'bb': h.get('we_are_bb', False), 'opp': m['opp']}
        # Get call size
        for a in acts:
            if a['who'] == 'us' and a['act'] == 'call':
                entry['call_amt'] = a['amt']
                break
        if h.get('we_are_bb'):
            bb_river_calls.append(entry)
        else:
            sb_river_calls.append(entry)

print(f"\n  BB river calls: {len(bb_river_calls)}")
print(f"  SB river calls: {len(sb_river_calls)}")

# BB by hand category
print("\n  BB river calls by hand category:")
cats = defaultdict(list)
for c in bb_river_calls:
    cats[c['cat']].append(c['pnl'])
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
    if cat not in cats:
        continue
    pnls = cats[cat]
    wins = sum(1 for p in pnls if p > 0)
    total = sum(pnls)
    print(f"    {cat:>12}: {len(pnls):>4} calls  WR={wins}/{len(pnls)} ({100*wins/max(1, len(pnls)):.0f}%)  P&L={total:>+8.0f}  ({total/max(1, len(pnls)):>+7.1f}/call)")

# SB by hand category
print("\n  SB river calls by hand category:")
cats = defaultdict(list)
for c in sb_river_calls:
    cats[c['cat']].append(c['pnl'])
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
    if cat not in cats:
        continue
    pnls = cats[cat]
    wins = sum(1 for p in pnls if p > 0)
    total = sum(pnls)
    print(f"    {cat:>12}: {len(pnls):>4} calls  WR={wins}/{len(pnls)} ({100*wins/max(1, len(pnls)):.0f}%)  P&L={total:>+8.0f}  ({total/max(1, len(pnls)):>+7.1f}/call)")

print()

# ════════════════════════════════════════════════════════════════
# Q4: LOW_PAIR RIVER BETTING P&L (including fold equity)
# ════════════════════════════════════════════════════════════════
print("=" * 80)
print("Q4: RIVER BETTING BY HAND CATEGORY (including fold equity)")
print("=" * 80)

river_bets_by_cat = defaultdict(lambda: {'bet': 0, 'fold': 0, 'call': 0, 'raise': 0,
                                         'pnl_fold': 0, 'pnl_call': 0, 'pnl_raise': 0})
for m in matches:
    for h in m['hands']:
        if h.get('final_street') != 'river':
            continue
        if 'pnl' not in h:
            continue
        acts = h.get('actions', {}).get('river', [])
        our_bet = any(a['who'] == 'us' and a['act']
                      in ('bet', 'raise') for a in acts)
        if not our_bet:
            continue
        cat = h.get('hand_cat', 'unknown')
        # What did opp do in response?
        opp_response = None
        found_our_bet = False
        for a in acts:
            if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
                found_our_bet = True
            elif found_our_bet and a['who'] == 'opp':
                opp_response = a['act']
                break
        d = river_bets_by_cat[cat]
        d['bet'] += 1
        if opp_response == 'fold':
            d['fold'] += 1
            d['pnl_fold'] += h['pnl']
        elif opp_response == 'call':
            d['call'] += 1
            d['pnl_call'] += h['pnl']
        elif opp_response in ('raise', 'bet'):
            d['raise'] += 1
            d['pnl_raise'] += h['pnl']
        else:
            d['call'] += 1
            d['pnl_call'] += h['pnl']

print(f"\n  {'Category':>12} {'Bets':>5} {'Folds':>5} {'Calls':>5} {'Raises':>5} "
      f"{'FoldP&L':>9} {'CallP&L':>9} {'TotalP&L':>10} {'$/bet':>8}")
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house', 'monster']:
    if cat not in river_bets_by_cat:
        continue
    d = river_bets_by_cat[cat]
    total_pnl = d['pnl_fold'] + d['pnl_call'] + d['pnl_raise']
    per = total_pnl / max(1, d['bet'])
    print(f"  {cat:>12} {d['bet']:>5} {d['fold']:>5} {d['call']:>5} {d['raise']:>5} "
          f"{d['pnl_fold']:>+9.0f} {d['pnl_call']:>+9.0f} {total_pnl:>+10.0f} {per:>+8.1f}")

print()

# ════════════════════════════════════════════════════════════════
# Q5: RIVER FOLDS WITH TWO_PAIR — COST ANALYSIS
# ════════════════════════════════════════════════════════════════
print("=" * 80)
print("Q5: RIVER FOLDS WITH TWO_PAIR — WHAT WE GIVE UP")
print("=" * 80)

tp_folds = []
tp_calls = []
for m in matches:
    for h in m['hands']:
        if h.get('final_street') != 'river':
            continue
        if 'pnl' not in h:
            continue
        if h.get('hand_cat') != 'two_pair':
            continue
        acts = h.get('actions', {}).get('river', [])
        our_fold = any(a['who'] == 'us' and a['act'] == 'fold' for a in acts)
        our_call = any(a['who'] == 'us' and a['act'] == 'call' for a in acts)
        if our_fold:
            tp_folds.append(h)
        elif our_call:
            tp_calls.append(h)

print(f"\n  Two_pair river FOLDS: {len(tp_folds)}")
if tp_folds:
    total_lost = sum(h['pnl'] for h in tp_folds)
    print(
        f"  Total P&L (sunk cost lost): {total_lost:>+.0f} ({total_lost/len(tp_folds):+.1f}/fold)")
print(f"\n  Two_pair river CALLS: {len(tp_calls)}")
if tp_calls:
    total_call = sum(h['pnl'] for h in tp_calls)
    wins = sum(1 for h in tp_calls if h['pnl'] > 0)
    print(
        f"  WR: {wins}/{len(tp_calls)} ({100*wins/max(1, len(tp_calls)):.1f}%)")
    print(
        f"  Total P&L: {total_call:>+.0f} ({total_call/len(tp_calls):+.1f}/call)")

# By position
for pos_name, is_bb in [('BB', True), ('SB', False)]:
    folds = [h for h in tp_folds if h.get('we_are_bb') == is_bb]
    calls = [h for h in tp_calls if h.get('we_are_bb') == is_bb]
    if folds or calls:
        print(f"\n  {pos_name}: {len(folds)} folds (P&L={sum(h['pnl'] for h in folds):+.0f}), "
              f"{len(calls)} calls (WR={sum(1 for h in calls if h['pnl'] > 0)}/{len(calls)}, "
              f"P&L={sum(h['pnl'] for h in calls):+.0f})")

print()

# ════════════════════════════════════════════════════════════════
# Q6: PER-OPPONENT-TYPE ANALYSIS — WHERE DO WE LOSE?
# ════════════════════════════════════════════════════════════════
print("=" * 80)
print("Q6: PER-OPPONENT RIVER ANALYSIS (losses only)")
print("=" * 80)

for m in sorted(matches, key=lambda x: x['bankroll']):
    if m['bankroll'] >= 0:
        continue
    opp = m['opp']
    river_hands = [h for h in m['hands'] if h.get(
        'final_street') == 'river' and 'pnl' in h]
    river_pnl = sum(h['pnl'] for h in river_hands)

    # River actions breakdown
    r_folds = [h for h in river_hands if any(a['who'] == 'us' and a['act'] == 'fold'
               for a in h.get('actions', {}).get('river', []))]
    r_calls = [h for h in river_hands if any(a['who'] == 'us' and a['act'] == 'call'
               for a in h.get('actions', {}).get('river', []))]
    r_bets = [h for h in river_hands if any(a['who'] == 'us' and a['act'] in ('bet', 'raise')
              for a in h.get('actions', {}).get('river', []))]

    fold_pnl = sum(h['pnl'] for h in r_folds)
    call_pnl = sum(h['pnl'] for h in r_calls)
    bet_pnl = sum(h['pnl'] for h in r_bets)

    # Auction stats
    avg_bid = sum(h.get('our_bid', 0)
                  for h in m['hands']) / max(1, len(m['hands']))

    print(
        f"\n  vs {opp:30s} raw={m['bankroll']:>+7.0f}  river_pnl={river_pnl:>+7.0f}")
    print(f"    River: {len(river_hands)} hands  folds={len(r_folds)}({fold_pnl:+.0f})  "
          f"calls={len(r_calls)}({call_pnl:+.0f})  bets={len(r_bets)}({bet_pnl:+.0f})")
    print(f"    Avg bid: {avg_bid:.0f}  Auctions won: {m['auctions_won']}")

    # What hands do we lose big on river?
    big_river_losses = [h for h in river_hands if h['pnl'] < -500]
    if big_river_losses:
        cats = Counter(h.get('hand_cat', '?') for h in big_river_losses)
        print(
            f"    Big river losses(>500): {len(big_river_losses)}  cats: {dict(cats)}")

print()

# ════════════════════════════════════════════════════════════════
# Q7: CANDIDATE FIX EV ESTIMATION
# ════════════════════════════════════════════════════════════════
print("=" * 80)
print("Q7: CANDIDATE FIX EV ESTIMATION")
print("=" * 80)

# Fix A: Cap auction at 50
print("\n  FIX A: Cap auction bids at 50")
fix_a_savings = 0
fix_a_lost_auctions = 0
fix_a_lost_pnl = 0
for m in matches:
    for h in m['hands']:
        bid = h.get('our_bid', 0)
        opp_bid = h.get('opp_bid', 0)
        if bid > 50:
            if opp_bid < 50:
                # Would still win, save excess
                fix_a_savings += (bid - 50)
            elif opp_bid >= 50:
                # Would lose auction instead
                fix_a_lost_auctions += 1
                # Current P&L minus estimated P&L if lost auction
                fix_a_lost_pnl += h.get('pnl', 0)
print(f"  Chips saved (still win auction): {fix_a_savings}")
print(f"  Auctions that would flip: {fix_a_lost_auctions}")
if lost_auction_hands:
    print(f"  Current P&L of flipped hands: {fix_a_lost_pnl:+.0f}")
    est_loss = avg_pnl_lost * fix_a_lost_auctions
    print(f"  Est P&L if they'd been lost auctions: {est_loss:+.0f}")
    net = fix_a_savings + (est_loss - fix_a_lost_pnl)
    print(
        f"  NET ESTIMATED EV CHANGE: {net:+.0f} chips over {len(matches)} matches = {net/len(matches):+.1f}/match")

# Fix B: Cap auction at 25
print("\n  FIX B: Cap auction bids at 25")
fix_b_savings = 0
fix_b_lost = 0
fix_b_lost_pnl = 0
for m in matches:
    for h in m['hands']:
        bid = h.get('our_bid', 0)
        opp_bid = h.get('opp_bid', 0)
        if bid > 25:
            if opp_bid < 25:
                fix_b_savings += (bid - 25)
            elif opp_bid >= 25:
                fix_b_lost += 1
                fix_b_lost_pnl += h.get('pnl', 0)
print(f"  Chips saved (still win): {fix_b_savings}")
print(f"  Auctions that would flip: {fix_b_lost}")
if lost_auction_hands:
    est_loss = avg_pnl_lost * fix_b_lost
    net = fix_b_savings + (est_loss - fix_b_lost_pnl)
    print(
        f"  NET ESTIMATED EV CHANGE: {net:+.0f} chips = {net/len(matches):+.1f}/match")

# Fix C: Bid 0 always (never participate)
print("\n  FIX C: Always bid 0 (never win auction)")
all_auction_pnl_won = sum(h.get('pnl', 0) for h in won_auction_hands)
all_auction_pnl_lost = sum(h.get('pnl', 0) for h in lost_auction_hands)
total_bids_paid = sum(h['our_bid']
                      for h in won_auction_hands)  # chips spent winning
print(
    f"  Current: Won {len(won_auction_hands)} auctions, P&L={all_auction_pnl_won:+.0f}, bids paid={total_bids_paid}")
print(
    f"  Current: Lost {len(lost_auction_hands)} auctions, P&L={all_auction_pnl_lost:+.0f}")
# If bid 0: we'd lose ALL auctions. Assuming same P&L rate as current lost auctions
est_all_lost = avg_pnl_lost * \
    (len(won_auction_hands) + len(lost_auction_hands))
savings = total_bids_paid
delta = est_all_lost + savings - (all_auction_pnl_won + all_auction_pnl_lost)
print(
    f"  Est total P&L if all lost: {est_all_lost:+.0f} + saved bids {savings}")
print(
    f"  NET ESTIMATED EV CHANGE: {delta:+.0f} chips = {delta/len(matches):+.1f}/match")

# Fix D: Tighten BB river calling further (+0.03 more on top of V20's +0.05)
print("\n  FIX D: Further tighten BB river calls (already +0.05, add +0.03 more)")
# Look at BB calls that narrowly pass current threshold
bb_marginal_calls = []
for c in bb_river_calls:
    bb_marginal_calls.append(c)
if bb_river_calls:
    bb_total = sum(c['pnl'] for c in bb_river_calls)
    bb_wins = sum(1 for c in bb_river_calls if c['pnl'] > 0)
    print(f"  Current BB river calls: {len(bb_river_calls)}, WR={bb_wins}/{len(bb_river_calls)} "
          f"({100*bb_wins/max(1, len(bb_river_calls)):.1f}%), P&L={bb_total:+.0f}")
    # If we removed bottom 20% of calls
    est_removed = len(bb_river_calls) // 5
    # These are likely the worst calls
    sorted_bb = sorted(bb_river_calls, key=lambda x: x['pnl'])
    worst_20 = sorted_bb[:est_removed]
    worst_pnl = sum(c['pnl'] for c in worst_20)
    print(
        f"  Bottom 20% of BB calls ({est_removed} calls): P&L={worst_pnl:+.0f}")
    print(
        f"  If removed: save {abs(worst_pnl)} but lose any future EV from those spots")

print()

# ════════════════════════════════════════════════════════════════
# Q8: CONFIDENCE CHECK — DUPLICATE DETECTION
# ════════════════════════════════════════════════════════════════
print("=" * 80)
print("Q8: DUPLICATE MATCH DETECTION")
print("=" * 80)

seen = {}
dupes = 0
unique_matches = []
for m in matches:
    key = (m['opp'], m['bankroll'])
    if key in seen:
        dupes += 1
    else:
        seen[key] = True
        unique_matches.append(m)

print(f"  Total matches: {len(matches)}")
print(f"  Unique (by opp+bankroll): {len(unique_matches)}")
print(f"  Likely duplicates: {dupes}")

# Recalculate key metrics on unique only
if unique_matches:
    w = sum(1 for m in unique_matches if m['bankroll'] > 0)
    l = len(unique_matches) - w
    avg_sig = sum(sigmoid(m['bankroll'])
                  for m in unique_matches) / len(unique_matches)
    total_bank = sum(m['bankroll'] for m in unique_matches)
    print(
        f"\n  UNIQUE ONLY: {w}W-{l}L  avg sig={avg_sig:.4f}  raw={total_bank:+.0f}")

    # Re-estimate Fix A on unique
    fix_a_unique = 0
    fix_a_flip = 0
    for m in unique_matches:
        for h in m['hands']:
            bid = h.get('our_bid', 0)
            if bid > 50:
                if h.get('opp_bid', 0) < 50:
                    fix_a_unique += (bid - 50)
                else:
                    fix_a_flip += 1
    print(
        f"\n  Fix A (cap 50) on unique: save {fix_a_unique} chips, {fix_a_flip} flipped auctions")
    print(
        f"  = {fix_a_unique/len(unique_matches):.0f} chips saved/match (guaranteed minimum)")

print()
print("=" * 80)
print("ANALYSIS COMPLETE")
print("=" * 80)
