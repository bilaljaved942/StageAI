# Project format

## On disk

Each project is a folder `data/<32-hex-id>/`. The data folder can be changed with `STAGEAI_DATA_DIR`.

| File | Meaning |
| --- | --- |
| `scene.json` | Scene (version 1). Replaced atomically on every save (temp file → `os.replace`) |
| `project.json` | Metadata: original/prepared photo names, original filename + SHA-256, last processing settings, timestamps |
| `original.<ext>` | The uploaded photo, byte-for-byte. Kept even when processing fails |
| `prepared-*.jpg` | Photo after EXIF → rotate → crop → ≤ 2560 px |
| `floor-*.png` | 768 × 768 guided floor texture |
| `imported-*.glb` | Normalized imported or reconstructed meshes (one named node per object) |
| `thumbnail.png` | Small preview for the Projects list |
| `job.json` | Durable job state. On restart, queued/running jobs become `interrupted` |
| `pipeline.log`, `worldbuilder/` | WorldBuilder log and raw outputs (never bundled) |
| `export.glb` | Last validated export |

*My designs* are stored separately in `data/library/<12-hex-id>.json` (`{id, created, prompt, spec}`). They are shared by all rooms. A room keeps its own copy of each design it uses.

Generated asset names carry a random suffix, so reprocessing never serves a stale cached texture. Unreferenced older versions are deleted.

## scene.json (version 1)

```json
{
  "version": 1,
  "name": "My room",
  "room": {"width": 5, "depth": 4, "height": 2.7, "source": "estimated"},
  "room_type": "living",
  "shell": true,
  "floor_texture": "floor-3fa1c2d9e0.png",
  "wall_color": "#e1e5e2",
  "objects": [{
    "id": "chair1", "name": "Reading chair", "kind": "chair",
    "group": "furniture", "position": [1, 0, 0],
    "rotation": 45, "dimensions": [0.75, 0.92, 0.78],
    "base_dimensions": null,
    "color": "#c2aa89", "asset": null, "mesh_name": null,
    "visible": true, "evidence": "Procedural asset; manually placed"
  }],
  "camera": {"mode": "perspective", "position": [5, 4, 6], "target": [0, 0.8, 0]},
  "settings": {"ceiling": true, "view": {"floor": true, "walls": true, "ceiling": true, "cutaway": true, "snap": true, "clamp": true}},
  "warnings": [],
  "provenance": "guided-photo-projection"
}
```

- Coordinates are right-handed, **Y-up, metres**. `position` is the **bottom-centre** `[x, y, z]`, `dimensions` is `[width, height, depth]`, and `rotation` is degrees about Y, normalized to [-180, 180).
- `room.source` is `estimated` or `user-measured`. `room_type` is `living`, `bedroom`, `office` or `other`.
- `shell: true` means a procedural room (floor, 4 walls, optional ceiling) built from `room`. `shell: false` means imported structure, where room surfaces are objects in `group: "structure"`.
- `group` is `furniture`, `decor`, `marker`, `structure` or `imported`.
- Imported objects reference `asset` (a GLB in the project) and `mesh_name` (the node name in it). `base_dimensions` is the mesh's own size, so `dimensions / base_dimensions` gives its scale.
- `design` (optional) holds an AI-designed piece's parametric spec, for objects with `kind: "design"`. It contains name, type, width/height/depth, material, colours (main/secondary/accent), options (top shape, legs, seats, drawers, doors, shelves, …) and free-form `parts` for type `custom`. It is validated on save, and the editor rebuilds the geometry from it, so rooms and bundles stay self-contained.
- `provenance` is `manual`, `guided-photo-projection`, `imported-glb` or `worldbuilder`.

**Validation on save and import:** every number must be finite. Object IDs are unique, 1–64 chars from `[A-Za-z0-9_-]`. Room width/depth are 1–50 m and height 1.8–10 m. Colours are `#rrggbb`. Asset names must be plain local file names, and every referenced asset must exist. Camera and settings are finite JSON up to 64 KB. Limits are 2,000 objects and 100 warnings.

## .stageai bundle

A ZIP file containing:

- `manifest.json`: `{"format": "stageai-bundle", "version": 1, "scene_version": 1, "input": {...}}`
- `scene.json`
- Every referenced texture and mesh, plus the original and prepared photo.

It excludes job state, logs, WorldBuilder caches, exports and undo history. On import it is rejected if any of these apply: not a ZIP, over 250 MB compressed or 500 MB expanded, folders or path traversal (`../`, absolute paths), duplicate entries, unsafe names, an invalid scene, or missing/external asset references. Imports always become a new project ID.
