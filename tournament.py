"""
Round-robin tournament script for pokerbots.
Runs every bot against every other bot and reports aggregate results.
"""
import subprocess
import sys
import re
import itertools
import os
import time

PYTHON_CMD = r"C:\Users\harsh\AppData\Local\Programs\Python\Python312\python.exe"
CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.py')
ENGINE_PATH = os.path.join(os.path.dirname(__file__), 'engine.py')

BOTS = [
    ('BotV2',  './botv2.py'),
    ('BotV3',  './botv3.py'),
    ('BotV4',  './botv4.py'),
    ('BotV5',  './botv5.py'),
    ('BotV6',  './botv6.py'),
    ('BotV7',  './botv7.py'),
    ('BotV8',  './botv8.py'),
    ('BotV9',  './botv9.py'),
    ('BotV10', './botv10.py'),
    ('BotV11', './botv11.py'),
    ('BotV12', './botv12.py'),
]


def write_config(bot1_name, bot1_file, bot2_name, bot2_file):
    with open(CONFIG_PATH, 'w') as f:
        f.write(f'PYTHON_CMD = r"{PYTHON_CMD}"\n')
        f.write(f"BOT_1_NAME = '{bot1_name}'\n")
        f.write(f"BOT_1_FILE = '{bot1_file}'\n")
        f.write(f"BOT_2_NAME = '{bot2_name}'\n")
        f.write(f"BOT_2_FILE = '{bot2_file}'\n")
        f.write("GAME_LOG_FOLDER = './logs'\n")


def run_match(bot1, bot2):
    """Run a match and return (bot1_bankroll, bot2_bankroll)."""
    write_config(bot1[0], bot1[1], bot2[0], bot2[1])
    try:
        result = subprocess.run(
            [PYTHON_CMD, ENGINE_PATH, '--small_log'],
            capture_output=True, text=True, timeout=300,
            cwd=os.path.dirname(__file__)
        )
        output = result.stdout + result.stderr
    except subprocess.TimeoutExpired:
        print(f"  TIMEOUT: {bot1[0]} vs {bot2[0]}")
        return 0, 0

    # Parse bankrolls from "Total Bankroll: <number>"
    bankrolls = re.findall(r'Total Bankroll:\s*([-\d]+)', output)
    if len(bankrolls) >= 2:
        return int(bankrolls[0]), int(bankrolls[1])
    else:
        print(f"  PARSE ERROR for {bot1[0]} vs {bot2[0]}")
        print(output[-500:] if len(output) > 500 else output)
        return 0, 0


def main():
    total_matches = len(BOTS) * (len(BOTS) - 1) // 2
    print(
        f"=== Round-Robin Tournament: {len(BOTS)} bots, {total_matches} matches ===\n")

    # Track cumulative bankroll and win count
    stats = {name: {'bankroll': 0, 'wins': 0, 'losses': 0,
                    'draws': 0, 'matches': 0} for name, _ in BOTS}
    match_results = []

    start = time.time()
    match_num = 0
    for (n1, f1), (n2, f2) in itertools.combinations(BOTS, 2):
        match_num += 1
        print(f"[{match_num}/{total_matches}] {n1} vs {n2} ...",
              end=' ', flush=True)
        b1, b2 = run_match((n1, f1), (n2, f2))
        match_results.append((n1, n2, b1, b2))

        stats[n1]['bankroll'] += b1
        stats[n2]['bankroll'] += b2
        stats[n1]['matches'] += 1
        stats[n2]['matches'] += 1

        if b1 > b2:
            stats[n1]['wins'] += 1
            stats[n2]['losses'] += 1
            winner = n1
        elif b2 > b1:
            stats[n2]['wins'] += 1
            stats[n1]['losses'] += 1
            winner = n2
        else:
            stats[n1]['draws'] += 1
            stats[n2]['draws'] += 1
            winner = 'DRAW'

        print(f"{n1}={b1:+d}  {n2}={b2:+d}  Winner: {winner}")

    elapsed = time.time() - start

    # Print leaderboard
    ranking = sorted(
        stats.items(), key=lambda x: x[1]['bankroll'], reverse=True)

    print(f"\n{'='*70}")
    print(f"{'TOURNAMENT LEADERBOARD':^70}")
    print(f"{'='*70}")
    print(f"{'Rank':<6}{'Bot':<10}{'Bankroll':>10}{'W':>5}{'L':>5}{'D':>5}{'Win%':>8}")
    print(f"{'-'*70}")
    for rank, (name, s) in enumerate(ranking, 1):
        win_pct = s['wins'] / s['matches'] * 100 if s['matches'] > 0 else 0
        print(
            f"{rank:<6}{name:<10}{s['bankroll']:>+10d}{s['wins']:>5}{s['losses']:>5}{s['draws']:>5}{win_pct:>7.1f}%")

    print(f"\nTotal time: {elapsed:.1f}s")

    # Restore config
    write_config('BotV10', './botv10.py', 'BotV4', './botv4.py')


if __name__ == '__main__':
    main()
