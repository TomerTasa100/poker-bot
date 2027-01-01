//! Matches inside the abstract game: a trained strategy against simple opponents, or
//! against another trained strategy.

use std::thread;

use crate::buckets::Buckets;
use crate::game::Action;
use crate::mccfr::{Blueprint, Deal};
use crate::random::Rng;
use crate::tree::{Node, Tree, TERMINAL};

pub enum Player {
    /// Follows a trained strategy.
    Trained(Blueprint),
    /// Picks any of its actions with the same chance.
    Random,
    /// Never folds and never raises.
    Caller,
    /// Goes all-in whenever it can.
    Shover,
    /// Bets its strong hands, calls when the price is right, and never bluffs.
    Honest,
}

impl Player {
    fn choose(&self, tree: &Tree, node: &Node, bucket: usize, equity: f32, rng: &mut Rng) -> usize {
        let moves = tree.moves(node);
        let call = moves.iter().position(|&action| action == Action::Call).unwrap();
        // Raises come after the call, from the smallest to all-in.
        let raises = moves.len() - call - 1;
        match self {
            Player::Trained(blueprint) => blueprint.choose(node, bucket, rng),
            Player::Random => rng.below(moves.len() as u32) as usize,
            Player::Caller => call,
            Player::Shover => moves.len() - 1,
            Player::Honest => {
                // The middle size on the menu, and all-in only when it is the only raise.
                let bet = call + 1 + raises.saturating_sub(2) / 2;
                let price = node.to_call as f32 / (node.pot + node.to_call) as f32;
                let strong = if node.to_call == 0 { 0.65 } else { 0.72 };
                if raises > 0 && equity >= strong {
                    bet
                } else if node.to_call == 0 || equity >= price + 0.08 {
                    call
                } else {
                    0
                }
            }
        }
    }
}

/// Chips seat 0 wins in one hand.
fn play(tree: &Tree, buckets: &Buckets, seats: [&Player; 2], deal: &Deal, rng: &mut Rng) -> f32 {
    let mut id = 0;
    while id & TERMINAL == 0 {
        let node = &tree.nodes[id as usize];
        let seat = node.player as usize;
        let street = node.street as usize;
        let bucket = deal.bucket[seat][street] as usize;
        let choice = seats[seat].choose(tree, node, bucket, buckets.equity[street][bucket], rng);
        id = tree.children(node)[choice];
    }
    tree.payoff(id, deal.winner)
}

/// Chips per hand that `first` wins from `second`, and the standard error of that number.
///
/// Every deal is played twice with the seats swapped, so that neither side can win just
/// by being dealt the better cards.
pub fn duel(
    tree: &Tree,
    buckets: &Buckets,
    first: &Player,
    second: &Player,
    hands: u64,
    threads: usize,
    seed: u64,
) -> (f64, f64) {
    let threads = threads.max(1) as u64;
    let pairs = (hands / 2).div_ceil(threads);
    let sums: Vec<(f64, f64)> = thread::scope(|scope| {
        let workers: Vec<_> = (0..threads)
            .map(|thread| {
                scope.spawn(move || {
                    let mut rng = Rng::new(seed, thread);
                    let (mut sum, mut squares) = (0.0, 0.0);
                    for _ in 0..pairs {
                        let deal = buckets.deal(&mut rng);
                        let here = play(tree, buckets, [first, second], &deal, &mut rng);
                        let there = play(tree, buckets, [second, first], &deal, &mut rng);
                        let won = ((here - there) / 2.0) as f64;
                        sum += won;
                        squares += won * won;
                    }
                    (sum, squares)
                })
            })
            .collect();
        workers.into_iter().map(|worker| worker.join().unwrap()).collect()
    });
    let count = (pairs * threads) as f64;
    let mean = sums.iter().map(|s| s.0).sum::<f64>() / count;
    let variance = sums.iter().map(|s| s.1).sum::<f64>() / count - mean * mean;
    (mean, (variance / count).sqrt())
}
