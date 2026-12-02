"""Offscreen Qt + real C referee + deterministic UCI process integration tests."""
from pathlib import Path
import sys
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLineEdit
from models import AnalysisResult, Move, STARTING_FEN
from notation import NotationService
from pgn_service import parse_pgn_text
from tests.gui_support import WindowCase
import tests_stage4.test_gui as stage4

SAMPLE = '1. e4 e5 (1... c5 2. Nf3 (2. Nc3)) 2. Nf3 Nc6 *'
FAKE = str(Path(__file__).with_name('workflow_fake_uci.py'))


class WorkflowGuiTests(WindowCase):
    def study(self):
        self.controller.import_game(parse_pgn_text(SAMPLE)[0])
        self.ready()
        return self.controller.tree

    def node(self, uci):
        return next(n for n in self.controller.tree.iter_nodes() if n.move and n.move.uci == uci)

    def context_action(self, node_id, name):
        item = self.window._node_items[node_id]
        self.window.moves_tree.scrollToItem(item)
        point = self.window.moves_tree.visualItemRect(item).center()
        self.window._moves_context_menu(point)
        menu = self.window._move_menu
        action = next(a for a in menu.actions() if a.objectName() == name)
        return menu, action

    def test_right_click_does_not_start_navigation(self):
        tree = self.study()
        item = self.window._node_items[self.node('c7c5').node_id]
        point = self.window.moves_tree.visualItemRect(item).center()
        QTest.mouseClick(self.window.moves_tree.viewport(), Qt.MouseButton.RightButton, pos=point)
        self.assertEqual(tree.current.node_id, 0)
        self.assertTrue(self.controller.can_load)
        # QTest/offscreen need not synthesize the OS context-menu event.
        menu, action = self.context_action(self.node('c7c5').node_id, 'promote_line_action')
        self.assertTrue(action.isEnabled())
        menu.close()

    def test_delete_displayed_subtree_commits_after_parent_replay(self):
        tree = self.study()
        side = self.node('c7c5')
        self.controller.go_to(side.children[0]); self.ready()
        menu, action = self.context_action(side.node_id, 'delete_move_action')
        action.trigger(); menu.close()
        self.assertIn(side.node_id, tree.subtree_ids(0))  # Replay has not committed yet.
        self.ready()
        self.assertNotIn(side.node_id, tree.subtree_ids(0))
        self.assertEqual(tree.current.node_id, side.parent_id)
        self.assertEqual(self.controller.position.fen, tree.current.position.fen)
        self.play('e7e6')  # Referee history and legal moves remain usable.

    def test_delete_other_branch_preserves_display_and_chapter(self):
        tree = self.study()
        self.controller.go_to(self.node('b8c6').node_id); self.ready()
        before = self.controller.position.fen
        chapter = self.controller.study.active.chapter_id
        menu, action = self.context_action(self.node('c7c5').node_id, 'delete_move_action')
        action.trigger(); menu.close(); self.ready()
        self.assertEqual(self.controller.position.fen, before)
        self.assertEqual(self.controller.study.active.chapter_id, chapter)
        self.assertFalse(any(n.move and n.move.uci == 'c7c5' for n in tree.iter_nodes()))

    def test_promote_nested_sideline_via_context_menu(self):
        tree = self.study()
        before = len(tree)
        nested = self.node('b1c3')
        menu, action = self.context_action(nested.node_id, 'promote_line_action')
        action.trigger(); menu.close()
        self.assertEqual([n.move.uci for n in tree.mainline()], ['e2e4', 'c7c5', 'b1c3'])
        self.assertEqual(len(tree), before)
        self.assertEqual(tree.current.node_id, 0)
        menu, action = self.context_action(nested.node_id, 'promote_line_action')
        self.assertFalse(action.isEnabled())
        menu.close()

    def test_arrow_mapping_from_move_tree(self):
        tree = self.study()
        for key, expected in ((Qt.Key.Key_Right, 'e2e4'), (Qt.Key.Key_Right, 'e7e5'),
                              (Qt.Key.Key_Left, 'e2e4'), (Qt.Key.Key_Down, 'b8c6')):
            QTest.keyClick(self.window.moves_tree, key); self.ready()
            self.assertEqual(tree.current.move.uci, expected)
        QTest.keyClick(self.window.moves_tree, Qt.Key.Key_Up); self.ready()
        self.assertEqual(tree.current.node_id, 0)

    def test_arrows_from_board_and_input_fields_keep_their_roles(self):
        tree = self.study()
        QTest.keyClick(self.window.board, Qt.Key.Key_Right); self.ready()
        self.assertEqual(tree.current.move.uci, 'e2e4')
        before = tree.current.node_id
        old_time = self.window.analysis_time.value()
        QTest.keyClick(self.window.analysis_time, Qt.Key.Key_Up)
        self.assertGreater(self.window.analysis_time.value(), old_time)
        self.assertEqual(tree.current.node_id, before)
        editor = QLineEdit('abc', self.window)
        editor.show(); editor.setCursorPosition(2)
        QTest.keyClick(editor, Qt.Key.Key_Left)
        self.assertEqual(editor.cursorPosition(), 1)
        self.assertEqual(tree.current.node_id, before)
        editor.deleteLater()

    def test_modal_dialog_arrows_do_not_navigate_main_board(self):
        tree = self.study()
        dialog = QDialog(self.window); dialog.setModal(True); dialog.open()
        QTest.keyClick(dialog, Qt.Key.Key_Right)
        self.assertEqual(tree.current.node_id, 0)
        dialog.reject(); dialog.deleteLater()

    def test_editing_one_chapter_keeps_other_chapter_moves(self):
        games = parse_pgn_text('[Event "One"]\n1. e4 e5 *\n\n[Event "Two"]\n1. d4 d5 *')
        self.controller.open_study(games); self.ready()
        first = self.controller.tree
        self.controller.next_chapter(); self.ready()
        second = self.controller.tree
        second_count = len(second)
        self.controller.previous_chapter(); self.ready()
        self.assertIs(self.controller.tree, first)
        self.controller.delete_move(first.root.children[0]); self.ready()
        self.assertEqual(len(first), 1)
        self.controller.next_chapter(); self.ready()
        self.assertIs(self.controller.tree, second)
        self.assertEqual(len(second), second_count)

    def test_actual_multipv_process_shows_ranked_san_lines_and_count_changes(self):
        self.window._start_engine(sys.executable, [FAKE])
        stage4.wait_until(lambda: self.window.engine_status.text() == 'Analysis complete')
        view = self.window.analysis_lines_view
        stage4.wait_until(lambda: view.topLevelItemCount() == 3 and
                          all('1.' in view.topLevelItem(i).text(3) for i in range(3)))
        self.assertEqual([view.topLevelItem(i).text(0) for i in range(3)], ['1', '2', '3'])
        self.assertEqual([view.topLevelItem(i).text(1) for i in range(3)], ['+0.34', '+0.24', '+0.14'])
        self.assertEqual(self.window.best_move_label.text(), 'Best move: e4')
        self.window.analysis_lines.setValue(5)
        stage4.wait_until(lambda: view.topLevelItemCount() == 5)
        self.window.analysis_lines.setValue(1)
        stage4.wait_until(lambda: view.topLevelItemCount() == 1 and self.window.pv_view.toPlainText() == '1. e4 e5')
        self.assertFalse(view.isVisible())
        self.assertTrue(self.window.pv_view.isVisible())

    def test_secondary_line_never_overwrites_primary_and_stale_lines_are_dropped(self):
        old = self.add_analysis()
        self.engine.publish(old, 'e2e4', 40, finish=False)
        self.engine.result_ready.emit(AnalysisResult(old.request_id, old.position, 12, score_cp=20,
            principal_variation=(Move.from_uci('d2d4'),), multipv=2))
        self.assertEqual(self.window.evaluation_label.text(), 'Evaluation: +0.40')
        self.assertEqual(self.window.analysis_lines_view.topLevelItemCount(), 2)
        self.play('e2e4')
        self.engine.result_ready.emit(AnalysisResult(old.request_id, old.position, 99, score_cp=999,
            principal_variation=(Move.from_uci('g1f3'),), multipv=3))
        self.assertEqual(self.window.analysis_lines_view.topLevelItemCount(), 0)

    def test_older_depth_for_same_rank_is_ignored(self):
        req = self.add_analysis()
        for depth, cp in ((12, 20), (3, 999)):
            self.engine.result_ready.emit(AnalysisResult(req.request_id, req.position, depth, score_cp=cp,
                principal_variation=(Move.from_uci('d2d4'),), multipv=2))
        item = self.window.analysis_lines_view.topLevelItem(0)
        self.assertEqual((item.text(1), item.text(2)), ('+0.20', '12'))

    def test_notation_batch_converts_every_requested_line(self):
        # Use the window's separate real notation referee, not a fake SAN mapper.
        answers = []
        self.window.notation.line_ready.connect(answers.append)
        lines = [tuple(Move.from_uci(u) for u in text.split())
                 for text in ('e2e4 e7e5', 'd2d4 d7d5', 'g1f3 g8f6')]
        self.window.notation.request_lines(STARTING_FEN, lines)
        stage4.wait_until(lambda: len({line.ucis for line in answers}) == 3)
        self.assertEqual({line.sans for line in answers}, {('e4', 'e5'), ('d4', 'd5'), ('Nf3', 'Nf6')})


if __name__ == '__main__':
    import unittest
    unittest.main()
