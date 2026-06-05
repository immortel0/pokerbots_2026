"""
Multi-round sigmoid-weighted tournament for pokerbots.

Instead of summing raw bankrolls (which can be skewed by a single variance
all-in hand), each match result is passed through a non-linear sigmoid
mapping before aggregation.

Sigmoid scoring:
  score = 1 / (1 + exp(-k * bankroll / norm))

  - bankroll: raw chip result for that match
  - norm:     normalisation constant (e.g. starting_stack * num_rounds / 10)
              so that typical wins/losses map to the ~0.3-0.7 range
  - k:        steepness parameter (higher = more winner-take-all)

A big +200k win and a +20k win both become "wins", but the sigmoid
compresses the outlier so it can't single-handedly dominate the ranking.
"""
import subprocess
import sys
import re
import itertools
import os
import time
import math
import statistics

# ── Config ──────────────────────────────────────────────────────────────────
PYTHON_CMD = r"C:\Users\harsh\AppData\Local\Programs\Python\Python312\python.exe"
CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.py')
ENGINE_PATH = os.path.join(os.path.dirname(__file__), 'engine.py')

NUM_TOURNAMENT_ROUNDS = 40          # how many times each pair plays
SIGMOID_K = 4.0        # steepness of sigmoid
SIGMOID_NORM = 50_000     # chip normalisation (≈ typical margin)

BOTS = [
    ('BotV24', './botv24.py'),
    ('BotV18', './botv18.py'),
]

# ── Helpers ─────────────────────────────────────────────────────────────────


def sigmoid(bankroll):
    """Map a raw bankroll to [0, 1] via logistic function."""
    x = SIGMOID_K * bankroll / SIGMOID_NORM
    return 1.0 / (1.0 + math.exp(-x))


def write_config(b1_name, b1_file, b2_name, b2_file):
    with open(CONFIG_PATH, 'w') as f:
        f.write(f'PYTHON_CMD = r"{PYTHON_CMD}"\n')
        f.write(f"BOT_1_NAME = '{b1_name}'\n")
        f.write(f"BOT_1_FILE = '{b1_file}'\n")
        f.write(f"BOT_2_NAME = '{b2_name}'\n")
        f.write(f"BOT_2_FILE = '{b2_file}'\n")
        f.write("GAME_LOG_FOLDER = './logs'\n")


def run_match(bot1, bot2):
    """Run one 1000-hand match. Returns (b1_bankroll, b2_bankroll)."""
    write_config(bot1[0], bot1[1], bot2[0], bot2[1])
    try:
        result = subprocess.run(
            [PYTHON_CMD, ENGINE_PATH, '--small_log'],
            capture_output=True, text=True, timeout=300,
            cwd=os.path.dirname(__file__))
        output = result.stdout + result.stderr
    except subprocess.TimeoutExpired:
        print(f"  TIMEOUT: {bot1[0]} vs {bot2[0]}")
        return 0, 0

    bankrolls = re.findall(r'Total Bankroll:\s*([-\d]+)', output)
    if len(bankrolls) >= 2:
        return int(bankrolls[0]), int(bankrolls[1])
    print(f"  PARSE ERROR: {bot1[0]} vs {bot2[0]}")
    print(output[-500:] if len(output) > 500 else output)
    return 0, 0

# ── Main ────────────────────────────────────────────────────────────────────


def main():
    pairs = list(itertools.combinations(BOTS, 2))
    total_matches = len(pairs) * NUM_TOURNAMENT_ROUNDS
    print(f"═══ Sigmoid-Weighted Tournament ═══")
    print(f"  Bots:   {', '.join(n for n, _ in BOTS)}")
    print(
        f"  Rounds: {NUM_TOURNAMENT_ROUNDS}  (each pair plays {NUM_TOURNAMENT_ROUNDS}×1000 hands)")
    print(f"  Total matches: {total_matches}")
    print(f"  Sigmoid k={SIGMOID_K}, norm={SIGMOID_NORM}\n")

    # Per-bot accumulators
    stats = {}
    for name, _ in BOTS:
        stats[name] = {
            'sigmoid_total': 0.0,   # sum of sigmoid scores across all matches
            'raw_bankroll':  0,
            'wins': 0, 'losses': 0, 'draws': 0,
            # raw bankroll per match (for variance calc)
            'match_bankrolls': [],
            'match_sigmoids':  [],   # sigmoid score per match
            'matches': 0,
        }

    # Pairwise result table  (name_a, name_b) -> list of (raw_a, raw_b, sig_a, sig_b)
    pairwise = {}

    start = time.time()
    match_num = 0

    for rnd in range(1, NUM_TOURNAMENT_ROUNDS + 1):
        print(f"──── Tournament Round {rnd}/{NUM_TOURNAMENT_ROUNDS} ────")
        for (n1, f1), (n2, f2) in pairs:
            match_num += 1
            tag = f"[{match_num}/{total_matches}]"
            print(f"  {tag} {n1} vs {n2} ...", end=' ', flush=True)

            b1_raw, b2_raw = run_match((n1, f1), (n2, f2))
            s1 = sigmoid(b1_raw)
            s2 = sigmoid(b2_raw)

            # Record
            for name, raw, sig in [(n1, b1_raw, s1), (n2, b2_raw, s2)]:
                stats[name]['sigmoid_total'] += sig
                stats[name]['raw_bankroll'] += raw
                stats[name]['match_bankrolls'].append(raw)
                stats[name]['match_sigmoids'].append(sig)
                stats[name]['matches'] += 1

            key = (n1, n2)
            pairwise.setdefault(key, []).append((b1_raw, b2_raw, s1, s2))

            if b1_raw > b2_raw:
                stats[n1]['wins'] += 1
                stats[n2]['losses'] += 1
                winner = n1
            elif b2_raw > b1_raw:
                stats[n2]['wins'] += 1
                stats[n1]['losses'] += 1
                winner = n2
            else:
                stats[n1]['draws'] += 1
                stats[n2]['draws'] += 1
                winner = 'DRAW'

            print(f"raw {n1}={b1_raw:+d} {n2}={b2_raw:+d}  "
                  f"sig {s1:.3f}/{s2:.3f}  W={winner}")

    elapsed = time.time() - start

    # ── Leaderboard (sigmoid-ranked) ────────────────────────────────────────
    ranking = sorted(
        stats.items(), key=lambda x: x[1]['sigmoid_total'], reverse=True)

    n_matches = stats[ranking[0][0]]['matches']  # same for all bots

    print(f"\n{'='*90}")
    print(f"{'SIGMOID-WEIGHTED LEADERBOARD':^90}")
    print(f"{'='*90}")
    print(f"{'Rank':<5} {'Bot':<8} {'Σ Sigmoid':>10} {'Avg Sig':>8} "
          f"{'Raw Bank':>10} {'W':>4} {'L':>4} {'D':>3} {'Win%':>6} "
          f"{'σ(chips)':>10}")
    print(f"{'-'*90}")

    for rank, (name, s) in enumerate(ranking, 1):
        avg_sig = s['sigmoid_total'] / s['matches']
        win_pct = s['wins'] / s['matches'] * 100
        chip_std = statistics.pstdev(s['match_bankrolls']) if len(
            s['match_bankrolls']) > 1 else 0
        print(f"{rank:<5} {name:<8} {s['sigmoid_total']:>10.3f} {avg_sig:>8.4f} "
              f"{s['raw_bankroll']:>+10d} {s['wins']:>4} {s['losses']:>4} {s['draws']:>3} "
              f"{win_pct:>5.1f}% {chip_std:>10.0f}")

    # ── Head-to-Head detail ─────────────────────────────────────────────────
    print(f"\n{'='*90}")
    print(f"{'HEAD-TO-HEAD DETAIL':^90}")
    print(f"{'='*90}")
    for (n1, n2), results in sorted(pairwise.items()):
        wins1 = sum(1 for r in results if r[0] > r[1])
        wins2 = sum(1 for r in results if r[1] > r[0])
        avg_raw1 = statistics.mean([r[0] for r in results])
        avg_raw2 = statistics.mean([r[1] for r in results])
        avg_sig1 = statistics.mean([r[2] for r in results])
        avg_sig2 = statistics.mean([r[3] for r in results])
        print(f"\n  {n1} vs {n2}  ({wins1}-{wins2})")
        print(
            f"    {'Round':<7} {'Raw '+n1:>12} {'Raw '+n2:>12} {'Sig '+n1:>10} {'Sig '+n2:>10}")
        for i, (r1, r2, s1, s2) in enumerate(results, 1):
            print(f"    {i:<7} {r1:>+12d} {r2:>+12d} {s1:>10.4f} {s2:>10.4f}")
        print(
            f"    {'Avg':<7} {avg_raw1:>+12.0f} {avg_raw2:>+12.0f} {avg_sig1:>10.4f} {avg_sig2:>10.4f}")

    # ── Explanation of method ───────────────────────────────────────────────
    print(f"\n{'='*90}")
    print("SCORING METHOD:")
    print(
        f"  Each match bankroll B is mapped to score = 1/(1+exp(-{SIGMOID_K}*B/{SIGMOID_NORM}))")
    print(
        f"  A +50k win  → {sigmoid(50000):.3f}    A -50k loss → {sigmoid(-50000):.3f}")
    print(
        f"  A +200k win → {sigmoid(200000):.3f}    A -200k loss→ {sigmoid(-200000):.3f}")
    print(f"  Neutral (0) → {sigmoid(0):.3f}")
    print(f"  This compresses outlier blowouts so one lucky all-in can't dominate rankings.")

    print(f"\nTotal time: {elapsed:.1f}s")

    # Restore config
    write_config('BotV10', './botv10.py', 'BotV4', './botv4.py')


if __name__ == '__main__':
    main()
