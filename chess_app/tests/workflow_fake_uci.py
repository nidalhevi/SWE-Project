"""Deterministic MultiPV process for tests; this is not Stockfish."""
import sys
import threading

lock = threading.Lock()
stop = threading.Event()
worker = None
position = 'position startpos'
count = 1


def emit(line):
    with lock:
        print(line, flush=True)


def search(command, n, interrupted):
    black = command.split()[-1] == 'e2e4'
    lines = (['e7e5 g1f3', 'c7c5 g1f3', 'e7e6 d2d4', 'd7d5 e4d5', 'g8f6 e4e5'] if black else
             ['e2e4 e7e5', 'd2d4 d7d5', 'g1f3 g8f6', 'c2c4 e7e5', 'g2g3 d7d5'])
    for depth in (1, 8):
        for rank in range(1, n+1):
            emit(f'info depth {depth} multipv {rank} score cp {44-rank*10} pv {lines[rank-1]}')
        if interrupted.wait(.04):
            emit(f'info depth 99 multipv 2 score cp 999 pv {lines[0]}')
            break
    emit('bestmove ' + lines[0].split()[0])


try:
    for raw in sys.stdin:
        command = raw.strip()
        if command == 'uci':
            emit('id name Workflow MultiPV test double')
            emit('option name MultiPV type spin default 1 min 1 max 5')
            emit('uciok')
        elif command == 'isready':
            emit('readyok')
        elif command.startswith('setoption name MultiPV value '):
            count = max(1, min(5, int(command.split()[-1])))
        elif command.startswith('position '):
            position = command
        elif command.startswith('go '):
            stop = threading.Event()
            worker = threading.Thread(target=search, args=(position, count, stop), daemon=True)
            worker.start()
        elif command == 'stop':
            stop.set()
        elif command == 'quit':
            break
finally:
    stop.set()
    if worker is not None:
        worker.join(timeout=.5)
