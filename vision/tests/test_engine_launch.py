"""Portable photo-engine regression tests; run with unittest, not pytest required."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chessvision.engine import EngineClient, EngineError, START_FEN, engine_command

LINUX = '/mnt/c/Users/nidal/MyCode/Bocconi/SWE/ChessProject-main-test/build/release/chess'
WINDOWS = r'C:\Users\nidal\MyCode\Bocconi\SWE\ChessProject-main-test\build\release\chess'


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'CHESS_DISTRO':'Ubuntu'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_linux_path_stays_linux_on_windows(self):
        self.assertEqual(engine_command(LINUX, windows=True),
                         ['wsl.exe','--distribution','Ubuntu','--exec',LINUX,'batch'])

    def test_windows_drive_path_maps_to_wsl(self):
        self.assertEqual(engine_command(WINDOWS, windows=True)[-2:], [LINUX, 'batch'])

    def test_default_binary_maps_drive_without_leaking_parent_segments(self):
        path = r'C:\Users\nidal\MyCode\ChessProject\vision\chessvision\..\..\build\release\chess'
        self.assertEqual(engine_command(path, windows=True)[-2],
                         '/mnt/c/Users/nidal/MyCode/ChessProject/build/release/chess')

    def test_native_windows_exe_starts_directly(self):
        path = r'C:\Chess Project\build\chess.exe'
        self.assertEqual(engine_command(path, windows=True), [path, 'batch'])

    def test_distribution_is_explicit(self):
        with patch.dict(os.environ, {'CHESS_DISTRO':'Ubuntu-24.04'}):
            self.assertEqual(engine_command(LINUX, windows=True)[2], 'Ubuntu-24.04')

    def test_spaces_stay_in_single_arguments_and_pgn_path_is_converted(self):
        path = r'C:\Users\A B\AppData\Local\Temp\photo game\game.pgn'
        command = engine_command(LINUX, ('pgn', path), file_arguments=(1,), windows=True)
        self.assertEqual(command[-2:], ['pgn','/mnt/c/Users/A B/AppData/Local/Temp/photo game/game.pgn'])

    def test_linux_pgn_path_is_not_rewritten(self):
        self.assertEqual(engine_command('/usr/local/bin/chess', ('pgn','/tmp/a b.pgn'),
                                        file_arguments=(1,), windows=False),
                         ['/usr/local/bin/chess','pgn','/tmp/a b.pgn'])

    def test_wsl_launch_skips_windows_executable_check(self):
        command = engine_command(LINUX, windows=True)
        with patch('chessvision.engine.engine_command', return_value=command), \
             patch('chessvision.engine.os.access', return_value=False) as access, \
             patch('chessvision.engine.subprocess.Popen', return_value=MagicMock()) as start:
            client = EngineClient(LINUX)
        access.assert_not_called()
        self.assertEqual(start.call_args.args[0], command)
        self.assertEqual(client.binary, LINUX)

    def test_missing_native_binary_has_actionable_error(self):
        with patch('chessvision.engine.engine_command', return_value=['/missing/chess','batch']), \
             patch('chessvision.engine.os.access', return_value=False):
            with self.assertRaisesRegex(EngineError, 'make release'):
                EngineClient('/missing/chess')

    def test_missing_wsl_reports_startup_error(self):
        with patch('chessvision.engine.engine_command', return_value=engine_command(LINUX, windows=True)), \
             patch('chessvision.engine.subprocess.Popen', side_effect=FileNotFoundError('wsl.exe missing')):
            with self.assertRaisesRegex(EngineError, 'Check WSL'):
                EngineClient(LINUX)


class ActualRefereeTests(unittest.TestCase):
    def test_batch_and_pgn_validation_with_file_spaces(self):
        root = Path(__file__).resolve().parents[2]
        # EngineClient also selects WSL automatically on Windows.
        binary = os.environ.get('CHESS_BIN') or str(root/'build/release/chess')
        with EngineClient(binary) as engine:
            engine.position()
            self.assertEqual(engine.fen(), START_FEN)
            self.assertEqual(len(engine.moves()), 20)
            self.assertEqual(engine.san('e2e4'), 'e4')
            engine.move('e2e4'); engine.undo()
            self.assertEqual(engine.fen(), START_FEN)
        with tempfile.TemporaryDirectory(prefix='photo game ') as tmp:
            pgn = Path(tmp)/'game with spaces.pgn'
            pgn.write_text('1. e4 e5 2. Nf3 *\n', encoding='utf-8')
            checked = subprocess.run(engine_command(binary, ('pgn',str(pgn)), file_arguments=(1,)),
                                     capture_output=True, text=True, timeout=20)
            self.assertEqual(checked.returncode, 0, checked.stderr or checked.stdout)


if __name__ == '__main__':
    unittest.main()
