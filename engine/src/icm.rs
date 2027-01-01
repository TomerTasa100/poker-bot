//! The Independent Chip Model: what a tournament stack is worth in prize money.
//!
//! The chance to finish first is the player's part of the chips. Given who finished first,
//! the chance to finish second is the part of the chips that are left, and so on (Malmuth
//! and Harville). So doubling a stack less than doubles its worth, and the last chips are
//! worth the most.
//!
//! The model knows only the stacks. It does not see who pays the next blinds, that the
//! blinds go up, or who plays better.

/// The work doubles with every player.
pub const MAX_STACKS: usize = 16;

/// What each stack is worth. `prizes` runs from first place down. Every stack needs chips:
/// see `values_after_hand` for players who have none.
pub fn values(stacks: &[u32], prizes: &[f64]) -> Result<Vec<f64>, String> {
    let players = stacks.len();
    if !(1..=MAX_STACKS).contains(&players) {
        return Err(format!("ICM is computed for 1 to {MAX_STACKS} stacks, not {players}"));
    }
    if stacks.contains(&0) {
        return Err("a player without chips is out: use the stacks before and after the hand".into());
    }
    let total: f64 = stacks.iter().map(|&stack| stack as f64).sum();
    // chance[set]: that exactly these players take the first places, in any order.
    let mut chance = vec![0.0; 1 << players];
    chance[0] = 1.0;
    let mut values = vec![0.0; players];
    for set in 0..(1usize << players) - 1 {
        let Some(prize) = prizes.get(set.count_ones() as usize) else { continue };
        let taken: f64 = (0..players).filter(|i| set >> i & 1 == 1).map(|i| stacks[i] as f64).sum();
        for player in (0..players).filter(|i| set >> i & 1 == 0) {
            let next = chance[set] * stacks[player] as f64 / (total - taken);
            values[player] += next * prize;
            chance[set | 1 << player] += next;
        }
    }
    Ok(values)
}

/// What each player has after a hand: the worth of the stack for those still in, and the
/// prize of their place for those knocked out. Of several knocked out together, the one who
/// began the hand with more chips places higher, and equals share their prizes.
pub fn values_after_hand(before: &[u32], after: &[u32], prizes: &[f64]) -> Result<Vec<f64>, String> {
    if before.len() != after.len() {
        return Err("give the stacks of the same players before and after the hand".into());
    }
    if before.contains(&0) {
        return Err("a player without chips cannot start a hand".into());
    }
    let alive: Vec<usize> = (0..after.len()).filter(|&i| after[i] > 0).collect();
    let stacks: Vec<u32> = alive.iter().map(|&i| after[i]).collect();
    let mut result = vec![0.0; after.len()];
    for (&player, value) in alive.iter().zip(values(&stacks, prizes)?) {
        result[player] = value;
    }
    let mut out: Vec<usize> = (0..after.len()).filter(|&i| after[i] == 0).collect();
    out.sort_by_key(|&i| std::cmp::Reverse(before[i]));
    let mut place = alive.len();
    for equals in out.chunk_by(|&a, &b| before[a] == before[b]) {
        let shared: f64 = prizes.iter().skip(place).take(equals.len()).sum();
        equals.iter().for_each(|&player| result[player] = shared / equals.len() as f64);
        place += equals.len();
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn close(a: &[f64], b: &[f64]) {
        assert_eq!(a.len(), b.len());
        assert!(a.iter().zip(b).all(|(x, y)| (x - y).abs() < 1e-9), "{a:?} is not {b:?}");
    }

    #[test]
    fn doubling_up_does_not_double_the_worth() {
        let prizes = [50.0, 30.0, 20.0];
        close(&values(&[100; 8], &prizes).unwrap(), &[12.5; 8]);
        let after = [200, 0, 100, 100, 100, 100, 100, 100];
        let worth = values_after_hand(&[100; 8], &after, &prizes).unwrap();
        // First 1/4, second 3/14, third 5/28, worked out by hand.
        close(&worth[..2], &[22.5, 0.0]);
        assert!((worth.iter().sum::<f64>() - 100.0).abs() < 1e-9);
    }

    #[test]
    fn players_knocked_out_together() {
        let worth = values_after_hand(&[50, 30, 40], &[120, 0, 0], &[50.0, 30.0, 20.0]).unwrap();
        close(&worth, &[50.0, 20.0, 30.0]);
        let worth = values_after_hand(&[50, 30, 30], &[110, 0, 0], &[50.0, 30.0, 20.0]).unwrap();
        close(&worth, &[50.0, 25.0, 25.0]);
        assert!(values(&[5, 0], &[1.0]).is_err());
    }
}
