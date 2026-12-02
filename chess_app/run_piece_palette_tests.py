"""Run the image editor's piece-palette regressions from any directory."""
import argparse
import importlib.util
import os
from pathlib import Path
import sys
import unittest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core', action='store_true', help='Run existing image-draft data tests without Qt')
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    if not args.core and importlib.util.find_spec('PySide6') is None:
        print('PySide6 is missing. Use your GUI Python environment; --core only tests the draft data model.',
              file=sys.stderr)
        return 2
    modules = ['tests_stage8.test_image_import']
    if not args.core:
        modules += ['tests.test_piece_palette', 'tests_stage8.test_image_qt.ImageDialogTests']
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(modules)
    if loader.errors:
        print('\n'.join(loader.errors), file=sys.stderr)
        return 2
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
