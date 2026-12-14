import tempfile
import gc, json, argparse, hashlib, os, re, stat, sys, zipfile
from pathlib import Path
from io import BytesIO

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
    return tuple(int(s) if i%2 else s.casefold() for i,s in enumerate(re.split('([0-9]+)',p.name)))

def inspect(p):
    with Image.open(p) as im:
        if im.format != {'.jpg':'JPEG','.jpeg':'JPEG','.png':'PNG','.webp':'WEBP'}[p.suffix.lower()]:
            raise ValueError('File extension does not match the image format.')
        if getattr(im,'n_frames',1)!=1 or im.mode.startswith('I'):
            raise ValueError('Multi-frame or high bit-depth image.')
        size = im.size
        im.verify()
        return size

def draw_page(canvas, path, extra_smooth):
    with Image.open(path) as original:
        original.load()
        if not extra_smooth and original.format == 'JPEG' and original.getexif().get(274, 1) == 1:
            # In native mode ReportLab passes this JPEG stream through as-is.
            w, h = original.size
            image = str(path)
            pixels = (w, h)
        else:
            rgb = ImageOps.exif_transpose(original)
            if 'A' in rgb.getbands() or 'transparency' in rgb.info:
                rgba = rgb.convert('RGBA')
                rgb = Image.new('RGB', rgba.size, 'white')
                rgb.paste(rgba, mask=rgba.getchannel('A'))
            elif rgb.mode != 'RGB':
                rgb = rgb.convert('RGB')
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

def make_pdf(pages, extra_smooth=False):
    buf = BytesIO()
    canvas = Canvas(buf, pageCompression=1)
    canvas.setTitle(pages[0].parent.name)
    sizes = [draw_page(canvas, p, extra_smooth) for p in pages]
    canvas.save()
    del canvas
    # ReportLab omits /Interpolate. Set it on the image itself, leaving
    # compressed image streams untouched. Reuse the buffer for the final PDF.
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

def make_cbz(pages):
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w') as z:
        for i,p in enumerate(pages,1):
            z.write(p,f'{i:06d}{p.suffix}')
    with zipfile.ZipFile(buf) as z:
        if z.testzip() or len(z.namelist())!=len(pages):
            raise ValueError('CBZ verification failed.')
    return buf.getvalue()

def scan(folder):
    check(folder)
    dirs, files, unknown, kept = [], [], [], []
    for p in sorted(folder.iterdir(), key=key):
        if p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            unknown.append(p.name+' (link)')
        elif p.is_dir():
            dirs.append(p)
        elif p.name.casefold() in {(folder.name+ext).casefold() for ext in ('.pdf','.cbz')}:
            kept.append(p.name)
        elif p.suffix.lower() in ('.jpg','.jpeg','.png','.webp'):
            files.append(p)
        else:
            unknown.append(p.name)
    dst = out / folder.relative_to(root) / (folder.name+'.'+args.format)
    issues, sizes, manifest = [], set(), []
    token = ''
    if files:
        check(dst)
        for p in files:
            st = p.stat()
            manifest.append((p.name,st.st_size,st.st_mtime_ns))
            try:
                sizes.add(inspect(p))
            except Exception as e:
                issues.append(f'{p.name}: {e}')
        parts = [re.fullmatch(r'(.*?)([0-9]+)([^0-9]*)',p.stem) for p in files]
        if not all(parts) or len({(m[1],m[3]) for m in parts if m})!=1:
            issues.append('Mixed titles, versions or unclear page numbers.')
        elif len({int(m[2]) for m in parts})!=len(files):
            issues.append('Duplicate page numbers.')
        if len({p.suffix.lower().replace(".jpeg",".jpg") for p in files})>1:
            issues.append('Mixed image formats. Check for multiple versions.')
        if len({max(s) for s in sizes})>1:
            issues.append('Different long-edge sizes. Check for multiple versions.')
        if dirs:
            issues.append('Images and subfolders are mixed in this folder.')
        if dst.exists():
            issues.append('The output already exists. Choose another location.')
    if unknown:
        issues.append('Unsupported or unrecognized files: '+', '.join(unknown))
    if files and not issues:
        token = hashlib.sha256(repr((str(folder),str(dst),manifest,args.extra_smooth)).encode()).hexdigest()[:12]
    yield dict(name=folder.name, folder=str(folder), relative=str(folder.relative_to(root)),
               output=str(dst) if files else '', pages=[p.name for p in files],
               count=len(files), sizes=[f'{w} x {h}' for w,h in sorted(sizes)],
               kept=kept, issues=issues, token=token)
    for d in dirs:
        yield from scan(d)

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
    records=list(scan(root))
    if args.batch:
        if args.write is not None or not args.json:
            raise ValueError('Batch export requires a preview from MangaPress.')
        tokens=json.loads(sys.stdin.readline())
        if not isinstance(tokens,list) or not tokens or not all(
            isinstance(t,str) and re.fullmatch('[a-f0-9]{12}',t) for t in tokens
        ) or len(set(tokens))!=len(tokens):
            raise ValueError('Invalid preview. Preview the folders again.')
        ready={r['token']:r for r in records if r['token']}
        results=[]
        for token in tokens:
            row=ready.get(token)
            if row is None:
                results.append(dict(token=token,issue='Files or destination changed. Preview again.'))
                continue
            try:
                save(row)
                results.append(dict(token=token,saved=row['output']))
            except Exception as e:
                results.append(dict(token=token,issue=str(e)))
            finally:
                # Release cyclic PDF object graphs before the next book.
                gc.collect()
        return dict(results=results)
    if args.write is None:
        return dict(folders=records)
    selected=[r for r in records if r['token'] and r['token']==args.write]
    if len(selected)!=1:
        raise ValueError('The selection changed or is no longer available. Preview again.')
    return save(selected[0])

def save(r):
    check(Path(r['folder']))
    for name in r['pages']:
        check(Path(r['folder']) / name)
    pages=[Path(r['folder']) / name for name in r['pages']]
    dst=Path(r['output'])
    data=make_pdf(pages, args.extra_smooth) if args.format=='pdf' else make_cbz(pages)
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
        print('Saved',result['saved'],result['count'],'pages')
        return
    if args.format == 'pdf':
        print('PDF zoom:', 'Extra smooth (2x, larger files)' if args.extra_smooth else 'Smooth (original pixels)')
    for r in result['folders']:
        print('\nFolder:',r['folder'])
        for name in r['kept']:
            print('Existing file preserved:',name)
        if r['count']:
            print('Images:',r['count'],'| First:',r['pages'][0],'| Last:',r['pages'][-1])
            print('Output:',r['output'])
            print('Page order:',' -> '.join(r['pages']))
            print('Pixels:',', '.join(r['sizes']))
        for issue in r['issues']:
            print('On hold:',issue)
        if r['token']:
            print('Ready: -Group',r['token'])
    print('\nRead-only preview complete.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source')
    parser.add_argument('output')
    parser.add_argument('format',choices=['pdf','cbz'])
    parser.add_argument('--write')
    parser.add_argument('--extra-smooth',action='store_true')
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
