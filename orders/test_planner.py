"""Independent offline policy checks. Synthetic states do not measure gameplay strength."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

import tft
from .engine import project, run
from .planner import decide


def example():
    return json.loads((Path(__file__).parent / 'examples' / 'auto.json').read_text(encoding='utf-8'))


def piece(name, stars=1, gear=()):
    return dict(name=name, stars=stars, gear=list(gear))


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.state = example()['state']
        self.state.update(level=6, xp=0, pieces={}, items=[], shop=['-'] * 5)
        self.goal = dict(comp_id='tftez:431010', floor=20, max_rolls=0)

    def test_auto_unchanged_with_unseen_future(self):
        case = example()
        original = deepcopy(case)
        result = run(case)
        self.assertEqual(case, original)
        self.assertEqual((result['status'], len(result['log']), result['state']['gold']),
                         ('stopped', 14, 22))
        self.assertTrue(all('tftez:431010' in r['command']['reason'] for r in result['log']))
        self.assertEqual(result['state']['pieces']['r1c1'], piece('奇亚娜', 2, ['正义之手']))
        self.assertEqual(result['state']['pieces']['r1c2'], piece('古拉加斯', 2, ['日炎斗篷']))
        case['shops'] = [['-'] * 5, ['凯隐'] * 5]
        alternate = run(case)
        first_roll = next(i for i, r in enumerate(result['log']) if r['command']['op'] == 'roll')
        self.assertEqual([r['command'] for r in result['log'][:first_roll + 1]],
                         [r['command'] for r in alternate['log'][:first_roll + 1]])

    def test_every_ranked_lineup_can_buy_an_offered_member(self):
        comps = [c for c in tft.read('meta/comps.json')['comps'] if c['source'] == 'tftez']
        self.assertEqual(len(comps), 68)
        for comp in comps:
            with self.subTest(comp=comp['id']):
                name = comp['units'][0]
                self.state.update(level=10, shop=['-', '-', '-', name, '-'])
                action = decide(self.state, dict(self.goal, comp_id=comp['id']))
                self.assertEqual((action['op'], action['slot'], action['name']), ('buy', 4, name))
                after = project(self.state, action)
                self.assertEqual(after['pieces']['b1'], piece(name))

    def test_one_shop_does_not_erase_prior_investment(self):
        self.state.update(level=9, shop=['加里奥', '烬', '奎桑提', '卢锡安', '梅尔'])
        self.assertIn('tftez:431004', decide(self.state, {})['reason'])
        self.state['pieces'] = {'r1c1': piece('奇亚娜', 2, ['正义之手'])}
        action = decide(self.state, {})
        self.assertIn('tftez:431010', action['reason'])
        self.assertEqual((action['op'], action['slot'], action['name']), ('buy', 3, '奎桑提'))

    def test_lock_is_opt_in_and_does_not_spend(self):
        self.state.update(shop=['-', '-', '奇亚娜', '-', '-'], gold=21)
        self.assertEqual(decide(self.state, self.goal)['op'], 'stop')
        self.goal.update(lock_targets=True, max_rolls=3)
        result = run(dict(state=self.state, goal=self.goal))
        self.assertEqual([r['command']['op'] for r in result['log']], ['lock'])
        self.assertEqual((result['state']['locked'], result['state']['gold']), (True, 21))
        self.state['gold'] = 22
        self.assertEqual(decide(self.state, self.goal)['op'], 'buy')
        self.state.update(shop=['-'] * 5, locked=True, gold=40)
        self.assertEqual(decide(self.state, self.goal)['op'], 'stop')

    def test_full_bench_still_allows_upgrade_before_lock(self):
        names = ['古拉加斯', '凯南', '塔里克', '布隆', '凯隐', '吉格斯', '佐伊', '奥拉夫', '纳尔']
        self.state['pieces'] = {f'b{i}': piece(n) for i, n in enumerate(names, 1)}
        self.state['pieces']['r1c4'] = piece('古拉加斯')
        self.state['shop'] = ['奇亚娜', '-', '古拉加斯', '-', '-']
        action = decide(self.state, dict(self.goal, lock_targets=True))
        self.assertEqual((action['op'], action['slot']), ('buy', 3))
        self.assertEqual(project(self.state, action)['pieces']['r1c4'], piece('古拉加斯', 2))

    def test_higher_star_copy_can_replace_ungeared_unit(self):
        self.state['pieces'] = {'r1c4': piece('奇亚娜'), 'b1': piece('奇亚娜', 2)}
        action = decide(self.state, self.goal)
        self.assertEqual((action['op'], action['src'], action['dst']), ('swap', 'b1', 'r1c4'))
        self.assertEqual(decide(project(self.state, action), self.goal)['op'], 'stop')
        self.state['pieces']['r1c4']['gear'] = ['正义之手']
        self.assertEqual(decide(self.state, self.goal)['op'], 'stop')

    def test_finish_recipe_before_filling_last_slot(self):
        self.state.update(pieces={'r1c1': piece('奇亚娜', 2, ['正义之手', '女神之泪'])},
                          items=['夜之锋刃', '拳套'])
        result = run(dict(state=self.state, goal=self.goal))
        self.assertEqual([r['command']['item'] for r in result['log']], ['拳套', '夜之锋刃'])
        self.assertEqual(result['state']['pieces']['r1c1']['gear'], ['正义之手', '正义之手', '夜之锋刃'])
        self.state['items'] = ['夜之锋刃']
        self.assertEqual(decide(self.state, self.goal)['op'], 'stop')

    def test_align_exact_lineup_and_avoid_loops(self):
        case = example()
        case['goal']['align_board'] = True
        result = run(case)
        self.assertEqual((result['status'], len(result['log']), result['state']['gold']),
                         ('stopped', 16, 22))
        board = result['state']['pieces']
        self.assertEqual({k: p['name'] for k, p in board.items()},
                         {'r1c1': '奇亚娜', 'r1c2': '古拉加斯', 'r1c7': '奎桑提',
                          'r2c7': '凯南', 'r3c1': '伊芙琳', 'r3c7': '艾克'})
        board['r1c1'], board['r2c7'] = board['r2c7'], board['r1c1']
        goal = dict(self.goal, align_board=True)
        self.assertEqual(decide(result['state'], self.goal)['op'], 'stop')
        action = decide(result['state'], goal)
        self.assertEqual(action['op'], 'swap')
        self.assertEqual(decide(project(result['state'], action), goal)['op'], 'stop')
        del board['r3c7']
        self.assertEqual(decide(result['state'], goal)['op'], 'stop')

    def test_choice_matches_only_priority_for_current_phase(self):
        for phase, offers, preferred in (
            ('augment', ['专属定制', '好事成双'], ['成吨的属性', '好事成双', '专属定制']),
            ('armory', ['锁子甲', '巨人腰带'], ['巨人腰带', '锁子甲']),
            ('carousel', ['古拉加斯', '凯南'], ['凯南', '古拉加斯']),
        ):
            with self.subTest(phase=phase):
                self.state.update(phase=phase, offers=offers)
                self.assertEqual(decide(self.state, self.goal)['op'], 'stop')
                goal = dict(self.goal, choice_priority={phase: preferred})
                action = decide(self.state, goal)
                self.assertEqual((action['op'], action['slot'], action['name']), ('choose', 2, offers[1]))
                self.assertEqual(project(self.state, action)['chosen'], [offers[1]])
                self.assertEqual(decide(dict(self.state, stale=True), goal)['op'], 'stop')

    def test_choice_ambiguity_and_unavailable_target_stop(self):
        self.state.update(phase='augment', offers=['盲盒', '好事成双'])
        goal = dict(self.goal, choice_priority={'augment': ['盲盒', '好事成双']})
        self.assertEqual(decide(self.state, goal)['op'], 'stop')
        self.state['offers'] = ['好事成双', '好事成双']
        self.assertEqual(decide(self.state, goal)['op'], 'stop')
        self.state['offers'] = ['专属定制']
        self.assertEqual(decide(self.state, goal)['op'], 'stop')
        names = ['古拉加斯', '莉莉娅', '塔里克', '布隆', '凯隐', '吉格斯', '佐伊', '奥拉夫', '纳尔']
        self.state.update(phase='carousel', offers=['凯南'],
                          pieces={f'b{i}': piece(n) for i, n in enumerate(names, 1)})
        self.assertEqual(decide(self.state, dict(choice_priority={'carousel': ['凯南']}))['op'], 'stop')

    def test_bad_preferences_are_rejected_before_spending(self):
        self.state['shop'][0] = '奇亚娜'
        for option in (dict(lock_targets=1), dict(align_board='true'), dict(choice_priority=None),
                       dict(choice_priority={'armory': ['凯南']}), dict(choice_priority={'unknown': []}),
                       dict(choice_priority={'augment': ['好事成双', '好事成双']})):
            with self.subTest(option=option), self.assertRaises(ValueError):
                decide(self.state, dict(self.goal, **option))


if __name__ == '__main__':
    unittest.main()
