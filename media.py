"""Inspect local files and make one offline, iPhone-oriented MP4 per source."""
import json
import os
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

BASE = Path(__file__).resolve().parent
PICTURES = {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "AVIF", "JPEG2000", "PPM", "TGA", "QOI"}
VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v", ".mkv", ".avi", ".mpg", ".mpeg", ".m2ts", ".ts", ".wmv", ".flv", ".3gp"}
VIDEO_INPUTS = "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,mpeg,mpegts,asf,flv"
ANIM = {"WEBP": "webp_anim", "PNG": "apng", "GIF": "gif"}


def tool(name):
    for directory in [BASE / "runtime" / "tools", BASE / "dist" / "tools"]:
        exe = directory / (name + ".exe")
        if exe.is_file():
            return str(exe)
    raise ValueError(f"Missing {name}. Extract the complete MangaPress ZIP.")


def execute(name, args, timeout=None):
    try:
        run = subprocess.run([tool(name), "-hide_banner", "-v", "error", *args],
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ValueError(f"{name} timed out.") from None
    if run.returncode:
        detail = run.stderr.decode("utf-8", "replace").strip()[-650:]
        raise ValueError(detail or f"{name} could not process this file.")
    return run.stdout


def classify(path):
    """Sniff actual media first. A multi-page document isn't an animation."""
    with path.open("rb") as stream:
        head = stream.read(64)
    # Explicit format list avoids external readers and multi-file image plugins.
    try:
        im = Image.open(path, formats=sorted(PICTURES))
    except (Image.UnidentifiedImageError, KeyError):
        if (path.suffix.lower() in VIDEO_EXT or head.startswith(b"\x1aE\xdf\xa3")
                or head[4:8] == b"ftyp" or head[8:12] == b"AVI "):
            return "video", {}
        raise ValueError("Unrecognized or unreadable file.") from None
    with im:
        size = im.size
        fmt = im.format
        n = getattr(im, "n_frames", 1)
        if n > 1 or getattr(im, "is_animated", False):
            if fmt not in ANIM:
                raise ValueError(f"Unsupported multi-image {fmt} file.")
            frames = n - int(bool(im.info.get("default_image")))
            return "video", dict(animation=ANIM[fmt], frames=frames,
                                 width=size[0], height=size[1], audio=[], codec=ANIM[fmt])
        if im.mode.startswith("I") or im.mode == "F":
            raise ValueError("High bit-depth or floating-point image. Review before export.")
        im.verify()
        return "page", size


def probe(path):
    data = json.loads(execute("ffprobe", [
        "-protocol_whitelist", "file", "-format_whitelist", VIDEO_INPUTS,
        "-show_entries", "format=format_name,duration:stream=index,codec_type,codec_name,width,height,pix_fmt,profile,level,codec_tag_string,channels,sample_rate:stream_disposition=attached_pic",
        "-of", "json", str(path)], timeout=60))
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video or not video.get("width") or not video.get("height"):
        raise ValueError("No playable video stream found.")
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    fmt = data.get("format", {})
    return dict(width=video["width"], height=video["height"], codec=video.get("codec_name"),
                audio=audio, stream=video, container=fmt.get("format_name", ""),
                seconds=float(fmt.get("duration", 0)))


def audio_ok(a):
    return (a.get("codec_name") == "aac" and a.get("profile") in ("LC", "HE-AAC", "HE-AACv2")
            and a.get("channels", 99) <= 2 and int(a.get("sample_rate", 0)) <= 48000)


def action_for(path, info):
    if info.get("animation"):
        return "convert"
    s = info["stream"]
    h264 = (info["codec"] == "h264" and s.get("pix_fmt") in ("yuv420p", "yuvj420p")
            and s.get("profile") in ("Baseline", "Constrained Baseline", "Main", "High")
            and 0 < s.get("level", 999) <= 52)
    # Existing iPhone HEVC files with an hvc1 tag can also be kept as-is.
    hevc = (info["codec"] == "hevc" and s.get("codec_tag_string") == "hvc1"
            and s.get("pix_fmt") in ("yuv420p", "yuv420p10le"))
    if (path.suffix.lower() == ".mp4" and "mp4" in info["container"]
            and (h264 or hevc) and all(audio_ok(a) for a in info["audio"])):
        return "copy"
    return "remux" if h264 else "convert"


def needs_fit(info):
    # Bound H.264 frame size for mobile playback. This never touches book pages.
    w, h = sorted((info["width"], info["height"]))
    return w > 2160 or h > 3840


def describe(info):
    label = {"webp_anim": "Animated WebP", "apng": "APNG", "gif": "Animated GIF"}.get(
        info["codec"], (info["codec"] or "unknown").upper())
    detail = [label, f"{info['width']} × {info['height']}"]
    if info.get("frames"):
        detail.append(f"{info['frames']} frames • one cycle")
    if info.get("seconds"):
        detail.append(f"{info['seconds']:.2f} s")
    detail.append(", ".join(a.get("codec_name", "?").upper() for a in info["audio"]) or "No audio")
    return "   ·   ".join(detail)


def encode_with_progress(opts, info, action, report):
    # FFmpeg writes only key/value statistics to stdout. Merge its error log
    # into the same pipe so a full stderr buffer can never stall encoding.
    cmd = [tool("ffmpeg"), "-hide_banner", "-v", "error", "-nostats",
           "-stats_period", "0.2", "-progress", "pipe:1", *opts]
    frames, seconds = info.get("frames"), info.get("seconds")
    label = "Remuxing" if action == "remux" else "Encoding"
    fraction, detail = 0, ""
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        try:
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key == "frame" and frames and value.isdigit():
                    fraction = int(value) / frames
                    label = f"Frame {value} of {frames}"
                elif key == "out_time_us" and not frames and value.isdigit():
                    position = int(value) / 1e6
                    if seconds and seconds > 0:
                        fraction = position / seconds
                    else:
                        label = f"Encoded {position:.1f} s"
                elif key == "progress":
                    report((.85 if frames else .96) * min(1, fraction), label)
                elif not key.isidentifier() or not _:
                    detail = (detail + line)[-650:]
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            raise ValueError(detail.strip() or "FFmpeg could not process this file.")


def transcode(src, tmp, info, action, report=None):
    animation = info.get("animation")
    opts = ["-nostdin", "-xerror", "-n", "-protocol_whitelist", "file"]
    if animation:
        opts += ["-f", animation, "-ignore_loop", "1"]
        if animation != "apng":
            opts += ["-min_delay", "1"]
    else:
        opts += ["-format_whitelist", VIDEO_INPUTS]
    opts += ["-i", str(src), "-map", "0:V:0", "-map", "0:a?", "-map_metadata", "-1",
             "-map_chapters", "-1"]
    if action == "remux":
        opts += ["-c:v", "copy", "-tag:v", "avc1"]
    else:
        # Flatten transparent artwork onto white, then pad odd dimensions without cropping.
        filters = []
        if animation:
            # White matte = 1 - (1 - RGB) * alpha. Use native planar operations.
            filters += ["format=gbrap", "negate", "premultiply=inplace=1:planes=7",
                        "negate", "format=gbrp"]
        if needs_fit(info):
            filters += ["scale=w='if(gte(iw,ih),3840,2160)':h='if(gte(iw,ih),2160,3840)'"
                        ":force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"]
        if info["width"] % 2 or info["height"] % 2:
            filters += ["format=yuv444p", "pad=ceil(iw/2)*2:ceil(ih/2)*2:0:0:white"]
        filters.append("format=yuv420p")
        opts += ["-vf", ",".join(filters), "-c:v", "libx264", "-preset", "medium",
                 "-crf", "17", "-pix_fmt", "yuv420p"]
        if animation:
            # Some demuxers report a nominal 1000 fps for a millisecond clock.
            # Avoid x264 assigning level 6.2 to a slow animation on that basis.
            short, long = sorted((info["width"], info["height"]))
            level = "4.2" if short <= 1080 and long <= 1920 else "5.2"
            opts += ["-fps_mode", "vfr", "-level:v", level, "-enc_time_base", "1:1000",
                     "-bf", "0", "-video_track_timescale", "1000"]
        else:
            opts += ["-fpsmax", "60"]
    for i, a in enumerate(info["audio"]):
        if audio_ok(a):
            opts += [f"-c:a:{i}", "copy"]
        else:
            opts += [f"-c:a:{i}", "aac", f"-b:a:{i}", "192k", f"-ar:a:{i}", "48000",
                     f"-ac:a:{i}", str(min(2, a.get("channels") or 2))]
    opts += ["-movflags", "+faststart", "-f", "mp4", str(tmp)]
    if report:
        encode_with_progress(opts, info, action, report)
        report(.86 if animation else .98, "Checking MP4")
    else:
        execute("ffmpeg", opts)
    result = probe(tmp)
    if (result["codec"] != "h264" or action_for(tmp, result) != "copy"
            or len(result["audio"]) != len(info["audio"])
            or not result["seconds"] or any(a.get("codec_name") != "aac" for a in result["audio"])):
        raise ValueError("Output did not pass the video and audio checks.")
    if info.get("seconds") and abs(result["seconds"] - info["seconds"]) > max(1, .01 * info["seconds"]):
        raise ValueError("Output duration differs from source. No output kept.")
    if animation:
        timings = json.loads(execute("ffprobe", [
            "-select_streams", "v:0", "-show_entries", "packet=pts_time,duration_time",
            "-of", "json", str(tmp)]))["packets"]
        if len(timings) != info["frames"]:
            raise ValueError("Animation frame count changed. No output kept.")
        with Image.open(src) as im:
            offset = int(bool(im.info.get("default_image")))
            for i, packet in enumerate(timings):
                if report:
                    report(.87 + .12 * i / len(timings), "Checking frame timing")
                im.seek(i + offset)
                im.load()
                delay = im.info.get("duration")
                if delay and abs(float(packet["duration_time"]) * 1000 - delay) > 2:
                    raise ValueError(f"Frame {i+1} timing changed. No output kept.")


def save_video(row, check, report=None):
    src, dst = Path(row["source"]), Path(row["output"])
    check(src)
    check(dst)
    if os.name != "nt" or dst.exists():
        raise ValueError("Destination unavailable. Preview again.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    # A private per-job folder lets FFmpeg use -n even for the temporary MP4.
    with tempfile.TemporaryDirectory(prefix=".mangapress-", dir=dst.parent) as d:
        tmp = Path(d) / "output.mp4"
        if row["action"] == "copy":
            with src.open("rb") as source, tmp.open("xb") as target:
                while block := source.read(4 * 1024 * 1024):
                    target.write(block)
                    if report:
                        report(target.tell() / max(1, row["stamp"][0]), "Copying MP4")
        else:
            transcode(src, tmp, row["info"], row["action"], report)
        check(dst)
        st = src.stat()
        if [st.st_size, st.st_mtime_ns, st.st_ino] != row["stamp"]:
            raise ValueError("Source changed during export.")
        os.rename(tmp, dst)
    return dict(saved=str(dst), count=1, action=row["action"])
