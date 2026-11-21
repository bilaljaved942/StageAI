"""Central settings: model names, sizes, and how ADE20K classes are grouped."""

# ---- Models (all free, downloaded from Hugging Face on first run) ----
SEGMENTATION_MODEL = "nvidia/segformer-b5-finetuned-ade-640-640"  # labels every pixel (150 ADE20K classes)
DEPTH_MODEL = "depth-anything/Depth-Anything-V2-Small-hf"  # how far each pixel is
CLIP_MODEL = "openai/clip-vit-large-patch14"  # matches image to text, for room-type suggestion

# SDXL works best around 1024px on the long side, so we analyse at that size too.
MAX_SIDE = 1024


def get_device() -> str:
    import torch  # imported here so the web API can use this config without loading PyTorch

    if torch.backends.mps.is_available():
        return "mps"  # Apple Silicon GPU
    if torch.cuda.is_available():
        return "cuda"
    return "cpu"


# ---- ADE20K class groups ----
# Floor: where furniture stands. Painting allowed.
FLOOR_CLASSES = {"floor", "rug"}

# Walls: only the lower part (just above the floor) may be painted (sofa backs, headboards, art).
WALL_CLASSES = {"wall"}

# Structure: must never change. Paint-back + QC protect these.
STRUCTURE_CLASSES = {
    "ceiling", "windowpane", "door", "screen door", "blind", "curtain",
    "column", "stairs", "stairway", "step", "railing", "bannister",
    "fireplace", "radiator", "light", "chandelier", "sconce", "fan",
    # things seen through windows
    "sky", "tree", "building", "house", "skyscraper", "grass", "plant", "mountain", "hill",
}

# Built-in fixtures: fixed parts of kitchens/bathrooms. Never paint, and a strong room-type hint.
KITCHEN_FIXTURES = {
    "cabinet", "counter", "countertop", "kitchen island", "stove", "oven",
    "refrigerator", "dishwasher", "microwave", "hood", "sink",
}
BATHROOM_FIXTURES = {"toilet", "bathtub", "shower", "towel"}
# Fixtures only one room type has. Sinks, cabinets and counters appear in both
# (a bathroom vanity is a cabinet + sink), so they can't decide the room on their own.
KITCHEN_ONLY = {"stove", "oven", "refrigerator", "dishwasher", "microwave", "hood", "kitchen island"}
BATHROOM_ONLY = {"toilet", "bathtub", "shower"}

# Overlay colours (BGR for OpenCV) for the visual check.
GROUP_COLORS = {
    "floor": (60, 120, 200),      # brown-orange
    "wall": (200, 140, 60),       # blue
    "structure": (40, 220, 240),  # yellow
    "fixture": (180, 60, 200),    # purple
    "other": (130, 130, 130),     # grey
}

# ---- Room types (CLIP suggestion; the user confirms) ----
ROOM_TYPES = ["living room", "bedroom", "dining room", "home office", "kitchen", "bathroom"]
# Empty versions of these look alike, so CLIP's pick is only a suggestion.
AMBIGUOUS_ROOM_TYPES = {"living room", "bedroom", "dining room", "home office"}

# ---- Mask settings ----
WALL_BAND_RATIO = 0.30   # how high above the floor line (as share of image height) furniture may reach
PROTECT_MARGIN_PX = 6    # keep a small safe gap around windows/doors
