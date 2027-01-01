//! Leduc poker as a betting tree, with the rules of `leduc.py`.
//!
//! It is here to test the trainer. Leduc is small enough to measure a strategy exactly,
//! so if the trainer has a mistake, Leduc shows it.

use std::collections::HashMap;

use crate::game::Action;
use crate::mccfr::{Budget, Deal, Trainer};
use crate::random::Rng;
use crate::tree::{Terminal, Tree};

const CARD_NAMES: [&str; 3] = ["J", "Q", "K"];
const ANTE: u32 = 1;
const BET_SIZES: [u32; 2] = [2, 4];
const MAX_RAISES: usize = 2;

/// The tree, and for each decision point its betting so far, such as "rc/c".
fn leduc_tree() -> (Tree, Vec<String>) {
    let mut tree = Tree::new([3, 9, 0, 0]);
    let mut histories = Vec::new();
    grow(&mut tree, &mut histories, [String::new(), String::new()], 0, [ANTE; 2]);
    (tree, histories)
}

fn grow(tree: &mut Tree, histories: &mut Vec<String>, rounds: [String; 2], round: usize, paid: [u32; 2]) -> u32 {
    let moves = &rounds[round];
    let player = moves.len() % 2;
    let raises = moves.matches('r').count();
    let options: &[(char, Action)] = match raises {
        0 => &[('c', Action::Call), ('r', Action::RaiseTo(0))],
        MAX_RAISES => &[('f', Action::Fold), ('c', Action::Call)],
        _ => &[('f', Action::Fold), ('c', Action::Call), ('r', Action::RaiseTo(0))],
    };
    let actions: Vec<Action> = options.iter().map(|option| option.1).collect();
    let highest = paid[0].max(paid[1]);
    let node = tree.add_node(player, round, &actions, paid[0] + paid[1], highest - paid[player]);
    histories.push(if round == 0 { rounds[0].clone() } else { rounds.join("/") });

    for (i, &(letter, _)) in options.iter().enumerate() {
        let mut rounds = rounds.clone();
        rounds[round].push(letter);
        let mut paid = paid;
        let child = match letter {
            'f' => {
                let chips = if player == 0 { -(paid[0] as f32) } else { paid[1] as f32 };
                tree.add_terminal(Terminal { showdown: false, chips })
            }
            'r' => {
                paid[player] = highest + BET_SIZES[round];
                grow(tree, histories, rounds, round, paid)
            }
            // A check that opens the round keeps it going. Any other check or call ends it.
            _ if moves.is_empty() => grow(tree, histories, rounds, round, paid),
            _ if round == 0 => grow(tree, histories, rounds, 1, [highest; 2]),
            _ => tree.add_terminal(Terminal { showdown: true, chips: highest as f32 }),
        };
        tree.set_child(node, i, child);
    }
    node
}

/// Two private cards and a shared one, from two each of J, Q and K.
fn leduc_deal(rng: &mut Rng) -> Deal {
    let mut deck = [0, 0, 1, 1, 2, 2];
    rng.shuffle(&mut deck, 3);
    let [first, second, shared] = [deck[0] as u16, deck[1] as u16, deck[2] as u16];
    let strength = |card: u16| (card == shared, card);
    let winner = (strength(first) > strength(second)) as i8 - (strength(second) > strength(first)) as i8;
    let buckets = |card: u16| [card, card * 3 + shared, 0, 0];
    Deal { bucket: [buckets(first), buckets(second)], winner: winner as f32 }
}

/// Train on Leduc. Returns {info set: probability of each action}, with the info sets
/// named as in `leduc.py`.
pub fn solve_leduc(deals: u64, blocks: u64, threads: usize, seed: u64) -> HashMap<String, Vec<f32>> {
    let (tree, histories) = leduc_tree();
    let mut trainer = Trainer::new(&tree);
    for _ in 0..blocks {
        trainer.train(&tree, &leduc_deal, threads, Budget::Deals(deals / blocks), seed);
    }
    let mut strategy = HashMap::new();
    for (node, history) in tree.nodes.iter().zip(histories) {
        for bucket in 0..tree.buckets[node.street as usize] {
            let cards = match node.street {
                0 => CARD_NAMES[bucket].to_string(),
                _ => CARD_NAMES[bucket / 3].to_string() + CARD_NAMES[bucket % 3],
            };
            strategy.insert(format!("{cards}:{history}"), trainer.average_strategy(node, bucket));
        }
    }
    strategy
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_tree_has_leducs_288_info_sets() {
        let (tree, histories) = leduc_tree();
        assert_eq!(tree.info_sets(), 288);
        assert!(histories.contains(&"rrc/crr".to_string()));
        assert_eq!(solve_leduc(1000, 2, 2, 1).len(), 288);
    }
}
