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


class CrossingArrows(unittest.TestCase):
    def test_boulder_rolling_onto_an_arrow_stops_it(self):
        e = GameEngine(open_map(5, 9))
        e.state = GameState.RUNNING
        e.questy_pos, e.questy_facing_direction, e.questy_entry_direction = (4, 0), 'right', 'left'
        e.boulders = [((1, 3), 'right')]
        e.arrows = [Arrow(1, 4, 'left')]
        e.tick()
        self.assertEqual((e.arrows, e.boulders), ([], [((1, 4), 'right')]))

    def test_questy_stepping_onto_an_arrow_is_shot(self):
        e = GameEngine(open_map(5, 9))
        e.state = GameState.RUNNING
        e.questy_pos, e.questy_facing_direction, e.questy_entry_direction = (2, 1), 'right', 'left'
        e.arrows = [Arrow(2, 5, 'left')]
        e.tick()
        self.assertEqual(e.state, GameState.LOST)


class ArrowsAndMainGate(unittest.TestCase):
    def test_questys_key_does_not_let_arrows_through(self):
        m = open_map(3, 8)
        m.get_tile(1, 3).tile_type = 'gate'
        e = GameEngine(m)
        e.inventory = ['key']
        self.assertTrue(e.is_tile_walkable(1, 3))
        self.assertFalse(e.is_tile_walkable_for_arrow(1, 3))


class BoulderTiming(unittest.TestCase):
    """The boulder runs along row 1 to a lever at (1, 3); Questy walks right along row 3."""
    def engine(self, door, questy_col, boulder_col=1, extra_free=()):
        free = {(1, c) for c in range(1, 8)} | {(3, c) for c in range(8)} | set(extra_free)
        m = open_map(5, 8, {(r, c) for r in range(5) for c in range(8)} - free)
        m.set_start_tile(3, questy_col)
        m.start_direction = 'right'
        m.set_next_map_tile(3, 7, 'right')
        m.boulders = [(1, boulder_col, 'right')]
        for pos, kind in (((1, 3), 'lever'), (door, 'lever_door')):
            t = m.get_tile(*pos)
            t.tile_type, t.group_id = kind, 0
        m.levers[0], m.lever_doors[0] = [(1, 3)], [door]
        e = GameEngine(m)
        e.start_simulation()
        return e

    def test_lever_flips_when_the_boulder_arrives(self):
        e = self.engine(door=(3, 6), questy_col=0)
        e.tick()
        self.assertFalse(e.map_data.get_tile(3, 6).is_open)
        e.tick()
        self.assertEqual((e.boulders[0][0], e.map_data.get_tile(3, 6).is_open), ((1, 3), True))

    def test_door_opened_too_late_for_questy(self):
        # He faces the door one tile before the boulder reaches the lever, and turns back.
        e = self.engine(door=(3, 4), questy_col=2)
        e.tick()
        self.assertEqual(e.questy_pos, (3, 3))
        e.tick()
        self.assertEqual(e.questy_pos, (3, 2))

    def test_simultaneous_arrival_questy_chooses_first(self):
        # Both arrive on tick 2. Questy is handled first: he does not see the door open.
        e = self.engine(door=(3, 4), questy_col=1)
        e.tick(); e.tick()
        self.assertTrue(e.map_data.get_tile(3, 4).is_open)
        e.tick()
        self.assertEqual(e.questy_pos, (3, 2))

    def test_door_opened_one_tile_earlier_lets_him_through(self):
        e = self.engine(door=(3, 4), questy_col=0)
        for _ in range(4): e.tick()
        self.assertEqual(e.questy_pos, (3, 4))

    def test_simultaneous_arrival_the_latest_to_turn_chooses_first(self):
        # The boulder turned on tick 1, after Questy set off: this time the door opens before he chooses.
        e = self.engine(door=(3, 4), questy_col=1, boulder_col=2, extra_free={(2, 3), (3, 3)})
        lever, corner = e.map_data.get_tile(2, 3), e.map_data.get_tile(1, 3)
        lever.tile_type, lever.group_id = 'lever', 0
        corner.tile_type, corner.group_id = 'walkable', None
        e.map_data.get_tile(1, 4).tile_type = 'unwalkable'
        e.tick(); e.tick()
        self.assertEqual((e.boulders[0], e.questy_pos), (((2, 3), 'down'), (3, 3)))
        self.assertEqual(e._questy_mover.plan, 'right')

    def test_plate_fires_on_arrival_and_the_arrow_flies_on_the_next_tick(self):
        e = self.engine(door=(3, 6), questy_col=0, boulder_col=2)
        plate, shooter = e.map_data.get_tile(1, 3), e.map_data.get_tile(4, 7)
        plate.tile_type = 'plate'
        shooter.tile_type, shooter.group_id, shooter.firing_side = 'shooter', 0, 'left'
        e.map_data.shooters[0] = [(4, 7)]
        e.tick()
        self.assertEqual([a.pos for a in e.arrows], [(4, 8)])


class ThiefRules(unittest.TestCase):
    """A corridor on row 1; the thief starts at (1, 1) heading right, Questy is parked on row 3."""
    def engine(self, tiles=(), length=8, closed=()):
        rows = {(r, c) for r in range(5) for c in range(length)}
        free = {(1, c) for c in range(1, length)} | {(3, c) for c in range(length)}
        m = open_map(5, length, rows - free | set(closed))
        m.set_start_tile(3, 0)
        m.set_next_map_tile(3, length - 1, 'right')
        m.thieves = [(1, 1, 'right')]
        for pos, kind, group in tiles:
            t = m.get_tile(*pos)
            t.tile_type, t.group_id = kind, group
            registry = {'plate': m.plates, 'lever': m.levers, 'lever_door': m.lever_doors, 'ogre': m.ogres}.get(kind)
            if registry is not None:
                registry.setdefault(group, []).append(pos)
            if kind == 'gem':
                m.gems.add(pos)
        e = GameEngine(m)
        e.state = GameState.RUNNING
        return e

    def step(self, e, n=1):
        for _ in range(n):
            e._move_thieves(e._thief_moves())

    def test_walks_and_turns_back_at_dead_end(self):
        e = self.engine(length=4)
        self.step(e, 3)
        self.assertEqual((e.thieves[0].pos, e.thieves[0].direction), ((1, 2), 'left'))

    def test_takes_gem_and_loot(self):
        e = self.engine([((1, 2), 'gem', None)])
        e.active_loot = {(1, 3)}
        self.step(e, 2)
        self.assertEqual(e.active_loot, set())
        self.assertEqual(e.map_data.get_tile(1, 2).tile_type, 'walkable')
        self.assertFalse(e.gem_collected)

    def test_removes_plate_without_firing(self):
        e = self.engine([((1, 2), 'plate', 0), ((1, 6), 'shooter', 0)])
        e.map_data.shooters[0], e.map_data.get_tile(1, 6).firing_side = [(1, 6)], 'left'
        self.step(e)
        self.assertEqual(e.arrows, [])
        self.assertEqual(e.map_data.get_tile(1, 2).tile_type, 'walkable')

    def test_flips_lever_and_shuts_gate(self):
        e = self.engine([((1, 2), 'lever', 0), ((3, 5), 'lever_door', 0), ((1, 3), 'one_way_gate', None)])
        e.map_data.get_tile(1, 3).blocked = False
        self.step(e, 2)
        self.assertTrue(e.map_data.get_tile(3, 5).is_open)
        self.assertTrue(e.map_data.get_tile(1, 3).blocked)

    def test_deaths(self):
        for kind, pos in (('pit', (1, 2)), ('ogre', (1, 2))):
            e = self.engine([(pos, kind, 0)])
            self.step(e)
            self.assertEqual(e.thieves, [], kind)
        e = self.engine()
        e.boulders = [((1, 2), 'left')]
        self.step(e)
        self.assertEqual(e.thieves, [], 'boulder')
        e = self.engine()
        e.arrows = [Arrow(1, 4, 'left')]
        e._move_arrows()
        self.assertEqual((e.thieves, e.arrows), ([], []), 'arrow')

    def test_escapes_by_the_side_door(self):
        e = self.engine()
        e.map_data.thief_exit = (1, 2)
        self.step(e)
        self.assertEqual((e.thieves, e.event_log), ([], ['THIEF_ESCAPED']))

    def test_cannot_use_questys_key(self):
        e = self.engine([((1, 2), 'gate', None)])
        e.inventory = ['key']
        self.step(e, 2)
        self.assertEqual(e.thieves[0].pos, (1, 1))

    def test_waits_in_his_cell_until_the_door_opens(self):
        e = self.engine([((1, 2), 'lever_door', 0)])
        self.step(e, 3)
        self.assertEqual(e.thieves[0].pos, (1, 1))
        e.map_data.get_tile(1, 2).is_open = True
        self.step(e)
        self.assertEqual(e.thieves[0].pos, (1, 2))

    def test_questy_waits_when_walled_in_and_the_thief_frees_him(self):
        e = self.engine([((1, 4), 'lever', 0), ((3, 2), 'lever_door', 0), ((3, 0), 'one_way_gate', None)])
        e.map_data.get_tile(3, 0).blocked = True
        e.questy_pos, e.questy_facing_direction, e.questy_entry_direction = (3, 1), 'right', 'left'
        e.tick(); e.tick(); e.tick()
        self.assertEqual((e.state, e.questy_pos), (GameState.RUNNING, (3, 1)))
        e.tick()
        self.assertEqual(e.questy_pos, (3, 2))

    def test_fast_reset_restores_what_he_took(self):
        e = self.engine([((1, 2), 'gem', None), ((1, 3), 'plate', 0)])
        first = e.simulate_run([])
        self.assertIn('THIEF_GEM', first['event_log'])
        self.assertEqual(e.simulate_run([]), first)

    def test_level_file_round_trip(self):
        text = "$ 1 → 0\n\nSe  Rw  →o  →   V   K   G   F\n"
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, 'a'), os.path.join(d, 'b')
            with open(a, 'w', encoding='utf-8') as f:
                f.write(text)
            save_level_to_file(load_level_from_file(a), b)
            m = load_level_from_file(b)
        self.assertEqual((m.thieves, m.thief_exit, m.open_gates), ([(0, 1, 'left')], (0, 4), {(0, 2)}))
        self.assertEqual([m.get_tile(0, c).blocked for c in (2, 3)], [False, True])


if __name__ == '__main__':
    unittest.main()
