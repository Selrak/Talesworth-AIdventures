"""Rules checked against the original ActionScript (AnimatedTileData.as). Run: python test_engine_rules.py"""
import os
import tempfile
import unittest

from engine import Arrow, GameEngine, GameState
from level import MapData, load_level_from_file, save_level_to_file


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


class Junctions(unittest.TestCase):
    def choose(self, heading, closed, arrow=None, four_way=False):
        cells = {'up': (2, 3), 'right': (3, 4), 'down': (4, 3), 'left': (3, 2)}
        m = open_map(7, 7, {cells[d] for d in closed})
        t = m.get_tile(3, 3)
        t.arrow_tile, t.arrow_four_way = arrow, four_way
        return GameEngine(m)._choose_direction(3, 3, heading, t)

    def test_straight_ahead_ignores_arrows(self):
        self.assertEqual(self.choose('up', ['left'], arrow='right', four_way=True), 'up')

    def test_blocked_ahead_follows_arrow(self):
        self.assertEqual(self.choose('up', ['up'], arrow='left'), 'left')
        self.assertEqual(self.choose('up', ['up'], arrow='right'), 'right')

    def test_arrow_still_applies_when_back_is_shut(self):
        self.assertEqual(self.choose('up', ['up', 'down'], arrow='right'), 'right')
        self.assertEqual(self.choose('left', ['left', 'right'], arrow='down'), 'down')

    def test_four_way_arrow_turns_right_of_heading(self):
        for heading, right in (('up', 'right'), ('right', 'down'), ('down', 'left'), ('left', 'up')):
            self.assertEqual(self.choose(heading, [heading], arrow='up', four_way=True), right)

    def test_junction_without_arrow_freezes(self):
        self.assertIsNone(self.choose('up', ['up']))

    def test_single_side_then_back_then_stuck(self):
        self.assertEqual(self.choose('up', ['up', 'left'], arrow='left'), 'right')
        self.assertEqual(self.choose('up', ['up', 'left', 'right']), 'down')
        self.assertIsNone(self.choose('up', ['up', 'left', 'right', 'down']))

    def test_boulder_turns_right_on_four_way_arrow(self):
        m = open_map(7, 7, {(2, 3)})
        m.get_tile(3, 3).arrow_tile, m.get_tile(3, 3).arrow_four_way = 'left', True
        e = GameEngine(m)
        e.boulders = [((3, 3), 'up')]
        e._move_boulders()
        self.assertEqual(e.boulders, [((3, 4), 'right')])

    def test_level_file_round_trip(self):
        text = "$ 1 → 0\n\nSe  Zsr Zn  K   G   F\n"
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, 'a'), os.path.join(d, 'b')
            with open(a, 'w', encoding='utf-8') as f:
                f.write(text)
            save_level_to_file(load_level_from_file(a), b)
            m = load_level_from_file(b)
        self.assertEqual([(t.arrow_tile, t.arrow_four_way) for t in m.grid_data[0][1:3]],
                         [('down', True), ('up', False)])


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
