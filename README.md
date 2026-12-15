# MangaPress

Turn numbered image folders into reading copies on Windows. Preview the page order, then export all ready titles as **PDF** or **CBZ** in one click. Everything runs locally.

## Download

**[Download MangaPress 1.2.1 for Windows x64](https://github.com/I5A4C13/MangaPress/releases/download/v1.2.1/MangaPress-1.2.1-Windows-x64.zip)** · [All releases and checksums](https://github.com/I5A4C13/MangaPress/releases)

Extract the entire archive and double-click **MangaPress.cmd**. Keep the runtime folder beside the launcher. The Windows x64 release includes Python and the required libraries. The source code archives require a development environment.

![MangaPress showing empty source and export fields, in-place saving, optional renaming, PDF and CBZ options](screenshot.png)

## Make a reading copy

1. Choose a **Source folder**. This can be one comic or a parent folder containing many comics.
2. Choose an **Export folder** outside the source, or check **Save next to the original images**.
3. Choose **PDF** or **CBZ** and click **Preview files**. This step is read-only.
4. Check the titles. Click a title to inspect its page order, dimensions and destination.
5. Click **Export all** once. With renaming enabled, the button changes to **Export & rename** or **Rename all** when a match is found. Existing targets and titles on hold are skipped.

For example, a folder named `Volume 01` containing `10.png`, `1.png` and `2.png` produces `Volume 01.pdf` in the order **1, 2, 10**. If you select a parent folder, the export preserves its subfolders.

Shared titles in the image names take priority. For example, `Star_01.png` and `Star_02.png` produce `Star.pdf`. Plain page numbers use the folder name.

To rename earlier folder-named exports, use the same source and destination, check **Rename matching old books**, and preview again. Select a title marked **Rename** to check the old and new filenames before applying the batch. Only matching books can be renamed and their internal metadata stays unchanged. Existing target files are never replaced.

Each folder contributes only its own pages. If `Volume 01` has three images and its `Extras` subfolder has two, you get a three-page `Volume 01.pdf` and a two-page `Extras/Extras.pdf`. The same rule applies to CBZ at any depth. An existing book only blocks its own output.

| Format | What goes into the book |
| --- | --- |
| PDF | One image per page, original proportions and pixel dimensions, with a request for smooth zoom. Transparent pixels are composited on white. Ordinary JPEG streams pass through without recompression. |
| PDF with Extra smooth | Bicubic interpolation doubles both dimensions. Try it if your viewer still shows blocky edges. It uses more memory and can make files much larger without restoring missing detail. |
| CBZ | Unchanged image file contents in a ZIP archive with sequential entry names. |

## What the preview checks

- Use one title per folder and number each page. The app reads JPG, JPEG, PNG and WebP.
- Duplicate page numbers, inconsistent names, different image formats or long-edge sizes, or unsupported files can put a title on hold.
- The app cannot recognize different stories by looking at the artwork. Check the preview even when all titles are ready.
- Existing output names are protected. Select another destination to make a second version. The app never changes original images.
- Export checks the preview again using paths, names, file sizes, modification times and zoom settings. Newly added titles are excluded until the next preview.
- Choose full folder paths. Drive roots, symbolic links and other reparse points are excluded. Use local folders with the files fully available.
- Each book is assembled in memory. Very large titles can require substantial RAM. Start with the default PDF mode.

## Run from source

Use Windows x64, Windows PowerShell 5.1 and Python 3.14. From the repository root, in a Python environment with `python.exe` on PATH, run the following commands.

```powershell
python -m pip install -r requirements.txt
python -m unittest -v test_reader
.\MangaPress.cmd
```

To preview from the command line, supply full paths. To export just one title, repeat the command with `-Write -Group` and the ID shown in that preview.

```powershell
.\Reader.ps1 -Source 'C:\Comics\Volume 01' -OutputDir 'C:\Reading'
```

## Build the portable release

Run `python build.py`. It checks the SHA-256 of the official Python embeddable archive and each dependency wheel before extracting them. It creates the ZIP and checksum list in `dist`. The build uses a fixed list of app files. See [third-party notices](THIRD_PARTY.md) for the bundled components.
