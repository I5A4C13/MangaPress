# Third-party software

The Windows x64 release bundles an isolated runtime. Its files and licenses
are distributed with the archive. Keep the runtime directory intact.

| Component | Version | License location in the portable archive |
| --- | --- | --- |
| [CPython for Windows](https://www.python.org/downloads/release/python-31411/) | 3.14.11 | runtime/LICENSE.txt |
| [Pillow](https://pypi.org/project/pillow/13.0.0/) | 13.0.0 | runtime/packages/pillow-13.0.0.dist-info/licenses/LICENSE |
| [ReportLab](https://pypi.org/project/reportlab/5.1.3/) | 5.1.3 | runtime/packages/reportlab-5.1.3.dist-info/licenses/LICENSE |
| [pypdf](https://pypi.org/project/pypdf/7.4.0/) | 7.4.0 | runtime/packages/pypdf-7.4.0.dist-info/licenses/LICENSE |
| [charset-normalizer](https://pypi.org/project/charset-normalizer/3.5.3/) | 3.5.3 | runtime/packages/charset_normalizer-3.5.3.dist-info/licenses/LICENSE |

Additional license notices for fonts bundled with ReportLab are in
runtime/packages/reportlab/fonts. The Windows runtime search path is
configured in runtime/python314._pth. The build script checks SHA-256 for
the Python archive and the four wheel downloads before extraction.

## FFmpeg tools

This release includes the unmodified ffmpeg.exe and ffprobe.exe from
[Gyan's FFmpeg 9.1 Windows essentials build](https://github.com/GyanD/codexffmpeg/releases/tag/9.1).
MangaPress launches them as separate programs. See `runtime/tools/LICENSE`
for the GPL v3 license and `runtime/tools/README.txt` for the build
configuration, source revision and library versions. The build identifies
[FFmpeg revision 74e4393595](https://github.com/FFmpeg/FFmpeg/commit/74e4393595).
The archive checksum is pinned in build.py.
