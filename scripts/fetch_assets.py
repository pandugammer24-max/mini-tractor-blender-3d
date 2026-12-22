#!/usr/bin/env python3
"""Download CC0 PBR textures, sunny HDRI, and photoscanned 3D boulder from Poly Haven.

Pure Python 3 stdlib (no external packages needed). Skips files already on disk.
"""
import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

API_BASE = "https://api.polyhaven.com/files"
USER_AGENT = "mini-tractor-blender-3d/1.0 (https://github.com)"

TEXTURE_SETS = [
    "coast_sand_01",
    "red_brick",
    "brushed_concrete",
    "oak_wood_planks",
]
HDRI_ID = "citrus_orchard_puresky"
MODEL_ID = "boulder_01"


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def download_file(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  [skip] {dest.name} ({dest.stat().st_size:,} bytes)")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    print(f"  [get]  {dest.name} ...")
    with urllib.request.urlopen(req, timeout=120) as resp:
        tmp = dest.with_suffix(dest.suffix + ".part")
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
        tmp.replace(dest)
    print(f"  [done] {dest.name} ({dest.stat().st_size:,} bytes)")


def pick_entry(files_json: dict, map_key: str, res_pref=("2k", "1k"), fmt_pref=("jpg", "png")):
    bucket = files_json.get(map_key)
    if not isinstance(bucket, dict):
        return None
    for res in res_pref:
        res_dict = bucket.get(res)
        if not isinstance(res_dict, dict):
            continue
        for fmt in fmt_pref:
            entry = res_dict.get(fmt)
            if isinstance(entry, dict) and entry.get("url"):
                return entry, res, fmt
    return None


def download_hdri(out_dir: Path) -> None:
    print(f"=== HDRI: {HDRI_ID} ===")
    data = fetch_json(f"{API_BASE}/{HDRI_ID}")
    picked = pick_entry(data, "hdri", res_pref=("2k", "1k"), fmt_pref=("hdr", "exr"))
    if not picked:
        print(f"  [warn] No HDRI found for {HDRI_ID}")
        return
    entry, res, fmt = picked
    download_file(entry["url"], out_dir / f"{HDRI_ID}_{res}.{fmt}")


def download_texture_set(asset_id: str, out_dir: Path) -> None:
    print(f"=== Texture Set: {asset_id} ===")
    data = fetch_json(f"{API_BASE}/{asset_id}")
    asset_dir = out_dir / asset_id

    for canonical, candidates in [
        ("diffuse", ("Diffuse",)),
        ("normal", ("nor_gl",)),
        ("rough", ("Rough", "arm")),
        ("disp", ("Displacement",)),
    ]:
        picked = None
        chosen_key = None
        for key in candidates:
            picked = pick_entry(data, key, res_pref=("2k", "1k"), fmt_pref=("jpg", "png"))
            if picked:
                chosen_key = key
                break
        if not picked:
            continue
        entry, res, fmt = picked
        suffix = "_arm" if chosen_key == "arm" else ""
        download_file(entry["url"], asset_dir / f"{canonical}{suffix}.{fmt}")


def download_model(asset_id: str, out_dir: Path) -> None:
    print(f"=== 3D Model: {asset_id} ===")
    data = fetch_json(f"{API_BASE}/{asset_id}")
    picked = pick_entry(data, "gltf", res_pref=("1k", "2k"), fmt_pref=("gltf",))
    if not picked:
        print(f"  [warn] No glTF model found for {asset_id}")
        return
    entry, res, fmt = picked
    model_dir = out_dir / asset_id
    main_name = Path(entry["url"]).name
    download_file(entry["url"], model_dir / main_name)

    includes = entry.get("include") or {}
    for rel_path, inc_info in includes.items():
        if isinstance(inc_info, dict) and inc_info.get("url"):
            download_file(inc_info["url"], model_dir / rel_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch Poly Haven CC0 PBR assets.")
    parser.add_argument("--out-dir", default="assets/pbr", help="Target directory (default: assets/pbr)")
    args = parser.parse_args()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Downloading Poly Haven CC0 assets into: {out_dir}")

    try:
        download_hdri(out_dir)
        for tex_id in TEXTURE_SETS:
            download_texture_set(tex_id, out_dir)
        download_model(MODEL_ID, out_dir)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"[error] Failed while downloading assets: {exc}", file=sys.stderr)
        return 1

    print("All Poly Haven CC0 assets are ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
