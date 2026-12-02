"""Check only the photo reader's C-referee connection; no Qt/ML models needed."""
import argparse
import json
from chessvision.engine import EngineClient, EngineError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bin', help='Optional C referee path (Linux path for WSL or native .exe)')
    args = parser.parse_args()
    try:
        with EngineClient(args.bin) as engine:
            print('Launch: ' + json.dumps(engine.command, ensure_ascii=False))
            engine.position()
            count, san = len(engine.moves()), engine.san('e2e4')
            if count != 20 or san != 'e4':
                raise EngineError('Unexpected referee response; select the project C engine, not Stockfish')
            print('PASS: photo engine connected; 20 legal starting moves; e2e4 = e4.')
        return 0
    except (OSError, EngineError) as error:
        print('FAIL: ' + str(error))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
