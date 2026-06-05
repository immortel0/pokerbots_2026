import os
import re
import glob
import sys
import math
from collections import defaultdict, Counter
import functools
print = functools.partial(print, flush=True)

LOG_DIR = r"C:\Users\harsh\Downloads\pokerbots_enginecode\v18_new_extracted"
OUR_BOT = "Pocket_Aces_2"
SIGMOID_K = 4.0
SIGMOID_NORM = 50_000

card_rank_map = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, '8': 8, '9': 9,
                 'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}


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
            if r in [parse_card(c)[0] for c in board]:
                pair_rank = r
                break
        if pair_rank is None:
            if hole_ranks[0] == hole_ranks[1]:
                pair_rank = hole_ranks[0]
            else:
                pair_rank = 0
        if board_ranks and pair_rank >= board_ranks[0]:
            return "top_pair"
        elif len(board_ranks) > 1 and pair_rank >= board_ranks[1]:
            return "mid_pair"
        else:
            return "low_pair"
    return "nothing"


def parse_log(filepath):
    with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()
    header = re.match(r'[\d\-: ]+(.+?) vs (.+?)$', content, re.MULTILINE)
    if not header:
        return None
    p1, p2 = header.group(1).strip(), header.group(2).strip()
    final = re.findall(
        r'Final,\s*(.+?)\s*\((-?\d+)\),\s*(.+?)\s*\((-?\d+)\)', content)
    if not final:
        return None
    fn1, fs1, fn2, fs2 = final[-1]
    scores = {fn1.strip(): int(fs1), fn2.strip(): int(fs2)}
    our_score = scores.get(OUR_BOT, 0)
    opp_name = p1 if p2 == OUR_BOT else p2

    rounds = re.split(r'Round #(\d+)', content)
    hands = []
    for i in range(1, len(rounds)-1, 2):
        rnum = int(rounds[i])
        block = rounds[i+1]
        hand = parse_hand(block, p1, p2, rnum)
        if hand:
            hands.append(hand)

    return {
        'opponent': opp_name, 'our_score': our_score,
        'p1': p1, 'p2': p2, 'hands': hands, 'filepath': filepath,
        'sigmoid': sigmoid(our_score)
    }


def parse_hand(block, p1, p2, rnum):
    lines = block.strip().split('\n')
    hand = {'round': rnum, 'p1': p1, 'p2': p2, 'actions': [], 'board': [],
            'hole': {}, 'revealed': {}, 'awards': {}, 'bids': {},
            'streets_seen': set(), 'last_street': 'pre-flop'}

    chip_match = re.match(
        r'.*?(\w[\w\s]*?)\s*\((-?\d+)\),\s*(\w[\w\s]*?)\s*\((-?\d+)\)', lines[0])
    if chip_match:
        hand['start_chips'] = {chip_match.group(1).strip(): int(chip_match.group(2)),
                               chip_match.group(3).strip(): int(chip_match.group(4))}

    current_street = 'pre-flop'
    for line in lines[1:]:
        line = line.strip()
        if not line:
            continue

        m = re.match(r'(.+?) posts blind: (\d+)', line)
        if m:
            hand['actions'].append(
                ('pre-flop', m.group(1).strip(), 'blind', int(m.group(2))))
            if int(m.group(2)) == 20:
                hand['bb_player'] = m.group(1).strip()
            elif int(m.group(2)) == 10:
                hand['sb_player'] = m.group(1).strip()
            continue

        m = re.match(r'(.+?) received \[(.+?)\]', line)
        if m:
            cards = m.group(2).split()
            hand['hole'][m.group(1).strip()] = cards
            continue

        if line.startswith('Flop'):
            current_street = 'flop'
            hand['streets_seen'].add('flop')
            m = re.match(r'Flop \[(.+?)\]', line)
            if m:
                hand['board'] = m.group(1).split()
            continue
        if line.startswith('Turn'):
            current_street = 'turn'
            hand['streets_seen'].add('turn')
            m = re.match(r'Turn \[(.+?)\]', line)
            if m:
                hand['board'] = m.group(1).split()
            continue
        if line.startswith('River'):
            current_street = 'river'
            hand['streets_seen'].add('river')
            m = re.match(r'River \[(.+?)\]', line)
            if m:
                hand['board'] = m.group(1).split()
            continue
        if 'Auction' in line:
            current_street = 'auction'
            hand['streets_seen'].add('auction')
            continue

        m = re.match(r'(.+?) awarded (-?\d+)', line)
        if m:
            hand['awards'][m.group(1).strip()] = int(m.group(2))
            hand['last_street'] = current_street
            continue

        m = re.match(r'(.+?) bids (\d+)', line)
        if m:
            hand['bids'][m.group(1).strip()] = int(m.group(2))
            continue

        m = re.match(r'(.+?) reveals \[(.+?)\]', line)
        if m:
            hand['revealed'][m.group(1).strip()] = m.group(2).split()
            continue

        for act in ['folds', 'calls', 'checks']:
            if line.endswith(act):
                player = line[:-len(act)].strip()
                hand['actions'].append(
                    (current_street, player, act.rstrip('s'), 0))
                break
        else:
            m = re.match(r'(.+?) raises to (\d+)', line)
            if m:
                hand['actions'].append(
                    (current_street, m.group(1).strip(), 'raise', int(m.group(2))))

    return hand


def analyze(matches):
    out = []
    def p(s=""): out.append(s)

    wins = sum(1 for m in matches if m['our_score'] > 0)
    losses = sum(1 for m in matches if m['our_score'] < 0)
    draws = sum(1 for m in matches if m['our_score'] == 0)
    total_score = sum(m['our_score'] for m in matches)
    avg_sig = sum(m['sigmoid'] for m in matches) / \
        len(matches) if matches else 0

    p("="*80)
    p("SECTION 1: MATCH OVERVIEW")
    p("="*80)
    p(f"Total matches: {len(matches)}")
    p(f"Record: {wins}W-{losses}L-{draws}D  Win%={wins/len(matches)*100:.1f}%")
    p(f"Total raw P&L: {total_score:+,}")
    p(f"Avg sigmoid: {avg_sig:.4f}")
    p()

    sorted_m = sorted(matches, key=lambda x: x['our_score'])
    p("WORST 10 LOSSES:")
    for m in sorted_m[:10]:
        p(f"  {m['opponent']:30s}  {m['our_score']:+8,}  sig={m['sigmoid']:.4f}")
    p()
    p("BEST 10 WINS:")
    for m in sorted_m[-10:][::-1]:
        p(f"  {m['opponent']:30s}  {m['our_score']:+8,}  sig={m['sigmoid']:.4f}")
    p()

    loss_matches = [m for m in matches if m['our_score'] < 0]
    win_matches = [m for m in matches if m['our_score'] > 0]
    avg_loss = sum(m['our_score'] for m in loss_matches) / \
        len(loss_matches) if loss_matches else 0
    avg_win = sum(m['our_score'] for m in win_matches) / \
        len(win_matches) if win_matches else 0
    p(f"Avg win:  {avg_win:+,.0f}   Avg loss: {avg_loss:+,.0f}")
    p(f"Win magnitude ratio: {abs(avg_win)/abs(avg_loss) if avg_loss else 0:.2f}")
    p()

    # SECTION 2: POSITION P&L
    p("="*80)
    p("SECTION 2: POSITION ANALYSIS (SB vs BB)")
    p("="*80)
    sb_pnl = defaultdict(lambda: {'total': 0, 'hands': 0})
    bb_pnl = defaultdict(lambda: {'total': 0, 'hands': 0})
    for m in matches:
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            is_bb = h.get('bb_player') == OUR_BOT
            street = h['last_street']
            if is_bb:
                bb_pnl[street]['total'] += award
                bb_pnl[street]['hands'] += 1
                bb_pnl['ALL']['total'] += award
                bb_pnl['ALL']['hands'] += 1
            else:
                sb_pnl[street]['total'] += award
                sb_pnl[street]['hands'] += 1
                sb_pnl['ALL']['total'] += award
                sb_pnl['ALL']['hands'] += 1

    for label, data in [("SB", sb_pnl), ("BB", bb_pnl)]:
        p(f"\n{label} P&L by terminal street:")
        for st in ['pre-flop', 'flop', 'auction', 'turn', 'river', 'ALL']:
            d = data[st]
            if d['hands'] > 0:
                p(f"  {st:12s}: {d['hands']:5d} hands, P&L={d['total']:+8,}, per_hand={d['total']/d['hands']:+.1f}")

    # SECTION 3: STREET-BY-STREET ACTION ANALYSIS
    p()
    p("="*80)
    p("SECTION 3: OUR ACTIONS BY STREET (facing bets / no cost)")
    p("="*80)
    action_stats = defaultdict(
        lambda: defaultdict(lambda: {'count': 0, 'pnl': 0}))
    for m in matches:
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            for street, player, action, amount in h['actions']:
                if player == OUR_BOT:
                    action_stats[street][action]['count'] += 1
                    action_stats[street][action]['pnl'] += award

    for st in ['pre-flop', 'flop', 'turn', 'river']:
        p(f"\n{st}:")
        for act in ['fold', 'call', 'check', 'raise']:
            d = action_stats[st][act]
            if d['count'] > 0:
                p(f"  {act:8s}: {d['count']:5d}x, total P&L={d['pnl']:+9,}, avg={d['pnl']/d['count']:+.1f}")

    # SECTION 4: OPPONENT ACTIONS BY STREET
    p()
    p("="*80)
    p("SECTION 4: OPPONENT ACTIONS BY STREET")
    p("="*80)
    opp_action_stats = defaultdict(
        lambda: defaultdict(lambda: {'count': 0, 'pnl': 0}))
    for m in matches:
        opp = m['opponent']
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            for street, player, action, amount in h['actions']:
                if player != OUR_BOT and action != 'blind':
                    opp_action_stats[street][action]['count'] += 1
                    opp_action_stats[street][action]['pnl'] += award

    for st in ['pre-flop', 'flop', 'turn', 'river']:
        p(f"\n{st} (opp actions, our P&L when they do it):")
        for act in ['fold', 'call', 'check', 'raise']:
            d = opp_action_stats[st][act]
            if d['count'] > 0:
                p(f"  {act:8s}: {d['count']:5d}x, our P&L={d['pnl']:+9,}, avg={d['pnl']/d['count']:+.1f}")

    # SECTION 5: RIVER DEEP DIVE (facing bets)
    p()
    p("="*80)
    p("SECTION 5: RIVER DEEP DIVE - OUR DECISIONS FACING BETS")
    p("="*80)
    river_facing = {'fold': {'count': 0, 'pnl': 0, 'sizes': []},
                    'call': {'count': 0, 'pnl': 0, 'wr': 0, 'sizes': []},
                    'raise': {'count': 0, 'pnl': 0, 'wr': 0, 'sizes': []}}
    river_facing_bb = {'fold': {'count': 0, 'pnl': 0}, 'call': {'count': 0, 'pnl': 0, 'wr': 0},
                       'raise': {'count': 0, 'pnl': 0, 'wr': 0}}
    river_facing_sb = {'fold': {'count': 0, 'pnl': 0}, 'call': {'count': 0, 'pnl': 0, 'wr': 0},
                       'raise': {'count': 0, 'pnl': 0, 'wr': 0}}
    for m in matches:
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            is_bb = h.get('bb_player') == OUR_BOT
            river_actions = [(s, pl, a, amt)
                             for s, pl, a, amt in h['actions'] if s == 'river']
            opp_bet_on_river = any(a == 'raise' and pl !=
                                   OUR_BOT for s, pl, a, amt in river_actions)
            if not opp_bet_on_river:
                continue
            our_river_act = None
            for s, pl, a, amt in river_actions:
                if pl == OUR_BOT and a in ('fold', 'call', 'raise'):
                    our_river_act = a
            if not our_river_act:
                continue

            d = river_facing[our_river_act]
            d['count'] += 1
            d['pnl'] += award
            if our_river_act in ('call', 'raise') and award > 0:
                d['wr'] += 1

            pos = river_facing_bb if is_bb else river_facing_sb
            pos[our_river_act]['count'] += 1
            pos[our_river_act]['pnl'] += award
            if our_river_act in ('call', 'raise') and award > 0:
                pos[our_river_act]['wr'] += 1

    for act in ['fold', 'call', 'raise']:
        d = river_facing[act]
        if d['count'] > 0:
            wr_str = f"WR={d['wr']/d['count']*100:.1f}%" if act != 'fold' else ""
            p(f"  {act:8s}: {d['count']:5d}x, P&L={d['pnl']:+9,}, avg={d['pnl']/d['count']:+.1f}  {wr_str}")
    p("\n  BY POSITION (facing river bet):")
    for label, pos in [("BB", river_facing_bb), ("SB", river_facing_sb)]:
        p(f"  {label}:")
        for act in ['fold', 'call', 'raise']:
            d = pos[act]
            if d['count'] > 0:
                wr_str = f"WR={d['wr']/d['count']*100:.1f}%" if act != 'fold' else ""
                p(f"    {act:8s}: {d['count']:4d}x, P&L={d['pnl']:+8,}, avg={d['pnl']/d['count']:+.1f} {wr_str}")

    # SECTION 6: OUR BETTING — WHEN WE BET, WHAT HAPPENS
    p()
    p("="*80)
    p("SECTION 6: OUR BETTING BY STREET — OPPONENT RESPONSE")
    p("="*80)
    our_bets = defaultdict(lambda: {'bet_count': 0, 'opp_fold': 0, 'opp_call': 0,
                                    'opp_raise': 0, 'pnl_fold': 0, 'pnl_call': 0, 'pnl_raise': 0,
                                    'wr_call': 0, 'wr_raise': 0})
    for m in matches:
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            actions = h['actions']
            for i, (s, pl, a, amt) in enumerate(actions):
                if pl == OUR_BOT and a == 'raise' and s != 'pre-flop':
                    d = our_bets[s]
                    d['bet_count'] += 1
                    # find opp response
                    for j in range(i+1, len(actions)):
                        s2, pl2, a2, amt2 = actions[j]
                        if pl2 != OUR_BOT:
                            if a2 == 'fold':
                                d['opp_fold'] += 1
                                d['pnl_fold'] += award
                            elif a2 == 'call':
                                d['opp_call'] += 1
                                d['pnl_call'] += award
                                if award > 0:
                                    d['wr_call'] += 1
                            elif a2 == 'raise':
                                d['opp_raise'] += 1
                                d['pnl_raise'] += award
                                if award > 0:
                                    d['wr_raise'] += 1
                            break

    for st in ['flop', 'turn', 'river']:
        d = our_bets[st]
        if d['bet_count'] == 0:
            continue
        p(f"\n{st}: {d['bet_count']} bets")
        total_resp = d['opp_fold'] + d['opp_call'] + d['opp_raise']
        if total_resp > 0:
            p(f"  Opp folds: {d['opp_fold']:4d} ({d['opp_fold']/total_resp*100:.0f}%)  P&L={d['pnl_fold']:+8,}")
            cc = d['opp_call']
            wr = d['wr_call']/cc*100 if cc else 0
            p(f"  Opp calls: {cc:4d} ({cc/total_resp*100:.0f}%)  P&L={d['pnl_call']:+8,}  WR={wr:.0f}%")
            rc = d['opp_raise']
            wr2 = d['wr_raise']/rc*100 if rc else 0
            p(f"  Opp raises:{rc:4d} ({rc/total_resp*100:.0f}%)  P&L={d['pnl_raise']:+8,}  WR={wr2:.0f}%")

    # SECTION 7: BIG POT ANALYSIS (>300 chips)
    p()
    p("="*80)
    p("SECTION 7: BIG POT ANALYSIS (|award| > 300)")
    p("="*80)
    big_wins = []
    big_losses = []
    for m in matches:
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            if abs(award) > 300:
                entry = {'award': award, 'round': h['round'], 'opp': m['opponent'],
                         'street': h['last_street'], 'is_bb': h.get('bb_player') == OUR_BOT,
                         'board': h['board'], 'hole': h['hole'].get(OUR_BOT, []),
                         'actions': h['actions']}
                if award > 0:
                    big_wins.append(entry)
                else:
                    big_losses.append(entry)

    p(f"Big wins:   {len(big_wins):4d}, total={sum(e['award'] for e in big_wins):+,}")
    p(f"Big losses: {len(big_losses):4d}, total={sum(e['award'] for e in big_losses):+,}")
    p()

    street_big_w = Counter(e['street'] for e in big_wins)
    street_big_l = Counter(e['street'] for e in big_losses)
    p("Big wins by terminal street:")
    for s in ['pre-flop', 'flop', 'turn', 'river']:
        p(f"  {s:12s}: {street_big_w.get(s, 0)}")
    p("Big losses by terminal street:")
    for s in ['pre-flop', 'flop', 'turn', 'river']:
        p(f"  {s:12s}: {street_big_l.get(s, 0)}")

    # Hand categories in big losses
    p("\nBig losses by our hand category:")
    cat_losses = defaultdict(lambda: {'count': 0, 'pnl': 0})
    for e in big_losses:
        if e['hole'] and e['board']:
            cat = hand_category(e['hole'], e['board'])
        else:
            cat = 'unknown'
        cat_losses[cat]['count'] += 1
        cat_losses[cat]['pnl'] += e['award']
    for cat, d in sorted(cat_losses.items(), key=lambda x: x[1]['pnl']):
        p(f"  {cat:15s}: {d['count']:4d}x, P&L={d['pnl']:+9,}")

    # Position in big losses
    bb_big_l = sum(1 for e in big_losses if e['is_bb'])
    sb_big_l = sum(1 for e in big_losses if not e['is_bb'])
    p(f"\nBig losses: BB={bb_big_l}, SB={sb_big_l}")

    # SECTION 8: AUCTION ANALYSIS
    p()
    p("="*80)
    p("SECTION 8: AUCTION ANALYSIS")
    p("="*80)
    auc_won = {'count': 0, 'pnl': 0, 'bid_total': 0}
    auc_lost = {'count': 0, 'pnl': 0}
    auc_hands_total = 0
    for m in matches:
        for h in m['hands']:
            if 'auction' not in h['streets_seen']:
                continue
            auc_hands_total += 1
            award = h['awards'].get(OUR_BOT, 0)
            our_bid = h['bids'].get(OUR_BOT, 0)
            opp = m['opponent']
            opp_revealed = any(pl != OUR_BOT for pl in h['revealed'])
            if opp_revealed:
                auc_won['count'] += 1
                auc_won['pnl'] += award
                auc_won['bid_total'] += our_bid
            else:
                auc_lost['count'] += 1
                auc_lost['pnl'] += award

    p(f"Auction hands: {auc_hands_total}")
    wc = auc_won['count']
    lc = auc_lost['count']
    p(f"Won auction: {wc} ({wc/(wc+lc)*100:.0f}%), P&L={auc_won['pnl']:+,}, avg={auc_won['pnl']/wc:.1f}" if wc else "Won: 0")
    p(f"Lost auction: {lc} ({lc/(wc+lc)*100:.0f}%), P&L={auc_lost['pnl']:+,}, avg={auc_lost['pnl']/lc:.1f}" if lc else "Lost: 0")
    if wc:
        p(f"Avg winning bid: {auc_won['bid_total']/wc:.1f}")

    # SECTION 9: OPPONENT EXPLOIT PATTERNS (losses only)
    p()
    p("="*80)
    p("SECTION 9: HOW OPPONENTS BEAT US (loss matches only)")
    p("="*80)
    for m in sorted(loss_matches, key=lambda x: x['our_score']):
        opp = m['opponent']
        score = m['our_score']
        hands = m['hands']
        total_hands = len(hands)

        opp_raise_pf = sum(1 for h in hands for s, pl, a,
                           amt in h['actions'] if pl != OUR_BOT and s == 'pre-flop' and a == 'raise')
        opp_raise_post = sum(1 for h in hands for s, pl, a, amt in h['actions'] if pl != OUR_BOT and s in (
            'flop', 'turn', 'river') and a == 'raise')
        opp_folds_to_us = sum(1 for h in hands for s, pl, a,
                              amt in h['actions'] if pl != OUR_BOT and a == 'fold' and s != 'pre-flop')
        our_folds_post = sum(1 for h in hands for s, pl, a,
                             amt in h['actions'] if pl == OUR_BOT and a == 'fold' and s != 'pre-flop')

        river_hands = [h for h in hands if 'river' in h['streets_seen']]
        river_pnl = sum(h['awards'].get(OUR_BOT, 0)
                        for h in hands if h['last_street'] == 'river')

        pf_pnl = sum(h['awards'].get(OUR_BOT, 0)
                     for h in hands if h['last_street'] == 'pre-flop')
        flop_pnl = sum(h['awards'].get(OUR_BOT, 0)
                       for h in hands if h['last_street'] == 'flop')
        turn_pnl = sum(h['awards'].get(OUR_BOT, 0)
                       for h in hands if h['last_street'] == 'turn')

        opp_style = "unknown"
        if total_hands > 0:
            opp_pf_rate = opp_raise_pf / total_hands
            opp_post_rate = opp_raise_post / \
                max(1, total_hands -
                    sum(1 for h in hands if h['last_street'] == 'pre-flop'))
            if opp_pf_rate > 0.35 and opp_post_rate > 0.40:
                opp_style = "MANIAC"
            elif opp_pf_rate > 0.25:
                opp_style = "AGG"
            elif opp_pf_rate < 0.12:
                opp_style = "TIGHT"
            elif opp_post_rate > 0.35:
                opp_style = "POSTFLOP-AGG"
            else:
                opp_style = "NORMAL"

        p(f"\n  {opp:30s} {score:+8,} [{opp_style}]")
        p(f"    PF={pf_pnl:+6,} Flop={flop_pnl:+6,} Turn={turn_pnl:+6,} River={river_pnl:+6,}")
        p(f"    Opp PF-raises={opp_raise_pf} Post-bets={opp_raise_post} Their-folds={opp_folds_to_us} Our-folds={our_folds_post}")

    # SECTION 10: PREFLOP PATTERNS
    p()
    p("="*80)
    p("SECTION 10: PREFLOP PATTERNS")
    p("="*80)
    pf_open = {'sb_open': 0, 'sb_fold': 0, 'sb_raise': 0, 'bb_call_vs_raise': 0,
               'bb_fold_vs_raise': 0, 'bb_3bet': 0, 'bb_check': 0, 'bb_raise_vs_limp': 0}
    for m in matches:
        for h in m['hands']:
            is_bb = h.get('bb_player') == OUR_BOT
            pf_actions = [(s, pl, a, amt) for s, pl, a,
                          amt in h['actions'] if s == 'pre-flop' and a != 'blind']
            if not is_bb:
                for s, pl, a, amt in pf_actions:
                    if pl == OUR_BOT:
                        if a == 'fold':
                            pf_open['sb_fold'] += 1
                        elif a == 'raise':
                            pf_open['sb_raise'] += 1
                            pf_open['sb_open'] += 1
                        elif a == 'call':
                            pf_open['sb_open'] += 1
                        break
            else:
                opp_raised = any(a == 'raise' and pl !=
                                 OUR_BOT for s, pl, a, amt in pf_actions)
                for s, pl, a, amt in pf_actions:
                    if pl == OUR_BOT:
                        if opp_raised:
                            if a == 'fold':
                                pf_open['bb_fold_vs_raise'] += 1
                            elif a == 'call':
                                pf_open['bb_call_vs_raise'] += 1
                            elif a == 'raise':
                                pf_open['bb_3bet'] += 1
                        else:
                            if a == 'check':
                                pf_open['bb_check'] += 1
                            elif a == 'raise':
                                pf_open['bb_raise_vs_limp'] += 1
                        break

    sb_total = pf_open['sb_open'] + pf_open['sb_fold']
    p(f"SB open rate: {pf_open['sb_open']}/{sb_total} = {pf_open['sb_open']/sb_total*100:.1f}%" if sb_total else "")
    p(f"SB raise rate: {pf_open['sb_raise']}/{sb_total} = {pf_open['sb_raise']/sb_total*100:.1f}%" if sb_total else "")
    bb_faced = pf_open['bb_fold_vs_raise'] + \
        pf_open['bb_call_vs_raise'] + pf_open['bb_3bet']
    p(f"BB fold to raise: {pf_open['bb_fold_vs_raise']}/{bb_faced} = {pf_open['bb_fold_vs_raise']/bb_faced*100:.1f}%" if bb_faced else "")
    bb_limp = pf_open['bb_check'] + pf_open['bb_raise_vs_limp']
    p(f"BB raise vs limp: {pf_open['bb_raise_vs_limp']}/{bb_limp} = {pf_open['bb_raise_vs_limp']/bb_limp*100:.1f}%" if bb_limp else "")

    # SECTION 11: MULTI-STREET AGGRESSION FROM OPPONENTS
    p()
    p("="*80)
    p("SECTION 11: MULTI-STREET OPPONENT AGGRESSION")
    p("="*80)
    opp_barrel = defaultdict(lambda: {'count': 0, 'our_pnl': 0})
    for m in matches:
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            opp_bet_streets = set()
            for s, pl, a, amt in h['actions']:
                if pl != OUR_BOT and a == 'raise' and s in ('flop', 'turn', 'river'):
                    opp_bet_streets.add(s)
            n = len(opp_bet_streets)
            if n > 0:
                label = f"{n}-barrel"
                if n >= 3:
                    label = "3-barrel(F+T+R)"
                elif n == 2:
                    if 'flop' in opp_bet_streets and 'turn' in opp_bet_streets:
                        label = "2-barrel(F+T)"
                    elif 'flop' in opp_bet_streets and 'river' in opp_bet_streets:
                        label = "2-barrel(F+R)"
                    elif 'turn' in opp_bet_streets and 'river' in opp_bet_streets:
                        label = "2-barrel(T+R)"
                opp_barrel[label]['count'] += 1
                opp_barrel[label]['our_pnl'] += award

    for label in sorted(opp_barrel.keys()):
        d = opp_barrel[label]
        p(f"  {label:20s}: {d['count']:5d}x, our P&L={d['our_pnl']:+9,}, avg={d['our_pnl']/d['count']:+.1f}")

    # SECTION 12: FOLD EQUITY — OPPONENT FOLDS TO OUR BETS
    p()
    p("="*80)
    p("SECTION 12: FOLD EQUITY BY STREET")
    p("="*80)
    for st in ['flop', 'turn', 'river']:
        d = our_bets[st]
        if d['bet_count'] == 0:
            continue
        total = d['opp_fold'] + d['opp_call'] + d['opp_raise']
        if total > 0:
            fe = d['opp_fold']/total*100
            p(f"  {st}: {d['opp_fold']}/{total} = {fe:.1f}% fold equity")

    # SECTION 13: SPECIFIC LOSS PATTERNS — RIVER CALLING BY HAND STRENGTH
    p()
    p("="*80)
    p("SECTION 13: RIVER CALLS BY HAND STRENGTH (when we call river bet)")
    p("="*80)
    river_call_by_cat = defaultdict(lambda: {'count': 0, 'pnl': 0, 'wins': 0})
    for m in matches:
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            river_actions = [(s, pl, a, amt)
                             for s, pl, a, amt in h['actions'] if s == 'river']
            opp_bet = any(a == 'raise' and pl != OUR_BOT for s,
                          pl, a, amt in river_actions)
            we_call = any(a == 'call' and pl == OUR_BOT for s,
                          pl, a, amt in river_actions)
            if not opp_bet or not we_call:
                continue
            hole = h['hole'].get(OUR_BOT, [])
            board = h['board']
            if hole and board:
                cat = hand_category(hole, board)
            else:
                cat = 'unknown'
            river_call_by_cat[cat]['count'] += 1
            river_call_by_cat[cat]['pnl'] += award
            if award > 0:
                river_call_by_cat[cat]['wins'] += 1

    for cat, d in sorted(river_call_by_cat.items(), key=lambda x: x[1]['pnl']):
        wr = d['wins']/d['count']*100 if d['count'] else 0
        p(f"  {cat:15s}: {d['count']:4d}x, P&L={d['pnl']:+8,}, WR={wr:.0f}%")

    # SECTION 14: OUR RIVER BETS BY HAND STRENGTH
    p()
    p("="*80)
    p("SECTION 14: OUR RIVER BETS BY HAND STRENGTH (when we bet river)")
    p("="*80)
    river_bet_by_cat = defaultdict(
        lambda: {'count': 0, 'pnl': 0, 'fold': 0, 'call': 0, 'call_win': 0, 'raise': 0})
    for m in matches:
        for h in m['hands']:
            award = h['awards'].get(OUR_BOT, 0)
            actions = h['actions']
            for i, (s, pl, a, amt) in enumerate(actions):
                if s == 'river' and pl == OUR_BOT and a == 'raise':
                    hole = h['hole'].get(OUR_BOT, [])
                    board = h['board']
                    cat = hand_category(
                        hole, board) if hole and board else 'unknown'
                    d = river_bet_by_cat[cat]
                    d['count'] += 1
                    for j in range(i+1, len(actions)):
                        s2, pl2, a2, amt2 = actions[j]
                        if pl2 != OUR_BOT:
                            if a2 == 'fold':
                                d['fold'] += 1
                            elif a2 == 'call':
                                d['call'] += 1
                                if award > 0:
                                    d['call_win'] += 1
                            elif a2 == 'raise':
                                d['raise'] += 1
                            break
                    d['pnl'] += award

    for cat, d in sorted(river_bet_by_cat.items(), key=lambda x: x[1]['pnl']):
        total = d['fold'] + d['call'] + d['raise']
        fe = d['fold']/total*100 if total else 0
        cwr = d['call_win']/d['call']*100 if d['call'] else 0
        p(f"  {cat:15s}: {d['count']:4d}x, P&L={d['pnl']:+8,}, FE={fe:.0f}%, call_WR={cwr:.0f}%")

    # SECTION 15: OPPONENT RECURRING EXPLOIT SUMMARY
    p()
    p("="*80)
    p("SECTION 15: REPEAT OPPONENTS & PATTERN")
    p("="*80)
    opp_stats = defaultdict(lambda: {'matches': 0, 'score': 0, 'wins': 0})
    for m in matches:
        o = m['opponent']
        opp_stats[o]['matches'] += 1
        opp_stats[o]['score'] += m['our_score']
        if m['our_score'] > 0:
            opp_stats[o]['wins'] += 1

    for opp, d in sorted(opp_stats.items(), key=lambda x: x[1]['score']):
        if d['matches'] >= 1:
            p(f"  {opp:30s}: {d['matches']:2d} match(es), {d['wins']}W-{d['matches']-d['wins']}L, P&L={d['score']:+8,}")

    return '\n'.join(out)


# MAIN
files = glob.glob(os.path.join(LOG_DIR, "*.log"))
if not files:
    files = glob.glob(os.path.join(LOG_DIR, "*"))
print(f"Found {len(files)} log files")

matches = []
seen = set()
for f in files:
    m = parse_log(f)
    if m:
        key = (m['opponent'], m['our_score'])
        if key not in seen:
            seen.add(key)
            matches.append(m)

print(f"Parsed {len(matches)} unique matches")
loss_matches = [m for m in matches if m['our_score'] < 0]

result = analyze(matches)
print(result)

with open('v18_new_results.txt', 'w', encoding='utf-8') as f:
    f.write(result)
print("\nSaved to v18_new_results.txt")
