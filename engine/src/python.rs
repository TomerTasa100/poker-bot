//! The Python module `holdem`. Cards are strings such as "As" and "Td".

use std::collections::HashMap;
use std::sync::Arc;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;

use crate::buckets::{self, Buckets};
use crate::cards::{card_name, card_set, category, parse_card, strength, Card, CATEGORIES, DECK_SIZE};
use crate::game::{Action, Ante, Blinds, Hand};
use crate::icm;
use crate::lbr::{self, Moves};
use crate::kuhn;
use crate::leduc;
use crate::mccfr::{Blueprint, Budget, Trainer};
use crate::play::{self, Player};
use crate::pushfold::{PushFold, HANDS};
use crate::tree::{BetSizes, Node, Tree, TERMINAL};

const STREETS: [&str; 4] = ["preflop", "flop", "turn", "river"];

fn parse_cards(cards: &[String]) -> PyResult<Vec<Card>> {
    cards
        .iter()
        .map(|text| {
            parse_card(text).ok_or_else(|| PyValueError::new_err(format!("unknown card {text:?}")))
        })
        .collect()
}

fn card_names(cards: &[Card]) -> Vec<String> {
    cards.iter().map(|&card| card_name(card)).collect()
}

fn blinds(small: u32, big: u32, ante: u32, big_blind_ante: u32) -> PyResult<Blinds> {
    let ante = match (ante, big_blind_ante) {
        (0, 0) => Ante::None,
        (chips, 0) => Ante::Each(chips),
        (0, chips) => Ante::BigBlind(chips),
        _ => return Err(PyValueError::new_err("give ante or big_blind_ante, not both")),
    };
    Ok(Blinds { small, big, ante })
}

/// One hand of no-limit hold'em. Seat 0 acts first after the flop, the last seat is the
/// button. Seat i is dealt cards 2i and 2i+1 of the deck, and the next five are the board.
#[pyclass(name = "Hand", module = "holdem")]
#[derive(Clone)]
struct PyHand(Hand);

#[pymethods]
impl PyHand {
    /// `ante` is posted by every player. `big_blind_ante` is posted by the big blind for
    /// the whole table. A hand has at most one of the two.
    #[new]
    #[pyo3(signature = (stacks, deck, small_blind=1, big_blind=2, ante=0, big_blind_ante=0))]
    fn new(
        stacks: Vec<u32>,
        deck: Vec<String>,
        small_blind: u32,
        big_blind: u32,
        ante: u32,
        big_blind_ante: u32,
    ) -> PyResult<Self> {
        Hand::with_ante(&stacks, blinds(small_blind, big_blind, ante, big_blind_ante)?, &parse_cards(&deck)?)
            .map(PyHand)
            .map_err(PyValueError::new_err)
    }

    #[getter]
    fn is_over(&self) -> bool {
        self.0.is_over()
    }

    /// The seat that has to decide now, or None once the hand is over.
    #[getter]
    fn player_to_act(&self) -> Option<usize> {
        self.0.player_to_act()
    }

    #[getter]
    fn street(&self) -> &'static str {
        STREETS[self.0.street()]
    }

    #[getter]
    fn board(&self) -> Vec<String> {
        card_names(self.0.board())
    }

    #[getter]
    fn stacks(&self) -> Vec<u32> {
        self.0.stacks().to_vec()
    }

    /// Chips each seat put in during this betting round.
    #[getter]
    fn bets(&self) -> Vec<u32> {
        self.0.bets().to_vec()
    }

    /// All the chips in the middle, bets of this round included.
    #[getter]
    fn pot(&self) -> u32 {
        self.0.pot()
    }

    fn hole_cards(&self, seat: usize) -> PyResult<Vec<String>> {
        self.check_seat(seat)?;
        Ok(card_names(&self.0.hole_cards(seat)))
    }

    fn has_folded(&self, seat: usize) -> PyResult<bool> {
        self.check_seat(seat)?;
        Ok(self.0.has_folded(seat))
    }

    /// (may fold, chips to call, (smallest, largest) total bet or None)
    fn legal_actions(&self) -> PyResult<(bool, u32, Option<(u32, u32)>)> {
        if self.0.is_over() {
            return Err(PyValueError::new_err("the hand is over"));
        }
        let legal = self.0.legal_actions();
        Ok((legal.fold, legal.call, legal.raise))
    }

    fn fold(&mut self) -> PyResult<()> {
        self.act(Action::Fold)
    }

    /// Call, or check when there is nothing to pay.
    fn call(&mut self) -> PyResult<()> {
        self.act(Action::Call)
    }

    /// Bet, or raise. The amount is the player's total bet in this round.
    fn raise_to(&mut self, total: u32) -> PyResult<()> {
        self.act(Action::RaiseTo(total))
    }

    /// [(chips, seats that can win them)], main pot first.
    fn pots(&self) -> Vec<(u32, Vec<usize>)> {
        self.0.pots().into_iter().map(|pot| (pot.amount, pot.seats)).collect()
    }

    /// Chips each seat won or lost. Only once the hand is over.
    fn payoffs(&self) -> PyResult<Vec<i32>> {
        let payoffs = self.0.payoffs().map_err(PyValueError::new_err)?;
        Ok(payoffs[..self.0.players()].to_vec())
    }

    /// An independent copy, for trying out an action without touching this hand.
    fn copy(&self) -> Self {
        self.clone()
    }
}

impl PyHand {
    fn act(&mut self, action: Action) -> PyResult<()> {
        self.0.act(action).map_err(PyValueError::new_err)
    }

    fn check_seat(&self, seat: usize) -> PyResult<()> {
        if seat < self.0.players() {
            return Ok(());
        }
        Err(PyValueError::new_err(format!("there is no seat {seat}")))
    }
}

/// (strength, name) of the best five-card hand among 5 to 7 cards. Higher strength wins.
#[pyfunction]
fn rank_hand(cards: Vec<String>) -> PyResult<(u32, &'static str)> {
    let set = card_set(&parse_cards(&cards)?);
    if set.count_ones() as usize != cards.len() || !(5..=7).contains(&cards.len()) {
        return Err(PyValueError::new_err("a hand is ranked from 5 to 7 different cards"));
    }
    let strength = strength(set);
    Ok((strength, CATEGORIES[category(strength)]))
}

/// For one hand on a flop or a turn: (the share of the possible endings in each tenth of
/// the strength scale, the average strength). Strength is the chance to beat a random hand.
#[pyfunction]
fn hand_future(hole: Vec<String>, board: Vec<String>) -> PyResult<(Vec<f32>, f32)> {
    let (hole, board) = (parse_cards(&hole)?, parse_cards(&board)?);
    let different = card_set(&hole).count_ones() + card_set(&board).count_ones();
    if hole.len() != 2 || !(3..=4).contains(&board.len()) || different as usize != 2 + board.len() {
        return Err(PyValueError::new_err("give two cards, and a board of 3 or 4 other cards"));
    }
    let (shares, average) = buckets::future([hole[0], hole[1]], &board).unwrap();
    Ok((shares.to_vec(), average))
}

/// Compute the hand buckets and save them in a file. Takes a few minutes.
#[pyfunction]
#[pyo3(signature = (path, threads=8))]
fn build_buckets(py: Python<'_>, path: &str, threads: usize) -> PyResult<()> {
    Ok(py.detach(|| Buckets::build(threads).save(path))?)
}

/// Train on Leduc poker by self-play, as a check of the trainer. Returns
/// {info set: probability of each action}, named as in `leduc.py`.
#[pyfunction]
#[pyo3(signature = (deals, blocks=20, threads=1, seed=1))]
fn solve_leduc(py: Python<'_>, deals: u64, blocks: u64, threads: usize, seed: u64) -> HashMap<String, Vec<f32>> {
    py.detach(|| leduc::solve_leduc(deals, blocks.max(1), threads, seed))
}

/// Train on Kuhn poker with 2 to 4 players, by sampling `deals` random hands. Returns {info
/// set: probability of each action}, with the info sets named as in `kuhn_table.py`.
#[pyfunction]
#[pyo3(signature = (players, deals, blocks=20, threads=1, seed=1))]
fn solve_kuhn(
    py: Python<'_>,
    players: usize,
    deals: u64,
    blocks: u64,
    threads: usize,
    seed: u64,
) -> PyResult<HashMap<String, Vec<f32>>> {
    if !(2..=4).contains(&players) {
        return Err(PyValueError::new_err("Kuhn is played here by 2 to 4 players"));
    }
    Ok(py.detach(|| kuhn::solve_kuhn(players, deals, blocks.max(1), threads, seed)))
}

/// What each stack is worth in prize money, by the Independent Chip Model. `prizes` runs
/// from first place down, and places without a prize may be left out.
#[pyfunction]
#[pyo3(name = "icm")]
fn icm_values(stacks: Vec<u32>, prizes: Vec<f64>) -> PyResult<Vec<f64>> {
    icm::values(&stacks, &prizes).map_err(PyValueError::new_err)
}

/// The same after a hand that may have knocked players out, given the stacks before it and
/// after it. Of two players knocked out together, the one who began with more places higher.
#[pyfunction]
fn icm_after_hand(before: Vec<u32>, after: Vec<u32>, prizes: Vec<f64>) -> PyResult<Vec<f64>> {
    icm::values_after_hand(&before, &after, &prizes).map_err(PyValueError::new_err)
}

struct Abstraction {
    tree: Tree,
    /// Shared by the games of every stack size, because the groups are large.
    buckets: Arc<Buckets>,
    stack: u32,
}

/// Two-player hold'em as the bot sees it: the same stack for both players (200 chips
/// unless another is given), blinds 1 and 2, a short menu of bet sizes, and hands grouped
/// into buckets. Seat 0 is the big blind, seat 1 the button.
#[pyclass(name = "Game", module = "holdem")]
struct PyGame(Arc<Abstraction>);

/// The smallest stack with a decision in it: with less, the blinds put both players all-in.
const SMALLEST_STACK: u32 = 2;

fn abstraction(buckets: Arc<Buckets>, stack: u32) -> PyResult<PyGame> {
    if stack < SMALLEST_STACK {
        return Err(PyValueError::new_err(format!("a stack is at least {SMALLEST_STACK} chips")));
    }
    let tree = Tree::holdem(stack, 1, 2, &BetSizes::default());
    Ok(PyGame(Arc::new(Abstraction { tree, buckets, stack })))
}

#[pymethods]
impl PyGame {
    /// `buckets` is the file that `build_buckets` wrote. `stack` is what each player
    /// starts a hand with.
    #[new]
    #[pyo3(signature = (buckets, stack=200))]
    fn new(py: Python<'_>, buckets: &str, stack: u32) -> PyResult<Self> {
        let buckets = py.detach(|| Buckets::load(buckets))?;
        abstraction(Arc::new(buckets), stack)
    }

    /// The same game with another starting stack. It shares this game's hand groups, so
    /// it costs no second copy of them.
    fn with_stack(&self, stack: u32) -> PyResult<PyGame> {
        abstraction(self.0.buckets.clone(), stack)
    }

    /// The chips each player starts a hand with.
    #[getter]
    fn stack(&self) -> u32 {
        self.0.stack
    }

    /// Decision points in each betting round.
    #[getter]
    fn decisions(&self) -> Vec<usize> {
        let mut rounds = vec![0; 4];
        self.0.tree.nodes.iter().for_each(|node| rounds[node.street as usize] += 1);
        rounds
    }

    /// Situations the bot tells apart: a decision point together with a bucket.
    #[getter]
    fn info_sets(&self) -> usize {
        self.0.tree.info_sets()
    }

    /// Numbers in a strategy: one for each action in each situation.
    #[getter]
    fn table_size(&self) -> usize {
        self.0.tree.slots
    }

    /// The decision reached by a list of action numbers from the start of the hand:
    /// {"player", "street", "pot", "to_call", "actions", "moves"}. "actions" are names
    /// to print. "moves" are the same actions for a program: ("fold", 0), ("call", 0) or
    /// ("raise", the player's total bet in this round), as `Hand.raise_to` takes it.
    fn decision<'py>(&self, py: Python<'py>, path: Vec<usize>) -> PyResult<Bound<'py, PyDict>> {
        let node = find(&self.0.tree, &path)?;
        let actions = self.0.tree.moves(node);
        let names: Vec<String> = actions
            .iter()
            .enumerate()
            .map(|(i, action)| match action {
                Action::Fold => "fold".to_string(),
                Action::Call if node.to_call == 0 => "check".to_string(),
                Action::Call => "call".to_string(),
                Action::RaiseTo(_) if i + 1 == actions.len() => "all-in".to_string(),
                Action::RaiseTo(total) if node.to_call == 0 && node.street > 0 => format!("bet {total}"),
                Action::RaiseTo(total) => format!("raise to {total}"),
            })
            .collect();
        let decision = PyDict::new(py);
        decision.set_item("player", node.player)?;
        decision.set_item("street", STREETS[node.street as usize])?;
        decision.set_item("pot", node.pot)?;
        decision.set_item("to_call", node.to_call)?;
        decision.set_item("actions", names)?;
        let moves: Vec<(&str, u32)> = actions
            .iter()
            .map(|action| match action {
                Action::Fold => ("fold", 0),
                Action::Call => ("call", 0),
                Action::RaiseTo(total) => ("raise", *total),
            })
            .collect();
        decision.set_item("moves", moves)?;
        Ok(decision)
    }

    /// Whether a list of action numbers ends the hand, by a fold or at a showdown.
    fn is_over(&self, path: Vec<usize>) -> PyResult<bool> {
        let tree = &self.0.tree;
        let mut id = 0;
        for (step, &choice) in path.iter().enumerate() {
            if id & TERMINAL != 0 {
                return Err(PyValueError::new_err(format!("the hand is over after {step} actions")));
            }
            let next = tree.children(&tree.nodes[id as usize]).get(choice);
            id = *next.ok_or_else(|| PyValueError::new_err(format!("there is no action {choice} here")))?;
        }
        Ok(id & TERMINAL != 0)
    }

    /// What a trained strategy does at that decision: for each bucket, the probability
    /// of each action.
    fn strategy(&self, blueprint: &str, path: Vec<usize>) -> PyResult<Vec<Vec<f32>>> {
        let node = find(&self.0.tree, &path)?;
        let blueprint = Blueprint::load(blueprint, &self.0.tree, self.0.buckets.fingerprint)?;
        let buckets = self.0.tree.buckets[node.street as usize];
        Ok((0..buckets).map(|bucket| blueprint.strategy(node, bucket)).collect())
    }

    /// The bucket of a two-card hand on a board of 0, 3, 4 or 5 cards.
    fn bucket(&self, hole: Vec<String>, board: Vec<String>) -> PyResult<usize> {
        let (hole, board) = (parse_cards(&hole)?, parse_cards(&board)?);
        let different = card_set(&hole).count_ones() + card_set(&board).count_ones();
        if hole.len() != 2 || ![0, 3, 4, 5].contains(&board.len()) || different as usize != 2 + board.len() {
            return Err(PyValueError::new_err("give two cards, and a board of 0, 3, 4 or 5 other cards"));
        }
        Ok(self.0.buckets.bucket([hole[0], hole[1]], &board))
    }

    /// For each bucket of a betting round (0 to 3): its average chance to beat a random hand.
    fn equity(&self, street: usize) -> PyResult<Vec<f32>> {
        let equity = self.0.buckets.equity.get(street);
        equity.cloned().ok_or_else(|| PyValueError::new_err("streets are numbered 0 to 3"))
    }

    /// For each bucket of a betting round (0 to 3): the part of all hands that falls in it.
    fn share(&self, street: usize) -> PyResult<Vec<f32>> {
        let share = self.0.buckets.share.get(street);
        share.cloned().ok_or_else(|| PyValueError::new_err("streets are numbered 0 to 3"))
    }

    /// Play `hands` hands between two players. Returns (chips per hand that `first` wins,
    /// the standard error of that number). Every deal is played twice with seats swapped.
    ///
    /// A player is "random", "caller", "shover", "honest", or the file of a trained strategy.
    #[pyo3(signature = (first, second, hands, threads=8, seed=1))]
    fn duel(&self, py: Python<'_>, first: &str, second: &str, hands: u64, threads: usize, seed: u64) -> PyResult<(f64, f64)> {
        let (first, second) = (self.player(first)?, self.player(second)?);
        let game = &*self.0;
        Ok(py.detach(|| play::duel(&game.tree, &game.buckets, &first, &second, hands, threads, seed)))
    }

    /// Play `hands` hands of local best response against a strategy: an attacker that sees
    /// only its own cards, keeps a belief about the opponent's hand by following the
    /// strategy, and plays each decision as if both players then checked to the showdown.
    /// Returns (chips per hand the attacker wins, the standard error of that number). What
    /// it wins is a lower bound on how much the strategy can be beaten within its menu of
    /// bets. Every deal is played twice with the seats swapped.
    ///
    /// `strategy` is the file of a trained strategy, or "caller" for the untrained one,
    /// which always checks or calls. With `after_flop` the attacker only checks or calls
    /// before the flop, which often wins more from a trained strategy.
    #[pyo3(signature = (strategy, hands, threads=8, seed=1, after_flop=false))]
    fn exploit(
        &self,
        py: Python<'_>,
        strategy: &str,
        hands: u64,
        threads: usize,
        seed: u64,
        after_flop: bool,
    ) -> PyResult<(f64, f64)> {
        let game = &*self.0;
        let moves = if after_flop { Moves::AfterFlop } else { Moves::All };
        let strategy = match strategy {
            "caller" => Trainer::new(&game.tree).blueprint(&game.tree, game.buckets.fingerprint),
            path => Blueprint::load(path, &game.tree, game.buckets.fingerprint)?,
        };
        Ok(py.detach(|| lbr::exploit(&game.tree, &game.buckets, &strategy, moves, hands, threads, seed)))
    }
}

/// The decision that a list of action numbers leads to.
fn find<'a>(tree: &'a Tree, path: &[usize]) -> PyResult<&'a Node> {
    let mut id = 0;
    for &choice in path {
        let next = tree.children(&tree.nodes[id as usize]).get(choice);
        id = *next.ok_or_else(|| PyValueError::new_err(format!("there is no action {choice} here")))?;
        if id & TERMINAL != 0 {
            return Err(PyValueError::new_err("these actions end the hand"));
        }
    }
    Ok(&tree.nodes[id as usize])
}

impl PyGame {
    fn player(&self, name: &str) -> PyResult<Player> {
        Ok(match name {
            "random" => Player::Random,
            "caller" => Player::Caller,
            "shover" => Player::Shover,
            "honest" => Player::Honest,
            path => Player::Trained(Blueprint::load(path, &self.0.tree, self.0.buckets.fingerprint)?),
        })
    }
}

/// A trained strategy, loaded once, for asking what the bot does in one situation.
/// `Game.strategy` reads the file on every call, so a program that plays uses this.
#[pyclass(name = "Strategy", module = "holdem")]
struct PyStrategy {
    game: Arc<Abstraction>,
    blueprint: Blueprint,
}

#[pymethods]
impl PyStrategy {
    /// `path` is a file that `Trainer.save` wrote for this game.
    #[new]
    fn new(py: Python<'_>, game: &PyGame, path: &str) -> PyResult<Self> {
        let game = game.0.clone();
        let blueprint = py.detach(|| Blueprint::load(path, &game.tree, game.buckets.fingerprint))?;
        Ok(PyStrategy { game, blueprint })
    }

    /// The probability of each action at a decision (see `Game.decision`), for a hand
    /// in `bucket` (see `Game.bucket`).
    fn probabilities(&self, path: Vec<usize>, bucket: usize) -> PyResult<Vec<f32>> {
        let node = find(&self.game.tree, &path)?;
        let buckets = self.game.tree.buckets[node.street as usize];
        if bucket >= buckets {
            return Err(PyValueError::new_err(format!("this betting round has buckets 0 to {}", buckets - 1)));
        }
        Ok(self.blueprint.strategy(node, bucket))
    }
}

/// Learns a strategy for a `Game` by playing against itself.
#[pyclass(name = "Trainer", module = "holdem")]
struct PyTrainer {
    game: Arc<Abstraction>,
    trainer: Trainer,
}

#[pymethods]
impl PyTrainer {
    #[new]
    fn new(game: &PyGame) -> Self {
        PyTrainer { game: game.0.clone(), trainer: Trainer::new(&game.0.tree) }
    }

    /// One block of training. Later blocks count for more, so give all blocks the same
    /// length. Returns the number of deals played so far.
    #[pyo3(signature = (seconds, threads=8, seed=1))]
    fn train(&mut self, py: Python<'_>, seconds: f64, threads: usize, seed: u64) -> u64 {
        let (game, trainer) = (&*self.game, &mut self.trainer);
        let deal = |rng: &mut crate::random::Rng| game.buckets.deal(rng);
        py.detach(|| trainer.train(&game.tree, &deal, threads, Budget::Seconds(seconds), seed))
    }

    #[getter]
    fn deals(&self) -> u64 {
        self.trainer.deals
    }

    #[getter]
    fn blocks(&self) -> u64 {
        self.trainer.blocks
    }

    /// Write the strategy learned so far to a file.
    fn save(&self, path: &str) -> PyResult<()> {
        Ok(self.trainer.blueprint(&self.game.tree, self.game.buckets.fingerprint).save(path)?)
    }
}

/// Learns to play short stacks at a table of 2 to 9, where each player folds or goes all-in.
/// Seats are those of `Hand`. With `prizes`, from first place down, it plays for prize money
/// by the Independent Chip Model, and without them for chips. With `open`, the first player in
/// may also raise to that many chips, the others fold or go all-in over it, and the opener
/// then folds or calls.
#[pyclass(name = "PushFold", module = "holdem")]
struct PyPushFold {
    game: PushFold,
    trainer: Trainer,
}

#[pymethods]
impl PyPushFold {
    #[new]
    #[pyo3(signature = (stacks, small_blind=1, big_blind=2, ante=0, big_blind_ante=0, prizes=None, open=None))]
    fn new(
        stacks: Vec<u32>,
        small_blind: u32,
        big_blind: u32,
        ante: u32,
        big_blind_ante: u32,
        prizes: Option<Vec<f64>>,
        open: Option<u32>,
    ) -> PyResult<Self> {
        let blinds = blinds(small_blind, big_blind, ante, big_blind_ante)?;
        let game = PushFold::new(&stacks, blinds, open, prizes).map_err(PyValueError::new_err)?;
        let trainer = Trainer::new(&game.tree);
        Ok(PyPushFold { game, trainer })
    }

    /// One block of training on `deals` random hands. Later blocks count for more, so give
    /// all blocks the same size. Returns the number of hands so far.
    #[pyo3(signature = (deals, threads=4, seed=1))]
    fn train(&mut self, py: Python<'_>, deals: u64, threads: usize, seed: u64) -> u64 {
        let (game, trainer) = (&self.game, &mut self.trainer);
        py.detach(|| game.train(trainer, threads, Budget::Deals(deals), seed))
    }

    /// A list of (seat, what was done before, what the seat does). Before are the (seat,
    /// action) pairs of everyone who put chips in by choice, in order, and the others who
    /// had a turn folded. What the seat does is {action: its chance with each of the 169
    /// kinds of hand}, numbered as `Game.bucket` does before the flop. The actions are
    /// "fold", "open" and "all-in", which also stands for calling an all-in.
    #[allow(clippy::type_complexity)]
    fn strategy(&self) -> Vec<(usize, Vec<(usize, &'static str)>, HashMap<&'static str, Vec<f32>>)> {
        let play = self.game.strategy(&self.trainer);
        let mut spots = Vec::new();
        let mut open = vec![(0u32, vec![])];
        while let Some((id, before)) = open.pop() {
            if id & TERMINAL != 0 {
                continue;
            }
            let node = &self.game.tree.nodes[id as usize];
            let (seat, count) = (node.player as usize, node.actions as usize);
            let names: &[&'static str] = if count == 3 { &["fold", "open", "all-in"] } else { &["fold", "all-in"] };
            let mut does = HashMap::new();
            for (action, (&name, &child)) in names.iter().zip(self.game.tree.children(node)).enumerate() {
                let chances = (0..HANDS).map(|hand| play[node.slot + hand * count + action]).collect();
                does.insert(name, chances);
                let mut next = before.clone();
                if name != "fold" {
                    next.push((seat, name));
                }
                open.push((child, next));
            }
            spots.push((seat, before, does));
        }
        spots
    }

    /// For each seat, what it could gain per hand by playing differently while the others
    /// keep their strategy: (low, high) estimates from `deals` random hands.
    ///
    /// With `playing`, everyone follows the strategy of that other trainer instead, which
    /// must have the same stacks and blinds. That tells, for example, what it costs in
    /// prize money to play for chips.
    #[pyo3(signature = (deals, threads=4, seed=1, playing=None))]
    fn gains(
        &self,
        py: Python<'_>,
        deals: u64,
        threads: usize,
        seed: u64,
        playing: Option<PyRef<'_, PyPushFold>>,
    ) -> PyResult<Vec<(f64, f64)>> {
        let all_in = match &playing {
            Some(other) if !self.game.same_table(&other.game) => {
                return Err(PyValueError::new_err("the other trainer has other stacks or blinds"));
            }
            Some(other) => other.game.strategy(&other.trainer),
            None => self.game.strategy(&self.trainer),
        };
        Ok(py.detach(|| self.game.gains(&all_in, deals, threads, seed)))
    }
}

#[pymodule]
fn holdem(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<PyHand>()?;
    module.add_class::<PyGame>()?;
    module.add_class::<PyStrategy>()?;
    module.add_class::<PyTrainer>()?;
    module.add_class::<PyPushFold>()?;
    module.add_function(wrap_pyfunction!(rank_hand, module)?)?;
    module.add_function(wrap_pyfunction!(hand_future, module)?)?;
    module.add_function(wrap_pyfunction!(build_buckets, module)?)?;
    module.add_function(wrap_pyfunction!(solve_leduc, module)?)?;
    module.add_function(wrap_pyfunction!(solve_kuhn, module)?)?;
    module.add_function(wrap_pyfunction!(icm_values, module)?)?;
    module.add_function(wrap_pyfunction!(icm_after_hand, module)?)?;
    let deck: Vec<String> = (0..DECK_SIZE as Card).map(card_name).collect();
    module.add("DECK", deck)
}
