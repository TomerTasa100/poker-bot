//! Cards and hand strength.
//!
//! A card is a number from 0 to 51: rank * 4 + suit, where rank 0 is a deuce and
//! rank 12 is an ace.
//!
//! To rank a hand, every suit becomes a row of 13 on/off bits, one per rank. Pairs,
//! straights and flushes then fall out of a few bit operations, with no lookup tables.

pub type Card = u8;

pub const DECK_SIZE: usize = 52;
const RANKS: &[u8; 13] = b"23456789TJQKA";
const SUITS: &[u8; 4] = b"cdhs";

pub const CATEGORIES: [&str; 9] = [
    "high card",
    "pair",
    "two pair",
    "three of a kind",
    "straight",
    "flush",
    "full house",
    "four of a kind",
    "straight flush",
];

/// "As" -> 51
pub fn parse_card(text: &str) -> Option<Card> {
    let [rank, suit] = text.as_bytes() else { return None };
    let rank = RANKS.iter().position(|r| r == rank)?;
    let suit = SUITS.iter().position(|s| s == suit)?;
    Some((rank * 4 + suit) as Card)
}

/// 51 -> "As"
pub fn card_name(card: Card) -> String {
    let rank = RANKS[card as usize / 4] as char;
    let suit = SUITS[card as usize % 4] as char;
    format!("{rank}{suit}")
}

/// A set of cards as bits: 16 bits per suit, of which the low 13 are the ranks.
pub fn card_bit(card: Card) -> u64 {
    1 << ((card % 4) * 16 + card / 4)
}

pub fn card_set(cards: &[Card]) -> u64 {
    cards.iter().fold(0, |set, &card| set | card_bit(card))
}

/// Strength of the best five-card hand among 5 to 7 cards. Higher wins, equal ties.
///
/// The number is the category, then the ranks that make it, then the kickers. Ranks are
/// kept as bits, and comparing such bits as numbers compares the highest card first,
/// which is exactly how poker breaks ties.
pub fn strength(cards: u64) -> u32 {
    let suits = [
        cards as u32 & 0x1FFF,
        (cards >> 16) as u32 & 0x1FFF,
        (cards >> 32) as u32 & 0x1FFF,
        (cards >> 48) as u32 & 0x1FFF,
    ];
    let [c, d, h, s] = suits;
    let any = c | d | h | s;
    let flush = suits.into_iter().find(|suit| suit.count_ones() >= 5);

    if let Some(suit) = flush {
        let straight = straight_top(suit);
        if straight != 0 {
            return pack(8, straight, 0);
        }
    }

    // Ranks held at least twice, at least three times and four times.
    let twice = (c & d) | (h & s) | ((c | d) & (h | s));
    let thrice = (c & d & (h | s)) | (h & s & (c | d));
    let four = c & d & h & s;

    if four != 0 {
        return pack(7, four, highest(any & !four, 1));
    }
    let trips = highest(thrice, 1);
    let pair_beside_trips = highest(twice & !trips, 1);
    if trips != 0 && pair_beside_trips != 0 {
        return pack(6, trips, pair_beside_trips);
    }
    if let Some(suit) = flush {
        return pack(5, highest(suit, 5), 0);
    }
    let straight = straight_top(any);
    if straight != 0 {
        return pack(4, straight, 0);
    }
    if trips != 0 {
        return pack(3, trips, highest(any & !trips, 2));
    }
    let pairs = highest(twice, 2);
    match pairs.count_ones() {
        2 => pack(2, pairs, highest(any & !pairs, 1)),
        1 => pack(1, pairs, highest(any & !pairs, 3)),
        _ => pack(0, highest(any, 5), 0),
    }
}

pub fn category(strength: u32) -> usize {
    (strength >> 26) as usize
}

fn pack(category: u32, made_of: u32, kickers: u32) -> u32 {
    category << 26 | made_of << 13 | kickers
}

/// Keep only the `count` highest bits.
fn highest(mut ranks: u32, count: u32) -> u32 {
    while ranks.count_ones() > count {
        ranks &= ranks - 1; // drops the lowest bit
    }
    ranks
}

/// The top rank of the best straight, or 0 if there is none.
fn straight_top(ranks: u32) -> u32 {
    let ranks = ranks << 1 | ranks >> 12; // the ace also counts as a one
    let run = ranks & ranks << 1 & ranks << 2 & ranks << 3 & ranks << 4;
    highest(run, 1) >> 1
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rank(text: &str) -> u32 {
        let cards: Vec<Card> = text.split(' ').map(|c| parse_card(c).unwrap()).collect();
        strength(card_set(&cards))
    }

    #[test]
    fn card_names_round_trip() {
        for card in 0..DECK_SIZE as Card {
            assert_eq!(parse_card(&card_name(card)), Some(card));
        }
        assert_eq!(parse_card("1s"), None);
        assert_eq!(parse_card("Asx"), None);
    }

    #[test]
    fn hands_from_strongest_to_weakest() {
        let hands = [
            "As Ks Qs Js Ts 2c 2d",
            "5s 4s 3s 2s As Kd Kc", // the ace plays low
            "9s 9d 9c 9h Ks 2c 3d",
            "9s 9d 9c 9h Qs Qc Qd",
            "Ks Kd Kc Qs Qd Qc 2h", // two sets make a full house
            "Ks Kd Kc Js Jd Tc Th",
            "As Js 9s 4s 2s Ad Ac",
            "Ks Qs Js 9s 8s 7s 2d",
            "Ts 9d 8c 7h 6s 5c 2d",
            "5s 4d 3c 2h As Kd Kc",
            "7s 7d 7c As Kd 3c 2h",
            "As Ad Ks Kd Qc 3h 2c",
            "As Ad Ks Kd Jc Jh 2c", // three pairs: the third is only a kicker
            "As Ad Qs Qd Kc 3h 2c",
            "2s 2d As Kd Qc 9h 7c",
            "As Kd Qc Jh 9s 3c 2d",
            "As Kd Qc Jh 8s 3c 2d",
        ];
        for pair in hands.windows(2) {
            assert!(rank(pair[0]) > rank(pair[1]), "{} should beat {}", pair[0], pair[1]);
        }
    }

    #[test]
    fn only_the_best_five_cards_count() {
        assert_eq!(rank("As Ad Kc Qh Js 3c 2d"), rank("Ah Ac Kd Qs Jc 5h 4d"));
        assert_eq!(rank("As Kd Qc Jh Ts 2c 2d"), rank("Ah Kc Qd Js Tc Ad 3h"));
    }

    /// Goes over every possible hand and compares with the known number of each kind.
    fn count_all(size: usize) -> ([u64; 9], usize) {
        fn visit(first: usize, left: usize, set: u64, counts: &mut [u64; 9], seen: &mut Vec<bool>) {
            if left == 0 {
                let strength = strength(set);
                counts[category(strength)] += 1;
                seen[strength as usize] = true;
                return;
            }
            for card in first..=DECK_SIZE - left {
                visit(card + 1, left - 1, set | card_bit(card as Card), counts, seen);
            }
        }
        let mut counts = [0; 9];
        let mut seen = vec![false; 9 << 26];
        visit(0, size, 0, &mut counts, &mut seen);
        (counts, seen.iter().filter(|&&s| s).count())
    }

    #[test]
    fn every_five_card_hand() {
        let expected = [1302540, 1098240, 123552, 54912, 10200, 5108, 3744, 624, 40];
        assert_eq!(count_all(5), (expected, 7462));
    }

    #[test]
    fn every_seven_card_hand() {
        let expected = [
            23294460, 58627800, 31433400, 6461620, 6180020, 4047644, 3473184, 224848, 41584,
        ];
        assert_eq!(count_all(7), (expected, 4824));
    }
}
