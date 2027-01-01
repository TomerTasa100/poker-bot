//! A small random number generator (SplitMix64), so the engine needs no other crates.

use crate::cards::Card;

pub struct Rng(u64);

impl Rng {
    /// The same `seed` and `stream` always give the same numbers.
    pub fn new(seed: u64, stream: u64) -> Rng {
        let mut rng = Rng(seed ^ stream.wrapping_mul(0xD1B54A32D192ED03));
        rng.next();
        rng
    }

    pub fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E3779B97F4A7C15);
        let mut x = self.0;
        x = (x ^ x >> 30).wrapping_mul(0xBF58476D1CE4E5B9);
        x = (x ^ x >> 27).wrapping_mul(0x94D049BB133111EB);
        x ^ x >> 31
    }

    /// A whole number from 0 up to, not including, `limit`.
    pub fn below(&mut self, limit: u32) -> u32 {
        ((self.next() >> 32) * limit as u64 >> 32) as u32
    }

    /// A number from 0 up to, not including, 1.
    pub fn unit(&mut self) -> f32 {
        (self.next() >> 40) as f32 / (1u64 << 24) as f32
    }

    /// Bring `count` random cards to the front of the deck.
    pub fn shuffle(&mut self, deck: &mut [Card], count: usize) {
        for i in 0..count {
            deck.swap(i, i + self.below((deck.len() - i) as u32) as usize);
        }
    }
}
