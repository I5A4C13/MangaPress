# MangaPress 2.0 Preview

Make reading copies and phone-friendly videos from a local comic collection.
**[Download the Windows x64 preview](https://github.com/I5A4C13/MangaPress/releases/download/v2.0.0-preview.2/MangaPress-2.0.0-preview.2-Windows-x64.zip)** · [All releases and checksums](https://github.com/I5A4C13/MangaPress/releases)

Preview 2 includes FFmpeg and FFprobe. The source archives require a development environment.

![MangaPress with book and video export controls](screenshot.png)

## Getting started

1. Extract the entire archive to a new folder and run MangaPress.cmd.
   Keep the runtime folder intact. No system installation is required.
2. Drag a folder into Source folder or click Browse. Pick an export folder
   outside the source, or enable Save beside originals.
3. Switch on Comic books, Animations & video, or both. Preview files is
   read-only. Select a row for the filenames, order and destination.
4. Use Export selected for a sample. Verify playback on your phone before
   using Export all. Only ready items in this preview are included.
   When you change a folder or option, preview again.

## Comic books

- Each folder contributes only its own still images. Subfolders stay separate.
  Number pages in order. Star_1.jpg, Star_2.png and Star_10.webp produce
  Star.pdf. Plain page numbers use the folder name.
- JPG/JPEG, PNG and static WebP can be mixed. Other supported single-image
  inputs include GIF, BMP, TIFF and AVIF when decodable. Check unsupported
  files, duplicate pages, versions or ambiguous titles before exporting.
- Turn on Allow mixed sizes only after confirming different long edges are
  intentional. Each page keeps its own dimensions. Transparent areas are white
  in PDF. Ordinary JPEG images can pass through without re-encoding.
- Extra smooth doubles each pixel dimension, uses more memory and makes
  larger PDFs. Leave it off to retain original pixels. CBZ stores original
  image files under sequential names.
- Rename matching old books is off by default. It checks old folder-named
  PDF/CBZ exports page by page before changing filenames only.

## Animations & video

- Animated GIF, WebP and APNG, including animations named .png, stay out of
  books. Each becomes one MP4 of one cycle. No frame images are written.
  The app checks the frame count and available per-frame delays.
- WebM, MP4, MOV, MKV and other recognized videos can be converted.
  New encodes use H.264, 8-bit 4:2:0 and CRF 17. Video transcodes are capped at 60 fps. Large video frames fit
  within 3840 by 2160 or the portrait equivalent. Odd dimensions are padded
  to even dimensions. Audio tracks are kept as compatible AAC or converted
  to AAC, up to stereo per track. Subtitles and cover art are not exported.
- Standard compatible MP4 files are kept in place or copied without encoding
  to a separate destination. Compatible H.264 video can be reused while
  changing the container or audio. Compatibility is estimated from stream
  metadata. Device support varies, especially for HEVC and high resolutions.
- MP4 files go beside the corresponding book and keep the source stem.
  An incompatible MP4 converted in place gets an (H264) suffix. Conflicting
  output names are skipped. Existing destinations are never replaced.
- Existing books do not block video exports and the reverse is also true.
  Check the details of any item on hold. Use a new output folder to create
  another copy. A changed preview or failed timing check requires review.

Use trusted local folders. Drive roots and reparse points are excluded.
Everything runs locally. Original images and videos stay untouched.
This is an unsigned preview. See THIRD_PARTY.md for bundled software.

## Run from source

Use Python 3.14 on Windows x64 and install the pinned dependencies from
`requirements.txt`. For source tests place the matching FFmpeg 9.1 executables
in `dist/tools` or `runtime/tools`. Run `python -m unittest -v test_reader test_media`.
Tests use synthetic files. Run `python build.py` to build a standalone ZIP
and a SHA-256 checksum in `dist`. The build verifies all downloads before use.

The default command line previews books only. Add `-Videos` to include media,
or `-VideoOnly` for MP4 only. To export a single item, repeat the same preview
command with `-Write -Group` and the identifier from its Ready line.

```powershell
.\Reader.ps1 -Source 'C:\Comics\Volume 01' -OutputDir 'C:\Reading' -Videos
```

See [the included third-party notices](THIRD_PARTY.md).
