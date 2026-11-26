"""Photo validation, preparation (EXIF -> rotate -> crop -> resize) and the
guided floor projection (perspective homography onto a 768x768 texture)."""
from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_EXTENSIONS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MIN_SIDE = 64
MAX_PIXELS = 30_000_000
MAX_PREPARED_SIDE = 2560
MIN_CROP_PX = 32
FLOOR_TEXTURE_SIZE = 768
MIN_FLOOR_AREA = 0.01  # fraction of the image

# Pillow raises DecompressionBombError above 2x this, and we check the size
# from the header before decoding anything.
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class ImageError(Exception):
    def __init__(self, message: str, code: str = "invalid_image", status: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


@dataclass
class UploadInfo:
    ext: str
    format: str
    width: int
    height: int


def validate_upload(filename: str, data: bytes) -> UploadInfo:
    name = (filename or "").lower()
    ext = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise ImageError("Unsupported file type. Please upload a JPG, PNG or WebP photo.", "unsupported_type")
    if not data:
        raise ImageError("The file is empty.", "empty_file")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImageError("The photo is larger than 25 MB. Please export a smaller JPG.", "too_large", 413)
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt = im.format
            w, h = im.size
    except Image.DecompressionBombError as e:
        raise ImageError("The image has too many pixels (over 30 megapixels).", "too_many_pixels", 413) from e
    except (UnidentifiedImageError, OSError, ValueError) as e:
        raise ImageError("This file is not a readable image.", "not_an_image") from e
    expected = ALLOWED_EXTENSIONS[ext]
    if fmt != expected:
        raise ImageError(
            f"The file is named {ext} but contains {fmt or 'unknown'} data. Rename it to the correct "
            f"extension or re-export it.", "format_mismatch")
    if w * h > MAX_PIXELS:
        raise ImageError(f"The image is {w}x{h} ({w * h / 1e6:.0f} MP). The limit is 30 megapixels.",
                         "too_many_pixels", 413)
    if min(w, h) < MIN_SIDE:
        raise ImageError(f"The image is too small ({w}x{h}). Each side needs at least {MIN_SIDE} pixels.",
                         "too_small")
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()  # full decode: catches truncated data that verify() misses
    except Image.DecompressionBombError as e:
        raise ImageError("The image has too many pixels (over 30 megapixels).", "too_many_pixels", 413) from e
    except (OSError, ValueError, SyntaxError) as e:
        raise ImageError("The image is damaged or incomplete (truncated). Please re-export it.",
                         "truncated") from e
    return UploadInfo(ext=ext, format=fmt, width=w, height=h)


def _to_rgb(im: Image.Image) -> Image.Image:
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.getchannel("A"))
        return bg
    return im.convert("RGB")


_ROTATE = {0: None, 90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
           270: Image.Transpose.ROTATE_90}


def prepare_image(data: bytes, rotation: int = 0, crop: Sequence[float] = (0, 0, 1, 1)) -> Image.Image:
    """EXIF orientation, then clockwise rotation, then normalized crop, then
    limit the longest side. The browser preview applies the same order."""
    with Image.open(io.BytesIO(data)) as src:
        im = ImageOps.exif_transpose(src)
        im = _to_rgb(im)
    t = _ROTATE[rotation % 360]
    if t is not None:
        im = im.transpose(t)
    w, h = im.size
    left, top, right, bottom = crop
    box = (round(left * w), round(top * h), round(right * w), round(bottom * h))
    if box[2] - box[0] < MIN_CROP_PX or box[3] - box[1] < MIN_CROP_PX:
        raise ImageError(f"The cropped photo would be smaller than {MIN_CROP_PX} pixels on a side.",
                         "crop_too_small")
    im = im.crop(box)
    if max(im.size) > MAX_PREPARED_SIDE:
        im.thumbnail((MAX_PREPARED_SIDE, MAX_PREPARED_SIDE), Image.Resampling.LANCZOS)
    return im


# ------------------------------------------------------------ floor corners

def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _segments_intersect(p1, p2, p3, p4) -> bool:
    d1, d2 = _cross(p3, p4, p1), _cross(p3, p4, p2)
    d3, d4 = _cross(p1, p2, p3), _cross(p1, p2, p4)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


def validate_corners(corners: Optional[Sequence[Sequence[float]]]) -> list[tuple[float, float]]:
    """Corners are back-left, back-right, front-right, front-left, normalized
    to the prepared image (x right, y down)."""
    if corners is None or len(corners) != 4 or any(len(c) != 2 for c in corners):
        raise ImageError("Place all four floor corners.", "invalid_corners")
    pts = []
    for c in corners:
        x, y = float(c[0]), float(c[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ImageError("Floor corners must be finite numbers.", "invalid_corners")
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ImageError("Floor corners must lie inside the photo.", "invalid_corners")
        pts.append((x, y))
    if _segments_intersect(pts[0], pts[1], pts[2], pts[3]) or _segments_intersect(pts[1], pts[2], pts[3], pts[0]):
        raise ImageError("The floor outline crosses itself. Drag the corners so the lines don't cross.",
                         "invalid_corners")
    crosses = [_cross(pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]) for i in range(4)]
    if all(c < 0 for c in crosses):
        raise ImageError("The corners are mirrored. Order them 1 back-left, 2 back-right, 3 front-right, "
                         "4 front-left.", "invalid_corners")
    if not all(c > 0 for c in crosses):
        raise ImageError("The floor outline must be convex (no inward corners).", "invalid_corners")
    area = 0.5 * sum(pts[i][0] * pts[(i + 1) % 4][1] - pts[(i + 1) % 4][0] * pts[i][1] for i in range(4))
    if area < MIN_FLOOR_AREA:
        raise ImageError("The floor outline is too small. Spread the corners over the visible floor.",
                         "invalid_corners")
    return pts


def perspective_coeffs(dst_size: tuple[int, int], src_quad: Sequence[tuple[float, float]]) -> list[float]:
    """Inverse homography for Image.transform(PERSPECTIVE): maps output pixel
    (x, y) of a rectangle to input pixel (X, Y) of the photo quadrilateral.
    Output corners: (0,0)=back-left, (W,0)=back-right, (W,H)=front-right, (0,H)=front-left."""
    W, H = dst_size
    dst = [(0, 0), (W, 0), (W, H), (0, H)]
    A, b = [], []
    for (x, y), (X, Y) in zip(dst, src_quad):
        A.append([x, y, 1, 0, 0, 0, -x * X, -y * X]); b.append(X)
        A.append([0, 0, 0, x, y, 1, -x * Y, -y * Y]); b.append(Y)
    sol = np.linalg.solve(np.asarray(A, dtype=float), np.asarray(b, dtype=float))
    if not np.all(np.isfinite(sol)):
        raise ImageError("Could not compute the floor projection from these corners.", "invalid_corners")
    return sol.tolist()


def project_floor(im: Image.Image, corners_norm: Sequence[tuple[float, float]],
                  size: int = FLOOR_TEXTURE_SIZE) -> Image.Image:
    w, h = im.size
    quad = [(x * w, y * h) for x, y in corners_norm]
    coeffs = perspective_coeffs((size, size), quad)
    return im.transform((size, size), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC)


def sample_wall_color(im: Image.Image, corners_norm: Sequence[tuple[float, float]]) -> str:
    """Median colour of the photo band above the back floor edge, nudged
    toward a light neutral so the approximation stays a plausible finish."""
    w, h = im.size
    back_y = min(corners_norm[0][1], corners_norm[1][1])
    x0 = max(0, int(min(corners_norm[0][0], corners_norm[1][0]) * w))
    x1 = min(w, int(max(corners_norm[0][0], corners_norm[1][0]) * w))
    y0 = int(max(0.0, back_y - 0.35) * h)
    y1 = int(max(back_y - 0.02, 0.05) * h)
    if x1 - x0 < 4 or y1 - y0 < 4:
        x0, x1, y0, y1 = 0, w, int(0.05 * h), int(0.3 * h)
    region = np.asarray(im.crop((x0, y0, x1, max(y1, y0 + 1))).convert("RGB"), dtype=float).reshape(-1, 3)
    med = np.median(region, axis=0) if len(region) else np.array([225, 229, 226], dtype=float)
    mixed = 0.7 * med + 0.3 * np.array([232, 233, 230])
    r, g, b = (int(round(max(0, min(255, v)))) for v in mixed)
    return f"#{r:02x}{g:02x}{b:02x}"


def default_corners() -> list[list[float]]:
    return [[0.25, 0.55], [0.75, 0.55], [0.95, 0.95], [0.05, 0.95]]


def encode_jpeg(im: Image.Image, quality: int = 92) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def encode_png(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def thumbnail_png(im: Image.Image, size: int = 360) -> bytes:
    t = im.copy()
    t.thumbnail((size, size), Image.Resampling.LANCZOS)
    return encode_png(t)
