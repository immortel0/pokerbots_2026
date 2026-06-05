"""
V18 Loss Deep-Dive — Granular analysis of each of 92 losses across 246 server matches.
Goal: Find the ONE surgical fix for V22.
"""
import os
import re
import glob
import math
from collections import defaultdict, Counter
import functools
print = functools.partial(print, flush=True)

LOG_DIR = r"C:\Users\harsh\Downloads\pokerbots_enginecode\v18all_logs"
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


def parse_hand(text, our_bot):
    hd = {}
    lines = text.strip().split('\n')

    hd['we_are_bb'] = False
    for line in lines:
        if 'posts blind: 20' in line:
            if our_bot in line:
                hd['we_are_bb'] = True
            break

    for line in lines:
        m = re.match(r'(\S+)\s+received\s+\[([^\]]+)\]', line)
        if m and m.group(1) == our_bot:
            hd['hole'] = m.group(2).strip().split()
            break
    if 'hole' not in hd:
        hd['hole'] = []

    board = []
    for line in lines:
        bm = re.match(r'(?:Flop|Turn|River)\s+\[([^\]]+)\]', line)
        if bm:
            board = bm.group(1).strip().split()
    hd['board'] = board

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

    our_award = 0
    for line in lines:
        am = re.match(r'(\S+)\s+awarded\s+(-?\d+)', line)
        if am and am.group(1) == our_bot:
            our_award = int(am.group(2))
    hd['our_award'] = our_award

    hd['our_bid'] = 0
    hd['opp_bid'] = 0
    for line in lines:
        bm = re.match(r'(\S+)\s+bids\s+(\d+)', line)
        if bm:
            if bm.group(1) == our_bot:
                hd['our_bid'] = int(bm.group(2))
            else:
                hd['opp_bid'] = int(bm.group(2))

    hd['auction_won'] = None
    for line in lines:
        if 'won the auction' in line:
            if our_bot in line:
                hd['auction_won'] = True
            else:
                hd['auction_won'] = False
            break

    hd['revealed'] = []
    for line in lines:
        rm = re.search(r'was revealed\s+\[([^\]]+)\]', line)
        if rm:
            hd['revealed'] = rm.group(1).strip().split()
            break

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

    if hd['hole'] and hd['board'] and len(hd['board']) >= 3:
        hd['hand_cat'] = hand_category(hd['hole'], hd['board'])
    else:
        hd['hand_cat'] = 'unknown'

    hd['opp_bet_streets'] = set()
    for street, acts in hd['actions'].items():
        if any(a['who'] == 'opp' and a['act'] in ('bet', 'raise') for a in acts):
            hd['opp_bet_streets'].add(street)

    # Track our final action on each street
    hd['our_final_action'] = {}
    for street, acts in hd['actions'].items():
        our_acts = [a for a in acts if a['who'] == 'us']
        if our_acts:
            hd['our_final_action'][street] = our_acts[-1]

    # Track pot committed - total we put in before folding
    total_in = 0
    for street in ['preflop', 'flop', 'turn', 'river']:
        for a in hd['actions'].get(street, []):
            if a['who'] == 'us' and a['act'] in ('bet', 'raise', 'call'):
                total_in = a['amt'] if a['act'] == 'raise' else total_in + a['amt']
    hd['total_invested'] = total_in

    return hd


def parse_all_logs():
    files = glob.glob(os.path.join(LOG_DIR, "*.log")) + \
        glob.glob(os.path.join(LOG_DIR, "*.log.log"))
    print(f"Found {len(files)} log files, parsing...")
    matches = []
    seen_keys = set()
    for fp in files:
        with open(fp, 'r', errors='replace') as f:
            text = f.read()
        first_line = text.split('\n')[0]
        vs_m = re.search(r'(\S+)\s+vs\s+(\S+)', first_line)
        if not vs_m:
            continue
        p1, p2 = vs_m.group(1), vs_m.group(2)
        if OUR_BOT not in (p1, p2):
            continue
        opp = p2 if p1 == OUR_BOT else p1

        rounds = re.split(r'Round #(\d+)', text)
        match_data = {'opp': opp, 'hands': [], 'file': os.path.basename(fp)}

        for i in range(1, len(rounds)-1, 2):
            rnum = int(rounds[i])
            rtext = rounds[i+1]
            hd = parse_hand(rtext, OUR_BOT)
            if hd:
                hd['round'] = rnum
                match_data['hands'].append(hd)

        if match_data['hands']:
            total_award = sum(h.get('our_award', 0)
                              for h in match_data['hands'])
            match_data['bankroll'] = total_award
            # Dedup by (opp, bankroll)
            key = (opp, total_award)
            if key not in seen_keys:
                seen_keys.add(key)
                matches.append(match_data)

    print(f"Parsed {len(matches)} unique matches")
    return matches


def street_pnl(hands, street):
    """P&L for hands that ended on or after this street, attributed to this street."""
    total = 0
    count = 0
    street_order = {'preflop': 0, 'flop': 1, 'turn': 2, 'river': 3}
    for h in hands:
        si = street_order.get(street, 0)
        fi = street_order.get(h['final_street'], 0)
        if fi >= si:
            # Only count award if the hand ENDED on this street
            if h['final_street'] == street:
                total += h['our_award']
                count += 1
    return total, count


def compute_per_street_pnl(hands):
    """Returns dict: street -> (total_pnl, count_of_hands_ending_on_street)."""
    result = {}
    for street in ['preflop', 'flop', 'turn', 'river']:
        ending = [h for h in hands if h['final_street'] == street]
        pnl = sum(h['our_award'] for h in ending)
        result[street] = (pnl, len(ending))
    return result


def classify_opponent(hands):
    """Classify opponent based on VPIP and aggression."""
    total = len(hands)
    if total == 0:
        return 'unknown', 0, 0

    vpip = 0
    agg_acts = 0  # bets + raises
    passive_acts = 0  # calls + checks

    for h in hands:
        # VPIP: opponent voluntarily put money in preflop (beyond posting blind)
        pf_acts = h['actions'].get('preflop', [])
        opp_pf = [a for a in pf_acts if a['who'] == 'opp']
        if opp_pf:
            if any(a['act'] in ('call', 'raise', 'bet') for a in opp_pf):
                vpip += 1

        for street, acts in h['actions'].items():
            for a in acts:
                if a['who'] == 'opp':
                    if a['act'] in ('bet', 'raise'):
                        agg_acts += 1
                    elif a['act'] in ('call', 'check'):
                        passive_acts += 1

    vpip_pct = 100 * vpip / total
    af = agg_acts / max(passive_acts, 1)

    if vpip_pct > 65:
        typ = 'MANIAC'
    elif vpip_pct > 50:
        typ = 'LOOSE'
    elif vpip_pct > 35:
        typ = 'NORMAL'
    else:
        typ = 'TIGHT'

    return typ, vpip_pct, af


# ═══════════════════════════════════════════════════════════
# MAIN ANALYSIS
# ═══════════════════════════════════════════════════════════
matches = parse_all_logs()
total_hands = sum(len(m['hands']) for m in matches)
wins = [m for m in matches if m['bankroll'] > 0]
losses = [m for m in matches if m['bankroll'] <= 0]

print(f"\nTotal unique matches: {len(matches)} ({len(wins)}W-{len(losses)}L)")
print(f"Total hands: {total_hands}")


# ═══════════════════════════════════════════════════════════
# SECTION 1: LOSS OVERVIEW — sorted by severity
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 1: ALL LOSSES — SORTED BY SEVERITY")
print("="*80)

losses_sorted = sorted(losses, key=lambda m: m['bankroll'])
for i, m in enumerate(losses_sorted):
    typ, vpip_pct, af = classify_opponent(m['hands'])
    sp = compute_per_street_pnl(m['hands'])
    bb_hands = [h for h in m['hands'] if h['we_are_bb']]
    sb_hands = [h for h in m['hands'] if not h['we_are_bb']]
    bb_pnl = sum(h['our_award'] for h in bb_hands)
    sb_pnl = sum(h['our_award'] for h in sb_hands)
    river_pnl = sp.get('river', (0, 0))[0]

    print(
        f"\n  #{i+1:2d}  vs {m['opp']:<35s} raw={m['bankroll']:+7d}  sig={sigmoid(m['bankroll']):.4f}")
    print(
        f"       Type={typ} VPIP={vpip_pct:.0f}% AF={af:.2f}  |  SB:{sb_pnl:+6d}  BB:{bb_pnl:+6d}  |  River:{river_pnl:+6d}")
    print(f"       Streets: PF={sp['preflop'][0]:+5d}({sp['preflop'][1]:3d})  F={sp['flop'][0]:+5d}({sp['flop'][1]:3d})  T={sp['turn'][0]:+5d}({sp['turn'][1]:3d})  R={sp['river'][0]:+6d}({sp['river'][1]:3d})")


# ═══════════════════════════════════════════════════════════
# SECTION 2: LOSS PATTERN CLUSTERS
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 2: LOSS PATTERN CLUSTERS")
print("="*80)

# Cluster: which street is the PRIMARY damage dealer in each loss?
primary_street = Counter()
river_dominant = []
for m in losses_sorted:
    sp = compute_per_street_pnl(m['hands'])
    worst = min(sp.items(), key=lambda x: x[1][0])
    primary_street[worst[0]] += 1
    if worst[0] == 'river':
        river_dominant.append(m)

print("\n  PRIMARY DAMAGE STREET for each loss:")
for s in ['preflop', 'flop', 'turn', 'river']:
    print(f"    {s:8s}: {primary_street.get(s, 0):3d} losses  ({100*primary_street.get(s, 0)/len(losses):.1f}%)")

# Cluster by opponent type
type_losses = defaultdict(list)
for m in losses_sorted:
    typ, vpip, af = classify_opponent(m['hands'])
    type_losses[typ].append(m)

print(f"\n  LOSSES BY OPPONENT TYPE:")
for typ in ['MANIAC', 'LOOSE', 'NORMAL', 'TIGHT']:
    ls = type_losses[typ]
    if not ls:
        continue
    total = sum(m['bankroll'] for m in ls)
    print(
        f"    {typ:8s}: {len(ls):3d} losses, total P&L={total:+,} avg={total/len(ls):+,.0f}")

# Cluster: BB vs SB dominance
bb_dominant = 0
sb_dominant = 0
for m in losses_sorted:
    bb_hands = [h for h in m['hands'] if h['we_are_bb']]
    sb_hands = [h for h in m['hands'] if not h['we_are_bb']]
    bb_pnl = sum(h['our_award'] for h in bb_hands)
    sb_pnl = sum(h['our_award'] for h in sb_hands)
    if bb_pnl < sb_pnl:
        bb_dominant += 1
    else:
        sb_dominant += 1

print(f"\n  BB vs SB as main loser in losses:")
print(f"    BB worse: {bb_dominant} ({100*bb_dominant/len(losses):.1f}%)")
print(f"    SB worse: {sb_dominant} ({100*sb_dominant/len(losses):.1f}%)")


# ═══════════════════════════════════════════════════════════
# SECTION 3: RIVER ACTIONS IN LOSSES — the critical breakdown
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 3: RIVER ACTIONS IN LOSSES")
print("="*80)

loss_hands = []
for m in losses_sorted:
    for h in m['hands']:
        h['_match_opp'] = m['opp']
        h['_match_bankroll'] = m['bankroll']
        loss_hands.append(h)

river_hands_loss = [h for h in loss_hands if h['final_street'] == 'river']

print(f"\n  Total hands in losses: {len(loss_hands)}")
print(f"  Hands reaching river in losses: {len(river_hands_loss)}")

# Our river actions
our_river_fold = [h for h in river_hands_loss if h.get(
    'our_final_action', {}).get('river', {}).get('act') == 'fold']
our_river_call = [h for h in river_hands_loss if h.get(
    'our_final_action', {}).get('river', {}).get('act') == 'call']
our_river_bet = [h for h in river_hands_loss if h.get(
    'our_final_action', {}).get('river', {}).get('act') in ('bet', 'raise')]
our_river_check = [h for h in river_hands_loss if h.get(
    'our_final_action', {}).get('river', {}).get('act') == 'check']

print(f"\n  OUR river actions in losses:")
for label, subset in [('fold', our_river_fold), ('call', our_river_call), ('bet/raise', our_river_bet), ('check', our_river_check)]:
    if not subset:
        continue
    pnl = sum(h['our_award'] for h in subset)
    avg = pnl / len(subset) if subset else 0
    won = sum(1 for h in subset if h['our_award'] > 0)
    print(f"    {label:10s}: {len(subset):5d} hands, P&L={pnl:+,}, avg={avg:+.1f}/hand, WR={100*won/len(subset):.1f}%")

# BB vs SB river breakdown in losses
for pos_label, pos_filter in [('BB', True), ('SB', False)]:
    rh = [h for h in river_hands_loss if h['we_are_bb'] == pos_filter]
    if not rh:
        continue
    print(f"\n  {pos_label} river in losses ({len(rh)} hands):")
    for act in ['fold', 'call', 'bet', 'raise', 'check']:
        subset = [h for h in rh if h.get('our_final_action', {}).get(
            'river', {}).get('act') == act]
        if not subset:
            continue
        pnl = sum(h['our_award'] for h in subset)
        won = sum(1 for h in subset if h['our_award'] > 0)
        print(
            f"      {act:6s}: {len(subset):4d}, P&L={pnl:+,}, avg={pnl/len(subset):+.1f}, WR={100*won/len(subset):.1f}%")


# ═══════════════════════════════════════════════════════════
# SECTION 4: RIVER BETTING (BY US) IN LOSSES — hand categories
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 4: OUR RIVER BETS IN LOSSES — BY HAND CATEGORY")
print("="*80)

# Find hands where WE bet on river and got called (or raised)
our_river_bets_loss = []
for h in river_hands_loss:
    river_acts = h['actions'].get('river', [])
    we_bet = False
    opp_responded = False
    for a in river_acts:
        if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
            we_bet = True
        if we_bet and a['who'] == 'opp' and a['act'] in ('call', 'raise'):
            opp_responded = True
    if we_bet and opp_responded:
        our_river_bets_loss.append(h)

print(
    f"\n  Our river bets called/raised in losses: {len(our_river_bets_loss)}")
cat_stats = defaultdict(lambda: {'count': 0, 'pnl': 0, 'won': 0})
for h in our_river_bets_loss:
    cat = h['hand_cat']
    cat_stats[cat]['count'] += 1
    cat_stats[cat]['pnl'] += h['our_award']
    if h['our_award'] > 0:
        cat_stats[cat]['won'] += 1

print(f"  {'Category':<15s} {'Count':>6s} {'P&L':>8s} {'Avg':>8s} {'WR':>6s}")
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house', 'quads', 'straight_flush', 'unknown']:
    s = cat_stats[cat]
    if s['count'] == 0:
        continue
    wr = 100*s['won']/s['count']
    print(
        f"  {cat:<15s} {s['count']:6d} {s['pnl']:+8d} {s['pnl']/s['count']:+8.1f} {wr:5.1f}%")

# BB-specific breakdown
print(f"\n  BB ONLY — our river bets called in losses:")
bb_bets = [h for h in our_river_bets_loss if h['we_are_bb']]
cat_bb = defaultdict(lambda: {'count': 0, 'pnl': 0, 'won': 0})
for h in bb_bets:
    cat = h['hand_cat']
    cat_bb[cat]['count'] += 1
    cat_bb[cat]['pnl'] += h['our_award']
    if h['our_award'] > 0:
        cat_bb[cat]['won'] += 1

print(f"  {'Category':<15s} {'Count':>6s} {'P&L':>8s} {'Avg':>8s} {'WR':>6s}")
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house', 'quads', 'straight_flush', 'unknown']:
    s = cat_bb[cat]
    if s['count'] == 0:
        continue
    wr = 100*s['won']/s['count']
    print(
        f"  {cat:<15s} {s['count']:6d} {s['pnl']:+8d} {s['pnl']/s['count']:+8.1f} {wr:5.1f}%")


# ═══════════════════════════════════════════════════════════
# SECTION 5: RIVER FOLDING IN LOSSES — commitment folds
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 5: OUR RIVER FOLDS IN LOSSES — COMMITMENT ANALYSIS")
print("="*80)

river_folds_loss = our_river_fold  # already computed
print(f"\n  Total river folds in losses: {len(river_folds_loss)}")
pnl_folds = sum(h['our_award'] for h in river_folds_loss)
print(f"  Total P&L from river folds: {pnl_folds:+,}")

# By hand category
cat_fold = defaultdict(lambda: {'count': 0, 'pnl': 0})
for h in river_folds_loss:
    cat = h['hand_cat']
    cat_fold[cat]['count'] += 1
    cat_fold[cat]['pnl'] += h['our_award']

print(f"\n  River folds by hand category:")
print(f"  {'Category':<15s} {'Count':>6s} {'P&L':>8s} {'Avg':>8s}")
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house', 'quads', 'unknown']:
    s = cat_fold[cat]
    if s['count'] == 0:
        continue
    print(
        f"  {cat:<15s} {s['count']:6d} {s['pnl']:+8d} {s['pnl']/s['count']:+8.1f}")

# Large-pot folds
big_folds = [h for h in river_folds_loss if h['our_award'] <= -100]
print(
    f"\n  River folds losing >=100 chips: {len(big_folds)}, P&L={sum(h['our_award'] for h in big_folds):+,}")

# Two-pair folds specifically
twopair_folds = [h for h in river_folds_loss if h['hand_cat'] == 'two_pair']
print(
    f"  Two-pair river folds: {len(twopair_folds)}, P&L={sum(h['our_award'] for h in twopair_folds):+,}")
big_tp_folds = [h for h in twopair_folds if h['our_award'] <= -100]
print(
    f"    of which losing >=100: {len(big_tp_folds)}, P&L={sum(h['our_award'] for h in big_tp_folds):+,}")

# BB vs SB
for pos_label, pos_filter in [('BB', True), ('SB', False)]:
    pos_folds = [h for h in river_folds_loss if h['we_are_bb'] == pos_filter]
    if not pos_folds:
        continue
    pnl = sum(h['our_award'] for h in pos_folds)
    tp_folds = [h for h in pos_folds if h['hand_cat'] == 'two_pair']
    tp_pnl = sum(h['our_award'] for h in tp_folds)
    print(f"\n  {pos_label} river folds: {len(pos_folds)}, P&L={pnl:+,}")
    print(f"    two_pair: {len(tp_folds)}, P&L={tp_pnl:+,}")


# ═══════════════════════════════════════════════════════════
# SECTION 6: RIVER CALLS IN LOSSES — are we calling too much/little?
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 6: OUR RIVER CALLS IN LOSSES")
print("="*80)

river_calls_loss = our_river_call
print(f"\n  Total river calls in losses: {len(river_calls_loss)}")
pnl_calls = sum(h['our_award'] for h in river_calls_loss)
won_calls = sum(1 for h in river_calls_loss if h['our_award'] > 0)
print(f"  P&L={pnl_calls:+,}, WR={100*won_calls/len(river_calls_loss):.1f}%")

cat_call = defaultdict(lambda: {'count': 0, 'pnl': 0, 'won': 0})
for h in river_calls_loss:
    cat = h['hand_cat']
    cat_call[cat]['count'] += 1
    cat_call[cat]['pnl'] += h['our_award']
    if h['our_award'] > 0:
        cat_call[cat]['won'] += 1

print(f"\n  {'Category':<15s} {'Count':>6s} {'P&L':>8s} {'Avg':>8s} {'WR':>6s}")
for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house', 'quads', 'unknown']:
    s = cat_call[cat]
    if s['count'] == 0:
        continue
    wr = 100*s['won']/s['count']
    print(
        f"  {cat:<15s} {s['count']:6d} {s['pnl']:+8d} {s['pnl']/s['count']:+8.1f} {wr:5.1f}%")

# BB vs SB
for pos_label, pos_filter in [('BB', True), ('SB', False)]:
    pos_calls = [h for h in river_calls_loss if h['we_are_bb'] == pos_filter]
    if not pos_calls:
        continue
    pnl = sum(h['our_award'] for h in pos_calls)
    won = sum(1 for h in pos_calls if h['our_award'] > 0)
    print(f"\n  {pos_label} river calls: {len(pos_calls)}, P&L={pnl:+,}, WR={100*won/len(pos_calls):.1f}%")


# ═══════════════════════════════════════════════════════════
# SECTION 7: AUCTION ANALYSIS IN LOSSES
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 7: AUCTION ANALYSIS IN LOSSES")
print("="*80)

loss_auction = [h for h in loss_hands if h['our_bid'] > 0 or h['opp_bid'] > 0]
won_auc = [h for h in loss_auction if h.get('auction_won') is True]
lost_auc = [h for h in loss_auction if h.get('auction_won') is False]

if won_auc:
    pnl_won = sum(h['our_award'] for h in won_auc)
    print(
        f"  Won auction: {len(won_auc)} hands, P&L={pnl_won:+,}, avg={pnl_won/len(won_auc):+.1f}/hand")
if lost_auc:
    pnl_lost = sum(h['our_award'] for h in lost_auc)
    print(
        f"  Lost auction: {len(lost_auc)} hands, P&L={pnl_lost:+,}, avg={pnl_lost/len(lost_auc):+.1f}/hand")

# By bid bucket
buckets = [(1, 10), (11, 25), (26, 50), (51, 75), (76, 100)]
print(f"\n  By our bid bucket (ALL loss hands):")
for lo, hi in buckets:
    sub = [h for h in loss_auction if lo <= h['our_bid'] <= hi]
    if not sub:
        continue
    pnl = sum(h['our_award'] for h in sub)
    won = [h for h in sub if h.get('auction_won') is True]
    lost = [h for h in sub if h.get('auction_won') is False]
    pnl_w = sum(h['our_award'] for h in won) if won else 0
    pnl_l = sum(h['our_award'] for h in lost) if lost else 0
    print(f"    Bid {lo:3d}-{hi:3d}: {len(sub):5d} hands, total P&L={pnl:+,}  (won={len(won)}: {pnl_w:+,}  lost={len(lost)}: {pnl_l:+,})")


# ═══════════════════════════════════════════════════════════
# SECTION 8: TOP LOSS-MAKING ACTIONS — individual hands with worst P&L
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 8: WORST INDIVIDUAL HANDS IN LOSSES (bottom 30)")
print("="*80)

all_loss_hands_sorted = sorted(loss_hands, key=lambda h: h['our_award'])
for i, h in enumerate(all_loss_hands_sorted[:30]):
    acts = []
    for s in ['preflop', 'flop', 'turn', 'river']:
        for a in h['actions'].get(s, []):
            tag = 'US' if a['who'] == 'us' else 'OP'
            acts.append(
                f"{s[0].upper()}-{tag}:{a['act']}{a['amt'] if a['amt'] else ''}")
    pos = 'BB' if h['we_are_bb'] else 'SB'
    hole_str = ' '.join(h['hole']) if h['hole'] else '??'
    board_str = ' '.join(h['board']) if h['board'] else '??'
    auc = 'W' if h.get('auction_won') else (
        'L' if h.get('auction_won') is False else '-')

    print(
        f"\n  #{i+1:2d}  P&L={h['our_award']:+5d}  {pos}  cat={h['hand_cat']:<12s}  vs {h['_match_opp']}")
    print(
        f"       Hole=[{hole_str}]  Board=[{board_str}]  Auc={auc} bid={h['our_bid']}")
    print(
        f"       Final={h['final_street']}  Actions: {' | '.join(acts[:12])}")


# ═══════════════════════════════════════════════════════════
# SECTION 9: OPPONENT REPEAT ANALYSIS — who beats us consistently?
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 9: REPEAT OPPONENTS — WHO BEATS US CONSISTENTLY?")
print("="*80)

opp_all = defaultdict(list)
for m in matches:
    opp_all[m['opp']].append(m)

print(f"\n  {'Opponent':<35s} {'Matches':>7s} {'W':>3s} {'L':>3s} {'TotalP&L':>10s} {'AvgP&L':>8s}")
opp_summary = []
for opp, ms in opp_all.items():
    w = sum(1 for m in ms if m['bankroll'] > 0)
    l = sum(1 for m in ms if m['bankroll'] <= 0)
    total = sum(m['bankroll'] for m in ms)
    opp_summary.append((opp, len(ms), w, l, total))

opp_summary.sort(key=lambda x: x[4])
for opp, nm, w, l, total in opp_summary[:25]:
    avg = total / nm
    print(f"  {opp:<35s} {nm:7d} {w:3d} {l:3d} {total:+10,} {avg:+8.0f}")


# ═══════════════════════════════════════════════════════════
# SECTION 10: THE FIX-C GAP ANALYSIS
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 10: FIX-C GAP — LOW/MID PAIR RIVER BETS GETTING CALLED (ALL MATCHES)")
print("="*80)

# This is across ALL matches (wins AND losses) to quantify the total leak
all_hands = []
for m in matches:
    for h in m['hands']:
        all_hands.append(h)

river_all = [h for h in all_hands if h['final_street'] == 'river']

# Find: WE bet on river, opponent calls/raises, and we have low_pair or mid_pair
fixc_leak = []
for h in river_all:
    river_acts = h['actions'].get('river', [])
    we_bet = False
    opp_called = False
    for a in river_acts:
        if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
            we_bet = True
        if we_bet and a['who'] == 'opp' and a['act'] in ('call', 'raise'):
            opp_called = True
    if we_bet and opp_called and h['hand_cat'] in ('low_pair', 'mid_pair', 'high_card'):
        fixc_leak.append(h)

print(
    f"\n  Weak river bets called (low/mid pair + high card): {len(fixc_leak)}")
pnl_leak = sum(h['our_award'] for h in fixc_leak)
won_leak = sum(1 for h in fixc_leak if h['our_award'] > 0)
print(f"  Total P&L: {pnl_leak:+,}  WR: {100*won_leak/len(fixc_leak):.1f}%")

for cat in ['low_pair', 'mid_pair', 'high_card']:
    sub = [h for h in fixc_leak if h['hand_cat'] == cat]
    if not sub:
        continue
    p = sum(h['our_award'] for h in sub)
    w = sum(1 for h in sub if h['our_award'] > 0)
    bb_sub = [h for h in sub if h['we_are_bb']]
    bb_p = sum(h['our_award'] for h in bb_sub)
    sb_sub = [h for h in sub if not h['we_are_bb']]
    sb_p = sum(h['our_award'] for h in sb_sub)
    print(f"    {cat:10s}: {len(sub):5d}, P&L={p:+,}, WR={100*w/len(sub):.1f}%  (BB:{len(bb_sub)} P&L={bb_p:+,}  SB:{len(sb_sub)} P&L={sb_p:+,})")

# Compare: what if we had CHECKED instead?
# We can't know the counterfactual, but we can compute what we'd keep if we checked
print(f"\n  COUNTERFACTUAL: If these hands checked river instead of betting:")
check_savings = 0
for h in fixc_leak:
    if h['our_award'] < 0:
        # We lost, so we'd have saved some chips by not betting
        check_savings += abs(h['our_award'])
loses_from_not_betting = 0
for h in fixc_leak:
    if h['our_award'] > 0:
        loses_from_not_betting += h['our_award']
print(f"  Would avoid {check_savings:+,} in losses")
print(f"  Would miss {loses_from_not_betting:+,} in wins")
print(
    f"  Net improvement estimate: {check_savings - loses_from_not_betting:+,}")


# ═══════════════════════════════════════════════════════════
# SECTION 11: BB RIVER DEEP-DIVE (LOSSES ONLY)
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 11: BB RIVER DEEP-DIVE IN LOSSES")
print("="*80)

bb_river_loss = [h for h in river_hands_loss if h['we_are_bb']]
print(f"\n  BB river hands in losses: {len(bb_river_loss)}")
pnl_bbr = sum(h['our_award'] for h in bb_river_loss)
print(
    f"  BB river total P&L in losses: {pnl_bbr:+,}  avg={pnl_bbr/len(bb_river_loss):+.1f}")

# Classification of BB river outcomes
bb_r_we_bet_they_call = []
bb_r_we_bet_they_fold = []
bb_r_they_bet_we_call = []
bb_r_they_bet_we_fold = []
bb_r_check_check = []

for h in bb_river_loss:
    racts = h['actions'].get('river', [])
    if not racts:
        bb_r_check_check.append(h)
        continue

    we_bet = any(a['who'] == 'us' and a['act'] in ('bet', 'raise')
                 for a in racts)
    they_bet = any(a['who'] == 'opp' and a['act']
                   in ('bet', 'raise') for a in racts)
    we_fold = any(a['who'] == 'us' and a['act'] == 'fold' for a in racts)
    we_call = any(a['who'] == 'us' and a['act'] == 'call' for a in racts)
    they_fold = any(a['who'] == 'opp' and a['act'] == 'fold' for a in racts)
    they_call = any(a['who'] == 'opp' and a['act'] == 'call' for a in racts)

    if we_bet and they_call:
        bb_r_we_bet_they_call.append(h)
    elif we_bet and they_fold:
        bb_r_we_bet_they_fold.append(h)
    elif they_bet and we_call:
        bb_r_they_bet_we_call.append(h)
    elif they_bet and we_fold:
        bb_r_they_bet_we_fold.append(h)
    else:
        bb_r_check_check.append(h)

for label, subset in [
    ('We bet, they call', bb_r_we_bet_they_call),
    ('We bet, they fold', bb_r_we_bet_they_fold),
    ('They bet, we call', bb_r_they_bet_we_call),
    ('They bet, we fold', bb_r_they_bet_we_fold),
    ('Check-check/other', bb_r_check_check),
]:
    if not subset:
        continue
    pnl = sum(h['our_award'] for h in subset)
    won = sum(1 for h in subset if h['our_award'] > 0)
    wr = 100*won/len(subset) if subset else 0
    print(
        f"    {label:25s}: {len(subset):4d}, P&L={pnl:+,}, avg={pnl/len(subset):+.1f}, WR={wr:.1f}%")


# ═══════════════════════════════════════════════════════════
# SECTION 12: TRIPLE-BARREL ANALYSIS IN LOSSES
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 12: OPPONENT TRIPLE-BARREL ANALYSIS IN LOSSES")
print("="*80)

triple_barrel_loss = []
for h in loss_hands:
    if h['final_street'] != 'river':
        continue
    opp_streets = h.get('opp_bet_streets', set())
    if len(opp_streets) >= 3:  # flop+turn+river or any 3
        triple_barrel_loss.append(h)

print(f"\n  Opp triple-barrel hands in losses: {len(triple_barrel_loss)}")
if triple_barrel_loss:
    pnl_tb = sum(h['our_award'] for h in triple_barrel_loss)
    print(
        f"  P&L vs triple-barrels: {pnl_tb:+,}, avg={pnl_tb/len(triple_barrel_loss):+.1f}")

    tb_fold = [h for h in triple_barrel_loss if h.get(
        'our_final_action', {}).get('river', {}).get('act') == 'fold']
    tb_call = [h for h in triple_barrel_loss if h.get(
        'our_final_action', {}).get('river', {}).get('act') == 'call']
    tb_raise = [h for h in triple_barrel_loss if h.get(
        'our_final_action', {}).get('river', {}).get('act') in ('bet', 'raise')]

    for label, subset in [('fold', tb_fold), ('call', tb_call), ('bet/raise', tb_raise)]:
        if not subset:
            continue
        p = sum(h['our_award'] for h in subset)
        w = sum(1 for h in subset if h['our_award'] > 0)
        print(
            f"    We {label:10s}: {len(subset):4d}, P&L={p:+,}, avg={p/len(subset):+.1f}, WR={100*w/len(subset):.1f}%")

    # Hand categories when we fold to triple-barrel
    if tb_fold:
        print(f"\n  Hand categories when we fold to triple-barrel:")
        cat_tb = Counter(h['hand_cat'] for h in tb_fold)
        for cat, cnt in cat_tb.most_common():
            sub = [h for h in tb_fold if h['hand_cat'] == cat]
            p = sum(h['our_award'] for h in sub)
            print(f"    {cat:15s}: {cnt:4d} folds, P&L={p:+,}")


# ═══════════════════════════════════════════════════════════
# SECTION 13: PREFLOP AGGRESSION IN LOSSES
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 13: PREFLOP PATTERNS IN LOSSES")
print("="*80)

pf_fold_us = [h for h in loss_hands if h.get(
    'our_final_action', {}).get('preflop', {}).get('act') == 'fold']
pf_fold_opp = [h for h in loss_hands if h['final_street'] == 'preflop' and
               any(a['who'] == 'opp' and a['act'] == 'fold' for a in h['actions'].get('preflop', []))]
pf_we_raise = [h for h in loss_hands if any(
    a['who'] == 'us' and a['act'] == 'raise' for a in h['actions'].get('preflop', []))]

print(
    f"  We fold preflop: {len(pf_fold_us)}, P&L={sum(h['our_award'] for h in pf_fold_us):+,}")
print(
    f"  Opp folds to us preflop: {len(pf_fold_opp)}, P&L={sum(h['our_award'] for h in pf_fold_opp):+,}")
print(f"  We raise preflop: {len(pf_we_raise)}")


# ═══════════════════════════════════════════════════════════
# SECTION 14: BIG LOSSES DEEP PROFILE — top 10 worst losses
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 14: TOP 10 WORST LOSSES — DETAILED PROFILES")
print("="*80)

for i, m in enumerate(losses_sorted[:10]):
    typ, vpip_pct, af = classify_opponent(m['hands'])
    sp = compute_per_street_pnl(m['hands'])
    bb_hands = [h for h in m['hands'] if h['we_are_bb']]
    sb_hands = [h for h in m['hands'] if not h['we_are_bb']]
    bb_pnl = sum(h['our_award'] for h in bb_hands)
    sb_pnl = sum(h['our_award'] for h in sb_hands)

    # River detailed
    river_h = [h for h in m['hands'] if h['final_street'] == 'river']
    river_pnl = sum(h['our_award'] for h in river_h)

    # Our river bets called
    our_rbet_called = []
    for h in river_h:
        ra = h['actions'].get('river', [])
        wb = False
        oc = False
        for a in ra:
            if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
                wb = True
            if wb and a['who'] == 'opp' and a['act'] in ('call', 'raise'):
                oc = True
        if wb and oc:
            our_rbet_called.append(h)

    rb_pnl = sum(h['our_award'] for h in our_rbet_called)
    rb_cats = Counter(h['hand_cat'] for h in our_rbet_called)

    # Our river folds
    our_rfold = [h for h in river_h if h.get(
        'our_final_action', {}).get('river', {}).get('act') == 'fold']
    rf_pnl = sum(h['our_award'] for h in our_rfold)
    rf_cats = Counter(h['hand_cat'] for h in our_rfold)

    # Our river calls
    our_rcall = [h for h in river_h if h.get(
        'our_final_action', {}).get('river', {}).get('act') == 'call']
    rc_pnl = sum(h['our_award'] for h in our_rcall)
    rc_won = sum(1 for h in our_rcall if h['our_award'] > 0)

    # Auction
    auc_hands = [h for h in m['hands'] if h['our_bid'] > 0 or h['opp_bid'] > 0]
    auc_won = [h for h in auc_hands if h.get('auction_won') is True]
    auc_lost = [h for h in auc_hands if h.get('auction_won') is False]
    auc_won_pnl = sum(h['our_award'] for h in auc_won) if auc_won else 0
    auc_lost_pnl = sum(h['our_award'] for h in auc_lost) if auc_lost else 0
    avg_bid = sum(h['our_bid'] for h in auc_hands) / \
        len(auc_hands) if auc_hands else 0

    print(f"\n{'='*70}")
    print(
        f"  LOSS #{i+1}: vs {m['opp']}  raw={m['bankroll']:+,}  sig={sigmoid(m['bankroll']):.4f}")
    print(f"  OppType={typ}  VPIP={vpip_pct:.0f}%  AF={af:.2f}")
    print(f"  Position:  SB P&L={sb_pnl:+,}  BB P&L={bb_pnl:+,}")
    print(f"  Streets:   PF={sp['preflop'][0]:+,}({sp['preflop'][1]})  F={sp['flop'][0]:+,}({sp['flop'][1]})  T={sp['turn'][0]:+,}({sp['turn'][1]})  R={sp['river'][0]:+,}({sp['river'][1]})")
    print(f"  River:     total={river_pnl:+,}  hands={len(river_h)}")
    print(
        f"    Our bets called: {len(our_rbet_called)}, P&L={rb_pnl:+,}  cats={dict(rb_cats.most_common(5))}")
    print(
        f"    Our folds:       {len(our_rfold)}, P&L={rf_pnl:+,}  cats={dict(rf_cats.most_common(5))}")
    print(
        f"    Our calls:       {len(our_rcall)}, P&L={rc_pnl:+,}, WR={100*rc_won/len(our_rcall):.0f}%" if our_rcall else "    Our calls: 0")
    print(
        f"  Auction:   avg_bid={avg_bid:.0f}  won={len(auc_won)}({auc_won_pnl:+,})  lost={len(auc_lost)}({auc_lost_pnl:+,})")


# ═══════════════════════════════════════════════════════════
# SECTION 15: FIX IMPACT SIMULATION
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 15: FIX IMPACT SIMULATION — WHAT COULD WE RESCUE?")
print("="*80)

# For each loss, compute: how much could we save with FIX C extension?
print("\n  FIX C Extension (block low/mid/high_card river bets as BB):")
loss_rescue = []
for m in losses_sorted:
    fixc_savings = 0
    fixc_lost = 0
    for h in m['hands']:
        if h['final_street'] != 'river':
            continue
        if not h['we_are_bb']:
            continue
        ra = h['actions'].get('river', [])
        wb = False
        oc = False
        for a in ra:
            if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
                wb = True
            if wb and a['who'] == 'opp' and a['act'] in ('call', 'raise'):
                oc = True
        if wb and oc and h['hand_cat'] in ('low_pair', 'mid_pair', 'high_card'):
            if h['our_award'] < 0:
                fixc_savings += abs(h['our_award'])
            else:
                fixc_lost += h['our_award']

    net = fixc_savings - fixc_lost
    new_bankroll = m['bankroll'] + net
    old_sig = sigmoid(m['bankroll'])
    new_sig = sigmoid(new_bankroll)
    flipped = m['bankroll'] <= 0 and new_bankroll > 0
    loss_rescue.append({
        'opp': m['opp'],
        'old_bank': m['bankroll'],
        'net_rescue': net,
        'new_bank': new_bankroll,
        'old_sig': old_sig,
        'new_sig': new_sig,
        'flipped': flipped
    })

# Sort by impact
loss_rescue.sort(key=lambda x: x['net_rescue'], reverse=True)
total_net = sum(r['net_rescue'] for r in loss_rescue)
flipped_count = sum(1 for r in loss_rescue if r['flipped'])
sig_gain = sum(r['new_sig'] - r['old_sig'] for r in loss_rescue)

print(f"\n  Across {len(losses)} losses:")
print(f"    Total net rescue: {total_net:+,}")
print(f"    Losses flipped to wins: {flipped_count}")
print(f"    Total sigmoid gain: {sig_gain:+.4f}")

print(f"\n  Top 20 most rescued losses:")
print(f"  {'Opponent':<35s} {'OldBank':>8s} {'Rescue':>7s} {'NewBank':>8s} {'OldSig':>7s} {'NewSig':>7s} {'Flip':>5s}")
for r in loss_rescue[:20]:
    flip = '***' if r['flipped'] else ''
    print(f"  {r['opp']:<35s} {r['old_bank']:+8d} {r['net_rescue']:+7d} {r['new_bank']:+8d} {r['old_sig']:.4f} {r['new_sig']:.4f} {flip}")

# Also compute impact on ALL matches (wins too)
print(f"\n  FIX C Extension applied to ALL {len(matches)} matches:")
all_rescue = []
for m in matches:
    fixc_savings = 0
    fixc_lost = 0
    for h in m['hands']:
        if h['final_street'] != 'river':
            continue
        if not h['we_are_bb']:
            continue
        ra = h['actions'].get('river', [])
        wb = False
        oc = False
        for a in ra:
            if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
                wb = True
            if wb and a['who'] == 'opp' and a['act'] in ('call', 'raise'):
                oc = True
        if wb and oc and h['hand_cat'] in ('low_pair', 'mid_pair', 'high_card'):
            if h['our_award'] < 0:
                fixc_savings += abs(h['our_award'])
            else:
                fixc_lost += h['our_award']

    net = fixc_savings - fixc_lost
    new_bankroll = m['bankroll'] + net
    all_rescue.append({
        'opp': m['opp'],
        'old_bank': m['bankroll'],
        'net': net,
        'new_bank': new_bankroll,
        'old_sig': sigmoid(m['bankroll']),
        'new_sig': sigmoid(new_bankroll),
    })

old_avg_sig = sum(r['old_sig'] for r in all_rescue) / len(all_rescue)
new_avg_sig = sum(r['new_sig'] for r in all_rescue) / len(all_rescue)
old_wins = sum(1 for r in all_rescue if r['old_bank'] > 0)
new_wins = sum(1 for r in all_rescue if r['new_bank'] > 0)
total_net_all = sum(r['net'] for r in all_rescue)

print(
    f"    Old: {old_wins}W-{len(matches)-old_wins}L, avg sig={old_avg_sig:.4f}")
print(
    f"    New: {new_wins}W-{len(matches)-new_wins}L, avg sig={new_avg_sig:.4f}")
print(f"    Net rescue: {total_net_all:+,}")
print(f"    Sigmoid improvement: {new_avg_sig - old_avg_sig:+.4f}")

# Also try: BB-only FIX plus SB too
print(f"\n  FIX C Extension applied to BOTH positions (BB + SB):")
all_rescue2 = []
for m in matches:
    fixc_savings = 0
    fixc_lost = 0
    for h in m['hands']:
        if h['final_street'] != 'river':
            continue
        ra = h['actions'].get('river', [])
        wb = False
        oc = False
        for a in ra:
            if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
                wb = True
            if wb and a['who'] == 'opp' and a['act'] in ('call', 'raise'):
                oc = True
        if wb and oc and h['hand_cat'] in ('low_pair', 'mid_pair', 'high_card'):
            if h['our_award'] < 0:
                fixc_savings += abs(h['our_award'])
            else:
                fixc_lost += h['our_award']

    net = fixc_savings - fixc_lost
    new_bankroll = m['bankroll'] + net
    all_rescue2.append({
        'old_bank': m['bankroll'],
        'new_bank': new_bankroll,
        'old_sig': sigmoid(m['bankroll']),
        'new_sig': sigmoid(new_bankroll),
    })

old_avg2 = sum(r['old_sig'] for r in all_rescue2) / len(all_rescue2)
new_avg2 = sum(r['new_sig'] for r in all_rescue2) / len(all_rescue2)
old_w2 = sum(1 for r in all_rescue2 if r['old_bank'] > 0)
new_w2 = sum(1 for r in all_rescue2 if r['new_bank'] > 0)
print(f"    Old: {old_w2}W-{len(matches)-old_w2}L, avg sig={old_avg2:.4f}")
print(f"    New: {new_w2}W-{len(matches)-new_w2}L, avg sig={new_avg2:.4f}")
print(f"    Sigmoid improvement: {new_avg2 - old_avg2:+.4f}")


# ═══════════════════════════════════════════════════════════
# SECTION 16: SUMMARY & RECOMMENDATION
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 16: EXECUTIVE SUMMARY")
print("="*80)

print(f"""
  V18 Loss Analysis: {len(losses)} losses out of {len(matches)} unique matches
  
  KEY FINDINGS:
  1. Primary damage street in losses: river ({primary_street.get('river', 0)}/{len(losses)} = {100*primary_street.get('river', 0)/len(losses):.0f}%)
  2. BB is the worse position in {bb_dominant}/{len(losses)} losses ({100*bb_dominant/len(losses):.0f}%)
  3. FIX C gap (weak river bets called): {len(fixc_leak)} hands, {pnl_leak:+,} total
  4. BB-only FIX C extension would gain {new_avg_sig - old_avg_sig:+.4f} sigmoid, flip {flipped_count} losses
  5. Both-positions FIX C extension would gain {new_avg2 - old_avg2:+.4f} sigmoid
  
  OPPONENT PATTERNS IN LOSSES:""")

for typ in ['MANIAC', 'LOOSE', 'NORMAL', 'TIGHT']:
    ls = type_losses[typ]
    if not ls:
        continue
    print(f"    {typ}: {len(ls)} losses ({100*len(ls)/len(losses):.0f}%)")

print("\n  DONE. Analysis complete.")
