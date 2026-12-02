"""Arrange PGN controls, move tree, board, and referee lifecycle."""
from pathlib import Path
from PySide6.QtCore import QEvent, QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QAbstractSpinBox, QDialog, QHBoxLayout, QInputDialog, QLabel, QMainWindow,
    QMessageBox, QPushButton, QVBoxLayout, QWidget, QSplitter,
    QTreeWidget, QTreeWidgetItem, QFileDialog, QPlainTextEdit, QDialogButtonBox, QSpinBox, QComboBox,
    QLineEdit, QTextEdit, QMenu,
)
from board_widget import BoardWidget
from controller import ChessController
from models import PositionSnapshot, STARTING_FEN
from referee_client import RefereeClient
from engine_client import EngineClient
from analysis_controller import AnalysisController
from engine_protocol import format_score
from notation import MAX_PLIES, NotationService, format_line
from pgn_service import PgnError, parse_pgn_text, read_pgn_file, write_pgn_file, write_pgn_text
from photo_game import pgn_text
from photo_importer import PhotoImporter
from image_import import ImageImportError
from image_recognition_setup import create_image_import_dialog as ImageImportDialog


class MoveTreeWidget(QTreeWidget):
    """Right-click targets a move without first navigating to that move."""
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, program, arguments=None, initial=None, *, engine_program=None, engine_arguments=None, analysis_ms=1000,
                 image_recognizer=None, vision_path=None):
        super().__init__()
        self.setWindowTitle('Chess Analysis — Stockfish')
        self.resize(1120, 850)
        self._program = program
        self._arguments = arguments
        self._initial = initial or PositionSnapshot(STARTING_FEN)
        self._closing = False
        self._referee_stopped = False
        self._notation_stopped = False
        self._shown_analysis = None  # (fen, ucis) of the line on display, waiting for its SAN
        self._last_analysis = None
        self._analysis_results = {}
        self._analysis_context = None
        self._san_lines = {}
        self._move_menu = None
        self._promotion_dialog = None
        self.engine = None
        self.analysis = None
        self._engine_stopped = True
        self._engine_program = engine_program
        self._engine_arguments = engine_arguments
        self._image_recognizer = image_recognizer
        self._vision_path = vision_path
        self._image_dialog = None
        self._image_pending = False
        self._photo_pending = False
        self._study_save_path = None

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        instructions = QLabel('Select a piece, then click a highlighted destination.')
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        imports = QHBoxLayout()
        self.open_pgn_button = QPushButton('Open PGN')
        self.paste_pgn_button = QPushButton('Paste PGN')
        self.save_pgn_button = QPushButton('Save current chapter')
        self.save_study_button = QPushButton('Save all chapters')
        self.import_image_button = QPushButton('Import image')
        self.photo_game_button = QPushButton('Open photo game')
        self.save_pgn_button.setToolTip('Save the current game and all its variations as one PGN game.')
        self.import_image_button.setToolTip('One picture of a board: the position on it.')
        self.photo_game_button.setToolTip('A folder with one photo of a real board per move: the whole game.')
        for button in (self.open_pgn_button, self.paste_pgn_button, self.save_pgn_button, self.save_study_button,
                       self.import_image_button, self.photo_game_button):
            imports.addWidget(button)
        imports.addStretch()
        layout.addLayout(imports)
        chapters = QHBoxLayout()
        self.previous_chapter_button = QPushButton('Previous chapter')
        self.chapter_selector = QComboBox()
        self.chapter_selector.setObjectName('chapter_selector')
        self.chapter_selector.setMinimumContentsLength(20)
        self.chapter_selector.setToolTip('Choose a PGN chapter; each keeps its selected move and variations.')
        self.next_chapter_button = QPushButton('Next chapter')
        self.chapter_counter = QLabel('Chapter —')
        chapters.addWidget(self.previous_chapter_button)
        chapters.addWidget(self.chapter_selector, 1)
        chapters.addWidget(self.next_chapter_button)
        chapters.addWidget(self.chapter_counter)
        layout.addLayout(chapters)
        self.board = BoardWidget()
        self.board.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.board.set_position(self._initial)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.board)
        sidebar = QWidget()
        sidebar.setMinimumWidth(270)
        side_layout = QVBoxLayout(sidebar)
        self.moves_tree = MoveTreeWidget()
        self.moves_tree.setHeaderLabel('Moves and variations')
        self.moves_tree.setMinimumWidth(250)
        self.moves_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.moves_tree.customContextMenuRequested.connect(self._moves_context_menu)
        side_layout.addWidget(self.moves_tree, stretch=1)
        self.game_label = QLabel('')
        self.game_label.setWordWrap(True)
        side_layout.addWidget(self.game_label)
        self.comment_view = QPlainTextEdit()
        self.comment_view.setReadOnly(True)
        self.comment_view.setPlaceholderText('Comments and annotations for the selected move')
        self.comment_view.setMaximumHeight(130)
        side_layout.addWidget(self.comment_view)
        side_layout.addWidget(QLabel('Stockfish analysis — scores from White’s perspective'))
        engine_controls = QHBoxLayout()
        self.load_engine_button = QPushButton('Load Stockfish')
        self.analysis_toggle = QPushButton('Pause analysis')
        self.analysis_toggle.setCheckable(True)
        self.analysis_toggle.setChecked(True)
        self.analysis_toggle.setEnabled(False)
        engine_controls.addWidget(self.load_engine_button)
        engine_controls.addWidget(self.analysis_toggle)
        side_layout.addLayout(engine_controls)
        time_row = QHBoxLayout()
        time_row.addWidget(QLabel('Time per position:'))
        self.analysis_time = QSpinBox()
        self.analysis_time.setRange(100, 10000)
        self.analysis_time.setSingleStep(500)
        self.analysis_time.setValue(analysis_ms)
        self.analysis_time.setSuffix(' ms')
        time_row.addWidget(self.analysis_time)
        side_layout.addLayout(time_row)
        line_row = QHBoxLayout()
        line_row.addWidget(QLabel('Analysis lines:'))
        self.analysis_lines = QSpinBox()
        self.analysis_lines.setObjectName('analysis_lines')
        self.analysis_lines.setRange(1, 5)
        self.analysis_lines.setValue(3)
        self.analysis_lines.setToolTip('Number of Stockfish candidate lines. More lines share the search time.')
        line_row.addWidget(self.analysis_lines)
        side_layout.addLayout(line_row)
        self.evaluation_label = QLabel('Evaluation: —')
        self.depth_label = QLabel('Depth: —')
        self.best_move_label = QLabel('Best move: —')
        for label in (self.evaluation_label, self.depth_label, self.best_move_label):
            side_layout.addWidget(label)
        self.pv_view = QPlainTextEdit()
        self.pv_view.setReadOnly(True)
        self.pv_view.setPlaceholderText('Suggested continuation (for example 1. e4 e5 2. Nf3)')
        self.pv_view.setMaximumHeight(85)
        side_layout.addWidget(self.pv_view)
        self.analysis_lines_view = QTreeWidget()
        self.analysis_lines_view.setObjectName('analysis_lines_view')
        self.analysis_lines_view.setHeaderLabels(['Line', 'Evaluation', 'Depth', 'Continuation'])
        self.analysis_lines_view.setRootIsDecorated(False)
        self.analysis_lines_view.setMinimumHeight(95)
        self.analysis_lines_view.setMaximumHeight(180)
        for column, width in enumerate((40, 100, 50)):
            self.analysis_lines_view.setColumnWidth(column, width)
        side_layout.addWidget(self.analysis_lines_view)
        self.pv_view.hide()
        self.engine_status = QLabel('Load a Stockfish executable to enable analysis.')
        self.engine_status.setWordWrap(True)
        side_layout.addWidget(self.engine_status)
        navigation = QHBoxLayout()
        self.first_button = QPushButton('First')
        self.previous_button = QPushButton('Previous')
        self.next_button = QPushButton('Next')
        self.last_button = QPushButton('Last')
        self.undo_button = self.previous_button  # Stage-4 compatibility.
        for button in (self.first_button, self.previous_button,
                       self.next_button, self.last_button):
            navigation.addWidget(button)
        side_layout.addLayout(navigation)
        hint = QLabel('Select a move to revisit it. Play a different move to add a variation. '
                      'Right-click a move to delete it or promote its line. '
                      'Arrows: Left/Right = previous/next; Up/Down = first/last.')
        hint.setWordWrap(True)
        side_layout.addWidget(hint)
        splitter.addWidget(sidebar)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, stretch=1)
        self._node_items = {}
        controls = QHBoxLayout()
        self.flip_button = QPushButton('Flip board')
        self.clear_button = QPushButton('Clear selection')
        self.new_button = QPushButton('New game')
        self.fen_button = QPushButton('Load FEN')
        for button in (self.flip_button, self.clear_button,
                       self.new_button, self.fen_button):
            controls.addWidget(button)
        layout.addLayout(controls)
        self.status_label = QLabel('Starting referee…')
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet('color: #D85B5B;')
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.referee = RefereeClient(self, timeout_ms=10000)
        # A second referee process only for notation: converting an engine line plays its
        # moves, which must never happen in the referee that holds the game.
        self.notation = NotationService(self)
        self.notation.line_ready.connect(self._show_notation)
        self.notation.unavailable.connect(self._notation_unavailable)
        self.notation.closed.connect(self._on_notation_closed)
        self.controller = ChessController(self.referee, self)
        # The photo reader (PyTorch, OpenCV) runs as its own process; see photo_importer.py.
        self.photos = PhotoImporter(self)
        self.photos.progress.connect(self._photo_progress)
        self.photos.finished.connect(self._photo_game_ready)
        self.photos.failed.connect(self._photo_game_failed)
        self.board.square_clicked.connect(self.controller.on_square_clicked)
        self.controller.position_changed.connect(self.board.set_position)
        self.controller.selection_changed.connect(self.board.set_selection)
        self.controller.last_move_changed.connect(self.board.set_last_move)
        self.controller.status_changed.connect(self.status_label.setText)
        self.controller.controls_changed.connect(self._update_controls)
        self.controller.tree_changed.connect(self._render_tree)
        self.controller.study_changed.connect(self._render_chapters)
        self.controller.study_export_ready.connect(self._study_export_ready)
        self.controller.study_export_failed.connect(self._study_export_failed)
        self.controller.promotion_requested.connect(self._show_promotion)
        self.controller.problem.connect(self._show_problem)
        self.controller.closed.connect(self._on_referee_closed)
        self.controller.import_failed.connect(self._show_import_error)
        self.controller.import_succeeded.connect(self._clear_import_error)
        self.controller.import_failed.connect(self._image_import_failed)
        self.controller.import_succeeded.connect(self._image_import_succeeded)
        self.controller.import_failed.connect(self._photo_import_done)
        self.controller.import_succeeded.connect(self._photo_import_done)
        self.photo_game_button.clicked.connect(self._open_photo_game)
        self.open_pgn_button.clicked.connect(self._open_pgn)
        self.paste_pgn_button.clicked.connect(self._paste_pgn)
        self.save_pgn_button.clicked.connect(self._save_pgn)
        self.save_study_button.clicked.connect(self._save_study)
        self.chapter_selector.activated.connect(self._chapter_selected)
        self.previous_chapter_button.clicked.connect(self._previous_chapter)
        self.next_chapter_button.clicked.connect(self._next_chapter)
        self.import_image_button.clicked.connect(self._open_image)
        self.flip_button.clicked.connect(self.board.flip)
        self.clear_button.clicked.connect(self.controller.clear_selection)
        self.first_button.clicked.connect(self.controller.first)
        self.previous_button.clicked.connect(self.controller.previous)
        self.next_button.clicked.connect(self.controller.next)
        self.last_button.clicked.connect(self.controller.last)
        self.moves_tree.currentItemChanged.connect(self._on_node_selected)
        self.new_button.clicked.connect(self._new_game)
        self.fen_button.clicked.connect(self._load_fen)
        self.load_engine_button.clicked.connect(self._choose_engine)
        self.analysis_toggle.clicked.connect(self._toggle_analysis)
        self.analysis_time.valueChanged.connect(self._change_analysis_time)
        self.analysis_lines.valueChanged.connect(self._change_analysis_lines)
        QApplication.instance().installEventFilter(self)
        self._update_controls()
        QTimer.singleShot(0, self._start)

    def _start(self):
        if not self._closing:
            self.controller.start(self._program, self._arguments, self._initial)
            self.notation.start(self._program, self._arguments)
            if self._engine_program is not None:
                self._start_engine(self._engine_program, self._engine_arguments)

    def _update_controls(self):
        self.board.set_interactive(self.controller.can_move)
        self.clear_button.setEnabled(self.controller.can_move)
        self.first_button.setEnabled(self.controller.can_previous)
        self.previous_button.setEnabled(self.controller.can_previous)
        self.next_button.setEnabled(self.controller.can_next)
        self.last_button.setEnabled(self.controller.can_next)
        self.moves_tree.setEnabled(self.controller.can_load)
        self.new_button.setEnabled(self.controller.can_load)
        self.fen_button.setEnabled(self.controller.can_load)
        self.flip_button.setEnabled(not self._closing)
        self.open_pgn_button.setEnabled(self.controller.can_load)
        self.paste_pgn_button.setEnabled(self.controller.can_load)
        self.save_pgn_button.setEnabled(self.controller.can_load)
        self.save_study_button.setEnabled(self.controller.can_load and self._study_save_path is None)
        self.chapter_selector.setEnabled(self.controller.can_load)
        self.previous_chapter_button.setEnabled(self.controller.can_previous_chapter)
        self.next_chapter_button.setEnabled(self.controller.can_next_chapter)
        study = self.controller.study
        if study is not None:
            with QSignalBlocker(self.chapter_selector):
                self.chapter_selector.setCurrentIndex(study.active_index)
        if not self.controller.can_load:
            # Both Stockfish and the SAN helper may still deliver old replies.
            self._show_analysis(None)
        self.import_image_button.setEnabled(self.controller.can_load and self._image_dialog is None)
        self.photo_game_button.setEnabled(not self._closing and not self.photos.busy)

    def _choose_engine(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Choose Stockfish executable', '', 'All files (*)')
        if path:
            self._start_engine(path, [])

    def _start_engine(self, program, arguments=None):
        # Engine instances start once. Restart the app to select another binary.
        if self.engine is not None or self._closing:
            return
        self._engine_stopped = False
        self.load_engine_button.setEnabled(False)
        self.engine = EngineClient(self)
        self.analysis = AnalysisController(self.controller, self.engine, self,
                                           movetime_ms=self.analysis_time.value(),
                                           multipv=self.analysis_lines.value())
        self.analysis.result_changed.connect(self._show_analysis)
        self.analysis.lines_changed.connect(self._show_analysis_lines)
        self.analysis.message_changed.connect(self.engine_status.setText)
        self.engine.ready.connect(self._analysis_ready)
        self.engine.error.connect(self._analysis_error)
        self.engine.closed.connect(self._on_engine_closed)
        self.engine_status.setText('Starting Stockfish…')
        self.engine.start(program, arguments)

    def _analysis_ready(self):
        if not self._closing:
            self.analysis_toggle.setEnabled(True)

    def _analysis_error(self, message):
        self.analysis_toggle.setEnabled(False)
        # The analysis controller reports the error separately from referee errors.

    def _toggle_analysis(self, checked):
        self.analysis_toggle.setText('Pause analysis' if checked else 'Resume analysis')
        if self.analysis is not None:
            self.analysis.set_enabled(checked)

    def _change_analysis_time(self, milliseconds):
        if self.analysis is not None:
            self.analysis.set_movetime(milliseconds)

    def _change_analysis_lines(self, count):
        self.pv_view.setVisible(count == 1)
        self.analysis_lines_view.setVisible(count > 1)
        if self.analysis is not None:
            self.analysis.set_multipv(count)

    def _set_analysis_context(self, result):
        context = (result.request_id, result.position.fen)
        if self._analysis_context != context:
            self._analysis_context = context
            self._analysis_results.clear()
            self._san_lines.clear()

    def _show_analysis(self, result):
        # Preserve the original primary-line signal and display API.
        self._last_analysis = result
        if result is None:
            self._analysis_context = None
            self._analysis_results.clear()
            self._san_lines.clear()
            self._shown_analysis = None
        else:
            self._set_analysis_context(result)
            self._analysis_results[result.multipv] = result
        self._render_analysis()

    def _show_analysis_lines(self, results):
        if results:
            self._set_analysis_context(results[0])
            self._analysis_results = {r.multipv: r for r in results}
            self._last_analysis = self._analysis_results.get(1)
        else:
            self._analysis_results.clear()
        self._render_analysis()

    def _analysis_line(self, result):
        moves = result.principal_variation or ((result.best_move,) if result.best_move else ())
        ucis = tuple(move.uci for move in moves)[:MAX_PLIES]
        key = (result.position.fen, ucis)
        sans = self._san_lines.get(key) if self.notation.available else None
        if sans is not None:
            return format_line(result.position.fen, sans, ucis), (sans[0] if sans else None)
        return ' '.join(ucis), None

    def _render_analysis(self, *, request_notation=True):
        primary = self._analysis_results.get(1)
        self.evaluation_label.setText('Evaluation: ' + format_score(primary))
        self.depth_label.setText(f'Depth: {primary.depth}' if primary else 'Depth: —')
        primary_text, best_san = self._analysis_line(primary) if primary else ('', None)
        self.pv_view.setPlainText(primary_text)
        if primary and primary.best_move:
            best = primary.best_move
            promotion = '=' + best.promotion.upper() if best.promotion else ''
            label = best_san or f'{best.from_square} → {best.to_square}{promotion}'
            self.best_move_label.setText('Best move: ' + label)
        else:
            self.best_move_label.setText('Best move: —')
        self.analysis_lines_view.clear()
        seen = set()
        lines = []
        for rank, result in sorted(self._analysis_results.items()):
            # Rank slots may briefly repeat a move while Stockfish reorders PVs.
            first = result.best_move.uci if result.best_move else None
            if first is not None and first in seen:
                continue
            seen.add(first)
            text, _ = self._analysis_line(result)
            item = QTreeWidgetItem(self.analysis_lines_view,
                                   [str(rank), format_score(result), str(result.depth), text])
            item.setToolTip(3, text)
            lines.append(result.principal_variation)
        if request_notation and lines and self.notation.available:
            self.notation.request_lines(self._analysis_context[1], lines)

    def _show_notation(self, line):
        if self._analysis_context is None or line.fen != self._analysis_context[1]:
            return
        for result in self._analysis_results.values():
            ucis = tuple(move.uci for move in result.principal_variation)[:MAX_PLIES]
            if line.ucis == ucis:
                self._san_lines[(line.fen, ucis)] = line.sans
                while len(self._san_lines) > 128:
                    del self._san_lines[next(iter(self._san_lines))]
                self._render_analysis(request_notation=False)
                return

    def _notation_unavailable(self):
        self._san_lines.clear()
        self._render_analysis(request_notation=False)

    def _moves_context_menu(self, point):
        if not self.controller.can_load or self.controller.tree is None:
            return
        item = self.moves_tree.itemAt(point)
        if item is None:
            return
        tree = self.controller.tree
        node_id = item.data(0, Qt.ItemDataRole.UserRole)
        if node_id == tree.root.node_id:
            return
        menu = QMenu(self)
        self._move_menu = menu
        promote = menu.addAction('Promote line to mainline')
        promote.setObjectName('promote_line_action')
        promote.setEnabled(not tree.is_mainline(node_id))
        delete = menu.addAction('Delete move and continuation')
        delete.setObjectName('delete_move_action')

        def edit(action):
            if self.controller.tree is tree and self.controller.can_load:
                action(node_id)
        promote.triggered.connect(lambda checked=False: edit(self.controller.promote_variation))
        delete.triggered.connect(lambda checked=False: edit(self.controller.delete_move))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.moves_tree.viewport().mapToGlobal(point))

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Type.KeyPress or event.modifiers() != Qt.KeyboardModifier.NoModifier:
            return super().eventFilter(watched, event)
        keys = {Qt.Key.Key_Left: self.controller.previous,
                Qt.Key.Key_Right: self.controller.next,
                Qt.Key.Key_Up: self.controller.first,
                Qt.Key.Key_Down: self.controller.last}
        if event.key() not in keys or self._closing:
            return super().eventFilter(watched, event)
        if not isinstance(watched, QWidget) or watched.window() is not self:
            return super().eventFilter(watched, event)
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
            return super().eventFilter(watched, event)
        # Preserve cursor movement, dropdown selection and spinbox editing.
        widget = watched
        while widget is not None and widget is not self:
            if isinstance(widget, (QLineEdit, QAbstractSpinBox, QComboBox, QTextEdit, QPlainTextEdit)):
                return super().eventFilter(watched, event)
            widget = widget.parentWidget()
        keys[event.key()]()
        event.accept()
        return True

    def _render_tree(self):
        tree = self.controller.tree
        if tree is None:
            return
        # Programmatic selection must not trigger a second navigation request.
        blocked = self.moves_tree.blockSignals(True)
        try:
            self.moves_tree.clear()
            self._node_items.clear()
            for node in tree.iter_nodes():
                label = tree.label(node.node_id)
                if node.parent_id is None:
                    parent = self.moves_tree
                else:
                    # A line is a flat list: its next move goes beside the move before it. Only an
                    # alternative is indented, under the move it replaces. Nesting every move under
                    # the previous one pushed a 60-move game sixty levels to the right.
                    siblings = tree.node(node.parent_id).children
                    if siblings.index(node.node_id) > 0:
                        label += ' (variation)'
                        parent = self._node_items[siblings[0]]
                    else:
                        parent = self._node_items[node.parent_id].parent() or self.moves_tree
                item = QTreeWidgetItem(parent, [label])
                item.setData(0, Qt.ItemDataRole.UserRole, node.node_id)
                annotation = tree.annotations(node.node_id)
                if annotation.nags:
                    item.setText(0, label + ' ' + ' '.join(f'${nag}' for nag in annotation.nags))
                item.setToolTip(0, annotation.comment or node.position.fen)
                self._node_items[node.node_id] = item
            self.moves_tree.expandAll()
            current = self._node_items[tree.current.node_id]
            self.moves_tree.setCurrentItem(current)
            self.moves_tree.scrollToItem(current)
            headers = tree.headers
            self.game_label.setText(
                f"{headers.get('White', '?')} — {headers.get('Black', '?')}\n"
                f"{headers.get('Event', 'Analysis')} | Result: {headers.get('Result', '*')}"
            )
            annotation = tree.annotations(tree.current.node_id)
            self.comment_view.setPlainText('\n'.join(
                text for text in (annotation.starting_comment, annotation.comment) if text
            ))
        finally:
            self.moves_tree.blockSignals(blocked)

    def _on_node_selected(self, item, previous):
        if item is not None and self.controller.can_load:
            self.controller.go_to(item.data(0, Qt.ItemDataRole.UserRole))

    def _render_chapters(self):
        study = self.controller.study
        with QSignalBlocker(self.chapter_selector):
            self.chapter_selector.clear()
            if study is not None:
                for index, chapter in enumerate(study.chapters):
                    self.chapter_selector.addItem(f'{index + 1}. {chapter.title}', chapter.chapter_id)
                    self.chapter_selector.setItemData(index, chapter.error or chapter.title, Qt.ItemDataRole.ToolTipRole)
                self.chapter_selector.setCurrentIndex(study.active_index)
        self.chapter_counter.setText(
            f'Chapter {study.active_index + 1} of {len(study.chapters)}' if study else 'Chapter —')
        self._update_controls()

    def _chapter_selected(self, index):
        if self.controller.can_load and not self._closing:
            self._clear_import_error()
            self.controller.select_chapter(self.chapter_selector.itemData(index))

    def _previous_chapter(self):
        if self.controller.can_previous_chapter:
            self._clear_import_error()
            self.controller.previous_chapter()

    def _next_chapter(self):
        if self.controller.can_next_chapter:
            self._clear_import_error()
            self.controller.next_chapter()

    def _confirm_new_tree(self):
        tree = self.controller.tree
        multiple_chapters = self.controller.study is not None and len(self.controller.study.chapters) > 1
        if tree is None or (len(tree) == 1 and not multiple_chapters):
            return True
        answer = QMessageBox.question(
            self, 'Replace current study?' if multiple_chapters else 'Replace current game?',
            (f'This will replace all {len(self.controller.study.chapters)} chapters and their variations. Continue?'
             if multiple_chapters else 'This will replace the current game and all its variations. Continue?'),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _new_game(self):
        if self._confirm_new_tree():
            self._clear_import_error()
            self.controller.new_game()

    def _load_fen(self):
        text, accepted = QInputDialog.getText(
            self, 'Load position', 'Complete FEN (starts a new game tree):',
            text=self.controller.position.fen,
        )
        if accepted:
            try:
                position = PositionSnapshot(text)
            except ValueError as error:
                QMessageBox.warning(self, 'Invalid FEN format', str(error))
                return
            if self._confirm_new_tree():
                self._clear_import_error()
                self.controller.load_position(position)

    def _clear_import_error(self):
        self.error_label.clear()
        self.error_label.hide()

    def _show_import_error(self, message):
        source = 'Image: ' if self._image_pending else 'Photos: ' if self._photo_pending else 'PGN: '
        self.error_label.setText(source + message)
        self.error_label.show()

    def _open_photo_game(self):
        if self.photos.busy or self._closing:
            return
        folder = QFileDialog.getExistingDirectory(self, 'Folder with one photo per move')
        if folder:
            self._open_photo_folder(folder)

    def _open_photo_folder(self, folder):
        self._clear_import_error()
        self.photos.start(folder)
        self._update_controls()
        self.status_label.setText('Photos: starting the reader…')

    def _photo_progress(self, line):
        self.status_label.setText('Photos: ' + line)

    def _photo_game_failed(self, message):
        self._update_controls()
        self.error_label.setText('Photos: ' + message)
        self.error_label.show()

    def _photo_game_ready(self, game):
        """The reader finished: load its game through the same path as a PGN file."""
        self._update_controls()
        if self._closing:
            return
        if not self.controller.can_load:   # a move is being played right now: try again shortly
            QTimer.singleShot(100, lambda: self._photo_game_ready(game))
            return
        try:
            parsed = parse_pgn_text(pgn_text(game))[0]
        except PgnError as error:
            self._photo_game_failed(str(error))
            return
        if self._confirm_new_tree():
            self._clear_import_error()
            self._photo_pending = True
            self.controller.import_game(parsed)

    def _photo_import_done(self, *_):
        self._photo_pending = False

    def _open_image(self):
        if not self.controller.can_load or self._image_dialog is not None or self._closing:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Import board image', '',
                                             'Images (*.png *.jpg *.jpeg *.bmp *.webp);;All files (*)')
        if path:
            self._open_image_path(path)

    def _open_image_path(self, path):
        if not self.controller.can_load or self._image_dialog is not None or self._closing:
            return
        try:
            dialog = ImageImportDialog(path, self, backend=self._image_recognizer, vision_path=self._vision_path)
        except (ImageImportError, OSError) as error:
            self.error_label.setText('Image: ' + str(error))
            self.error_label.show()
            return
        self._image_dialog = dialog
        dialog.position_requested.connect(self._confirm_image_position)
        dialog.finished.connect(self._image_dialog_finished)
        self._update_controls()
        dialog.open()

    def _confirm_image_position(self, position):
        dialog = self._image_dialog
        if dialog is None or self._image_pending or self._closing:
            return
        if not self.controller.can_load:
            dialog.validation_failed('Wait for the current referee request to finish')
            return
        if not self._confirm_new_tree():
            return
        self._image_pending = True
        self._clear_import_error()
        dialog.begin_validation()
        try:
            self.controller.import_image_position(position)
        except ValueError as error:
            self._image_import_failed(str(error))

    def _image_import_failed(self, message):
        if self._image_pending and self._image_dialog is not None:
            self._image_pending = False
            self._image_dialog.validation_failed(message)

    def _image_import_succeeded(self):
        if self._image_pending and self._image_dialog is not None:
            self._image_pending = False
            self._image_dialog.validation_succeeded()

    def _image_dialog_finished(self, result):
        dialog = self._image_dialog
        self._image_dialog = None
        self._image_pending = False
        if dialog is not None:
            dialog.deleteLater()
        self._update_controls()
        if self._closing and self._helpers_stopped():
            QTimer.singleShot(0, self.close)

    def _import_games(self, games, *, source_path=None):
        if self.controller.can_load and self._confirm_new_tree():
            self._clear_import_error()
            self.controller.open_study(games, source_path=source_path)

    def _open_pgn(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open PGN', '', 'PGN files (*.pgn);;All files (*)')
        if not path:
            return
        try:
            try:
                games = read_pgn_file(path)
            except UnicodeDecodeError:
                answer = QMessageBox.question(
                    self, 'File encoding',
                    'This file is not UTF-8. Try reading it as Latin-1?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                games = read_pgn_file(path, encoding='latin-1')
            self._import_games(games, source_path=str(path))
        except (PgnError, OSError) as error:
            self._show_import_error(str(error))

    def _paste_pgn(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Paste PGN')
        dialog.resize(650, 430)
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit()
        editor.setPlaceholderText('1. e4 e5 2. Nf3 Nc6 *')
        layout.addWidget(editor)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self._import_games(parse_pgn_text(editor.toPlainText()))
            except PgnError as error:
                self._show_import_error(str(error))
        dialog.deleteLater()

    def _save_pgn(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save current chapter', 'analysis.pgn', 'PGN files (*.pgn)')
        if not path:
            return
        if not path.lower().endswith('.pgn'):
            path += '.pgn'
            if Path(path).exists():
                answer = QMessageBox.question(
                    self, 'Replace PGN file?', f'{path} already exists. Replace it?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
        try:
            write_pgn_file(path, self.controller.tree)
            self._clear_import_error()
            self.status_label.setText('Saved current chapter with all variations')
        except (PgnError, OSError) as error:
            self._show_import_error(str(error))

    def _show_promotion(self, candidates):
        # open() is asynchronous, keeping process events on the normal loop.
        dialog = QDialog(self)
        dialog.setWindowTitle('Promote pawn')
        dialog.setModal(True)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('Choose the promoted piece:'))
        row = QHBoxLayout()
        names = {'q': 'Queen', 'r': 'Rook', 'b': 'Bishop', 'n': 'Knight'}
        choices = {move.promotion for move in candidates}
        choice = {'piece': None}

        def choose(piece):
            choice['piece'] = piece
            dialog.accept()

        for piece in ('q', 'r', 'b', 'n'):
            if piece in choices:
                button = QPushButton(names[piece])
                button.setObjectName('promote_' + piece)
                button.clicked.connect(lambda checked=False, p=piece: choose(p))
                row.addWidget(button)
        layout.addLayout(row)
        cancel = QPushButton('Cancel')
        cancel.clicked.connect(dialog.reject)
        layout.addWidget(cancel)

        def finished(result):
            self._promotion_dialog = None
            piece = choice['piece'] if result == QDialog.DialogCode.Accepted else None
            self.controller.choose_promotion(piece)
            dialog.deleteLater()

        dialog.finished.connect(finished)
        self._promotion_dialog = dialog
        dialog.open()

    def _save_study(self):
        if not self.controller.can_load or self._study_save_path is not None or self._closing:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Save all PGN chapters', 'study.pgn', 'PGN files (*.pgn)')
        if not path:
            return
        if not path.lower().endswith('.pgn'):
            path += '.pgn'
            if Path(path).exists():
                answer = QMessageBox.question(self, 'Replace PGN file?', f'{path} already exists. Replace it?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    return
        self._study_save_path = path
        if not self.controller.export_all_chapters():
            self._study_save_path = None
        self._update_controls()

    def _study_export_ready(self, text):
        path, self._study_save_path = self._study_save_path, None
        if path is None or self._closing:
            return
        try:
            write_pgn_text(path, text)
            self._clear_import_error()
            self.status_label.setText(f'Saved all {len(self.controller.study.chapters)} chapters')
        except (PgnError, OSError) as error:
            self._show_import_error(str(error))
        self._update_controls()

    def _study_export_failed(self, message):
        self._study_save_path = None
        if not self._closing:
            self._show_import_error('Could not save all chapters: ' + message)
            self._update_controls()

    def _show_problem(self, message):
        if self._promotion_dialog is not None:
            self._promotion_dialog.reject()
        self._render_tree()
        self.error_label.setText(message)
        self.error_label.show()

    def _helpers_stopped(self):
        return self._referee_stopped and self._engine_stopped and self._notation_stopped

    def closeEvent(self, event):
        if self._helpers_stopped() and self._image_dialog is None:
            event.accept()
            return
        event.ignore()
        if self._closing:
            return
        self._closing = True
        self._study_save_path = None
        if self._image_dialog is not None:
            self._image_dialog.force_close()
        self.photos.cancel()
        if self.analysis is not None:
            self.analysis.dispose()
        if self.engine is not None:
            self.engine.close()
        self.notation.close()
        self.controller.close()
        if self._promotion_dialog is not None:
            self._promotion_dialog.reject()

    def _on_referee_closed(self):
        self._referee_stopped = True
        if self._closing and self._helpers_stopped() and self._image_dialog is None:
            QTimer.singleShot(0, self.close)

    def _on_engine_closed(self):
        self._engine_stopped = True
        if self._closing and self._helpers_stopped() and self._image_dialog is None:
            QTimer.singleShot(0, self.close)

    def _on_notation_closed(self):
        self._notation_stopped = True
        if self._closing and self._helpers_stopped() and self._image_dialog is None:
            QTimer.singleShot(0, self.close)
