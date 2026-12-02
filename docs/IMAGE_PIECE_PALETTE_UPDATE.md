# Image editor: clickable piece palette

The image-position editor now uses clickable chess-piece icons instead of a
piece dropdown. This update applies to both the 2D recognition dialog and the
base manual-correction dialog. It is compatible with the previous board-finding
and analysis-workflow patches.

## Install

Close the app and save `chess_image_piece_palette_patch.zip` in Downloads.
From the project root in PowerShell, run:

```powershell
Expand-Archive -LiteralPath "$HOME\Downloads\chess_image_piece_palette_patch.zip" -DestinationPath ".\piece_palette_patch" -Force
python .\piece_palette_patch\apply_piece_palette_patch.py --project .
python .\chess_app\run_piece_palette_tests.py
python .\chess_app\main.py
```

Use your usual Stockfish launch flags if applicable. No new packages or artwork
downloads are required. The installer backs up affected files and prints an exact
restore command. It checks all affected paths before writing and accepts LF/CRLF
variants of the supplied original. If your image dialog contains other changes,
it stops before writing so you can compare the changes with the payload.
Reapplying the same patch is safe. Add `--dry-run` for a preflight without writes.

On Linux/WSL:

```bash
python3 -m zipfile -e /path/to/chess_image_piece_palette_patch.zip ./piece_palette_patch
python3 ./piece_palette_patch/apply_piece_palette_patch.py --project .
python3 ./chess_app/run_piece_palette_tests.py
```

## Use the palette

1. Select **Import image** and choose your image.
2. Under the editable board, click a piece in the **White** or **Black** row.
   Pieces run left to right: king, queen, rook, bishop, knight, pawn.
3. Click a board square to place the selected piece. The same piece remains
   selected so you can place it on additional squares.
4. Click **Erase**, then a square, to mark it empty.
5. Click **Unknown**, then a square, to mark it as needing review (`?`).

The active tool has a purple highlight, and its name appears beside the tools.
Hover over an icon for its piece name. Tab moves between tools; Space activates
a focused tool. Selecting a brush does not change the board or clear review
confirmation. Placing or erasing a piece requires review again, as before.

The palette starts with Erase selected, matching the original editor. The square
names still follow the chosen board orientation. Recognition, crop selection,
FEN placement entry, metadata, and validation retain their existing behaviour.
Tools are disabled while the editor is recognizing, validating, or closing.

## Files

| File | Change |
| --- | --- |
| `chess_app/image_import_dialog.py` | Replace the piece dropdown with the shared icon palette. |
| `chess_app/piece_palette.py` | Add White/Black icon rows, exclusive selection, Erase and Unknown tools. |
| `chess_app/tests/test_piece_palette.py` | Add 10 GUI tests for clicking tools and editing squares. |
| `chess_app/run_piece_palette_tests.py` | Add a focused test command. |
| `docs/IMAGE_PIECE_PALETTE_UPDATE.md` | Add this guide. |

The palette reuses the bundled Cburnett PNGs from
`2d_recognition/lichess_2d/assets/cburnett`, also supporting the older nested
recognition layout. Existing attribution and licensing notices stay with those
assets. If artwork is unavailable, the buttons fall back to the same Unicode
chess symbols already used by the application board.

The widget preserves `currentData()`, `currentIndex()`, `currentText()`,
`findData()` and `setCurrentIndex()` for existing integrations. Original data
indexes are preserved, including index 0 for Erase. These methods are a small
compatibility interface; the visible widget contains no piece dropdown.

## Tests and verification limits

Run in the Python environment that already runs your GUI:

```powershell
python .\chess_app\run_piece_palette_tests.py
```

This runs the 10 new palette GUI tests, existing image-dialog tests, and image
import data-model tests. Neither Stockfish nor the C referee is needed for this
focused suite. The GUI tests cover all 12 pieces, exclusive selection, repeated
placement, erase versus unknown, review confirmation, flipped coordinates,
validation lockout, keyboard activation, artwork fallback and inheritance by
the 2D recognition workflow.

For data-only checks without Qt:

```powershell
python .\chess_app\run_piece_palette_tests.py --core
```

Development verification passed all 24 existing image-import data tests. The
installer was checked against the original uploaded source, including applying,
reapplying, restoring and detecting local edits. Python source syntax and package
contents were checked as well.

PySide6 was unavailable in the development environment, so the actual icon
rendering and mouse/keyboard integration tests have not been run here. The
`--core` run does not validate the GUI; use the full command locally for that.
