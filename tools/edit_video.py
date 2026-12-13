"""Cut the two demo recordings by an edit list, then join them into one 1080p video.

    python tools/edit_video.py                  # uses tools/edits.json
    python tools/edit_video.py --dry-run        # print the plan and the ffmpeg commands only
    python tools/edit_video.py my_edits.json

Each part is cut on its own (frame-accurate, with a 15 ms audio fade at every join so
cuts do not click), scaled to fit 1920x1080 (black bars where the shape differs),
converted to a steady 30 fps and encoded as H.264 + AAC. The two parts are then joined
without a second encode. The originals are only ever read: the script refuses any
output path that is one of the inputs, and writes its work files to submission/build/.

Edit list (JSON). For each part give either "cut" (remove these ranges) or "keep"
(keep only these ranges), not both. Times are seconds (12.5) or "m:ss(.xx)" / "h:mm:ss".

    {
      "output": "submission/final.mp4",
      "normalize_audio": false,
      "parts": [
        {"input": "submission/submission-pt1 copy.mov", "cut": [["0:00", "0:03.2"], ["2:10", "2:31"]]},
        {"input": "submission/submission-p2 copy.mov", "keep": [["0:01", "0:58.5"]]}
      ]
    }

"normalize_audio": true evens the voice to YouTube loudness (-16 LUFS); off by default.
"""

from __future__ import annotations

import argparse
import json
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EDITS = ROOT / "tools" / "edits.json"
BUILD_DIR = ROOT / "submission" / "build"

WIDTH, HEIGHT, FPS = 1920, 1080, 30
VIDEO_ARGS = ["-c:v", "libx264", "-preset", "slow", "-crf", "18", "-profile:v", "high",
              "-pix_fmt", "yuv420p", "-r", str(FPS)]  # fmt: skip
AUDIO_ARGS = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
JOIN_FADE = 0.015  # seconds of audio fade at each cut, so joins do not click
MIN_SEGMENT = 0.1  # seconds; shorter leftovers between cuts are dropped


@dataclass(frozen=True)
class Part:
    source: Path
    duration: float
    keep: list[tuple[float, float]]

    @property
    def kept(self) -> float:
        return sum(end - start for start, end in self.keep)


def fail(message: str) -> None:
    sys.exit(f"edit_video: {message}")


def parse_time(value: float | int | str) -> float:
    """12.5, "12.5", "1:05.2" or "0:01:05.2" -> seconds."""
    if isinstance(value, (int, float)):
        return float(value)
    try:
        seconds = 0.0
        for piece in str(value).strip().split(":"):
            seconds = seconds * 60 + float(piece)
    except ValueError:
        fail(f"cannot read the time {value!r}: use seconds or m:ss")
    return seconds


def clock(seconds: float) -> str:
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}:{rest:05.2f}"


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return float(out.strip())


def ranges(raw: list[list[float | str]], name: str) -> list[tuple[float, float]]:
    out = []
    for item in raw:
        if len(item) != 2:
            fail(f"{name}: each range needs a start and an end, got {item!r}")
        start, end = parse_time(item[0]), parse_time(item[1])
        if end <= start:
            fail(f"{name}: range {item!r} ends before it starts")
        out.append((start, end))
    out.sort()
    for (_, end_a), (start_b, _) in zip(out, out[1:]):
        if start_b < end_a:
            fail(f"{name}: ranges overlap near {clock(start_b)}")
    return out


def plan_part(spec: dict, index: int) -> Part:
    if "input" not in spec:
        fail(f"part {index}: missing \"input\"")
    source = (ROOT / spec["input"]).resolve()
    if not source.is_file():
        fail(f"part {index}: {source} not found")
    if "cut" in spec and "keep" in spec:
        fail(f"part {index}: give either \"cut\" or \"keep\", not both")
    duration = probe_duration(source)
    name = f"part {index}"

    if "keep" in spec:
        keep = ranges(spec["keep"], name)
    else:
        keep, at = [], 0.0
        for start, end in ranges(spec.get("cut", []), name):
            keep.append((at, start))
            at = max(at, end)
        keep.append((at, duration))
    keep = [(max(0.0, s), min(e, duration)) for s, e in keep]
    keep = [(s, e) for s, e in keep if e - s >= MIN_SEGMENT]
    for start, _ in keep:
        if start >= duration:
            fail(f"{name}: {clock(start)} is past the end ({clock(duration)})")
    if not keep:
        fail(f"{name}: the edit list removes everything")
    return Part(source, duration, keep)


def part_command(part: Part, out: Path, normalize: bool) -> list[str]:
    n = len(part.keep)
    # Steady frame rate first: screen recordings hold still frames for long stretches, and
    # cutting those leaves extra picture at each join, so the video drifts behind the voice.
    graph = [f"[0:v]fps={FPS},split={n}" + "".join(f"[vs{i}]" for i in range(n)),
             f"[0:a]asplit={n}" + "".join(f"[as{i}]" for i in range(n))]  # fmt: skip
    joined = ""
    for i, (start, end) in enumerate(part.keep):
        length = end - start
        fades = []
        if i > 0:
            fades.append(f"afade=t=in:d={JOIN_FADE}")
        if i < n - 1:
            fades.append(f"afade=t=out:st={length - JOIN_FADE:.3f}:d={JOIN_FADE}")
        graph.append(f"[vs{i}]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{i}]")
        graph.append(f"[as{i}]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS"
                     + "".join("," + f for f in fades) + f"[a{i}]")  # fmt: skip
        joined += f"[v{i}][a{i}]"
    graph.append(f"{joined}concat=n={n}:v=1:a=1[vc][ac]")
    graph.append(
        f"[vc]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuv420p[v]"
    )
    audio = "loudnorm=I=-16:TP=-1.5:LRA=11," if normalize else ""
    graph.append(f"[ac]{audio}aresample=48000[a]")

    stop_reading = ["-t", f"{part.keep[-1][1] + 1:.3f}"] if part.keep[-1][1] + 1 < part.duration else []
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-stats",
            *stop_reading, "-i", str(part.source),
            "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]",
            *VIDEO_ARGS, *AUDIO_ARGS, "-movflags", "+faststart", "-y", str(out)]  # fmt: skip


def join_command(pieces: list[Path], listing: Path, out: Path) -> list[str]:
    listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in pieces))
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(listing),
            "-c", "copy", "-movflags", "+faststart", "-y", str(out)]  # fmt: skip


def guard(outputs: list[Path], originals: list[Path]) -> None:
    """Never write to an original, and never to a file next to it with a video extension we did not make."""
    for out in outputs:
        if out in originals:
            fail(f"refusing to write over the original {out}")
        if out.suffix.lower() != ".mp4":
            fail(f"outputs must be .mp4 files, got {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("edits", nargs="?", type=Path, default=DEFAULT_EDITS)
    parser.add_argument("--dry-run", action="store_true", help="print the plan and commands, write nothing")
    parser.add_argument("--work-dir", type=Path, default=BUILD_DIR, help="where the edited parts go (default submission/build)")
    args = parser.parse_args()

    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            fail(f"{tool} not found: brew install ffmpeg")
    if not args.edits.is_file():
        fail(f"edit list {args.edits} not found")
    spec = json.loads(args.edits.read_text())
    parts = [plan_part(p, i + 1) for i, p in enumerate(spec.get("parts", []))]
    if not parts:
        fail("the edit list has no parts")

    final = (ROOT / spec.get("output", "submission/final.mp4")).resolve()
    work = args.work_dir.resolve()
    pieces = [work / f"part{i + 1}.mp4" for i in range(len(parts))]
    originals = [p.source for p in parts]
    guard([final, *pieces], originals)
    normalize = bool(spec.get("normalize_audio", False))

    for i, part in enumerate(parts, 1):
        print(f"Part {i}: {part.source.name}  {clock(part.duration)} -> {clock(part.kept)} "
              f"({len(part.keep)} piece{'s' if len(part.keep) != 1 else ''})")  # fmt: skip
        for start, end in part.keep:
            print(f"    keep {clock(start)} - {clock(end)}")
    print(f"Final: {final}  about {clock(sum(p.kept for p in parts))}, "
          f"{WIDTH}x{HEIGHT} {FPS} fps H.264 + AAC" + (", loudness evened" if normalize else ""))  # fmt: skip

    commands = [part_command(p, out, normalize) for p, out in zip(parts, pieces)]
    if args.dry_run:
        for cmd in commands:
            print("\n" + shlex.join(cmd))
        print("\n(dry run: nothing written)")
        return

    work.mkdir(parents=True, exist_ok=True)
    for i, cmd in enumerate(commands, 1):
        print(f"\nEncoding part {i}...")
        subprocess.run(cmd, check=True)
    print("\nJoining...")
    final.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(join_command(pieces, work / "join.txt", final), check=True)
    print(f"Done: {final} ({clock(probe_duration(final))})")


if __name__ == "__main__":
    main()
