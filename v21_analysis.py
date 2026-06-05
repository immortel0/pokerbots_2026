"""
V21 Comprehensive Server Analysis — 50-match deep dive
Compares against V20 baseline (76 matches) to identify if auction cap helped,
what new leaks exist, and what the next surgical fix should be.
"""
import random
import os
import re
import glob
import math
from collections import defaultdict, Counter
import functools
print = functools.partial(print, flush=True)

LOG_DIR = r"C:\Users\harsh\Downloads\pokerbots_enginecode\v21_logs"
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

    return hd


def parse_all_logs():
    files = glob.glob(os.path.join(LOG_DIR, "*.log"))
    print(f"Parsing {len(files)} log files...")
    matches = []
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
            matches.append(match_data)

    print(f"Parsed {len(matches)} matches")
    return matches


# ═══════════════════════════════════════════════════════════
matches = parse_all_logs()
total_hands = sum(len(m['hands']) for m in matches)
wins = [m for m in matches if m['bankroll'] > 0]
losses = [m for m in matches if m['bankroll'] <= 0]

# Dedup
seen = {}
unique = []
for m in matches:
    key = (m['opp'], m['bankroll'])
    if key not in seen:
        seen[key] = True
        unique.append(m)
unique_w = [m for m in unique if m['bankroll'] > 0]
unique_l = [m for m in unique if m['bankroll'] <= 0]

print(f"\nTotal hands: {total_hands}")
print(f"Total matches: {len(matches)} ({len(wins)}W-{len(losses)}L)")
print(f"Unique matches: {len(unique)} ({len(unique_w)}W-{len(unique_l)}L)")

# ═══════════════════════════════════════════════════════════
# SECTION 1: OVERALL PERFORMANCE & COMPARISON TO V20
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 1: OVERALL PERFORMANCE & V20 COMPARISON")
print("="*80)

all_sigs = [sigmoid(m['bankroll']) for m in matches]
avg_sig = sum(all_sigs)/len(all_sigs)
total_bank = sum(m['bankroll'] for m in matches)
print(f"\n  ALL {len(matches)} matches:")
print(
    f"    W-L: {len(wins)}-{len(losses)}  ({100*len(wins)/len(matches):.1f}%)")
print(f"    Avg sigmoid: {avg_sig:.4f}")
print(f"    Raw bankroll: {total_bank:+,}")
print(f"    Avg bankroll/match: {total_bank/len(matches):+,.0f}")

if unique:
    u_sigs = [sigmoid(m['bankroll']) for m in unique]
    u_avg = sum(u_sigs)/len(u_sigs)
    u_bank = sum(m['bankroll'] for m in unique)
    print(f"\n  UNIQUE {len(unique)} matches:")
    print(
        f"    W-L: {len(unique_w)}-{len(unique_l)}  ({100*len(unique_w)/len(unique):.1f}%)")
    print(f"    Avg sigmoid: {u_avg:.4f}")
    print(f"    Raw bankroll: {u_bank:+,}")

# Bootstrap CI
random.seed(42)
boot_sigs = []
base = unique if unique else matches
for _ in range(2000):
    sample = [random.choice(base) for _ in range(len(base))]
    boot_sigs.append(sum(sigmoid(m['bankroll']) for m in sample)/len(sample))
boot_sigs.sort()
lo95, hi95 = boot_sigs[50], boot_sigs[1949]
lo90, hi90 = boot_sigs[100], boot_sigs[1899]
print(f"\n  Bootstrap CI (unique, 2000 samples):")
print(f"    95% CI: [{lo95:.4f}, {hi95:.4f}]")
print(f"    90% CI: [{lo90:.4f}, {hi90:.4f}]")
print(f"    Sig above 0.50? {'YES' if lo95 > 0.50 else 'NO'}")

print(
    f"\n  V20 baseline (76 matches): 52W-24L, sig=0.5825, CI=[0.5409, 0.6236]")
print(
    f"  V21 current  ({len(matches)} matches): {len(wins)}W-{len(losses)}L, sig={avg_sig:.4f}, CI=[{lo95:.4f}, {hi95:.4f}]")
if avg_sig >= 0.5825:
    print(f"  VERDICT: V21 IMPROVED over V20 (+{avg_sig-0.5825:.4f} sig)")
elif lo95 > 0.50:
    print(
        f"  VERDICT: V21 still winning but WEAKER than V20 ({avg_sig-0.5825:+.4f} sig)")
else:
    print(f"  VERDICT: V21 NOT clearly winning (sig CI includes 0.50)")


# ═══════════════════════════════════════════════════════════
# SECTION 2: AUCTION — DID THE CAP HELP?
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 2: AUCTION — DID THE CAP=50 HELP?")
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
    f"\n  Auction hands: {len(all_auction_hands)} (won={len(won_auc)}, lost={len(lost_auc)}, none/tie={len(no_auc)})")

# Max bid we placed
max_our_bid = max((h['our_bid'] for h in all_auction_hands), default=0)
print(f"  Max bid placed: {max_our_bid}  (cap should be 50)")
bid_dist = Counter()
for h in all_auction_hands:
    bucket = (h['our_bid'] // 10) * 10
    bid_dist[bucket] += 1
print(f"  Bid distribution: {dict(sorted(bid_dist.items()))}")

if won_auc:
    avg_bid_won = sum(h['our_bid'] for h in won_auc) / len(won_auc)
    avg_pnl_won = sum(h['our_award'] for h in won_auc) / len(won_auc)
    total_won_pnl = sum(h['our_award'] for h in won_auc)
    print(
        f"\n  Won auction: {len(won_auc)} hands  avg_bid={avg_bid_won:.1f}  avg_P&L={avg_pnl_won:+.1f}/hand  total={total_won_pnl:+,}")

if lost_auc:
    avg_bid_lost = sum(h['our_bid'] for h in lost_auc) / len(lost_auc)
    avg_pnl_lost = sum(h['our_award'] for h in lost_auc) / len(lost_auc)
    total_lost_pnl = sum(h['our_award'] for h in lost_auc)
    print(
        f"  Lost auction: {len(lost_auc)} hands  avg_bid={avg_bid_lost:.1f}  avg_P&L={avg_pnl_lost:+.1f}/hand  total={total_lost_pnl:+,}")

buckets = [(1, 10), (11, 25), (26, 50), (51, 75), (76, 100)]
print("\n  By bid bucket (when we WIN auction):")
for lo2, hi2 in buckets:
    subset = [h for h in won_auc if lo2 <= h['our_bid'] <= hi2]
    if not subset:
        print(f"    Bid {lo2:>3}-{hi2:>3}: 0 hands (cap effective)")
        continue
    tpnl = sum(h['our_award'] for h in subset)
    avg = tpnl/len(subset)
    avg_bid = sum(h['our_bid'] for h in subset)/len(subset)
    print(f"    Bid {lo2:>3}-{hi2:>3}: {len(subset):>5} hands  avg_bid={avg_bid:>5.1f}  P&L={tpnl:>+9,}  ({avg:>+7.1f}/hand)")

print(f"\n  V20 comparison (76 matches):")
print(f"    V20 won auc: avg_bid=60.8  avg_P&L=+0.9/hand  total=+25,924")
print(f"    V20 lost auc: avg_bid=67.1  avg_P&L=+24.9/hand  total=+253,570")
if won_auc:
    print(
        f"    V21 won auc: avg_bid={avg_bid_won:.1f}  avg_P&L={avg_pnl_won:+.1f}/hand  total={total_won_pnl:+,}")
if lost_auc:
    print(
        f"    V21 lost auc: avg_bid={avg_bid_lost:.1f}  avg_P&L={avg_pnl_lost:+.1f}/hand  total={total_lost_pnl:+,}")

# Auction win rate
auc_total = len(won_auc) + len(lost_auc)
if auc_total:
    print(
        f"\n  Auction win rate: {len(won_auc)}/{auc_total} ({100*len(won_auc)/auc_total:.1f}%)")
    print(f"  V20 auction win rate: 27359/37535 (72.9%)")

# Match-level: bid spend vs outcome
for m2 in matches:
    m2['total_bid'] = sum(h['our_bid'] for h in m2['hands'])
    m2['auctions_won'] = sum(1 for h in m2['hands']
                             if h.get('auction_won') is True)
    m2['auctions_total'] = sum(
        1 for h in m2['hands'] if h.get('auction_won') is not None)

srt = sorted(matches, key=lambda x: x['total_bid'])
qs = len(srt)//4
print("\n  Quartiles by total bid spend:")
for qi in range(4):
    q = srt[qi*qs:(qi+1)*qs] if qi < 3 else srt[qi*qs:]
    if not q:
        continue
    ab = sum(m2['total_bid'] for m2 in q)/len(q)
    abank = sum(m2['bankroll'] for m2 in q)/len(q)
    asig = sum(sigmoid(m2['bankroll']) for m2 in q)/len(q)
    w = sum(1 for m2 in q if m2['bankroll'] > 0)
    print(f"    Q{qi+1} (avg bid {ab:>7.0f}): bankroll={abank:>+8.0f}  sig={asig:.4f}  WR={w}/{len(q)} ({100*w/len(q):.0f}%)")


# ═══════════════════════════════════════════════════════════
# SECTION 3: PER-STREET P&L
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 3: PER-STREET P&L")
print("="*80)

street_pnl = defaultdict(lambda: {'count': 0, 'pnl': 0})
for m2 in matches:
    for h in m2['hands']:
        s = h['final_street']
        street_pnl[s]['count'] += 1
        street_pnl[s]['pnl'] += h['our_award']

print(f"\n  {'Street':>10} {'Hands':>7} {'P&L':>10} {'$/hand':>8}")
for s in ['preflop', 'flop', 'turn', 'river']:
    d = street_pnl[s]
    if d['count'] == 0:
        continue
    print(
        f"  {s:>10} {d['count']:>7} {d['pnl']:>+10,} {d['pnl']/d['count']:>+8.1f}")

total_pnl_all = sum(d['pnl'] for d in street_pnl.values())
print(f"  {'TOTAL':>10} {total_hands:>7} {total_pnl_all:>+10,} {total_pnl_all/max(1, total_hands):>+8.1f}")

# By position
for pos_name, is_bb in [('BB', True), ('SB', False)]:
    print(f"\n  {pos_name}:")
    pos_spnl = defaultdict(lambda: {'count': 0, 'pnl': 0})
    for m2 in matches:
        for h in m2['hands']:
            if h.get('we_are_bb') != is_bb:
                continue
            s = h['final_street']
            pos_spnl[s]['count'] += 1
            pos_spnl[s]['pnl'] += h['our_award']
    for s in ['preflop', 'flop', 'turn', 'river']:
        d = pos_spnl[s]
        if d['count'] == 0:
            continue
        print(
            f"    {s:>10} {d['count']:>7} {d['pnl']:>+10,} {d['pnl']/d['count']:>+8.1f}")
    pt = sum(d['pnl'] for d in pos_spnl.values())
    pc = sum(d['count'] for d in pos_spnl.values())
    print(f"    {'TOTAL':>10} {pc:>7} {pt:>+10,} {pt/max(1, pc):>+8.1f}")


# ═══════════════════════════════════════════════════════════
# SECTION 4: RIVER DEEP DIVE (BB vs SB, actions, hand cats)
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 4: RIVER DEEP DIVE")
print("="*80)

for pos_name, is_bb in [('BB', True), ('SB', False)]:
    river_hands = []
    for m2 in matches:
        for h in m2['hands']:
            if h['final_street'] == 'river' and h.get('we_are_bb') == is_bb:
                river_hands.append(h)

    total_r_pnl = sum(h['our_award'] for h in river_hands)
    per_h = total_r_pnl / max(1, len(river_hands))

    r_folds = [h for h in river_hands if 'river' in h['actions'] and
               any(a['who'] == 'us' and a['act'] == 'fold' for a in h['actions']['river'])]
    r_calls = [h for h in river_hands if 'river' in h['actions'] and
               any(a['who'] == 'us' and a['act'] == 'call' for a in h['actions']['river'])]
    r_bets = [h for h in river_hands if 'river' in h['actions'] and
              any(a['who'] == 'us' and a['act'] in ('bet', 'raise') for a in h['actions']['river'])]
    r_checks_only = [h for h in river_hands if 'river' in h['actions'] and
                     not any(a['who'] == 'us' and a['act'] in ('fold', 'call', 'bet', 'raise') for a in h['actions']['river'])]

    print(f"\n  {pos_name}: {len(river_hands)} river hands  P&L={total_r_pnl:>+,} ({per_h:>+.1f}/hand)")

    if r_folds:
        fp = sum(h['our_award'] for h in r_folds)
        print(
            f"    Folds: {len(r_folds):>5}  P&L={fp:>+9,} ({fp/len(r_folds):>+7.1f}/fold)")
        # Fold by hand category
        fold_cats = defaultdict(list)
        for h in r_folds:
            fold_cats[h['hand_cat']].append(h['our_award'])
        for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
            if cat not in fold_cats:
                continue
            ps = fold_cats[cat]
            print(
                f"      {cat:>12}: {len(ps):>3} folds  P&L={sum(ps):>+7,} ({sum(ps)/len(ps):>+7.1f}/fold)")

    if r_calls:
        cp = sum(h['our_award'] for h in r_calls)
        cw = sum(1 for h in r_calls if h['our_award'] > 0)
        print(
            f"    Calls: {len(r_calls):>5}  P&L={cp:>+9,} ({cp/len(r_calls):>+7.1f}/call)  WR={cw}/{len(r_calls)} ({100*cw/len(r_calls):.0f}%)")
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
                f"      {cat:>12}: {len(ps):>3} calls  WR={w}/{len(ps)} ({100*w/max(1, len(ps)):>3.0f}%)  P&L={t:>+7,} ({t/len(ps):>+7.1f}/call)")

    if r_bets:
        bp = sum(h['our_award'] for h in r_bets)
        print(
            f"    Bets:  {len(r_bets):>5}  P&L={bp:>+9,} ({bp/len(r_bets):>+7.1f}/bet)")
        bet_cats = defaultdict(list)
        for h in r_bets:
            bet_cats[h['hand_cat']].append(h['our_award'])
        for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
            if cat not in bet_cats:
                continue
            ps = bet_cats[cat]
            print(
                f"      {cat:>12}: {len(ps):>3} bets   P&L={sum(ps):>+7,} ({sum(ps)/len(ps):>+7.1f}/bet)")

    if r_checks_only:
        ckp = sum(h['our_award'] for h in r_checks_only)
        print(
            f"    Check: {len(r_checks_only):>5}  P&L={ckp:>+9,} ({ckp/len(r_checks_only):>+7.1f}/hand)")


# ═══════════════════════════════════════════════════════════
# SECTION 5: RIVER VALUE BETTING — OPP RESPONSE
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 5: RIVER VALUE BETTING — OPP RESPONSE BY OUR HAND")
print("="*80)

rbet_data = defaultdict(lambda: {'n': 0, 'fold': 0, 'call': 0, 'raise': 0,
                                 'pnl_f': 0, 'pnl_c': 0, 'pnl_r': 0, 'call_wins': 0})
for m2 in matches:
    for h in m2['hands']:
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
          f"{d['pnl_f']:>+9,} {d['pnl_c']:>+9,} {cwr:>7} {tp:>+10,} {tp/max(1, d['n']):>+7.1f}")


# ═══════════════════════════════════════════════════════════
# SECTION 6: TWO-PAIR RIVER FOLDS vs CALLS
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 6: TWO_PAIR RIVER FOLDS vs CALLS")
print("="*80)

for pos_name, is_bb in [('ALL', None), ('BB', True), ('SB', False)]:
    tp_folds = []
    tp_calls = []
    for m2 in matches:
        for h in m2['hands']:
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
    if tp_folds:
        print(
            f"    Folds: {len(tp_folds):>4}  P&L={fp:>+8,} ({fp/len(tp_folds):>+6.1f}/fold)")
    if tp_calls:
        print(f"    Calls: {len(tp_calls):>4}  P&L={cp:>+8,} ({cp/len(tp_calls):>+6.1f}/call)  "
              f"WR={cw}/{len(tp_calls)} ({100*cw/max(1, len(tp_calls)):.0f}%)")

    for barrels in [1, 2, 3]:
        bf = [h for h in tp_folds if len(h['opp_bet_streets']) == barrels]
        bc = [h for h in tp_calls if len(h['opp_bet_streets']) == barrels]
        if not bf and not bc:
            continue
        bfp = sum(h['our_award'] for h in bf) if bf else 0
        bcp = sum(h['our_award'] for h in bc) if bc else 0
        bcw = sum(1 for h in bc if h['our_award'] > 0) if bc else 0
        print(
            f"    {barrels}-barrel: folds={len(bf)}({bfp:+,}) calls={len(bc)}({bcp:+,}, WR={bcw}/{len(bc)})")


# ═══════════════════════════════════════════════════════════
# SECTION 7: FOLD EQUITY BY STREET
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 7: FOLD EQUITY BY STREET")
print("="*80)

for street in ['preflop', 'flop', 'turn', 'river']:
    our_bets = 0
    opp_folds = 0
    pnl_fold = 0
    pnl_cont = 0
    for m2 in matches:
        for h in m2['hands']:
            acts = h.get('actions', {}).get(street, [])
            for i, a in enumerate(acts):
                if a['who'] == 'us' and a['act'] in ('bet', 'raise'):
                    our_bets += 1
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
                    break

    if our_bets == 0:
        continue
    fe = 100*opp_folds/our_bets
    print(f"  {street:>7}: {our_bets:>5} bets  opp folds={opp_folds:>5} ({fe:.1f}%)  "
          f"fold_P&L={pnl_fold:>+9,}  cont_P&L={pnl_cont:>+9,}")


# ═══════════════════════════════════════════════════════════
# SECTION 8: PREFLOP PLAY — SB OPEN/FOLD RATE
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 8: PREFLOP ANALYSIS")
print("="*80)

pf_sb_hands = 0
pf_sb_fold = 0
pf_sb_raise = 0
pf_sb_call = 0
pf_bb_fold = 0
pf_bb_call = 0
pf_bb_raise = 0
pf_bb_hands = 0
for m2 in matches:
    for h in m2['hands']:
        acts = h.get('actions', {}).get('preflop', [])
        if h.get('we_are_bb'):
            pf_bb_hands += 1
            for a in acts:
                if a['who'] == 'us':
                    if a['act'] == 'fold':
                        pf_bb_fold += 1
                    elif a['act'] == 'call':
                        pf_bb_call += 1
                    elif a['act'] in ('raise', 'bet'):
                        pf_bb_raise += 1
                    break
        else:
            pf_sb_hands += 1
            for a in acts:
                if a['who'] == 'us':
                    if a['act'] == 'fold':
                        pf_sb_fold += 1
                    elif a['act'] == 'call':
                        pf_sb_call += 1
                    elif a['act'] in ('raise', 'bet'):
                        pf_sb_raise += 1
                    break

print(f"\n  SB preflop ({pf_sb_hands} hands):")
print(f"    Fold: {pf_sb_fold} ({100*pf_sb_fold/max(1, pf_sb_hands):.1f}%)")
print(f"    Call: {pf_sb_call} ({100*pf_sb_call/max(1, pf_sb_hands):.1f}%)")
print(f"    Raise: {pf_sb_raise} ({100*pf_sb_raise/max(1, pf_sb_hands):.1f}%)")
print(f"\n  BB preflop ({pf_bb_hands} hands):")
print(f"    Fold: {pf_bb_fold} ({100*pf_bb_fold/max(1, pf_bb_hands):.1f}%)")
print(f"    Call: {pf_bb_call} ({100*pf_bb_call/max(1, pf_bb_hands):.1f}%)")
print(f"    Raise: {pf_bb_raise} ({100*pf_bb_raise/max(1, pf_bb_hands):.1f}%)")


# ═══════════════════════════════════════════════════════════
# SECTION 9: BIGGEST LOSS MATCHES — ROOT CAUSE
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 9: LOSS MATCH ROOT CAUSES (top 15 losses)")
print("="*80)

loss_matches = sorted(
    [m2 for m2 in matches if m2['bankroll'] < 0], key=lambda x: x['bankroll'])

for m2 in loss_matches[:15]:
    opp = m2['opp']

    sp = defaultdict(int)
    sc = defaultdict(int)
    for h in m2['hands']:
        s = h['final_street']
        sp[s] += h['our_award']
        sc[s] += 1

    auc_won = sum(1 for h in m2['hands'] if h.get('auction_won') is True)
    total_bid_spent = sum(h['our_bid'] for h in m2['hands'])
    auc_won_pnl = sum(h['our_award']
                      for h in m2['hands'] if h.get('auction_won') is True)
    auc_lost_pnl = sum(h['our_award']
                       for h in m2['hands'] if h.get('auction_won') is False)

    river_hands = [h for h in m2['hands'] if h['final_street'] == 'river']
    r_fold_pnl = sum(h['our_award'] for h in river_hands
                     if 'river' in h['actions'] and any(a['who'] == 'us' and a['act'] == 'fold' for a in h['actions']['river']))
    r_call_pnl = sum(h['our_award'] for h in river_hands
                     if 'river' in h['actions'] and any(a['who'] == 'us' and a['act'] == 'call' for a in h['actions']['river']))
    r_bet_pnl = sum(h['our_award'] for h in river_hands
                    if 'river' in h['actions'] and any(a['who'] == 'us' and a['act'] in ('bet', 'raise') for a in h['actions']['river']))

    # BB vs SB river
    bb_river = [h for h in river_hands if h.get('we_are_bb')]
    sb_river = [h for h in river_hands if not h.get('we_are_bb')]
    bb_r_pnl = sum(h['our_award'] for h in bb_river) if bb_river else 0
    sb_r_pnl = sum(h['our_award'] for h in sb_river) if sb_river else 0

    street_str = ' '.join(
        f"{s}={sp[s]:+.0f}" for s in ['preflop', 'flop', 'turn', 'river'] if s in sp)
    print(f"\n  vs {opp:30s} raw={m2['bankroll']:>+7,}")
    print(f"    Streets: {street_str}")
    print(
        f"    Auction: won={auc_won} bid_total={total_bid_spent} won_pnl={auc_won_pnl:+,} lost_pnl={auc_lost_pnl:+,}")
    print(
        f"    River: fold_pnl={r_fold_pnl:+,} call_pnl={r_call_pnl:+,} bet_pnl={r_bet_pnl:+,}")
    print(f"    River BB={bb_r_pnl:+,} SB={sb_r_pnl:+,}")


# ═══════════════════════════════════════════════════════════
# SECTION 10: FLOP & TURN LEAK — CALLING TOO WIDE?
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 10: FLOP & TURN CALLING ANALYSIS")
print("="*80)

for street in ['flop', 'turn']:
    call_data = defaultdict(lambda: {'n': 0, 'pnl': 0, 'wins': 0})
    for m2 in matches:
        for h in m2['hands']:
            acts = h.get('actions', {}).get(street, [])
            if any(a['who'] == 'us' and a['act'] == 'call' for a in acts):
                cat = h['hand_cat']
                call_data[cat]['n'] += 1
                call_data[cat]['pnl'] += h['our_award']
                if h['our_award'] > 0:
                    call_data[cat]['wins'] += 1

    print(f"\n  {street.upper()} calls:")
    total_n = sum(d['n'] for d in call_data.values())
    total_p = sum(d['pnl'] for d in call_data.values())
    print(f"    Total: {total_n} calls  P&L={total_p:+,}")
    for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
        if cat not in call_data:
            continue
        d = call_data[cat]
        wr = 100*d['wins']/max(1, d['n'])
        print(
            f"    {cat:>12}: {d['n']:>5} calls  WR={d['wins']}/{d['n']} ({wr:.0f}%)  P&L={d['pnl']:>+8,} ({d['pnl']/max(1, d['n']):>+6.1f}/call)")


# ═══════════════════════════════════════════════════════════
# SECTION 11: OPP AGGRESSION PATTERNS — HOW ARE WE LOSING?
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 11: OPPONENT AGGRESSION — OPP BETS WE CALL AND LOSE")
print("="*80)

for street in ['flop', 'turn', 'river']:
    # When opp bets and we call — by our hand category
    ocall_data = defaultdict(lambda: {'n': 0, 'pnl': 0, 'wins': 0})
    for m2 in matches:
        for h in m2['hands']:
            acts = h.get('actions', {}).get(street, [])
            # Opp bet then we call
            opp_bet = False
            we_call = False
            for a in acts:
                if a['who'] == 'opp' and a['act'] in ('bet', 'raise'):
                    opp_bet = True
                elif opp_bet and a['who'] == 'us' and a['act'] == 'call':
                    we_call = True
                    break
            if not (opp_bet and we_call):
                continue
            cat = h['hand_cat']
            ocall_data[cat]['n'] += 1
            ocall_data[cat]['pnl'] += h['our_award']
            if h['our_award'] > 0:
                ocall_data[cat]['wins'] += 1

    total_n = sum(d['n'] for d in ocall_data.values())
    total_p = sum(d['pnl'] for d in ocall_data.values())
    if total_n == 0:
        continue
    print(
        f"\n  {street.upper()} - Calling opp bets: {total_n} times  P&L={total_p:+,}")
    for cat in ['high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
        if cat not in ocall_data:
            continue
        d = ocall_data[cat]
        wr = 100*d['wins']/max(1, d['n'])
        print(
            f"    {cat:>12}: {d['n']:>5} calls  WR={d['wins']}/{d['n']} ({wr:.0f}%)  P&L={d['pnl']:>+8,} ({d['pnl']/max(1, d['n']):>+6.1f}/call)")


# ═══════════════════════════════════════════════════════════
# SECTION 12: WHEN WE FOLD — WHAT ARE WE GIVING UP?
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 12: FOLD ANALYSIS — BY STREET AND HAND CATEGORY")
print("="*80)

for street in ['preflop', 'flop', 'turn', 'river']:
    fold_data = defaultdict(lambda: {'n': 0, 'pnl': 0})
    for m2 in matches:
        for h in m2['hands']:
            if h['final_street'] != street:
                continue
            acts = h.get('actions', {}).get(street, [])
            if any(a['who'] == 'us' and a['act'] == 'fold' for a in acts):
                cat = h['hand_cat']
                fold_data[cat]['n'] += 1
                fold_data[cat]['pnl'] += h['our_award']

    total_n = sum(d['n'] for d in fold_data.values())
    total_p = sum(d['pnl'] for d in fold_data.values())
    if total_n == 0:
        continue
    print(f"\n  {street.upper()} folds: {total_n} hands  P&L={total_p:+,}")
    for cat in ['unknown', 'high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
        if cat not in fold_data:
            continue
        d = fold_data[cat]
        print(
            f"    {cat:>12}: {len(fold_data[cat]):>1}x {d['n']:>5} folds  P&L={d['pnl']:>+8,} ({d['pnl']/max(1, d['n']):>+6.1f}/fold)")


# ═══════════════════════════════════════════════════════════
# SECTION 13: OPPONENT PATTERNS — WHO BEATS US & HOW?
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 13: OPPONENT-LEVEL STATS")
print("="*80)

opp_stats = defaultdict(lambda: {'matches': 0, 'bankroll': 0, 'sig_sum': 0})
for m2 in matches:
    opp = m2['opp']
    opp_stats[opp]['matches'] += 1
    opp_stats[opp]['bankroll'] += m2['bankroll']
    opp_stats[opp]['sig_sum'] += sigmoid(m2['bankroll'])

# Sort by bankroll (worst first)
sorted_opps = sorted(opp_stats.items(), key=lambda x: x[1]['bankroll'])
print(f"\n  {'Opponent':>30} {'Matches':>7} {'Raw':>10} {'Avg Sig':>8}")
for opp, stats in sorted_opps:
    avg_sig = stats['sig_sum']/stats['matches']
    print(
        f"  {opp:>30} {stats['matches']:>7} {stats['bankroll']:>+10,} {avg_sig:>8.4f}")


# ═══════════════════════════════════════════════════════════
# SECTION 14: TIME-IN-MATCH ANALYSIS — EARLY vs LATE
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 14: EARLY vs LATE HANDS IN MATCH")
print("="*80)

early_pnl = 0
early_n = 0
mid_pnl = 0
mid_n = 0
late_pnl = 0
late_n = 0
for m2 in matches:
    for h in m2['hands']:
        rnd = h.get('round', 500)
        if rnd <= 333:
            early_pnl += h['our_award']
            early_n += 1
        elif rnd <= 666:
            mid_pnl += h['our_award']
            mid_n += 1
        else:
            late_pnl += h['our_award']
            late_n += 1

print(
    f"\n  Early  (1-333):   {early_n:>6} hands  P&L={early_pnl:>+10,} ({early_pnl/max(1, early_n):>+6.1f}/hand)")
print(
    f"  Mid    (334-666): {mid_n:>6} hands  P&L={mid_pnl:>+10,} ({mid_pnl/max(1, mid_n):>+6.1f}/hand)")
print(
    f"  Late   (667-1000):{late_n:>6} hands  P&L={late_pnl:>+10,} ({late_pnl/max(1, late_n):>+6.1f}/hand)")


# ═══════════════════════════════════════════════════════════
# SECTION 15: ALL-IN / BIG POT ANALYSIS
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 15: BIG POT ANALYSIS (|award| >= 200)")
print("="*80)

big_pots = []
for m2 in matches:
    for h in m2['hands']:
        if abs(h['our_award']) >= 200:
            big_pots.append(h)

big_wins = [h for h in big_pots if h['our_award'] > 0]
big_losses = [h for h in big_pots if h['our_award'] < 0]
print(
    f"\n  Big pots: {len(big_pots)} (won {len(big_wins)}, lost {len(big_losses)})")
if big_pots:
    print(
        f"  Total P&L from big pots: {sum(h['our_award'] for h in big_pots):+,}")
    print(
        f"  Avg won: {sum(h['our_award'] for h in big_wins)/max(1, len(big_wins)):+,.0f}")
    print(
        f"  Avg lost: {sum(h['our_award'] for h in big_losses)/max(1, len(big_losses)):+,.0f}")

# By final street
for s in ['preflop', 'flop', 'turn', 'river']:
    bp = [h for h in big_pots if h['final_street'] == s]
    if not bp:
        continue
    w = sum(1 for h in bp if h['our_award'] > 0)
    pnl = sum(h['our_award'] for h in bp)
    print(f"  {s:>7}: {len(bp)} big pots (W={w} L={len(bp)-w})  P&L={pnl:>+,}")

# Big loss hand categories
print("\n  Big LOSSES by hand category:")
loss_cat = defaultdict(lambda: {'n': 0, 'pnl': 0})
for h in big_losses:
    cat = h['hand_cat']
    loss_cat[cat]['n'] += 1
    loss_cat[cat]['pnl'] += h['our_award']
for cat in ['unknown', 'high_card', 'low_pair', 'mid_pair', 'top_pair', 'two_pair', 'trips', 'straight', 'flush', 'full_house']:
    if cat not in loss_cat:
        continue
    d = loss_cat[cat]
    print(
        f"    {cat:>12}: {d['n']:>4} losses  P&L={d['pnl']:>+8,} ({d['pnl']/d['n']:>+6.1f}/loss)")


# ═══════════════════════════════════════════════════════════
# SECTION 16: SUMMARY & FIX CANDIDATES
# ═══════════════════════════════════════════════════════════
print("\n" + "="*80)
print("SECTION 16: LEAK SUMMARY & FIX CANDIDATES")
print("="*80)

print("""
Review all sections above to build fix ranking. Key questions:
1. Did the auction cap help? (Section 2 vs V20 baseline)
2. Is the river still the biggest leak? (Sections 3, 4)
3. Are we still bleeding chips on BB river calls? (Section 4)
4. Any new leaks created? (Section 10, 11)
5. Which opponent archetype beats us? (Section 9, 13)
6. Are we profitable early but losing late or vice versa? (Section 14)
7. Big pot luck vs skill? (Section 15)
""")
print("="*80)
print("Analysis complete.")
