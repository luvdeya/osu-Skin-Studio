# osu! Skin Studio

An offline desktop app for mixing osu! skins. No browser, no internet, no outside database:
everything is stored in a local folder on your computer.

## Run it
1. Install Python 3.10+ from python.org (tick "Add Python to PATH").
2. In this folder: `pip install -r requirements.txt`
3. `python main.py`

## Run regression tests
From this folder, run `python -m unittest discover -s tests -v`.

## Build or install (Windows)
Double-click `build_exe.bat` to build the portable app in `dist\OsuSkinStudio\`. If Inno Setup 6 or 7 is installed, the same script also creates `dist\OsuSkinStudio-Setup.exe`. The installer is per-user, adds a Start Menu shortcut, offers an optional desktop shortcut, and includes an uninstaller. The portable build remains available if you prefer not to install it. Get Inno Setup from [jrsoftware.org/inno-setup/downloads](https://jrsoftware.org/inno-setup/downloads). The app's bundled Inter and Source Sans 3 fonts work without installing system fonts; their SIL Open Font License notices are included in `assets/fonts`. If the build fails, see `build_log.txt`.

## How to use
- **HUD tab**: score/combo numbers, hit circle numbers, hit results and health bar. **Generate numbers from a font…** makes number images from any installed font (or a .ttf/.otf you load) with fill, gradient and outline. Number spacing (HitCircleOverlap / ScoreOverlap / ComboOverlap) is saved to skin.ini and shown in the preview.
- **Sound previews** have play/pause, stop and a seek bar; WAV, MP3 and OGG Vorbis files are supported.
- **Playfield tab**: tick elements to hide (slider end circles and cursor particles are hidden by default), add a playfield border overlay (style, thickness, colors, shading, size) with a live preview, and open the **HUD editor**.
- **HUD editor** (own window): drag score, accuracy, combo, health bar, key counter and more around a 1366x768 screen; set scale, anchor and origin. Saved as `MainHUDComponents.json` in the skin (osu!lazer layout). Skins you import bring their own layout, which you can copy.
- **Library**: browse imported skins or cursors in separate sections. The single context-sensitive import button opens skin sources or, in Cursors, cursor/trail image preview choices. Search by name, preview entries, and use parts in the current project.
- **Build tab**: click any box (grey X = empty) to open that part's visual library. Sounds have a preview button.
  - Cursor ▸ **Recolor…**: overlay color or 2-5 color gradients (linear, reflected, radial, sweep, hard bands/rings) with adjustable shares.
  - Sounds ▸ **Swap ALL sounds…** / **Swap all hitsounds…** pick a source skin.
  - Right side shows your hit circle and an animated mock gameplay scene.
- **Sound tiles**: click a tile to play it, click again to stop. Applause and fail get a seek bar; short sounds don't. Hitsound tiles play the normal hit. WAV previews get a gentle fade baked into a cached copy, and OGG Vorbis previews are decoded to cached WAV for playback.
- **Slider Reverse Arrow** is swappable in the Sliders group.
- Cursors are paired with their trails; new/recolored cursors prompt you to save unless a match exists.
- **Follow Points** (Build tab): Build and picker tiles show a static, most-visible follow-point frame without hit circles; hover still gives the tile itself a subtle lift.
- **Create ▸ Skin.ini**: quick fields plus the raw skin.ini, which you can edit directly (instant, no lag); the text is what gets exported.
- **Look**: choose osu! Dark, cool slate-blue Dark, Rose Dark, Ocean Dark, Amethyst Dark, Light, Grey Scale, osu! Colors, Match Windows, or Dynamic (skin colors). The workspace background uses a subtle, slowly shifting theme-colored gradient that pauses while the window is hidden or minimized. Startup sizing adapts to the available screen area so the preview panel stays in view. Library and part-picker tiles get a subtle whole-card lift, accent tint and preview pop on hover; pages fade in.
- **Create ▸ Skin.ini**: skin name, author, combo colors, slider colors.
- **Save WIP** (folder or .zip, unnamed = "Untitled <date time>") / **Open WIP** / **Export .osk**.
- Top right: theme picker and volume (hover the speaker for a vertical slider that stays up for a moment, or scroll).

## Where is my data?
Windows: `%APPDATA%\osu-skin-studio` (library.db, assets/, WIP/). Data from previous releases is moved over automatically on first launch. The current path is shown on the About tab too.

Made entirely with AI; the requester claims credit only for the idea.
- **Results Screen** (Build tab, Screens group): swaps every `ranking-*` image at once (panel, grades, graph, accuracy, max combo, title…).
- **Skin Library ▸ Use…**: take just the combo colors, slider colors, number spacing, HUD layout, cursor & trail, sounds or results screen from a skin, or start from it as your **base** (every file, its skin.ini, colors, spacing and HUD layout). Skins imported before v0.2 need re-importing to bring all their files.
- **Cursor ▸ Recolor… & resize**: *Tint* mode keeps the cursor's detail while recoloring; each of cursor and trail has its own size slider.
- **Spinner** (images) and **Spinner Sounds** are swappable in Hit Objects / Sounds; **Slider Ticks** in Sliders. Skins imported since v0.2 pick up new parts automatically on startup.
