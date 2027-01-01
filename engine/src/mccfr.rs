//! The trainer: counterfactual regret minimization, with sampling (external-sampling
//! MCCFR), on any game given as a betting tree and a way to deal.
//!
//! With more than two players one thing differs, and `record` explains it. There is also no
//! promise then that self-play ends at a Nash equilibrium, so what comes out has to be
//! measured.
//!
//! It is the method of `cfr.py`, changed in three ways so that it fits a big game:
//!
//! - Sampling. An iteration deals one random hand instead of walking every deal. The
//!   learning player tries all its actions, and the opponent's action is drawn from the
//!   opponent's current strategy.
//! - Linear weighting. Training runs in blocks, and block number t counts t times, so the
//!   random play of the first minutes fades away.
//! - Many threads share one table without locks. Now and then two threads overwrite each
//!   other's update, which only adds a little noise.

use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::thread;
use std::time::{Duration, Instant};

use crate::game::{Action, MAX_PLAYERS};
use crate::random::Rng;
use crate::tree::{Node, Tree, TERMINAL};

pub const MAX_ACTIONS: usize = 8;
/// Regrets stop falling here, so that an action that was bad for long can come back.
const LOWEST_REGRET: f64 = -1e7;
/// Deals between two looks at the clock. With more than two players, `record` runs on one
/// deal of each batch: it walks most of the tree, so on every deal it would take most of the
/// time.
const BATCH: u64 = 16;
const STRATEGY_FILE: &[u8; 8] = b"HOLDEMS1";

/// What the trainer needs to know about the cards of one deal.
pub trait Cards {
    /// The bucket of a seat's hand in a betting round.
    fn bucket(&self, seat: usize, street: usize) -> usize;
    /// What `seat` wins at the end of a hand.
    fn payoff(&self, tree: &Tree, terminal: u32, seat: usize) -> f32;
}

/// The cards of two players with equal stacks, where one wins what the other loses.
pub struct Deal {
    /// The bucket of each seat's hand in each betting round.
    pub bucket: [[u16; 4]; 2],
    /// 1 if seat 0 wins a showdown, -1 if seat 1 does, 0 for a tie.
    pub winner: f32,
}

impl Cards for Deal {
    fn bucket(&self, seat: usize, street: usize) -> usize {
        self.bucket[seat][street] as usize
    }

    fn payoff(&self, tree: &Tree, terminal: u32, seat: usize) -> f32 {
        let chips = tree.payoff(terminal, self.winner);
        if seat == 0 { chips } else { -chips }
    }
}

/// The cards of a table of any size, for a tree made by `Tree::for_table`.
pub struct TableDeal {
    pub bucket: [[u16; 4]; MAX_PLAYERS],
    /// How strong each seat's hand is at a showdown. Equal hands split.
    pub strength: [u32; MAX_PLAYERS],
}

impl Cards for TableDeal {
    fn bucket(&self, seat: usize, street: usize) -> usize {
        self.bucket[seat][street] as usize
    }

    fn payoff(&self, tree: &Tree, terminal: u32, seat: usize) -> f32 {
        tree.table_payoffs(terminal, &self.strength)[seat] as f32
    }
}

pub enum Budget {
    Deals(u64),
    Seconds(f64),
}

/// A decimal number that several threads may read and write. It is a 64-bit number
/// because the busiest ones are added to tens of millions of times, and a 32-bit number
/// that large can no longer take in a small addition.
#[derive(Default)]
struct Shared(AtomicU64);

impl Shared {
    fn get(&self) -> f64 {
        f64::from_bits(self.0.load(Relaxed))
    }

    fn set(&self, value: f64) {
        self.0.store(value.to_bits(), Relaxed);
    }
}

pub struct Trainer {
    /// For each info set and action: how much better the action would have done than
    /// what was played.
    regret: Vec<Shared>,
    /// How often each action was played, over all the training.
    played: Vec<Shared>,
    pub blocks: u64,
    pub deals: u64,
}

impl Trainer {
    pub fn new(tree: &Tree) -> Trainer {
        let table = || (0..tree.slots).map(|_| Shared::default()).collect();
        Trainer { regret: table(), played: table(), blocks: 0, deals: 0 }
    }

    /// One block of training. Returns the number of deals played.
    pub fn train<C, D>(&mut self, tree: &Tree, deal: &D, threads: usize, budget: Budget, seed: u64) -> u64
    where
        C: Cards,
        D: Fn(&mut Rng) -> C + Sync,
    {
        let threads = threads.max(1) as u64;
        let start = Instant::now();
        let total = AtomicU64::new(0);
        let (this, block, total_ref) = (&*self, self.blocks, &total);
        thread::scope(|scope| {
            for thread in 0..threads {
                let budget = &budget;
                scope.spawn(move || {
                    let mut rng = Rng::new(seed, block * 1000 + thread);
                    let mut done = 0;
                    loop {
                        let finished = match *budget {
                            Budget::Deals(deals) => done >= deals.div_ceil(threads),
                            Budget::Seconds(s) => start.elapsed() >= Duration::from_secs_f64(s),
                        };
                        if finished {
                            break;
                        }
                        for i in 0..BATCH {
                            let deal = deal(&mut rng);
                            for learner in 0..tree.players {
                                this.walk(tree, 0, learner, &deal, &mut rng);
                            }
                            if tree.players > 2 && i == 0 {
                                for player in 0..tree.players {
                                    this.record(tree, 0, player, &deal, &mut rng);
                                }
                            }
                        }
                        done += BATCH;
                    }
                    total_ref.fetch_add(done, Relaxed);
                });
            }
        });

        // Shrinking everything by t / (t + 1) after block t is what makes block t count
        // t times in the end.
        self.blocks += 1;
        let keep = self.blocks as f64 / (self.blocks + 1) as f64;
        for number in self.regret.iter().chain(&self.played) {
            number.set(number.get() * keep);
        }
        self.deals += total.into_inner();
        self.deals
    }

    /// Returns the chips `learner` wins from this point, with the current strategies.
    fn walk<C: Cards>(&self, tree: &Tree, id: u32, learner: usize, deal: &C, rng: &mut Rng) -> f32 {
        if id & TERMINAL != 0 {
            return deal.payoff(tree, id, learner);
        }
        let node = &tree.nodes[id as usize];
        let count = node.actions as usize;
        let row = row(node, deal);
        let children = tree.children(node);
        let regrets = &self.regret[row..row + count];
        let mut strategy = [0.0; MAX_ACTIONS];
        match_regrets(regrets, &mut strategy[..count]);

        if node.player as usize != learner {
            // The opponent plays one action, drawn from its strategy.
            if tree.players == 2 {
                self.add_played(row, &strategy[..count]);
            }
            let choice = draw(&strategy[..count], rng);
            return self.walk(tree, children[choice], learner, deal, rng);
        }

        // The learner tries everything, and remembers how each action compared.
        let mut values = [0.0; MAX_ACTIONS];
        let mut average = 0.0;
        for action in 0..count {
            values[action] = self.walk(tree, children[action], learner, deal, rng);
            average += strategy[action] * values[action];
        }
        for (regret, value) in regrets.iter().zip(values) {
            regret.set((regret.get() + (value - average) as f64).max(LOWEST_REGRET));
        }
        average
    }

    /// Adds `player`'s current strategy to the average, for more than two players.
    ///
    /// The average must count a situation by how often the player's own choices lead to it.
    /// With two players `walk` gets that for free: it reaches an opponent's decision by the
    /// opponent's own draws and by every action of the learner. With more players it gets
    /// there by the draws of the other opponents too, and their habits would leak into the
    /// average. So here the player draws its own actions, and everyone else tries all of
    /// theirs, as in Brown and Sandholm, "Superhuman AI for multiplayer poker" (2019).
    fn record<C: Cards>(&self, tree: &Tree, id: u32, player: usize, deal: &C, rng: &mut Rng) {
        if id & TERMINAL != 0 {
            return;
        }
        let node = &tree.nodes[id as usize];
        let children = tree.children(node);
        if node.player as usize != player {
            for &child in children {
                self.record(tree, child, player, deal, rng);
            }
            return;
        }
        let count = node.actions as usize;
        let row = row(node, deal);
        let mut strategy = [0.0; MAX_ACTIONS];
        match_regrets(&self.regret[row..row + count], &mut strategy[..count]);
        self.add_played(row, &strategy[..count]);
        self.record(tree, children[draw(&strategy[..count], rng)], player, deal, rng);
    }

    fn add_played(&self, row: usize, strategy: &[f32]) {
        for (played, &probability) in self.played[row..row + strategy.len()].iter().zip(strategy) {
            played.set(played.get() + probability as f64);
        }
    }

    /// The trained strategy at one info set: how often each action was played.
    pub fn average_strategy(&self, node: &Node, bucket: usize) -> Vec<f32> {
        let count = node.actions as usize;
        let row = node.slot + bucket * count;
        let played: Vec<f64> = self.played[row..row + count].iter().map(Shared::get).collect();
        let total: f64 = played.iter().sum();
        if total <= 0.0 {
            return vec![1.0 / count as f32; count];
        }
        played.iter().map(|p| (p / total) as f32).collect()
    }

    /// The trained strategy of the whole game, in a compact form for playing. `cards`
    /// identifies the grouping of hands it was trained with.
    pub fn blueprint(&self, tree: &Tree, cards: u64) -> Blueprint {
        let mut odds = vec![0; tree.slots];
        for node in &tree.nodes {
            let count = node.actions as usize;
            let call = tree.moves(node).iter().position(|&m| m == Action::Call).unwrap();
            for bucket in 0..tree.buckets[node.street as usize] {
                let row = node.slot + bucket * count;
                let played: Vec<f64> = self.played[row..row + count].iter().map(Shared::get).collect();
                let total: f64 = played.iter().sum();
                if total <= 0.0 {
                    // Never reached in training. Checking or calling is the safe choice.
                    odds[row + call] = u8::MAX;
                    continue;
                }
                for (byte, played) in odds[row..row + count].iter_mut().zip(played) {
                    *byte = (played / total * 255.0).round() as u8;
                }
            }
        }
        Blueprint { cards, odds }
    }
}

/// Draw an action from a strategy.
pub fn draw(strategy: &[f32], rng: &mut Rng) -> usize {
    let mut left = rng.unit();
    let choice = strategy.iter().position(|&probability| {
        left -= probability;
        left < 0.0
    });
    choice.unwrap_or(strategy.len() - 1)
}

fn row<C: Cards>(node: &Node, deal: &C) -> usize {
    let bucket = deal.bucket(node.player as usize, node.street as usize);
    node.slot + bucket * node.actions as usize
}

/// Regret matching: play each action in proportion to its positive regret.
fn match_regrets(regrets: &[Shared], strategy: &mut [f32]) {
    let mut total = 0.0;
    for (probability, regret) in strategy.iter_mut().zip(regrets) {
        *probability = regret.get().max(0.0) as f32;
        total += *probability;
    }
    if total > 0.0 {
        strategy.iter_mut().for_each(|probability| *probability /= total);
    } else {
        strategy.fill(1.0 / strategy.len() as f32);
    }
}

/// A trained strategy, one byte per action: its chance out of the row's total.
pub struct Blueprint {
    cards: u64,
    odds: Vec<u8>,
}

impl Blueprint {
    /// A strategy given directly as bytes, for tests.
    #[cfg(test)]
    pub(crate) fn from_odds(odds: Vec<u8>) -> Blueprint {
        Blueprint { cards: 0, odds }
    }

    pub fn strategy(&self, node: &Node, bucket: usize) -> Vec<f32> {
        let count = node.actions as usize;
        let odds = &self.odds[node.slot + bucket * count..][..count];
        let total: u32 = odds.iter().map(|&byte| byte as u32).sum();
        odds.iter().map(|&byte| byte as f32 / total as f32).collect()
    }

    /// The chance of one action, as `strategy` gives it, without making a list.
    pub fn chance(&self, node: &Node, bucket: usize, action: usize) -> f32 {
        let odds = &self.odds[node.slot + bucket * node.actions as usize..][..node.actions as usize];
        let total: u32 = odds.iter().map(|&byte| byte as u32).sum();
        odds[action] as f32 / total as f32
    }

    /// Draw an action.
    pub fn choose(&self, node: &Node, bucket: usize, rng: &mut Rng) -> usize {
        let count = node.actions as usize;
        let odds = &self.odds[node.slot + bucket * count..][..count];
        let total: u32 = odds.iter().map(|&byte| byte as u32).sum();
        let mut left = rng.below(total) as i32;
        let choice = odds.iter().position(|&byte| {
            left -= byte as i32;
            left < 0
        });
        choice.unwrap_or(0)
    }

    pub fn save(&self, path: &str) -> std::io::Result<()> {
        let mut bytes = STRATEGY_FILE.to_vec();
        bytes.extend(self.cards.to_le_bytes());
        bytes.extend(&self.odds);
        std::fs::write(path, bytes)
    }

    /// Reads a strategy, and refuses one made for another betting tree or other buckets.
    pub fn load(path: &str, tree: &Tree, cards: u64) -> std::io::Result<Blueprint> {
        let bytes = std::fs::read(path)?;
        let problem = |text: &str| Err(std::io::Error::new(std::io::ErrorKind::InvalidData, text.to_string()));
        if bytes.len() < 16 || bytes[..8] != *STRATEGY_FILE {
            return problem("not a strategy file");
        }
        if bytes.len() - 16 != tree.slots {
            return problem("the strategy was trained with other bet sizes");
        }
        if bytes[8..16] != cards.to_le_bytes() {
            return problem("the strategy was trained with other hand buckets");
        }
        Ok(Blueprint { cards, odds: bytes[16..].to_vec() })
    }
}
