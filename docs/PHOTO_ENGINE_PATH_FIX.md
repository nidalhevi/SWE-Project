# Open photo game: Windows/WSL engine path fix

The photo reader runs under the GUI's Python (normally Windows Python), but the
project C referee is normally compiled in WSL. The old client called
`os.path.abspath('/mnt/c/.../chess')` and checked/executed the result as a Windows
file, producing `C:\mnt\c\...\chess`. This failed before decoding any JPGs.
The main GUI already had its own WSL-aware launcher; the photo reader did not.

## What the fix changes

- Windows + a Linux referee path launches `wsl.exe --distribution Ubuntu --exec
  /path/to/chess batch`, using `CHESS_DISTRO` when set.
- A Windows drive path to the extensionless Linux build is converted to the
  equivalent `/mnt/<drive>/...` WSL path. Existing Linux paths are preserved.
- Explicit native Windows `.exe` referees run directly.
- Linux/macOS continue to run their native referee directly.
- The final PGN validation uses the same launcher and translates the temporary
  PGN path when WSL needs to read a Windows-generated file. Fixing only the first
  launch would otherwise leave another failure at the end of reconstruction.
- Arguments are passed separately without a shell, including filenames with spaces.
- The client closes its pipe handles after stopping the engine.

The photo reader's Python, model loading and image file paths stay in their
current environment. This fix does not require moving the GUI or ML packages
into WSL. `CHESS_BIN` means this project's C referee, not Stockfish.

## Install

Close the app. Download `chess_photo_engine_wsl_fix.zip` to Downloads. From your
project root in PowerShell, run:

```powershell
Expand-Archive -LiteralPath "$HOME\Downloads\chess_photo_engine_wsl_fix.zip" -DestinationPath ".\photo_engine_fix" -Force
python .\photo_engine_fix\apply_photo_engine_fix.py --project .
```

The installer checks existing files, backs them up and prints a restore command.
It accepts LF/CRLF variants of the uploaded originals. If a target has unrelated
local changes it stops before writing, so compare those changes with the payload.
Previous GUI, board-recognition, analysis and piece-palette updates are preserved.

## Build and test the referee

Still in PowerShell at the project root:

```powershell
$env:CHESS_DISTRO = "Ubuntu"
$projectWsl = (wsl --distribution Ubuntu --exec wslpath -u (Get-Location).Path).Trim()
wsl --distribution Ubuntu --exec make -C "$projectWsl" release CC=gcc
$env:CHESS_BIN = "$projectWsl/build/release/chess"
python .\vision\check_photo_engine.py
```

Use your actual distribution name if it is not Ubuntu. The environment settings
above apply to this PowerShell session and its child processes. Launch the GUI
from that same session so the photo reader inherits them:

```powershell
python .\chess_app\main.py --stockfish-wsl --stockfish "/usr/games/stockfish"
```

Keep your usual launch flags if different, or omit the Stockfish flags if you do
not want analysis. The engine check should print a WSL launch command followed by:

```text
PASS: photo engine connected; 20 legal starting moves; e2e4 = e4.
```

Then use **Open photo game** again. If the check fails, use its output to diagnose
WSL, the distribution, the executable path or the C build before changing images.

To use a native Windows build instead, set `CHESS_BIN` to its full `.exe` path.
Windows network/UNC paths are not translated by this fix; use an absolute Linux
path for an engine stored inside WSL.

## Tests

```powershell
python -m unittest discover -s .\vision\tests -p test_engine_launch.py -v
```

The suite uses unittest and the existing NumPy dependency. Qt, OpenCV, Torch and
photo model weights are not needed for this isolated engine test. The actual
referee test requires the built C executable; on Windows it exercises WSL.

All 11 tests passed in development: Windows/Linux path construction, drive-path
normalization, spaces, explicit distribution selection, native `.exe` selection,
startup failures, bypassing Windows `os.access` for WSL, and actual native C batch
commands plus PGN validation. The standalone connection check passed too.

A Windows/WSL host and the complete ML photo pipeline were unavailable here.
Windows command construction was simulated in tests; run the connection check
locally to verify actual WSL execution. The tests do not establish photo decoding
accuracy.

## Files

- Replace `vision/chessvision/engine.py`.
- Replace `vision/scripts/run_game.py`.
- Add `vision/check_photo_engine.py`.
- Add `vision/tests/test_engine_launch.py`.
- Add `docs/PHOTO_ENGINE_PATH_FIX.md`.
