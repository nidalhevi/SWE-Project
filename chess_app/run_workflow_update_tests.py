"""Run move-editing, arrow-navigation and MultiPV regressions from any directory."""
import argparse
import importlib.util
import os
from pathlib import Path
import sys
import unittest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core', action='store_true', help='Run without Qt; the built C referee is still required')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    if not args.core and importlib.util.find_spec('PySide6') is None:
        print('PySide6 is missing. Use the GUI Python environment, or add --core.', file=sys.stderr)
        return 2
    from run_tests import check_referee
    problem = check_referee()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    modules = ['tests.test_workflow_core', 'tests_stage5.test_game_tree',
               'tests_stage7.test_engine_protocol', 'tests.test_roundtrip_integration']
    if not args.core:
        modules += ['tests.test_workflow_gui', 'tests_stage5.test_navigation',
                    'tests_stage7.test_engine_qt', 'tests.test_notation', 'tests.test_chapters']
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(modules)
    if loader.errors:
        print('\n'.join(loader.errors), file=sys.stderr)
        return 2
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
