//! Card abstraction: which hands the bot treats as one.
//!
//! Hold'em has far too many hands and boards to learn each one apart, so hands with
//! similar prospects share a bucket, and the bot learns one strategy per bucket.
//!
//! - Before the flop there are 169 buckets and nothing is lost: only the two ranks and
//!   whether the suits match can matter.
//! - On the flop and the turn a hand is described by its future: over every way the board
//!   can still finish, how often does it end up weak, medium or strong? Hands with a
//!   similar spread are grouped into 200 buckets by k-means. A flush draw and a middle
//!   pair may win equally often, but not on the same cards, so they land apart.
//! - On the river nothing more can come. The 200 buckets are equal slices of the chance
//!   to beat a random hand.
//!
//! Flop and turn buckets take minutes to compute, so they are built once and kept in a file.

use std::fs::File;
use std::io::{self, BufReader, BufWriter, Read, Write};
use std::sync::Mutex;
use std::thread;

use crate::cards::{card_bit, card_set, strength, Card, DECK_SIZE};
use crate::mccfr::Deal;
use crate::random::Rng;

/// Buckets in each betting round.
pub const BUCKETS: [usize; 4] = [169, 200, 200, 200];
/// Different two-card hands.
pub const HOLES: usize = 1326;
/// A hand's future is how often its final strength falls in each tenth of the scale.
pub const SLICES: usize = 10;
/// The same, as running totals. Close totals mean the two futures are close.
type Future = [f32; SLICES - 1];

const MAGIC: &[u8; 8] = b"HOLDEMB2";
const SAMPLE_BOARDS: usize = 1200;
const K_MEANS_ROUNDS: usize = 30;

pub struct Buckets {
    /// Identifies this grouping. A strategy trained with one grouping means nothing with
    /// another, so strategy files carry the number and are checked against it.
    pub fingerprint: u64,
    /// Bucket of every hand on every flop: [flop index * 1326 + hole index].
    flop: Vec<u8>,
    turn: Vec<u8>,
    /// The 199 strengths where one river bucket ends and the next begins.
    river_edges: Vec<f32>,
    /// Average chance to beat a random hand, for each bucket of each round.
    pub equity: [Vec<f32>; 4],
    /// The part of all hands that falls in each bucket.
    pub share: [Vec<f32>; 4],
}

/// Position of a two-card hand among all 1326.
pub fn hole_index(a: Card, b: Card) -> usize {
    let (low, high) = if a < b { (a as usize, b as usize) } else { (b as usize, a as usize) };
    high * (high - 1) / 2 + low
}

/// The bucket before the flop: 13 * 13 cells, pairs on the diagonal, suited hands on one
/// side of it and unsuited hands on the other.
pub fn preflop_bucket(a: Card, b: Card) -> usize {
    let (low, high) = if a / 4 < b / 4 { (a / 4, b / 4) } else { (b / 4, a / 4) };
    let (low, high) = (low as usize, high as usize);
    if a % 4 == b % 4 { high * 13 + low } else { low * 13 + high }
}

fn choose(n: usize, k: usize) -> usize {
    if n < k {
        return 0;
    }
    (0..k).fold(1, |ways, i| ways * (n - i) / (i + 1))
}

/// Position of a set of 3 or 4 board cards among all such sets.
fn board_index(board: &[Card]) -> usize {
    let mut sorted = [0; 4];
    let sorted = &mut sorted[..board.len()];
    sorted.copy_from_slice(board);
    sorted.sort_unstable();
    sorted.iter().enumerate().map(|(i, &card)| choose(card as usize, i + 1)).sum()
}

/// The opposite of `board_index`.
fn board_at(mut index: usize, size: usize) -> Vec<Card> {
    let mut board = vec![0; size];
    for i in (0..size).rev() {
        let card = (0..DECK_SIZE).rev().find(|&card| choose(card, i + 1) <= index).unwrap();
        index -= choose(card, i + 1);
        board[i] = card as Card;
    }
    board
}

/// On a finished board, calls `visit(hole index, chance to beat a random other hand)` for
/// each of the 1081 two-card hands. A tie counts as half a win.
///
/// Sorting the hands by strength gives every hand its number of weaker hands at once.
/// Only the hands that share a card with it must be taken off, since the opponent cannot
/// hold those.
fn all_river_odds(board: u64, mut visit: impl FnMut(usize, f32)) {
    let mut hands = [0u64; 1081];
    let mut count = 0;
    for high in 1..DECK_SIZE as Card {
        if board & card_bit(high) != 0 {
            continue;
        }
        for low in (0..high).filter(|&low| board & card_bit(low) == 0) {
            let value = strength(board | card_bit(high) | card_bit(low)) as u64;
            hands[count] = value << 16 | (high as u64) << 8 | low as u64;
            count += 1;
        }
    }
    let hands = &mut hands[..count];
    hands.sort_unstable();
    let cards = |hand: u64| ((hand >> 8 & 0xFF) as usize, (hand & 0xFF) as usize);

    let mut weaker = 0;
    let mut weaker_with = [0u32; DECK_SIZE];
    let mut tied_with = [0u32; DECK_SIZE];
    for group in hands.chunk_by(|a, b| a >> 16 == b >> 16) {
        for &hand in group {
            let (high, low) = cards(hand);
            tied_with[high] += 1;
            tied_with[low] += 1;
        }
        for &hand in group {
            let (high, low) = cards(hand);
            let wins = weaker - weaker_with[high] - weaker_with[low];
            let ties = group.len() as u32 + 1 - tied_with[high] - tied_with[low];
            visit(high * (high - 1) / 2 + low, river_share(wins, ties));
        }
        for &hand in group {
            let (high, low) = cards(hand);
            weaker_with[high] += 1;
            weaker_with[low] += 1;
            tied_with[high] = 0;
            tied_with[low] = 0;
        }
        weaker += group.len() as u32;
    }
}

/// The opponent can hold 990 different hands once the board and our hand are known.
fn river_share(wins: u32, ties: u32) -> f32 {
    (2 * wins + ties) as f32 / 1980.0
}

/// The same chance as `all_river_odds`, for just the two hands of a deal.
pub fn river_odds(board: u64, holes: [[Card; 2]; 2]) -> [f32; 2] {
    let taken = holes.map(|hole| card_set(&hole));
    let mine = taken.map(|hole| strength(board | hole));
    let mut wins = [0; 2];
    let mut ties = [0; 2];
    for high in 1..DECK_SIZE as Card {
        if board & card_bit(high) != 0 {
            continue;
        }
        for low in (0..high).filter(|&low| board & card_bit(low) == 0) {
            let other = card_bit(high) | card_bit(low);
            let theirs = strength(board | other);
            for seat in 0..2 {
                if other & taken[seat] == 0 {
                    wins[seat] += (mine[seat] > theirs) as u32;
                    ties[seat] += (mine[seat] == theirs) as u32;
                }
            }
        }
    }
    [river_share(wins[0], ties[0]), river_share(wins[1], ties[1])]
}

/// How the final strength of every hand is spread over all the ways a flop or a turn can
/// finish.
struct Futures {
    counts: Vec<[u16; SLICES]>,
    total: Vec<f32>,
}

impl Futures {
    fn new() -> Futures {
        Futures { counts: vec![[0; SLICES]; HOLES], total: vec![0.0; HOLES] }
    }

    fn fill(&mut self, board: &[Card]) {
        self.counts.fill([0; SLICES]);
        self.total.fill(0.0);
        let set = card_set(board);
        let rest: Vec<Card> = (0..DECK_SIZE as Card).filter(|&c| set & card_bit(c) == 0).collect();
        let mut add = |finished: u64| {
            all_river_odds(finished, |hole, odds| {
                self.counts[hole][((odds * SLICES as f32) as usize).min(SLICES - 1)] += 1;
                self.total[hole] += odds;
            })
        };
        for (i, &first) in rest.iter().enumerate() {
            if board.len() == 4 {
                add(set | card_bit(first));
                continue;
            }
            for &second in &rest[i + 1..] {
                add(set | card_bit(first) | card_bit(second));
            }
        }
    }

    /// (share of the endings in each slice, average strength) of one hand.
    fn of(&self, hole: usize) -> Option<([f32; SLICES], f32)> {
        let endings: u16 = self.counts[hole].iter().sum();
        let shares = self.counts[hole].map(|count| count as f32 / endings as f32);
        (endings > 0).then(|| (shares, self.total[hole] / endings as f32))
    }

    /// (hole index, future, average strength) of every hand that fits the board.
    fn hands(&self) -> impl Iterator<Item = (usize, Future, f32)> + '_ {
        (0..HOLES).filter_map(|hole| {
            let (shares, average) = self.of(hole)?;
            let mut future = [0.0; SLICES - 1];
            let mut running = 0.0;
            for (total, share) in future.iter_mut().zip(shares) {
                running += share;
                *total = running;
            }
            Some((hole, future, average))
        })
    }
}

/// Share the items between threads. Each thread keeps its own `local` state and returns it.
fn in_parallel<T: Send, L: Send>(
    items: Vec<T>,
    threads: usize,
    local: impl Fn() -> L + Sync,
    work: impl Fn(T, &mut L) + Sync,
) -> Vec<L> {
    let queue = Mutex::new(items.into_iter());
    thread::scope(|scope| {
        let workers: Vec<_> = (0..threads.max(1))
            .map(|_| {
                scope.spawn(|| {
                    let mut state = local();
                    loop {
                        let next = queue.lock().unwrap().next();
                        match next {
                            Some(item) => work(item, &mut state),
                            None => return state,
                        }
                    }
                })
            })
            .collect();
        workers.into_iter().map(|worker| worker.join().unwrap()).collect()
    })
}

fn distance(a: &Future, b: &Future) -> f32 {
    a.iter().zip(b).map(|(x, y)| (x - y) * (x - y)).sum()
}

fn nearest(centers: &[Future], point: &Future) -> usize {
    let mut best = (0, f32::MAX);
    for (i, center) in centers.iter().enumerate() {
        let d = distance(center, point);
        if d < best.1 {
            best = (i, d);
        }
    }
    best.0
}

/// Find `k` typical futures: every point ends up close to one of them.
fn k_means(points: &[Future], k: usize, threads: usize, rng: &mut Rng) -> Vec<Future> {
    // Start from points that are far from one another (k-means++), chosen among a part
    // of the points to save time.
    let pick = |rng: &mut Rng| points[rng.below(points.len() as u32) as usize];
    let seeds: Vec<Future> = (0..50_000.min(points.len())).map(|_| pick(rng)).collect();
    let mut centers = vec![pick(rng)];
    let mut gap = vec![f32::MAX; seeds.len()];
    while centers.len() < k {
        let last = centers[centers.len() - 1];
        let mut total = 0.0;
        for (gap, seed) in gap.iter_mut().zip(&seeds) {
            *gap = gap.min(distance(seed, &last));
            total += *gap as f64;
        }
        let mut target = rng.unit() as f64 * total;
        let chosen = gap.iter().position(|&gap| {
            target -= gap as f64;
            target <= 0.0
        });
        centers.push(seeds[chosen.unwrap_or(0)]);
    }

    // Then repeat: give each point to its nearest center, move each center to the middle
    // of its points.
    for _ in 0..K_MEANS_ROUNDS {
        let found = in_parallel(
            points.chunks(8192).enumerate().collect(),
            threads,
            Vec::new,
            |(i, part), found: &mut Vec<(usize, Vec<([f64; SLICES - 1], u64)>)>| {
                let mut sums = vec![([0.0; SLICES - 1], 0); k];
                for point in part {
                    let (sum, count) = &mut sums[nearest(&centers, point)];
                    sum.iter_mut().zip(point).for_each(|(s, &x)| *s += x as f64);
                    *count += 1;
                }
                found.push((i, sums));
            },
        );
        let parts: Vec<_> = in_order(found.into_iter().flatten()).collect();
        for (i, center) in centers.iter_mut().enumerate() {
            let count: u64 = parts.iter().map(|part| part[i].1).sum();
            if count > 0 {
                *center = std::array::from_fn(|j| {
                    (parts.iter().map(|part| part[i].0[j]).sum::<f64>() / count as f64) as f32
                });
            }
        }
    }
    centers
}

/// Threads finish in any order. Putting their results back in the order of the work
/// makes the buckets come out the same on every run.
fn in_order<T>(numbered: impl Iterator<Item = (usize, T)>) -> impl Iterator<Item = T> {
    let mut numbered: Vec<(usize, T)> = numbered.collect();
    numbered.sort_by_key(|item| item.0);
    numbered.into_iter().map(|item| item.1)
}

struct Street {
    table: Vec<u8>,
    equity: Vec<f32>,
    share: Vec<f32>,
    /// Summed strength of each two-card hand over all boards, for the preflop averages.
    hole_strength: Vec<f64>,
}

/// Bucket every hand on every flop (`board_size` 3) or turn (4).
fn build_street(board_size: usize, threads: usize, rng: &mut Rng) -> Street {
    let boards = choose(DECK_SIZE, board_size);
    let k = BUCKETS[1];

    // 1. Learn the typical futures from a sample of boards.
    let sample: Vec<usize> =
        (0..SAMPLE_BOARDS).map(|_| rng.below(boards as u32) as usize).collect();
    let found = in_parallel(
        sample.into_iter().enumerate().collect(),
        threads,
        || (Futures::new(), Vec::new()),
        |(i, board), (futures, found): &mut (Futures, Vec<(usize, Vec<Future>)>)| {
            futures.fill(&board_at(board, board_size));
            found.push((i, futures.hands().map(|(_, future, _)| future).collect()));
        },
    );
    let points: Vec<Future> = in_order(found.into_iter().flat_map(|(_, found)| found)).flatten().collect();
    let centers = k_means(&points, k, threads, rng);

    // 2. Give every hand on every board the nearest of them.
    let mut table = vec![u8::MAX; boards * HOLES];
    let rows: Vec<(usize, &mut [u8])> = table.chunks_mut(HOLES).enumerate().collect();
    let locals = in_parallel(
        rows,
        threads,
        || (Futures::new(), vec![(0.0, 0u64); k], vec![0.0; HOLES]),
        |(board, row), (futures, stats, holes): &mut (Futures, Vec<(f64, u64)>, Vec<f64>)| {
            futures.fill(&board_at(board, board_size));
            for (hole, future, average) in futures.hands() {
                let bucket = nearest(&centers, &future);
                row[hole] = bucket as u8;
                stats[bucket].0 += average as f64;
                stats[bucket].1 += 1;
                holes[hole] += average as f64;
            }
        },
    );
    let mut stats = vec![(0.0, 0u64); k];
    let mut hole_strength = vec![0.0; HOLES];
    for (_, local_stats, local_holes) in locals {
        for (total, part) in stats.iter_mut().zip(local_stats) {
            *total = (total.0 + part.0, total.1 + part.1);
        }
        hole_strength.iter_mut().zip(local_holes).for_each(|(total, part)| *total += part);
    }

    // 3. Number the buckets from the weakest to the strongest.
    let average = |bucket: usize| stats[bucket].0 / stats[bucket].1.max(1) as f64;
    let mut order: Vec<usize> = (0..k).collect();
    order.sort_by(|&a, &b| average(a).total_cmp(&average(b)));
    let mut renamed = vec![u8::MAX; 256];
    for (new, &old) in order.iter().enumerate() {
        renamed[old] = new as u8;
    }
    table.iter_mut().for_each(|bucket| *bucket = renamed[*bucket as usize]);
    let hands: u64 = stats.iter().map(|s| s.1).sum();
    Street {
        table,
        equity: order.iter().map(|&old| average(old) as f32).collect(),
        share: order.iter().map(|&old| stats[old].1 as f32 / hands as f32).collect(),
        hole_strength,
    }
}

impl Buckets {
    /// Compute all the buckets. Takes a few minutes.
    pub fn build(threads: usize) -> Buckets {
        let mut rng = Rng::new(2026, 0);
        let flop = build_street(3, threads, &mut rng);
        let turn = build_street(4, threads, &mut rng);

        // Before the flop: the average over all flops of each of the 169 kinds of hand.
        let flops_per_hand = choose(DECK_SIZE - 2, 3) as f64;
        let mut preflop = vec![(0.0, 0u32); BUCKETS[0]];
        for high in 1..DECK_SIZE as Card {
            for low in 0..high {
                let kind = &mut preflop[preflop_bucket(low, high)];
                kind.0 += flop.hole_strength[hole_index(low, high)] / flops_per_hand;
                kind.1 += 1;
            }
        }

        // The river: equal slices of the strength scale, measured on random boards.
        let mut deck: [Card; DECK_SIZE] = std::array::from_fn(|card| card as Card);
        let mut odds = Vec::new();
        for _ in 0..4000 {
            rng.shuffle(&mut deck, 5);
            all_river_odds(card_set(&deck[..5]), |_, share| odds.push(share));
        }
        odds.sort_by(f32::total_cmp);
        let k = BUCKETS[3];
        let river_edges: Vec<f32> = (1..k).map(|i| odds[i * odds.len() / k]).collect();
        let mut river = vec![(0.0, 0u32); k];
        for &share in &odds {
            let bucket = &mut river[river_edges.partition_point(|&edge| edge <= share)];
            *bucket = (bucket.0 + share as f64, bucket.1 + 1);
        }

        // Strengths on the river come in steps, so a few slices can stay empty. An empty
        // bucket gets the strength of the one below it.
        let mut river_equity: Vec<f32> = Vec::new();
        for (sum, count) in &river {
            let below = river_equity.last().copied().unwrap_or(0.0);
            river_equity.push(if *count > 0 { (sum / *count as f64) as f32 } else { below });
        }

        let averages = |sums: &[(f64, u32)]| sums.iter().map(|s| (s.0 / s.1 as f64) as f32).collect();
        let shares = |sums: &[(f64, u32)], all: usize| sums.iter().map(|s| s.1 as f32 / all as f32).collect();
        let mut buckets = Buckets {
            fingerprint: 0,
            flop: flop.table,
            turn: turn.table,
            river_edges,
            equity: [averages(&preflop), flop.equity, turn.equity, river_equity],
            share: [shares(&preflop, HOLES), flop.share, turn.share, shares(&river, odds.len())],
        };
        buckets.fingerprint = buckets.compute_fingerprint();
        buckets
    }

    /// A number that changes if any hand moves to another bucket (FNV-1a).
    fn compute_fingerprint(&self) -> u64 {
        let edges = self.river_edges.iter().flat_map(|edge| edge.to_le_bytes());
        let bytes = self.flop.iter().chain(&self.turn).copied().chain(edges);
        bytes.fold(0xCBF29CE484222325, |hash, byte| (hash ^ byte as u64).wrapping_mul(0x100000001B3))
    }

    pub fn save(&self, path: &str) -> io::Result<()> {
        let mut file = BufWriter::new(File::create(path)?);
        file.write_all(MAGIC)?;
        file.write_all(&self.fingerprint.to_le_bytes())?;
        file.write_all(&self.flop)?;
        file.write_all(&self.turn)?;
        for number in self.numbers() {
            file.write_all(&number.to_le_bytes())?;
        }
        file.flush()
    }

    pub fn load(path: &str) -> io::Result<Buckets> {
        let mut file = BufReader::new(File::open(path)?);
        let mut magic = [0; 8];
        file.read_exact(&mut magic)?;
        if &magic != MAGIC {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "not a bucket file"));
        }
        let mut fingerprint = [0; 8];
        file.read_exact(&mut fingerprint)?;
        let mut buckets = Buckets {
            fingerprint: u64::from_le_bytes(fingerprint),
            flop: vec![0; choose(DECK_SIZE, 3) * HOLES],
            turn: vec![0; choose(DECK_SIZE, 4) * HOLES],
            river_edges: vec![0.0; BUCKETS[3] - 1],
            equity: BUCKETS.map(|count| vec![0.0; count]),
            share: BUCKETS.map(|count| vec![0.0; count]),
        };
        file.read_exact(&mut buckets.flop)?;
        file.read_exact(&mut buckets.turn)?;
        let mut bytes = [0; 4];
        for number in buckets.numbers_mut() {
            file.read_exact(&mut bytes)?;
            *number = f32::from_le_bytes(bytes);
        }
        Ok(buckets)
    }

    fn numbers(&self) -> impl Iterator<Item = &f32> {
        self.river_edges.iter().chain(self.equity.iter().flatten()).chain(self.share.iter().flatten())
    }

    fn numbers_mut(&mut self) -> impl Iterator<Item = &mut f32> {
        let rest = self.equity.iter_mut().flatten().chain(self.share.iter_mut().flatten());
        self.river_edges.iter_mut().chain(rest)
    }

    fn river_bucket(&self, odds: f32) -> u16 {
        self.river_edges.partition_point(|&edge| edge <= odds) as u16
    }

    /// The bucket of a hand, in the round that the number of board cards says.
    pub fn bucket(&self, hole: [Card; 2], board: &[Card]) -> usize {
        let index = hole_index(hole[0], hole[1]);
        match board.len() {
            0 => preflop_bucket(hole[0], hole[1]),
            3 => self.flop[board_index(board) * HOLES + index] as usize,
            4 => self.turn[board_index(board) * HOLES + index] as usize,
            _ => self.river_bucket(river_odds(card_set(board), [hole, hole])[0]) as usize,
        }
    }

    /// The bucket of every two-card hand on one board of 0, 3, 4 or 5 cards, by hole index,
    /// as `bucket` gives it. The number of a hand that shares a card with the board means
    /// nothing.
    pub fn all_buckets(&self, board: &[Card], buckets: &mut [u16; HOLES]) {
        match board.len() {
            0 => {
                for high in 1..DECK_SIZE as Card {
                    for low in 0..high {
                        buckets[hole_index(low, high)] = preflop_bucket(low, high) as u16;
                    }
                }
            }
            3 | 4 => {
                let table = if board.len() == 3 { &self.flop } else { &self.turn };
                let row = &table[board_index(board) * HOLES..][..HOLES];
                buckets.iter_mut().zip(row).for_each(|(bucket, &b)| *bucket = b as u16);
            }
            _ => {
                buckets.fill(0);
                all_river_odds(card_set(board), |hole, odds| buckets[hole] = self.river_bucket(odds));
            }
        }
    }

    /// Everything the trainer needs to know about two hands and a board.
    pub fn describe(&self, holes: [[Card; 2]; 2], board: &[Card]) -> Deal {
        let finished = card_set(board);
        let odds = river_odds(finished, holes);
        let flop = board_index(&board[..3]) * HOLES;
        let turn = board_index(&board[..4]) * HOLES;
        let mut bucket = [[0; 4]; 2];
        for seat in 0..2 {
            let [a, b] = holes[seat];
            let index = hole_index(a, b);
            bucket[seat] = [
                preflop_bucket(a, b) as u16,
                self.flop[flop + index] as u16,
                self.turn[turn + index] as u16,
                self.river_bucket(odds[seat]),
            ];
        }
        let [first, second] = holes.map(|hole| strength(finished | card_set(&hole)));
        let winner = (first > second) as i8 - (second > first) as i8;
        Deal { bucket, winner: winner as f32 }
    }

    /// A random deal.
    pub fn deal(&self, rng: &mut Rng) -> Deal {
        let mut deck: [Card; DECK_SIZE] = std::array::from_fn(|card| card as Card);
        rng.shuffle(&mut deck, 9);
        self.describe([[deck[0], deck[1]], [deck[2], deck[3]]], &deck[4..9])
    }
}

/// For one hand on a flop or a turn: the share of the endings in each tenth of the
/// strength scale, and the average strength.
pub fn future(hole: [Card; 2], board: &[Card]) -> Option<([f32; SLICES], f32)> {
    let mut futures = Futures::new();
    futures.fill(board);
    futures.of(hole_index(hole[0], hole[1]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_hand_and_board_has_its_own_index() {
        assert_eq!(hole_index(0, 1), 0);
        assert_eq!(hole_index(51, 50), HOLES - 1);
        for size in [3, 4] {
            for index in (0..choose(DECK_SIZE, size)).step_by(97) {
                assert_eq!(board_index(&board_at(index, size)), index);
            }
        }
        assert_eq!(board_index(&[51, 49, 50]), choose(DECK_SIZE, 3) - 1);
    }

    #[test]
    fn there_are_169_kinds_of_hand_before_the_flop() {
        let mut combos = [0; 169];
        for high in 1..52 {
            for low in 0..high {
                combos[preflop_bucket(high, low)] += 1;
            }
        }
        combos.sort();
        assert_eq!(combos[..78], [4; 78]); // suited
        assert_eq!(combos[78..91], [6; 13]); // pairs
        assert_eq!(combos[91..], [12; 78]); // unsuited
    }

    #[test]
    fn river_odds_match_counting_one_by_one() {
        let mut rng = Rng::new(7, 0);
        let mut deck: [Card; 52] = std::array::from_fn(|card| card as Card);
        for _ in 0..20 {
            rng.shuffle(&mut deck, 9);
            let board = card_set(&deck[4..9]);
            let holes = [[deck[0], deck[1]], [deck[2], deck[3]]];
            let mut fast = [0.0; HOLES];
            all_river_odds(board, |hole, odds| fast[hole] = odds);
            for (seat, hole) in holes.into_iter().enumerate() {
                let mine = strength(board | card_set(&hole));
                let mut score = 0;
                for high in 1..52 {
                    for low in 0..high {
                        let other = card_bit(high) | card_bit(low);
                        if other & (board | card_set(&hole)) == 0 {
                            let theirs = strength(board | other);
                            score += 2 * (mine > theirs) as u32 + (mine == theirs) as u32;
                        }
                    }
                }
                let slow = score as f32 / 1980.0;
                assert_eq!(fast[hole_index(hole[0], hole[1])], slow);
                assert_eq!(river_odds(board, holes)[seat], slow);
            }
        }
    }

    #[test]
    fn a_flush_draw_and_a_pair_have_different_futures() {
        let cards = |text: &str| -> Vec<Card> {
            text.split(' ').map(|c| crate::cards::parse_card(c).unwrap()).collect()
        };
        let board = cards("Ks 8s 3d");
        let (draw, _) = future([cards("As 5s")[0], cards("As 5s")[1]], &board).unwrap();
        let (pair, _) = future([cards("8h 7h")[0], cards("8h 7h")[1]], &board).unwrap();
        assert!((draw.iter().sum::<f32>() - 1.0).abs() < 1e-4);
        // The draw ends very strong far more often, and in the middle far less often.
        assert!(draw[9] > pair[9] + 0.2);
        assert!(draw[7] + draw[8] < pair[7] + pair[8]);
        assert_eq!(future([board[0], 0], &board), None);
    }
}
