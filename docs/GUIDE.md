# tidy guide

Everything tidy can do, in one place. For the short version, see the [main page](../README.md).

**Contents**
- [Install](#install)
- [Home and layout](#home-and-layout)
- [Rename Files](#rename-files)
- [Rename Folders](#rename-folders)
- [Create Folders](#create-folders)
- [Find Duplicates](#find-duplicates)
- [Workflows](#workflows)
- [Presets](#presets)
- [Everything else](#everything-else)
- [For developers](#for-developers)

## Install

### Windows

1. **[Download tidy.exe](https://github.com/imi-imi/tidy/releases/latest/download/tidy.exe)**. All versions are on the [Releases page](https://github.com/imi-imi/tidy/releases).
2. Double-click it. No install and no Python needed.

Windows may show "Windows protected your PC" the first time, because the exe isn't signed. Click **More info > Run anyway**.

### Mac

1. **[Download tidy.dmg](https://github.com/imi-imi/tidy/releases/latest/download/tidy.dmg)** (Apple Silicon and Intel, macOS 11 or newer).
2. Open it and drag **tidy** onto the **Applications** folder.

The first time you open it, your Mac says it can't check tidy for malware, because tidy isn't registered with Apple (that costs $99 a year). To open it anyway:

1. Open tidy once and click **Done** (or **OK**) on the warning.
2. Open **System Settings > Privacy & Security**, scroll down, and click **Open Anyway** next to "tidy was blocked".
3. Confirm with your password. After that, tidy opens normally.

On macOS 14 or older you can instead right-click tidy in Applications, choose **Open**, then **Open** again.

## Home and layout

- tidy opens on **Home**: pick Rename Files, Rename Folders, Create Folders or Find Duplicates, or drop files or a project folder and tidy asks which one to use. The **Home** tab, first in the row of tabs, goes back.
- The **Layout** switch at the right of the tabs picks **Columns** (rename boxes on the left, the list on the right) or **Stacked** (everything top to bottom). tidy remembers your choice. On Create Folders, Group by and Output stay side by side on top, and Columns puts the folder name boxes beside the preview.
- **Text size:** the **Aa** button at the top opens a slider from 80% to 150%, in 10% steps, and tidy remembers it. 100% is the size recommended for your screen (on Windows, it follows the display scale Windows recommends). Only the text you read gets bigger (lists, boxes, labels and hints). The window, buttons and tabs keep their size. You can also use Ctrl (Cmd on a Mac) with + and -.
- The bar under each list shows which folder the files are in, with an **Open** button. The Location column only shows when the files come from more than one folder.

## Rename Files

The Rename box has three groups: **Add to the name**, **Find & replace** and **Rename all**.

- **Prefix and suffix:** add text to the start or end of every name. Suffixes go before the extension: `Barrel` + `_LOD0` = `Barrel_LOD0.fbx`.
- **Prefix by type** (3D Art Workflow): a dropdown with **SM_** (meshes: .fbx, .obj, .blend...), **T_** (textures: .png, .tga, .exr...) and **M_** (materials: .mat, .sbsar). Tick the file types each prefix goes on, so `Barrel.fbx` becomes `SM_Barrel.fbx`. Files that already start with it are skipped. It also shows in other Workflows when a preset uses it.
- **Find and replace:** change text anywhere in the name.
- **Rename all:** type a **New name** like `BirthdayParty` and every file gets it plus a number: `BirthdayParty_001.jpg`, `BirthdayParty_002.jpg`... Add prefix, Add suffix, Prefix by type and `{date}` still work (`{date}_` as prefix gives `2025-06-14_BirthdayParty_001.jpg`). Find & replace is turned off while Rename all has a name.
  - **Numbers** picks how numbers look (`_001`, `_01`, `-001` or ` 001`; more digits if there are over 999 files) and the order: **Name order (A to Z)** or **Oldest first (date taken)**. The preview lists the files in that order.
  - Frames of an image sequence share one number and keep their frame numbers: `plate.1001.exr` becomes `Shot_001.1001.exr`.
  - Rename Folders has Rename all too.
- **`{date}`** in any box becomes the file's date, like `2026-03-14`. **Date from** (shown in the Photography Workflow, or once a box has `{date}`) picks which date:
  - **Date taken** (default): the day the photo was taken, read from the camera's info inside the file (JPG, HEIC, PNG, WebP, TIFF and most raw files like CR2, CR3, NEF, ARW, DNG). Files without it use their date modified.
  - **Date modified:** when the file was last changed. Photos copied or downloaded from a phone or the cloud often all get the same date modified, so Date taken usually works better.
  - **Date created:** when the file arrived on this computer. Copying or downloading resets it, so it's often the copy date.
  - **Today:** today's date for every file.
  - With Date taken, the line under the preview says how many files have no date taken (videos, screenshots, edited exports), so you know which ones used their date modified.
- **`{time}`** becomes the file's time of day, like `18-05-09`, from the same place as `{date}`. Handy for photos taken on the same day: `{date}_{time}` gives `2026-03-14_18-05-09.jpg`.
- **`{folder}`** becomes the name of the folder the file is in: `{folder}_` as a prefix turns `IMG_0042.jpg` in `Wedding` into `Wedding_IMG_0042.jpg`. It works in Rename Folders too (the folder's parent).
- **Frame numbers** in image sequences stay at the end: `plate.1001.exr` + `_v001` = `plate_v001.1001.exr`. A frame number has 3 digits or more, so a decimal like the `.5` in `report 2.5.pdf` is just part of the name.
- **Double endings** like `.tar.gz` count as one: `backup.tar.gz` + `_v1` = `backup_v1.tar.gz`.
- **Live preview:** changes show in green before anything is touched.
- **Name clash warning:** if a new name is already taken, the preview shows it in yellow with the real name it will get (like `Barrel (1).fbx`).
- **Names that swap or shift are fine:** a name that another file in the list is giving up is free. Renumbering `shot_001`, `shot_002`... or replacing `v1` with `v2` while a `v2` becomes `v3` just works, and Undo puts them all back.
- **Safe names:** characters Windows doesn't allow (like `: ? * /`) become `_`, so a rename never fails halfway. A new name longer than 255 characters (the most Windows and Macs allow) shows in yellow as too long, and that file is skipped.

## Rename Folders

- The same rename tools, for folders that already exist.
- Add one folder at a time, or every folder inside a parent folder.

## Create Folders

Sort loose files into folders based on their names.

- **By name:** files with similar names go together. `SM_Barrel_01.fbx` and `T_Barrel_Normal.png` both go into `Barrel/`.
- **By prefix:** or group by prefixes you type in.
- **By date:** one folder per month (`2026-03`), day (`2026-03-14`) or year (`2026`). Click **by month** next to Date to pick. Photos use their date taken; other files, and photos without one, use their date modified.
- **By file type:** files go into **Images**, **Video**, **Audio**, **Documents**, **3D**, **Archives** or **Other**. Good for clearing out a Downloads folder.
- **Ignore prefixes** like `SM_`, `T_`, `M_` when comparing names (the 3D Art Workflow fills these in, and you can edit them).
- **Move or copy** the files, choose where the new folders go, and rename the folders as they're made.

## Find Duplicates

Find copies of the same file and clear out the extras. The tab is called **Duplicates**.

- **Find copies by:** tick what files must share to count as copies. Tick more than one and they must share all of them.
  - **Same contents** (the default, and the safe one): tidy compares what's inside the files byte for byte, so `Barrel.fbx` and `Exports/Barrel_final.fbx` match if they're the same file. Two different photos never match, even if they're the same size.
  - **Same name:** `IMG_0042.jpg` and `IMG_0042 (1).jpg` match, whatever is inside them. Upper and lower case don't matter, but the file type does, so a photo's RAW and JPEG are never treated as copies.
  - **Same size:** quick, but different files can be the same size by chance.
  - **Same date taken:** photos taken in the same second, from the photo's own info (Exif). Catches an edited or re-saved copy of a photo. Files without a date taken are left out.
  - Without Same contents, tidy shows a yellow note: the files may not be exact copies, so check them before cleaning up.
- **Look before you clean up:** right-click a file and pick **Open** to see it, or **Show in File Explorer** (Mac: **Show in Finder**) to see where it is. This works in every tool's list.
- Empty files are left out.
- **Subfolders** are included by default, since copies often hide in other folders.
- **Which copy stays:** the one without "copy" or "(1)" in its name, then the oldest. Double-click any file in the list to keep that one instead.
- **Where the extras go:** the **Recycle Bin** (Mac: **Trash**), where you can put them back, or one **Duplicates** folder in the folder you scanned, which **Undo** can move back. USB sticks and network drives have no Recycle Bin, so use the Duplicates folder there.
- Big folders are checked in the background: with Same contents, tidy only reads files that have the same size, so it stays quick.

## Workflows

A Workflow sets tidy up for a kind of work. The first time tidy opens it asks **Choose your Workflow**:

| Workflow | Good for |
|---|---|
| General | Everyday files. Starts with empty boxes |
| 3D Art | Game and 3D assets: meshes, textures, materials |
| Photography | Camera photos and raw files |
| Audio & SFX | Sound effects and sound libraries |
| Video & VFX | Shots, plates, comps and renders |

- A Workflow fills in starting suggestions. Nothing is locked: change any box.
- Switch Workflow any time with the button at the top right. Switching loads that Workflow's starter preset into the Rename Files boxes (General empties them).
- tidy remembers your last Workflow, the last preset you loaded and what's in the Rename Files boxes, and puts them back next time it opens.

## Presets

A preset is a saved rename setup you can load again on any tab.

### Starter presets

Each Workflow (except General) comes with one built-in starter, based on the most widely used naming in that field:

- **3D Art:** type prefixes. `Barrel.fbx` → `SM_Barrel.fbx`, `Barrel_Normal.png` → `T_Barrel_Normal.png`
- **Photography:** date first. `IMG_0042.CR3` → `2026-03-14_0042.CR3`, and Create Folders makes a folder per day
- **Audio & SFX:** UCS style (Universal Category System, the sound library standard). Adds your `_CreatorID_SourceID` to the end
- **Video & VFX:** show, scene, shot and version. Adds `_v001`, and Create Folders makes a folder per shot (`AGM_067_0010_comp_v001.nk` goes into `AGM_067_0010`)

### Your own presets

- Set up the boxes the way you like, open **Presets** and save it under your own name.
- The Presets menu shows the starter plus the presets you saved in that Workflow. Tick **Show presets from all Workflows** in the Workflow menu to see everything.
- Presets are saved only on your computer.
- **Share presets:** in the Presets menu, **Export my presets to a file...** saves all your own presets as one small file (`tidy presets.json`). Send it to a teammate or copy it to another computer, and **Import presets from a file...** adds them there. If a preset with the same name already exists, tidy asks whether to replace it or keep yours. The file holds only the preset names and what's in the boxes.

## Everything else

- **Drag and drop:** drop files or folders onto the window to add them to the tab you're on.
- **Undo Last Action** puts everything back: renamed and moved items get their old names and places, and copies go to the Recycle Bin (Mac: Trash), so you can still get one back if you changed it. On a drive with no Recycle Bin (USB sticks, network drives), a copy is removed only if it's still exactly the same as the original; one you changed stays put. A big Undo shows a progress bar and a **Cancel** button: Cancel stops between files, and pressing Undo again puts back the rest.
- **Keyboard shortcuts** (Ctrl on Windows, Cmd on a Mac): **Ctrl+O** adds files (a folder in Rename Folders), **Ctrl+Enter** presses the tab's main button, **Ctrl+Z** is Undo Last Action (while you're typing in a box it's left alone), and **Esc** cancels a running job. **Ctrl +** and **Ctrl -** change the text size.
- **Missing files:** files that were moved, renamed or deleted outside tidy show in red and are skipped.
- The list clears after each run.
- **Theme:** the icon button at the top right picks System, Light, Deep Slate or Dark. System follows your computer's setting. Your choice is remembered.
- **Updates:** on launch tidy quietly checks GitHub for a newer version. If there is one, a window asks if you want it. **Update now** downloads it from tidy's GitHub release, checks it's the exact file published there, swaps it in for your copy and restarts tidy. (If GitHub lists nothing to check the file against, you get **Download update** instead.) Your presets and settings stay. If tidy can't change its own folder (for example it's in Program Files, or you're running it straight from the dmg on a Mac), you get **Download update** instead, which downloads tidy.exe (Windows) or tidy.dmg (Mac) for you to open. **Later** asks again next time, and **Skip this version** stops asking until the next one. A small "tidy X is out" link also stays at the bottom: clicking it while the window is open just brings that window to the front. Nothing shows if you're up to date or offline. To look yourself any time, click the blue **↻ Check for updates** link at the bottom right: it says "You're on the latest version", or opens the update window if there's a newer one (this works even with the launch check turned off). To turn the launch check off or on, open **About** and use the **Check for updates when tidy opens** tick box.
- **Popups stay in front:** the update window, questions and messages always stay on top of tidy until you answer them or click the **✕** at the top right. Clicking tidy's window or switching to another app and back never hides them.
- **About** (top right) shows who made tidy and the version number.

## For developers

You only need this if you want to run tidy from the source code or build it yourself.

**Run from source:** needs Python 3.8+ (tkinter comes with the standard Windows and Mac installers). No other installs.

```
python tidy.py
```

**Run the tests:** automatic checks for the rename and grouping logic live in `tests/`. GitHub runs them on every pull request (a green check means they passed).

```
python -m unittest discover tests
```

**Check every screen opens:** `python tidy.py --self-check` opens tidy, visits every page in every theme and both layouts, and closes again, without touching your settings. It prints nothing if all is well. GitHub runs it on every pull request against a freshly built `tidy.exe` and `tidy.app`.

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
| `.github/workflows/release.yml` | Builds `tidy.exe` and `tidy.dmg` on GitHub and publishes them as a Release whenever `VERSION` changes |
| `assets/` | Logo (light and dark), `tidy.ico` for the exe, screenshots |
| `docs/GUIDE.md` | This guide |
| `tools/make_logo.py` | Draws the logo and `tidy.ico` (needs cairocffi) |
| `tools/make_images.py` | Regenerates the rounded UI pieces and logos embedded in `tidy.py` from the colors in `PALETTES` (needs Pillow + cairocffi) |
