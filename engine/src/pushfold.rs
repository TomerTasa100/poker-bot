//! Push/fold: the short-stack game of a tournament, for 2 to 9 players with any stacks.
//!
//! Each player in turn folds or goes all-in, once. That is close to how short stacks should
//! play, and it makes the game tiny: 254 decision points with eight players, each with 169
//! kinds of starting hand.
//!
//! With `open`, the first player to put chips in may also make a small raise. The others
//! then fold or go all-in over it, and the opener folds or calls. That is 748 decision
//! points with eight players.
//!
//! There is never a flop with chips left to bet. Nobody may just call the big blind or a
//! small raise, and a player who wants to call an all-in with chips behind puts those in
//! too. The big blind often should just call a small raise, so an open wins the blinds here
//! more often than at a real table.
//!
//! What a player wins is counted in chips, or in prize money by the Independent Chip Model.

use crate::buckets::preflop_bucket;
use crate::cards::{card_set, strength, Card, DECK_SIZE};
use crate::game::{settle, Action, Blinds, Hand, MAX_PLAYERS};
use crate::icm;
use crate::mccfr::{draw, Budget, Cards, Trainer};
use crate::random::Rng;
use crate::tree::{TableEnd, Tree, TERMINAL};

/// Kinds of starting hand.
pub const HANDS: usize = 169;
/// Up to this many players in a showdown, what each order of hands pays is worked out in
/// advance. Bigger showdowns are rare, and are worked out as they come.
const IN_ADVANCE: usize = 4;

type Worth = [f32; MAX_PLAYERS];

pub struct PushFold {
    pub tree: Tree,
    stacks: Vec<u32>,
    blinds: Blinds,
    /// The total bet of a small raise, if the first player in may make one.
    open: Option<u32>,
    /// What counts as winning: prize money from first place down, or chips if there is none.
    prizes: Option<Vec<f64>>,
    start: Vec<f64>,
    /// For each end of the tree, what every seat wins for each order of the hands shown.
    worth: Vec<Vec<Worth>>,
}

impl PushFold {
    /// Seats are those of `Hand`: the button is last, and the blinds are seats 0 and 1 (with
    /// two players, seat 0 is the big blind).
    pub fn new(
        stacks: &[u32],
        blinds: Blinds,
        open: Option<u32>,
        prizes: Option<Vec<f64>>,
    ) -> Result<PushFold, String> {
        if open.is_some_and(|open| open < 2 * blinds.big) {
            return Err("the smallest raise is to two big blinds".into());
        }
        let deck: Vec<Card> = (0..stacks.len() as Card * 2 + 5).collect();
        let hand = Hand::with_ante(stacks, blinds, &deck)?;
        if hand.is_over() {
            return Err("the blinds and the ante already put everyone all-in".into());
        }
        let mut tree = Tree::for_table(stacks.len(), [HANDS, 0, 0, 0]);
        grow(&mut tree, &hand, open, true);
        let start = match &prizes {
            Some(prizes) => icm::values(stacks, prizes)?,
            None => vec![],
        };
        let mut game = PushFold { tree, stacks: stacks.to_vec(), blinds, open, prizes, start, worth: vec![] };
        game.worth = game.tree.ends.iter().map(|end| game.orders(end)).collect();
        Ok(game)
    }

    /// Whether the two games differ at most in what they play for.
    pub fn same_table(&self, other: &PushFold) -> bool {
        (&self.stacks, self.blinds, self.open) == (&other.stacks, other.blinds, other.open)
    }

    /// What every seat wins at one end, for each order of the hands shown. Empty for a
    /// showdown too big to do in advance.
    fn orders(&self, end: &TableEnd) -> Vec<Worth> {
        let shown: Vec<usize> = (0..self.stacks.len()).filter(|seat| end.folded >> seat & 1 == 0).collect();
        let count = shown.len();
        if count > IN_ADVANCE {
            return vec![];
        }
        (0..count.pow(count as u32))
            .map(|mut order| {
                let mut strengths = [0; MAX_PLAYERS];
                for &seat in &shown {
                    strengths[seat] = (order % count) as u32;
                    order /= count;
                }
                self.settle(end, &strengths)
            })
            .collect()
    }

    fn settle(&self, end: &TableEnd, strengths: &[u32; MAX_PLAYERS]) -> Worth {
        let won = settle(self.stacks.len(), &end.paid, end.dead, end.folded, strengths);
        let Some(prizes) = &self.prizes else { return won.map(|chips| chips as f32) };
        let after: Vec<u32> = self.stacks.iter().zip(won).map(|(&stack, won)| (stack as i32 + won) as u32).collect();
        let values = icm::values_after_hand(&self.stacks, &after, prizes).expect("the stacks were checked");
        let mut worth = [0.0; MAX_PLAYERS];
        for (seat, value) in values.into_iter().enumerate() {
            worth[seat] = (value - self.start[seat]) as f32;
        }
        worth
    }

    pub fn deal(&self, rng: &mut Rng) -> PushFoldDeal<'_> {
        let players = self.stacks.len();
        let mut deck: [Card; DECK_SIZE] = std::array::from_fn(|card| card as Card);
        rng.shuffle(&mut deck, players * 2 + 5);
        let board = card_set(&deck[players * 2..players * 2 + 5]);
        let mut deal = PushFoldDeal { game: self, bucket: [0; MAX_PLAYERS], strength: [0; MAX_PLAYERS] };
        for seat in 0..players {
            let hole = &deck[seat * 2..seat * 2 + 2];
            deal.bucket[seat] = preflop_bucket(hole[0], hole[1]);
            deal.strength[seat] = strength(board | card_set(hole));
        }
        deal
    }

    pub fn train(&self, trainer: &mut Trainer, threads: usize, budget: Budget, seed: u64) -> u64 {
        trainer.train(&self.tree, &|rng: &mut Rng| self.deal(rng), threads, budget, seed)
    }

    /// The trained chance of every action, laid out as the tree's strategy table.
    pub fn strategy(&self, trainer: &Trainer) -> Vec<f32> {
        let nodes = self.tree.nodes.iter();
        nodes.flat_map(|node| (0..HANDS).flat_map(|hand| trainer.average_strategy(node, hand))).collect()
    }

    /// How much each player could gain by playing differently while the others keep to
    /// `play`, as `strategy` gives it. Estimated from `deals` random hands.
    ///
    /// The best play against the others is found on half of the hands. Finding it and
    /// counting its winnings on the same hands takes luck for skill and comes out too high,
    /// and counting on the other half comes out too low where the wrong play was picked. So
    /// both are returned, as (low, high), and the truth is between them, up to sampling noise.
    pub fn gains(&self, play: &[f32], deals: u64, threads: usize, seed: u64) -> Vec<(f64, f64)> {
        let sample = |half| Sample { deals: deals / 2, threads: threads.max(1) as u64, seed, half };
        let (judge, count) = (sample(0), sample(1));
        let low = self.try_out(play, &self.best_play(play, &judge), &count).1;
        let high = self.try_out(play, &self.best_play(play, &count), &count).1;
        low.into_iter().zip(high).collect()
    }

    /// Each player's best action in every spot when the others keep to `play`.
    ///
    /// What an action is worth depends on what the player does later in the hand. So the
    /// last decisions are settled first, and then the ones before them, on the same hands.
    fn best_play(&self, play: &[f32], sample: &Sample) -> Vec<u8> {
        let mut best = vec![AS_BEFORE; self.tree.slots];
        for _ in 0..if self.open.is_some() { 2 } else { 1 } {
            let (worth, _) = self.try_out(play, &best, sample);
            for node in &self.tree.nodes {
                let count = node.actions as usize;
                for row in (0..HANDS).map(|hand| node.slot + hand * count) {
                    let worth = &worth[row..row + count];
                    // A spot that never came up stays as it was.
                    if worth.iter().any(|&worth| worth != 0.0) {
                        best[row] = (0..count).max_by(|&a, &b| worth[a].total_cmp(&worth[b])).unwrap() as u8;
                    }
                }
            }
        }
        best
    }

    /// Play the sample. Returns (what every action won in every spot, when the player then
    /// goes on with `best`; what each player wins per hand by `best` beyond `play`).
    fn try_out(&self, play: &[f32], best: &[u8], sample: &Sample) -> (Vec<f64>, Vec<f64>) {
        let players = self.stacks.len();
        let per_thread = sample.deals.div_ceil(sample.threads);
        let parts: Vec<(Vec<f64>, Vec<f64>)> = std::thread::scope(|scope| {
            let workers: Vec<_> = (0..sample.threads)
                .map(|thread| {
                    scope.spawn(move || {
                        // The same hands and the same draws every time: `follow` draws for
                        // the others in the same order whatever `best` says.
                        let mut rng = Rng::new(sample.seed, sample.half * 1000 + thread);
                        let (mut worth, mut gains) = (vec![0.0; self.tree.slots], vec![0.0; players]);
                        for _ in 0..per_thread {
                            let deal = self.deal(&mut rng);
                            for (player, gain) in gains.iter_mut().enumerate() {
                                let (new, old) = self.follow(play, best, &deal, player, 0, &mut worth, &mut rng);
                                *gain += (new - old) as f64;
                            }
                        }
                        (worth, gains)
                    })
                })
                .collect();
            workers.into_iter().map(|worker| worker.join().unwrap()).collect()
        });
        let hands = (per_thread * sample.threads) as f64;
        let (mut worth, mut gains) = (vec![0.0; self.tree.slots], vec![0.0; players]);
        for (part_worth, part_gains) in parts {
            worth.iter_mut().zip(part_worth).for_each(|(total, part)| *total += part);
            gains.iter_mut().zip(part_gains).for_each(|(total, part)| *total += part / hands);
        }
        (worth, gains)
    }

    /// Follow one hand from here. The others draw their actions from `play`, and `player`
    /// tries all of its own. Returns what it wins with `best`, and with `play`.
    #[allow(clippy::too_many_arguments)]
    fn follow(
        &self,
        play: &[f32],
        best: &[u8],
        deal: &PushFoldDeal,
        player: usize,
        id: u32,
        worth: &mut [f64],
        rng: &mut Rng,
    ) -> (f32, f32) {
        if id & TERMINAL != 0 {
            let won = deal.payoff(&self.tree, id, player);
            return (won, won);
        }
        let node = &self.tree.nodes[id as usize];
        let children = self.tree.children(node);
        let count = node.actions as usize;
        let row = node.slot + deal.bucket[node.player as usize] * count;
        let chances = &play[row..row + count];
        if node.player as usize != player {
            return self.follow(play, best, deal, player, children[draw(chances, rng)], worth, rng);
        }
        let (mut with_best, mut with_play) = (0.0, 0.0);
        for (action, &chance) in chances.iter().enumerate() {
            let (new, old) = self.follow(play, best, deal, player, children[action], worth, rng);
            worth[row + action] += new as f64;
            with_play += chance * old;
            with_best += match best[row] {
                AS_BEFORE => chance * new,
                choice => (choice as usize == action) as u8 as f32 * new,
            };
        }
        (with_best, with_play)
    }
}

/// In `best_play`: keep to the strategy the player already has.
const AS_BEFORE: u8 = u8::MAX;

/// Random hands that can be played again.
struct Sample {
    deals: u64,
    threads: u64,
    seed: u64,
    half: u64,
}

/// The rules engine plays out every line. `first_in` is true until somebody puts chips in
/// by choice.
fn grow(tree: &mut Tree, hand: &Hand, open: Option<u32>, first_in: bool) -> u32 {
    let Some(seat) = hand.player_to_act() else {
        return tree.add_end(TableEnd { paid: *hand.paid(), dead: hand.dead(), folded: hand.folded() });
    };
    let legal = hand.legal_actions();
    if !legal.fold {
        // The big blind, when the only all-in is for no more than the blind. A raise would
        // find nobody left to answer it.
        let mut next = *hand;
        next.act(Action::Call).unwrap();
        return grow(tree, &next, open, first_in);
    }
    let mut moves = vec![Action::Fold];
    if let (Some(open), Some((least, most)), true) = (open, legal.raise, first_in) {
        // With less than twice the raise, opening and going all-in are nearly the same.
        if open >= least && open * 2 <= most {
            moves.push(Action::RaiseTo(open));
        }
    }
    moves.push(legal.raise.map_or(Action::Call, |(_, most)| Action::RaiseTo(most)));
    let node = tree.add_node(seat, 0, &moves, hand.pot(), legal.call);
    for (i, action) in moves.into_iter().enumerate() {
        let mut next = *hand;
        next.act(action).unwrap();
        let child = grow(tree, &next, open, first_in && action == Action::Fold);
        tree.set_child(node, i, child);
    }
    node
}

/// The cards of one hand.
pub struct PushFoldDeal<'a> {
    game: &'a PushFold,
    bucket: [usize; MAX_PLAYERS],
    strength: [u32; MAX_PLAYERS],
}

impl Cards for PushFoldDeal<'_> {
    fn bucket(&self, seat: usize, _street: usize) -> usize {
        self.bucket[seat]
    }

    fn payoff(&self, tree: &Tree, terminal: u32, seat: usize) -> f32 {
        let place = (terminal ^ TERMINAL) as usize;
        let (end, orders) = (&tree.ends[place], &self.game.worth[place]);
        if orders.is_empty() {
            return self.game.settle(end, &self.strength)[seat];
        }
        let players = self.game.stacks.len();
        let shown = |seat: &usize| end.folded >> seat & 1 == 0;
        let count = (0..players).filter(shown).count();
        // The order of the hands shown, written as `orders` reads it: for each hand, how many
        // of the others it beats.
        let mut order = 0;
        for a in (0..players).rev().filter(shown) {
            let beats = (0..players).filter(shown).filter(|&b| self.strength[a] > self.strength[b]).count();
            order = order * count + beats;
        }
        orders[order][seat]
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::game::Ante;

    const BLINDS: Blinds = Blinds { small: 5, big: 10, ante: Ante::BigBlind(10) };

    #[test]
    fn everyone_decides_once() {
        for players in 2..=9 {
            let game = PushFold::new(&vec![100; players], BLINDS, None, None).unwrap();
            // Two choices for each player, except that the last one wins when all fold.
            assert_eq!(game.tree.nodes.len(), (1 << players) - 2);
        }
        assert!(PushFold::new(&[3, 2], BLINDS, None, None).is_err());
    }

    #[test]
    fn an_opener_decides_again_when_somebody_goes_all_in() {
        for players in 2..=9 {
            let game = PushFold::new(&vec![150; players], BLINDS, Some(22), None).unwrap();
            // First in with m players behind: one decision, and then the answers to an
            // all-in, the answers to a small raise, and the opener's answers to those.
            let expected: usize = (1..players).map(|m| 1 + 3 * ((1 << m) - 1)).sum();
            assert_eq!(game.tree.nodes.len(), expected);
        }
        assert!(PushFold::new(&[100; 3], BLINDS, Some(15), None).is_err());
        // Too short for a small raise: only the button can make one.
        let game = PushFold::new(&[40, 40, 100], BLINDS, Some(22), None).unwrap();
        let opens: Vec<u8> = game.tree.nodes.iter().filter(|node| node.actions == 3).map(|node| node.player).collect();
        assert_eq!(opens, [2]);
    }

    /// The table worked out in advance against the payout worked out from the cards.
    #[test]
    fn payoffs_in_advance_are_the_engines() {
        let mut rng = Rng::new(5, 0);
        for (open, prizes) in [(None, None), (Some(22), None), (Some(22), Some(vec![50.0, 30.0, 20.0]))] {
            let stacks = [60, 3, 100, 45, 12, 80];
            let game = PushFold::new(&stacks, BLINDS, open, prizes).unwrap();
            for _ in 0..300 {
                let deal = game.deal(&mut rng);
                for (i, end) in game.tree.ends.iter().enumerate() {
                    let worth = game.settle(end, &deal.strength);
                    for seat in 0..stacks.len() {
                        assert_eq!(deal.payoff(&game.tree, i as u32 | TERMINAL, seat), worth[seat]);
                    }
                    assert!(worth.iter().sum::<f32>().abs() < 1e-3);
                }
            }
        }
    }
}
