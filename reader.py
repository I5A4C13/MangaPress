import tempfile
import gc, json, argparse, hashlib, os, re, stat, sys, zipfile
from pathlib import Path
from io import BytesIO

# Isolated Windows Python does not add the script directory to sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media
import timing
from PIL import Image, ImageOps
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader
from reportlab import rl_config
from pypdf import PdfReader, PdfWriter
from pypdf.generic import BooleanObject, NameObject

rl_config.useA85 = False
def check(path):
    for item in [*reversed(path.parents), path]:
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f'Links and reparse points are not supported: {item}')

def key(p):
    natural = tuple(int(s) if i % 2 else s.casefold()
                    for i, s in enumerate(re.split('([0-9]+)', p.name)))
    # Keep equal numbers (1, 01) in a reproducible order across scans.
    return natural, len(p.name), p.name.casefold(), p.name

def page_rgb(original):
    rgb = ImageOps.exif_transpose(original)
    if 'A' in rgb.getbands() or 'transparency' in rgb.info:
        rgba = rgb.convert('RGBA')
        rgb = Image.new('RGB', rgba.size, 'white')
        rgb.paste(rgba, mask=rgba.getchannel('A'))
    elif rgb.mode != 'RGB':
        rgb = rgb.convert('RGB')
    return rgb

def draw_page(canvas, path, extra_smooth):
    with Image.open(path) as original:
        original.load()
        if not extra_smooth and original.format == 'JPEG' and original.getexif().get(274, 1) == 1:
            # In native mode ReportLab passes this JPEG stream through as-is.
            w, h = original.size
            image = str(path)
            pixels = (w, h)
        else:
            rgb = page_rgb(original)
            w, h = rgb.size
            if extra_smooth:
                # Optional fallback for viewers that ignore the PDF interpolation hint.
                rgb = rgb.resize((2*w, 2*h), Image.Resampling.BICUBIC)
            pixels = rgb.size
            image = ImageReader(rgb)
        # The page size is identical in both modes. Scaling the page in points
        # does not change the number of samples stored in the image.
        scale = min(0.5, 14400/max(w,h))
        canvas.setPageSize((w*scale, h*scale))
        canvas.drawImage(image, 0, 0, w*scale, h*scale)
        canvas.showPage()
        return pixels

def make_pdf(pages, extra_smooth=False, title=None, report=None):
    buf = BytesIO()
    canvas = Canvas(buf, pageCompression=1)
    canvas.setTitle(title or pages[0].parent.name)
    sizes = []
    for i, p in enumerate(pages, 1):
        if report:
            report(.85 * (i - 1) / len(pages), f"Page {i} of {len(pages)}")
        sizes.append(draw_page(canvas, p, extra_smooth))
    if report:
        report(.85, "Assembling PDF")
    canvas.save()
    del canvas
    # ReportLab omits /Interpolate. Set it on the image itself, leaving
    # compressed image streams untouched. Reuse the buffer for the final PDF.
    if report:
        report(.91, "Checking PDF")
    doc = PdfReader(buf)
    writer = PdfWriter()
    writer.clone_document_from_reader(doc)
    if len(writer.pages) != len(pages):
        raise ValueError('PDF page count mismatch.')
    for page, size in zip(writer.pages, sizes):
        obj = next(iter(page['/Resources']['/XObject'].values())).get_object()
        if obj['/Subtype'] != '/Image' or (obj['/Width'], obj['/Height']) != size:
            raise ValueError('PDF dimensions do not match the source.')
        obj[NameObject('/Interpolate')] = BooleanObject(True)
    buf.seek(0)
    buf.truncate()
    writer.write(buf)
    return buf.getvalue()

def make_cbz(pages, report=None):
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        for i,p in enumerate(pages,1):
            if report:
                report(.80 * (i - 1) / len(pages), f"Page {i} of {len(pages)}")
            z.write(p,f'{i:06d}{p.suffix}')
    if report:
        report(.8, "Checking CBZ")
    with zipfile.ZipFile(buf) as z:
        if z.testzip() or len(z.namelist())!=len(pages):
            raise ValueError('CBZ verification failed.')
    return buf.getvalue()

class UnclearPages(ValueError):
    """Names do not determine a unique sequence. Other validation stays independent."""


def book_title(files, folder_name, issues):
    """Drop the one varying page counter. Keep fixed volume and edition numbers."""
    if not files:
        return folder_name
    parts = [re.split(r'([0-9]+)', p.stem) for p in files]
    if len(files) == 1:
        # A standalone page has no shared pattern to establish a title.
        return folder_name
    ambiguous = "Unclear page groups. Enable Combine unclear groups to use one book per folder."
    if len({len(row) for row in parts}) != 1:
        raise UnclearPages(ambiguous)
    varying = [i for i,col in enumerate(zip(*parts)) if len(set(col)) > 1]
    if len(varying) != 1 or varying[0] % 2 != 1:
        raise UnclearPages(ambiguous)
    i = varying[0]
    seen = {}
    for path, fields in zip(files, parts):
        number = int(fields[i])
        if number not in seen:
            seen[number] = path.name
            continue
        raise UnclearPages(f'Duplicate page {number}: {seen[number]} and {path.name}.')
    left = ''.join(parts[0][:i]).rstrip()
    right = ''.join(parts[0][i+1:]).lstrip()
    if re.match(r'(?i)(?:px|dpi|ppi)\b', right) or re.search(
            r'(?i)(?:^|[\s_.(\[-])(?:ver(?:sion)?|v)[ ._-]*$', left):
        issues.append('Version or resolution varies. Check the grouping.')
        return folder_name
    # Match "(2)", "[02]", "第2页", "Page_02" and similar markers.
    pairs = {'(':')', '[':']', '（':'）', '【':'】', '{':'}'}
    for _ in range(2):
        if left.endswith('第') and right.startswith(('页','頁')):
            left, right = left[:-1].rstrip(), right[1:].lstrip()
        left = re.sub(r'(?i)(?:^|[\s_\-.]+)(?:page|pg|p)[\s_.-]*$', '', left).rstrip()
        if left and right and pairs.get(left[-1]) == right[0]:
            left, right = left[:-1].rstrip(), right[1:].lstrip()
    separators = ' \t._-–—　'
    title = ' '.join(t for t in (left.rstrip(separators), right.lstrip(separators)) if t)
    if not title or re.fullmatch(r'(?i)(?:p|page|pg|[0-9]+|[\[(]?\d+px[\])]?)', title):
        return folder_name
    if (os.path.isreserved(title) if hasattr(os.path, 'isreserved') else Path(title).is_reserved()) or len((title+'.pdf').encode('utf-16-le')) > 510:
        issues.append('The shared title is not a valid Windows output name.')
        return folder_name
    return title


def pdf_matches(path, files):
    # Require the layout and metadata of an old export, plus every source page
    # in order. A copied, annotated or unrelated book must never be renamed
    # based on the filename alone.
    with path.open('rb') as stream:
        doc = PdfReader(stream)
        info = doc.metadata
        if (not info or not (info.producer or '').startswith('ReportLab PDF Library')
                or info.title not in (path.stem, 'untitled') or len(doc.pages) != len(files)):
            return False
        for index, source in enumerate(files):
            page = doc.pages[index]
            objects = page['/Resources']['/XObject']
            if len(objects) != 1 or page.get('/Annots') or page.rotation:
                return False
            obj = next(iter(objects.values())).get_object()
            if obj['/Subtype'] != '/Image':
                return False
            ops = [op for _,op in page.get_contents().operations]
            if ops != [b'cm', b'BT', b'Tf', b'TL', b'ET', b'q', b'cm', b'Do', b'Q']:
                return False
            with Image.open(source) as im:
                if '/DCTDecode' in obj['/Filter']:
                    if im.format != 'JPEG' or obj.get_data() != source.read_bytes():
                        return False
                else:
                    rgb = page_rgb(im)
                    dims = (obj['/Width'], obj['/Height'])
                    if dims == (2*rgb.width, 2*rgb.height):
                        rgb = rgb.resize(dims, Image.Resampling.BICUBIC)
                    if dims != rgb.size or obj.get_data() != rgb.tobytes():
                        return False
            # Avoid retaining all decompressed RGB pages in pypdf's stream cache.
            obj.decoded_self = None
    return True


def matches_legacy(path, files):
    if path.suffix.lower()=='.pdf':
        return pdf_matches(path, files)
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) != len(files):
            return False
        for i,(entry,src) in enumerate(zip(entries, files),1):
            if (entry.filename != f'{i:06d}{src.suffix}' or entry.file_size != src.stat().st_size
                    or archive.read(entry) != src.read_bytes()):
                return False
    return True



def video_row(src, info):
    folder = src.parent
    dst = out / folder.relative_to(root) / (src.stem + ".mp4")
    st = src.stat()
    stamp = [st.st_size, st.st_mtime_ns, st.st_ino]
    row = dict(kind="video", source=str(src), name=src.name, folder=str(folder),
               relative=str(folder.relative_to(root)), output=str(dst), count=0,
               kept=[], pages=[], sizes=[], existing=False, rename_from="", token="",
               action="", issues=[], stamp=stamp, detail="")
    try:
        if not info:
            info = media.probe(src)
        action = media.action_for(src, info)
        row.update(info=info, action=action, detail=media.describe(info))
        if action == "convert" and media.needs_fit(info):
            row["detail"] += "   ·   Fit within 4K for mobile playback"
        if src == dst and action != "copy":
            dst = dst.with_name(src.stem + " (H264).mp4")
            row["output"] = str(dst)
        check(dst)
        if dst.exists():
            row["existing"] = dst.is_file()
            row["issues"].append("Already compatible. Kept in place." if dst == src else
                                 "Target already exists. No file will be replaced.")
        else:
            if action != "copy":
                media.tool("ffmpeg")
            row["token"] = hashlib.sha256(repr((str(src), str(dst), stamp, action)).encode()).hexdigest()[:12]
    except Exception as exc:
        row["issues"].append(str(exc))
    return row


def progress(message):
    if args.progress and args.json:
        print("@" + json.dumps(message, ensure_ascii=True), flush=True)


def page_groups(files):
    """Separate parallel numbered editions only with independent, matching sequences."""
    whole = [files]
    if len(files) < 4:
        return whole
    series = {}
    for path in files:
        match = re.fullmatch(r"(.+?)([0-9]+)", path.stem)
        if not match or not any(ch.isalpha() for ch in match[1]):
            return whole
        pages, numbers = series.setdefault(match[1], ([], []))
        pages.append(path)
        numbers.append(int(match[2]))
    if len(series) < 2:
        return whole
    reference = next(iter(series.values()))[1]
    if len(reference) < 2 or len(reference) != len(set(reference)):
        return whole
    titles = set()
    for pages, numbers in series.values():
        if numbers != reference:
            return whole
        issues = []
        # Use an empty fallback so unnamed groups never share a folder target.
        try:
            title = book_title(pages, "", issues)
        except UnclearPages:
            return whole
        if issues or not title or title.casefold() in titles:
            return whole
        titles.add(title.casefold())
    return [pages for pages, _ in series.values()]


def scan(folder):
    check(folder)
    progress("Checking " + folder.name)
    dirs, files, unknown, kept, videos, notes = [], [], [], [], [], []
    dimensions, stamps = {}, {}
    for p in sorted(folder.iterdir(), key=key):
        ext = p.suffix.lower()
        if p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            notes.append(p.name + " (link skipped)")
        elif p.is_dir():
            dirs.append(p)
        elif ext in (".pdf", ".cbz"):
            kept.append(p.name)
        elif ext in (".zip", ".7z", ".rar"):
            notes.append(p.name + " (archive, not opened)")
        elif ext in (".txt", ".md", ".nfo", ".ini", ".db", ".json", ".xml", ".url", ".part"):
            notes.append(p.name + " (non-media)")
        else:
            try:
                kind, data = media.classify(p)
                if kind == "video":
                    if args.videos:
                        videos.append(video_row(p, data))
                elif not args.video_only:
                    st = p.stat()
                    files.append(p)
                    dimensions[p] = data
                    stamps[p] = (p.name, st.st_size, st.st_mtime_ns, st.st_ino)
            except Exception as exc:
                unknown.append(f"{p.name} ({exc})")
    if not args.video_only:
        groups = page_groups(files)
        separate = len(groups) > 1
        for pages in groups:
            sizes = {dimensions[p] for p in pages}
            manifest = [stamps[p] for p in pages]
            messages = notes.copy()
            if separate:
                messages.append(f"{len(groups)} named sets share the same page numbers. Each set is a separate book.")
            row = book_row(folder, pages, sizes, manifest, unknown, kept, messages, separate)
            row.update(pixels=sum(dimensions[p][0] * dimensions[p][1] for p in pages),
                       bytes=sum(stamps[p][1] for p in pages))
            yield row
    elif unknown or notes:
        yield dict(kind="notice", folder=str(folder), name=folder.name, count=0, output="",
                   token="", issues=unknown, notes=notes, existing=False, kept=[], rename_from="")
    targets = {}
    for row in videos:
        targets.setdefault(Path(row["output"]), []).append(row)
    for row in videos:
        group = targets[Path(row["output"])]
        # In-place re-scans find both a source and its completed MP4.
        # Keep the source-to-target record, without counting that MP4 again.
        if (row["existing"] and Path(row["source"]) == Path(row["output"])
                and any(other is not row and other["existing"]
                        and Path(other["source"]) != Path(row["output"]) for other in group)):
            continue
        if len(group) > 1 and not row["existing"]:
            row["issues"].append("Same MP4 name requested by " + ", ".join(x["name"] for x in group))
            row["token"] = ""
        yield row
    for d in dirs:
        yield from scan(d)


def book_row(folder, files, sizes, manifest, unknown, kept, notes, separate):
    issues = []
    token, rename_from = '', ''
    existing = False
    combined = False
    try:
        title = book_title(files, folder.name, issues)
    except UnclearPages as reason:
        title = folder.name
        if args.combine_unclear and not separate:
            combined = True
            title += " [Combined]"
            notes.insert(0, "Combined by folder. All still images in this folder are included in "
                         "natural filename order. Different editions or repeated pages may appear together.")
            if len((title + "." + args.format).encode("utf-16-le")) > 510:
                issues.append("The combined book name exceeds the Windows filename limit.")
        else:
            issues.append(str(reason))
    legacy = out / folder.relative_to(root) / (folder.name+'.'+args.format)
    dst = legacy.with_name(title+'.'+args.format)
    if files and not (combined and issues):
        check(dst)
        if len({max(s) for s in sizes}) > 1:
            if args.mixed_sizes or combined:
                notes.append("Different page sizes. Review the order and editions.")
            else:
                issues.append("Different long edges. Check editions before enabling mixed sizes.")
        if dst.exists():
            existing = dst.is_file()
            issues.append('This file already exists and will be kept unchanged.' if existing
                          else 'A folder already uses this output name.')
    if unknown:
        issues.append('Unsupported or unrecognized files: '+', '.join(unknown))
    # A folder-named book cannot identify one edition among parallel sets.
    if files and not separate and not combined and not issues and legacy != dst:
        check(legacy)
        if legacy.is_file():
            if not args.rename_old:
                existing = True
                issues.append(f'Kept {legacy.name}. Enable "Rename matching old books" to check it.')
            else:
                try:
                    st = legacy.stat()
                    if matches_legacy(legacy,files):
                        rename_from = str(legacy)
                        manifest.append((rename_from,st.st_size,st.st_mtime_ns,st.st_ino))
                    else:
                        issues.append(f'Kept {legacy.name}. It does not match all the original pages.')
                except Exception:
                    issues.append(f'Kept {legacy.name}. Could not verify this book.')
    if files and not issues:
        identity = (str(folder),str(dst),manifest,args.extra_smooth,args.rename_old,args.mixed_sizes,combined)
        token = hashlib.sha256(repr(identity).encode()).hexdigest()[:12]
    return dict(kind="book",notes=notes,name=folder.name, folder=str(folder), relative=str(folder.relative_to(root)),
               output=str(dst) if files else '', pages=[p.name for p in files],
               count=len(files), sizes=[f'{w} x {h}' for w,h in sorted(sizes)],
               kept=[n for n in kept if str(folder/n) != rename_from], issues=issues,
               existing=existing, rename_from=rename_from, token=token, combined=combined)


def run():
    global root,out
    if args.extra_smooth and args.format != 'pdf':
        raise ValueError('Extra smooth is available for PDF only.')
    if not args.source.strip() or not args.output.strip():
        raise ValueError('Select a source and an export folder.')
    if not all(Path(p).is_absolute() for p in (args.source, args.output)):
        raise ValueError('Choose full paths including the drive and folder name.')
    root,out = [Path(os.path.abspath(p)) for p in (args.source,args.output)]
    check(root)
    check(out)
    if not root.is_dir() or not root.name or not out.name:
        raise ValueError('Choose an existing source folder. Drive roots are not allowed.')
    if out.exists() and not out.is_dir():
        raise ValueError('The export path must be a folder.')
    if root!=out and out.is_relative_to(root):
        raise ValueError('Select a folder outside the source or save next to the images.')
    if args.format == "mp4":
        args.video_only = True
    if args.video_only:
        args.videos=True
    records=list(scan(root))
    for row in records:
        if row["token"]:
            row["category"], row["estimate"] = timing.predict(row, args.extra_smooth)
    if args.batch:
        if args.write is not None or not args.json:
            raise ValueError('Batch export requires a preview from MangaPress.')
        tokens=json.loads(sys.stdin.readline())
        if not isinstance(tokens,list) or not tokens or not all(
            isinstance(t,str) and re.fullmatch('[a-f0-9]{12}',t) for t in tokens
        ) or len(set(tokens))!=len(tokens):
            raise ValueError('Invalid preview. Preview the folders again.')
        ready={r['token']:r for r in records if r['token']}
        batch = timing.Batch([ready.get(t) for t in tokens], progress) if args.progress else None
        results=[]
        for number, token in enumerate(tokens, 1):
            row=ready.get(token)
            if row is None:
                results.append(dict(token=token,issue='Files or destination changed. Preview again.'))
                continue
            if batch:
                batch.start(number, row)
            success = False
            try:
                results.append(dict(token=token, **save(row, batch.update if batch else None)))
                success = True
            except Exception as e:
                results.append(dict(token=token,issue=str(e)))
            finally:
                # Release cyclic PDF object graphs before the next book.
                gc.collect()
                if batch:
                    batch.finish(success)
        return dict(results=results)
    if args.write is None:
        return dict(folders=records)
    selected=[r for r in records if r['token'] and r['token']==args.write]
    if len(selected)!=1:
        raise ValueError('The selection changed or is no longer available. Preview again.')
    return save(selected[0])

def save(r, report=None):
    check(Path(r['folder']))
    if r["kind"] == "video":
        return media.save_video(r, check, report)
    for name in r['pages']:
        check(Path(r['folder']) / name)
    pages=[Path(r['folder']) / name for name in r['pages']]
    dst=Path(r['output'])
    if r['rename_from']:
        old = Path(r['rename_from'])
        check(old)
        check(dst)
        if os.name != 'nt' or not args.rename_old or old.parent != dst.parent:
            raise ValueError('Invalid rename request.')
        os.rename(old,dst)  # Windows refuses to overwrite an existing destination.
        return dict(saved=str(dst),count=len(pages),renamed=True)
    data=make_pdf(pages, args.extra_smooth, dst.stem, report) if args.format=='pdf' else make_cbz(pages, report)
    check(dst)
    dst.parent.mkdir(parents=True,exist_ok=True)
    # On Windows rename refuses to replace a destination file. Avoid exposing
    # an incomplete PDF or CBZ if the write fails or another export wins.
    if os.name != 'nt':
        raise OSError('Export requires Windows.')
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dst.parent, prefix='.mangapress-',
                                         suffix='.part', delete=False) as f:
            tmp = Path(f.name)
            if report:
                report(.97, "Saving book")
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.rename(tmp, dst)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return dict(saved=str(dst),count=len(pages))

def display(result):
    if 'saved' in result:
        print('Renamed' if result.get('renamed') else 'Saved',result['saved'],
              result.get('action') or f"{result['count']} pages")
        return
    if args.format == 'pdf' and not args.video_only:
        print('PDF zoom:', 'Extra smooth (2x, larger files)' if args.extra_smooth else 'Smooth (original pixels)')
    for r in result['folders']:
        print('\nFolder:',r['folder'])
        if r["kind"] == "video":
            print("Media:",r["name"],r["detail"],r["action"],"->",r["output"])
        for note in r.get("notes", []):
            print("Note:", note)
        for name in r['kept']:
            print('Existing file preserved:',name)
        if r['count']:
            print('Images:',r['count'],'| First:',r['pages'][0],'| Last:',r['pages'][-1])
            if r['rename_from']:
                print('Rename from:',r['rename_from'])
            print('Output:',r['output'])
            print('Page order:',' -> '.join(r['pages']))
            print('Pixels:',', '.join(r['sizes']))
        for issue in r['issues']:
            print('Skipped:' if r['existing'] else 'On hold:',issue)
        if r['token']:
            print('Ready: -Group',r['token'])
    print('\nRead-only preview complete.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source')
    parser.add_argument('output')
    parser.add_argument('format',choices=['pdf','cbz','mp4'])
    parser.add_argument('--write')
    parser.add_argument('--extra-smooth',action='store_true')
    parser.add_argument('--rename-old',action='store_true')
    parser.add_argument('--videos',action='store_true')
    parser.add_argument('--video-only',action='store_true')
    parser.add_argument('--progress',action='store_true')
    parser.add_argument('--mixed-sizes',action='store_true')
    parser.add_argument('--combine-unclear',action='store_true')
    parser.add_argument('--batch',action='store_true')
    parser.add_argument('--json',action='store_true')
    args=parser.parse_args()
    try:
        result=run()
        if args.json:
            print(json.dumps(result,ensure_ascii=True))
        else:
            display(result)
    except Exception as e:
        if args.json:
            print(json.dumps({'error':str(e)}))
        else:
            sys.exit('Stopped: '+str(e))
