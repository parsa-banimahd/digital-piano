# Digital Piano

A Windows digital piano with 88 keys, MIDI controller input and a low-latency sound engine.

## Install

Download `Digital Piano Setup.exe` from the repository's Releases page, run it, and choose an installation folder. The installer includes the components needed to run the application; Python and Node.js do not need to be installed by the listener. Close the app before installing an update.

## Features

- Mouse, computer keyboard and automatically detected MIDI keyboard input, with velocity-sensitive notes and sustain pedal.
- Multiple instruments, optional instrument layer, transpose, note and chord display.
- Metronome with adjustable tempo, volume and multiple accented beats.
- Record and save performances as MIDI or WAV; search, manage and play recordings in the library.
- Select an audio output, change the theme and hide the controls below the keyboard.

The on-screen help button explains keyboard mapping and pedal controls. Windows supplies the built-in sound bank; the sound bank itself is not distributed in this repository.

## Build from source

The build targets 64-bit Windows. It needs Python with Tkinter, Node.js, npm, PyInstaller, and the Windows x64 FluidSynth 2.6.3 release. Prepare the local dependencies from PowerShell in the project directory:

```powershell
New-Item -ItemType Directory -Force .build-deps | Out-Null
py -m pip install --target .build-deps pyinstaller==6.22.3
npm install --prefix .build-deps spessasynth_core@4.4.16 esbuild@0.28.2
Copy-Item (Get-Command node.exe).Source .build-deps/node.exe
Copy-Item convert_soundfont.mjs .build-deps/convert_soundfont_source.mjs
& .build-deps/node_modules/.bin/esbuild.cmd .build-deps/convert_soundfont_source.mjs --bundle --platform=node --format=esm --outfile=.build-deps/convert_soundfont.mjs
```

Download the official `fluidsynth-v2.6.3-win10-x64-cpp11.zip` release from FluidSynth and extract its `bin` folder to `.build-deps/fluidsynth`. This folder must contain `libfluidsynth-3.dll`, `SDL3.dll`, and `sndfile.dll`. Then build the app and installer:

```powershell
$env:PYTHONPATH = (Resolve-Path .build-deps).Path
py -m PyInstaller --noconfirm 'Digital Piano.spec'
py -m PyInstaller --noconfirm 'Digital Piano Setup.spec'
```

The installer is created as `dist/Digital Piano Setup.exe`. Building requires the dependencies above; the installer bundles the runtime dependencies for the end user.

## Third-party notices

See `licenses/NOTICE.txt` and the accompanying license files for bundled components. Windows provides the piano sound bank on the end user's machine. No license for the project's own source code has been specified.
