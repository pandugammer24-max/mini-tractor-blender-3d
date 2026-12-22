# Mini Tractor Bridge 3D — Blender 4.2 Cycles (GitHub Actions + Free Colab GPU)

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/pandugammer24-max/mini-tractor-blender-3d/blob/main/render_colab_gpu.ipynb)

**1-Click Google Colab Free T4 GPU Link:**  
https://colab.research.google.com/github/pandugammer24-max/mini-tractor-blender-3d/blob/main/render_colab_gpu.ipynb

A complete **Zero-Time-Waste** real 3D diorama rendering pipeline built for **Blender 4.2.9 LTS Cycles** with:
- Real **CC0 Poly Haven 2K PBR textures** (`coast_sand_01`, `red_brick`, `brushed_concrete`, `oak_wood_planks`), sunny HDRI lighting (`citrus_orchard_puresky`), and photoscanned 3D boulders (`boulder_01`) — downloaded automatically by `scripts/fetch_assets.py`.
- **AgX** color management + **OpenImageDenoise** + **DSLR 50mm f/2.8 shallow depth-of-field** macro camera.
- Full 60-second animation (`1,800 frames @ 30 fps`, `1920×1080`) featuring:
  1. **Scene 1 (0–10s):** Crocodile River Danger — mini tractor approaches stick raft, crocodile lunges & snaps, peanut workers jump in shock.
  2. **Scene 2 (10–20s):** Yellow tracked excavator performs 2 articulated scoop-lift-swing-dump cycles into the orange dump trailer.
  3. **Scene 3 (20–30s):** 3 ribbed blue PVC drainage pipes lowered across the riverbed.
  4. **Scene 4 (30–40s):** Green motorized cement mixer + grey DIY red rocker-switch box flips ON (green LED glows!), drum spins & pours wet concrete over pipes.
  5. **Scene 5 (40–50s):** 42 individual terracotta red bricks snap into arched piers, deck & walls + red/oak wooden guardrails.
  6. **Scene 6 (50–60s):** Loaded tractor & excavator drive safely over the finished bridge while crocodile snaps in front of the pipes + dancing workers & crane pull-back.
- Upbeat acoustic farm folk BGM + synchronized SFX (`scripts/mix_audio.py`), already included in `assets/audio/`.

---

## Step 1: Push to GitHub (Public Repo = Free Unlimited Minutes)
1. Create a new **Public** repository on GitHub named `mini-tractor-blender-3d` (leave README/.gitignore unchecked).
2. Run inside this folder:
```bash
git remote add origin https://github.com/pandugammer24-max/mini-tractor-blender-3d.git
git push -u origin main
```

## Step 2: Zero-Time-Waste Preview First (~2–3 min)
1. Open your GitHub repo → **Actions** tab → **`1. Render 4 Preview Test Frames`** → **Run workflow**.
2. Once finished, download the **`preview-frames`** artifact and inspect `preview-grid.png` (frames `30, 450, 1080, 1590`).
3. Confirm the real 3D Cycles lighting, textures, framing, and materials look awesome before rendering all 1,800 frames!

## Step 3: Full 60s Video (2 Ways)
- **Option A — GitHub Actions (15 Parallel CPU Runners):**
  Go to **Actions** → **`2. Render Full 60s 3D Video (Parallel + Audio)`** → **Run workflow**.
  Downloads artifact **`mini-tractor-bridge-3d-blender-mp4`** with music + all SFX already mixed!
- **Option B — Google Colab (Free T4 GPU, Fastest Single-Machine Render):**
  Upload `render_colab_gpu.ipynb` to Google Colab, set **Runtime → Change runtime type → T4 GPU**, update `REPO_URL` in Cell 2, and run Cells 1–4.

---

### Audio Credits
See `assets/audio/sfx/CREDITS.md` for sound effect attribution details.
