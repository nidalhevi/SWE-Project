"""Clickable piece brushes for the image-position editor.

Uses the project's existing Cburnett PNG artwork when available, with the same
Unicode chess symbols as the board as a fallback. Selecting a brush never edits
squares by itself. The original palette's small data/index API stays available
for existing editor integrations and tests; this widget contains no dropdown.
"""
from pathlib import Path
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget,
)
from board_widget import PIECE_SYMBOLS
from image_import import UNKNOWN

# Retain the previous palette's data indexes (0 = erase, 1 = White pawn, ...).
# Display order is independent: King, Queen, Rook, Bishop, Knight, Pawn.
CHOICES = (None, *'PNBRQKpnbrqk', UNKNOWN)
NAMES = {'K': 'king', 'Q': 'queen', 'R': 'rook', 'B': 'bishop', 'N': 'knight', 'P': 'pawn'}


def brush_name(piece):
    if piece is None:
        return 'Erase'
    if piece == UNKNOWN:
        return 'Unknown'
    return ('White ' if piece.isupper() else 'Black ') + NAMES[piece.upper()]


def piece_icon(piece):
    """Resolve existing artwork by absolute path, independent of the cwd."""
    root = Path(__file__).resolve().parent.parent / '2d_recognition'
    filename = ('w' if piece.isupper() else 'b') + piece.upper() + '.png'
    for folder in (root/'lichess_2d/assets/cburnett', root/'chess_app/lichess_2d/assets/cburnett'):
        path = folder/filename
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


class PiecePalette(QWidget):
    selection_changed = Signal(object)  # Piece code, None for erase, '?' for unknown.

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('piece_palette')
        self.setAccessibleName('Piece placement tools')
        self._current_index = 0
        self.buttons = {}  # Piece code -> button, also None and UNKNOWN.
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(4)
        for row, (label, codes) in enumerate((('White', 'KQRBNP'), ('Black', 'kqrbnp'))):
            grid.addWidget(QLabel(label, self), row, 0)
            for column, code in enumerate(codes, 1):
                button = self._button(code)
                button.setObjectName('piece_' + brush_name(code).lower().replace(' ', '_'))
                button.setFixedSize(42, 42)
                button.setIconSize(QSize(34, 34))
                button.setText(PIECE_SYMBOLS[code])
                icon = piece_icon(code)
                if icon.isNull():
                    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
                    font = button.font()
                    font.setPixelSize(30)
                    button.setFont(font)
                else:
                    button.setIcon(icon)
                    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                grid.addWidget(button, row, column)
        grid.setColumnStretch(7, 1)
        layout.addLayout(grid)
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 0, 0, 0)
        self.erase_button = self._button(None)
        self.erase_button.setObjectName('piece_erase')
        self.erase_button.setText('× Erase')
        self.erase_button.setToolTip('Erase: click a square to mark it empty')
        self.unknown_button = self._button(UNKNOWN)
        self.unknown_button.setObjectName('piece_unknown')
        self.unknown_button.setText('? Unknown')
        self.unknown_button.setToolTip('Unknown: click a square to mark it as needing review')
        tools.addWidget(self.erase_button)
        tools.addWidget(self.unknown_button)
        self.selection_label = QLabel(self)
        self.selection_label.setWordWrap(True)
        tools.addWidget(self.selection_label, 1)
        layout.addLayout(tools)
        # All brushes share one exclusive group, including erase/unknown tools.
        self.group.idClicked.connect(self.setCurrentIndex)
        self.setStyleSheet('''
            QToolButton {
                background-color: #EEEED2;
                color: #171717;
                border: 1px solid #777777;
                border-radius: 4px;
                padding: 2px;
            }
            QToolButton:hover { border: 2px solid #B47ACC; }
            QToolButton:checked {
                background-color: #DDBBEA;
                border: 2px solid #9656AF;
            }
            QToolButton:focus { border: 2px solid #70408B; }
            QToolButton:disabled { color: #888888; background-color: #BBBBBB; }
        ''')
        self.setCurrentIndex(0)

    def _button(self, piece):
        button = QToolButton(self)
        button.setCheckable(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setAccessibleName(brush_name(piece))
        button.setToolTip(brush_name(piece) + ': click squares to place')
        self.group.addButton(button, CHOICES.index(piece))
        self.buttons[piece] = button
        return button

    def currentData(self):
        return CHOICES[self._current_index]

    def currentText(self):
        return brush_name(self.currentData())

    def currentIndex(self):
        return self._current_index

    def findData(self, value):
        try:
            return CHOICES.index(value)
        except ValueError:
            return -1

    def setCurrentIndex(self, index):
        if type(index) is not int or not 0 <= index < len(CHOICES):
            return
        changed = self._current_index != index
        self._current_index = index
        piece = self.currentData()
        self.buttons[piece].setChecked(True)
        self.selection_label.setText('Selected: ' + brush_name(piece))
        if changed:
            self.selection_changed.emit(piece)
