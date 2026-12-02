"""Move editing and MultiPV regressions: pure Python plus real C PGN replay."""
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from engine_protocol import SearchRequest, parse_info
from game_tree import GameTree
from models import AnalysisResult, Move, PositionSnapshot, STARTING_FEN
from pgn_service import export_pgn, parse_pgn_text, validate_game
from tests_stage6.test_pgn_referee import RefereeDriver
from tests_stage7.test_engine_protocol import Harness

START = PositionSnapshot(STARTING_FEN)


def sample_tree():
    tree = GameTree(START, {'Result': '1-0'})
    a = tree.add_child(0, Move.from_uci('e2e4'), START)
    b = tree.add_child(a.node_id, Move.from_uci('e7e5'), START)
    c = tree.add_child(b.node_id, Move.from_uci('g1f3'), START)
    side = tree.add_child(a.node_id, Move.from_uci('c7c5'), START)
    tail = tree.add_child(side.node_id, Move.from_uci('g1f3'), START)
    nested = tree.add_child(side.node_id, Move.from_uci('b1c3'), START)
    return tree, a, b, c, side, tail, nested


class MoveEditingCoreTests(unittest.TestCase):
    def test_delete_all_descendants_only_and_clean_their_annotations(self):
        tree, a, b, c, side, tail, nested = sample_tree()
        tree.annotate(side.node_id, comment='Delete me')
        tree.annotate(tail.node_id, comment='Delete me too')
        tree.annotate(b.node_id, comment='Keep me', nags=(1,))
        self.assertEqual(tree.delete_subtree(side.node_id), {side.node_id, tail.node_id, nested.node_id})
        self.assertEqual(tree.node(a.node_id).children, (b.node_id,))
        self.assertEqual(tree.annotations(b.node_id).comment, 'Keep me')
        self.assertNotIn(side.node_id, tree._annotations)
        self.assertEqual(tree.headers['Result'], '1-0')

    def test_delete_current_branch_selects_parent_and_repairs_next(self):
        tree, a, b, c, side, tail, nested = sample_tree()
        tree.select(nested.node_id)
        tree.delete_subtree(side.node_id)
        self.assertEqual(tree.current.node_id, a.node_id)
        self.assertEqual(tree.next_id(), b.node_id)

    def test_delete_other_branch_preserves_selection(self):
        tree, a, b, c, side, tail, nested = sample_tree()
        tree.select(c.node_id)
        tree.delete_subtree(side.node_id)
        self.assertEqual(tree.current.node_id, c.node_id)

    def test_delete_mainline_resets_result_and_keeps_other_line(self):
        tree, a, b, c, side, tail, nested = sample_tree()
        tree.delete_subtree(b.node_id)
        self.assertEqual(tree.headers['Result'], '*')
        self.assertEqual(tree.node(a.node_id).children, (side.node_id,))
        self.assertEqual([n.node_id for n in tree.mainline()], [a.node_id, side.node_id, tail.node_id])

    def test_new_moves_never_reuse_surviving_or_deleted_ids(self):
        tree, a, b, c, side, tail, nested = sample_tree()
        old_ids = {n.node_id for n in tree.iter_nodes()}
        tree.delete_subtree(b.node_id)
        new = tree.add_child(a.node_id, Move.from_uci('e7e6'), START)
        self.assertGreater(new.node_id, max(old_ids))
        self.assertEqual(tree.node(side.node_id).move, side.move)
        self.assertEqual(len({n.node_id for n in tree.iter_nodes()}), len(tree))

    def test_promote_nested_route_preserves_old_mainline_annotations_selection(self):
        tree, a, b, c, side, tail, nested = sample_tree()
        before = {n.node_id for n in tree.iter_nodes()}
        tree.select(c.node_id)
        tree.annotate(side.node_id, comment='Retained')
        self.assertTrue(tree.promote_to_mainline(nested.node_id))
        self.assertEqual([n.node_id for n in tree.mainline()], [a.node_id, side.node_id, nested.node_id])
        self.assertEqual(tree.node(a.node_id).children, (side.node_id, b.node_id))
        self.assertEqual(tree.node(side.node_id).children, (nested.node_id, tail.node_id))
        self.assertEqual(tree.current.node_id, c.node_id)
        self.assertEqual(tree.annotations(side.node_id).comment, 'Retained')
        self.assertEqual({n.node_id for n in tree.iter_nodes()}, before)
        self.assertEqual(tree.headers['Result'], '*')
        tree.select(0)
        self.assertEqual(tree.last_id(), nested.node_id)

    def test_invalid_edits_leave_tree_unchanged(self):
        tree, *_ = sample_tree()
        before = list(tree.iter_nodes())
        with self.assertRaises(ValueError):
            tree.delete_subtree(0)
        with self.assertRaises(KeyError):
            tree.delete_subtree(999)
        self.assertFalse(tree.promote_to_mainline(0))
        self.assertEqual(before, list(tree.iter_nodes()))

    def test_deep_deletion_is_iterative(self):
        tree = GameTree(START)
        parent = 0
        for _ in range(1500):
            parent = tree.add_child(parent, Move.from_uci('g1f3'), START).node_id
        tree.select(parent)
        self.assertEqual(len(tree.delete_subtree(1)), 1500)
        self.assertEqual(tree.current.node_id, 0)
        self.assertEqual(len(tree), 1)

    def test_pgn_roundtrip_after_promotion_and_deletion(self):
        referee = RefereeDriver()
        try:
            def imported(text):
                flow = validate_game(parse_pgn_text(text)[0])
                try:
                    request = next(flow)
                    while True:
                        request = flow.send(referee.request(request))
                except StopIteration as done:
                    return done.value
            tree = imported('1. e4 e5 (1... c5 {Sicilian} 2. Nf3 (2. Nc3)) 2. Nf3 *')
            side = next(n for n in tree.iter_nodes() if n.move and n.move.uci == 'c7c5')
            tree.promote_to_mainline(side.children[0])
            reread = imported(export_pgn(tree))
            self.assertEqual([n.move.uci for n in reread.mainline()], ['e2e4', 'c7c5', 'g1f3'])
            self.assertEqual(len(reread), len(tree))
            old = next(n for n in tree.iter_nodes() if n.move and n.move.uci == 'e7e5')
            tree.delete_subtree(old.node_id)
            final = imported(export_pgn(tree))
            self.assertEqual(len(final), len(tree))
            self.assertFalse(any(n.move and n.move.uci == 'e7e5' for n in final.iter_nodes()))
            self.assertIn('Sicilian', export_pgn(final))
        finally:
            referee.close()


class MultiPVCoreTests(unittest.TestCase):
    def request(self, position=START):
        return SearchRequest(1, position, START, (), 100, 0, multipv=3)

    def test_secondary_line_keeps_rank_score_and_pv(self):
        result = parse_info('info depth 12 multipv 2 score cp 17 pv d2d4 d7d5', self.request())
        self.assertEqual((result.multipv, result.depth, result.score_cp), (2, 12, 17))
        self.assertEqual(result.best_move.uci, 'd2d4')

    def test_black_secondary_scores_and_mate_use_white_perspective(self):
        black = replace(START, fen=START.fen.replace(' w ', ' b '))
        result = parse_info('info depth 8 multipv 3 score cp 35 pv e7e5', self.request(black))
        self.assertEqual(result.score_cp, -35)
        result = parse_info('info depth 8 multipv 2 score mate 3 pv e7e5', self.request(black))
        self.assertEqual(result.mate_in, -3)

    def test_bad_ranks_and_bound_secondary_lines_are_ignored(self):
        for prefix in ('multipv 0', 'multipv 4', 'multipv -1', 'multipv nope'):
            self.assertIsNone(parse_info('info depth 8 '+prefix+' score cp 10 pv e2e4', self.request()))
        self.assertIsNone(parse_info('info depth 8 multipv 2 score cp 10 lowerbound pv d2d4', self.request()))

    def test_count_change_stops_and_waits_before_changing_option(self):
        h = Harness(); h.boot(); h.search()
        ident = h.session.analyse(START, START, movetime_ms=100, multipv=3)
        self.assertEqual(h.commands[-1], 'stop')
        self.assertNotIn('setoption name MultiPV value 3', h.commands)
        h.session.line('bestmove e2e4'); h.session.line('readyok')
        self.assertEqual(h.commands[-2:], ['setoption name MultiPV value 3', 'isready'])
        self.assertEqual(h.session.state, 'newgame_ready')
        h.session.line('readyok')
        self.assertEqual(h.commands[-1], 'go movetime 100')
        h.session.line('info depth 8 multipv 2 score cp 15 pv d2d4')
        self.assertEqual(h.results[-1].request_id, ident)

    def test_latest_count_wins_while_stopping(self):
        h = Harness(); h.boot(); h.search()
        h.session.analyse(START, START, multipv=5)
        h.session.analyse(START, START, multipv=2)
        h.session.line('bestmove e2e4'); h.session.line('readyok'); h.session.line('readyok')
        self.assertIn('setoption name MultiPV value 2', h.commands)
        self.assertNotIn('setoption name MultiPV value 5', h.commands)

    def test_secondary_result_does_not_replace_primary_at_bestmove(self):
        h = Harness(); h.boot()
        ident = h.session.analyse(START, START, multipv=3); h.session.line('readyok')
        h.session.line('info depth 8 multipv 1 score cp 40 pv e2e4 e7e5')
        h.session.line('info depth 8 multipv 2 score cp 20 pv d2d4 d7d5')
        count = len(h.results)
        h.session.line('bestmove e2e4')
        self.assertEqual(len(h.results), count)
        self.assertEqual(h.completed, [ident])
        self.assertEqual(h.results[0].score_cp, 40)

    def test_secondary_score_not_attached_to_fallback_primary(self):
        h = Harness(); h.boot(); h.session.analyse(START, START, multipv=3); h.session.line('readyok')
        h.session.line('info depth 8 multipv 2 score cp 20 pv d2d4')
        h.session.line('bestmove e2e4')
        self.assertEqual(h.results[-1].multipv, 1)
        self.assertIsNone(h.results[-1].score_cp)
        self.assertEqual(h.results[-1].best_move.uci, 'e2e4')

    def test_cancel_ignores_all_ranks(self):
        h = Harness(); h.boot(); h.session.analyse(START, START, multipv=3); h.session.line('readyok')
        h.session.cancel()
        for rank in range(1, 4):
            h.session.line(f'info depth 99 multipv {rank} score cp 999 pv e2e4')
        h.session.line('bestmove e2e4')
        self.assertEqual(h.results, [])
        self.assertEqual(h.completed, [])

    def test_actual_multipv_process_through_uci_session(self):
        from engine_protocol import UciSession
        process = subprocess.Popen([sys.executable, str(Path(__file__).with_name('workflow_fake_uci.py'))],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True)
        guard = threading.Timer(10, process.kill)
        guard.start()
        results, done, errors = [], [], []
        def send(command):
            process.stdin.write(command + '\n')
            process.stdin.flush()
        session = UciSession(send=send, result=results.append, ready=lambda: None,
                             finished=done.append, error=errors.append,
                             state_changed=lambda state, timeout: None)
        def pump_until(predicate):
            while not predicate():
                line = process.stdout.readline()
                self.assertTrue(line, 'UCI test process ended before completing the search')
                session.line(line.strip())
        try:
            session.boot()
            pump_until(lambda: session.state == 'idle')
            ident = session.analyse(START, START, movetime_ms=100, multipv=3)
            pump_until(lambda: done)
            latest = {result.multipv: result for result in results}
            self.assertEqual(sorted(latest), [1, 2, 3])
            self.assertEqual([latest[i].score_cp for i in (1, 2, 3)], [34, 24, 14])
            self.assertEqual(done, [ident])
            self.assertEqual(errors, [])
        finally:
            guard.cancel()
            if process.poll() is None:
                process.stdin.write('quit\n'); process.stdin.flush()
            try:
                process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill(); process.communicate()

    def test_invalid_counts_and_ranks_are_rejected(self):
        h = Harness(); h.boot()
        for count in (True, 0, 6, 2.5):
            with self.assertRaises(ValueError):
                h.session.analyse(START, START, multipv=count)
            with self.assertRaises(ValueError):
                AnalysisResult(1, START, 2, multipv=count)
        self.assertFalse(any(c.startswith('go ') for c in h.commands))


if __name__ == '__main__':
    unittest.main()
