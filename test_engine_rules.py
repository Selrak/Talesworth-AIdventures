"""Rules checked against the original ActionScript (AnimatedTileData.as). Run: python test_engine_rules.py"""
import unittest

from engine import Arrow, GameEngine, GameState
from level import MapData


def open_map(rows, cols, walls=()):
    m = MapData(rows, cols)
    for r in range(rows):
        for c in range(cols):
            m.get_tile(r, c).tile_type = 'unwalkable' if (r, c) in walls else 'walkable'
    m.set_start_tile(0, 0)
    m.set_next_map_tile(rows - 1, cols - 1, 'right')
    return m


class LootTies(unittest.TestCase):
    def look(self, facing, bags, arrow=None, walls=()):
        m = open_map(7, 7, walls)
        m.get_tile(3, 3).arrow_tile = arrow
        e = GameEngine(m)
        e.questy_facing_direction = facing
        e.active_loot = set(bags)
        return e._check_loot_distraction(3, 3)

    def test_tie_ahead_keeps_going(self):
        self.assertEqual(self.look('left', [(1, 3), (3, 1)], arrow='up'), 'left')

    def test_tie_not_ahead_follows_arrow(self):
        self.assertEqual(self.look('down', [(3, 1), (3, 5)], arrow='left'), 'left')
        self.assertEqual(self.look('down', [(3, 1), (3, 5)], arrow='right'), 'right')

    def test_tie_without_arrow_is_not_a_distraction(self):
        self.assertIsNone(self.look('down', [(3, 1), (3, 5)]))

    def test_strictly_closest_wins(self):
        self.assertEqual(self.look('up', [(0, 3), (3, 4)], arrow='left'), 'right')

    def test_later_closer_tie_replaces_earlier_bag(self):
        self.assertEqual(self.look('up', [(0, 3), (3, 4), (3, 2)], arrow='left'), 'left')

    def test_wall_hides_bag(self):
        self.assertEqual(self.look('down', [(3, 1), (3, 5)], arrow='left', walls={(3, 2)}), 'right')


class ArrowVersusBoulder(unittest.TestCase):
    def test_arrow_is_lost_and_boulder_survives(self):
        e = GameEngine(open_map(3, 8))
        e.state = GameState.RUNNING
        e.boulders = [((1, 4), 'left')]
        e.arrows = [Arrow(1, 2, 'right')]
        e._move_arrows()
        self.assertEqual(e.arrows, [])
        self.assertEqual(e.boulders, [((1, 4), 'left')])


if __name__ == '__main__':
    unittest.main()
