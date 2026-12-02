"""Real Qt clicks through the icon palette into the image editor draft.

No Stockfish or C referee is needed. Run through run_piece_palette_tests.py.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from board_widget import PIECE_SYMBOLS
from image_import import UNKNOWN
from image_import_dialog import ImageImportDialog
from piece_palette import PiecePalette

APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


class PiecePaletteTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name)/'board.png'
        image = QImage(256, 256, QImage.Format.Format_RGB32)
        image.fill(QColor('#EEEED2'))
        self.assertTrue(image.save(str(self.path)))
        self.dialog = ImageImportDialog(self.path)
        self.dialog.show()
        APP.processEvents()
        self.palette = self.dialog.palette

    def tearDown(self):
        self.dialog.force_close()
        self.dialog.deleteLater()
        APP.processEvents()
        self.directory.cleanup()

    def choose(self, piece):
        QTest.mouseClick(self.palette.buttons[piece], Qt.MouseButton.LeftButton)

    def place(self, square):
        board = self.dialog.board
        left, top, size = board._board_geometry()
        for row in range(8):
            for column in range(8):
                if board._square_name(row, column) == square:
                    point = QPointF(left+(column+.5)*size, top+(row+.5)*size)
                    QTest.mouseClick(board, Qt.MouseButton.LeftButton, pos=point.toPoint())
                    return
        self.fail('No square '+square)

    def test_each_piece_icon_places_correct_colour_and_type(self):
        for piece in 'KQRBNPkqrbnp':
            with self.subTest(piece=piece):
                self.choose(piece)
                self.place('d4')
                self.assertEqual(self.dialog.draft.cells['d4'], piece)
                self.assertEqual(self.palette.currentData(), piece)
                self.assertEqual(sum(b.isChecked() for b in self.palette.buttons.values()), 1)

    def test_default_erase_and_unknown_tools_are_distinct(self):
        self.assertIsNone(self.palette.currentData())
        self.assertTrue(self.palette.erase_button.isChecked())
        self.choose('Q'); self.place('a1')
        self.choose(None); self.place('a1')
        self.assertIsNone(self.dialog.draft.cells['a1'])
        self.choose(UNKNOWN); self.place('a1')
        self.assertEqual(self.dialog.draft.cells['a1'], UNKNOWN)
        self.assertEqual(self.dialog.draft.cells['b1'], UNKNOWN)

    def test_brush_persists_across_multiple_square_clicks(self):
        self.choose('P')
        self.place('a2'); self.place('b2'); self.place('c2')
        self.assertTrue(all(self.dialog.draft.cells[square]=='P' for square in ('a2','b2','c2')))
        self.assertTrue(self.palette.buttons['P'].isChecked())
        self.choose('P')
        self.assertTrue(self.palette.buttons['P'].isChecked())
        self.assertEqual(sum(b.isChecked() for b in self.palette.buttons.values()), 1)

    def test_choosing_brush_does_not_edit_or_clear_review_but_placement_does(self):
        before = self.dialog.draft.cells.copy()
        self.dialog.reviewed.setChecked(True)
        self.choose('N')
        self.assertEqual(self.dialog.draft.cells, before)
        self.assertTrue(self.dialog.reviewed.isChecked())
        self.place('e4')
        self.assertFalse(self.dialog.reviewed.isChecked())
        self.assertEqual(self.dialog.draft.cells['e4'], 'N')

    def test_flipped_editor_uses_canonical_square_names(self):
        self.dialog.orientation.setCurrentIndex(2)
        self.assertTrue(self.dialog.board._flipped)
        self.choose('p'); self.place('h8')
        self.assertEqual(self.dialog.draft.cells['h8'], 'p')
        self.assertEqual(self.dialog.draft.cells['a1'], UNKNOWN)

    def test_validation_disables_all_icon_tools_and_reenables_them(self):
        self.dialog.begin_validation()
        before = self.palette.currentData()
        self.choose('Q')
        self.assertEqual(self.palette.currentData(), before)
        self.assertTrue(all(not button.isEnabled() for button in self.palette.buttons.values()))
        self.dialog.validation_failed('Test rejection')
        self.choose('Q'); self.place('e4')
        self.assertEqual(self.dialog.draft.cells['e4'], 'Q')

    def test_keyboard_activation_and_legacy_selection_api(self):
        button = self.palette.buttons['N']
        button.setFocus()
        QTest.keyClick(button, Qt.Key.Key_Space)
        self.assertEqual(self.palette.currentData(), 'N')
        self.palette.setCurrentIndex(self.palette.findData('q'))
        self.place('b7')
        self.assertEqual(self.dialog.draft.cells['b7'], 'q')
        self.assertTrue(self.palette.buttons['q'].isChecked())
        self.palette.setCurrentIndex(0)
        self.assertIsNone(self.palette.currentData())

    def test_icons_have_accessible_names_and_bundled_artwork(self):
        for piece in 'KQRBNPkqrbnp':
            button = self.palette.buttons[piece]
            self.assertTrue(button.accessibleName())
            self.assertTrue(button.toolTip())
            self.assertFalse(button.icon().isNull())

    def test_missing_artwork_falls_back_to_board_symbols(self):
        with patch('piece_palette.piece_icon', return_value=QIcon()):
            palette = PiecePalette()
        try:
            for piece in 'KQRBNPkqrbnp':
                self.assertEqual(palette.buttons[piece].text(), PIECE_SYMBOLS[piece])
                self.assertEqual(palette.buttons[piece].toolButtonStyle(), Qt.ToolButtonStyle.ToolButtonTextOnly)
        finally:
            palette.deleteLater()

    def test_two_d_workflow_inherits_icon_palette_and_manual_edits(self):
        from image_recognition_setup import find_recognition_root
        root = find_recognition_root()
        self.assertIsNotNone(root)
        import sys
        sys.path.insert(0, str(root))
        from lichess_2d.workflow_dialog import ImageImportDialog2D
        dialog = ImageImportDialog2D(self.path, vision_path=root,
                                    preferences_path=Path(self.directory.name)/'preferences.json')
        try:
            self.assertIsInstance(dialog.palette, PiecePalette)
            dialog.show()
            QTest.mouseClick(dialog.palette.buttons['B'], Qt.MouseButton.LeftButton)
            dialog._edit_square('c4')
            self.assertEqual(dialog.draft.cells['c4'], 'B')
            self.assertTrue(dialog._manual_mode)
        finally:
            dialog.force_close()
            dialog.deleteLater()
            APP.processEvents()


if __name__ == '__main__':
    unittest.main()
