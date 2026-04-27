# **Pyromancer: A Volumetric Fire & Smoke Populator for 3D Scans v1.0**

**Pyromancer** is a specialized Blender Python pipeline I built for Embodied AI research to procedurally populate 3D building scans with volumetric hazards (fire, smoke, and clouds). It handles everything from single-story studios to massive multi-story environments using spatial intelligence, rather than hardcoded coordinates or bounding-box guesswork.

This repository contains the core generator script intended to run directly inside Blender's scripting environment.

---

## **Features & Architecture**

- **Double-Laser Raycasting:** Automatically detects valid indoor rooms by casting rays downward (to find the floor) and upward (to find the ceiling), filtering out outdoor surfaces and tight crawlspaces.
- **Spatial Bucketing:** Uses an O(1) grid-based spatial hash map to calculate fire coverage footprints, ensuring the script remains fast even on massive 8-story buildings.
- **Volumetric Stacking:** Enforces a strict physical hierarchy. Smoke pillars spawn precisely above fires, and ceiling clouds spawn precisely above the smoke, strictly hugging the local ceiling height of that specific room.
- **Scalable Density:** Populates the environment across four escalating intensities (Weak, Medium, Strong, Extreme) based on the calculated square footage of the scanned mesh.

---

## **How to Use**

1. **Prepare the Scene**
   - Open Blender and import your 3D building scan (e.g., a `.glb` or `.obj` photogrammetry mesh).
   - Import/Paste your 3 hazard assets into the file. They MUST be named with the exact prefixes: `Fire`, `Long_Smoke`, and `Circular_Smoke`.

2. **CRITICAL: Apply Asset Rotations**
   - Select your three master hazard assets.
   - Press `Ctrl + A` (or `Cmd + A` on Mac) -> **Rotation**.
   - *If you skip this step, your assets might spawn rotated.*

3. **Configure the Script**
   - Open the `pyromancer.py` in Blender's Scripting workspace.
   - Update `OUTPUT_BASE` to your desired export directory.
   - Update `SCENE_ID` and `SCENE_NAME` to match your scan.

4. **Run**
   - Press the Run button. The script will dynamically probe the geometry, populate the hazards, and automatically export four GLB files (one for each tier) into your output folder.

---

## **Configuration & Tuning**

You can adjust the physics and density parameters at the top of the script:
- `TIER_COVERAGE`: Target floor-area fractions covered per tier (e.g., 0.25 for Weak to 0.93 for Extreme).
- `GRID_RESOLUTION`: Finer grids = more accurate coverage mapping (default: 0.25m).
- `FIRE_COVERAGE_RADIUS`: The physical footprint one fire claims (default: 0.45m).
- `MIN_INDOOR_CLEARANCE` / `MAX_INDOOR_CLEARANCE`: Validates room height. Raise the max if your scan has cathedral ceilings or tall atriums.

---

Note on Assets: Due to copyright, the high-fidelity fire and smoke assets are not included in this repository. A hazard_template_DUMMY.blend file is provided with correctly named 
placeholder cubes. To use this tool, replace these placeholder cubes with your own 3D fire/smoke assets, ensure their origins are at the bottom, and apply their rotations (Ctrl/Cmd + A).



## **About Me**

Arush Kotta  
Comp Sci @ Wayne State University  
2026
