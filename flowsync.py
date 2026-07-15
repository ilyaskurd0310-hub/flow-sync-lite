#!/usr/bin/env python3
"""
FlowSync Lite - CLI Core Engine
================================
Automates documentary video editing prep:
  1. Reads a timestamped script
  2. Renames images in a folder to match scene timestamps
  3. Generates a Premiere Pro compatible XML timeline (image + voice track)

USAGE:
    python flowsync.py --script script.txt --images ./images --voice voice.mp3 --output ./output

REQUIREMENTS:
    pip install mutagen
    (mutagen is used to read mp3/wav duration. If not installed, you can
     still run everything except automatic voice-length detection -- the
     script will ask you to type the duration manually instead.)

script.txt FORMAT (one timestamp per scene, anywhere in the line):
    00:00  Intro line of narration...
    00:04  Second line...
    00:09  Third line...
    00:15  Fourth line...

Timestamps must be in MM:SS or HH:MM:SS format, in increasing order.
"""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import shutil
from pathlib import Path

# ---------------------------------------------------------------------------
# Optional dependency: mutagen (for reading real audio duration)
# ---------------------------------------------------------------------------
try:
    from mutagen import File as MutagenFile
    HAVE_MUTAGEN = True
except ImportError:
    HAVE_MUTAGEN = False


IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
TIMESTAMP_RE = re.compile(r"\b(\d{1,2}:)?(\d{1,2}):(\d{2})\b")


# ---------------------------------------------------------------------------
# STEP 1-2: Read script + extract timestamps
# ---------------------------------------------------------------------------
def parse_timestamp(match):
    h = match.group(1)
    m = int(match.group(2))
    s = int(match.group(3))
    hours = int(h.rstrip(":")) if h else 0
    return hours * 3600 + m * 60 + s


def extract_timestamps(script_path):
    text = Path(script_path).read_text(encoding="utf-8", errors="ignore")
    timestamps = []
    for line in text.splitlines():
        match = TIMESTAMP_RE.search(line)
        if match:
            timestamps.append(parse_timestamp(match))

    if not timestamps:
        raise ValueError("No timestamps found in script. Expected format like 00:04 or 01:02:15.")

    # sanity check: must be strictly increasing
    for i in range(1, len(timestamps)):
        if timestamps[i] <= timestamps[i - 1]:
            raise ValueError(
                f"Timestamps are not in increasing order at position {i} "
                f"({timestamps[i-1]}s -> {timestamps[i]}s). Fix the script and retry."
            )
    return timestamps


# ---------------------------------------------------------------------------
# STEP 3: Scene durations
# ---------------------------------------------------------------------------
def compute_scene_durations(timestamps, total_duration=None):
    durations = []
    for i in range(len(timestamps) - 1):
        durations.append(timestamps[i + 1] - timestamps[i])

    # last scene runs until the end of the voice track (or is asked manually)
    if total_duration is not None:
        last = round(total_duration - timestamps[-1])
        if last <= 0:
            raise ValueError(
                "Voice file is shorter than the last scene's timestamp. Check your files."
            )
        durations.append(last)
    else:
        durations.append(None)  # caller must fill this in
    return durations


# ---------------------------------------------------------------------------
# STEP 5-6: Scan + natural sort images
# ---------------------------------------------------------------------------
def natural_sort_key(name):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def scan_images(folder):
    folder = Path(folder)
    files = [f for f in folder.iterdir() if f.suffix.lower() in IMAGE_EXTS]
    files.sort(key=lambda f: natural_sort_key(f.name))
    return files


# ---------------------------------------------------------------------------
# STEP 7-8: Validate count + duplicates
# ---------------------------------------------------------------------------
def file_hash(path, block_size=65536):
    h = hashlib.md5()
    with open(path, "rb") as f:
        while chunk := f.read(block_size):
            h.update(chunk)
    return h.hexdigest()


def validate_images(images, scene_count):
    if len(images) != scene_count:
        raise ValueError(
            f"Image count ({len(images)}) does not match scene count ({scene_count}). "
            f"Add/remove images or fix the script timestamps."
        )

    hashes = {}
    duplicates = []
    for img in images:
        h = file_hash(img)
        if h in hashes:
            duplicates.append((hashes[h], img.name))
        else:
            hashes[h] = img.name

    if duplicates:
        msg = "Duplicate images detected:\n" + "\n".join(
            f"  - {a}  ==  {b}" for a, b in duplicates
        )
        raise ValueError(msg)


# ---------------------------------------------------------------------------
# STEP 9-12: Backup, rename, report
# ---------------------------------------------------------------------------
def seconds_to_hhmmss_tag(seconds):
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h:
        return f"{h:02d}-{m:02d}-{s:02d}"
    return f"{m:02d}-{s:02d}"


def rename_images(images, timestamps, output_dir):
    output_dir = Path(output_dir)
    renamed_dir = output_dir / "Renamed_Images"
    renamed_dir.mkdir(parents=True, exist_ok=True)

    backup = []
    report_rows = []
    new_paths = []

    for i, (img, ts) in enumerate(zip(images, timestamps), start=1):
        tag = seconds_to_hhmmss_tag(ts)
        new_name = f"{i:04d}_{tag}{img.suffix.lower()}"
        new_path = renamed_dir / new_name

        shutil.copy2(img, new_path)  # copy, never touch originals
        new_paths.append(new_path)

        backup.append({"original_name": img.name, "original_path": str(img), "new_name": new_name})
        report_rows.append({"Old Name": img.name, "New Name": new_name, "Timestamp": tag})

    # backup.json
    with open(output_dir / "backup.json", "w", encoding="utf-8") as f:
        json.dump(backup, f, indent=2)

    # rename_report.csv
    with open(output_dir / "rename_report.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["Old Name", "New Name", "Timestamp"])
        writer.writeheader()
        writer.writerows(report_rows)

    return new_paths


# ---------------------------------------------------------------------------
# STEP 13-14: Voice duration
# ---------------------------------------------------------------------------
def get_voice_duration(voice_path):
    if HAVE_MUTAGEN:
        audio = MutagenFile(voice_path)
        if audio is not None and audio.info is not None:
            return audio.info.length
    # fallback: ask manually
    print(f"\n[!] Could not auto-read duration of '{voice_path}'.")
    print("    Install mutagen for auto-detection: pip install mutagen")
    while True:
        raw = input("    Enter voice length manually as MM:SS -> ").strip()
        m = TIMESTAMP_RE.search(raw)
        if m:
            return parse_timestamp(m)
        print("    Invalid format, try again (e.g. 8:42)")


# ---------------------------------------------------------------------------
# STEP 15-21: Premiere-compatible XML (Final Cut Pro XML interchange format,
# which Premiere Pro imports natively via File > Import)
# ---------------------------------------------------------------------------
def generate_premiere_xml(new_image_paths, durations, voice_path, voice_duration, fps, output_dir):
    output_dir = Path(output_dir)
    frame_durations = [round(d * fps) for d in durations]
    total_frames = sum(frame_durations)

    def esc(p):
        return str(p).replace("&", "&amp;")

    clip_items = []
    cursor = 0
    for i, (img_path, dur_frames) in enumerate(zip(new_image_paths, frame_durations), start=1):
        clip_items.append(f"""
                <clipitem id="clipitem-{i}">
                    <name>{esc(img_path.name)}</name>
                    <duration>{dur_frames}</duration>
                    <rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>
                    <start>{cursor}</start>
                    <end>{cursor + dur_frames}</end>
                    <in>0</in>
                    <out>{dur_frames}</out>
                    <file id="file-{i}">
                        <name>{esc(img_path.name)}</name>
                        <pathurl>file://localhost/{esc(img_path.as_posix())}</pathurl>
                        <duration>{dur_frames}</duration>
                        <rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>
                        <media><video><duration>{dur_frames}</duration></video></media>
                    </file>
                </clipitem>""")
        cursor += dur_frames

    voice_frames = round(voice_duration * fps)
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE xmeml>
<xmeml version="5">
    <sequence>
        <name>FlowSync_Timeline</name>
        <duration>{max(total_frames, voice_frames)}</duration>
        <rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>
        <media>
            <video>
                <track>{''.join(clip_items)}
                </track>
            </video>
            <audio>
                <track>
                    <clipitem id="audioclip-1">
                        <name>{esc(Path(voice_path).name)}</name>
                        <duration>{voice_frames}</duration>
                        <rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>
                        <start>0</start>
                        <end>{voice_frames}</end>
                        <in>0</in>
                        <out>{voice_frames}</out>
                        <file id="audiofile-1">
                            <name>{esc(Path(voice_path).name)}</name>
                            <pathurl>file://localhost/{esc(Path(voice_path).resolve().as_posix())}</pathurl>
                            <duration>{voice_frames}</duration>
                            <rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>
                            <media><audio><channelcount>2</channelcount></audio></media>
                        </file>
                    </clipitem>
                </track>
            </audio>
        </media>
    </sequence>
</xmeml>
"""
    xml_path = output_dir / "FlowSync_Timeline.xml"
    xml_path.write_text(xml, encoding="utf-8")

    # also dump raw timeline data as JSON for reference/debugging
    timeline_data = {
        "fps": fps,
        "clips": [
            {"image": p.name, "start_frame": sum(frame_durations[:i]), "duration_frames": d}
            for i, (p, d) in enumerate(zip(new_image_paths, frame_durations))
        ],
        "voice_file": str(voice_path),
        "voice_duration_seconds": voice_duration,
    }
    (output_dir / "timeline_data.json").write_text(json.dumps(timeline_data, indent=2), encoding="utf-8")

    return xml_path


# ---------------------------------------------------------------------------
# MAIN PIPELINE
# ---------------------------------------------------------------------------
def run(script_path, images_folder, voice_path, output_dir, fps=30):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    print("STEP 1-2: Reading script and extracting timestamps...")
    timestamps = extract_timestamps(script_path)
    print(f"   Found {len(timestamps)} timestamps.")

    print("STEP 13-14: Reading voice file duration...")
    voice_duration = get_voice_duration(voice_path)
    print(f"   Voice length: {voice_duration:.2f} sec")

    print("STEP 3: Calculating scene durations...")
    durations = compute_scene_durations(timestamps, total_duration=voice_duration)

    print("STEP 5-6: Scanning and naturally sorting images...")
    images = scan_images(images_folder)
    print(f"   Found {len(images)} images.")

    print("STEP 7-8: Validating image count and duplicates...")
    validate_images(images, len(timestamps))
    print("   Validation passed.")

    print("STEP 9-12: Backing up, renaming, and generating report...")
    new_image_paths = rename_images(images, timestamps, output_dir)
    print(f"   Renamed images saved to: {output_dir / 'Renamed_Images'}")

    print("STEP 15-21: Generating Premiere-compatible XML timeline...")
    xml_path = generate_premiere_xml(new_image_paths, durations, voice_path, voice_duration, fps, output_dir)
    print(f"   Timeline XML saved to: {xml_path}")

    print("\n✅ DONE. Output folder:", output_dir.resolve())
    print("   In Premiere Pro: File > Import > select FlowSync_Timeline.xml")


def main():
    parser = argparse.ArgumentParser(description="FlowSync Lite - CLI core engine")
    parser.add_argument("--script", required=True, help="Path to timestamped script (.txt)")
    parser.add_argument("--images", required=True, help="Path to folder containing images")
    parser.add_argument("--voice", required=True, help="Path to voice file (.mp3/.wav)")
    parser.add_argument("--output", required=True, help="Output folder")
    parser.add_argument("--fps", type=int, default=30, help="Project frame rate (default: 30)")
    args = parser.parse_args()

    try:
        run(args.script, args.images, args.voice, args.output, fps=args.fps)
    except ValueError as e:
        print(f"\n❌ ERROR: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
