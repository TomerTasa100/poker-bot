//! Size of the two-player betting tree for a few menus of bet sizes, and for the default
//! menu at shorter stacks.
//!
//!     cargo run --release --example tree_size

use holdem::tree::{BetSizes, Tree};

fn main() {
    let menus: [(&str, BetSizes); 4] = [
        ("default", BetSizes::default()),
        ("one raise size less", BetSizes { postflop: vec![vec![0.33, 0.67, 1.0], vec![1.0]], ..BetSizes::default() }),
        ("two bet sizes", BetSizes { postflop: vec![vec![0.5, 1.0], vec![1.0], vec![1.0]], ..BetSizes::default() }),
        ("richer", BetSizes { postflop: vec![vec![0.33, 0.67, 1.0], vec![0.67, 1.0], vec![1.0]], ..BetSizes::default() }),
    ];
    for (name, sizes) in menus {
        let tree = Tree::holdem(200, 1, 2, &sizes);
        let mut streets = [0; 4];
        tree.nodes.iter().for_each(|node| streets[node.street as usize] += 1);
        println!(
            "{name:20} decisions {:>8} {streets:?}  info sets {:>10}  table {:>11} numbers = {:.2} GB",
            tree.nodes.len(),
            tree.info_sets(),
            tree.slots,
            tree.slots as f64 * 16.0 / 1e9,
        );
    }

    // Blinds of 1 and 2, so a stack of 200 is 100 big blinds.
    println!();
    for stack in [200, 160, 120, 100, 80, 60, 40, 30, 20, 16, 12, 8, 6, 4, 3, 2] {
        let tree = Tree::holdem(stack, 1, 2, &BetSizes::default());
        let mut streets = [0; 4];
        tree.nodes.iter().for_each(|node| streets[node.street as usize] += 1);
        println!(
            "stack {stack:>3} = {:>5.1} big blinds  decisions {:>6} {streets:?}  info sets {:>9}  table {:>10} numbers",
            stack as f64 / 2.0,
            tree.nodes.len(),
            tree.info_sets(),
            tree.slots,
        );
    }
}
