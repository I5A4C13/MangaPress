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


def make_book(folder):
    folder.mkdir(parents=True)
    for number in (10, 2, 1):
        image = Image.new("RGB", (32, 48), (10 * number, 125, 225))
        ImageDraw.Draw(image).line((0, 0, number, 47), fill="white")
        image.save(folder / f"{number}.png")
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
