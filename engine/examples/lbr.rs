//! How much local best response wins from a trained strategy (see `src/lbr.rs`).
//!
//!     cargo run --release --example lbr -- data/buckets.bin data/bot.bin --hands 20000 --threads 6 --seed 1
//!
//! Give `caller` instead of a strategy file for the untrained strategy, which always checks
//! or calls. Against it the best play is known, and the tool also prints what a simple
//! version of that play wins, what the attacker should win, and what the best play wins.
//! `--fold-call` limits the attacker to folding and calling, and `--after-flop` makes it
//! only call before the flop.

use std::thread;
use std::time::Instant;

use holdem::buckets::{future, preflop_bucket, river_odds, Buckets};
use holdem::cards::{card_set, Card};
use holdem::lbr::{exploit, Moves};
use holdem::mccfr::{Blueprint, Trainer};
use holdem::random::Rng;
use holdem::tree::{BetSizes, Tree};

const STACK: f64 = 200.0;
const BIG_BLIND: f64 = 2.0;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let (mut files, mut moves) = (vec![], Moves::All);
    let (mut hands, mut threads, mut seed) = (20_000, 6, 1);
    let mut words = args.iter();
    while let Some(word) = words.next() {
        let mut number = || -> u64 {
            let text = words.next().map(|text| text.replace('_', ""));
            text.and_then(|text| text.parse().ok()).expect("a whole number after each option")
        };
        match word.as_str() {
            "--hands" => hands = number(),
            "--threads" => threads = number() as usize,
            "--seed" => seed = number(),
            "--fold-call" => moves = Moves::FoldCall,
            "--after-flop" => moves = Moves::AfterFlop,
            _ => files.push(word.as_str()),
        }
    }
    let [buckets_path, strategy_path] = files[..] else {
        let options = "[--hands N] [--threads N] [--seed N] [--fold-call | --after-flop]";
        eprintln!("usage: lbr BUCKETS STRATEGY|caller {options}");
        std::process::exit(2);
    };

    let buckets = Buckets::load(buckets_path).expect("cannot read the buckets");
    let tree = Tree::holdem(STACK as u32, 1, BIG_BLIND as u32, &BetSizes::default());
    let strategy = if strategy_path == "caller" {
        Trainer::new(&tree).blueprint(&tree, buckets.fingerprint)
    } else {
        let strategy = Blueprint::load(strategy_path, &tree, buckets.fingerprint);
        strategy.expect("cannot read the strategy")
    };

    let menu = match moves {
        Moves::All => "every action of the tree",
        Moves::AfterFlop => "calls before the flop, then every action of the tree",
        Moves::FoldCall => "fold and call only",
    };
    println!("Local best response against {strategy_path}, {menu}");
    println!("{hands} hands on {threads} threads, seed {seed}");
    let start = Instant::now();
    let (chips, error) = exploit(&tree, &buckets, &strategy, moves, hands, threads, seed);
    let seconds = start.elapsed().as_secs_f64();
    let per_100 = 100.0 / BIG_BLIND;
    println!("  chips per hand        {chips:.3} (standard error {error:.3})");
    println!(
        "  big blinds per 100    {:+.1}, from {:+.1} to {:+.1} (19 times out of 20)",
        chips * per_100,
        (chips - 1.96 * error) * per_100,
        (chips + 1.96 * error) * per_100,
    );
    println!("  hands a second        {:.0} ({seconds:.1} seconds)", hands as f64 / seconds);

    if strategy_path == "caller" {
        print_references(&buckets, threads);
    }
}

/// Chips won from a hand worth `equity` against a random hand by going all-in when it is
/// ahead, or else checking to the showdown for the 2 chips each that the blinds put in.
fn all_in_when_ahead(equity: f32) -> f64 {
    let edge = 2.0 * equity as f64 - 1.0;
    if edge > 0.0 { STACK * edge } else { BIG_BLIND * edge }
}

/// The average and standard error of `value` over random deals, two hands per deal.
fn over_deals(
    deals: u64,
    threads: usize,
    value: impl Fn([Card; 2], &[Card]) -> f64 + Sync,
) -> (f64, f64) {
    let (value, per_thread) = (&value, deals.div_ceil(threads as u64));
    let sums: Vec<(f64, f64)> = thread::scope(|scope| {
        let workers: Vec<_> = (0..threads as u64)
            .map(|thread| {
                scope.spawn(move || {
                    let mut rng = Rng::new(99, thread);
                    let mut deck: [Card; 52] = std::array::from_fn(|card| card as Card);
                    let (mut sum, mut squares) = (0.0, 0.0);
                    for _ in 0..per_thread {
                        rng.shuffle(&mut deck, 9);
                        for hole in [[deck[0], deck[1]], [deck[2], deck[3]]] {
                            let won = value(hole, &deck[4..9]);
                            sum += won;
                            squares += won * won;
                        }
                    }
                    (sum, squares)
                })
            })
            .collect();
        workers.into_iter().map(|worker| worker.join().unwrap()).collect()
    });
    let count = 2.0 * (per_thread * threads as u64) as f64;
    let mean = sums.iter().map(|s| s.0).sum::<f64>() / count;
    let variance = sums.iter().map(|s| s.1).sum::<f64>() / count - mean * mean;
    (mean, (variance / count).sqrt())
}

fn report(name: &str, chips: f64, error: Option<f64>) {
    let error = error.map(|error| format!(", standard error {error:.3}")).unwrap_or_default();
    println!("  {name:52} {chips:6.3} ({:+.1}){error}", chips * 100.0 / BIG_BLIND);
}

/// Against an opponent who never folds and never bets, each chip that both put in wins
/// 2 * equity - 1, where equity is the chance to beat a random hand. These numbers come
/// from that rule and the hand's equity in each round, not from the attacker's code.
fn print_references(buckets: &Buckets, threads: usize) {
    println!("Against this strategy, in chips per hand (big blinds per 100):");

    let preflop = buckets.equity[0].iter().zip(&buckets.share[0]);
    let simple = preflop.map(|(&equity, &share)| share as f64 * all_in_when_ahead(equity)).sum();
    report("all-in before the flop when ahead, else check down", simple, None);

    // Valuing each action as if both players then check to the end makes the attacker go
    // all-in in the first round where it is ahead of a random hand.
    let (lead, error) = over_deals(6_000, threads, |hole, board| {
        let mut equity = buckets.equity[0][preflop_bucket(hole[0], hole[1])];
        for seen in [3, 4] {
            if equity > 0.5 {
                break;
            }
            equity = future(hole, &board[..seen]).unwrap().1;
        }
        if equity <= 0.5 {
            equity = river_odds(card_set(board), [hole, hole])[0];
        }
        all_in_when_ahead(equity)
    });
    report("all-in in the first round when ahead (the attacker)", lead, Some(error));

    // The best play waits for the river, where it knows the most.
    let (best, error) = over_deals(200_000, threads, |hole, board| {
        all_in_when_ahead(river_odds(card_set(board), [hole, hole])[0])
    });
    report("the best play: all-in on the river when ahead", best, Some(error));
}
