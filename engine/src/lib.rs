//! No-limit Texas hold'em: the rules, and a trainer for a two-player bot.
//!
//! The rules: `cards` ranks hands and `game` plays one hand.
//!
//! The bot: `buckets` groups similar hands and `tree` limits the bet sizes, which
//! together shrink the game until a table can hold a strategy for all of it. `mccfr`
//! fills that table by self-play, `play` runs matches with it, `lbr` measures how much a
//! trained strategy can be beaten, and `leduc` and `kuhn` are small games for testing the
//! trainer.
//!
//! Tournaments: `icm` turns chips into shares of the prize money, and `pushfold` is the
//! short-stack game for a whole table.
//!
//! `python` exposes all of it to Python and holds no logic of its own.

pub mod buckets;
pub mod cards;
pub mod game;
pub mod icm;
pub mod kuhn;
pub mod lbr;
pub mod leduc;
pub mod mccfr;
pub mod play;
pub mod pushfold;
#[cfg(feature = "python")]
mod python;
pub mod random;
pub mod tree;
