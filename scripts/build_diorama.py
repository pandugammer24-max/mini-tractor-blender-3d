#!/usr/bin/env python3
"""Blender 4.2.9 LTS Cycles Photorealistic 3D Miniature Diorama Builder & Animator.

Builds: "DIY Mini Tractor Builds a Strong Brick Bridge Across Crocodile River!"
Timeline: 1800 frames @ 30 fps = 60.0 seconds (1920x1080, AgX, OpenImageDenoise).

Usage (headless):
  blender --background --python scripts/build_diorama.py -- \
    --assets-dir assets/pbr --out-dir renders --samples 48 \
    --render-frames 30,450,1080,1590
"""
import argparse
import math
import os
import random
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Vector

# ── Constants ─────────────────────────────────────────────────────────────────
FPS = 30
TOTAL_FRAMES = 1800
RIVER_HALF_W = 2.05
WATER_Z = -0.40
BED_Z = -1.25


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    p = argparse.ArgumentParser(description="Build & render 3D diorama in Blender 4.2 Cycles.")
    p.add_argument("--assets-dir", default="assets/pbr")
    p.add_argument("--out-dir", default="renders")
    p.add_argument("--samples", type=int, default=48)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--device", choices=["CPU", "GPU"], default="CPU")
    p.add_argument("--render-frames", default="", help="Comma-separated frame numbers (e.g. 30,450,1080,1590)")
    p.add_argument("--start", type=int, default=1)
    p.add_argument("--end", type=int, default=0, help="0 = auto full 60s length based on --fps")
    p.add_argument("--res-x", type=int, default=1920)
    p.add_argument("--res-y", type=int, default=1080)
    p.add_argument("--save-blend", default="", help="Optional path to save .blend file")
    return p.parse_args(argv)


# ── Scene Utilities ───────────────────────────────────────────────────────────
def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def get_or_create_collection(name: str):
    if name in bpy.data.collections:
        return bpy.data.collections[name]
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col


def link_to_col(obj, col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def set_smooth(obj):
    if obj.type != "MESH":
        return
    for poly in obj.data.polygons:
        poly.use_smooth = True


def add_bevel(obj, width=0.025, segments=3):
    mod = obj.modifiers.new(name="Bevel", type="BEVEL")
    mod.width = width
    mod.segments = segments
    mod.limit_method = "ANGLE"
    mod.angle_limit = math.radians(32)
    return mod


def add_box(name, size, loc, mat, col, rot=(0, 0, 0), bevel=0.025, parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (size[0], size[1], size[2])
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel > 0:
        add_bevel(obj, width=bevel, segments=2)
    set_smooth(obj)
    if mat:
        obj.data.materials.append(mat)
    link_to_col(obj, col)
    if parent:
        obj.parent = parent
    return obj


def add_cyl(name, radius, depth, loc, mat, col, rot=(0, 0, 0), verts=32, bevel=0.015, parent=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=radius, depth=depth, location=loc, rotation=rot)
    obj = bpy.context.active_object
    obj.name = name
    if bevel > 0:
        add_bevel(obj, width=bevel, segments=2)
    set_smooth(obj)
    if mat:
        obj.data.materials.append(mat)
    link_to_col(obj, col)
    if parent:
        obj.parent = parent
    return obj


def add_sphere(name, radius, loc, mat, col, scale=(1, 1, 1), segs=24, rings=16, parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segs, ring_count=rings, radius=radius, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    set_smooth(obj)
    if mat:
        obj.data.materials.append(mat)
    link_to_col(obj, col)
    if parent:
        obj.parent = parent
    return obj


def make_empty(name, loc=(0, 0, 0), col=None, parent=None):
    emp = bpy.data.objects.new(name, None)
    emp.location = loc
    (col or bpy.context.scene.collection).objects.link(emp)
    if parent:
        emp.parent = parent
    return emp


def key_loc(obj, frame, loc):
    obj.location = loc
    obj.keyframe_insert(data_path="location", frame=frame)


def key_rot(obj, frame, rot):
    obj.rotation_euler = rot
    obj.keyframe_insert(data_path="rotation_euler", frame=frame)


def key_vis(obj, frame, visible: bool):
    obj.hide_render = not visible
    obj.hide_viewport = not visible
    obj.keyframe_insert(data_path="hide_render", frame=frame)
    obj.keyframe_insert(data_path="hide_viewport", frame=frame)


def key_vis_tree(root, frame, visible: bool):
    key_vis(root, frame, visible)
    for child in root.children_recursive:
        key_vis(child, frame, visible)


# ── PBR Materials (Blender 4.2 Principled BSDF sockets) ───────────────────────
def load_image_safe(path: Path, non_color=False):
    if not path.exists():
        return None
    img = bpy.data.images.load(str(path), check_existing=True)
    img.colorspace_settings.name = "Non-Color" if non_color else "sRGB"
    return img


def make_pbr_mat(name, folder: Path, uv_scale=(1, 1), fallback_color=(0.6, 0.5, 0.4, 1.0),
                 roughness_override=None, normal_strength=1.0, box_proj=False):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (600, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (250, 0)
    bsdf.inputs["Base Color"].default_value = fallback_color
    bsdf.inputs["Roughness"].default_value = roughness_override if roughness_override is not None else 0.72
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    tex_coord = nt.nodes.new("ShaderNodeTexCoord")
    tex_coord.location = (-850, 0)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.location = (-640, 0)
    mapping.inputs["Scale"].default_value = (uv_scale[0], uv_scale[1], uv_scale[0])
    coord_out = tex_coord.outputs["Object"] if box_proj else tex_coord.outputs["Generated"]
    nt.links.new(coord_out, mapping.inputs["Vector"])

    def find_tex(stem):
        for ext in (".jpg", ".png"):
            p = folder / f"{stem}{ext}"
            if p.exists():
                return p
        return None

    diff_p = find_tex("diffuse")
    if diff_p:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.location = (-360, 260)
        tex.image = load_image_safe(diff_p, non_color=False)
        if box_proj:
            tex.projection = "BOX"
            tex.projection_blend = 0.2
        nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

    if roughness_override is None:
        r_p = find_tex("rough")
        r_arm = find_tex("rough_arm")
        if r_p:
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.location = (-360, -10)
            tex.image = load_image_safe(r_p, non_color=True)
            if box_proj:
                tex.projection = "BOX"
            nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])
        elif r_arm:
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.location = (-360, -10)
            tex.image = load_image_safe(r_arm, non_color=True)
            if box_proj:
                tex.projection = "BOX"
            sep = nt.nodes.new("ShaderNodeSeparateColor")
            sep.location = (-80, -10)
            nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
            nt.links.new(tex.outputs["Color"], sep.inputs["Color"])
            nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])

    nor_p = find_tex("normal")
    if nor_p:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.location = (-360, -290)
        tex.image = load_image_safe(nor_p, non_color=True)
        if box_proj:
            tex.projection = "BOX"
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.location = (-40, -290)
        nm.inputs["Strength"].default_value = normal_strength
        nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def make_plastic_mat(name, color, roughness=0.26, coat=0.65, metallic=0.0, bump_scale=40.0, bump_str=0.04):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Coat Weight"].default_value = coat
    bsdf.inputs["Coat Roughness"].default_value = 0.14
    bsdf.inputs["Specular IOR Level"].default_value = 0.55

    if bump_str > 0:
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = bump_scale
        noise.inputs["Detail"].default_value = 5.0
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = bump_str
        bump.inputs["Distance"].default_value = 0.01
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_emissive_mat(name, color, strength=4.5):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Emission Color"].default_value = color
    bsdf.inputs["Emission Strength"].default_value = strength
    return mat


def make_water_mat():
    mat = bpy.data.materials.new("RiverWater")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    # Glossy reflective turquoise water (3-4x faster than refractive glass on CPU & GPU!)
    bsdf.inputs["Base Color"].default_value = (0.05, 0.44, 0.64, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.05
    bsdf.inputs["IOR"].default_value = 1.333
    bsdf.inputs["Transmission Weight"].default_value = 0.0
    bsdf.inputs["Coat Weight"].default_value = 1.0
    bsdf.inputs["Coat Roughness"].default_value = 0.04
    bsdf.inputs["Specular IOR Level"].default_value = 0.85

    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.location = (-600, -180)
    mp.inputs["Scale"].default_value = (1.6, 1.0, 1.0)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location = (-380, -180)
    noise.inputs["Scale"].default_value = 6.5
    noise.inputs["Detail"].default_value = 6.0
    noise.inputs["Roughness"].default_value = 0.52
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-120, -180)
    bump.inputs["Strength"].default_value = 0.16
    bump.inputs["Distance"].default_value = 0.05

    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    # Animate water flow along -Y across all 1800 frames
    mp.inputs["Location"].default_value = (0.0, 0.0, 0.0)
    mp.inputs["Location"].keyframe_insert(data_path="default_value", frame=1)
    mp.inputs["Location"].default_value = (0.0, 18.0, 0.0)
    mp.inputs["Location"].keyframe_insert(data_path="default_value", frame=TOTAL_FRAMES)
    return mat


def make_croc_mat():
    mat = bpy.data.materials.new("CrocScales")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.11, 0.34, 0.14, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.36
    bsdf.inputs["Coat Weight"].default_value = 0.45
    bsdf.inputs["Coat Roughness"].default_value = 0.18

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.inputs["Scale"].default_value = 22.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.45
    bump.inputs["Distance"].default_value = 0.03
    nt.links.new(vor.outputs["Distance"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_peanut_mat():
    mat = bpy.data.materials.new("PeanutShell")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.72, 0.52, 0.28, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.82
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "DISTANCE_TO_EDGE"
    vor.inputs["Scale"].default_value = 28.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.38
    bump.inputs["Distance"].default_value = 0.02
    nt.links.new(vor.outputs["Distance"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# ── World, Lighting & Cycles Configuration ────────────────────────────────────
def setup_world_and_render(assets_dir: Path, samples: int, device: str, res_x: int, res_y: int, fps: int = 30):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.render.fps = fps
    if fps != FPS:
        # Native Blender Time Remapping keeps every beat aligned to exact 60.0s audio!
        scene.render.frame_map_old = FPS
        scene.render.frame_map_new = fps
    scaled_total = int(round(60 * fps))
    scene.frame_start = 1
    scene.frame_end = scaled_total
    scene.render.resolution_x = res_x
    scene.render.resolution_y = res_y
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    # Keep textures & BVH resident in GPU VRAM between frames (~2.2s/frame saved!)
    scene.render.use_persistent_data = True

    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.04
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.transmission_bounces = 2
    scene.cycles.transparent_max_bounces = 4

    if device == "GPU":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for backend in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                for d in prefs.devices:
                    d.use = (d.type == backend)
                if any(d.use for d in prefs.devices):
                    scene.cycles.device = "GPU"
                    print(f"[cycles] Enabled GPU backend: {backend}")
                    break
            except Exception as exc:
                print(f"[cycles] Backend {backend} unavailable: {exc}")
        else:
            scene.cycles.device = "CPU"
            print("[cycles] Falling back to CPU")
    else:
        scene.cycles.device = "CPU"

    # AgX photorealistic color management
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    scene.view_settings.exposure = -0.15

    # World HDRI
    world = bpy.data.worlds.new("DioramaWorld")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 1.15
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    hdri_p = assets_dir / "citrus_orchard_puresky_2k.hdr"
    if not hdri_p.exists():
        hdri_p = assets_dir / "citrus_orchard_puresky_1k.hdr"
    if hdri_p.exists():
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(str(hdri_p), check_existing=True)
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    else:
        bg.inputs["Color"].default_value = (0.58, 0.78, 0.96, 1.0)

    # Warm Golden Key Sun
    sun_data = bpy.data.lights.new("SunKey", type="SUN")
    sun_data.energy = 3.2
    sun_data.angle = 0.045
    sun_data.color = (1.0, 0.94, 0.84)
    sun_obj = bpy.data.objects.new("SunKey", sun_data)
    sun_obj.location = (-8, -7, 11)
    sun_obj.rotation_euler = (math.radians(48), math.radians(-18), math.radians(-38))
    scene.collection.objects.link(sun_obj)


# ── Sculpted Terrain, River & Tabletop Skirt ──────────────────────────────────
def build_terrain(mats, col):
    nx, ny = 110, 70
    sx, sy = 14.0, 9.0
    bm = bmesh.new()
    verts = []
    for iy in range(ny):
        row = []
        v = iy / (ny - 1)
        y = (v - 0.5) * sy
        for ix in range(nx):
            u = ix / (nx - 1)
            x = (u - 0.5) * sx
            ax = abs(x)
            # Smooth carved river channel
            if ax < 1.35:
                z = BED_Z
            elif ax < 2.25:
                t = (ax - 1.35) / 0.90
                t_sm = t * t * (3 - 2 * t)
                z = BED_Z + t_sm * (0.0 - BED_Z)
            else:
                z = 0.0
                # Gentle undulating miniature sand hills away from road
                hill = max(0.0, (abs(y) - 1.2) / 3.3)
                z += hill * 0.18 * (0.5 + 0.5 * math.sin(x * 0.85 + y * 0.6))
                # Subtle tire track ruts along road
                if abs(y - 0.42) < 0.22 or abs(y + 0.42) < 0.22:
                    z -= 0.032
            # Subtle organic noise
            z += 0.015 * math.sin(x * 3.1) * math.cos(y * 3.7)
            row.append(bm.verts.new((x, y, z)))
        verts.append(row)

    for iy in range(ny - 1):
        for ix in range(nx - 1):
            bm.faces.new((verts[iy][ix], verts[iy][ix + 1], verts[iy + 1][ix + 1], verts[iy + 1][ix]))

    mesh = bpy.data.meshes.new("SandTerrain")
    bm.to_mesh(mesh)
    bm.free()

    terrain = bpy.data.objects.new("SandTerrain", mesh)
    terrain.data.materials.append(mats["sand"])
    set_smooth(terrain)
    link_to_col(terrain, col)

    # Tabletop wooden skirt framing the miniature diorama
    skirt_h = 1.65
    add_box("SkirtFront", (sx + 0.16, 0.16, skirt_h), (0, -sy * 0.5 - 0.02, -skirt_h * 0.5 - 0.02), mats["wood"], col, bevel=0.03)
    add_box("SkirtBack", (sx + 0.16, 0.16, skirt_h), (0, sy * 0.5 + 0.02, -skirt_h * 0.5 - 0.02), mats["wood"], col, bevel=0.03)
    add_box("SkirtLeft", (0.16, sy + 0.16, skirt_h), (-sx * 0.5 - 0.02, 0, -skirt_h * 0.5 - 0.02), mats["wood"], col, bevel=0.03)
    add_box("SkirtRight", (0.16, sy + 0.16, skirt_h), (sx * 0.5 + 0.02, 0, -skirt_h * 0.5 - 0.02), mats["wood"], col, bevel=0.03)

    # River water slab
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0, 0, WATER_Z))
    water = bpy.context.active_object
    water.name = "RiverWater"
    water.scale = (4.4, sy - 0.04, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    water.data.materials.append(mats["water"])
    link_to_col(water, col)
    return terrain, water


# ── Scenery: Photoscanned Boulders, Red Barn, Cottage, Trees, Raft ────────────
def place_boulders(assets_dir: Path, mats, col):
    gltf_candidates = list((assets_dir / "boulder_01").glob("*.gltf")) if (assets_dir / "boulder_01").exists() else []
    base_boulder = None
    if gltf_candidates:
        try:
            before = set(bpy.data.objects)
            bpy.ops.import_scene.gltf(filepath=str(gltf_candidates[0]))
            imported = [o for o in set(bpy.data.objects) - before if o.type == "MESH"]
            if imported:
                base_boulder = imported[0]
                base_boulder.name = "BoulderProto"
                link_to_col(base_boulder, col)
                print(f"[assets] Loaded photoscanned boulder: {gltf_candidates[0].name}")
        except Exception as exc:
            print(f"[warn] glTF import failed, using procedural rock: {exc}")

    spots = [
        (-2.65, 2.35, -0.05, 0.34, 0.4),
        (-2.9, -2.55, -0.06, 0.28, 1.2),
        (2.75, 2.45, -0.04, 0.38, 2.1),
        (2.85, -2.35, -0.05, 0.26, 0.8),
        (-5.6, 2.9, 0.0, 0.42, 1.7),
        (5.4, 2.8, 0.0, 0.40, 2.6),
    ]
    for idx, (x, y, z, s, rotz) in enumerate(spots):
        if base_boulder is not None:
            if idx == 0:
                b = base_boulder
            else:
                b = base_boulder.copy()
                b.data = base_boulder.data.copy()
                link_to_col(b, col)
            b.location = (x, y, z)
            b.scale = (s, s, s * 0.82)
            b.rotation_euler = (0, 0, rotz)
        else:
            bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=s, location=(x, y, z + s * 0.35))
            r = bpy.context.active_object
            r.scale = (1.2, 0.9, 0.65)
            r.data.materials.append(mats["concrete"])
            set_smooth(r)
            link_to_col(r, col)


def build_barn(x, y, mats, col):
    root = make_empty("RedBarn", (x, y, 0.0), col)
    add_box("BarnWalls", (1.95, 1.38, 1.18), (0, 0, 0.59), mats["red_barn"], col, bevel=0.025, parent=root)
    # White corner trims
    for sx in (-0.96, 0.96):
        add_box(f"BarnTrim_{sx}", (0.09, 1.42, 1.18), (sx, 0, 0.59), mats["white_trim"], col, bevel=0.01, parent=root)
    # Door & frame
    add_box("BarnDoorFrame", (0.72, 0.06, 0.82), (0, -0.70, 0.41), mats["white_trim"], col, bevel=0.01, parent=root)
    add_box("BarnDoor", (0.58, 0.08, 0.72), (0, -0.71, 0.36), mats["dark_red"], col, bevel=0.01, parent=root)
    # Pitched roof (two angled slabs)
    add_box("BarnRoofL", (1.22, 1.56, 0.09), (-0.54, 0, 1.44), mats["dark_red"], col, rot=(0, -0.52, 0), bevel=0.018, parent=root)
    add_box("BarnRoofR", (1.22, 1.56, 0.09), (0.54, 0, 1.44), mats["dark_red"], col, rot=(0, 0.52, 0), bevel=0.018, parent=root)
    add_box("BarnRidge", (0.14, 1.58, 0.12), (0, 0, 1.72), mats["white_trim"], col, bevel=0.015, parent=root)
    return root


def build_cottage(x, y, mats, col):
    root = make_empty("Cottage", (x, y, 0.0), col)
    add_box("CottageWalls", (1.48, 1.12, 0.92), (0, 0, 0.46), mats["cream"], col, bevel=0.025, parent=root)
    add_box("CottageDoor", (0.36, 0.07, 0.62), (-0.30, -0.56, 0.31), mats["wood"], col, bevel=0.012, parent=root)
    add_box("CottageWin", (0.38, 0.07, 0.32), (0.32, -0.56, 0.52), mats["glass"], col, bevel=0.01, parent=root)
    add_box("CottageRoofL", (0.94, 1.28, 0.08), (-0.42, 0, 1.12), mats["roof_blue"], col, rot=(0, -0.52, 0), bevel=0.016, parent=root)
    add_box("CottageRoofR", (0.94, 1.28, 0.08), (0.42, 0, 1.12), mats["roof_blue"], col, rot=(0, 0.52, 0), bevel=0.016, parent=root)
    return root


def build_tree(name, x, y, s, mats, col, seed=1):
    rng = random.Random(seed)
    root = make_empty(name, (x, y, 0.0), col)
    add_cyl(f"{name}_Trunk", 0.085 * s, 0.85 * s, (0, 0, 0.42 * s), mats["wood"], col, verts=16, bevel=0.01, parent=root)
    for i, (ox, oy, oz, r) in enumerate([
        (0, 0, 1.05, 0.46),
        (-0.26, 0.14, 0.92, 0.34),
        (0.28, -0.10, 0.94, 0.36),
        (0.05, 0.12, 1.32, 0.31),
    ]):
        add_sphere(
            f"{name}_Leaf_{i}",
            r * s * rng.uniform(0.92, 1.08),
            (ox * s, oy * s, oz * s),
            mats["leaf_light" if i % 2 == 0 else "leaf_dark"],
            col,
            segs=18,
            rings=12,
            parent=root,
        )
    return root


def build_stick_raft(mats, col):
    root = make_empty("StickRaft", (-0.55, 0.25, WATER_Z + 0.04), col)
    for i in range(-2, 3):
        add_cyl(f"RaftLog_{i}", 0.065, 1.15, (0, i * 0.14, 0), mats["wood"], col, rot=(0, math.pi / 2, 0), verts=14, bevel=0.01, parent=root)
    add_box("RaftCrossA", (0.10, 0.72, 0.05), (-0.32, 0, 0.07), mats["peanut"], col, bevel=0.01, parent=root)
    add_box("RaftCrossB", (0.10, 0.72, 0.05), (0.32, 0, 0.07), mats["peanut"], col, bevel=0.01, parent=root)
    return root


# ── Hero Vehicles & Characters ────────────────────────────────────────────────
def make_wheel(name, radius, width, loc, mats, col, parent):
    w_root = make_empty(name, loc, col, parent=parent)
    add_cyl(f"{name}_Tire", radius, width, (0, 0, 0), mats["rubber"], col, rot=(math.pi / 2, 0, 0), verts=28, bevel=0.018, parent=w_root)
    add_cyl(f"{name}_Rim", radius * 0.54, width + 0.015, (0, 0, 0), mats["yellow"], col, rot=(math.pi / 2, 0, 0), verts=20, bevel=0.012, parent=w_root)
    # Tread lugs for unmistakable rotating motion
    for k in range(10):
        a = k * (2 * math.pi / 10)
        add_box(
            f"{name}_Lug_{k}",
            (radius * 0.16, width * 0.94, radius * 0.10),
            (math.cos(a) * radius * 0.96, 0, math.sin(a) * radius * 0.96),
            mats["rubber"],
            col,
            rot=(0, -a, 0),
            bevel=0.008,
            parent=w_root,
        )
    return w_root


def build_tractor_and_trailer(mats, col):
    root = make_empty("TractorRig", (-5.2, 0.0, 0.0), col)
    # Tractor body
    add_box("TrChassis", (1.28, 0.66, 0.30), (0.05, 0, 0.38), mats["blue_toy"], col, bevel=0.035, parent=root)
    add_box("TrHood", (0.76, 0.56, 0.42), (0.35, 0, 0.66), mats["red_toy"], col, bevel=0.045, parent=root)
    add_box("TrGrille", (0.06, 0.40, 0.30), (0.74, 0, 0.64), mats["dark_metal"], col, bevel=0.01, parent=root)
    for sy in (-0.17, 0.17):
        add_sphere(f"TrHeadlight_{sy}", 0.075, (0.76, sy, 0.72), mats["headlight"], col, parent=root)
    add_cyl("TrExhaust", 0.048, 0.42, (0.48, -0.22, 1.02), mats["chrome"], col, verts=16, bevel=0.008, parent=root)
    # Fenders & open cab canopy
    for sy in (-0.36, 0.36):
        add_box(f"TrFender_{sy}", (0.56, 0.18, 0.10), (-0.34, sy, 0.76), mats["blue_toy"], col, bevel=0.02, parent=root)
    for sx, sy in [(-0.52, -0.28), (-0.52, 0.28), (-0.06, -0.28), (-0.06, 0.28)]:
        add_cyl(f"TrPost_{sx}_{sy}", 0.032, 0.58, (sx, sy, 1.02), mats["dark_metal"], col, verts=12, bevel=0.005, parent=root)
    add_box("TrRoof", (0.76, 0.74, 0.09), (-0.28, 0, 1.32), mats["red_toy"], col, bevel=0.025, parent=root)

    wheels = [
        make_wheel("TrWheelRL", 0.40, 0.22, (-0.34, 0.43, 0.40), mats, col, root),
        make_wheel("TrWheelRR", 0.40, 0.22, (-0.34, -0.43, 0.40), mats, col, root),
        make_wheel("TrWheelFL", 0.24, 0.16, (0.48, 0.37, 0.24), mats, col, root),
        make_wheel("TrWheelFR", 0.24, 0.16, (0.48, -0.37, 0.24), mats, col, root),
    ]

    # Hitch & Orange Dump Trailer
    add_box("TrHitch", (0.72, 0.10, 0.08), (-0.88, 0, 0.30), mats["dark_metal"], col, bevel=0.01, parent=root)
    tr_frame = make_empty("Trailer", (-1.85, 0, 0), col, parent=root)
    add_box("TrailerFrame", (1.42, 0.80, 0.12), (0, 0, 0.32), mats["dark_metal"], col, bevel=0.02, parent=tr_frame)
    for sx in (-0.38, 0.38):
        for sy in (-0.45, 0.45):
            wheels.append(make_wheel(f"TrailerWh_{sx}_{sy}", 0.24, 0.15, (sx, sy, 0.24), mats, col, tr_frame))

    # Pivoting orange dump bed
    bed = make_empty("TrailerBed", (-0.65, 0, 0.40), col, parent=tr_frame)
    add_box("BedFloor", (1.48, 0.90, 0.08), (0.65, 0, 0.02), mats["orange_toy"], col, bevel=0.018, parent=bed)
    add_box("BedSideF", (1.48, 0.08, 0.44), (0.65, -0.43, 0.24), mats["orange_toy"], col, bevel=0.018, parent=bed)
    add_box("BedSideB", (1.48, 0.08, 0.44), (0.65, 0.43, 0.24), mats["orange_toy"], col, bevel=0.018, parent=bed)
    add_box("BedFront", (0.08, 0.90, 0.44), (1.36, 0, 0.24), mats["orange_toy"], col, bevel=0.018, parent=bed)
    add_box("BedBack", (0.08, 0.90, 0.36), (-0.06, 0, 0.20), mats["orange_toy"], col, bevel=0.018, parent=bed)

    # Cargo variations inside bed
    cargo_dirt = add_sphere("CargoDirt", 0.56, (0.65, 0, 0.28), mats["sand"], col, scale=(1.15, 0.72, 0.52), parent=bed)
    cargo_pipes = make_empty("CargoPipes", (0.65, 0, 0.30), col, parent=bed)
    for py, pz in [(-0.22, 0.0), (0.22, 0.0), (0.0, 0.24)]:
        add_cyl(f"CargoPipe_{py}_{pz}", 0.145, 1.38, (0, py, pz), mats["blue_pipe"], col, rot=(0, math.pi / 2, 0), verts=24, bevel=0.012, parent=cargo_pipes)
    cargo_bricks = make_empty("CargoBricks", (0.65, 0, 0.20), col, parent=bed)
    for r in range(2):
        for bx in (-0.36, 0.0, 0.36):
            for by in (-0.18, 0.18):
                add_box(f"CargoBr_{r}_{bx}_{by}", (0.31, 0.26, 0.14), (bx, by, r * 0.155), mats["brick"], col, bevel=0.015, parent=cargo_bricks)

    return root, bed, wheels, cargo_dirt, cargo_pipes, cargo_bricks


def build_excavator(mats, col):
    root = make_empty("Excavator", (-3.8, 1.35, 0.0), col)
    # Caterpillar tracks
    for sy in (-0.42, 0.42):
        add_box(f"ExTrack_{sy}", (1.56, 0.28, 0.36), (0, sy, 0.22), mats["rubber"], col, bevel=0.06, parent=root)
        for kx in (-0.58, 0.0, 0.58):
            add_cyl(f"ExRoller_{sy}_{kx}", 0.14, 0.30, (kx, sy, 0.20), mats["dark_metal"], col, rot=(math.pi / 2, 0, 0), verts=16, bevel=0.01, parent=root)

    cab_pivot = make_empty("ExCabPivot", (0, 0, 0.44), col, parent=root)
    add_box("ExBody", (1.16, 0.88, 0.44), (-0.06, 0, 0.22), mats["yellow"], col, bevel=0.04, parent=cab_pivot)
    add_box("ExCounter", (0.24, 0.90, 0.28), (-0.58, 0, 0.22), mats["red_toy"], col, bevel=0.03, parent=cab_pivot)
    add_box("ExCab", (0.68, 0.58, 0.58), (0.08, -0.06, 0.68), mats["yellow"], col, bevel=0.035, parent=cab_pivot)
    add_box("ExWinF", (0.06, 0.44, 0.36), (0.42, -0.06, 0.72), mats["glass"], col, bevel=0.008, parent=cab_pivot)
    add_box("ExWinS", (0.42, 0.06, 0.34), (0.10, -0.35, 0.72), mats["glass"], col, bevel=0.008, parent=cab_pivot)

    # 3-joint articulated boom -> stick -> bucket
    boom_pivot = make_empty("ExBoomPivot", (0.42, 0.0, 0.34), col, parent=cab_pivot)
    add_box("ExBoom", (1.28, 0.18, 0.22), (0.58, 0, 0.06), mats["yellow"], col, bevel=0.025, parent=boom_pivot)
    add_cyl("ExPiston1", 0.045, 0.85, (0.42, 0, -0.14), mats["chrome"], col, rot=(0, 1.15, 0), verts=14, bevel=0.006, parent=boom_pivot)

    stick_pivot = make_empty("ExStickPivot", (1.16, 0, 0.06), col, parent=boom_pivot)
    add_box("ExStick", (1.02, 0.15, 0.17), (0.46, 0, 0.0), mats["yellow"], col, bevel=0.02, parent=stick_pivot)

    bucket_pivot = make_empty("ExBucketPivot", (0.94, 0, 0.0), col, parent=stick_pivot)
    add_box("ExBucketBack", (0.42, 0.46, 0.30), (0.18, 0, -0.12), mats["dark_metal"], col, bevel=0.025, parent=bucket_pivot)
    for ty in (-0.17, 0.0, 0.17):
        add_box(f"ExTooth_{ty}", (0.16, 0.045, 0.045), (0.42, ty, -0.22), mats["chrome"], col, bevel=0.006, parent=bucket_pivot)

    carried_pipe = add_cyl("ExCarryPipe", 0.24, 3.85, (0.20, 0, -0.52), mats["blue_pipe"], col, rot=(0, math.pi / 2, 0), verts=28, bevel=0.016, parent=bucket_pivot)
    return root, cab_pivot, boom_pivot, stick_pivot, bucket_pivot, carried_pipe


def build_cement_mixer(mats, col):
    root = make_empty("CementMixer", (3.65, -0.25, 0.0), col)
    # Stand & tiny wheels
    add_box("MxBase", (0.98, 0.72, 0.10), (0, 0, 0.18), mats["dark_metal"], col, bevel=0.015, parent=root)
    for sx in (-0.38, 0.38):
        add_box(f"MxLeg_{sx}", (0.14, 0.14, 0.88), (sx, 0, 0.62), mats["dark_metal"], col, bevel=0.018, parent=root)
        make_wheel(f"MxWh_{sx}", 0.18, 0.09, (sx, -0.40, 0.18), mats, col, root)

    drum_tilt = make_empty("MxDrumTilt", (0, 0, 0.92), col, parent=root)
    drum_spin = make_empty("MxDrumSpin", (0, 0, 0), col, parent=drum_tilt)
    add_cyl("MxDrumBody", 0.44, 0.86, (0, 0, 0.16), mats["green_toy"], col, verts=32, bevel=0.06, parent=drum_spin)
    add_cyl("MxDrumBand", 0.46, 0.12, (0, 0, 0.14), mats["orange_toy"], col, verts=32, bevel=0.015, parent=drum_spin)
    add_cyl("MxSlurry", 0.34, 0.12, (0, 0, 0.56), mats["concrete_wet"], col, verts=24, bevel=0.01, parent=drum_spin)

    # Signature grey DIY rocker-switch box + red switch + glowing green LED
    sw_box = make_empty("SwitchBox", (-1.18, -0.58, 0.0), col, parent=root)
    add_box("SwCase", (0.52, 0.38, 0.36), (0, 0, 0.18), mats["grey_box"], col, bevel=0.025, parent=sw_box)
    red_sw = add_box("RedRockerSwitch", (0.20, 0.14, 0.12), (0, 0, 0.40), mats["red_toy"], col, bevel=0.015, parent=sw_box)
    led_off = add_sphere("SwLedOff", 0.045, (0.17, -0.19, 0.24), mats["dark_metal"], col, parent=sw_box)
    led_on = add_sphere("SwLedOn", 0.05, (0.17, -0.19, 0.24), mats["led_green"], col, parent=sw_box)
    # Power cable
    add_cyl("SwWire", 0.025, 1.05, (-0.58, -0.32, 0.05), mats["rubber"], col, rot=(0, math.pi / 2, 0.44), verts=10, bevel=0.0, parent=root)

    # Wet pour stream ribbon connecting mixer mouth cleanly onto right edge of concrete bed
    pour_stream = add_cyl("PourStream", 0.15, 1.45, (-0.92, 0.10, 0.46), mats["concrete_wet"], col, rot=(0, -0.82, 0), verts=18, bevel=0.03, parent=root)
    return root, drum_tilt, drum_spin, red_sw, led_off, led_on, pour_stream


def build_peanut_worker(name, x, y, hat_mat, boot_mat, mats, col):
    root = make_empty(name, (x, y, 0.0), col)
    # Wire legs & boots along ±X (facing camera on -Y!)
    for sx in (-0.11, 0.11):
        add_cyl(f"{name}_Leg_{sx}", 0.026, 0.34, (sx, 0, 0.18), mats["rubber"], col, verts=10, bevel=0.0, parent=root)
        add_sphere(f"{name}_Boot_{sx}", 0.075, (sx, -0.04, 0.05), boot_mat, col, scale=(0.8, 1.4, 0.65), parent=root)
    # Two-lobed sculpted peanut shell
    add_sphere(f"{name}_Belly", 0.23, (0, 0, 0.48), mats["peanut"], col, scale=(0.95, 0.95, 1.15), segs=24, rings=16, parent=root)
    add_sphere(f"{name}_Head", 0.25, (0, 0, 0.86), mats["peanut"], col, scale=(0.95, 0.95, 1.06), segs=24, rings=16, parent=root)
    # Wire arms angled cleanly outward along ±X
    for sx in (-0.28, 0.28):
        add_cyl(f"{name}_Arm_{sx}", 0.024, 0.36, (sx, 0, 0.58), mats["rubber"], col, rot=(0, 0.55 if sx < 0 else -0.55, 0), verts=10, bevel=0.0, parent=root)
    # Construction hard hat / cap
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=0.265, location=(0, 0, 0.98))
    hat = bpy.context.active_object
    hat.name = f"{name}_Hat"
    hat.scale = (1.02, 1.02, 0.72)
    hat.data.materials.append(hat_mat)
    set_smooth(hat)
    link_to_col(hat, col)
    hat.parent = root
    add_cyl(f"{name}_HatBrim", 0.31, 0.04, (0, -0.04, 0.96), hat_mat, col, verts=24, bevel=0.01, parent=root)

    # Glossy 3D cartoon eyes facing camera (-Y side)
    for sx in (-0.09, 0.09):
        add_sphere(f"{name}_EyeW_{sx}", 0.072, (sx, -0.22, 0.88), mats["white_trim"], col, scale=(0.9, 0.5, 1.15), parent=root)
        add_sphere(f"{name}_EyeP_{sx}", 0.036, (sx, -0.255, 0.88), mats["rubber"], col, scale=(1.0, 0.5, 1.0), parent=root)
    add_box(f"{name}_Mouth", (0.14, 0.04, 0.06), (0, -0.23, 0.74), mats["red_toy"], col, bevel=0.015, parent=root)
    return root


def build_crocodile(mats, col):
    root = make_empty("Crocodile", (0.65, 1.15, WATER_Z - 0.04), col)
    # Body + dorsal ridge spikes
    add_sphere("CrocBody", 0.42, (0.0, 0, 0.08), mats["croc"], col, scale=(1.65, 0.68, 0.46), segs=26, rings=16, parent=root)
    add_sphere("CrocTail1", 0.24, (0.85, 0, 0.04), mats["croc"], col, scale=(1.75, 0.52, 0.36), parent=root)
    add_sphere("CrocTail2", 0.14, (1.42, 0, 0.03), mats["croc"], col, scale=(1.75, 0.40, 0.26), parent=root)
    for rx in (-0.32, 0.0, 0.32, 0.66):
        add_box(f"CrocSpike_{rx}", (0.12, 0.09, 0.14), (rx, 0, 0.28), mats["leaf_dark"], col, bevel=0.02, parent=root)

    # Hinged jaws facing -X
    lower_jaw = make_empty("CrocLowerJaw", (-0.52, 0, 0.02), col, parent=root)
    add_box("CrocJawL", (0.78, 0.42, 0.12), (-0.38, 0, 0.0), mats["croc"], col, bevel=0.035, parent=lower_jaw)

    upper_jaw = make_empty("CrocUpperJaw", (-0.52, 0, 0.12), col, parent=root)
    add_box("CrocJawU", (0.84, 0.44, 0.15), (-0.42, 0, 0.04), mats["croc"], col, bevel=0.04, parent=upper_jaw)
    for tx in (-0.28, -0.46, -0.64):
        for ty in (-0.17, 0.17):
            bpy.ops.mesh.primitive_cone_add(vertices=10, radius1=0.035, depth=0.11, location=(tx, ty, -0.06), rotation=(math.pi, 0, 0))
            t_obj = bpy.context.active_object
            t_obj.data.materials.append(mats["white_trim"])
            link_to_col(t_obj, col)
            t_obj.parent = upper_jaw

    for sy in (-0.15, 0.15):
        add_sphere(f"CrocEye_{sy}", 0.085, (-0.58, sy, 0.24), mats["yellow"], col, parent=root)
        add_sphere(f"CrocPupil_{sy}", 0.035, (-0.64, sy, 0.25), mats["rubber"], col, scale=(0.6, 0.5, 1.3), parent=root)
    return root, upper_jaw, lower_jaw


# ── Bridge: 3 Blue Pipes, Wet Concrete Bed, 42 Bricks, Wooden Guardrails ──────
def build_bridge(mats, col):
    pipes = []
    for i, py in enumerate([-0.68, 0.0, 0.68]):
        p = add_cyl(f"BridgePipe_{i}", 0.27, 4.15, (0, py, -0.40), mats["blue_pipe"], col, rot=(0, math.pi / 2, 0), verts=32, bevel=0.02)
        pipes.append(p)

    concrete = add_box("ConcreteSlab", (4.35, 2.08, 0.36), (0, 0, -0.04), mats["concrete_wet"], col, bevel=0.04)
    mortar_bed = add_box("MortarBed", (4.25, 1.98, 0.12), (0, 0, 0.14), mats["concrete"], col, bevel=0.02)

    bricks = []
    # 12 pier foundation bricks (6 left, 6 right)
    for side in (-1, 1):
        for row in range(2):
            for k in range(3):
                bx = side * (2.06 - row * 0.06)
                bz = -0.18 + row * 0.19
                by = -0.66 + k * 0.66
                bricks.append(add_box(f"Brick_Pier_{len(bricks)}", (0.48, 0.60, 0.17), (bx, by, bz), mats["brick"], col, bevel=0.018))
    # 18 arched roadway deck bricks (widened for solid gapless roadway!)
    for ix in range(6):
        for iy in range(3):
            bx = -1.78 + ix * 0.71
            arch = math.cos((bx / 2.25) * (math.pi / 2)) * 0.14
            bricks.append(add_box(f"Brick_Deck_{len(bricks)}", (0.73, 0.66, 0.16), (bx, -0.60 + iy * 0.60, 0.18 + arch), mats["brick"], col, bevel=0.018))
    # 12 arched parapet side bricks (6 front, 6 back)
    for sy in (-0.98, 0.98):
        for ix in range(6):
            bx = -1.78 + ix * 0.71
            arch = math.cos((bx / 2.25) * (math.pi / 2)) * 0.16
            bricks.append(add_box(f"Brick_Wall_{len(bricks)}", (0.66, 0.24, 0.22), (bx, sy, 0.38 + arch), mats["brick"], col, bevel=0.02))

    # Red posts & oak wood guardrails
    rails = []
    for sy in (-0.98, 0.98):
        for px in (-1.85, -0.92, 0.0, 0.92, 1.85):
            rails.append(add_box(f"RailPost_{sy}_{px}", (0.11, 0.11, 0.58), (px, sy, 0.72), mats["red_toy"], col, bevel=0.012))
        rails.append(add_box(f"RailTop_{sy}", (3.92, 0.09, 0.09), (0, sy, 0.94), mats["wood"], col, bevel=0.012))
        rails.append(add_box(f"RailMid_{sy}", (3.92, 0.08, 0.08), (0, sy, 0.72), mats["wood"], col, bevel=0.012))

    return pipes, concrete, mortar_bed, bricks, rails


# ── Complete 60s Animation Keyframes (Frames 1–1800) ──────────────────────────
def animate_all(actors):
    tr, bed, wheels, c_dirt, c_pipes, c_bricks = actors["tractor"]
    ex, ex_cab, ex_boom, ex_stick, ex_bkt, ex_pipe = actors["excavator"]
    mx, mx_tilt, mx_spin, red_sw, led_off, led_on, pour = actors["mixer"]
    chief, helper = actors["workers"]
    croc, jaw_u, jaw_l = actors["croc"]
    raft = actors["raft"]
    pipes, concrete, mortar_bed, bricks, rails = actors["bridge"]
    cam, focus = actors["camera"]

    # Default visibility for clean scene isolation
    key_vis(c_dirt, 1, False)
    key_vis_tree(c_pipes, 1, False)
    key_vis_tree(c_bricks, 1, False)
    key_vis_tree(ex, 1, False)
    key_vis_tree(mx, 1, False)
    key_vis(ex_pipe, 1, False)
    key_vis(pour, 1, False)
    key_vis(led_on, 1, False)
    key_vis(led_off, 1, False)
    for p in pipes:
        key_vis(p, 1, False)
    key_vis(concrete, 1, False)
    key_vis(mortar_bed, 1, False)
    for b in bricks:
        key_vis(b, 1, False)
    for r in rails:
        key_vis(r, 1, False)

    # ── SCENE 1 (1–300): Crocodile River Danger ──
    key_loc(cam, 1, (-2.5, -12.6, 6.1))
    key_loc(focus, 1, (-1.5, 0.0, 0.35))
    key_loc(cam, 140, (-2.0, -10.8, 5.0))
    key_loc(focus, 140, (-1.2, 0.1, 0.25))
    key_loc(cam, 300, (-2.0, -10.8, 5.0))
    key_loc(focus, 300, (-1.2, 0.1, 0.25))

    key_loc(tr, 1, (-4.9, 0.0, 0.0))
    key_loc(tr, 130, (-2.85, 0.0, 0.0))
    key_loc(tr, 155, (-2.85, 0.0, 0.0))
    key_loc(tr, 200, (-3.65, 0.0, 0.0))
    key_loc(tr, 300, (-3.65, 0.0, 0.0))
    for w in wheels:
        key_rot(w, 1, (0, 0, 0))
        key_rot(w, 130, (0, 5.5, 0))
        key_rot(w, 200, (0, 3.2, 0))

    # Raft bob (visible only in Scene 1)
    key_vis_tree(raft, 1, True)
    key_loc(raft, 1, (-0.55, 0.25, WATER_Z + 0.04))
    key_loc(raft, 150, (-0.55, 0.25, WATER_Z + 0.09))
    key_loc(raft, 300, (-0.55, 0.25, WATER_Z + 0.04))
    key_vis_tree(raft, 301, False)

    # Crocodile lurks & snaps at frame 144
    key_loc(croc, 1, (0.65, 1.35, WATER_Z - 0.04))
    key_loc(croc, 128, (0.65, 1.35, WATER_Z - 0.04))
    key_loc(croc, 144, (0.15, 0.20, WATER_Z + 0.04))
    key_loc(croc, 175, (0.55, 1.15, WATER_Z - 0.04))
    key_loc(croc, 300, (0.55, 1.15, WATER_Z - 0.04))
    key_rot(jaw_u, 130, (0, 0, 0))
    key_rot(jaw_u, 144, (0, -0.58, 0))
    key_rot(jaw_u, 162, (0, 0.0, 0))
    key_rot(jaw_l, 130, (0, 0, 0))
    key_rot(jaw_l, 144, (0, 0.34, 0))
    key_rot(jaw_l, 162, (0, 0.0, 0))

    # Peanut workers jump in shock (held cleanly at 300)
    key_loc(chief, 1, (-2.45, -1.05, 0.0))
    key_loc(helper, 1, (-3.25, -1.35, 0.0))
    key_loc(chief, 142, (-2.45, -1.05, 0.0))
    key_loc(chief, 154, (-2.45, -1.05, 0.58))
    key_loc(chief, 172, (-2.45, -1.05, 0.0))
    key_loc(chief, 300, (-2.45, -1.05, 0.0))
    key_loc(helper, 145, (-3.25, -1.35, 0.0))
    key_loc(helper, 158, (-3.25, -1.35, 0.48))
    key_loc(helper, 176, (-3.25, -1.35, 0.0))
    key_loc(helper, 300, (-3.25, -1.35, 0.0))

    # ── SCENE 2 (301–600): Excavator Digs & Fills Trailer ──
    key_loc(cam, 301, (-3.6, -9.0, 4.4))
    key_loc(focus, 301, (-2.8, 0.2, 0.35))
    key_loc(cam, 600, (-2.8, -8.8, 4.5))
    key_loc(focus, 600, (-2.6, 0.2, 0.35))

    key_vis_tree(ex, 301, True)
    key_vis(ex_pipe, 301, False)
    key_loc(tr, 301, (-4.9, -1.15, 0.0))
    key_loc(tr, 540, (-4.9, -1.15, 0.0))
    key_loc(tr, 600, (-6.2, -1.15, 0.0))
    key_loc(ex, 301, (-4.1, 0.95, 0.0))
    key_loc(ex, 360, (-2.85, 0.85, 0.0))
    key_loc(ex, 600, (-2.85, 0.85, 0.0))
    # Hold crocodile cleanly upstream through S02-S05 (frames 301..1500)
    key_loc(croc, 301, (0.45, 2.85, WATER_Z - 0.04))
    key_loc(croc, 1500, (0.45, 2.85, WATER_Z - 0.04))
    # Hold peanut workers firmly on left riverbank during S02
    key_loc(chief, 301, (-2.45, -1.55, 0.0))
    key_loc(chief, 600, (-2.45, -1.55, 0.0))
    key_loc(helper, 301, (-3.55, -1.85, 0.0))
    key_loc(helper, 600, (-3.55, -1.85, 0.0))

    # Articulated scoop-swing-dump cycle #1 (360..465) & #2 (465..555)
    for base_f in (360, 465):
        key_rot(ex_boom, base_f, (0, -0.58, 0))
        key_rot(ex_stick, base_f, (0, 1.05, 0))
        key_rot(ex_boom, base_f + 35, (0, 0.12, 0))
        key_rot(ex_stick, base_f + 35, (0, 0.72, 0))
        key_rot(ex_boom, base_f + 72, (0, -0.82, 0))
        key_rot(ex_bkt, base_f + 72, (0, -0.45, 0))
        key_rot(ex_bkt, base_f + 92, (0, 0.65, 0))
    key_vis(c_dirt, 435, True)
    key_vis(c_dirt, 600, False)

    # ── SCENE 3 (601–900): 3 Blue Drainage Pipes Placed ──
    key_loc(cam, 601, (-1.8, -8.9, 4.3))
    key_loc(focus, 601, (-0.5, 0.0, 0.1))
    key_loc(cam, 900, (-0.6, -8.6, 4.2))
    key_loc(focus, 900, (0.0, 0.0, 0.0))

    key_loc(tr, 601, (-5.4, 0.0, 0.0))
    key_loc(tr, 660, (-3.6, 0.0, 0.0))
    key_loc(tr, 900, (-3.6, 0.0, 0.0))
    key_loc(chief, 601, (-2.45, -1.35, 0.0))
    key_loc(chief, 900, (-2.45, -1.35, 0.0))
    key_loc(helper, 601, (-3.45, -1.55, 0.0))
    key_loc(helper, 900, (-3.45, -1.55, 0.0))
    key_vis_tree(c_pipes, 601, True)
    key_vis_tree(c_pipes, 705, False)
    key_rot(bed, 665, (0, 0, 0))
    key_rot(bed, 690, (0, -0.42, 0))
    key_rot(bed, 712, (0, 0, 0))

    for idx, drop_f in enumerate([720, 774, 828]):
        key_vis(ex_pipe, drop_f - 24, True)
        key_vis(ex_pipe, drop_f, False)
        key_vis(pipes[idx], drop_f, True)
        key_loc(pipes[idx], drop_f, (0, [-0.68, 0.0, 0.68][idx], 0.55))
        key_loc(pipes[idx], drop_f + 12, (0, [-0.68, 0.0, 0.68][idx], -0.40))

    # ── SCENE 4 (901–1200): Green Cement Mixer & Wet Pour ──
    key_loc(cam, 901, (1.8, -8.2, 3.8))
    key_loc(focus, 901, (2.2, 0.0, 0.35))
    key_loc(cam, 1080, (1.4, -7.8, 3.6))
    key_loc(focus, 1080, (1.8, -0.1, 0.30))
    key_loc(cam, 1200, (1.2, -8.0, 3.8))
    key_loc(focus, 1200, (1.8, -0.1, 0.30))

    # Show entire cement mixer tree for Scene 4 only, keeping led_on & pour hidden initially
    key_vis_tree(mx, 901, True)
    key_vis(led_on, 901, False)
    key_vis(led_off, 901, True)
    key_vis(pour, 901, False)

    # Park excavator neatly out of the way on left bank during S04-S05
    key_loc(ex, 901, (-5.2, 1.75, 0.0))
    key_loc(ex, 1500, (-5.2, 1.75, 0.0))
    key_rot(ex_boom, 901, (0, -0.85, 0))
    key_rot(ex_stick, 901, (0, 1.25, 0))
    key_rot(ex_bkt, 901, (0, -0.35, 0))

    # Helper stands clearly beside DIY switch box, Chief separated behind-right
    key_loc(helper, 901, (2.40, -1.45, 0.0))
    key_loc(helper, 1200, (2.40, -1.45, 0.0))
    key_loc(chief, 901, (4.45, 0.85, 0.0))
    key_loc(chief, 1200, (4.45, 0.85, 0.0))

    # Red DIY rocker switch flips ON at frame 938
    key_rot(red_sw, 934, (0, -0.35, 0))
    key_rot(red_sw, 940, (0, 0.35, 0))
    key_vis(led_off, 938, False)
    key_vis(led_on, 938, True)

    # Drum spins & tilts to pour wet concrete growing from RIGHT bank leftward
    key_rot(mx_spin, 938, (0, 0, 0))
    key_rot(mx_spin, 1180, (0, 0, math.pi * 16))
    key_rot(mx_tilt, 1030, (0, 0, 0))
    key_rot(mx_tilt, 1056, (0, -0.78, 0))
    key_rot(mx_tilt, 1140, (0, -0.78, 0))
    key_rot(mx_tilt, 1170, (0, 0, 0))
    key_vis(pour, 1038, True)
    key_vis(pour, 1142, False)
    key_vis(concrete, 1042, True)
    concrete.scale = (0.04, 1, 1)
    concrete.location = (2.06, 0.0, -0.04)
    concrete.keyframe_insert(data_path="scale", frame=1042)
    concrete.keyframe_insert(data_path="location", frame=1042)
    concrete.scale = (1.0, 1, 1)
    concrete.location = (0.0, 0.0, -0.04)
    concrete.keyframe_insert(data_path="scale", frame=1160)
    concrete.keyframe_insert(data_path="location", frame=1160)

    # ── SCENE 5 (1201–1500): 42 Bricks + Guardrails Montage ──
    key_loc(cam, 1201, (-0.8, -8.5, 4.3))
    key_loc(focus, 1201, (0.0, 0.0, 0.25))
    key_loc(cam, 1500, (0.8, -8.2, 4.0))
    key_loc(focus, 1500, (0.0, 0.0, 0.35))

    key_loc(tr, 1201, (-3.9, 0.0, 0.0))
    key_vis_tree(c_bricks, 1201, True)
    key_vis_tree(c_bricks, 1360, False)
    key_vis_tree(mx, 1201, False)
    key_vis(mortar_bed, 1226, True)
    key_loc(chief, 1201, (-2.55, -1.45, 0.0))
    key_loc(chief, 1500, (-2.55, -1.45, 0.0))
    key_loc(helper, 1201, (2.55, -1.45, 0.0))
    key_loc(helper, 1500, (2.55, -1.45, 0.0))

    for i, b in enumerate(bricks):
        bf = 1226 + int(i * 4.2)
        target_z = b.location.z
        key_vis(b, bf, True)
        key_loc(b, bf, (b.location.x, b.location.y, target_z + 0.85))
        key_loc(b, bf + 6, (b.location.x, b.location.y, target_z))

    for i, r in enumerate(rails):
        rf = 1412 + int(i * 3.5)
        tz = r.location.z
        key_vis(r, rf, True)
        key_loc(r, rf, (r.location.x, r.location.y, tz + 0.75))
        key_loc(r, rf + 7, (r.location.x, r.location.y, tz))

    # ── SCENE 6 (1501–1800): Victory Crossing & Grand Pull-Back ──
    key_loc(cam, 1501, (-0.8, -9.2, 4.3))
    key_loc(focus, 1501, (-0.2, 0.0, 0.35))
    key_loc(cam, 1660, (1.4, -9.6, 4.5))
    key_loc(focus, 1660, (1.0, 0.0, 0.35))
    key_loc(cam, 1800, (0.0, -13.2, 7.2))
    key_loc(focus, 1800, (0.0, 0.0, 0.1))

    # Crocodile snaps helplessly right in front of the finished bridge!
    key_loc(croc, 1501, (0.35, -1.95, WATER_Z - 0.03))
    key_rot(jaw_u, 1565, (0, 0, 0))
    key_rot(jaw_u, 1584, (0, -0.58, 0))
    key_rot(jaw_u, 1605, (0, 0, 0))
    key_rot(jaw_l, 1565, (0, 0, 0))
    key_rot(jaw_l, 1584, (0, 0.34, 0))
    key_rot(jaw_l, 1605, (0, 0, 0))

    # Tractor drives proudly over the arched bridge!
    key_vis_tree(c_bricks, 1501, True)
    for f, tx in [(1501, -4.6), (1545, -2.4), (1590, 0.0), (1635, 2.4), (1695, 4.8)]:
        arch = math.cos((tx / 2.25) * (math.pi / 2)) * 0.14 + 0.28 if abs(tx) < 2.15 else 0.0
        key_loc(tr, f, (tx, 0.0, arch))
    for w in wheels:
        key_rot(w, 1501, (0, 0, 0))
        key_rot(w, 1695, (0, 22.0, 0))

    # Excavator follows cleanly behind with raised boom (never touches trailer!)
    key_rot(ex_boom, 1501, (0, -1.0, 0))
    key_rot(ex_stick, 1501, (0, 1.25, 0))
    key_rot(ex_bkt, 1501, (0, -0.35, 0))
    for f, ex_x in [(1501, -6.8), (1590, -4.4), (1670, -1.6), (1740, 0.6), (1800, 2.2)]:
        arch = math.cos((ex_x / 2.25) * (math.pi / 2)) * 0.14 + 0.28 if abs(ex_x) < 2.15 else 0.0
        key_loc(ex, f, (ex_x, 0.0, arch))

    # Peanut workers dance & jump in celebration!
    key_loc(chief, 1501, (-2.65, -1.50, 0.0))
    key_loc(helper, 1501, (2.65, -1.50, 0.0))
    for f in range(1520, 1790, 22):
        key_loc(chief, f, (-2.65, -1.50, 0.0))
        key_loc(chief, f + 10, (-2.65, -1.50, 0.42))
        key_loc(helper, f, (2.65, -1.50, 0.0))
        key_loc(helper, f + 10, (2.65, -1.50, 0.42))


def main():
    args = parse_args()
    assets_dir = Path(args.assets_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    clear_scene()
    setup_world_and_render(assets_dir, args.samples, args.device, args.res_x, args.res_y, args.fps)

    col_env = get_or_create_collection("Environment")
    col_hero = get_or_create_collection("Heroes")
    col_bridge = get_or_create_collection("Bridge")

    mats = {
        "sand": make_pbr_mat("SandPBR", assets_dir / "coast_sand_01", uv_scale=(4.0, 3.0), fallback_color=(0.76, 0.59, 0.36, 1.0), normal_strength=0.9),
        "brick": make_pbr_mat("BrickPBR", assets_dir / "red_brick", uv_scale=(1.2, 1.2), fallback_color=(0.62, 0.21, 0.14, 1.0), normal_strength=1.1, box_proj=True),
        "concrete": make_pbr_mat("ConcretePBR", assets_dir / "brushed_concrete", uv_scale=(2.0, 2.0), fallback_color=(0.56, 0.58, 0.60, 1.0)),
        "concrete_wet": make_pbr_mat("WetConcrete", assets_dir / "brushed_concrete", uv_scale=(2.0, 1.2), fallback_color=(0.45, 0.48, 0.50, 1.0), roughness_override=0.16),
        "wood": make_pbr_mat("WoodPBR", assets_dir / "oak_wood_planks", uv_scale=(2.5, 1.2), fallback_color=(0.40, 0.26, 0.14, 1.0), box_proj=True),
        "water": make_water_mat(),
        "red_toy": make_plastic_mat("RedToy", (0.82, 0.10, 0.08, 1.0), roughness=0.22, coat=0.72),
        "red_barn": make_plastic_mat("RedBarn", (0.62, 0.11, 0.09, 1.0), roughness=0.58, coat=0.08, bump_str=0.12),
        "dark_red": make_plastic_mat("DarkRed", (0.34, 0.06, 0.05, 1.0), roughness=0.55, coat=0.1),
        "blue_toy": make_plastic_mat("BlueToy", (0.09, 0.34, 0.72, 1.0), roughness=0.24, coat=0.7),
        "blue_pipe": make_plastic_mat("BluePipe", (0.06, 0.48, 0.86, 1.0), roughness=0.20, coat=0.65),
        "orange_toy": make_plastic_mat("OrangeToy", (0.92, 0.38, 0.05, 1.0), roughness=0.25, coat=0.6),
        "yellow": make_plastic_mat("YellowToy", (0.94, 0.68, 0.04, 1.0), roughness=0.22, coat=0.72),
        "green_toy": make_plastic_mat("GreenToy", (0.10, 0.52, 0.16, 1.0), roughness=0.26, coat=0.55),
        "grey_box": make_plastic_mat("GreyBox", (0.58, 0.60, 0.63, 1.0), roughness=0.38, coat=0.25),
        "cream": make_plastic_mat("Cream", (0.88, 0.82, 0.70, 1.0), roughness=0.72, coat=0.0),
        "roof_blue": make_plastic_mat("RoofBlue", (0.16, 0.36, 0.50, 1.0), roughness=0.55, coat=0.1),
        "white_trim": make_plastic_mat("WhiteTrim", (0.95, 0.94, 0.90, 1.0), roughness=0.36, coat=0.2),
        "rubber": make_plastic_mat("Rubber", (0.06, 0.06, 0.07, 1.0), roughness=0.78, coat=0.0, bump_str=0.08),
        "dark_metal": make_plastic_mat("DarkMetal", (0.16, 0.18, 0.21, 1.0), roughness=0.40, metallic=0.85, coat=0.0),
        "chrome": make_plastic_mat("Chrome", (0.85, 0.88, 0.92, 1.0), roughness=0.16, metallic=1.0, coat=0.0),
        "glass": make_plastic_mat("CabGlass", (0.18, 0.34, 0.46, 1.0), roughness=0.06, coat=0.9),
        "leaf_light": make_plastic_mat("LeafLight", (0.18, 0.56, 0.16, 1.0), roughness=0.68, coat=0.05, bump_str=0.20),
        "leaf_dark": make_plastic_mat("LeafDark", (0.10, 0.36, 0.11, 1.0), roughness=0.72, coat=0.05, bump_str=0.22),
        "peanut": make_peanut_mat(),
        "croc": make_croc_mat(),
        "headlight": make_emissive_mat("Headlight", (1.0, 0.95, 0.72, 1.0), strength=6.0),
        "led_green": make_emissive_mat("LedGreen", (0.18, 1.0, 0.25, 1.0), strength=9.0),
    }

    build_terrain(mats, col_env)
    place_boulders(assets_dir, mats, col_env)
    build_barn(-4.4, 2.55, mats, col_env)
    build_cottage(4.5, 2.50, mats, col_env)
    build_tree("TreeL1", -6.0, 2.4, 1.15, mats, col_env, seed=11)
    build_tree("TreeL2", -2.9, 2.9, 0.90, mats, col_env, seed=22)
    build_tree("TreeR1", 2.95, 2.8, 1.05, mats, col_env, seed=33)
    build_tree("TreeR2", 5.9, 2.1, 1.18, mats, col_env, seed=44)
    raft = build_stick_raft(mats, col_env)

    actors = {
        "tractor": build_tractor_and_trailer(mats, col_hero),
        "excavator": build_excavator(mats, col_hero),
        "mixer": build_cement_mixer(mats, col_hero),
        "workers": (
            build_peanut_worker("ChiefPeanut", -2.55, -1.05, mats["yellow"], mats["red_toy"], mats, col_hero),
            build_peanut_worker("HelperPeanut", -3.15, -1.35, mats["red_toy"], mats["blue_toy"], mats, col_hero),
        ),
        "croc": build_crocodile(mats, col_hero),
        "raft": raft,
        "bridge": build_bridge(mats, col_bridge),
    }

    # DSLR Macro Camera with Track-To & shallow DOF
    focus = make_empty("CamFocus", (-0.5, 0.0, 0.25), col_env)
    cam_data = bpy.data.cameras.new("MacroCam")
    cam_data.lens = 50.0
    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = focus
    cam_data.dof.aperture_fstop = 2.8
    cam_obj = bpy.data.objects.new("MacroCam", cam_data)
    cam_obj.location = (-1.8, -11.4, 5.8)
    bpy.context.scene.collection.objects.link(cam_obj)
    track = cam_obj.constraints.new(type="TRACK_TO")
    track.target = focus
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"
    bpy.context.scene.camera = cam_obj
    actors["camera"] = (cam_obj, focus)

    animate_all(actors)

    if args.save_blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(args.save_blend).resolve()))
        print(f"[save] Saved {args.save_blend}")

    scene = bpy.context.scene
    if args.render_frames.strip():
        frames = [int(x.strip()) for x in args.render_frames.split(",") if x.strip()]
        print(f"[render] Rendering preview frames: {frames}")
        for f in frames:
            scene.frame_set(f)
            scene.render.filepath = str(out_dir / f"frame_{f:04d}.png")
            bpy.ops.render.render(write_still=True)
    else:
        scaled_total = int(round(60 * args.fps))
        scene.frame_start = max(1, args.start)
        scene.frame_end = scaled_total if args.end <= 0 else min(scaled_total, args.end)
        scene.render.filepath = str(out_dir / "frame_####.png")
        print(f"[render] Rendering range {scene.frame_start}..{scene.frame_end} @ {args.fps}fps ({args.res_x}x{args.res_y}, {args.samples} spp)")
        bpy.ops.render.render(animation=True)

    print("[done] Blender render finished.")


if __name__ == "__main__":
    main()
