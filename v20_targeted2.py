"""
V20 Targeted Deep-Dive — correct log format parsing.
"""
import os
import re
import glob
import math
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
    return (0, '?')


def hand_category(hole, board):
    if not hole or not board or len(board) < 3:
        return 'unknown'
    all_ranks = [parse_card(c)[0] for c in hole] + \
        [parse_card(c)[0] for c in board]
    all_suits = [parse_card(c)[1] for c in hole] + \
        [parse_card(c)[1] for c in board]
    rc = Counter(all_ranks)
    sc = Counter(all_suits)
    pairs = sum(1 for v in rc.values() if v == 2)
    trips = sum(1 for v in rc.values() if v == 3)
    quads = sum(1 for v in rc.values() if v == 4)
    if quads > 0:
        return "quads"
    if trips > 0 and pairs > 0:
        return "full_house"
    su = sorted(set(all_ranks))
    has_str = False
    for i in range(len(su)-4):
        if su[i+4]-su[i] == 4:
            has_str = True
    if {14, 2, 3, 4, 5}.issubset(set(all_ranks)):
        has_str = True
    if any(v >= 5 for v in sc.values()):
        return "straight_flush" if has_str else "flush"
    if has_str:
        return "straight"
    if trips > 0:
        return "trips"
    if pairs >= 2:
        return "two_pair"
    if pairs == 1:
        br = sorted([parse_card(c)[0] for c in board], reverse=True)
        hr = [parse_card(c)[0] for c in hole]
        pr = None
        for r in hr:
            if r in [parse_card(c)[0] for c in board]:
                pr = r
                break
        if pr is None:
            pr = hr[0]
        if br and pr >= br[0]:
            return "top_pair"
        elif len(br) > 1 and pr >= br[1]:
            return "mid_pair"
        else:
            return "low_pair"
    return "high_card"


def parse_all_logs():
    files = glob.glob(os.path.join(LOG_DIR, "*.log"))
    print(f"Parsing {len(files)} log files...")
    matches = []
    for fp in files:
        with open(fp, 'r', errors='replace') as f:
            text = f.read()
        # First line has player names
        first_line = text.split('\n')[0]
        # Format: "2026-03-06 20:02:13 BotA vs BotB"
        vs_m = re.search(r'(\S+)\s+vs\s+(\S+)', first_line)
        if not vs_m:
            continue
        p1, p2 = vs_m.group(1), vs_m.group(2)
        if OUR_BOT not in (p1, p2):
            continue
        opp = p2 if p1 == OUR_BOT else p1
        our_idx = 0 if p1 == OUR_BOT else 1

        # Split into rounds
        rounds = re.split(r'Round #(\d+)', text)
        match_data = {'opp': opp, 'hands': [], 'file': os.path.basename(fp)}

        for i in range(1, len(rounds)-1, 2):
            rnum = int(rounds[i])
            rtext = rounds[i+1]
            hd = parse_hand(rtext, OUR_BOT, opp)
            if hd:
                hd['round'] = rnum
                match_data['hands'].append(hd)

        if match_data['hands']:
            # Compute bankroll from awards
            total_award = sum(h.get('our_award', 0)
                              for h in match_data['hands'])
            match_data['bankroll'] = total_award
            matches.append(match_data)

    print(f"Parsed {len(matches)} matches")
    return matches


def parse_hand(text, our_bot, opp_name):
    hd = {}
    lines = text.strip().split('\n')

    # Position: who posts big blind (20)?
    hd['we_are_bb'] = False
    for line in lines:
        if 'posts blind: 20' in line:
            if our_bot in line:
                hd['we_are_bb'] = True
            break

    # Hole cards: "X received [Ah Kd]"
    for line in lines:
        m = re.match(r'(\S+)\s+received\s+\[([^\]]+)\]', line)
        if m and m.group(1) == our_bot:
            hd['hole'] = m.group(2).strip().split()
            break
    if 'hole' not in hd:
        hd['hole'] = []

    # Board: take the LAST board line for each street
    board = []
    for line in lines:
        bm = re.match(r'(?:Flop|Turn|River)\s+\[([^\]]+)\]', line)
        if bm:
            board = bm.group(1).strip().split()
    hd['board'] = board

    # Final street
    has_river = any(re.match(r'River\s+\[', l) for l in lines)
    has_turn = any(re.match(r'Turn\s+\[', l) for l in lines)
    has_flop = any(re.match(r'Flop\s+\[', l) for l in lines)
    if has_river:
        hd['final_street'] = 'river'
    elif has_turn:
        hd['final_street'] = 'turn'
    elif has_flop:
        hd['final_street'] = 'flop'
    else:
        hd['final_street'] = 'preflop'

    # Awards
    our_award = 0
    for line in lines:
        am = re.match(r'(\S+)\s+awarded\s+(-?\d+)', line)
        if am and am.group(1) == our_bot:
            our_award = int(am.group(2))
    hd['our_award'] = our_award

    # Auction bids
    hd['our_bid'] = 0
    hd['opp_bid'] = 0
    for line in lines:
        bm = re.match(r'(\S+)\s+bids\s+(\d+)', line)
        if bm:
            if bm.group(1) == our_bot:
                hd['our_bid'] = int(bm.group(2))
            else:
                hd['opp_bid'] = int(bm.group(2))

    # Who won auction?
    hd['auction_won'] = None
    for line in lines:
        if 'won the auction' in line:
            if our_bot in line:
                hd['auction_won'] = True
            else:
                hd['auction_won'] = False
            break

    # Revealed card
    hd['revealed'] = []
    for line in lines:
        rm = re.search(r'was revealed\s+\[([^\]]+)\]', line)
        if rm:
            hd['revealed'] = rm.group(1).strip().split()
            break

    # Actions per street
    hd['actions'] = {}
    current_street = 'preflop'
    for line in lines:
        if re.match(r'Flop\s+\[', line):
            current_street = 'flop'
        elif re.match(r'Turn\s+\[', line):
            current_street = 'turn'
        elif re.match(r'River\s+\[', line):
            current_street = 'river'

        am = re.match(
            r'(\S+)\s+(folds|checks|calls|bets\s+\d+|raises\s+to\s+\d+)', line)
        if am:
            actor = am.group(1)
            action_str = am.group(2)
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

            if current_street not in hd['actions']:
                hd['actions'][current_street] = []
            hd['actions'][current_street].append(
                {'who': who, 'act': act, 'amt': amt})

    # Hand category
    if hd['hole'] and hd['board'] and len(hd['board']) >= 3:
        hd['hand_cat'] = hand_category(hd['hole'], hd['board'])
    else:
        hd['hand_cat'] = 'unknown'

    # Track which streets opponent bet on
    hd['opp_bet_streets'] = set()
    for street, acts in hd['actions'].items():
        if any(a['who'] == 'opp' and a['act'] in ('bet', 'raise') for a in acts):
            hd['opp_bet_streets'].add(street)

    return hd


# ═══════════════════════════════════════════════════════════
matches = parse_all_logs()
total_hands = sum(len(m['hands']) for m in matches)
print(f"Total hands: {total_hands}\n")

# ═══════════════════════════════════════════════════════════
# Q1: AUCTION ROI BY BID BUCKET
# ═══════════════════════════════════════════════════════════
print("="*80)
print("Q1: AUCTION ROI BY BID BUCKET")
print("="*80)

all_auction_hands = []
for m in matches:
    for h in m['hands']:
        if h['our_bid'] > 0 or h['opp_bid'] > 0:
            all_auction_hands.append(h)

won_auc = [h for h in all_auction_hands if h.get('auction_won') is True]
lost_auc = [h for h in all_auction_hands if h.get('auction_won') is False]
no_auc = [h for h in all_auction_hands if h.get('auction_won') is None]

print(
    f"  Auction hands: {len(all_auction_hands)} (won={len(won_auc)}, lost={len(lost_auc)}, none={len(no_auc)})")

if won_auc:
    avg_bid_won = sum(h['our_bid'] for h in won_auc) / len(won_auc)
    avg_pnl_won = sum(h['our_award'] for h in won_auc) / len(won_auc)
    print(
        f"  Won auction: avg bid={avg_bid_won:.1f}, avg P&L={avg_pnl_won:+.1f}/hand, total={sum(h['our_award'] for h in won_auc):+.0f}")

if lost_auc:
    avg_bid_lost = sum(h['our_bid'] for h in lost_auc) / len(lost_auc)
    avg_pnl_lost = sum(h['our_award'] for h in lost_auc) / len(lost_auc)
    print(
        f"  Lost auction: avg bid={avg_bid_lost:.1f}, avg P&L={avg_pnl_lost:+.1f}/hand, total={sum(h['our_award'] for h in lost_auc):+.0f}")

buckets = [(1, 10), (11, 25), (26, 50), (51, 75), (76, 100)]
print("\n  By our bid bucket (when we WIN auction):")
for lo, hi in buckets:
    subset = [h for h in won_auc if lo <= h['our_bid'] <= hi]
    if not subset:
        continue
    tpnl = sum(h['our_award'] for h in subset)
    avg = tpnl/len(subset)
    avg_bid = sum(h['our_bid'] for h in subset)/len(subset)
    print(f"    Bid {lo:>3}-{hi:>3}: {len(subset):>5} hands  avg_bid={avg_bid:>5.1f}  P&L={tpnl:>+9.0f}  ({avg:>+7.1f}/hand)")

print("\n  By our bid bucket (when we LOSE auction):")
for lo, hi in buckets:
    subset = [h for h in lost_auc if lo <= h['our_bid'] <= hi]
    if not subset:
        continue
    tpnl = sum(h['our_award'] for h in subset)
    avg = tpnl/len(subset)
    print(
        f"    Bid {lo:>3}-{hi:>3}: {len(subset):>5} hands  P&L={tpnl:>+9.0f}  ({avg:>+7.1f}/hand)")

# Key question: What if we capped at 50?
print("\n  SIMULATION: What if we capped bids at 50?")
cap_values = [25, 40, 50, 60, 75]
for cap in cap_values:
    chips_saved = 0
    flipped_hands = []
    still_won = []
    for h in won_auc:
        if h['our_bid'] > cap:
            if h['opp_bid'] < cap:
                chips_saved += (h['our_bid'] - cap)
                still_won.append(h)
            elif h['opp_bid'] == cap:
                # Tie - could go either way, count as half-flip
                chips_saved += (h['our_bid'] - cap)
                # Assume we'd lose tie
                flipped_hands.append(h)
            else:
                flipped_hands.append(h)

    flipped_pnl = sum(h['our_award'] for h in flipped_hands)
    # Estimate: if those became lost auctions
    if lost_auc:
        est_lost_pnl = avg_pnl_lost * len(flipped_hands)
    else:
        est_lost_pnl = 0

    net = chips_saved + (est_lost_pnl - flipped_pnl)
    per_match = net / max(1, len(matches))
    print(f"    Cap={cap:>3}: save {chips_saved:>6} chips, flip {len(flipped_hands):>4} auctions, "
          f"net EV={net:>+8.0f} ({per_match:>+6.1f}/match)")

print()

# ═══════════════════════════════════════════════════════════
# Q2: MATCH-LEVEL — BID SPEND vs OUTCOME
# ═══════════════════════════════════════════════════════════
print("="*80)
print("Q2: MATCH-LEVEL BID SPEND vs OUTCOME")
print("="*80)

for m in matches:
    m['total_bid'] = sum(h['our_bid'] for h in m['hands'])
    m['auctions_won'] = sum(1 for h in m['hands']
                            if h.get('auction_won') is True)
    m['auctions_total'] = sum(1 for h in m['hands']
                              if h.get('auction_won') is not None)

wins = [m for m in matches if m['bankroll'] > 0]
losses = [m for m in matches if m['bankroll'] <= 0]

if wins:
    print(f"\n  Wins ({len(wins)}): avg bid/match={sum(m['total_bid'] for m in wins)/len(wins):.0f}, "
          f"avg auctions_won={sum(m['auctions_won'] for m in wins)/len(wins):.0f}/{sum(m['auctions_total'] for m in wins)/len(wins):.0f}")
if losses:
    print(f"  Losses ({len(losses)}): avg bid/match={sum(m['total_bid'] for m in losses)/len(losses):.0f}, "
          f"avg auctions_won={sum(m['auctions_won'] for m in losses)/len(losses):.0f}/{sum(m['auctions_total'] for m in losses)/len(losses):.0f}")

# Quartiles by bid total
srt = sorted(matches, key=lambda x: x['total_bid'])
qs = len(srt)//4
print("\n  Quartiles by total bid spend:")
for qi in range(4):
    q = srt[qi*qs:(qi+1)*qs] if qi < 3 else srt[qi*qs:]
    if not q:
        continue
    ab = sum(m['total_bid'] for m in q)/len(q)
    abank = sum(m['bankroll'] for m in q)/len(q)
    asig = sum(sigmoid(m['bankroll']) for m in q)/len(q)
    w = sum(1 for m in q if m['bankroll'] > 0)
    print(
        f"    Q{qi+1} (avg bid {ab:>7.0f}): bankroll={abank:>+8.0f}  sig={asig:.4f}  WR={w}/{len(q)}")

print()

# ═══════════════════════════════════════════════════════════
# Q3: BB vs SB RIVER P&L DETAILED
# ═══════════════════════════════════════════════════════════
print("="*80)
print("Q3: BB vs SB RIVER DETAIL")
print("="*80)

for pos_name, is_bb in [('BB', True), ('SB', False)]:
    river_hands = []
    for m in matches:
        for h in m['hands']:
            if h['final_street'] == 'river' and h.get('we_are_bb') == is_bb:
                river_hands.append(h)

    total_pnl = sum(h['our_award'] for h in river_hands)
    per_h = total_pnl / max(1, len(river_hands))

    # Split by our action on river
    r_folds = [h for h in river_hands if 'river' in h['actions'] and
               any(a['who'] == 'us' and a['act'] == 'fold' for a in h['actions']['river'])]
    r_calls = [h for h in river_hands if 'river' in h['actions'] and
               any(a['who'] == 'us' and a['act'] == 'call' for a in h['actions']['river'])]
    r_bets = [h for h in river_hands if 'river' in h['actions'] and
              any(a['who'] == 'us' and a['act'] in ('bet', 'raise') for a in h['actions']['river'])]
    r_checks = [h for h in river_hands if 'river' in h['actions'] and
                all(a['act'] in ('check',) for a in h['actions']['river'] if a['who'] == 'us') and
                not any(a['who'] == 'us' and a['act'] in ('fold', 'call', 'bet', 'raise') for a in h['actions']['river'])]

    print(f"\n  {pos_name}: {len(river_hands)} river hands  P&L={total_pnl:>+.0f} ({per_h:>+.1f}/hand)")

    if r_folds:
        fp = sum(h['our_award'] for h in r_folds)
        print(
            f"    Folds: {len(r_folds):>5}  P&L={fp:>+9.0f} ({fp/len(r_folds):>+7.1f}/fold)")
    if r_calls:
        cp = sum(h['our_award'] for h in r_calls)
        cw = sum(1 for h in r_calls if h['our_award'] > 0)
        print(
            f"    Calls: {len(r_calls):>5}  P&L={cp:>+9.0f} ({cp/len(r_calls):>+7.1f}/call)  WR={cw}/{len(r_calls)} ({100*cw/len(r_calls):.0f}%)")
        # By hand cat
        cats = defaultdict(list)
        for h in r_calls:
            cats[h['hand_cat']].append(h['our_award'])
        for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
            if cat not in cats:
                continue
            ps = cats[cat]
            w = sum(1 for p in ps if p > 0)
            t = sum(ps)
            print(
                f"      {cat:>12}: {len(ps):>3} calls  WR={w}/{len(ps)} ({100*w/max(1, len(ps)):>3.0f}%)  P&L={t:>+7.0f} ({t/len(ps):>+7.1f}/call)")
    if r_bets:
        bp = sum(h['our_award'] for h in r_bets)
        print(
            f"    Bets:  {len(r_bets):>5}  P&L={bp:>+9.0f} ({bp/len(r_bets):>+7.1f}/bet)")

print()

# ═══════════════════════════════════════════════════════════
# Q4: RIVER BETTING BY HAND (fold equity breakdown)
# ═══════════════════════════════════════════════════════════
print("="*80)
print("Q4: RIVER BETTING — OPP RESPONSE BY OUR HAND")
print("="*80)

rbet_data = defaultdict(lambda: {'n': 0, 'fold': 0, 'call': 0,
                        'raise': 0, 'pnl_f': 0, 'pnl_c': 0, 'pnl_r': 0, 'call_wins': 0})
for m in matches:
    for h in m['hands']:
        if h['final_street'] != 'river':
            continue
        acts = h.get('actions', {}).get('river', [])
        our_bet = False
        opp_resp = None
        for a in acts:
            if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
                our_bet = True
            elif our_bet and a['who'] == 'opp':
                opp_resp = a['act']
                break
        if not our_bet:
            continue
        cat = h['hand_cat']
        d = rbet_data[cat]
        d['n'] += 1
        if opp_resp == 'fold':
            d['fold'] += 1
            d['pnl_f'] += h['our_award']
        elif opp_resp == 'call':
            d['call'] += 1
            d['pnl_c'] += h['our_award']
            if h['our_award'] > 0:
                d['call_wins'] += 1
        elif opp_resp in ('raise', 'bet'):
            d['raise'] += 1
            d['pnl_r'] += h['our_award']
        else:
            d['call'] += 1
            d['pnl_c'] += h['our_award']

print(f"\n  {'Cat':>12} {'Bets':>5} {'OpFold':>6} {'OpCall':>6} {'OpRaise':>7} "
      f"{'FoldP&L':>9} {'CallP&L':>9} {'CallWR':>7} {'TotalP&L':>10} {'$/bet':>7}")
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house', 'quads']:
    if cat not in rbet_data:
        continue
    d = rbet_data[cat]
    tp = d['pnl_f']+d['pnl_c']+d['pnl_r']
    cwr = f"{100*d['call_wins']/max(1, d['call']):.0f}%" if d['call'] > 0 else "n/a"
    print(f"  {cat:>12} {d['n']:>5} {d['fold']:>6} {d['call']:>6} {d['raise']:>7} "
          f"{d['pnl_f']:>+9.0f} {d['pnl_c']:>+9.0f} {cwr:>7} {tp:>+10.0f} {tp/max(1, d['n']):>+7.1f}")

print()

# ═══════════════════════════════════════════════════════════
# Q5: TWO_PAIR RIVER FOLDS vs CALLS
# ═══════════════════════════════════════════════════════════
print("="*80)
print("Q5: TWO_PAIR RIVER FOLDS vs CALLS by position & opp barrel count")
print("="*80)

for pos_name, is_bb in [('ALL', None), ('BB', True), ('SB', False)]:
    tp_folds = []
    tp_calls = []
    for m in matches:
        for h in m['hands']:
            if h['final_street'] != 'river':
                continue
            if h['hand_cat'] != 'two_pair':
                continue
            if pos_name != 'ALL' and h.get('we_are_bb') != is_bb:
                continue
            acts = h.get('actions', {}).get('river', [])
            if any(a['who'] == 'us' and a['act'] == 'fold' for a in acts):
                tp_folds.append(h)
            elif any(a['who'] == 'us' and a['act'] == 'call' for a in acts):
                tp_calls.append(h)

    if not tp_folds and not tp_calls:
        continue

    fp = sum(h['our_award'] for h in tp_folds) if tp_folds else 0
    cp = sum(h['our_award'] for h in tp_calls) if tp_calls else 0
    cw = sum(1 for h in tp_calls if h['our_award'] > 0) if tp_calls else 0

    print(f"\n  {pos_name}:")
    print(
        f"    Folds: {len(tp_folds):>4}  P&L={fp:>+8.0f} ({fp/max(1, len(tp_folds)):>+6.1f}/fold)")
    print(f"    Calls: {len(tp_calls):>4}  P&L={cp:>+8.0f} ({cp/max(1, len(tp_calls)):>+6.1f}/call)  "
          f"WR={cw}/{len(tp_calls)} ({100*cw/max(1, len(tp_calls)):.0f}%)")

    # By opp barrel count
    for barrels in [1, 2, 3]:
        bf = [h for h in tp_folds if len(h['opp_bet_streets']) >= barrels and len(
            h['opp_bet_streets']) <= barrels]
        bc = [h for h in tp_calls if len(h['opp_bet_streets']) >= barrels and len(
            h['opp_bet_streets']) <= barrels]
        # Actually let's do >= barrels
        bf = [h for h in tp_folds if len(h['opp_bet_streets']) == barrels]
        bc = [h for h in tp_calls if len(h['opp_bet_streets']) == barrels]
        if not bf and not bc:
            continue
        bfp = sum(h['our_award'] for h in bf) if bf else 0
        bcp = sum(h['our_award'] for h in bc) if bc else 0
        bcw = sum(1 for h in bc if h['our_award'] > 0) if bc else 0
        print(
            f"    {barrels}-barrel: folds={len(bf)}({bfp:+.0f}) calls={len(bc)}({bcp:+.0f}, WR={bcw}/{len(bc)})")

print()

# ═══════════════════════════════════════════════════════════
# Q6: PER-LOSS MATCH — ROOT CAUSE
# ═══════════════════════════════════════════════════════════
print("="*80)
print("Q6: LOSS MATCH ROOT CAUSES")
print("="*80)

for m in sorted(matches, key=lambda x: x['bankroll']):
    if m['bankroll'] >= 0:
        continue
    opp = m['opp']

    # Per-street P&L
    street_pnl = defaultdict(int)
    street_count = defaultdict(int)
    for h in m['hands']:
        s = h['final_street']
        street_pnl[s] += h['our_award']
        street_count[s] += 1

    # Auction stats
    auc_won = sum(1 for h in m['hands'] if h.get('auction_won') is True)
    total_bid_spent = sum(h['our_bid']
                          for h in m['hands'] if h.get('auction_won') is True)
    auc_won_pnl = sum(h['our_award']
                      for h in m['hands'] if h.get('auction_won') is True)
    auc_lost_pnl = sum(h['our_award']
                       for h in m['hands'] if h.get('auction_won') is False)

    # River breakdown
    river_hands = [h for h in m['hands'] if h['final_street'] == 'river']
    r_fold_pnl = sum(h['our_award'] for h in river_hands
                     if 'river' in h['actions'] and any(a['who'] == 'us' and a['act'] == 'fold' for a in h['actions']['river']))
    r_call_pnl = sum(h['our_award'] for h in river_hands
                     if 'river' in h['actions'] and any(a['who'] == 'us' and a['act'] == 'call' for a in h['actions']['river']))
    r_bet_pnl = sum(h['our_award'] for h in river_hands
                    if 'river' in h['actions'] and any(a['who'] == 'us' and a['act'] in ('bet', 'raise') for a in h['actions']['river']))

    sp = ' '.join(f"{s}={street_pnl[s]:+.0f}" for s in ['preflop',
                  'flop', 'turn', 'river'] if s in street_pnl)
    print(f"\n  vs {opp:30s} raw={m['bankroll']:>+7.0f}")
    print(f"    Streets: {sp}")
    print(
        f"    Auction: won={auc_won} bid_spent={total_bid_spent} won_pnl={auc_won_pnl:+.0f} lost_pnl={auc_lost_pnl:+.0f}")
    print(
        f"    River: fold_pnl={r_fold_pnl:+.0f} call_pnl={r_call_pnl:+.0f} bet_pnl={r_bet_pnl:+.0f}")

print()

# ═══════════════════════════════════════════════════════════
# Q7: OPP FOLD EQUITY — ARE WE BETTING ENOUGH?
# ═══════════════════════════════════════════════════════════
print("="*80)
print("Q7: FOLD EQUITY BY STREET")
print("="*80)

for street in ['flop', 'turn', 'river']:
    our_bets = 0
    opp_folds = 0
    pnl_fold = 0
    pnl_cont = 0
    for m in matches:
        for h in m['hands']:
            acts = h.get('actions', {}).get(street, [])
            for i, a in enumerate(acts):
                if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
                    our_bets += 1
                    # Check opp next action
                    opp_next = None
                    for j in range(i+1, len(acts)):
                        if acts[j]['who'] == 'opp':
                            opp_next = acts[j]['act']
                            break
                    if opp_next == 'fold':
                        opp_folds += 1
                        pnl_fold += h['our_award']
                    else:
                        pnl_cont += h['our_award']
                    break  # only count first bet per street per hand

    if our_bets == 0:
        continue
    fe = 100*opp_folds/our_bets
    print(f"  {street:>7}: {our_bets:>5} bets  opp folds={opp_folds:>5} ({fe:.1f}%)  "
          f"fold_P&L={pnl_fold:>+9.0f}  cont_P&L={pnl_cont:>+9.0f}")

print()

# ═══════════════════════════════════════════════════════════
# Q8: DUPLICATE DETECTION + UNIQUE METRICS
# ═══════════════════════════════════════════════════════════
print("="*80)
print("Q8: DEDUPLICATION & CONFIDENCE")
print("="*80)

seen = {}
unique = []
for m in matches:
    key = (m['opp'], m['bankroll'])
    if key not in seen:
        seen[key] = True
        unique.append(m)

print(
    f"  Total: {len(matches)}, Unique: {len(unique)}, Dupes: {len(matches)-len(unique)}")
if unique:
    w = sum(1 for m in unique if m['bankroll'] > 0)
    l = len(unique)-w
    avg_sig = sum(sigmoid(m['bankroll']) for m in unique)/len(unique)
    total_bank = sum(m['bankroll'] for m in unique)
    print(f"  Unique: {w}W-{l}L  sig={avg_sig:.4f}  raw={total_bank:+.0f}")

# Bootstrap confidence interval
print("\n  Bootstrap 95% CI for avg sigmoid (1000 samples, unique matches):")
if len(unique) > 5:
    import random
    random.seed(42)
    boot_sigs = []
    for _ in range(1000):
        sample = [random.choice(unique) for _ in range(len(unique))]
        boot_sigs.append(sum(sigmoid(m['bankroll'])
                         for m in sample)/len(sample))
    boot_sigs.sort()
    lo = boot_sigs[25]
    hi = boot_sigs[974]
    med = boot_sigs[500]
    print(f"    Median={med:.4f}  95% CI=[{lo:.4f}, {hi:.4f}]")
    print(
        f"    Significantly above 0.50? {'YES' if lo > 0.50 else 'NO (lower bound <= 0.50)'}")

print()

# ═══════════════════════════════════════════════════════════
# FINAL SUMMARY
# ═══════════════════════════════════════════════════════════
print("="*80)
print("FINAL CANDIDATE FIX RANKING")
print("="*80)
print("""
  Each candidate is evaluated on:
    - EV impact (estimated chips/match)
    - Confidence (how sure are we it helps?)
    - Risk (could it hurt against some opponents?)
    - Server safety (did similar changes fail before?)
""")
print("  Analysis complete — review results above for fix selection.")
print("="*80)
