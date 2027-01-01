//! Local best response: an attacker that measures how much a trained strategy can be
//! beaten. The method is from Lisý and Bowling, "Equilibrium Approximation Quality of
//! Current No-Limit Poker Bots" (2017).
//!
//! The attacker sees its own cards and keeps a belief about the opponent's: a weight for
//! each of the 1326 two-card hands. Every time the opponent acts, the weight of each hand
//! is multiplied by the chance that the strategy gives that action with that hand. At its
//! own turn the attacker values each action as if both players then only checked and
//! called to the showdown, except that a bet or a raise may make the opponent fold at
//! once, with the chance the strategy gives. It plays the most valuable action, and folds
//! when no action is worth more than folding.
//!
//! The attacker never sees the opponent's cards, so it is a fair player, and what it wins
//! on average is a lower bound on what a perfect opponent could win.
//!
//! Here it plays inside the betting tree: its choices are the actions of each decision
//! point, and the opponent finds its hand through the buckets, while the attacker's cards
//! and the showdown are real. So the number measures what the grouping of hands gives
//! away, within the bot's own menu of bets.

use std::thread;

use crate::buckets::{hole_index, Buckets, HOLES};
use crate::cards::{card_bit, card_set, strength, Card, DECK_SIZE};
use crate::game::Action;
use crate::mccfr::{Blueprint, Deal};
use crate::random::Rng;
use crate::tree::{Node, Tree, TERMINAL};

/// Before the flop a hand is judged on this many random boards. From the flop on, every
/// way the board can finish is counted.
pub const PREFLOP_BOARDS: usize = 500;
const BOARD_CARDS: [usize; 4] = [0, 3, 4, 5];
const NO_STREET: usize = 4;

/// The actions the attacker considers.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Moves {
    /// Every action of the tree: fold, call, each raise on the menu, and all-in.
    All,
    /// Only check or call before the flop, then every action of the tree, as the paper
    /// also tries. Valuing a decision as if the hand were then checked down is roughest
    /// before the flop, where the most betting is still to come, so against a trained
    /// strategy this can win more.
    AfterFlop,
    /// Only fold and call. It checks when it can.
    FoldCall,
}

/// The cards of every two-card hand, as a card set, by hole index.
fn hole_sets() -> Vec<u64> {
    let mut sets = vec![0; HOLES];
    for high in 1..DECK_SIZE as Card {
        for low in 0..high {
            sets[hole_index(low, high)] = card_bit(low) | card_bit(high);
        }
    }
    sets
}

/// What the attacker believes about the opponent's hand, during one hand.
pub struct Belief {
    /// How likely each two-card hand is, by hole index, up to a common factor. Hands that
    /// share a card with the attacker's hand or the board have none.
    weight: Vec<f32>,
    /// The opponent's bucket for each hand in the current betting round.
    bucket: Box<[u16; HOLES]>,
    /// The attacker's share of the pot at a showdown against each hand: 1 for a win, 1/2
    /// for a tie, on average over the ways the board can finish. Set for the hands that
    /// have weight, at the attacker's first decision of a round.
    share: Vec<f32>,
    street: usize,
    shares_ready: bool,
}

impl Default for Belief {
    fn default() -> Belief {
        Belief {
            weight: vec![0.0; HOLES],
            bucket: Box::new([0; HOLES]),
            share: vec![0.0; HOLES],
            street: NO_STREET,
            shares_ready: false,
        }
    }
}

impl Belief {
    /// Every hand that does not share a card with the attacker's is equally likely.
    fn start(&mut self, mine: u64, holes: &[u64]) {
        for (weight, &cards) in self.weight.iter_mut().zip(holes) {
            *weight = if cards & mine == 0 { 1.0 } else { 0.0 };
        }
        self.street = NO_STREET;
        self.shares_ready = false;
    }

    /// A new betting round: hands that share a card with the board are out, and every
    /// hand gets its bucket of this round.
    fn enter(&mut self, street: usize, board: &[Card], buckets: &Buckets, holes: &[u64]) {
        let board_set = card_set(board);
        for (weight, &cards) in self.weight.iter_mut().zip(holes) {
            if cards & board_set != 0 {
                *weight = 0.0;
            }
        }
        buckets.all_buckets(board, &mut self.bucket);
        self.street = street;
        self.shares_ready = false;
    }
}

/// After the opponent acted: multiply the weight of each hand by the chance of that action
/// in the hand's bucket, given for each bucket in `chance`.
pub fn observe(weight: &mut [f32], bucket: &[u16], chance: &[f32]) {
    let mut total = 0.0;
    for (weight, &bucket) in weight.iter_mut().zip(bucket) {
        if *weight > 0.0 {
            *weight *= chance[bucket as usize];
            total += *weight as f64;
        }
    }
    // Back to a total of 1, so that the numbers do not shrink away over a long hand.
    weight.iter_mut().for_each(|weight| *weight = (*weight as f64 / total) as f32);
}

/// The attacker's chance to win a showdown against the belief, ties counting half.
pub fn win_chance(weight: &[f32], share: &[f32]) -> f32 {
    let (mut total, mut won) = (0.0, 0.0);
    for (&weight, &share) in weight.iter().zip(share) {
        total += weight as f64;
        won += (weight * share) as f64;
    }
    (won / total) as f32
}

/// The opponent's answer to a bet or a raise, given its chance to fold in each bucket:
/// (the chance that it folds, the attacker's chance to win the showdown when it does not).
pub fn reply(weight: &[f32], bucket: &[u16], share: &[f32], fold: &[f32]) -> (f32, f32) {
    let (mut total, mut folds, mut won) = (0.0, 0.0, 0.0);
    for ((&weight, &bucket), &share) in weight.iter().zip(bucket).zip(share) {
        if weight > 0.0 {
            let fold = fold[bucket as usize];
            total += weight as f64;
            folds += (weight * fold) as f64;
            won += (weight * (1.0 - fold) * share) as f64;
        }
    }
    let stays = total - folds;
    let win = if stays > 0.0 { won / stays } else { 0.0 };
    ((folds / total) as f32, win as f32)
}

/// What checking or calling is worth if both players then check to the showdown: the pot
/// is won with chance `win`, and the chips to call are lost otherwise. The chips already in
/// the pot count as spent, so folding is worth 0.
pub fn call_value(pot: f32, to_call: f32, win: f32) -> f32 {
    win * pot - (1.0 - win) * to_call
}

/// What a bet or a raise is worth that asks the opponent for `raise` chips: the pot if it
/// folds, and if it calls, a check to the showdown for the bigger pot, won with chance
/// `win`. A re-raise is counted as a call.
pub fn raise_value(pot: f32, to_call: f32, raise: f32, fold: f32, win: f32) -> f32 {
    fold * pot + (1.0 - fold) * (win * (pot + raise) - (1.0 - win) * (to_call + raise))
}

/// The attacker's share of the pot at a showdown against each hand that has weight, on
/// average over every way the board can finish, or over `samples` random boards when no
/// card is out yet. Ties count half.
pub fn showdown_shares(
    mine: [Card; 2],
    board: &[Card],
    weight: &[f32],
    holes: &[u64],
    samples: usize,
    rng: &mut Rng,
    share: &mut [f32],
) {
    let mine = card_set(&mine);
    let board_set = card_set(board);
    let hands: Vec<(usize, u64)> =
        (0..HOLES).filter(|&hole| weight[hole] > 0.0).map(|hole| (hole, holes[hole])).collect();
    // Half-points won against each hand, and the boards it was seen on.
    let mut points = vec![0u32; hands.len()];
    let mut boards = vec![0u32; hands.len()];
    let mut count = |finished: u64| {
        let ours = strength(finished | mine);
        for (i, &(_, cards)) in hands.iter().enumerate() {
            if cards & finished == 0 {
                let theirs = strength(finished | cards);
                points[i] += 2 * (ours > theirs) as u32 + (ours == theirs) as u32;
                boards[i] += 1;
            }
        }
    };
    let known = mine | board_set;
    let mut rest: Vec<Card> =
        (0..DECK_SIZE as Card).filter(|&card| known & card_bit(card) == 0).collect();
    match board.len() {
        0 => {
            for _ in 0..samples {
                rng.shuffle(&mut rest, 5);
                count(card_set(&rest[..5]));
            }
        }
        3 => {
            for (i, &turn) in rest.iter().enumerate() {
                for &river in &rest[i + 1..] {
                    count(board_set | card_bit(turn) | card_bit(river));
                }
            }
        }
        4 => rest.iter().for_each(|&river| count(board_set | card_bit(river))),
        _ => count(board_set),
    }
    for (i, &(hole, _)) in hands.iter().enumerate() {
        share[hole] = if boards[i] > 0 { points[i] as f32 / (2 * boards[i]) as f32 } else { 0.5 };
    }
}

/// The chance of one action at a decision point, in every bucket.
fn chances(tree: &Tree, strategy: &Blueprint, node: &Node, action: usize) -> Vec<f32> {
    let buckets = tree.buckets[node.street as usize];
    (0..buckets).map(|bucket| strategy.chance(node, bucket, action)).collect()
}

/// The attacker's action at one of its decision points: the most valuable of checking or
/// calling and each raise, the cheaper one on a tie. Facing a bet, it folds when none of
/// them is worth more than folding.
fn decide(tree: &Tree, strategy: &Blueprint, moves: Moves, node: &Node, belief: &Belief) -> usize {
    let actions = tree.moves(node);
    let call = actions.iter().position(|&action| action == Action::Call).unwrap();
    let (pot, to_call) = (node.pot as f32, node.to_call as f32);
    if moves == Moves::AfterFlop && node.street == 0 {
        return call;
    }
    let mut best = (call, call_value(pot, to_call, win_chance(&belief.weight, &belief.share)));
    if moves != Moves::FoldCall {
        // Raises come after the call. After one the opponent decides, and its first action
        // is to fold.
        for (i, &child) in tree.children(node).iter().enumerate().skip(call + 1) {
            let answer = &tree.nodes[child as usize];
            debug_assert!(child & TERMINAL == 0 && tree.moves(answer)[0] == Action::Fold);
            let fold = chances(tree, strategy, answer, 0);
            let (folds, win) = reply(&belief.weight, &belief.bucket[..], &belief.share, &fold);
            let value = raise_value(pot, to_call, answer.to_call as f32, folds, win);
            if value > best.1 {
                best = (i, value);
            }
        }
    }
    if to_call > 0.0 && best.1 <= 0.0 {
        debug_assert_eq!(actions[0], Action::Fold);
        return 0;
    }
    best.0
}

/// Local best response against one strategy.
pub struct Attacker<'a> {
    tree: &'a Tree,
    buckets: &'a Buckets,
    strategy: &'a Blueprint,
    moves: Moves,
    holes: Vec<u64>,
}

impl<'a> Attacker<'a> {
    pub fn new(
        tree: &'a Tree,
        buckets: &'a Buckets,
        strategy: &'a Blueprint,
        moves: Moves,
    ) -> Attacker<'a> {
        Attacker { tree, buckets, strategy, moves, holes: hole_sets() }
    }

    /// Chips the attacker wins in one hand, from `seat` with the cards `holes[seat]`. The
    /// opponent plays the strategy with the buckets in `deal`.
    pub fn play(
        &self,
        seat: usize,
        holes: [[Card; 2]; 2],
        board: &[Card; 5],
        deal: &Deal,
        belief: &mut Belief,
        rng: &mut Rng,
    ) -> f32 {
        self.play_watched(seat, holes, board, deal, belief, rng, |_, _, _| ())
    }

    /// `play`, showing `watch` every decision as it is taken: the decision point, the
    /// attacker's belief before the action, and the action.
    fn play_watched(
        &self,
        seat: usize,
        holes: [[Card; 2]; 2],
        board: &[Card; 5],
        deal: &Deal,
        belief: &mut Belief,
        rng: &mut Rng,
        mut watch: impl FnMut(&Node, &Belief, usize),
    ) -> f32 {
        let (tree, strategy) = (self.tree, self.strategy);
        belief.start(card_set(&holes[seat]), &self.holes);
        let mut id = 0;
        while id & TERMINAL == 0 {
            let node = &tree.nodes[id as usize];
            let street = node.street as usize;
            let seen = &board[..BOARD_CARDS[street]];
            if street != belief.street {
                belief.enter(street, seen, self.buckets, &self.holes);
            }
            let choice = if node.player as usize == seat {
                if !belief.shares_ready {
                    let (weight, share) = (&belief.weight, &mut belief.share);
                    let samples = PREFLOP_BOARDS;
                    showdown_shares(holes[seat], seen, weight, &self.holes, samples, rng, share);
                    belief.shares_ready = true;
                }
                let choice = decide(tree, strategy, self.moves, node, belief);
                watch(node, belief, choice);
                choice
            } else {
                let choice = strategy.choose(node, deal.bucket[1 - seat][street] as usize, rng);
                watch(node, belief, choice);
                let chance = chances(tree, strategy, node, choice);
                observe(&mut belief.weight, &belief.bucket[..], &chance);
                choice
            };
            id = tree.children(node)[choice];
        }
        let chips = tree.payoff(id, deal.winner);
        if seat == 0 { chips } else { -chips }
    }
}

/// Chips per hand that local best response wins from `strategy`, and the standard error
/// of that number. Every deal is played twice, with the attacker in each seat, so that
/// neither side wins by being dealt the better cards.
pub fn exploit(
    tree: &Tree,
    buckets: &Buckets,
    strategy: &Blueprint,
    moves: Moves,
    hands: u64,
    threads: usize,
    seed: u64,
) -> (f64, f64) {
    let attacker = Attacker::new(tree, buckets, strategy, moves);
    let attacker = &attacker;
    let threads = threads.max(1) as u64;
    let pairs = (hands / 2).div_ceil(threads);
    let sums: Vec<(f64, f64)> = thread::scope(|scope| {
        let workers: Vec<_> = (0..threads)
            .map(|thread| {
                scope.spawn(move || {
                    // The deals come from their own stream, so that every kind of attacker
                    // meets the same cards.
                    let mut dealer = Rng::new(seed, thread);
                    let mut rng = Rng::new(seed, (1 << 32) + thread);
                    let mut deck: [Card; DECK_SIZE] = std::array::from_fn(|card| card as Card);
                    let mut belief = Belief::default();
                    let (mut sum, mut squares) = (0.0, 0.0);
                    for _ in 0..pairs {
                        dealer.shuffle(&mut deck, 9);
                        let holes = [[deck[0], deck[1]], [deck[2], deck[3]]];
                        let board: [Card; 5] = deck[4..9].try_into().unwrap();
                        let deal = buckets.describe(holes, &board);
                        let first = attacker.play(0, holes, &board, &deal, &mut belief, &mut rng);
                        let second = attacker.play(1, holes, &board, &deal, &mut belief, &mut rng);
                        let won = (first + second) as f64 / 2.0;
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cards::parse_card;
    use crate::mccfr::Trainer;
    use crate::tree::{BetSizes, Terminal};

    fn cards(text: &str) -> Vec<Card> {
        text.split(' ').map(|card| parse_card(card).unwrap()).collect()
    }

    fn hole(text: &str) -> usize {
        let pair = cards(text);
        hole_index(pair[0], pair[1])
    }

    /// A belief that holds only the given hands, with these weights.
    fn belief_of(hands: &[(&str, f32)]) -> Vec<f32> {
        let mut weight = vec![0.0; HOLES];
        for &(text, w) in hands {
            weight[hole(text)] = w;
        }
        weight
    }

    #[test]
    fn the_belief_follows_the_opponents_actions() {
        // Kings in bucket 1 bet 80% of the time, the four-three in bucket 2 only 20%.
        let mut weight = belief_of(&[("Kd Kh", 1.0), ("4c 3c", 3.0)]);
        let mut bucket = [0u16; HOLES];
        bucket[hole("Kd Kh")] = 1;
        bucket[hole("4c 3c")] = 2;
        observe(&mut weight, &bucket, &[0.5, 0.8, 0.2]);
        // 1 * 0.8 against 3 * 0.2: the kings are now 4 times in 7.
        assert!((weight[hole("Kd Kh")] - 0.8 / 1.4).abs() < 1e-6);
        assert!((weight[hole("4c 3c")] - 0.6 / 1.4).abs() < 1e-6);
        assert_eq!(weight.iter().filter(|&&w| w > 0.0).count(), 2);
    }

    #[test]
    fn the_fold_chance_is_the_beliefs_average() {
        let weight = belief_of(&[("Kd Kh", 1.0), ("4c 3c", 3.0)]);
        let mut bucket = [0u16; HOLES];
        bucket[hole("Kd Kh")] = 1;
        bucket[hole("4c 3c")] = 2;
        let mut share = vec![0.0; HOLES];
        share[hole("4c 3c")] = 1.0;
        // Kings fold 10% of the time, the four-three half the time.
        let (fold, win) = reply(&weight, &bucket, &share, &[1.0, 0.1, 0.5]);
        assert!((fold - (1.0 * 0.1 + 3.0 * 0.5) / 4.0).abs() < 1e-6);
        // Called by kings 0.9 and by the four-three 1.5, of which only the second loses.
        assert!((win - 1.5 / 2.4).abs() < 1e-6);
        assert!((win_chance(&weight, &share) - 0.75).abs() < 1e-6);
    }

    #[test]
    fn showdowns_on_the_river_and_the_turn() {
        let holes = hole_sets();
        let mut rng = Rng::new(1, 0);
        let mine = [parse_card("Ah").unwrap(), parse_card("Ad").unwrap()];
        // Aces against a set of kings, a hand with nothing, and the other two aces.
        let weight = belief_of(&[("Kd Kh", 1.0), ("4c 3c", 3.0), ("As Ac", 2.0)]);
        let mut share = vec![0.0; HOLES];
        showdown_shares(mine, &cards("2c 7d 9h Js Kc"), &weight, &holes, 0, &mut rng, &mut share);
        let shares = ["Kd Kh", "4c 3c", "As Ac"].map(|text| share[hole(text)]);
        assert_eq!(shares, [0.0, 1.0, 0.5]);
        assert!((win_chance(&weight, &share) - 4.0 / 6.0).abs() < 1e-6);

        // On the turn the kings win with the two kings left, out of 44 river cards. The
        // suits cannot make a flush, and no river card makes a straight for either.
        showdown_shares(mine, &cards("2c 7d 9h Js"), &weight, &holes, 0, &mut rng, &mut share);
        assert_eq!(share[hole("Kd Kh")], 42.0 / 44.0);
    }

    #[test]
    fn a_sample_of_boards_before_the_flop_is_close_to_all_of_them() {
        let holes = hole_sets();
        let mine = cards("Ah Ad");
        let theirs = cards("Kc Ks");
        // Every board of five from the other 48 cards.
        let known = card_set(&mine) | card_set(&theirs);
        let rest: Vec<Card> = (0..52).filter(|&card| known & card_bit(card) == 0).collect();
        fn boards(rest: &[Card], left: usize, board: u64, visit: &mut impl FnMut(u64)) {
            if left == 0 {
                return visit(board);
            }
            for (i, &card) in rest.iter().enumerate() {
                boards(&rest[i + 1..], left - 1, board | card_bit(card), visit);
            }
        }
        let (mut points, mut count) = (0u64, 0u64);
        boards(&rest, 5, 0, &mut |board| {
            let (a, b) = (strength(board | card_set(&mine)), strength(board | card_set(&theirs)));
            points += 2 * (a > b) as u64 + (a == b) as u64;
            count += 1;
        });
        assert_eq!(count, 1_712_304);
        let exact = points as f32 / (2 * count) as f32;
        assert!((0.80..0.84).contains(&exact), "aces against kings: {exact}");

        let weight = belief_of(&[("Kc Ks", 1.0)]);
        let mut share = vec![0.0; HOLES];
        let mut rng = Rng::new(5, 0);
        showdown_shares([mine[0], mine[1]], &[], &weight, &holes, 20_000, &mut rng, &mut share);
        // The standard error of 20,000 boards is under 0.003.
        let sampled = share[hole("Kc Ks")];
        assert!((sampled - exact).abs() < 0.012, "{sampled} against {exact}");
    }

    #[test]
    fn values_of_calling_and_raising() {
        // Calling 10 into 30 with a third of the wins: 10 won, 13.3 lost.
        assert!((call_value(30.0, 10.0, 1.0 / 3.0) - (10.0 - 20.0 / 3.0)).abs() < 1e-5);
        assert_eq!(call_value(10.0, 0.0, 0.5), 5.0);
        // Betting 10 into 10: half the time 10 at once, otherwise 20 won with 40% and 10
        // lost with 60%.
        assert!((raise_value(10.0, 0.0, 10.0, 0.5, 0.4) - 6.0).abs() < 1e-5);
        // An opponent that never folds: each extra chip is worth 2 * win - 1.
        let more = raise_value(10.0, 5.0, 20.0, 0.0, 0.7) - call_value(10.0, 5.0, 0.7);
        assert!((more - 20.0 * 0.4).abs() < 1e-4);
    }

    /// A river decision for seat 0: check, bet 10 or bet 20 into 10. Then a decision
    /// facing a bet of 10 into 30, and the button's first decision before the flop, whose
    /// actions lead nowhere. Two buckets in every round.
    fn small_tree() -> Tree {
        let mut tree = Tree::new([2; 4]);
        let open = [Action::Call, Action::RaiseTo(10), Action::RaiseTo(20)];
        let root = tree.add_node(0, 3, &open, 10, 0);
        let check = tree.add_terminal(Terminal { showdown: true, chips: 5.0 });
        tree.set_child(root, 0, check);
        for (i, bet) in [10, 20].into_iter().enumerate() {
            let answer = tree.add_node(1, 3, &[Action::Fold, Action::Call], 10 + bet, bet);
            let fold = tree.add_terminal(Terminal { showdown: false, chips: 5.0 });
            let call = tree.add_terminal(Terminal { showdown: true, chips: (5 + bet) as f32 });
            tree.set_child(answer, 0, fold);
            tree.set_child(answer, 1, call);
            tree.set_child(root, i + 1, answer);
        }
        tree.add_node(0, 3, &[Action::Fold, Action::Call], 30, 10);
        tree.add_node(1, 0, &[Action::Fold, Action::Call, Action::RaiseTo(200)], 3, 1);
        tree
    }

    /// A belief of two hands: the attacker beats the first, in bucket 0, and loses to the
    /// second, in bucket 1.
    fn two_hands() -> Belief {
        let mut belief = Belief::default();
        belief.weight = belief_of(&[("4c 3c", 1.0), ("Kd Kh", 1.0)]);
        belief.share[hole("4c 3c")] = 1.0;
        belief.bucket[hole("Kd Kh")] = 1;
        belief
    }

    #[test]
    fn against_an_opponent_who_never_folds_it_bets_the_most_when_ahead() {
        let tree = small_tree();
        let caller = Trainer::new(&tree).blueprint(&tree, 0);
        let mut belief = two_hands();
        // Ahead 70% of the time: check 7, bet 10 for 11, bet 20 for 15.
        belief.share[hole("Kd Kh")] = 0.4;
        assert_eq!(decide(&tree, &caller, Moves::All, &tree.nodes[0], &belief), 2);
        assert_eq!(decide(&tree, &caller, Moves::FoldCall, &tree.nodes[0], &belief), 0);
        assert_eq!(decide(&tree, &caller, Moves::AfterFlop, &tree.nodes[0], &belief), 2);
        assert_eq!(decide(&tree, &caller, Moves::AfterFlop, &tree.nodes[4], &belief), 1);
        // Ahead 30% of the time: check 3, bet 10 for -1, bet 20 for -5.
        belief.share[hole("4c 3c")] = 0.2;
        belief.share[hole("Kd Kh")] = 0.4;
        assert_eq!(decide(&tree, &caller, Moves::All, &tree.nodes[0], &belief), 0);
        // Facing 10 into 30, a call wins 30 with 30% and loses 10 with 70%: worth 2.
        assert_eq!(decide(&tree, &caller, Moves::All, &tree.nodes[3], &belief), 1);
        // With 20% it is worth -2, so it folds.
        belief.share[hole("4c 3c")] = 0.0;
        assert_eq!(decide(&tree, &caller, Moves::All, &tree.nodes[3], &belief), 0);
    }

    /// Needs the buckets that `build_buckets.py` writes, so it runs only when asked:
    /// `cargo test --release -- --ignored`.
    #[test]
    #[ignore]
    fn every_hand_gets_the_bucket_the_opponent_sees() {
        let path = concat!(env!("CARGO_MANIFEST_DIR"), "/../data/buckets.bin");
        let buckets = Buckets::load(path).unwrap();
        let holes = hole_sets();
        let mut rng = Rng::new(11, 0);
        let mut deck: [Card; DECK_SIZE] = std::array::from_fn(|card| card as Card);
        let mut all = [0u16; HOLES];
        for _ in 0..40 {
            rng.shuffle(&mut deck, 9);
            let deal = buckets.describe([[deck[0], deck[1]], [deck[2], deck[3]]], &deck[4..9]);
            for (street, &seen) in BOARD_CARDS.iter().enumerate() {
                let board = &deck[4..4 + seen];
                buckets.all_buckets(board, &mut all);
                for (hole, &cards) in holes.iter().enumerate() {
                    if cards & card_set(board) == 0 {
                        let pair: Vec<Card> = (0..52).filter(|&c| cards & card_bit(c) > 0).collect();
                        assert_eq!(all[hole] as usize, buckets.bucket([pair[0], pair[1]], board));
                    }
                }
                for seat in 0..2 {
                    let hole = hole_index(deck[2 * seat], deck[2 * seat + 1]);
                    assert_eq!(all[hole], deal.bucket[seat][street]);
                }
            }
        }
    }

    /// Each tenth of a predicted chance: (times, sum of the predictions, sum of the results).
    type Calibration = [(u32, f64, f64); 10];

    fn add(table: &mut Calibration, predicted: f32, result: f64) {
        let row = &mut table[((predicted * 10.0) as usize).min(9)];
        *row = (row.0 + 1, row.1 + predicted as f64, row.2 + result);
    }

    fn check(name: &str, table: &Calibration) {
        println!("{name}: tenth, times, predicted, happened");
        for (tenth, &(times, predicted, happened)) in table.iter().enumerate() {
            let (predicted, happened) = (predicted / times as f64, happened / times as f64);
            println!("  {tenth}  {times:6}  {predicted:.3}  {happened:.3}");
            if times >= 200 {
                let error = 0.5 / (times as f64).sqrt();
                assert!((predicted - happened).abs() < 4.0 * error, "{name}, tenth {tenth}");
            }
        }
    }

    /// Checks the belief against the real cards. Whenever the attacker decides, its chance
    /// to win the showdown must match, on average, how often it beats the opponent's real
    /// hand on the whole board. When it bets, the chance that the opponent folds must match
    /// how often it does. Needs the buckets and `data/bot.bin`, so it runs only when asked:
    /// `cargo test --release -- --ignored --nocapture`.
    #[test]
    #[ignore]
    fn the_belief_is_right_on_average() {
        let data = concat!(env!("CARGO_MANIFEST_DIR"), "/../data/");
        let buckets = Buckets::load(&format!("{data}buckets.bin")).unwrap();
        let tree = Tree::holdem(200, 1, 2, &BetSizes::default());
        let strategy = Blueprint::load(&format!("{data}bot.bin"), &tree, buckets.fingerprint);
        let strategy = strategy.unwrap();
        let attacker = Attacker::new(&tree, &buckets, &strategy, Moves::All);
        let mut rng = Rng::new(21, 0);
        let mut deck: [Card; DECK_SIZE] = std::array::from_fn(|card| card as Card);
        let mut belief = Belief::default();
        let (mut wins, mut folds): (Calibration, Calibration) = Default::default();
        for _ in 0..4000 {
            rng.shuffle(&mut deck, 9);
            let holes = [[deck[0], deck[1]], [deck[2], deck[3]]];
            let board: [Card; 5] = deck[4..9].try_into().unwrap();
            let deal = buckets.describe(holes, &board);
            for seat in 0..2 {
                let theirs = hole_index(holes[1 - seat][0], holes[1 - seat][1]);
                let full = card_set(&board);
                let [ours, other] = [seat, 1 - seat].map(|s| strength(full | card_set(&holes[s])));
                let showdown = if ours > other { 1.0 } else if ours == other { 0.5 } else { 0.0 };
                let mut bet_fold: Option<f32> = None;
                let watch = |node: &Node, belief: &Belief, choice: usize| {
                    assert!(belief.weight[theirs] > 0.0);
                    if node.player as usize != seat {
                        if let Some(predicted) = bet_fold.take() {
                            add(&mut folds, predicted, (choice == 0) as u32 as f64);
                        }
                        return;
                    }
                    add(&mut wins, win_chance(&belief.weight, &belief.share), showdown);
                    if let Action::RaiseTo(_) = tree.moves(node)[choice] {
                        let answer = &tree.nodes[tree.children(node)[choice] as usize];
                        let fold = chances(&tree, &strategy, answer, 0);
                        let bucket = &belief.bucket[..];
                        bet_fold = Some(reply(&belief.weight, bucket, &belief.share, &fold).0);
                    }
                };
                attacker.play_watched(seat, holes, &board, &deal, &mut belief, &mut rng, watch);
            }
        }
        check("chance to win the showdown", &wins);
        check("chance that a bet makes the opponent fold", &folds);
    }

    #[test]
    fn a_bet_is_worth_what_the_folds_give_it() {
        let tree = small_tree();
        // Node 0 always checks. After the bet of 20 nobody folds.
        let rows = |fold_0: u8, fold_1: u8| {
            let mut odds = vec![255, 0, 0, 255, 0, 0];
            odds.extend([fold_0, 255 - fold_0, fold_1, 255 - fold_1]);
            odds.extend([0, 255, 0, 255]);
            odds.extend([0, 255, 0, 255]);
            Blueprint::from_odds(odds)
        };
        let belief = two_hands();
        // Even chances, so checking is worth 5 and the bet of 20 is worth 5 as well. If only
        // the weaker hand folds to the bet of 10, it is worth 10 / 2 + (-10) / 2 = 0.
        let weak_folds = rows(255, 0);
        assert_eq!(decide(&tree, &weak_folds, Moves::All, &tree.nodes[0], &belief), 0);
        // If the stronger hand folds, it is worth 10 / 2 + 20 / 2 = 15.
        let strong_folds = rows(0, 255);
        assert_eq!(decide(&tree, &strong_folds, Moves::All, &tree.nodes[0], &belief), 1);
    }
}
