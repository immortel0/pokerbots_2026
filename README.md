# Pocket Aces 2 -- IIT Pokerbots 2026

Bot for the IIT Pokerbots 2026 tournament playing "Sneak Peek Hold'em," a No-Limit Texas Hold'em variant where players bid in a sealed auction after the flop to see one of the opponent's hole cards.

**Final submission: `botv18.py`**

Tournament: 415 teams, round-robin format. Each match is 1000 hands, 5000 chips/hand, 10/20 blinds. Scoring uses a sigmoid function on the cumulative bankroll differential.

---

## Table of Contents

- [Game Overview](#game-overview)
- [How V18 Works](#how-v18-works)
- [Version History](#version-history)
- [What Worked and What Did Not](#what-worked-and-what-did-not)
- [Server Results](#server-results)
- [Running Locally](#running-locally)
- [Repository Structure](#repository-structure)

---

## Game Overview

Sneak Peek Hold'em is standard NLHE with one key twist: after the flop is dealt, both players simultaneously submit sealed bids. The higher bidder wins the auction, pays the lower bid (second-price auction), and gets to see one randomly chosen hole card of their opponent. If bids are tied, both pay their own bid and both see one card.

This creates a fundamentally different dynamic from regular hold'em. Information has a quantifiable chip cost, and the auction decision itself becomes a major strategic battleground.

Parameters: 1000 rounds per match, 5000 chips per round, 10/20 blinds, 20 seconds total game clock, 2 vCPUs, 2GB RAM.

---

## How V18 Works

V18 is the product of 16 prior iterations, thousands of server matches worth of log analysis, and a lot of failed experiments. Here is what it actually does.

### Preflop

A static lookup table maps every possible hole card combination (rank pair + suited/offsuit) to a strength value between 0 and 1. The table was hand-tuned with specific overrides for premium hands (AA through 76s) and uses a formula based on high card value, kicker, gap, suitedness, and connectedness for the rest.

From the small blind (first to act preflop), the bot opens with a raise to 50 if the hand strength is >= 0.40, adjusted slightly based on opponent's fold-to-bet rate. From the big blind facing a limp, it raises to 60 with strength >= 0.50. Facing a raise in either position, it applies a size penalty proportional to the fraction of effective stack the raise represents, then 3-bets with >= 0.68 + penalty, calls with >= 0.46 + penalty, otherwise folds.

All-in calls are handled separately with opponent-profile-specific thresholds: tighter vs rare-raisers (0.65), looser vs shove-bots (0.52), and 0.60 by default.

### Auction Bidding

The auction is where Sneak Peek Hold'em diverges from standard hold'em, and the bot puts real effort here.

First, it estimates equity with a Monte Carlo simulation (30-60 samples depending on time remaining). It computes an `info_value` metric: `4 * equity * (1 - equity)`. This peaks at equity = 0.50 (maximum uncertainty, so information is most valuable) and drops toward 0 at the extremes (you already know if you are winning or losing).

If we have >= 3 prior auction bids from the opponent, the bot uses their median and average to calibrate. For high info-value spots, it bids slightly above the opponent's median. For moderate spots, slightly above their average. For low info-value spots, half the average.

The bid is capped at `min(my_chips, my_chips * 0.09, 100)`. This hard cap at 100 was tuned through server testing: V21 tried capping at 50 and regressed. The 9% of stack cap prevents the auction from draining chips in late-game situations.

In server results, V18 won 69.3% of auctions and the auction system was a net +104K contributor to P&L.

### Revealed Card Analysis

When the bot wins the auction, it analyzes the opponent's revealed card. The `analyze_revealed_card` function computes a threat score based on:
- Does the revealed rank pair with the board? (+0.45)
- Does the revealed suit have flush potential? (+0.25)
- Is the card connected to board cards? (+0.08 to +0.15)
- Is it a high card (J+)? (+0.10)

If the threat score is under 0.30, the card is classified as a "brick" (not dangerous). This brick/threat classification feeds into both calling (more aggressive when opp has a brick, tighter when they have a threatening card) and betting decisions (bigger bets when opp has a brick, smaller when their card connects).

### Equity Calculation

The bot uses three tiers of equity computation depending on what information is available and how much clock remains:

1. **Exact river equity**: On the river with 5 board cards known, enumerate all possible opponent hands. If one opponent card is revealed, iterate over the 45 remaining cards. If no card is revealed, iterate over all C(45,2) = 990 combinations. This is deterministic and precise.

2. **Exact turn equity with revealed card**: On the turn with one opponent card known, enumerate all river cards and all possible second opponent cards. More expensive but still tractable.

3. **Monte Carlo sampling**: For flop/turn without revealed card info, or when time is tight. Sample count ranges from 50 (under 4 seconds left) to 250 (large pot situations).

The dispatch logic in `_get_equity` selects the appropriate method based on street, available information, and remaining time.

### Postflop Decision-Making

This is where most of the complexity lives. The bot's postflop logic splits into two major branches: facing a bet (cost > 0) and acting first (cost == 0).

#### Facing a Bet

The core mechanism is the **bet discount system**. The bot computes raw equity, then subtracts a discount to get `adj_equity` (adjusted equity). The discount captures the insight that when someone bets into you, their range is stronger than average.

The base discount is `0.10 + 0.03 * opp_bets_this_hand` on the river and `0.05 + 0.02 * opp_bets_this_hand` on earlier streets. Additional modifiers:
- +0.05 if we lost the auction (opponent has information, we do not)
- Multiplied by 0.65 if opponent is known to be aggressive (their bets mean less)
- +0.04 on scary boards (flush/straight possible) without two pair
- +0.03 on paired boards without two pair
- -0.04 if we won the auction and opp's card is a brick (their hand is weaker)
- +0.03 if we won the auction and opp's card is threatening

**River calling has special logic by hand tier:**

- Monster (full house+): Always call. Also raise to 75% pot if equity >= 0.85.
- Strong (flush/straight/trips): Call if equity >= 0.35. Raise to 65% pot if equity >= 0.80.
- Two pair: Call if adj_equity >= 0.42 (0.40 if opponent hasn't bet all 3 streets). This was a critical threshold -- two pair was V18's biggest losing hand category. The three-barrel threshold (0.42) recognizes that opponents who bet flop, turn, AND river usually have it.
- Everything else: Falls through to a river_base threshold that scales with bet size (0.45 for small bets up to 0.58 for very large bets from stations), plus penalties for weak hands against triple barrels (capped at +0.08 total penalty).

When re-raised, the bot is very tight: only re-raises back with adj_equity >= 0.88, otherwise needs monster + 0.45 equity or strong + 0.55 equity to call.

**Non-river streets** are simpler:
- Quick fold with no pair, no draw, and cost > 40
- Big bet fold (> 50% effective stack) without top pair unless we have a draw
- On turns against multi-street barrels, fold low_pair/nothing if adj_equity < 0.55
- Otherwise, call if adj_equity beats pot odds + 0.06 + a size adjustment

#### Acting First (cost == 0)

When checked to, the bot follows a tiered betting system:

If the pot is still 30 or less (limped pot), it uses raw preflop strength to decide whether to bet a 60% pot continuation.

Otherwise, it computes equity and works through tiers:

1. **River with monster/strong** (equity >= 0.40/0.42): Value bet 50-80% pot, bigger against stations.
2. **River with two_pair/top_pair** (equity >= 0.52): Same sizing.
3. **General value territory** (equity >= 0.58): Bet 50-65% pot. But on the river, low_pair/nothing/mid_pair are blocked from betting here (learned from failed experiments that these "value bets" actually lose money when called).
4. **Semi-bluff/thin value** (equity >= 0.46): Bet 33-45% pot but only against opponents that fold enough. Suppressed against calling stations and loose-aggressive players.
5. **Flop semi-bluff draws**: 25% of the time, bet draws on the flop if we raised preflop and opponent folds often.
6. **River bluff**: 10% of the time, bluff on the river with < 0.18 equity against frequent folders.

All bet sizes include a random noise component (e.g., 0.50 + uniform(0, 0.12)) to prevent opponents from reading exact hand strength from sizing.

### Opponent Modeling

The `OpponentModel` tracks:
- VPIP (voluntarily put money in pot) and PFR (preflop raise frequency)
- Fold-to-bet rate
- Auction bid history (for calibrating bid amounts)
- Postflop aggression (bet frequency vs check frequency)
- Special classifications: shove-bot, rare-raiser-shover, calling station, loose-aggressive, high-PFR

These feed into adjustments throughout the bot's decision-making. For example, against calling stations the bot suppresses bluffs and thin bets, uses larger value bets, applies tighter river defense. Against shove-bots, preflop all-in calls use a looser threshold. Against loose-aggressives, the bet discount is reduced (their bets mean less).

### Other Details

Each hand, the bot adds a small random noise term (`hand_noise`, uniform -0.02 to +0.02) to its river calling threshold. This prevents opponents from precisely mapping the bot's fold/call boundary.

The bot tracks which streets the opponent has bet on (`opp_bet_streets`). An opponent who has bet the flop, turn, AND river (triple barrel) gets extra penalty in the river calling decision.

There is a panic fallback: if the game clock drops below 1 second, the bot checks or folds immediately. There is also a blanket try/except around the main decision logic that defaults to check/fold on any unhandled exception, preventing crashes from forfeiting matches.

---

## Version History

The bot went through 24 versions. Here is the progression, what each version tried, and whether it worked.

### Early Exploration (V2-V7)

| Version | Lines | What It Did |
|---------|-------|-------------|
| V2 | 493 | Baseline. Monte Carlo equity (400 samples), precomputed preflop table, basic opponent bid tracking. |
| V3 | 499 | Added shove-bot detection, draw detection (flush/straight draws), street tracking. |
| V4 | 573 | Hand rank categorization from eval7 scores, information discount concept, bluff/value tracking. |
| V5 | 594 | Threshold tuning of V4, no structural changes. |
| V6 | 542 | Intentional simplification. Dropped several V4/V5 features that seemed to overfit. Simpler opponent model. |
| V7 | 566 | Added board texture reading (scary/paired boards). First version that looked at the board itself, not just hand strength. |

These were the learning phase. No server results because the bot was not competitive enough to upload. The key realization from V2-V7 was that raw Monte Carlo equity is not enough -- you need board texture awareness and opponent classification.

### Architecture Overhaul (V8-V12)

| Version | Lines | What It Did |
|---------|-------|-------------|
| V8 | 770 | Major rewrite. Extracted equity into modular functions. Added exact river equity computation, exact turn equity with known opponent card, `analyze_revealed_card`. Observer-pattern opponent model with profile fitting. |
| V9 | 876 | Added investment ceilings (cap how much to risk with marginal hands), range discounts, triple barrel detection. Most complex version so far. |
| V10 | 673 | Deliberate simplification. Kept V8's exact equity and modular design, stripped V9's complex opponent model back to simple properties. The hypothesis was V9 was overfitting. |
| V11 | 824 | Merged V9's features back into V10's cleaner architecture. Investment ceilings + exact equity + observer model. |
| V12 | 948 | Added board straight/flush detection functions, heavy bidder detection, 75th percentile bid tracking, strong two-pair distinction. Most lines of code in the series. |

V8 was the pivotal version. Moving from Monte Carlo to exact equity on the river was a huge accuracy improvement. But V9 and V12 showed that adding more features does not always help -- the jump to V10 (simplification) was deliberate after watching V9 lose to bots it should have beaten.

### Data-Driven Refinement (V13-V17)

| Version | Lines | What It Did | Server Result |
|---------|-------|-------------|---------------|
| V13 | 919 | V10 + 8 targeted fixes from 29-match loss analysis. Pot-size-aware river calling, investment ceilings, auction-loss penalties, tighter BB defense. | Not directly tested |
| V13(v12fixed) | 1148 | Emergency fix after V10's auction disaster (-676K over 5 matches). Reverted auction to V9's conservative approach. | Not directly tested |
| V14 | 747 | "Surgical Fix" -- V10 with ONLY two changes: river bet-size-aware fold threshold and station detection. Dramatic simplification down to smallest file in the series. | First competitive upload |
| V15 | 857 | V14 + 6 fixes from 88-match analysis: universal river bet-size scaling, low-pair fold discipline, stronger auction-loss penalty, tighter shove calls. | Improved over V14 |
| V16 | 890 | V15 + 6 more fixes from 152-match analysis: river raise overhaul, three-street escalation penalty, BB river position penalty, auction bid cap at 200. | Further improvement |
| V17 | 936 | V16 + 7 fixes from 57-match analysis: river penalty cap at 0.08 (was over-folding flushes/straights), two-pair reclassification, broader station/maniac detection, per-hand threshold randomization, auction cap 200 -> 100, removed BB river penalty (was counterproductive). | 44W-19L on server |

V14 was a turning point. After the feature bloat of V12/V13, stripping down to just two proven fixes from actual match data outperformed everything before it. From V14 onward, every change was driven by concrete log analysis rather than theory.

V17 was the first version to crack the top 10 (44W-19L, sigmoid 0.604). It introduced the capped river penalty system that V18 inherited.

### V18: Final Version

V18 inherited V17's full strategy and added five specific fixes (internally called FIX A through FIX E):

- **FIX A**: River value betting protection -- only bet strong+ hands on the river (monster/strong get value bets at 0.40/0.42 equity, two_pair/top_pair at 0.52). Previously the bot sometimes bet weak hands on the river and got raised off them.
- **FIX B**: Two-pair three-barrel threshold at 0.42 -- tighter when opponent has bet all three streets.
- **FIX C**: Block weak-hand river bets -- low_pair, nothing, and mid_pair (below 0.72 equity) are forbidden from betting on the river even if they pass the general equity threshold. This was learned from data: these bets showed profit only because opponents folded, but the fold equity did not compensate for the times they got called.
- **FIX D**: Monster and strong hand river value bet thresholds at 0.40 and 0.42 respectively, with an auction-loss penalty that raises these thresholds.
- **FIX E**: Turn calling tightness -- fold low_pair/nothing on the turn vs multi-street barrels if adj_equity < 0.55.

Server results with the original field (246 matches): 154W-92L, sigmoid 0.5691.
Server results with the improved field (65 matches, later upload): 38W-27L, sigmoid 0.5450.

### Post-V18 Experiments (V19-V24)

All of these were attempts to improve on V18. None of them succeeded in local testing against V18.

| Version | Change | Local Result vs V18 | Why It Failed |
|---------|--------|-------------------|---------------|
| V19a | Lowered river value bet threshold for two_pair/top_pair (0.52 -> 0.45) | Failed on server | Thin value bets at lower threshold got called by stronger hands |
| V19b | V19a + explicit river fold discipline for low_pair/mid_pair | Failed on server | Cumulative changes interacted badly |
| V19c | V19b + pot-commitment logic for two_pair on river | Failed on server | Three changes at once was too much; could not isolate what broke |
| V20 | BB river defense tightening (+0.05 to threshold in BB) | 12-8 (beat V18). 52W-24L on server | This one actually worked. It was the only variant to beat V18 locally. |
| V21 | V20 + auction bid cap lowered from 100 to 50 | 27W-23L on server | Auction cap hurt. V18's auction was already a net positive edge. |
| V22 | V18 + block BB weak river bets at 0.46 equity path | 15-25 (37.5%) | The "leak" was an illusion. Those bets had fold equity that the logs did not show. |
| V23 | V18 + deficit-based calling tightening (play tighter when losing, later in match) | 17-23 (42.5%) | V18's calling ranges are already well-calibrated. Tightening them makes the bot exploitable. |
| V24 | V18 + bigger bet sizing when opponent's revealed card is a brick (+0.15 boost) | 18-22 (45.0%) | Closest variant to V18 but still lost. Bigger bets caused opponents to fold hands that would have called normal sizing. |

The lesson from V19-V24: V18 is a local optimum. Small changes in any direction regress. The only successful change was V20's BB river fix, and even that was a narrow improvement.

---

## What Worked and What Did Not

### What worked

- **Exact equity on river**: Moving from Monte Carlo (noisy) to exact enumeration (deterministic) on the river was probably the single biggest improvement across the whole project. On the river with one opponent card known, you only need to check 45 hands.
- **Data-driven threshold tuning**: Every threshold in V18 was set by looking at actual server match logs, not by theory. The river calling thresholds, the two-pair three-barrel cutoff, the auction bid cap -- all came from analyzing thousands of hands of real data.
- **Auction information exploitation**: The revealed card analysis system gave a real edge. Knowing when the opponent's card is a brick vs a threat meaningfully changes the correct calling and betting thresholds.
- **Opponent classification**: Detecting stations, shove-bots, and aggressive players and adjusting strategy accordingly. Suppressing bluffs against stations alone probably saved tens of thousands of chips per match.
- **Small random noise in sizing and thresholds**: Prevents opponents from precisely mapping decision boundaries.
- **One change at a time**: V19's failure (3 changes at once, all failed on server) vs V20's success (one change, beat V18 locally and on server) proved that incremental changes are the only safe approach.

### What did not work

- **Feature bloat**: V9 (investment ceilings, range discounts) and V12 (heavy bidder detection, strong two-pair distinction) added lots of complexity for marginal or negative returns. V10 and V14 (simplification) outperformed them.
- **Fixing "leaks" from logs without accounting for fold equity**: Multiple times we identified a "losing" action in the logs (e.g., "weak river bets lose money when called"). But folding to capture that money also lost more by giving up the pots we would have won by betting and getting a fold. Log analysis shows one side of the ledger. The other side (what happens when you remove the action) has to be tested.
- **Loss compression / adaptive tightening**: V23 tried to play tighter when losing chips. It made the bot more predictable and exploitable.
- **Auction cap changes**: V21 halved the auction cap. The auction was already profitable, and reducing investment in it just gave away edge.
- **Positional bid adjustments, preflop sizing noise, overbetting**: Various theoretical suggestions that sounded reasonable but either had no measurable effect or actively hurt.

---

## Server Results

### V18 on original field (246 matches)
- Win-Loss: 154W-92L (62.6%)
- Sigmoid score: 0.5691

### V18 on improved field (65 matches, later re-upload)
- Win-Loss: 38W-27L (58.5%)
- Sigmoid score: 0.5450

### V20 (BB river fix, best variant)
- Win-Loss: 52W-24L (68.4%)
- Sigmoid score: 0.5825

### Key P&L breakdown (65-match new field)
- BB river (biggest leak): -196,673 chips across 5,008 hands (-39.3/hand)
- SB river (biggest strength): +189,163 chips across 4,085 hands (+46.3/hand)
- Auction net contribution: +104,000 chips (69.3% win rate)

---

## Running Locally

### Setup

```bash
pip install -r requirements.txt
```

Requires Python 3.12 and the `eval7` library.

### Single match

Edit `config.py` to specify which bot files to run, then:

```bash
python engine.py
```

### Tournament (round-robin)

`tournament_sigmoid.py` runs a multi-round tournament between two bots with sigmoid scoring:

```bash
python tournament_sigmoid.py
```

Edit the file to configure which bots to pit against each other and how many rounds to run.

---

## Repository Structure

```
.
├── botv18.py                # Final submission (V18)
├── botv2.py - botv24.py     # All prior versions (see Version History above)
├── engine.py                # Game engine
├── config.py                # Match configuration
├── pkbot/                   # Engine package (actions, states, runner, base)
├── tournament_sigmoid.py    # Round-robin tournament runner with sigmoid scoring
├── tournament.py            # Older tournament runner
├── example_bot.py           # Provided example bot
├── BOT_GUIDE.md             # API documentation for the engine
├── ps.md                    # Problem statement
├── requirements.txt         # Python dependencies
├── logs/                    # Raw game logs from engine.py runs
├── v*_logs_extracted/       # Extracted server logs for various versions
├── *_analysis.py            # Log analysis scripts for each version
└── *_results.txt            # Analysis outputs
```
