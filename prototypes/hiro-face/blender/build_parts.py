"""Hiro's head, built part by part from Michel's draft (never from the picture itself).

Run headless from the proof's folder:
    C:/hiro/tools/blender-5.3.0/blender.exe --background --factory-startup --python blender/build_parts.py

It writes one glTF file per part to public/models/, the list of parts to public/models/parts.json, and the whole head
to blender/out/hiro_head.blend (one collection per part) for looking at in Blender. This script is the only source:
change a part here, run it again, and the page picks up the new files.

Units and axes: 1 unit is 104 pixels of Michel's front image (the measures below say how they were read).
Blender's front view looks along +Y, so the face points to -Y, X is right and Z is up; the glTF export turns that
into Three.js's Y up with the face towards +Z.
"""

import json
import math
import os
import time

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_MODELS = os.path.normpath(os.path.join(HERE, "..", "public", "models"))
OUT_BLEND = os.path.join(HERE, "out", "hiro_head.blend")

# ---------------------------------------------------------------------------------------------------------------
# The head's measures, read off Michel's front image (hiro.png, 1536 x 1024): 1 unit = 104 px of it, the head's
# centre at pixel (765.5, 470). The depths come from his three-quarter views. render_views.py draws the built head
# at the same scale, so a render lies over that image.
# ---------------------------------------------------------------------------------------------------------------

FRAME = dict(
    # The frame's outer and inner edge are two outlines of their own: the top bar, the sides and the bottom bar
    # differ in width, and the upper sides stand out as shoulders.
    top=2.95, top_inner=2.29,  # the top bar's outer and inner edge (z)
    bottom=-2.97, bottom_inner=-2.21,  # the bottom bar's
    side=3.47, side_inner=2.94,  # the lower sides' (x)
    shoulder=3.66,  # the upper sides' outer edge
    shoulder_z=(1.20, 0.87),  # between these heights the shoulder steps in to the lower side
    top_radius=1.69, top_inner_radius=0.97,  # the top corners, outer and inner edge
    bottom_radius=1.44, bottom_inner_radius=0.93,  # the bottom corners
    depth=0.70,  # a segment, front to back
    chamfer=0.11,  # the flat 45 degree cut along a segment's edges
    edge=0.014,  # the small rounding that catches the light on every ridge
    gap=0.05,  # half the gap between two segments
    connector_gap=0.457,  # half the gap at the top and the bottom, where a connector sits
    side_split=-0.31,  # the height where a side segment meets a bottom segment
    corner_cut=((3.207, 1.731), 38.0),  # the diagonal joint in a top corner: a point on it, its slope in degrees
)

SEGMENTS = {
    # name: (colour of the front face in the image, sRGB)
    "top_left": "#FDB503",
    "top_right": "#FD6402",
    "right": "#DD1A20",
    "bottom_right": "#F09A03",
    "bottom_left": "#0A9DE6",
    "left": "#089478",
}

CONNECTOR = dict(barrel_radius=0.355, barrel_length=0.46, neck_radius=0.24, neck_length=0.30, groove=0.035)
SCREEN = dict(width=5.57, height=4.24, radius=0.96, depth=0.40, bevel=0.07, y=-0.14, display_inset=0.19,
              glass_inset=0.06, glass_gap=0.03, glass_dome=0.10)
STRIP = dict(width=4.49, height=0.65, depth=0.40, bevel=0.09, y=-0.30, z=3.40, display_w=4.09, display_h=0.43,
             display_radius=0.17)
CUP = dict(
    x=4.12, z=-0.35, width=1.25, height=2.96, depth=0.80, y=0.20, bevel=0.14,
    outer_radius=0.95, inner_radius=0.14,  # a D: round on the outside, nearly square towards the head
    # The face plate, towards the head (offsets from the cup's centre: towards the head, up).
    plate=dict(w=0.77, h=2.05, towards_head=0.20, up=0.07, outer_radius=0.36, inner_radius=0.10, depth=0.10),
    # The neon: a C open towards the head, round the plate's outer side.
    neon=dict(outside=0.356, half_height=1.096, radius=0.433, up=0.096, tube=0.07),
    hinge=dict(towards_head=0.17, z=1.20, radius=0.16, length=0.50),  # its inner end hides behind the shoulder
)
BAND = dict(top=3.317, corner_x=1.94, corner_z=1.346, radius=1.971,  # its centre line: a flat top, a round corner
            thickness=0.25, depth=0.52, chamfer=0.045, y=0.16, centre_gap=0.30)


# ---------------------------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------------------------

def srgb_to_linear(hex_colour):
    hex_colour = hex_colour.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(hex_colour[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return tuple(out)


def material(name, base, metallic=0.0, roughness=0.5, coat=0.0, coat_roughness=0.03, emission=None,
             emission_strength=0.0, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = (*base, 1.0)
    p.inputs["Metallic"].default_value = metallic
    p.inputs["Roughness"].default_value = roughness
    p.inputs["Coat Weight"].default_value = coat
    p.inputs["Coat Roughness"].default_value = coat_roughness
    if emission is not None:
        p.inputs["Emission Color"].default_value = (*emission, 1.0)
        p.inputs["Emission Strength"].default_value = emission_strength
    if alpha < 1.0:
        p.inputs["Alpha"].default_value = alpha
        if hasattr(m, "surface_render_method"):
            m.surface_render_method = "BLENDED"
    return m


def link(obj, collection):
    collection.objects.link(obj)
    return obj


def new_collection(name):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def smooth_by_angle(obj, degrees=35):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(degrees))


class RoundedRect:
    """A rounded rectangle walked clockwise (seen from the front) from the top centre.

    at(s) gives the point and its outward normal at distance s along the edge.
    """

    def __init__(self, half_w, half_h, radius):
        self.hw, self.hh, self.r = half_w, half_h, radius
        a, b, q = half_w - radius, half_h - radius, math.pi * radius / 2
        self.a, self.b, self.q = a, b, q
        self.pieces = [
            ("line", a, (0, half_h), (1, 0), (0, 1)),
            ("arc", q, (a, b), 90),
            ("line", 2 * b, (half_w, b), (0, -1), (1, 0)),
            ("arc", q, (a, -b), 0),
            ("line", 2 * a, (a, -half_h), (-1, 0), (0, -1)),
            ("arc", q, (-a, -b), -90),
            ("line", 2 * b, (-half_w, -b), (0, 1), (-1, 0)),
            ("arc", q, (-a, b), 180),
            ("line", a, (-a, half_h), (1, 0), (0, 1)),
        ]
        self.length = sum(p[1] for p in self.pieces)

    def at(self, s):
        s = s % self.length
        piece = self.pieces[-1]
        for piece in self.pieces:
            if s <= piece[1] + 1e-9:
                break
            s -= piece[1]
        if piece[0] == "line":
            (sx, sy), (dx, dy), normal = piece[2], piece[3], piece[4]
            return (sx + dx * s, sy + dy * s), normal
        (cx, cy), start = piece[2], piece[3]
        ang = math.radians(start) - s / self.r
        n = (math.cos(ang), math.sin(ang))
        return (cx + self.r * n[0], cy + self.r * n[1]), n

    def outline(self, count=96):
        return [self.at(self.length * i / count)[0] for i in range(count)]


def line_points(a, b, step=0.02):
    n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


def arc_points(centre, radius, deg0, deg1, step=0.02):
    n = max(2, int(abs(math.radians(deg1 - deg0)) * radius / step))
    out = []
    for i in range(n + 1):
        ang = math.radians(deg0 + (deg1 - deg0) * i / n)
        out.append((centre[0] + radius * math.cos(ang), centre[1] + radius * math.sin(ang)))
    return out


def join_runs(*runs):
    out = []
    for run in runs:
        for p in run:
            if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1e-6:
                out.append(p)
    return out


def clip_run(pts, planes):
    """The part of a line of points that lies inside every plane (a point on it, its normal pointing inside)."""

    def inside(p):
        return all((p[0] - q[0]) * n[0] + (p[1] - q[1]) * n[1] >= 0 for q, n in planes)

    def crossing(a, b):  # a inside, b outside
        for _ in range(40):
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if inside(m):
                a = m
            else:
                b = m
        return a

    out = []
    for a, b in zip(pts, pts[1:]):
        ia, ib = inside(a), inside(b)
        if ia:
            out.append(a)
        if ia and not ib:
            out.append(crossing(a, b))
        elif ib and not ia:
            out.append(crossing(b, a))
    if inside(pts[-1]):
        out.append(pts[-1])
    return out


def corner_outline(width, height, radii, step=0.02):
    """A rectangle centred on 0 with its own radius at each corner: (top left, top right, bottom right, bottom left)."""
    hw, hh = width / 2, height / 2
    tl, tr, br, bl = radii
    return join_runs(
        line_points((-hw + tl, hh), (hw - tr, hh), step), arc_points((hw - tr, hh - tr), tr, 90, 0, step),
        line_points((hw, hh - tr), (hw, -hh + br), step), arc_points((hw - br, -hh + br), br, 0, -90, step),
        line_points((hw - br, -hh), (-hw + bl, -hh), step), arc_points((-hw + bl, -hh + bl), bl, -90, -180, step),
        line_points((-hw, -hh + bl), (-hw, hh - tl), step), arc_points((-hw + tl, hh - tl), tl, 180, 90, step),
    )[:-1]


def solid_from_outline(name, pts, depth, bevel, mat, y_centre=0.0, offset=(0.0, 0.0), chamfer=False):
    """A flat outline (x, z pairs) made into a solid facing -Y. Its edges grow outwards from the outline by `bevel`:
    rounded, or one flat 45 degree cut when `chamfer` is set."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "2D"
    cu.fill_mode = "BOTH"
    cu.extrude = max(depth / 2 - bevel, 0.0001)
    cu.bevel_depth = bevel
    cu.bevel_resolution = 0 if chamfer else 4
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for i, (x, y) in enumerate(pts):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    tmp = bpy.data.objects.new(name + "_tmp", cu)
    bpy.context.scene.collection.objects.link(tmp)
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(dg))
    bpy.data.objects.remove(tmp)
    bpy.data.curves.remove(cu)
    me.transform(Matrix.Rotation(math.radians(90), 4, "X"))  # the outline's plane becomes the front (XZ)
    me.transform(Matrix.Translation((offset[0], y_centre, offset[1])))
    me.name = name
    me.materials.append(mat)
    return bpy.data.objects.new(name, me)


def sweep(name, path, profile, y_centre, mat):
    """A profile carried along a path that lies in the front plane. path: (x, z) points; profile: (across, depth)
    points, `across` along the path's normal and `depth` along Y."""
    bm = bmesh.new()
    rings = []
    for i, (x, z) in enumerate(path):
        ax, az = path[max(i - 1, 0)]
        bx, bz = path[min(i + 1, len(path) - 1)]
        tx, tz = bx - ax, bz - az
        length = math.hypot(tx, tz) or 1.0
        nx, nz = tz / length, -tx / length
        rings.append([bm.verts.new((x + nx * u, y_centre + v, z + nz * u)) for u, v in profile])
    k = len(profile)
    for r0, r1 in zip(rings, rings[1:]):
        for j in range(k):
            bm.faces.new((r0[j], r0[(j + 1) % k], r1[(j + 1) % k], r1[j]))
    bm.faces.new(rings[0])
    bm.faces.new(rings[-1][::-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    return bpy.data.objects.new(name, me)


def chamfered_profile(half_across, half_depth, chamfer):
    a, d, c = half_across, half_depth, chamfer
    return [(-a + c, -d), (a - c, -d), (a, -d + c), (a, d - c), (a - c, d), (-a + c, d), (-a, d - c), (-a, -d + c)]


def round_profile(radius, count=14):
    return [(radius * math.cos(2 * math.pi * i / count), radius * math.sin(2 * math.pi * i / count))
            for i in range(count)]


def dome_panel(name, width, height, radius, y_edge, dome, mat):
    """A cover glass like a watch's: a rounded rectangle facing -Y, flat in the middle and curving back to its edge."""
    outline = RoundedRect(width / 2, height / 2, radius).outline(128)
    bm = bmesh.new()
    rings = []
    for t in (1.0, 0.99, 0.975, 0.955, 0.93, 0.89, 0.83, 0.74, 0.6, 0.4, 0.2):
        y = y_edge - dome * (1 - t ** 5)
        rings.append([bm.verts.new((x * t, y, z * t)) for x, z in outline])
    centre = bm.verts.new((0, y_edge - dome, 0))
    k = len(outline)
    for r0, r1 in zip(rings, rings[1:]):
        for j in range(k):
            bm.faces.new((r0[j], r0[(j + 1) % k], r1[(j + 1) % k], r1[j]))
    for j in range(k):
        bm.faces.new((rings[-1][j], rings[-1][(j + 1) % k], centre))
    bm.normal_update()
    if sum(f.normal.y for f in bm.faces) > 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    return bpy.data.objects.new(name, me)


def soften_edges(ob, width, degrees=30):
    """Round every sharp edge a little, so a ridge catches a line of light, and keep the flat faces flat."""
    mod = ob.modifiers.new("Edge", "BEVEL")
    mod.width = width
    mod.segments = 2
    mod.limit_method = "ANGLE"
    mod.angle_limit = math.radians(degrees)
    apply_modifiers(ob)
    smooth_by_angle(ob, degrees)
    mod = ob.modifiers.new("Normals", "WEIGHTED_NORMAL")
    mod.keep_sharp = True
    mod.weight = 100
    apply_modifiers(ob)


def flat_panel(name, width, height, radius, y, mat, offset=(0.0, 0.0)):
    """A flat rounded rectangle facing -Y, with UVs 0..1 across it (the dot screens draw on these)."""
    path = RoundedRect(width / 2, height / 2, radius)
    pts = path.outline(128)
    bm = bmesh.new()
    verts = [bm.verts.new((x + offset[0], y, z + offset[1])) for x, z in pts]
    face = bm.faces.new(verts)
    bm.normal_update()
    if face.normal.y > 0:
        bmesh.ops.reverse_faces(bm, faces=[face])
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="BEAUTY", ngon_method="BEAUTY")
    uv = bm.loops.layers.uv.new("UVMap")
    for f in bm.faces:
        for loop in f.loops:
            co = loop.vert.co
            loop[uv].uv = ((co.x - offset[0] + width / 2) / width, (co.z - offset[1] + height / 2) / height)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    return bpy.data.objects.new(name, me)


def cylinder_x(name, radius, length, centre, mat, bevel=0.0, vertices=48):
    """A cylinder lying along X."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=vertices, radius1=radius, radius2=radius, depth=length)
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=Matrix.Rotation(math.radians(90), 3, "Y"))
    bmesh.ops.translate(bm, verts=bm.verts, vec=Vector(centre))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    if bevel > 0:
        mod = ob.modifiers.new("Bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 3
        mod.limit_method = "ANGLE"
    return ob


def apply_modifiers(ob):
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    for mod in list(ob.modifiers):
        bpy.ops.object.modifier_apply(modifier=mod.name)


def empty(name, location, collection):
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.3
    e.location = location
    return link(e, collection)


def parent_keep(child, parent):
    """Parent while the child keeps its place in the world (meshes are built in world space)."""
    child.parent = parent
    child.matrix_parent_inverse = parent.matrix_world.inverted()


# ---------------------------------------------------------------------------------------------------------------
# The materials (glTF's PBR: base colour, metal, roughness, clear coat, emission)
# ---------------------------------------------------------------------------------------------------------------

def build_materials():
    mats = {
        "chrome": material("chrome", (0.80, 0.80, 0.83), metallic=1.0, roughness=0.16),
        "steel": material("steel", (0.62, 0.63, 0.65), metallic=1.0, roughness=0.30),  # the connectors
        "band": material("band", (0.30, 0.31, 0.33), metallic=1.0, roughness=0.38),  # the headband: darker steel
        "gunmetal": material("gunmetal", (0.20, 0.21, 0.22), metallic=1.0, roughness=0.38),  # shells and hinges
        # The shells' face plates: matte, so the neon beside them tints them and leaves no hot spot.
        "plate": material("plate", (0.10, 0.10, 0.105), metallic=0.2, roughness=0.72),
        "dark_metal": material("dark_metal", (0.035, 0.035, 0.04), metallic=0.85, roughness=0.3, coat=0.6),
        "bezel": material("bezel", (0.16, 0.16, 0.18), metallic=1.0, roughness=0.20),  # the screen's frame
        # The two dot screens: the page draws them with its own shader, found by these names.
        "screen_display": material("screen_display", (0.0, 0.0, 0.0), roughness=0.6),
        "strip_display": material("strip_display", (0.0, 0.0, 0.0), roughness=0.6),
        "glass": material("glass", (0.02, 0.02, 0.025), roughness=0.03, alpha=0.12),
        "ring_light": material("ring_light", (0.0, 0.25, 0.3), roughness=0.3, emission=(0.0, 0.8, 1.0),
                               emission_strength=5.0),
    }
    for name, hex_colour in SEGMENTS.items():
        mats["segment_" + name] = material("segment_" + name, srgb_to_linear(hex_colour), metallic=0.35,
                                           roughness=0.28, coat=1.0, coat_roughness=0.05)
    return mats


# ---------------------------------------------------------------------------------------------------------------
# The parts
# ---------------------------------------------------------------------------------------------------------------

def frame_edges(inset):
    """The right half of the frame's outer and inner edge, from the top centre round to the bottom centre, each
    moved `inset` into the band (a segment's front face is its outline moved in by the chamfer)."""
    f, o = FRAME, inset
    cx, cz = f["shoulder"] - f["top_radius"], f["top"] - f["top_radius"]
    z0, z1 = f["shoulder_z"]
    bx, bz = f["side"] - f["bottom_radius"], f["bottom"] + f["bottom_radius"]
    step_in = []
    for i in range(25):
        t = i / 24
        ease = t * t * (3 - 2 * t)
        step_in.append((f["shoulder"] - o + (f["side"] - f["shoulder"]) * ease, z0 + (z1 - z0) * t))
    outer = join_runs(
        line_points((0, f["top"] - o), (cx, f["top"] - o)),
        arc_points((cx, cz), f["top_radius"] - o, 90, 0),
        line_points((f["shoulder"] - o, cz), (f["shoulder"] - o, z0)),
        step_in,
        line_points((f["side"] - o, z1), (f["side"] - o, bz)),
        arc_points((bx, bz), f["bottom_radius"] - o, 0, -90),
        line_points((bx, f["bottom"] + o), (0, f["bottom"] + o)),
    )
    ix, iz = f["side_inner"] - f["top_inner_radius"], f["top_inner"] - f["top_inner_radius"]
    jx, jz = f["side_inner"] - f["bottom_inner_radius"], f["bottom_inner"] + f["bottom_inner_radius"]
    inner = join_runs(
        line_points((0, f["top_inner"] + o), (ix, f["top_inner"] + o)),
        arc_points((ix, iz), f["top_inner_radius"] + o, 90, 0),
        line_points((f["side_inner"] + o, iz), (f["side_inner"] + o, jz)),
        arc_points((jx, jz), f["bottom_inner_radius"] + o, 0, -90),
        line_points((jx, f["bottom_inner"] - o), (0, f["bottom_inner"] - o)),
    )
    return outer, inner


def build_segments(mats):
    f = FRAME
    o = f["chamfer"]
    outer, inner = frame_edges(o)
    (px, pz), slope = f["corner_cut"]
    nx, nz = -math.sin(math.radians(slope)), math.cos(math.radians(slope))  # the joint's normal, towards the top
    g, cg, split = f["gap"] + o, f["connector_gap"] + o, f["side_split"]
    # Each segment is the band inside these cuts (a point on the cut, its normal pointing into the segment).
    cuts = {
        "top_right": [((cg, 0), (1, 0)), ((px + nx * g, pz + nz * g), (nx, nz))],
        "right": [((px - nx * g, pz - nz * g), (-nx, -nz)), ((0, split + g), (0, 1))],
        "bottom_right": [((0, split - g), (0, -1)), ((cg, 0), (1, 0))],
    }
    parts = []
    for right_name, planes in cuts.items():
        right_pts = join_runs(clip_run(outer, planes), clip_run(inner, planes)[::-1])
        left_pts = [(-x, z) for x, z in right_pts]
        for name, pts in ((right_name, right_pts), (right_name.replace("right", "left"), left_pts)):
            col = new_collection("segment_" + name)
            ob = link(solid_from_outline("segment_" + name, pts, f["depth"], o, mats["segment_" + name],
                                         chamfer=True), col)
            soften_edges(ob, f["edge"])
            bpy.ops.object.origin_set(type="ORIGIN_GEOMETRY", center="BOUNDS")
            parts.append(dict(file="segment_" + name, kind="segment", objects=[ob]))
    return parts


def spool(prefix, centre, c, mats, collection):
    """A connector: a wide barrel with a dark groove near each end, and a thinner neck going into each neighbour."""
    x0, y, z = centre
    pieces = [cylinder_x(prefix + "_body", c["barrel_radius"], c["barrel_length"], centre, mats["steel"],
                         bevel=c["barrel_radius"] * 0.13)]
    for side, sign in (("l", -1), ("r", 1)):
        neck_x = x0 + sign * (c["barrel_length"] / 2 + c["neck_length"] / 2 - 0.02)
        pieces.append(cylinder_x(f"{prefix}_neck_{side}", c["neck_radius"], c["neck_length"], (neck_x, y, z),
                                 mats["steel"], bevel=0.02))
        groove_x = x0 + sign * (c["barrel_length"] / 2 - c["barrel_radius"] * 0.13 - c["groove"])
        pieces.append(cylinder_x(f"{prefix}_band_{side}", c["barrel_radius"] + 0.006, c["groove"],
                                 (groove_x, y, z), mats["dark_metal"], bevel=0.006))
    for ob in pieces:
        link(ob, collection)
        apply_modifiers(ob)
        smooth_by_angle(ob, 50)
    return pieces


def build_connectors(mats):
    f = FRAME
    parts = []
    for name, z in (("top", (f["top"] + f["top_inner"]) / 2), ("bottom", (f["bottom"] + f["bottom_inner"]) / 2)):
        col = new_collection("connector_" + name)
        root = empty("connector_" + name, (0, 0, z), col)
        pieces = spool("connector_" + name, (0, 0, z), CONNECTOR, mats, col)
        for ob in pieces:
            parent_keep(ob, root)
        parts.append(dict(file="connector_" + name, kind="connector", objects=[root, *pieces]))
    return parts


def build_screen(mats):
    s = SCREEN
    col = new_collection("screen")
    root = empty("screen", (0, 0, 0), col)
    b = s["bevel"]
    rr = RoundedRect(s["width"] / 2 - b, s["height"] / 2 - b, s["radius"] - b)
    bezel = link(solid_from_outline("screen_bezel", rr.outline(200), s["depth"], b, mats["bezel"], y_centre=s["y"]),
                 col)
    smooth_by_angle(bezel)
    front = s["y"] - s["depth"] / 2
    dw, dh = s["width"] - 2 * s["display_inset"], s["height"] - 2 * s["display_inset"]
    display = link(flat_panel("screen_display", dw, dh, s["radius"] - s["display_inset"], front - 0.002,
                              mats["screen_display"]), col)
    # The cover glass, like a watch's: over nearly the whole frame, curved towards its edge.
    gw, gh = s["width"] - 2 * s["glass_inset"], s["height"] - 2 * s["glass_inset"]
    glass = link(dome_panel("screen_glass", gw, gh, s["radius"] - s["glass_inset"], front - s["glass_gap"],
                            s["glass_dome"], mats["glass"]), col)
    for ob in (bezel, display, glass):
        parent_keep(ob, root)
    meta = dict(display_width=dw, display_height=dh)
    return [dict(file="screen", kind="screen", objects=[root, bezel, display, glass], meta=meta)]


def build_strip(mats):
    s = STRIP
    col = new_collection("strip")
    root = empty("strip", (0, s["y"], s["z"]), col)
    b = s["bevel"]
    # A pill: its ends are half circles.
    rr = RoundedRect(s["width"] / 2 - b, s["height"] / 2 - b, s["height"] / 2 - b)
    holder = link(solid_from_outline("strip_holder", rr.outline(120), s["depth"], b, mats["chrome"],
                                     y_centre=s["y"], offset=(0, s["z"])), col)
    smooth_by_angle(holder)
    front = s["y"] - s["depth"] / 2
    display = link(flat_panel("strip_display", s["display_w"], s["display_h"], s["display_radius"],
                              front - 0.002, mats["strip_display"], offset=(0, s["z"])), col)
    for ob in (holder, display):
        parent_keep(ob, root)
    meta = dict(display_width=s["display_w"], display_height=s["display_h"])
    return [dict(file="strip", kind="strip", objects=[root, holder, display], meta=meta)]


def build_headphones(mats):
    c = CUP
    parts = []
    for side, sign in (("left", -1), ("right", 1)):
        col = new_collection("headphone_" + side)
        cx, cz = sign * c["x"], c["z"]
        hinge = c["hinge"]
        hinge_x = cx - sign * hinge["towards_head"]
        root = empty("headphone_" + side, (hinge_x, c["y"], hinge["z"]), col)  # pivot: the hinge on top of the cup

        def d_outline(width, height, outer, inner, bevel):
            ro, ri = max(outer - bevel, 0.0), max(inner - bevel, 0.0)
            radii = (ri, ro, ro, ri) if sign > 0 else (ro, ri, ri, ro)  # round on the outside
            return corner_outline(width - 2 * bevel, height - 2 * bevel, radii)

        b = c["bevel"]
        shell = link(solid_from_outline(f"headphone_{side}_shell",
                                        d_outline(c["width"], c["height"], c["outer_radius"], c["inner_radius"], b),
                                        c["depth"], b, mats["gunmetal"], y_centre=c["y"], offset=(cx, cz)), col)
        smooth_by_angle(shell)
        front = c["y"] - c["depth"] / 2
        pl = c["plate"]
        plate = link(solid_from_outline(f"headphone_{side}_plate",
                                        d_outline(pl["w"], pl["h"], pl["outer_radius"], pl["inner_radius"], 0.03),
                                        pl["depth"], 0.03, mats["plate"], y_centre=front,
                                        offset=(cx - sign * pl["towards_head"], cz + pl["up"])), col)
        smooth_by_angle(plate)
        # The neon: a C, open towards the head, half sunk into the shell's face.
        n = c["neon"]
        arc_x, mid_z = cx + sign * (n["outside"] - n["radius"]), cz + n["up"]
        straight = n["half_height"] - n["radius"]
        top_arc = arc_points((arc_x, mid_z + straight), n["radius"], 90, 0 if sign > 0 else 180)
        bottom_arc = arc_points((arc_x, mid_z - straight), n["radius"], 0 if sign > 0 else 180,
                                -90 if sign > 0 else 270)
        neon = link(sweep(f"headphone_{side}_neon", join_runs(top_arc, bottom_arc), round_profile(n["tube"]),
                          front - 0.01, mats["ring_light"]), col)
        smooth_by_angle(neon, 60)
        # The hinge: a barrel lying across the top of the cup, a washer at each end, a rounded cap on its outer
        # end with a small light on the cap's face (seen from the side, not from the front).
        r, length = hinge["radius"], hinge["length"]
        hz = hinge["z"]
        barrel = cylinder_x(f"headphone_{side}_hinge", r, length, (hinge_x, c["y"], hz), mats["gunmetal"],
                            bevel=0.02)
        washers = [cylinder_x(f"headphone_{side}_washer_{k}", r + 0.025, 0.045,
                              (hinge_x + s2 * (length / 2 + 0.01), c["y"], hz), mats["steel"], bevel=0.012)
                   for k, s2 in (("in", -sign), ("out", sign))]
        cap = cylinder_x(f"headphone_{side}_hinge_cap", r * 0.8, 0.09,
                         (hinge_x + sign * (length / 2 + 0.07), c["y"], hz), mats["gunmetal"], bevel=0.035)
        light = cylinder_x(f"headphone_{side}_hinge_light", r * 0.4, 0.01,
                           (hinge_x + sign * (length / 2 + 0.113), c["y"], hz), mats["ring_light"])
        for ob in (barrel, *washers, cap, light):
            link(ob, col)
            apply_modifiers(ob)
            smooth_by_angle(ob, 50)
        pieces = [shell, plate, neon, barrel, *washers, cap, light]
        for ob in pieces:
            parent_keep(ob, root)
        parts.append(dict(file="headphone_" + side, kind="headphone", objects=[root, *pieces]))
    return parts


def build_headband(mats):
    b = BAND
    col = new_collection("headband")
    root = empty("headband", (0, b["y"], b["top"]), col)
    hinge_top = CUP["hinge"]["z"] + CUP["hinge"]["radius"] - 0.03
    # A flat strap in two halves, each from the centre connector over a round corner down onto its hinge's barrel.
    right_path = join_runs(
        line_points((b["centre_gap"], b["top"]), (b["corner_x"], b["top"])),
        arc_points((b["corner_x"], b["corner_z"]), b["radius"], 90, 0),
        line_points((b["corner_x"] + b["radius"], b["corner_z"] + 0.001), (b["corner_x"] + b["radius"], hinge_top)),
    )
    profile = chamfered_profile(b["thickness"] / 2, b["depth"] / 2, b["chamfer"])
    pieces = []
    for side, sign in (("left", -1), ("right", 1)):
        half = link(sweep("headband_" + side, [(sign * x, z) for x, z in right_path], profile, b["y"],
                          mats["band"]), col)
        soften_edges(half, 0.012)
        pieces.append(half)
    centre = dict(barrel_radius=0.19, barrel_length=0.34, neck_radius=0.1, neck_length=0.2, groove=0.03)
    pieces += spool("headband_connector", (0, b["y"], b["top"]), centre, mats, col)
    for ob in pieces:
        parent_keep(ob, root)
    return [dict(file="headband", kind="headband", objects=[root, *pieces])]


# ---------------------------------------------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------------------------------------------

def export_part(part):
    bpy.ops.object.select_all(action="DESELECT")
    for ob in part["objects"]:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = part["objects"][0]
    path = os.path.join(OUT_MODELS, part["file"] + ".glb")
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_yup=True,
                              export_apply=True, export_materials="EXPORT")
    return path


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    os.makedirs(OUT_MODELS, exist_ok=True)
    os.makedirs(os.path.dirname(OUT_BLEND), exist_ok=True)
    mats = build_materials()
    parts = []
    parts += build_segments(mats)
    parts += build_connectors(mats)
    parts += build_screen(mats)
    parts += build_strip(mats)
    parts += build_headphones(mats)
    parts += build_headband(mats)
    manifest = []
    for part in parts:
        export_part(part)
        entry = dict(file=part["file"] + ".glb", kind=part["kind"])
        if "meta" in part:
            entry.update(part["meta"])
        manifest.append(entry)
    # Written last, with the build's time: the page watches it and reloads once every part is on disk.
    with open(os.path.join(OUT_MODELS, "parts.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(built=round(time.time(), 3), parts=manifest), fh, indent=2)
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    print(f"HIRO: {len(parts)} parts written to {OUT_MODELS}")


main()
