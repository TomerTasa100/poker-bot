//! How fast one CPU core plays random hands and ranks random seven-card hands.
//!
//!     cargo run --release --example speed

use std::hint::black_box;
use std::time::Instant;

use holdem::cards::{card_set, strength, Card};
use holdem::game::{Action, Hand};

/// SplitMix64. Good enough for a benchmark.
struct Random(u64);

impl Random {
    fn below(&mut self, limit: u32) -> u32 {
        self.0 = self.0.wrapping_add(0x9E3779B97F4A7C15);
        let mut x = self.0;
        x = (x ^ x >> 30).wrapping_mul(0xBF58476D1CE4E5B9);
        x = (x ^ x >> 27).wrapping_mul(0x94D049BB133111EB);
        (((x ^ x >> 31) >> 32) * limit as u64 >> 32) as u32
    }

    /// Bring `count` random cards to the front of the deck.
    fn shuffle(&mut self, deck: &mut [Card; 52], count: usize) {
        for i in 0..count {
            deck.swap(i, i + self.below((52 - i) as u32) as usize);
        }
    }
}

fn main() {
    let mut random = Random(1);
    let mut deck: [Card; 52] = std::array::from_fn(|card| card as Card);

    for players in [2, 6, 9] {
        let hands = 2_000_000;
        let mut decisions = 0u64;
        let start = Instant::now();
        for _ in 0..hands {
            random.shuffle(&mut deck, players * 2 + 5);
            let mut hand = Hand::new(&[200; 9][..players], 1, 2, &deck).unwrap();
            while !hand.is_over() {
                let legal = hand.legal_actions();
                let action = match (random.below(4), legal.raise) {
                    (0, _) if legal.fold => Action::Fold,
                    (1, Some((min, max))) => Action::RaiseTo((min * 2).min(max)),
                    _ => Action::Call,
                };
                hand.act(action).unwrap();
                decisions += 1;
            }
            black_box(hand.payoffs().unwrap());
        }
        let seconds = start.elapsed().as_secs_f64();
        println!(
            "{players} players: {:>9.0} hands a second, {:.1} decisions a hand",
            hands as f64 / seconds,
            decisions as f64 / hands as f64,
        );
    }

    let sets: Vec<u64> = (0..1_000_000)
        .map(|_| {
            random.shuffle(&mut deck, 7);
            card_set(&deck[..7])
        })
        .collect();
    let start = Instant::now();
    let rounds = 50;
    for _ in 0..rounds {
        for &set in &sets {
            black_box(strength(black_box(set)));
        }
    }
    let millions = (rounds * sets.len()) as f64 / 1e6;
    println!("ranking: {:.0} million hands a second", millions / start.elapsed().as_secs_f64());
}
