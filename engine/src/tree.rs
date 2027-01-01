//! Betting abstraction: the few bet sizes the bot learns, and the tree they make.
//!
//! In the real game a player may bet any number of chips. Here a bet is one of a short
//! menu of pot fractions, or all-in. The tree is grown with the real rules engine, so
//! every amount in it is a legal one and its payoffs are the engine's.

use crate::buckets::BUCKETS;
use crate::game::{settle, Action, Blinds, Dead, Hand, MAX_PLAYERS};

/// Marks a child that ends the hand: the rest of the number is a place in `terminals`.
pub const TERMINAL: u32 = 1 << 31;

/// Pot fractions on offer for the first, second, third... bet or raise of a round.
/// Past the end of a list only all-in is left.
pub struct BetSizes {
    pub preflop: Vec<Vec<f32>>,
    pub postflop: Vec<Vec<f32>>,
}

impl Default for BetSizes {
    fn default() -> BetSizes {
        BetSizes {
            preflop: vec![vec![0.5, 1.0], vec![1.0], vec![1.0]],
            postflop: vec![vec![0.33, 0.67, 1.0], vec![1.0], vec![1.0]],
        }
    }
}

/// A point where a player decides.
#[derive(Clone, Copy)]
pub struct Node {
    pub player: u8,
    pub street: u8,
    pub actions: u8,
    /// Where this node's actions start in `children` and `moves`.
    pub first: u32,
    /// Where this node's rows start in a strategy table: one row per bucket, one number
    /// per action.
    pub slot: usize,
    /// Chips in the middle, and chips this player must add to stay in.
    pub pot: u32,
    pub to_call: u32,
}

/// The end of a hand.
#[derive(Clone, Copy)]
pub struct Terminal {
    /// At a showdown `chips` is what the winner takes from the loser. After a fold it
    /// is what seat 0 won, negative if seat 0 lost.
    pub showdown: bool,
    pub chips: f32,
}

/// The end of a hand at a table of any size: what each seat put in, and who folded. What
/// each seat wins follows from that and the cards, side pots included.
#[derive(Clone, Copy)]
pub struct TableEnd {
    pub paid: [u32; MAX_PLAYERS],
    pub dead: Dead,
    /// One bit per seat.
    pub folded: u16,
}

pub struct Tree {
    pub players: usize,
    pub nodes: Vec<Node>,
    pub children: Vec<u32>,
    pub moves: Vec<Action>,
    /// How hands end in a two-player tree with equal stacks.
    pub terminals: Vec<Terminal>,
    /// How hands end in a tree made by `for_table`, which leaves `terminals` empty.
    pub ends: Vec<TableEnd>,
    table: bool,
    pub buckets: [usize; 4],
    /// Numbers in a strategy table.
    pub slots: usize,
}

impl Tree {
    pub fn new(buckets: [usize; 4]) -> Tree {
        Tree {
            players: 2,
            nodes: vec![],
            children: vec![],
            moves: vec![],
            terminals: vec![],
            ends: vec![],
            table: false,
            buckets,
            slots: 0,
        }
    }

    /// An empty tree for a table of any size. Its hands end with `add_end`.
    pub fn for_table(players: usize, buckets: [usize; 4]) -> Tree {
        Tree { players, table: true, ..Tree::new(buckets) }
    }

    /// The hold'em tree of a table with these stacks, which may differ. Seats are those of
    /// `Hand`. It grows very fast with the players and the stacks: see README.md.
    pub fn holdem_table(stacks: &[u32], blinds: Blinds, sizes: &BetSizes) -> Result<Tree, String> {
        let mut tree = Tree::for_table(stacks.len(), BUCKETS);
        let deck: Vec<u8> = (0..stacks.len() as u8 * 2 + 5).collect();
        let hand = Hand::with_ante(stacks, blinds, &deck)?;
        tree.grow(&hand, 0, sizes);
        Ok(tree)
    }

    /// The two-player hold'em tree. Seat 0 is the big blind, seat 1 the button.
    pub fn holdem(stack: u32, small_blind: u32, big_blind: u32, sizes: &BetSizes) -> Tree {
        let mut tree = Tree::new(BUCKETS);
        // The cards do not matter here: only the betting is followed.
        let deck: Vec<u8> = (0..9).collect();
        let hand = Hand::new(&[stack; 2], small_blind, big_blind, &deck).unwrap();
        tree.grow(&hand, 0, sizes);
        tree
    }

    fn grow(&mut self, hand: &Hand, raises: usize, sizes: &BetSizes) -> u32 {
        let Some(seat) = hand.player_to_act() else {
            if self.table {
                return self.add_end(TableEnd { paid: *hand.paid(), dead: hand.dead(), folded: hand.folded() });
            }
            let showdown = !hand.has_folded(0) && !hand.has_folded(1);
            let chips = if showdown { hand.pot() / 2 } else { 0 } as f32;
            let chips = if showdown { chips } else { hand.payoffs().unwrap()[0] as f32 };
            return self.add_terminal(Terminal { showdown, chips });
        };

        let legal = hand.legal_actions();
        let mut moves = Vec::new();
        if legal.fold {
            moves.push(Action::Fold);
        }
        moves.push(Action::Call);
        if let Some((smallest, all_in)) = legal.raise {
            let price = hand.bets()[seat] + legal.call;
            let pot = (hand.pot() + legal.call) as f32;
            let menu = if hand.street() == 0 { &sizes.preflop } else { &sizes.postflop };
            for fraction in menu.get(raises).into_iter().flatten() {
                let total = (price + (fraction * pot).round() as u32).max(smallest);
                // A bet of most of the stack is left to the all-in.
                if total * 3 <= all_in * 2 && !moves.contains(&Action::RaiseTo(total)) {
                    moves.push(Action::RaiseTo(total));
                }
            }
            moves.push(Action::RaiseTo(all_in));
        }

        let node = self.add_node(seat, hand.street(), &moves, hand.pot(), legal.call);
        for (i, &action) in moves.iter().enumerate() {
            let mut next = *hand;
            next.act(action).unwrap();
            let raises = match action {
                _ if next.street() != hand.street() => 0,
                Action::RaiseTo(_) => raises + 1,
                _ => raises,
            };
            let child = self.grow(&next, raises, sizes);
            self.set_child(node, i, child);
        }
        node
    }

    pub fn add_terminal(&mut self, terminal: Terminal) -> u32 {
        self.terminals.push(terminal);
        (self.terminals.len() - 1) as u32 | TERMINAL
    }

    pub fn add_end(&mut self, end: TableEnd) -> u32 {
        self.ends.push(end);
        (self.ends.len() - 1) as u32 | TERMINAL
    }

    /// Adds a decision point. Its children are set afterwards with `set_child`.
    pub fn add_node(&mut self, player: usize, street: usize, moves: &[Action], pot: u32, to_call: u32) -> u32 {
        self.nodes.push(Node {
            player: player as u8,
            street: street as u8,
            actions: moves.len() as u8,
            first: self.children.len() as u32,
            slot: self.slots,
            pot,
            to_call,
        });
        self.slots += self.buckets[street] * moves.len();
        self.children.resize(self.children.len() + moves.len(), 0);
        self.moves.extend_from_slice(moves);
        (self.nodes.len() - 1) as u32
    }

    pub fn set_child(&mut self, node: u32, action: usize, child: u32) {
        let first = self.nodes[node as usize].first as usize;
        self.children[first + action] = child;
    }

    pub fn children(&self, node: &Node) -> &[u32] {
        &self.children[node.first as usize..][..node.actions as usize]
    }

    pub fn moves(&self, node: &Node) -> &[Action] {
        &self.moves[node.first as usize..][..node.actions as usize]
    }

    /// Chips seat 0 wins at the end of a hand. `winner` is 1 if seat 0 has the better
    /// cards, -1 if seat 1 has, 0 for a tie.
    pub fn payoff(&self, terminal: u32, winner: f32) -> f32 {
        let end = &self.terminals[(terminal ^ TERMINAL) as usize];
        if end.showdown { winner * end.chips } else { end.chips }
    }

    /// Chips each seat wins at the end of a hand at a table. `strengths` ranks the hands.
    pub fn table_payoffs(&self, terminal: u32, strengths: &[u32; MAX_PLAYERS]) -> [i32; MAX_PLAYERS] {
        let end = &self.ends[(terminal ^ TERMINAL) as usize];
        settle(self.players, &end.paid, end.dead, end.folded, strengths)
    }

    /// Rows in a strategy table: one for each decision point and bucket.
    pub fn info_sets(&self) -> usize {
        self.nodes.iter().map(|node| self.buckets[node.street as usize]).sum()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cards::{card_set, strength, Card};
    use crate::game::Ante;
    use crate::random::Rng;

    #[test]
    fn the_first_decisions_offer_the_menu() {
        let tree = Tree::holdem(200, 1, 2, &BetSizes::default());
        let root = &tree.nodes[0];
        assert_eq!((root.player, root.street, root.pot, root.to_call), (1, 0, 3, 1));
        let open = [Action::Fold, Action::Call, Action::RaiseTo(4), Action::RaiseTo(6), Action::RaiseTo(200)];
        assert_eq!(tree.moves(root), open);
        // Limp, check: the big blind opens the flop with three sizes and all-in. A third
        // of this small pot is less than the smallest bet allowed, so it becomes that.
        let after_limp = &tree.nodes[tree.children(root)[1] as usize];
        let flop = &tree.nodes[tree.children(after_limp)[0] as usize];
        assert_eq!((flop.player, flop.street), (0, 1));
        let bets = [Action::Call, Action::RaiseTo(2), Action::RaiseTo(3), Action::RaiseTo(4), Action::RaiseTo(198)];
        assert_eq!(tree.moves(flop), bets);
    }

    /// Random walks down the tree, replayed in the rules engine with real cards.
    #[test]
    fn payoffs_are_the_engines() {
        let tree = Tree::holdem(200, 1, 2, &BetSizes::default());
        let mut rng = Rng::new(3, 0);
        let mut deck: [Card; 52] = std::array::from_fn(|card| card as Card);
        let mut showdowns = 0;
        for _ in 0..20_000 {
            rng.shuffle(&mut deck, 9);
            let mut hand = Hand::new(&[200; 2], 1, 2, &deck[..9]).unwrap();
            let mut id = 0;
            while id & TERMINAL == 0 {
                let node = &tree.nodes[id as usize];
                assert_eq!(hand.player_to_act(), Some(node.player as usize));
                assert_eq!((hand.street(), hand.pot()), (node.street as usize, node.pot));
                let choice = rng.below(node.actions as u32) as usize;
                hand.act(tree.moves(node)[choice]).unwrap();
                id = tree.children(node)[choice];
            }
            assert!(hand.is_over());
            let board = card_set(&deck[4..9]);
            let [first, second] = [0, 2].map(|i| strength(board | card_set(&deck[i..i + 2])));
            let winner = (first > second) as i8 - (second > first) as i8;
            assert_eq!(tree.payoff(id, winner as f32), hand.payoffs().unwrap()[0] as f32);
            showdowns += tree.terminals[(id ^ TERMINAL) as usize].showdown as u32;
        }
        assert!(showdowns > 2000);
    }

    const NO_ANTE: Blinds = Blinds { small: 1, big: 2, ante: Ante::None };

    fn size(tree: &Tree) -> (usize, usize) {
        (tree.nodes.len(), tree.slots)
    }

    /// The sizes were counted by a separate program that shares no code with this one.
    #[test]
    fn tables_have_the_sizes_counted_elsewhere() {
        let sizes = BetSizes::default();
        let table = |stacks: &[u32], sizes| size(&Tree::holdem_table(stacks, NO_ANTE, sizes).unwrap());
        assert_eq!(table(&[200; 2], &sizes), size(&Tree::holdem(200, 1, 2, &sizes)));
        assert_eq!(table(&[40; 3], &sizes), (32_590, 15_359_283));
        let short = BetSizes { preflop: vec![vec![1.0]], postflop: vec![vec![0.67]] };
        assert_eq!(table(&[40; 4], &short), (16_912, 7_303_991));
    }

    /// As `payoffs_are_the_engines`, with more players and uneven stacks.
    #[test]
    fn table_payoffs_are_the_engines() {
        let mut rng = Rng::new(4, 0);
        let mut deck: [Card; 52] = std::array::from_fn(|card| card as Card);
        let sizes = BetSizes { preflop: vec![vec![1.0]], postflop: vec![vec![0.67]] };
        let mut side_pots = 0;
        for stacks in [&[7, 30][..], &[25, 9, 40], &[1, 30, 12], &[8, 30, 15, 21], &[5, 12, 3, 9, 14, 7]] {
            let players = stacks.len();
            let antes = [Ante::None, Ante::Each(1), Ante::BigBlind(2)];
            let trees = antes.map(|ante| {
                let blinds = Blinds { ante, ..NO_ANTE };
                (blinds, Tree::holdem_table(stacks, blinds, &sizes).unwrap())
            });
            for (blinds, tree) in trees.iter().cycle().take(6_000) {
                rng.shuffle(&mut deck, players * 2 + 5);
                let mut hand = Hand::with_ante(stacks, *blinds, &deck).unwrap();
                let mut id = 0;
                while id & TERMINAL == 0 {
                    let node = &tree.nodes[id as usize];
                    assert_eq!(hand.player_to_act(), Some(node.player as usize));
                    assert_eq!((hand.street(), hand.pot()), (node.street as usize, node.pot));
                    let choice = rng.below(node.actions as u32) as usize;
                    hand.act(tree.moves(node)[choice]).unwrap();
                    id = tree.children(node)[choice];
                }
                let board = card_set(&deck[players * 2..players * 2 + 5]);
                let mut strengths = [0; MAX_PLAYERS];
                for seat in 0..players {
                    strengths[seat] = strength(board | card_set(&deck[seat * 2..seat * 2 + 2]));
                }
                let won = tree.table_payoffs(id, &strengths);
                assert_eq!(won, hand.payoffs().unwrap());
                assert_eq!(won.iter().sum::<i32>(), 0);
                side_pots += (hand.pots().len() > 1) as u32;
            }
        }
        assert!(side_pots > 500, "only {side_pots} hands had side pots");
    }
}
