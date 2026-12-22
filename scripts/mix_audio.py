#!/usr/bin/env python3
"""Mix Blender PNG frame sequence with upbeat BGM & frame-accurate SFX via FFmpeg."""
import argparse
import subprocess
import sys
from pathlib import Path

DURATION_S = 60.0

# Exact synchronized cue table: (filename, start_sec, volume)
SFX_CUES = [
    # Construction & machinery lane
    ("tractor-engine.mp3", 0.20, 0.34),
    ("tractor-engine.mp3", 10.10, 0.32),
    ("digging-dirt.mp3", 12.85, 0.52),
    ("digging-dirt.mp3", 15.95, 0.52),
    ("tractor-engine.mp3", 18.00, 0.32),
    ("tractor-engine.mp3", 20.15, 0.32),
    ("water-splash.mp3", 24.02, 0.60),
    ("water-splash.mp3", 25.82, 0.60),
    ("water-splash.mp3", 27.62, 0.60),
    ("switch-click.mp3", 31.26, 0.78),
    ("cement-mixer.mp3", 31.65, 0.36),
    ("water-splash.mp3", 34.45, 0.40),
    ("brick-tap.mp3", 41.00, 0.55),
    ("brick-tap.mp3", 41.75, 0.55),
    ("brick-tap.mp3", 42.50, 0.55),
    ("brick-tap.mp3", 43.25, 0.55),
    ("brick-tap.mp3", 44.00, 0.55),
    ("brick-tap.mp3", 44.75, 0.55),
    ("brick-tap.mp3", 45.50, 0.55),
    ("brick-tap.mp3", 46.25, 0.55),
    ("brick-tap.mp3", 47.15, 0.52),
    ("brick-tap.mp3", 47.90, 0.52),
    ("tractor-engine.mp3", 50.65, 0.36),
    ("tractor-engine.mp3", 53.45, 0.32),
    # Cartoon reactions, transitions & victory lane
    ("croc-snap.mp3", 4.78, 0.75),
    ("water-splash.mp3", 4.82, 0.54),
    ("cartoon-boing.mp3", 5.52, 0.56),
    ("pop.mp3", 7.45, 0.52),
    ("whoosh-short.mp3", 9.72, 0.48),
    ("pop.mp3", 14.55, 0.48),
    ("whoosh-short.mp3", 19.72, 0.48),
    ("whoosh-short.mp3", 29.72, 0.48),
    ("whoosh-short.mp3", 39.72, 0.48),
    ("sparkle.mp3", 48.55, 0.55),
    ("chime.mp3", 48.60, 0.44),
    ("pop.mp3", 50.52, 0.48),
    ("croc-snap.mp3", 52.58, 0.65),
    ("horn-toot.mp3", 53.40, 0.34),
    ("cheer-yay.mp3", 54.80, 0.58),
    ("pop.mp3", 56.18, 0.48),
    ("chime.mp3", 57.60, 0.52),
]


def build_ffmpeg_cmd(audio_dir: Path, output_path: Path, frames_pattern: str = "",
                     fps: int = 30, upscale_1080p: bool = False, audio_only: bool = False):
    bgm_path = audio_dir / "bgm" / "main-bgm.mp3"
    sfx_dir = audio_dir / "sfx"
    if not bgm_path.exists():
        raise FileNotFoundError(f"Missing BGM: {bgm_path}")

    cmd = ["ffmpeg", "-y"]
    if not audio_only:
        cmd += ["-framerate", str(fps), "-start_number", "1", "-i", frames_pattern]
        bgm_idx = 1
    else:
        bgm_idx = 0

    cmd += ["-i", str(bgm_path)]
    filters = [
        f"[{bgm_idx}:a]atrim=0:{DURATION_S},asetpts=PTS-STARTPTS,"
        f"volume=0.34,afade=t=in:st=0:d=0.5,afade=t=out:st={DURATION_S - 2.2}:d=2.2[a_bgm]"
    ]
    mix_labels = ["[a_bgm]"]

    next_idx = bgm_idx + 1
    for i, (fname, start_s, vol) in enumerate(SFX_CUES):
        sfx_p = sfx_dir / fname
        if not sfx_p.exists():
            print(f"[warn] Skipping missing SFX: {sfx_p}", file=sys.stderr)
            continue
        cmd += ["-i", str(sfx_p)]
        delay_ms = int(round(start_s * 1000))
        lbl = f"[a_s{i}]"
        filters.append(
            f"[{next_idx}:a]volume={vol:.3f},adelay={delay_ms}|{delay_ms},apad=whole_dur={DURATION_S},atrim=0:{DURATION_S}[s{i}_p]"
        )
        filters.append(f"[s{i}_p]asetpts=PTS-STARTPTS{lbl}")
        mix_labels.append(lbl)
        next_idx += 1

    filters.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:normalize=0:dropout_transition=0,"
        f"loudnorm=I=-15:TP=-1.5:LRA=11[a_out]"
    )

    cmd += ["-filter_complex", ";".join(filters)]
    if audio_only:
        cmd += ["-map", "[a_out]", "-t", str(DURATION_S), "-c:a", "libmp3lame", "-b:a", "192k", str(output_path)]
    else:
        cmd += ["-map", "0:v:0", "-map", "[a_out]", "-t", str(DURATION_S)]
        if upscale_1080p:
            cmd += ["-vf", "scale=1920:1080:flags=lanczos"]
        cmd += [
            "-c:v", "libx264",
            "-crf", "18",
            "-preset", "medium",
            "-pix_fmt", "yuv420p",
            "-r", str(fps),
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "48000",
            "-movflags", "+faststart",
            str(output_path),
        ]
    return cmd


def main() -> int:
    p = argparse.ArgumentParser(description="Stitch Blender frames + BGM + SFX into MP4.")
    p.add_argument("--frames", default="renders/frame_%04d.png")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--upscale-1080p", action="store_true", help="Lanczos-upscale rendered frames to 1920x1080")
    p.add_argument("--audio-dir", default="assets/audio")
    p.add_argument("--output", default="mini-tractor-bridge-3d-blender.mp4")
    p.add_argument("--audio-only-test", default="", help="Write mixed audio test MP3 without video frames")
    args = p.parse_args()

    audio_dir = Path(args.audio_dir).resolve()
    if args.audio_only_test:
        out_p = Path(args.audio_only_test).resolve()
        cmd = build_ffmpeg_cmd(audio_dir, out_p, audio_only=True)
    else:
        out_p = Path(args.output).resolve()
        cmd = build_ffmpeg_cmd(
            audio_dir, out_p, frames_pattern=args.frames,
            fps=args.fps, upscale_1080p=args.upscale_1080p, audio_only=False,
        )

    print(f"Running FFmpeg -> {out_p} ...")
    res = subprocess.run(cmd)
    if res.returncode != 0:
        print(f"[error] FFmpeg exited {res.returncode}", file=sys.stderr)
        return res.returncode
    print(f"[done] Wrote {out_p} ({out_p.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
