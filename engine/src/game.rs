//! One hand of no-limit Texas hold'em, from the blinds to the payout.
//!
//! Seats are numbered by the order of play after the flop: seat 0 acts first and the
//! last seat is the button. With three or more players, seats 0 and 1 are therefore the
//! small and big blind. With two, the button is the small blind.
//!
//! A `Hand` is a small plain value with no pointers, so a trainer can explore "what if I
//! had raised here" by copying it and playing on.

use crate::cards::{card_bit, card_set, strength, Card, DECK_SIZE};

pub const MIN_PLAYERS: usize = 2;
pub const MAX_PLAYERS: usize = 9;

/// How many board cards are visible in each betting round.
const BOARD_CARDS: [usize; 4] = [0, 3, 4, 5];
const RIVER: usize = 3;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Fold,
    /// Check when there is nothing to pay.
    Call,
    /// Bet, or raise. The amount is the player's total bet in this round, not the extra.
    RaiseTo(u32),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct LegalActions {
    /// Folding when a check is free is never offered.
    pub fold: bool,
    /// Chips a call would cost. 0 means a check.
    pub call: u32,
    /// Smallest and largest total bet allowed, if raising is allowed at all.
    pub raise: Option<(u32, u32)>,
}

/// Chips posted before the cards, besides the blinds.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Ante {
    #[default]
    None,
    /// Every player posts this much.
    Each(u32),
    /// The big blind alone posts this much for the whole table, as in most tournaments
    /// today. All of it is in the main pot, so even the shortest stack can win it.
    BigBlind(u32),
}

/// What a hand costs before it starts. Antes are posted first, so a player too short for
/// both pays the ante in full and the blind with what is left.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Blinds {
    pub small: u32,
    pub big: u32,
    pub ante: Ante,
}

/// Chips that one seat put in for everyone. They belong to the main pot, and do not count
/// towards what that seat can win from the others.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Dead {
    pub seat: usize,
    pub chips: u32,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Pot {
    pub amount: u32,
    /// Seats that can still win it.
    pub seats: Vec<usize>,
}

#[derive(Clone, Copy, Debug)]
pub struct Hand {
    players: usize,
    big_blind: u32,
    hole: [[Card; 2]; MAX_PLAYERS],
    board: [Card; 5],
    street: usize,
    stacks: [u32; MAX_PLAYERS],
    /// Chips put in during this betting round.
    bets: [u32; MAX_PLAYERS],
    /// Chips put in during the whole hand, this round included, but not `dead`.
    paid: [u32; MAX_PLAYERS],
    /// The big blind's ante for the table.
    dead: Dead,
    /// Largest raise of this round so far. The next raise must be at least as big.
    last_raise: u32,
    // Sets of seats, one bit per seat.
    folded: u16,
    /// Seats that still have to act before the round can end.
    waiting: u16,
    /// Seats that acted since the last full raise.
    acted: u16,
    to_act: usize,
    over: bool,
}

impl Hand {
    /// Post the blinds and deal. Seat i gets cards 2i and 2i+1 of the deck, and the five
    /// cards after the last seat are the board. The deck may stop there.
    pub fn new(
        stacks: &[u32],
        small_blind: u32,
        big_blind: u32,
        deck: &[Card],
    ) -> Result<Hand, String> {
        Hand::with_ante(stacks, Blinds { small: small_blind, big: big_blind, ante: Ante::None }, deck)
    }

    /// As `new`, with antes.
    pub fn with_ante(stacks: &[u32], blinds: Blinds, deck: &[Card]) -> Result<Hand, String> {
        let Blinds { small: small_blind, big: big_blind, ante } = blinds;
        let players = stacks.len();
        if !(MIN_PLAYERS..=MAX_PLAYERS).contains(&players) {
            return Err(format!("a table has 2 to 9 players, not {players}"));
        }
        if stacks.contains(&0) {
            return Err("every player needs at least one chip".into());
        }
        if small_blind == 0 || big_blind < small_blind {
            return Err("the blinds must be positive, and the big blind the larger".into());
        }
        let needed = players * 2 + 5;
        if deck.len() < needed {
            return Err(format!("{players} players need {needed} cards, got {}", deck.len()));
        }
        let mut seen = 0;
        for &card in deck {
            if card as usize >= DECK_SIZE || seen & card_bit(card) != 0 {
                return Err("the deck has a repeated or unknown card".into());
            }
            seen |= card_bit(card);
        }

        let mut hand = Hand {
            players,
            big_blind,
            hole: [[0; 2]; MAX_PLAYERS],
            board: [0; 5],
            street: 0,
            stacks: [0; MAX_PLAYERS],
            bets: [0; MAX_PLAYERS],
            paid: [0; MAX_PLAYERS],
            dead: Dead::default(),
            last_raise: big_blind,
            folded: 0,
            waiting: 0,
            acted: 0,
            to_act: 0,
            over: false,
        };
        hand.stacks[..players].copy_from_slice(stacks);
        for seat in 0..players {
            hand.hole[seat] = [deck[seat * 2], deck[seat * 2 + 1]];
        }
        hand.board.copy_from_slice(&deck[players * 2..needed]);

        let (small, big) = if players == 2 { (1, 0) } else { (0, 1) };
        match ante {
            Ante::None => {}
            Ante::Each(chips) => {
                (0..players).for_each(|seat| hand.put_in(seat, chips));
                // An ante is not a bet: nobody gets to call less because of it.
                hand.bets = [0; MAX_PLAYERS];
            }
            Ante::BigBlind(chips) => {
                let chips = chips.min(hand.stacks[big]);
                hand.stacks[big] -= chips;
                hand.dead = Dead { seat: big, chips };
            }
        }
        hand.put_in(small, small_blind);
        hand.put_in(big, big_blind);
        hand.waiting = hand.can_bet();
        hand.move_on((big + 1) % players);
        Ok(hand)
    }

    pub fn players(&self) -> usize {
        self.players
    }

    pub fn is_over(&self) -> bool {
        self.over
    }

    /// The seat that has to decide now, or None once the hand is over.
    pub fn player_to_act(&self) -> Option<usize> {
        (!self.over).then_some(self.to_act)
    }

    /// Betting round: 0 before the flop, 1 flop, 2 turn, 3 river.
    pub fn street(&self) -> usize {
        self.street
    }

    /// The board cards that are face up.
    pub fn board(&self) -> &[Card] {
        &self.board[..BOARD_CARDS[self.street]]
    }

    pub fn hole_cards(&self, seat: usize) -> [Card; 2] {
        self.hole[seat]
    }

    pub fn has_folded(&self, seat: usize) -> bool {
        self.folded & 1 << seat != 0
    }

    pub fn stacks(&self) -> &[u32] {
        &self.stacks[..self.players]
    }

    pub fn bets(&self) -> &[u32] {
        &self.bets[..self.players]
    }

    /// All the chips in the middle, bets of this round included.
    pub fn pot(&self) -> u32 {
        self.paid.iter().sum::<u32>() + self.dead.chips
    }

    /// What the player to act may do. Must not be called once the hand is over.
    pub fn legal_actions(&self) -> LegalActions {
        debug_assert!(!self.over);
        let seat = self.to_act;
        let price = self.price();
        let to_call = price - self.bets[seat];
        LegalActions {
            fold: to_call > 0,
            call: to_call.min(self.stacks[seat]),
            raise: self.raise_limits(seat, price, to_call),
        }
    }

    pub fn act(&mut self, action: Action) -> Result<(), String> {
        if self.over {
            return Err("the hand is over".into());
        }
        let seat = self.to_act;
        let legal = self.legal_actions();
        match action {
            Action::Fold => {
                if !legal.fold {
                    return Err("there is nothing to fold to, check instead".into());
                }
                self.folded |= 1 << seat;
            }
            Action::Call => self.put_in(seat, legal.call),
            Action::RaiseTo(total) => {
                let Some((min, max)) = legal.raise else {
                    return Err("raising is not allowed here".into());
                };
                if total < min || total > max {
                    return Err(format!("a raise here is to {min} up to {max}, not {total}"));
                }
                let raise = total - self.price();
                self.put_in(seat, total - self.bets[seat]);
                // An all-in for less than a full raise does not reopen the betting:
                // whoever already acted can call it or fold, but not raise again.
                if raise >= self.last_raise {
                    self.last_raise = raise;
                    self.acted = 0;
                }
                self.waiting = self.can_bet();
            }
        }
        self.acted |= 1 << seat;
        self.waiting &= !(1 << seat);
        self.move_on((seat + 1) % self.players);
        Ok(())
    }

    /// The main pot and the side pots, main pot first.
    ///
    /// Chips are cut into layers by how much each player put in. A player can win only
    /// the layers they paid for, so an all-in for 50 competes for 50 from each opponent.
    pub fn pots(&self) -> Vec<Pot> {
        self.pot_layers()
            .map(|(amount, seats)| Pot { amount, seats: seats_in(seats).collect() })
            .collect()
    }

    /// Chips each seat won or lost in the whole hand. They always add up to zero.
    pub fn payoffs(&self) -> Result<[i32; MAX_PLAYERS], String> {
        if !self.over {
            return Err("the hand is not over yet".into());
        }
        let board = card_set(&self.board);
        let mut strengths = [0; MAX_PLAYERS];
        if self.in_hand().count_ones() > 1 {
            for seat in seats_in(self.in_hand()) {
                strengths[seat] = strength(board | card_set(&self.hole[seat]));
            }
        }
        Ok(settle(self.players, &self.paid, self.dead, self.folded, &strengths))
    }

    /// The big blind's ante for the table, which `paid` leaves out.
    pub fn dead(&self) -> Dead {
        self.dead
    }

    /// Chips each seat put in during the whole hand.
    pub fn paid(&self) -> &[u32; MAX_PLAYERS] {
        &self.paid
    }

    /// The seats that folded, one bit per seat.
    pub fn folded(&self) -> u16 {
        self.folded
    }

    fn pot_layers(&self) -> impl Iterator<Item = (u32, u16)> {
        pot_layers(self.players, &self.paid, self.dead, self.folded)
    }

    fn in_hand(&self) -> u16 {
        ((1 << self.players) - 1) & !self.folded
    }

    /// Seats that have not folded and still have chips.
    fn can_bet(&self) -> u16 {
        seats_in(self.in_hand())
            .filter(|&seat| self.stacks[seat] > 0)
            .fold(0, |set, seat| set | 1 << seat)
    }

    fn highest_bet(&self) -> u32 {
        self.bets.iter().copied().max().unwrap_or(0)
    }

    /// The bet everyone has to match. Before the flop that is at least a full big blind,
    /// even if the player who posted it had less.
    fn price(&self) -> u32 {
        let minimum = if self.street == 0 { self.big_blind } else { 0 };
        self.highest_bet().max(minimum)
    }

    fn raise_limits(&self, seat: usize, price: u32, to_call: u32) -> Option<(u32, u32)> {
        let all_in = self.bets[seat] + self.stacks[seat];
        let betting_closed = self.acted & 1 << seat != 0 && to_call < self.last_raise;
        let someone_can_answer = seats_in(self.in_hand())
            .any(|other| other != seat && self.bets[other] + self.stacks[other] > price);
        if all_in <= price || betting_closed || !someone_can_answer {
            return None;
        }
        Some((all_in.min(price + self.last_raise), all_in))
    }

    fn put_in(&mut self, seat: usize, chips: u32) {
        let chips = chips.min(self.stacks[seat]);
        self.stacks[seat] -= chips;
        self.bets[seat] += chips;
        self.paid[seat] += chips;
    }

    /// Find who decides next, starting from `seat`. Ends rounds, and the hand, as needed.
    fn move_on(&mut self, mut seat: usize) {
        loop {
            if self.in_hand().count_ones() == 1 {
                self.return_uncalled_bet();
                self.over = true;
                return;
            }
            // A lone player with chips, who owes nothing, has nobody left to bet against.
            let can_bet = self.can_bet();
            let nothing_to_decide = can_bet.count_ones() == 1
                && self.bets[can_bet.trailing_zeros() as usize] >= self.highest_bet();
            if self.waiting != 0 && !nothing_to_decide {
                while self.waiting & 1 << seat == 0 {
                    seat = (seat + 1) % self.players;
                }
                self.to_act = seat;
                return;
            }

            self.return_uncalled_bet();
            if self.street == RIVER {
                self.over = true;
                return;
            }
            self.street += 1;
            self.bets = [0; MAX_PLAYERS];
            self.last_raise = self.big_blind;
            self.acted = 0;
            self.waiting = self.can_bet();
            seat = 0;
        }
    }

    /// The part of the highest bet that nobody matched goes back to its owner.
    fn return_uncalled_bet(&mut self) {
        let highest = self.highest_bet();
        let owner = self.bets.iter().position(|&bet| bet == highest).unwrap_or(0);
        let matched = (0..self.players)
            .filter(|&seat| seat != owner)
            .map(|seat| self.bets[seat])
            .max()
            .unwrap_or(0);
        let extra = highest - matched;
        self.bets[owner] -= extra;
        self.paid[owner] -= extra;
        self.stacks[owner] += extra;
    }
}

/// Chips each seat won or lost, given what each put in, who folded, and how strong the hand
/// of each of the others is. They always add up to zero.
pub fn settle(
    players: usize,
    paid: &[u32; MAX_PLAYERS],
    dead: Dead,
    folded: u16,
    strengths: &[u32; MAX_PLAYERS],
) -> [i32; MAX_PLAYERS] {
    let mut payoffs = paid.map(|paid| -(paid as i32));
    payoffs[dead.seat] -= dead.chips as i32;
    let in_hand = ((1 << players) - 1) & !folded;
    if in_hand.count_ones() == 1 {
        payoffs[in_hand.trailing_zeros() as usize] += (paid.iter().sum::<u32>() + dead.chips) as i32;
        return payoffs;
    }
    for (amount, seats) in pot_layers(players, paid, dead, folded) {
        let best = seats_in(seats).map(|seat| strengths[seat]).max().unwrap_or(0);
        let winners = seats_in(seats)
            .filter(|&seat| strengths[seat] == best)
            .fold(0u16, |set, seat| set | 1 << seat);
        let share = amount / winners.count_ones();
        for seat in seats_in(winners) {
            payoffs[seat] += share as i32;
        }
        // Chips that do not divide go to the winner closest to the button's left.
        let odd_chips = amount % winners.count_ones();
        payoffs[winners.trailing_zeros() as usize] += odd_chips as i32;
    }
    payoffs
}

/// The pots as (chips, seats that can win them), main pot first.
fn pot_layers(
    players: usize,
    paid: &[u32; MAX_PLAYERS],
    dead: Dead,
    folded: u16,
) -> impl Iterator<Item = (u32, u16)> {
    let mut layers = [(0, 0); MAX_PLAYERS + 1];
    let mut count = 0;
    if dead.chips > 0 {
        layers[0] = (dead.chips, ((1 << players) - 1) & !folded);
        count = 1;
    }
    let mut level = 0;
    while let Some(next) = paid.iter().copied().filter(|&paid| paid > level).min() {
        let mut amount = 0;
        let mut seats = 0;
        for seat in (0..players).filter(|&seat| paid[seat] >= next) {
            amount += next - level;
            seats |= 1 << seat;
        }
        seats &= !folded;
        // Layers that differ only by the chips of players who folded are one pot.
        if count > 0 && layers[count - 1].1 == seats {
            layers[count - 1].0 += amount;
        } else {
            layers[count] = (amount, seats);
            count += 1;
        }
        level = next;
    }
    layers.into_iter().take(count)
}

fn seats_in(mut set: u16) -> impl Iterator<Item = usize> {
    std::iter::from_fn(move || {
        if set == 0 {
            return None;
        }
        let seat = set.trailing_zeros() as usize;
        set &= set - 1;
        Some(seat)
    })
}

#[cfg(test)]
mod tests {
    use super::Action::*;
    use super::*;
    use crate::cards::parse_card;

    /// `cards` lists the hole cards by seat and then the board.
    fn deal(stacks: &[u32], cards: &str) -> Hand {
        let deck: Vec<Card> = cards.split_whitespace().map(|c| parse_card(c).unwrap()).collect();
        Hand::new(stacks, 1, 2, &deck).unwrap()
    }

    fn play(hand: &mut Hand, actions: &[Action]) {
        for &action in actions {
            hand.act(action).unwrap();
        }
    }

    const THREE: &str = "As Ad  Ks Kd  Qs Qd  2c 7h 9d 3s 4c";
    const TWO: &str = "As Ad  Ks Kd  2c 7h 9d 3s 4c";

    #[test]
    fn order_of_play_with_three_players() {
        let mut hand = deal(&[200; 3], THREE);
        assert_eq!(hand.bets(), [1, 2, 0]);
        assert_eq!(hand.player_to_act(), Some(2)); // left of the big blind
        play(&mut hand, &[Call, Call]);
        assert_eq!(hand.player_to_act(), Some(1)); // the big blind may still raise
        assert_eq!(hand.legal_actions(), LegalActions { fold: false, call: 0, raise: Some((4, 200)) });
        play(&mut hand, &[Call]);
        assert_eq!((hand.street(), hand.board().len()), (1, 3));
        assert_eq!(hand.player_to_act(), Some(0)); // left of the button
    }

    #[test]
    fn with_two_players_the_button_is_the_small_blind() {
        let mut hand = deal(&[200; 2], TWO);
        assert_eq!(hand.bets(), [2, 1]);
        assert_eq!(hand.player_to_act(), Some(1)); // first before the flop
        play(&mut hand, &[Call, Call]);
        assert_eq!(hand.player_to_act(), Some(0)); // last after it
    }

    #[test]
    fn everyone_folds_to_the_big_blind() {
        let mut hand = deal(&[200; 3], THREE);
        play(&mut hand, &[Fold, Fold]);
        assert!(hand.is_over());
        assert_eq!(hand.payoffs().unwrap()[..3], [-1, 1, 0]);
    }

    #[test]
    fn a_raise_must_be_as_big_as_the_last_one() {
        let mut hand = deal(&[200; 3], THREE);
        play(&mut hand, &[RaiseTo(10)]); // raised by 8
        assert_eq!(hand.legal_actions().raise, Some((18, 200)));
        assert!(hand.act(RaiseTo(17)).is_err());
        assert!(hand.act(RaiseTo(201)).is_err());
    }

    #[test]
    fn a_short_all_in_does_not_reopen_the_betting() {
        let mut hand = deal(&[14, 200, 200], THREE);
        play(&mut hand, &[RaiseTo(10), RaiseTo(14), Call]); // the raise to 14 is only 4 more
        assert_eq!(hand.player_to_act(), Some(2));
        assert_eq!(hand.legal_actions(), LegalActions { fold: true, call: 4, raise: None });
    }

    #[test]
    fn the_short_stack_wins_only_the_main_pot() {
        let mut hand = deal(&[50, 120, 200], THREE); // aces, kings, queens
        play(&mut hand, &[RaiseTo(200), Call, Call]);
        assert!(hand.is_over());
        assert_eq!(hand.board().len(), 5);
        assert_eq!(hand.pots(), [
            Pot { amount: 150, seats: vec![0, 1, 2] },
            Pot { amount: 140, seats: vec![1, 2] },
        ]);
        assert_eq!(hand.stacks(), [0, 0, 80]); // 80 that nobody could call went back
        assert_eq!(hand.payoffs().unwrap()[..3], [100, 20, -120]);
    }

    #[test]
    fn a_tie_splits_the_pot_and_the_odd_chip_goes_left_of_the_button() {
        let mut hand = deal(&[200; 3], "2s 3d  As Kd  Ac Kh  Qc Jh 9d 8s 4c");
        play(&mut hand, &[RaiseTo(5), Fold, Call]);
        play(&mut hand, &[Call; 6]);
        assert_eq!(hand.pot(), 11);
        assert_eq!(hand.payoffs().unwrap()[..3], [-1, 1, 0]);
    }

    #[test]
    fn bad_tables_are_refused() {
        let deck: Vec<Card> = (0..52).collect();
        assert!(Hand::new(&[200], 1, 2, &deck).is_err());
        assert!(Hand::new(&[200; 10], 1, 2, &deck).is_err());
        assert!(Hand::new(&[200, 0], 1, 2, &deck).is_err());
        assert!(Hand::new(&[200; 2], 1, 2, &deck[..8]).is_err());
        assert!(Hand::new(&[200; 2], 1, 2, &[7; 9]).is_err());
    }
}
