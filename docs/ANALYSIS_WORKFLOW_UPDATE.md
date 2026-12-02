# Move editing, keyboard navigation and multiple Stockfish lines

This update is built for the uploaded ChessProject version, including its PGN
chapter support. It is compatible with the previous Suggest board patch and
does not replace any 2D recognition files.

## Install

Close the app. Save `chess_analysis_workflow_patch.zip` in Downloads. In
PowerShell, from the project root containing `chess_app`, run:

```powershell
Expand-Archive -LiteralPath "$HOME\Downloads\chess_analysis_workflow_patch.zip" -DestinationPath ".\analysis_workflow_patch" -Force
python .\analysis_workflow_patch\apply_analysis_workflow_patch.py --project .
python .\chess_app\run_workflow_update_tests.py
python .\chess_app\main.py
```

Use the same Python environment that already runs the GUI, and retain your
usual Stockfish launch flags if you start it through WSL. For example, when
Stockfish is installed at the indicated Ubuntu path:

```powershell
python .\chess_app\main.py --stockfish-wsl --stockfish "/usr/games/stockfish"
```

The installer checks every affected file before writing anything. LF and CRLF
copies of the supplied originals are accepted. It saves originals in a
`.analysis-workflow-backups` timestamped directory and prints an exact restore
command. Reapplying an already-installed patch leaves matching files alone.
If any affected file has other local changes, installation stops before writing;
compare those changes with the corresponding payload file instead of overwriting
them blindly. The installer supports `--dry-run` for a preflight-only check.

On Linux/WSL:

```bash
python3 -m zipfile -e /path/to/chess_analysis_workflow_patch.zip ./analysis_workflow_patch
python3 ./analysis_workflow_patch/apply_analysis_workflow_patch.py --project .
python3 ./chess_app/run_workflow_update_tests.py
```

No new runtime dependencies are introduced.

## 1. Delete a move and its continuations

Right-click a move in **Moves and variations**, then choose **Delete move and
continuation**. It removes that move and every descendant, including nested
variations. Alternative moves from its parent remain intact.

If the displayed position lies inside the deleted branch, the board returns to
the position immediately before the deleted move. The referee first restores
that parent's full move history; deletion commits only after replay succeeds.
If the displayed position is outside the branch, it stays selected. The starting
position cannot be deleted. Edits affect only the active chapter.

There is no new undo-delete command. Save a PGN before editing if you want a
separate copy of the original game.

## 2. Promote a sideline to the mainline

Right-click a sideline move, then choose **Promote line to mainline**. The route
from the starting position through that move becomes the mainline, including
any nested variation choices needed to reach it. The old mainline remains as a
variation, with its moves and annotations preserved.

This changes the order used in PGN exports. It does not move the displayed board
position. The command is disabled when the move already lies on the mainline.
After promotion, First followed by Next/Last follows the promoted route unless
you subsequently select a different continuation.

Changing the mainline through promotion or deletion resets the recorded PGN
result to `*`, since the old result may no longer describe that line. Deleting
only a sideline preserves the recorded result.

## 3. Navigate with arrow keys

| Key | Action |
| --- | --- |
| Right | Next recorded move along the last visited continuation. |
| Left | Previous move. |
| Down | Last recorded move along that continuation. |
| Up | Chapter starting position. |

Click the board or move tree and use the arrows. The mappings also work when
ordinary controls have focus. They operate inside the current chapter and use
the same navigation operations as the existing buttons.

Arrow keys keep their usual roles in text boxes, spinboxes, dropdowns, popup
menus, and dialogs. Navigation is ignored while the referee is busy or a
promotion choice is pending. Right-clicking a move opens its menu without first
navigating to it.

## 4. Multiple Stockfish lines

The sidebar adds **Analysis lines**, from **1 to 5**, initially **3**. With more
than one requested line, a table shows each candidate's rank, White-perspective
evaluation, search depth, and suggested continuation. With one line, the original
single-line display is shown.

The top Evaluation, Depth and Best move labels always refer to rank 1. Positive
scores favour White and negative scores favour Black for every line. Mate scores
retain the same perspective. Suggestions are converted into standard algebraic
notation using the separate notation referee; coordinates remain available while
conversion is pending or if that helper fails. Displayed PVs are limited to the
existing 24-ply notation limit.

Changing the number of lines restarts analysis for the current position. The
old search is stopped and drained before changing the UCI MultiPV setting.
Changing chapter or selected move clears old lines; stale results cannot populate
the new position. Fewer rows may be returned if fewer legal moves exist or the
engine has not yet reported every requested candidate. The current time budget
is shared across all candidate lines, so more lines can reduce search depth.

These are engine suggestions; they do not automatically play moves, add game
variations, or become part of saved PGN files. Enter moves on the board to keep
a continuation as part of your study.

## Files changed or added

| File | Purpose |
| --- | --- |
| `chess_app/game_tree.py` | Stable IDs after deletion, subtree removal, mainline promotion. |
| `chess_app/controller.py` | Coordinate edits with referee replay and chapter state. |
| `chess_app/main_window.py` | Context menu, arrow handling, line count and ranked analysis table. |
| `chess_app/models.py` | Add the MultiPV rank to analysis results. |
| `chess_app/engine_protocol.py` | Parse requested ranks and safely configure MultiPV between searches. |
| `chess_app/engine_client.py` | Pass the requested line count to the UCI session. |
| `chess_app/analysis_controller.py` | Retain ranked results for the current request. |
| `chess_app/notation.py` | Convert batches of PVs without dropping the other lines. |
| `chess_app/tests/gui_support.py` | Update the existing controlled engine fixture for the new argument. |
| `chess_app/tests/test_workflow_core.py` | Add tree, PGN, MultiPV and actual-process regressions. |
| `chess_app/tests/test_workflow_gui.py` | Add Qt integration checks for all four features. |
| `chess_app/tests/workflow_fake_uci.py` | Deterministic MultiPV process for tests; not a chess engine. |
| `chess_app/run_workflow_update_tests.py` | Run focused tests from the project root. |
| `docs/ANALYSIS_WORKFLOW_UPDATE.md` | This usage and implementation note. |

## Verification and its limits

The focused runner supports both environments:

```powershell
# Full focused suite: Qt, actual C referee and deterministic UCI process.
python .\chess_app\run_workflow_update_tests.py

# No Qt: tree, PGN replay, protocol and subprocess tests; still needs the C build.
python .\chess_app\run_workflow_update_tests.py --core

# Existing broader core suite.
python .\chess_app\run_tests.py --core -q
```

Development verification passed the existing 108 core tests and all 19 newly
added core tests. This includes actual C-referee PGN round-trips after editing
and a separate MultiPV test process driven through the real UCI state machine.
The focused core runner contains 53 tests because it also selects 34 existing
regressions; those overlap the broader suite and should not be counted twice.

Controller replay, chapter retention, analysis-result isolation and batch SAN
conversion were additionally exercised against the actual C referee using an
explicit test signal/timer adapter. This was not a Qt event-loop test.

PySide6 and a Stockfish executable were unavailable in the development
environment. Therefore the included Qt tests and a live Stockfish run remain
local verification steps; they are not reported as passing here. The full
focused runner exercises 12 new GUI integration tests along with existing
navigation, engine, notation and chapter checks when run in your GUI environment.
