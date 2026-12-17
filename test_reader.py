"""End-to-end tests for the MangaPress CLI, using temporary, synthetic comics."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw
from pypdf import PdfReader


READER = Path(__file__).resolve().parent / "reader.py"
PAGE_NAMES = ["1.png", "2.png", "10.png"]


def make_book(folder, blue=225, pattern="{}.png"):
    folder.mkdir(parents=True)
    for number in (10, 2, 1):
        image = Image.new("RGB", (32, 48), (10 * number, 125, blue))
        ImageDraw.Draw(image).line((0, 0, number, 47), fill="white")
        image.save(folder / pattern.format(number))
    return folder


def snapshot(folder):
    return {
        path.relative_to(folder): path.read_bytes() if path.is_file() else None
        for path in folder.rglob("*")
    }


class ReaderTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.source = self.root / "Library"
        self.book = make_book(self.source / "Volume 01 [作品]")
        self.out = self.root / "Export"

    def cli(self, *args, source=None, output=None, fmt="pdf", tokens=None):
        command = [
            sys.executable, "-B", "-X", "utf8", str(READER),
            str(source or self.book), str(output or self.out), fmt, "--json", *args,
        ]
        if tokens is not None:
            command.append("--batch")
        result = subprocess.run(
            command,
            input=json.dumps(tokens) + "\n" if tokens is not None else "",
            capture_output=True,
            encoding="utf-8",
            timeout=45,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def preview(self, *args, **options):
        result = self.cli(*args, **options)
        self.assertIn("folders", result, result)
        return result["folders"]

    def test_preview_is_read_only_and_sorted(self):
        make_book(self.root / "Outside")
        before = snapshot(self.root)
        record, = self.preview()
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(record["pages"], PAGE_NAMES)
        self.assertEqual(record["count"], 3)
        self.assertEqual(Path(record["output"]), self.out / (self.book.name + ".pdf"))
        self.assertTrue(record["token"])

    def test_title_from_page_names_is_used_for_pdf_and_cbz(self):
        folder = make_book(self.source / "Scans", pattern="星空_{}.png")
        names = ["星空_1.png", "星空_2.png", "星空_10.png"]
        before = snapshot(folder)
        for fmt in ("pdf", "cbz"):
            with self.subTest(fmt=fmt):
                record, = self.preview(source=folder, fmt=fmt)
                self.assertEqual(record["pages"], names)
                expected = self.out / f"星空.{fmt}"
                self.assertEqual(Path(record["output"]), expected)
                result = self.cli("--write", record["token"], source=folder, fmt=fmt)
                self.assertEqual(Path(result["saved"]), expected)
                if fmt == "pdf":
                    self.assertEqual(PdfReader(expected).metadata.title, "星空")
                else:
                    with ZipFile(expected) as archive:
                        self.assertEqual(
                            [archive.read(n) for n in archive.namelist()],
                            [before[Path(name)] for name in names],
                        )
        self.assertEqual(snapshot(folder), before)

    def test_titles_keep_volume_numbers_and_resolution_tags(self):
        cases = [
            ("Volume scans", "Vol 2 ({:03}).png", "Vol 2.pdf"),
            ("HD scans", "Book_{:02} [2560px].png", "Book [2560px].pdf"),
            ("Plain pages", "{:03}.png", "Plain pages.pdf"),
            ("Generic prefix", "page_{:03}.png", "Generic prefix.pdf"),
        ]
        for folder, pattern, _ in cases:
            make_book(self.source / folder, pattern=pattern)
        records = {Path(r["folder"]).name: r for r in self.preview(source=self.source)}
        for folder, pattern, expected in cases:
            with self.subTest(pattern=pattern):
                record = records[folder]
                self.assertTrue(record["token"], record["issues"])
                self.assertEqual(Path(record["output"]), self.out / folder / expected)
                self.assertEqual(record["pages"], [pattern.format(i) for i in (1, 2, 10)])

    def test_legacy_folder_output_blocks_duplicate_until_destination_changes(self):
        folder = make_book(self.source / "Scans", pattern="星空_{}.png")
        self.out.mkdir()
        legacy = self.out / "Scans.pdf"
        legacy.write_bytes(b"Previous export")
        blocked, = self.preview(source=folder)
        self.assertTrue(blocked["existing"])
        self.assertFalse(blocked["token"])
        alternate = self.root / "Alternate"
        ready, = self.preview(source=folder, output=alternate)
        self.assertFalse(ready["existing"])
        self.assertTrue(ready["token"], ready["issues"])
        self.assertEqual(Path(ready["output"]), alternate / "星空.pdf")
        self.assertEqual(legacy.read_bytes(), b"Previous export")
        self.assertFalse((self.out / "星空.pdf").exists())

    def make_legacy_pdf(self):
        record, = self.preview(output=self.book)
        result = self.cli("--write", record["token"], output=self.book)
        legacy = self.book / f"{self.book.name}.pdf"
        self.assertEqual(Path(result["saved"]), legacy)
        for name in PAGE_NAMES:
            (self.book / name).rename(self.book / f"星空_{name}")
        return legacy

    def test_opt_in_batch_rename_preserves_pdf_and_original_pages(self):
        legacy = self.make_legacy_pdf()
        target = self.book / "星空.pdf"
        before = snapshot(self.book)
        blocked, = self.preview(output=self.book)
        self.assertFalse(blocked["token"])
        record, = self.preview("--rename-old", output=self.book)
        self.assertEqual(Path(record["rename_from"]), legacy)
        self.assertEqual(Path(record["output"]), target)
        self.assertTrue(record["token"], record["issues"])
        self.assertEqual(snapshot(self.book), before)
        result = self.cli("--rename-old", output=self.book, tokens=[record["token"]])
        self.assertTrue(result["results"][0]["renamed"])
        self.assertFalse(legacy.exists())
        expected = before.copy()
        expected[Path(target.name)] = expected.pop(Path(legacy.name))
        self.assertEqual(snapshot(self.book), expected)

    def test_legacy_rename_skips_a_destination_created_after_preview(self):
        self.make_legacy_pdf()
        record, = self.preview("--rename-old", output=self.book)
        self.assertTrue(record["token"], record["issues"])
        (self.book / "星空.pdf").write_bytes(b"Existing destination")
        before = snapshot(self.book)
        result = self.cli("--rename-old", output=self.book, tokens=[record["token"]])
        self.assertIn("issue", result["results"][0])
        self.assertEqual(snapshot(self.book), before)

    def test_pdf_pixels_order_and_smoothing(self):
        before = snapshot(self.book)
        for extra in (False, True):
            with self.subTest(extra_smooth=extra):
                flags = ["--extra-smooth"] if extra else []
                dest = self.out / ("large" if extra else "native")
                record, = self.preview(*flags, output=dest)
                result = self.cli(*flags, "--write", record["token"], output=dest)
                self.assertEqual(result["saved"], record["output"])
                doc = PdfReader(result["saved"])
                self.assertEqual(doc.metadata.title, self.book.name)
                self.assertEqual(len(doc.pages), len(PAGE_NAMES))
                for page, filename in zip(doc.pages, PAGE_NAMES):
                    image_ref, = page["/Resources"]["/XObject"].values()
                    image = image_ref.get_object()
                    self.assertEqual(image["/Subtype"], "/Image")
                    self.assertEqual(image["/Interpolate"], True)
                    self.assertAlmostEqual(float(page.mediabox.width / page.mediabox.height), 32 / 48)
                    with Image.open(self.book / filename) as original:
                        expected = original.resize((64, 96), Image.Resampling.BICUBIC) if extra else original
                        self.assertEqual((image["/Width"], image["/Height"]), expected.size)
                        self.assertEqual(image.get_data(), expected.tobytes())
        self.assertEqual(snapshot(self.book), before)

    def test_cbz_in_place_keeps_original_image_bytes(self):
        before = snapshot(self.book)
        record, = self.preview(fmt="cbz", output=self.book)
        self.cli("--write", record["token"], fmt="cbz", output=self.book)
        archive = self.book / (self.book.name + ".cbz")
        with ZipFile(archive) as book:
            self.assertEqual(
                [book.read(name) for name in book.namelist()],
                [before[Path(name)] for name in PAGE_NAMES],
            )
        after = snapshot(self.book)
        del after[Path(archive.name)]
        self.assertEqual(after, before)

    def test_existing_output_is_never_replaced(self):
        record, = self.preview()
        existing = Path(record["output"])
        existing.parent.mkdir()
        existing.write_bytes(b"Existing file")
        self.assertIn("error", self.cli("--write", record["token"]))
        blocked, = self.preview()
        self.assertFalse(blocked["token"])
        self.assertTrue(blocked["existing"])
        self.assertTrue(blocked["issues"])
        self.assertEqual(existing.read_bytes(), b"Existing file")

    def test_batch_only_exports_unchanged_previewed_books(self):
        other = make_book(self.source / "Series" / "Volume 02")
        changed = make_book(self.source / "Volume 03")
        records = self.preview(source=self.source)
        tokens = {r["name"]: r["token"] for r in records if r["token"]}
        self.assertEqual(set(tokens), {self.book.name, other.name, changed.name})
        (changed / "3.png").write_bytes((changed / "2.png").read_bytes())
        make_book(self.source / "New since preview")
        before = snapshot(self.source)
        result = self.cli(tokens=list(tokens.values()), source=self.source)
        by_token = {row["token"]: row for row in result["results"]}
        self.assertIn("issue", by_token[tokens[changed.name]])
        expected = {
            self.out / book.relative_to(self.source) / (book.name + ".pdf")
            for book in (self.book, other)
        }
        self.assertEqual(set(self.out.rglob("*.pdf")), expected)
        self.assertEqual(snapshot(self.source), before)

    def test_nested_folders_export_only_their_own_pages(self):
        # Same filenames at every level, different pixels in each book.
        child = make_book(self.book / "Bonus", blue=150)
        grandchild = make_book(child / "Extras", blue=75)
        folders = (self.book, child, grandchild)
        before = snapshot(self.book)
        for fmt in ("pdf", "cbz"):
            with self.subTest(fmt=fmt):
                records = self.preview(fmt=fmt)
                self.assertEqual({Path(r["folder"]) for r in records}, set(folders))
                for record in records:
                    self.assertTrue(record["token"], record["issues"])
                    self.assertEqual(record["pages"], PAGE_NAMES)
                result = self.cli(fmt=fmt, tokens=[r["token"] for r in records])
                outputs = {
                    self.out / folder.relative_to(self.book) / f"{folder.name}.{fmt}": folder
                    for folder in folders
                }
                self.assertEqual({Path(r["saved"]) for r in result["results"]}, set(outputs))
                for output, folder in outputs.items():
                    if fmt == "pdf":
                        doc = PdfReader(output)
                        self.assertEqual(len(doc.pages), len(PAGE_NAMES))
                        for page, name in zip(doc.pages, PAGE_NAMES):
                            image_ref, = page["/Resources"]["/XObject"].values()
                            with Image.open(folder / name) as original:
                                self.assertEqual(image_ref.get_object().get_data(), original.tobytes())
                    else:
                        with ZipFile(output) as archive:
                            self.assertEqual(
                                [archive.read(n) for n in archive.namelist()],
                                [(folder / name).read_bytes() for name in PAGE_NAMES],
                            )
        self.assertEqual(snapshot(self.book), before)

    def test_existing_child_pdf_does_not_block_in_place_parent(self):
        child = make_book(self.book / "Bonus", blue=150)
        (child / "Bonus.pdf").write_bytes(b"Existing book")
        (self.book / "Another title.pdf").write_bytes(b"Unrelated book")
        before = snapshot(self.book)
        records = self.preview(output=self.book)
        ready = [r for r in records if r["token"]]
        self.assertEqual([Path(r["folder"]) for r in ready], [self.book])
        self.cli(output=self.book, tokens=[ready[0]["token"]])
        parent_pdf = self.book / f"{self.book.name}.pdf"
        self.assertEqual(len(PdfReader(parent_pdf).pages), len(PAGE_NAMES))
        after = snapshot(self.book)
        del after[Path(parent_pdf.name)]
        self.assertEqual(after, before)

    def test_parallel_editions_and_existing_sketch(self):
        for volume, numbers in enumerate(((1, 2, 3), (4, 5, 6, 7)), 1):
            folder = self.root / f"作品{volume}[2560px]"
            folder.mkdir()
            names = ["星光", "Blank星光" if volume == 1 else "blank星光", "星光C", "星光E"]
            for idx, name in enumerate(names):
                for n in reversed(numbers):
                    Image.new("RGB", (48, 64), (n, idx, 85)).save(folder / f"{name}{n:02}.png")
            sketch = make_book(folder / "Sketch", pattern="Sketch{}.png")
            (sketch / "Sketch.pdf").write_bytes(b"existing sketch")
            (folder / "Bundle.zip").write_bytes(b"unopened")
            before = snapshot(folder)
            opts = dict(source=folder, output=folder)
            rows = self.preview(**opts)
            self.assertEqual(snapshot(folder), before)
            self.assertEqual(len(rows), 5)
            self.assertTrue(rows[-1]["existing"])
            tokens = [r["token"] for r in rows if r["token"]]
            self.assertEqual(len(set(tokens)), 4)
            result = self.cli(tokens=tokens[:1], **opts)
            self.assertIn("saved", result["results"][0])
            rows = self.preview(**opts)
            self.assertEqual([r["token"] for r in rows if r["token"]], tokens[1:])
            result = self.cli(tokens=tokens, **opts)
            self.assertIn("issue", result["results"][0])
            for idx, name in enumerate(names):
                pdf = PdfReader(folder / (name + ".pdf"))
                self.assertEqual(len(pdf.pages), len(numbers))
                for page, n in zip(pdf.pages, numbers):
                    self.assertEqual(page.images[0].image.getpixel((0, 0)), (n, idx, 85))
            after = snapshot(folder)
            self.assertEqual({p: after[p] for p in before}, before)
            self.assertTrue(all(r["existing"] for r in self.preview(**opts)))

    def test_partial_or_colliding_sets_are_held(self):
        for k, stems in enumerate((["A1", "A2", "B1", "B3"],
                                   ["A1", "A2", "A_1", "A_2"],
                                   ["A1", "A01", "B1", "B2"],
                                   ["A1", "A2", "B1", "B2", "Cover"])):
            folder = self.root / str(k)
            folder.mkdir()
            for stem in stems:
                Image.new("RGB", (40, 60)).save(folder / (stem + ".png"))
            row, = self.preview(source=folder)
            self.assertFalse(row["token"])
            self.assertTrue(row["issues"])

    def test_unclear_folders_combined_independently(self):
        folder = self.root / "作品 [HD]"
        folder.mkdir()
        child = folder / "附录"
        child.mkdir()
        names = ["A1.png", "A2.png", "A10.png", "B1.png", "B2.png", "Cover.png"]
        for index, d in enumerate((folder, child)):
            for n, name in reversed(list(enumerate(names))):
                Image.new("RGB", (36, 50+n), (n*30, index, 37)).save(d/name)
        before = snapshot(folder)
        for fmt in ("pdf", "cbz"):
            opts = dict(source=folder, fmt=fmt)
            rows = self.preview("--combine-unclear", **opts)
            self.assertEqual(len(rows), 2)
            for d, row in zip((folder, child), rows):
                self.assertTrue(row["combined"] and row["token"], row)
                self.assertEqual(row["pages"], names)
                self.assertEqual(Path(row["output"]), self.out / d.relative_to(folder) /
                                 (d.name + " [Combined]." + fmt))
            tokens = [r["token"] for r in rows]
            self.assertTrue(all("issue" in r for r in self.cli(tokens=tokens, **opts)["results"]))
            saved = self.cli("--combine-unclear", tokens=tokens, **opts)["results"]
            for index, result in enumerate(saved):
                file = Path(result["saved"])
                if fmt == "pdf":
                    pdf = PdfReader(file)
                    self.assertEqual(len(pdf.pages), len(names))
                    for n, page in enumerate(pdf.pages):
                        image = page.images[0].image
                        self.assertEqual(image.size, (36, 50+n))
                        self.assertEqual(image.getpixel((0, 0)), (n*30, index, 37))
                else:
                    d = (folder, child)[index]
                    with ZipFile(file) as z:
                        self.assertEqual([z.read(p) for p in z.namelist()],
                                         [(d / name).read_bytes() for name in names])
            self.assertTrue(all(r["existing"] and not r["token"] for r in
                                self.preview("--combine-unclear", **opts)))
        self.assertEqual(snapshot(folder), before)

    def test_combined_skip_and_duplicate_tie_order(self):
        (self.book / "01.png").write_bytes((self.book / "1.png").read_bytes())
        existing = self.book / (self.book.name + ".pdf")
        existing.write_bytes(b"keep")
        flags = ("--combine-unclear", "--rename-old")
        row, = self.preview(*flags, output=self.book)
        self.assertTrue(row["combined"] and row["token"] and not row["rename_from"])
        self.assertEqual(row["pages"], ["1.png", "01.png", "2.png", "10.png"])
        Path(row["output"]).write_bytes(b"race")
        before = snapshot(self.book)
        result = self.cli(*flags, output=self.book, tokens=[row["token"]])
        self.assertIn("issue", result["results"][0])
        self.assertEqual(snapshot(self.book), before)

    def test_combining_keeps_editions_and_errors_separate(self):
        d = self.root / "Editions"
        d.mkdir()
        for name in ["Book1", "Book2", "BookC1", "BookC2"]:
            Image.new("RGB", (60, 80)).save(d / (name + ".png"))
        rows = self.preview("--combine-unclear", source=d)
        self.assertEqual([Path(r["output"]).name for r in rows], ["Book.pdf", "BookC.pdf"])
        self.assertTrue(all(r["token"] and not r["combined"] for r in rows))
        (d / "BookC2.png").write_bytes(b"broken")
        row, = self.preview("--combine-unclear", source=d)
        self.assertFalse(row["token"])
        self.assertIn("BookC2.png", str(row["issues"]))

    def test_uncertain_groups_are_held_for_review(self):
        duplicate = self.book / "01.png"
        duplicate.write_bytes((self.book / "1.png").read_bytes())
        mixed = make_book(self.source / "Mixed")
        (mixed / "Other 4.png").write_bytes((mixed / "2.png").read_bytes())
        unknown = make_book(self.source / "Unsupported")
        (unknown / "4.unknown").write_bytes(b"Unknown format")
        by_name = {r["name"]: r for r in self.preview(source=self.source)}
        for book in (self.book, mixed, unknown):
            self.assertFalse(by_name[book.name]["token"])
            self.assertTrue(by_name[book.name]["issues"])
        self.assertIn("4.unknown", " ".join(by_name[unknown.name]["issues"]))
        self.assertFalse(self.out.exists())

    def test_drive_relative_paths_are_rejected(self):
        for path in ("relative", "D:"):
            self.assertIn("error", self.cli(source=path))
            self.assertIn("error", self.cli(output=path))

    def test_export_folder_inside_source_is_rejected(self):
        nested = self.book / "Export"
        self.assertIn("error", self.cli(output=nested))
        self.assertFalse(nested.exists())


if __name__ == "__main__":
    unittest.main()
