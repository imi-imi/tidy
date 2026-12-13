<img src="assets/logo_dark.png" width="96" alt="tidy logo">

# tidy

**Made for Creatives.** Bulk rename files and folders, and sort files into folders by name. Built for 3D artists, photographers, sound designers and video editors, and handy for everyday files too.

Currently, tidy has Workflows for everyday files, as well as specialties such as:
- **3D Art**
- **Photography**
- **Audio & SFX**
- **Video & VFX**

[![Download tidy.exe for Windows](https://img.shields.io/badge/Download-tidy.exe%20for%20Windows-2563eb?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/imi-imi/tidy/releases/latest/download/tidy.exe)
[![Download tidy.dmg for Mac](https://img.shields.io/badge/Download-tidy.dmg%20for%20Mac-2563eb?style=for-the-badge&logo=apple&logoColor=white)](https://github.com/imi-imi/tidy/releases/latest/download/tidy.dmg)

No install needed on Windows: download it and double-click. On a Mac, open the dmg and drag tidy into Applications.

| Light | Deep Slate | Dark |
|---|---|---|
| ![tidy in light mode](assets/screenshot_light.png) | ![tidy in Deep Slate mode](assets/screenshot_slate.png) | ![tidy in dark mode](assets/screenshot_dark.png) |

## Download

**[Download tidy.exe](https://github.com/imi-imi/tidy/releases/latest/download/tidy.exe)** (Windows). No install and no Python needed: download it and double-click. All versions are on the [Releases page](https://github.com/imi-imi/tidy/releases). [Code signing policy](CODE_SIGNING_POLICY.md).

Windows may show "Windows protected your PC" the first time, because the exe isn't signed. Click **More info > Run anyway**.

**[Download tidy.dmg](https://github.com/imi-imi/tidy/releases/latest/download/tidy.dmg)** (Mac, Apple Silicon and Intel, macOS 11 or newer). Open it and drag **tidy** onto the **Applications** folder.

The first time you open it, your Mac says it can't check tidy for malware, because tidy isn't registered with Apple (that costs $99 a year). To open it anyway:

1. Open tidy once and click **Done** (or **OK**) on the warning.
2. Open **System Settings > Privacy & Security**, scroll down, and click **Open Anyway** next to "tidy was blocked".
3. Confirm with your password. After that, tidy opens normally.

On macOS 14 or older you can instead right-click tidy in Applications, choose **Open**, then **Open** again.

## Features

**Home and layout**
- tidy opens on **Home**: pick Rename Files, Rename Folders or Create Folders, or drop files or a project folder and tidy asks which one to use. The **Home** tab, first in the row of tabs, goes back
- **Layout** switch at the right of the tabs: **Columns** (rename boxes on the left, the list on the right) or **Stacked** (everything top to bottom). tidy remembers your choice. Create Folders keeps its own layout either way
- The bar under each list shows which folder the files are in, with an **Open** button. The Location column only shows when the files come from more than one folder

**Workflows**
- The first time tidy opens it asks **Choose your Workflow**: General, 3D Art, Photography, Audio & SFX or Video & VFX
- A Workflow fills in starting suggestions for that kind of work. Nothing is locked: change any box, or switch Workflow any time with the button at the top right
- Switching Workflow loads its starter preset into the Rename Files boxes (General empties them)
- tidy remembers your last Workflow, the last preset you loaded (starter or your own) and what's in the Rename Files boxes, and puts them back next time it opens
- Each Workflow (except General) comes with one built-in **starter preset** based on the most widely used naming in that field:
  - 3D Art: type prefixes, `Barrel.fbx` → `SM_Barrel.fbx`, `Barrel_Normal.png` → `T_Barrel_Normal.png`
  - Photography: date first, `IMG_0042.CR3` → `2026-03-14_0042.CR3`, and Create Folders makes a folder per day
  - Audio & SFX: UCS style (Universal Category System, the sound library standard), adds your `_CreatorID_SourceID` to the end
  - Video & VFX: show, scene, shot and version, adds `_v001`, and Create Folders makes a folder per shot (`AGM_067_0010_comp_v001.nk` goes into `AGM_067_0010`)
- The Presets menu shows the starter plus presets you saved in that Workflow. Tick **Show presets from all Workflows** in the Workflow menu to see everything

**Rename Files**
- Add a prefix or suffix (suffixes go before the extension: `Barrel` + `_LOD0` = `Barrel_LOD0.fbx`)
- Find and replace text anywhere in the name
- **Prefix by type:** a different prefix per file type, like `SM_ .fbx .obj, T_ .png .tga`. Files that already have it are skipped
- `{date}` in any box becomes the file's date, like `2026-03-14`
- Frame numbers in image sequences stay at the end: `plate.1001.exr` + `_v001` = `plate_v001.1001.exr`
- Characters Windows doesn't allow in names (like `: ? * /`) become `_`, so a rename never fails halfway
- Live preview: changes show in green before anything is touched
- **Presets:** save a rename setup under your own name and load it again on any tab. Presets are saved only on your computer
- Name clash warning: if the new name is already taken, the preview shows it in yellow with the real name it will get (like `Barrel (1).fbx`)

**Rename Folders**
- Same rename tools for folders that already exist
- Add one folder at a time, or every folder inside a parent folder

**Create Folders**
- Groups files into folders by name similarity (`SM_Barrel_01.fbx` and `T_Barrel_Normal.png` both go into `Barrel/`)
- Or group by prefixes you type in
- Can ignore prefixes like `SM_`, `T_`, `M_` when comparing (the 3D Art Workflow fills these in, editable)
- Move or copy, choose where the folders go, and rename the folders as they're made

**Everywhere**
- **About:** who made tidy and the version number (top right)
- **Theme:** the icon button at the top right picks System, Light, Deep Slate or Dark. System follows your Windows or Mac setting. Your choice is remembered
- **Update notice:** on launch tidy quietly checks GitHub for a newer version. If there is one, a small "tidy X is out" link shows at the bottom. Nothing shows if you are up to date or offline
- Files that were moved, renamed or deleted outside the app show in red and are skipped
- The list clears after each run
- **Undo Last Action** puts everything back
- **Drag and drop:** drop files or folders from File Explorer or Finder onto the window to add them to the tab you're on

## For developers

You only need this if you want to run tidy from the source code or build the exe yourself. To just use tidy, download `tidy.exe` above.

**Run from source:** needs Python 3.8+ (tkinter comes with the standard Windows and Mac installers). No other installs.

```
python tidy.py
```

**Run the tests:** automatic checks for the rename and grouping logic live in `tests/`. GitHub runs them on every pull request (a green check means they passed). To run them yourself:

```
python -m unittest discover tests
```

**Build the exe yourself:**

1. Install Python from [python.org](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.
2. Double-click `build_exe.bat`.
3. `tidy.exe` appears in the same folder.

**Build the Mac app yourself:** on a Mac with Python from [python.org](https://www.python.org/downloads/), run `bash tools/build_mac.sh`. `dist/tidy.dmg` appears.

Official releases (`tidy.exe` and `tidy.dmg`) are built automatically by GitHub whenever `VERSION` changes.

### Project files

| File | What it is |
|---|---|
| `tidy.py` | The whole app |
| `build_exe.bat` | One-click Windows .exe build (uses PyInstaller) |
| `tools/build_mac.sh` | Mac build: `tidy.app` wrapped in `tidy.dmg` (uses PyInstaller) |
| `VERSION` | The current version. Changing it publishes a new release |
| `tests/test_tidy.py` | Automatic checks for the rename, clash and grouping logic |
| `.github/workflows/tests.yml` | Runs the tests on GitHub for every pull request |
| `.github/workflows/release.yml` | Builds `tidy.exe` and `tidy.dmg` on GitHub and publishes it as a Release whenever `VERSION` changes |
| `assets/` | Logo (light and dark), `tidy.ico` for the exe, screenshots |
| `tools/make_logo.py` | Draws the logo and `tidy.ico` (needs cairocffi) |
| `tools/make_images.py` | Regenerates the rounded UI pieces and logos embedded in `tidy.py` from the colors in `PALETTES` (needs Pillow + cairocffi) |

## Code signing policy

See [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md): what gets signed, who approves releases, and the privacy policy.

## License

[MIT](LICENSE). Free to use, share and change, as long as the copyright notice stays with it. It comes with no warranty.
