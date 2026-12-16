"""Offline, synthetic tests for the comic and media export paths."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import unittest
from PIL import Image, ImageDraw
from pypdf import PdfReader
import media
import timing
import test_reader
from test_reader import snapshot


def animate(path, fmt="WEBP", poster=False):
    frames = []
    for n in range(4 + poster):
        pic = Image.new("RGBA", (123, 91), (255, 255, 255, 0))
        ImageDraw.Draw(pic).rectangle((n * 20, 10, n * 20 + 25, 45), fill="blue")
        frames.append(pic)
    frames[0].save(path, format=fmt, save_all=True, append_images=frames[1:],
                   duration=[70, 160, 230, 100], loop=0, default_image=poster, lossless=True)


class MediaTests(unittest.TestCase):
    setUp = test_reader.ReaderTests.setUp
    cli = test_reader.ReaderTests.cli
    preview = test_reader.ReaderTests.preview

    def test_direct_mp4_mode_does_not_export_still_pages(self):
        animate(self.book / "Loop.webp")
        row, = self.preview(fmt="mp4")
        self.assertEqual(row["kind"], "video")
        self.assertGreater(row["estimate"], 0)
        result = self.cli(fmt="mp4", tokens=[row["token"]])
        self.assertIn("saved", result["results"][0])
        self.assertEqual(list(self.out.iterdir()), [self.out / "Loop.mp4"])

    def test_weighted_progress_and_time_estimates(self):
        emitted = []
        now = 0
        rows = [dict(output="A.pdf", category="pdf", estimate=3),
                dict(output="B.mp4", category="video", estimate=9)]
        batch = timing.Batch(rows, emitted.append, lambda: now)
        batch.start(1, rows[0])
        now = 3
        batch.update(.5, "Pages")
        self.assertEqual(emitted[-1]["percent"], 12.5)
        self.assertGreater(emitted[-1]["remaining"], 10.5)
        batch.finish(True)
        batch.start(2, rows[1])
        self.assertEqual(emitted[-1]["remaining"], 9)
        now = 5
        batch.update(.5, "Encoding")
        self.assertEqual(emitted[-1]["percent"], 62.5)
        now = 6
        batch.update(.4, "Encoding")
        self.assertEqual(emitted[-1]["percent"], 62.5)
        now = 7
        batch.update(1, "Checking")
        self.assertLess(emitted[-1]["percent"], 100)
        self.assertGreater(emitted[-1]["remaining"], 0)

    def test_mixed_stills_and_movie_same_folder(self):
        folder = self.source / "Orbit"
        folder.mkdir()
        for number, ext in [(10, "webp"), (2, "png"), (1, "jpeg"), (12, "gif"), (15, "bmp")]:
            im = Image.new("RGB", (100, 80), (15 * number, 32, 88))
            im.save(folder / f"Orbit_{number}.{ext}")
        animate(folder / "Extras.webp")
        source = snapshot(folder)
        book, video = self.preview("--videos", source=folder)
        self.assertEqual(book["pages"], ["Orbit_1.jpeg","Orbit_2.png","Orbit_10.webp","Orbit_12.gif","Orbit_15.bmp"])
        self.assertEqual(video["info"]["frames"], 4)
        self.assertFalse(self.out.exists())
        self.cli("--videos", "--write", book["token"], source=folder)
        pdf = PdfReader(self.out / "Orbit.pdf")
        self.assertEqual(len(pdf.pages), 5)
        for page, name in zip(pdf.pages, book["pages"]):
            obj = next(iter(page["/Resources"]["/XObject"].values())).get_object()
            with Image.open(folder / name) as im:
                self.assertEqual((obj["/Width"], obj["/Height"]), im.size)
                expected = source[Path(name)] if im.format == "JPEG" else im.convert("RGB").tobytes()
                self.assertEqual(obj.get_data(), expected)
        self.assertEqual(snapshot(folder), source)
        existing, video = self.preview("--videos", source=folder)
        self.assertTrue(existing["existing"] and video["token"])

    def test_gif_webp_apng_timing_and_content_sniffing(self):
        for name, fmt, poster in [("a.gif", "GIF", False), ("b.png","WEBP",False),
                                  ("c.png","PNG",False), ("d.apng","PNG",True)]:
            animate(self.book / name, fmt, poster)
        before = snapshot(self.book)
        rows = self.preview("--video-only")
        self.assertEqual(len(rows), 4)
        result = self.cli("--video-only", tokens=[r["token"] for r in rows])
        for r, item in zip(rows, result["results"]):
            with self.subTest(name=r["name"]):
                self.assertIn("saved", item, item)
                path = Path(item["saved"])
                stream = media.probe(path)
                self.assertEqual(stream["codec"], "h264")
                self.assertEqual(stream["audio"], [])
                self.assertAlmostEqual(stream["seconds"], .56, places=2)
                self.assertEqual((stream["width"], stream["height"]), (124,92))
                raw = media.execute("ffmpeg", ["-i",str(path),"-fps_mode","passthrough","-pix_fmt","rgb24","-f","rawvideo","-"])
                frame = 124*92*3
                self.assertEqual(len(raw), frame*4)
                self.assertNotEqual(raw[:frame],raw[-frame:])
                self.assertGreater(min(raw[:3]),220)
        self.assertEqual(snapshot(self.book), before)
        self.assertEqual(len(list(self.out.iterdir())), 4)

    def test_webm_audio_and_mp4_copy_and_skip(self):
        webm = self.book / "Audio.webm"
        media.execute("ffmpeg", ["-f","lavfi","-i","testsrc2=s=160x120:d=1",
                      "-f","lavfi","-i","sine=duration=1","-c:v","libvpx","-c:a","libopus",str(webm)])
        row, = self.preview("--video-only")
        output = self.cli("--video-only","--write",row["token"])
        self.assertIn("saved", output, output)
        src = Path(output["saved"])
        info = media.probe(src)
        self.assertEqual(info["codec"], "h264")
        self.assertEqual(info["audio"][0]["codec_name"], "aac")
        self.assertTrue(any(media.execute("ffmpeg",["-i",str(src),"-vn","-f","s16le","-"])))
        dest = self.root / "New"
        row, = self.preview("--video-only", source=self.out, output=dest)
        self.assertEqual(row["action"], "copy")
        self.cli("--video-only","--write",row["token"],source=self.out,output=dest)
        self.assertEqual((dest / src.name).read_bytes(), src.read_bytes())
        existing, = self.preview("--video-only", source=self.out, output=self.out)
        self.assertFalse(existing["token"])
        self.assertTrue(existing["existing"])

    def test_conflict_and_stale_destination(self):
        animate(self.book / "Clip.webp")
        row, = self.preview("--video-only")
        self.out.mkdir()
        (self.out / "Clip.mp4").write_bytes(b"original")
        result = self.cli("--video-only", tokens=[row["token"]])
        self.assertIn("issue",result["results"][0])
        self.assertEqual((self.out / "Clip.mp4").read_bytes(), b"original")
        animate(self.book / "clip.gif","GIF")
        rows = self.preview("--video-only", output=self.root / "other")
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(not r["token"] and "Same MP4" in r["issues"][0] for r in rows))

    def test_independent_jobs_and_changed_source(self):
        animate(self.book / "5.webp")
        (self.book / "broken.webm").write_bytes(b"broken")
        (self.book / "readme.txt").write_text("Sample notes")
        book, video, broken = self.preview("--videos")
        self.assertEqual(book["count"], 3)
        self.assertTrue(book["token"] and video["token"])
        self.assertFalse(broken["token"])
        (self.book / "5.webp").write_bytes(b"changed")
        result = self.cli("--videos", tokens=[video["token"]])
        self.assertIn("issue", result["results"][0])
        self.assertFalse(self.out.exists())

    def test_mixed_size_requires_opt_in(self):
        Image.new("RGB",(36,80)).save(self.book / "11.jpg")
        self.assertFalse(self.preview()[0]["token"])
        self.assertTrue(self.preview("--mixed-sizes")[0]["token"])

    def test_large_animation_and_in_place_repeat(self):
        frames = [Image.new("RGB", (2200, 2240), color) for color in ("red","blue")]
        src = self.book / "Tall.webp"
        frames[0].save(src, save_all=True, append_images=frames[1:], duration=[200, 400])
        before = src.read_bytes()
        row, = self.preview("--video-only", output=self.book)
        self.assertIn("4K", row["detail"])
        result = self.cli("--video-only","--write",row["token"],output=self.book)
        self.assertIn("saved", result, result)
        info = media.probe(Path(result["saved"]))
        self.assertEqual(info["width"], 2160)
        self.assertAlmostEqual(info["height"]/info["width"], 2240/2200, places=2)
        self.assertEqual(src.read_bytes(), before)
        existing, = self.preview("--video-only",output=self.book)
        self.assertEqual(existing["name"], src.name)
        self.assertTrue(existing["existing"])
        self.assertFalse(existing["token"])

    def test_remux_and_incompatible_mp4_in_place(self):
        src = self.book / "Footage.mp4"
        media.execute("ffmpeg", ["-f","lavfi","-i","testsrc2=s=160x120:d=1",
                      "-f","lavfi","-i","sine=duration=1","-c:v","libx264","-c:a","libopus",str(src)])
        original = src.read_bytes()
        row, = self.preview("--video-only", output=self.book)
        self.assertEqual(row["action"], "remux")
        result = self.cli("--video-only","--write",row["token"],output=self.book)
        dst = self.book / "Footage (H264).mp4"
        self.assertEqual(result.get("saved"),str(dst),result)
        self.assertEqual(original, src.read_bytes())
        self.assertEqual(media.probe(dst)["audio"][0]["codec_name"], "aac")
        def video_bytes(path):
            return media.execute("ffmpeg",["-i",str(path),"-an","-c:v","copy","-f","h264","-"])
        self.assertEqual(video_bytes(src), video_bytes(dst))


if __name__ == "__main__":
    unittest.main(defaultTest="MediaTests")
