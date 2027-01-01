//! Kuhn poker for two to four players, with the rules of `kuhn_table.py`.
//!
//! Like `leduc`, it is here to test the trainer: with three players the game is still small
//! enough to work out exactly what each player could gain by playing differently.

use std::collections::HashMap;

use crate::game::{Action, Dead, MAX_PLAYERS};
use crate::mccfr::{Budget, TableDeal, Trainer};
use crate::random::Rng;
use crate::tree::{TableEnd, Tree};

/// The cards for two, three and four players: one more than the players.
const CARD_NAMES: [&str; 3] = ["JQK", "JQKA", "TJQKA"];
const ANTE: u32 = 1;
const BET: u32 = 1;

/// The tree, and for each decision point its betting so far, such as "pb".
fn kuhn_tree(players: usize) -> (Tree, Vec<String>) {
    let mut tree = Tree::for_table(players, [players + 1, 0, 0, 0]);
    let mut histories = Vec::new();
    let mut paid = [0; MAX_PLAYERS];
    paid[..players].fill(ANTE);
    grow(&mut tree, &mut histories, String::new(), TableEnd { paid, dead: Dead::default(), folded: 0 });
    (tree, histories)
}

fn grow(tree: &mut Tree, histories: &mut Vec<String>, history: String, so_far: TableEnd) -> u32 {
    let players = tree.players;
    let bet = history.find('b');
    // Everyone acts once, and after a bet everyone else answers it once.
    if history.len() == bet.map_or(players, |first| first + players) {
        return tree.add_end(so_far);
    }
    let player = history.len() % players;
    let moves = match bet {
        None => [Action::Call, Action::RaiseTo(BET)],
        Some(_) => [Action::Fold, Action::Call],
    };
    let to_call = if bet.is_some() { BET } else { 0 };
    let node = tree.add_node(player, 0, &moves, so_far.paid.iter().sum(), to_call);
    histories.push(history.clone());
    for (i, letter) in ['p', 'b'].into_iter().enumerate() {
        let mut next = so_far;
        if letter == 'b' {
            next.paid[player] += BET;
        } else if bet.is_some() {
            next.folded |= 1 << player;
        }
        let child = grow(tree, histories, format!("{history}{letter}"), next);
        tree.set_child(node, i, child);
    }
    node
}

fn kuhn_deal(players: usize, rng: &mut Rng) -> TableDeal {
    let mut deck: [u8; MAX_PLAYERS + 1] = std::array::from_fn(|card| card as u8);
    rng.shuffle(&mut deck[..players + 1], players);
    let mut deal = TableDeal { bucket: [[0; 4]; MAX_PLAYERS], strength: [0; MAX_PLAYERS] };
    for seat in 0..players {
        deal.bucket[seat][0] = deck[seat] as u16;
        deal.strength[seat] = deck[seat] as u32;
    }
    deal
}

/// Train on Kuhn with 2 to 4 players. Returns {info set: probability of each action}, with
/// the info sets named as in `kuhn_table.py`.
pub fn solve_kuhn(players: usize, deals: u64, blocks: u64, threads: usize, seed: u64) -> HashMap<String, Vec<f32>> {
    let (tree, histories) = kuhn_tree(players);
    let mut trainer = Trainer::new(&tree);
    for _ in 0..blocks {
        trainer.train(&tree, &|rng: &mut Rng| kuhn_deal(players, rng), threads, Budget::Deals(deals / blocks), seed);
    }
    let mut strategy = HashMap::new();
    for (node, history) in tree.nodes.iter().zip(histories) {
        for (bucket, card) in CARD_NAMES[players - 2].chars().enumerate() {
            strategy.insert(format!("{card}{history}"), trainer.average_strategy(node, bucket));
        }
    }
    strategy
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_trees_have_kuhns_decisions() {
        assert_eq!(kuhn_tree(2).0.info_sets(), 12);
        let (tree, histories) = kuhn_tree(3);
        assert_eq!((tree.nodes.len(), tree.ends.len(), tree.info_sets()), (12, 13, 48));
        assert!(histories.contains(&"ppbp".to_string()));
    }
}
