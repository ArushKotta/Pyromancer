"""
Fire & Smoke Scene Populator - fire_smoke_populate.py

Author: Arush Kotta
Starting Date: April 26th, 2026
Date of Most Recent Update: April 27th, 2026

Description: This is a Blender script that populates a 3D-scanned building with fire,
             smoke, and cloud assets at four escalating intensities, then exports each
             intensity as its own GLB file. Coverage is driven by a target percentage of
             the building's indoor floor area, so the same script works on any scan
             (1-story studios, 3-story houses, L-shaped duplexes, etc.) without manual
             tuning of how many fire instances to place.

             The script does four main things:
                 1. Floor sampling --> Sweeps a regular grid across the scan's XY footprint
                                       and raycasts straight down at every (x, y), continuing
                                       past each hit to discover every upward-facing surface
                                       in that column. This is what makes multi-story
                                       buildings work without any extra setup.
                 2. Indoor filtering --> Each candidate floor cell is kept only if there is
                                         a downward-facing ceiling above it within
                                         MIN_INDOOR_CLEARANCE..MAX_INDOOR_CLEARANCE meters.
                                         This rejects exterior roofs (open sky above) and
                                         crawl spaces (no headroom).
                 3. Coverage-driven placement --> Fires are placed one at a time on randomly
                                                  chosen uncovered cells. Each fire marks
                                                  every cell within FIRE_COVERAGE_RADIUS
                                                  (same story only) as covered. Placement
                                                  continues until coverage hits each tier's
                                                  target percentage.
                 4. Tiered export --> When a tier's coverage target is hit, the current
                                      scene state is exported as a GLB into the matching
                                      subfolder (Weak/Medium/Strong/Extreme).


                 Under the hood:
                 - Smoke columns are placed directly above each fire and clamped under the
                   local ceiling, so smoke from a basement fire stays in the basement.
                 - Clouds are placed near the local ceiling with probability CLOUD_PROBABILITY.
                 - A spatial bucket grid keeps coverage marking O(1) per fire, so the script
                   stays fast on big scans.
                 - Cell indices are pre-shuffled and walked with a cursor, so each cell is
                   visited at most once across the entire 4-tier run.


                 Features we export per scene:
                 - Weak    --> ~25% indoor floor coverage
                 - Medium  --> ~50% indoor floor coverage
                 - Strong  --> ~75% indoor floor coverage
                 - Extreme --> ~93% indoor floor coverage
                 Each as a GLB named "{SCENE_ID}_{SCENE_NAME}_{Tier}.glb".


                 How to use:
                 1. Open Blender and import the scan you want to populate.
                 2. Make sure the three asset templates are in the .blend file with the
                    name prefixes "Fire", "Long_Smoke", and "Circular_Smoke".
                 3. Set SCENE_ID, SCENE_NAME, and OUTPUT_BASE below.
                 4. Open Blender's Scripting workspace, paste this script, and hit Run.

"""


#============================== LIBRARY IMPORTS ======================================

#The standard library imports:
import os #This handles output folder creation and path joining
import math #This handles ceiling rounding for grid sizing and degree-to-radian conversion
import random #This handles randomized placement, scaling, and rotation

#The Blender / third-party imports:
import bpy #This is Blender's Python API
from mathutils import Vector #This is Blender's vector type for raycasting and bounds math


#================================= USER CONFIG =======================================

OUTPUT_BASE = "/path/to/your/output/folder" #Where the four tier subfolders get created

#Filled into the export filename "{SCENE_ID}_{SCENE_NAME}_{Tier}.glb". Update for each scan.
SCENE_ID = "scene_ID" #e.g. "00813"
SCENE_NAME = "scene_Name" #e.g. "svBbv1Pavdk"


#=============================== TUNABLE PARAMETERS ==================================

#Target fraction of the indoor floor area covered by fire+smoke at each tier
TIER_COVERAGE = {
    "Weak":    0.25,
    "Medium":  0.50,
    "Strong":  0.75,
    "Extreme": 0.93,
}

GRID_RESOLUTION = 0.25 #Floor grid spacing in meters. Smaller = more accurate but slower.
FIRE_COVERAGE_RADIUS = 0.45 #Effective radius (meters) of one fire's footprint on the floor

#Multi-story raycasting parameters:
MAX_FLOORS_PER_COLUMN = 16 #Safety cap on how many surfaces we step through
RAYCAST_STEP_EPSILON = 0.02 #Meters past each hit before continuing the ray

FLOOR_NORMAL_THRESHOLD = 0.85 #Surface counts as a floor if its normal Z exceeds this (~32 deg from up)

#Indoor filter. Floor cells are kept only if there is a ceiling above them within this range.
MIN_INDOOR_CLEARANCE = 0.6 #Meters
MAX_INDOOR_CLEARANCE = 8.0 #Meters - raise for cathedral ceilings/atriums

CLOUD_PROBABILITY = 0.55 #Probability of placing a cloud asset per fire instance
RANDOM_SEED = 42 #Seed for reproducible placement. Change to get a different layout.

#Asset name prefixes - must match the names of your template objects:
FIRE_PREFIX = "Fire"
SMOKE_PREFIX = "Long_Smoke"
CLOUD_PREFIX = "Circular_Smoke"


#============================ ASSET / SCENE HELPERS ==================================

#This function verifies SCENE_ID and SCENE_NAME are set before doing any work
def check_scene_info():
    if not SCENE_ID or not SCENE_NAME:
        print("ERROR: SCENE_ID and SCENE_NAME must be set at the top of the script.")
        print('  Example: SCENE_ID = "00813"   SCENE_NAME = "svBbv1Pavdk"')
        return False
    print(f"Scene info: ID={SCENE_ID}, Name={SCENE_NAME}")
    return True


#This function returns all mesh objects whose name starts with the given prefix
def get_asset_pool(prefix):
    pool = [obj for obj in bpy.data.objects
            if obj.name.startswith(prefix) and obj.type == 'MESH']
    if not pool:
        print(f"CRITICAL: missing asset pool with prefix '{prefix}'")
    return pool


#This function returns the scan meshes (everything except our fire/smoke/cloud assets)
def get_scene_meshes():
    exclude = (FIRE_PREFIX, SMOKE_PREFIX, CLOUD_PREFIX)
    return [obj for obj in bpy.context.scene.objects
            if obj.type == 'MESH'
            and not any(obj.name.startswith(e) for e in exclude)]


#This function creates a visible copy of a template asset and links it into the scene
def duplicate_asset(src):
    new_obj = src.copy()
    bpy.context.scene.collection.objects.link(new_obj)
    new_obj.hide_set(False)
    return new_obj


#This function deletes any fire/smoke/cloud duplicates left over from a previous run
#so the script is safe to re-run in the same Blender session. Original templates
#(whose names are in original_names) are preserved.
def clear_previous_placements(original_names):
    prefixes = (FIRE_PREFIX, SMOKE_PREFIX, CLOUD_PREFIX)
    to_delete = [obj for obj in bpy.context.scene.objects
                 if obj.type == 'MESH'
                 and any(obj.name.startswith(p) for p in prefixes)
                 and obj.name not in original_names]
    for obj in to_delete:
        bpy.data.objects.remove(obj, do_unlink = True)
    if to_delete:
        print(f"Cleared {len(to_delete)} leftover duplicates from previous run")


#============================ GEOMETRY ANALYSIS ======================================

#This function computes world-space XYZ min/max corners across a list of meshes
def get_world_bounds(meshes):
    min_v = Vector((float('inf'),) * 3)
    max_v = Vector((float('-inf'),) * 3)
    for obj in meshes:
        for c in obj.bound_box:
            wc = obj.matrix_world @ Vector(c)
            for i in range(3):
                if wc[i] < min_v[i]: min_v[i] = wc[i]
                if wc[i] > max_v[i]: max_v[i] = wc[i]
    return min_v, max_v


#This function finds every upward-facing surface in the column above (x, y).
#Core of multi-story support: cast down, record upward-facing hits, step past
#each hit, and continue. In a 2-story house both floors show up as separate
#hits in the same column.
def find_floors_at(x, y, start_z, depsgraph):
    floors = []
    cur_z = start_z
    direction = Vector((0, 0, -1))
    for _ in range(MAX_FLOORS_PER_COLUMN):
        origin = Vector((x, y, cur_z))
        hit, loc, norm, *_ = bpy.context.scene.ray_cast(depsgraph, origin, direction)
        if not hit:
            break
        if norm.z > FLOOR_NORMAL_THRESHOLD:
            floors.append((loc.x, loc.y, loc.z))
        cur_z = loc.z - RAYCAST_STEP_EPSILON #Step just past the hit
    return floors


#This function returns the Z of the first downward-facing surface above (x, y, z),
#or None if nothing is hit (open sky = exterior, not a real ceiling)
def find_ceiling_above(x, y, z, depsgraph, max_search = 15.0):
    origin = Vector((x, y, z + 0.05))
    direction = Vector((0, 0, 1))
    hit, loc, norm, *_ = bpy.context.scene.ray_cast(
        depsgraph, origin, direction, distance=max_search
    )
    if hit and norm.z < -0.5:
        return loc.z
    return None


#This function samples the building's footprint and returns all valid indoor floor
#cells. Each cell is a dict with x, y, z and ceiling_z. Cells span every story
#automatically thanks to find_floors_at.
def build_floor_cells(min_v, max_v, depsgraph):
    cells = []
    nx = max(1, int(math.ceil((max_v.x - min_v.x) / GRID_RESOLUTION)))
    ny = max(1, int(math.ceil((max_v.y - min_v.y) / GRID_RESOLUTION)))
    raycast_top = max_v.z + 1.0 #Start raycasts just above the scan

    print(f"Sampling {nx} x {ny} = {nx*ny} grid cells across XY footprint...")

    for i in range(nx):
        for j in range(ny):
            #Sampling at the center of each grid cell:
            x = min_v.x + (i + 0.5) * GRID_RESOLUTION
            y = min_v.y + (j + 0.5) * GRID_RESOLUTION

            for fx, fy, fz in find_floors_at(x, y, raycast_top, depsgraph):
                ceiling_z = find_ceiling_above(fx, fy, fz, depsgraph)
                if ceiling_z is None:
                    continue #No ceiling = exterior surface, skip
                clearance = ceiling_z - fz
                if clearance < MIN_INDOOR_CLEARANCE or clearance > MAX_INDOOR_CLEARANCE:
                    continue #Too cramped or too tall to be an indoor room
                cells.append({
                    'x': fx, 'y': fy, 'z': fz,
                    'ceiling_z': ceiling_z,
                })

    #Estimating story count by clustering Z values, just for the log message:
    if cells:
        sorted_zs = sorted(set(round(c['z'], 1) for c in cells))
        story_breaks = []
        prev = None
        for z in sorted_zs:
            if prev is None or z - prev > 1.0: #>1m gap = new story
                story_breaks.append(z)
            prev = z
        print(f"Found {len(cells)} indoor floor cells across "
              f"~{len(story_breaks)} stor{'y' if len(story_breaks) == 1 else 'ies'} "
              f"(Z levels around {[round(z,1) for z in story_breaks]})")
    return cells


#============================ ASSET PLACEMENT ========================================

#This function places one randomized fire instance on the floor at (x, y, z)
def place_fire_at(fire_pool, x, y, z):
    src = random.choice(fire_pool)
    obj = duplicate_asset(src)
    obj.location = (x, y, z - 0.01) #Slight Z offset to avoid Z-fighting
    sxy = random.uniform(0.6, 1.2)
    sz = random.uniform(0.7, 1.5)
    obj.scale = (sxy, sxy, sz)
    obj.rotation_euler = (
        math.radians(random.uniform(-2, 2)),
        math.radians(random.uniform(-2, 2)),
        math.radians(random.uniform(0, 360)),
    )
    return obj


#This function places a vertical stack of 3 smoke instances above a fire, clamped
#under the local ceiling so basement smoke stays in the basement. Returns
#(placed_objects, smoke_top_z) so the caller can place a cloud above if desired.
def place_smoke_above(smoke_pool, fx, fy, fz, ceiling_z):
    src = random.choice(smoke_pool)
    placed = []
    scale = random.uniform(0.5, 1.0)
    base_rot = math.radians(random.uniform(0, 360))
    smoke_z0 = min(fz + random.uniform(0.3, 0.8), ceiling_z - 0.4)

    for i in range(3):
        z = min(smoke_z0 + i * scale * 0.3, ceiling_z - 0.1)
        obj = duplicate_asset(src)
        obj.location = (
            fx + random.uniform(-0.05, 0.05),
            fy + random.uniform(-0.05, 0.05),
            z,
        )
        obj.scale = (scale * (1 + i*0.2), scale * (1 + i*0.2), scale) #Each layer slightly wider for billowing look
        obj.rotation_euler = (
            math.radians(random.uniform(-8, 8)),
            math.radians(random.uniform(-8, 8)),
            base_rot + math.radians(60 * i), #60 degree rotation per layer
        )
        placed.append(obj)

    smoke_top = min(smoke_z0 + 2*scale*0.3 + scale, ceiling_z - 0.05)
    return placed, smoke_top


#This function places a cluster of 3 cloud instances near the local ceiling
def place_cloud_at(cloud_pool, cx, cy, cz, ceiling_z):
    src = random.choice(cloud_pool)
    placed = []
    scale = random.uniform(0.4, 0.9)
    base_rot = math.radians(random.uniform(0, 360))
    z = min(cz, ceiling_z - 0.1)

    for i in range(3):
        obj = duplicate_asset(src)
        obj.location = (
            cx + random.uniform(-0.08, 0.08),
            cy + random.uniform(-0.08, 0.08),
            z,
        )
        obj.scale = (scale, scale, scale * random.uniform(1.2, 2.0)) #Stretched Z scale gives the puffy/balloon look
        obj.rotation_euler = (
            math.radians(random.uniform(-10, 10)),
            math.radians(random.uniform(-10, 10)),
            base_rot + math.radians(60 * i),
        )
        placed.append(obj)
    return placed


#================================= EXPORT ============================================

#This function exports the current scene state as a GLB into OUTPUT_BASE/<tier>/
def export_glb(tier):
    folder = os.path.join(OUTPUT_BASE, tier)
    os.makedirs(folder, exist_ok = True)
    filepath = os.path.join(folder, f"{SCENE_ID}_{SCENE_NAME}_{tier}.glb")
    bpy.ops.export_scene.gltf(
        filepath = filepath,
        export_format = 'GLB',
        use_selection = False,
        export_animations = False,
        export_apply = False,
        export_materials = 'EXPORT',
    )
    print(f"  -> exported {filepath}")


#================================== MAIN =============================================

#This is the main entry point - orchestrates the full populate + export pipeline
def main():
    random.seed(RANDOM_SEED)
    if not check_scene_info():
        return

    #Loading asset pools and cleaning up any leftovers from previous runs:
    fire_pool = get_asset_pool(FIRE_PREFIX)
    smoke_pool = get_asset_pool(SMOKE_PREFIX)
    cloud_pool = get_asset_pool(CLOUD_PREFIX)
    if not (fire_pool and smoke_pool and cloud_pool):
        print("ABORT: missing asset pool")
        return

    original_names = {o.name for o in fire_pool + smoke_pool + cloud_pool}
    clear_previous_placements(original_names)

    #Locating the scan and computing its world bounds:
    meshes = get_scene_meshes()
    if not meshes:
        print("ABORT: no scan meshes found")
        return

    min_v, max_v = get_world_bounds(meshes)
    print(f"Scan bounds: X=[{min_v.x:.2f},{max_v.x:.2f}] "
          f"Y=[{min_v.y:.2f},{max_v.y:.2f}] "
          f"Z=[{min_v.z:.2f},{max_v.z:.2f}]")

    depsgraph = bpy.context.evaluated_depsgraph_get()

    #Building the floor cell list (handles 1, 2, 3+ stories transparently):
    cells = build_floor_cells(min_v, max_v, depsgraph)
    if not cells:
        print("ABORT: no valid indoor floor cells found. "
              "Try lowering MIN_INDOOR_CLEARANCE or raising MAX_INDOOR_CLEARANCE.")
        return

    total_cells = len(cells)
    covered = set() #Indices of cells inside some placed fire's coverage radius

    #Spatial bucketing for O(1) neighbor lookups when marking coverage. Without this,
    #marking covered cells would be O(N) per fire and the script would crawl on big scans.
    bucket_size = FIRE_COVERAGE_RADIUS * 2
    buckets = {}
    for idx, c in enumerate(cells):
        key = (int(c['x'] / bucket_size), int(c['y'] / bucket_size))
        buckets.setdefault(key, []).append(idx)

    radius_sq = FIRE_COVERAGE_RADIUS ** 2

    #This inner function returns indices of all cells within FIRE_COVERAGE_RADIUS of c, same story only
    def neighbors_within_radius(c):
        bx = int(c['x'] / bucket_size)
        by = int(c['y'] / bucket_size)
        out = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in buckets.get((bx+dx, by+dy), ()):
                    other = cells[j]
                    if abs(other['z'] - c['z']) > 0.5:
                        continue #Different story - fire can't reach
                    ddx = other['x'] - c['x']
                    ddy = other['y'] - c['y']
                    if ddx*ddx + ddy*ddy <= radius_sq:
                        out.append(j)
        return out

    #Pre-shuffling cell indices so iteration order is random. Walking with a cursor
    #keeps placement O(N) total - each cell is visited at most once across all 4 tiers.
    shuffled = list(range(total_cells))
    random.shuffle(shuffled)
    cursor = 0
    fire_count = 0

    #Placing fires tier by tier, exporting at each target percentage:
    sorted_tiers = sorted(TIER_COVERAGE.items(), key = lambda kv: kv[1])

    for tier_name, target_frac in sorted_tiers:
        target_n = int(total_cells * target_frac)
        print(f"\n[{tier_name}] target = {target_frac*100:.0f}% "
              f"({target_n}/{total_cells} cells)")

        while len(covered) < target_n and cursor < total_cells:
            idx = shuffled[cursor]
            cursor += 1
            if idx in covered:
                continue #This cell is already inside another fire's radius
            cell = cells[idx]

            #Fire on the floor:
            place_fire_at(fire_pool, cell['x'], cell['y'], cell['z'])

            #Smoke column directly above, clamped under local ceiling:
            _, smoke_top = place_smoke_above(
                smoke_pool, cell['x'], cell['y'], cell['z'], cell['ceiling_z']
            )

            #Optional cloud near the ceiling:
            if random.random() < CLOUD_PROBABILITY:
                cz = min(smoke_top + random.uniform(0.05, 0.3),
                         cell['ceiling_z'] - 0.1)
                place_cloud_at(cloud_pool, cell['x'], cell['y'], cz, cell['ceiling_z'])

            fire_count += 1

            #Marking this fire's coverage footprint on the same story:
            for j in neighbors_within_radius(cell):
                covered.add(j)

        actual_pct = 100 * len(covered) / total_cells
        if len(covered) < target_n:
            print(f"[{tier_name}] WARNING: only reached {actual_pct:.1f}% "
                  f"(ran out of cells - building may be saturated)")
        else:
            print(f"[{tier_name}] reached {actual_pct:.1f}% with {fire_count} fires total")

        bpy.context.view_layer.update()
        export_glb(tier_name)

    print(f"\n=== DONE === outputs in {OUTPUT_BASE}")

if __name__ == "__main__":
    main()