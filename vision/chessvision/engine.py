"""EngineClient: one long-lived `chess batch` process, driven over stdin/stdout.

The protocol (src/play.h) is one line in, one flushed line out:
  position <fen> -> ok | error <why>        move <uci> -> ok | error illegal move
  undo           -> ok | error ...          moves      -> sorted UCI, space-separated
  status         -> ongoing|checkmate|...   san <uci>  -> SAN | error illegal move
  fen            -> the FEN                 quit
The engine is the single source of truth for legality, SAN and game state;
this module never reimplements any chess rule.
"""
from __future__ import annotations

import os
import ntpath
import posixpath
import subprocess
from typing import List, Optional

DEFAULT_BINARY = os.environ.get(
    "CHESS_BIN",
    os.path.join(os.path.dirname(__file__), "..", "..", "build", "release", "chess"),
)
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class EngineError(RuntimeError):
    """The engine answered `error ...` or died."""


def _wsl_path(value):
    """Keep Linux paths intact; translate Windows drive paths before WSL exec."""
    value = os.fspath(value)
    if value.startswith('/') and not value.startswith('//'):
        return posixpath.normpath(value)
    absolute = ntpath.abspath(value)
    drive, tail = ntpath.splitdrive(absolute)
    if len(drive) != 2 or drive[1] != ':':
        raise EngineError('Use an absolute Linux path or Windows drive path for the chess engine/file')
    return '/mnt/' + drive[0].lower() + '/' + tail.replace('\\', '/').lstrip('/')


def engine_command(binary=None, arguments=('batch',), *, file_arguments=(), windows=None):
    """Build an argv list without a shell; file indexes are relative to arguments.

    Windows uses WSL for the repository's Linux build, or starts an explicitly
    selected .exe natively. POSIX runs the executable directly as before.
    `windows` is injectable so path conversion can be tested on either OS.
    """
    binary = os.fspath(binary or os.environ.get('CHESS_BIN') or DEFAULT_BINARY)
    arguments = [os.fspath(value) for value in arguments]
    windows = os.name == 'nt' if windows is None else windows
    if not windows:
        return [os.path.abspath(os.path.expanduser(binary)), *arguments]
    if binary.lower().endswith('.exe') and not binary.startswith('/'):
        return [ntpath.abspath(binary), *arguments]
    converted = list(arguments)
    for index in file_arguments:
        converted[index] = _wsl_path(converted[index])
    return ['wsl.exe', '--distribution', os.environ.get('CHESS_DISTRO') or 'Ubuntu',
            '--exec', _wsl_path(binary), *converted]


class EngineClient:
    """Context manager around a `chess batch` subprocess.

    Precondition: `binary` is this repo's C referee (`make release`), native or through WSL.
    Postcondition on close(): the subprocess has exited.
    """

    def __init__(self, binary: Optional[str] = None):
        self.command = engine_command(binary)
        via_wsl = self.command[0] == 'wsl.exe'
        self.binary = self.command[self.command.index('--exec') + 1] if via_wsl else self.command[0]
        # A Linux path cannot be checked with Windows os.access(). WSL resolves it.
        if not via_wsl and not os.access(self.binary, os.X_OK):
            raise EngineError('engine binary not found or not executable: %s (run `make release`)' % self.binary)
        try:
            self._proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as error:
            hint = ('Check WSL, CHESS_DISTRO and the Linux CHESS_BIN path.' if via_wsl
                    else 'Build the referee with make release, or choose the correct native executable.')
            raise EngineError('Could not start chess referee: %s. %s' % (error, hint)) from error

    # -- low level --------------------------------------------------------
    def _ask(self, line: str) -> str:
        """Send one command, return the one reply line. Raises EngineError on `error`."""
        assert "\n" not in line
        p = self._proc
        if p.poll() is not None:
            raise EngineError("engine exited with code %d" % p.returncode)
        p.stdin.write(line + "\n")
        p.stdin.flush()
        reply = p.stdout.readline()
        if reply == "":
            err = p.stderr.read()
            raise EngineError("engine closed its output after %r: %s" % (line, err.strip()))
        reply = reply.rstrip("\r\n")
        if reply.startswith("error"):
            raise EngineError("%s -> %s" % (line, reply))
        return reply

    # -- protocol -----------------------------------------------------------
    def position(self, fen: str = START_FEN) -> None:
        """Replace the game with `fen` (history is cleared)."""
        self._ask("position " + fen.strip())

    def move(self, uci: str) -> None:
        """Play `uci`; raises EngineError if illegal."""
        self._ask("move " + uci)

    def undo(self) -> None:
        self._ask("undo")

    def moves(self) -> List[str]:
        """Legal moves in UCI, sorted."""
        reply = self._ask("moves")
        return reply.split() if reply else []

    def san(self, uci: str) -> str:
        """SAN for a legal move in the current position (does not play it)."""
        return self._ask("san " + uci)

    def fen(self) -> str:
        return self._ask("fen")

    def status(self) -> str:
        """ongoing | checkmate | stalemate | insufficient-material | fifty-moves | threefold-repetition."""
        return self._ask("status")

    def close(self) -> None:
        p = self._proc
        if p.poll() is None:
            try:
                p.stdin.write("quit\n")
                p.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

        for stream in (p.stdin, p.stdout, p.stderr):
            if stream is not None:
                stream.close()

    def __enter__(self) -> "EngineClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
