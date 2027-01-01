"""Tests of the store that keeps every hand played at the table."""

import os
import shutil
import sqlite3
import tempfile
import unittest

from table.store import Store


def record(session="s1", hand=1, won=12, name="Dana"):
    return {
        "name": name, "session": session, "hand": hand, "played_at": "2026-12-31T22:10:05Z",
        "button": "you", "seats": {"you": 1, "bot": 0}, "match": 1, "stacks": {"you": 200, "bot": 200}, "blinds": [1, 2],
        "you": ["As", "5s"], "bot": ["8h", "7h"], "board": ["Ks", "8s", "3d"],
        "full_board": ["Ks", "8s", "3d", "9h", "2c"],
        "events": [{"type": "action", "who": "bot", "action": "fold", "amount": 0,
                    "all_in": False, "pot": 12, "ms": 3.5}],
        "result": {"winner": "you", "won": won, "showdown": False},
        "reasons": [{"street": "flop", "chosen": 0}], "bot_version": "bot-064",
    }


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.path = os.path.join(self.folder, "more", "hands.db")  # the folder is made
        self.store = Store(self.path)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.folder)

    def test_a_hand_comes_back_as_it_went_in(self):
        self.store.save(record())
        self.assertEqual(self.store.hand("s1", 1), record())
        self.assertIsNone(self.store.hand("s1", 2))
        self.assertIsNone(self.store.hand("s2", 1))

    def test_a_session_has_its_own_hands_newest_first(self):
        for hand in (1, 2, 3):
            self.store.save(record(hand=hand, won=hand))
        self.store.save(record(session="s2", hand=1))
        self.assertEqual([saved["hand"] for saved in self.store.hands("s1")], [3, 2, 1])
        self.assertEqual(len(self.store.hands("s2")), 1)
        self.assertEqual(self.store.hands("s3"), [])

    def test_hands_last_and_can_be_searched(self):
        self.store.save(record(won=12))
        self.store.save(record(hand=2, won=-30))
        self.store.save(record(session="s2", name="Noa", won=5))
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.hand("s1", 2)["result"]["won"], -30)
        db = sqlite3.connect(self.path)
        rows = db.execute("SELECT name, SUM(won), COUNT(*) FROM hands GROUP BY name ORDER BY name")
        self.assertEqual(rows.fetchall(), [("Dana", -18, 2), ("Noa", 5, 1)])
        db.close()

    def test_a_hand_is_saved_once(self):
        self.store.save(record())
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save(record())


if __name__ == "__main__":
    unittest.main()
