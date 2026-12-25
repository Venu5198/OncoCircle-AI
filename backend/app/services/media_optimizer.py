"""Image optimization & PHI EXIF-stripping pipeline (auto-converts JPEG/PNG uploads to WebP)."""

from __future__ import annotations

import io
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_CONVERTIBLE_MIMES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}


def optimize_image_to_webp(
    raw_bytes: bytes,
    mime_type: str,
    *,
    max_dim: int = 1600,
    quality: int = 84,
) -> tuple[bytes, str, str]:
    """Strip EXIF/GPS metadata, downscale oversized dimensions, and encode as compact WebP.

    Returns (output_bytes, output_mime, output_ext). Falls back to original bytes for
    non-image files, animated images, or if Pillow cannot decode the buffer.
    """
    clean_mime = (mime_type or "").split(";")[0].strip().lower()
    if clean_mime not in _CONVERTIBLE_MIMES or not raw_bytes:
        return raw_bytes, clean_mime, ""

    try:
        from PIL import Image, ImageOps
    except Exception:
        return raw_bytes, clean_mime, ""

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            # Preserve animated WebP frames as-is
            if getattr(img, "is_animated", False) and getattr(img, "n_frames", 1) > 1:
                return raw_bytes, clean_mime, Path(f"x.{clean_mime.split('/')[-1]}").suffix

            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")

            if max(img.width, img.height) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            out = io.BytesIO()
            img.save(out, format="WEBP", quality=quality, method=4)
            webp_bytes = out.getvalue()

            # Keep compressed WebP if smaller or if EXIF stripping / PNG conversion occurred
            if webp_bytes and (clean_mime != "image/webp" or len(webp_bytes) <= len(raw_bytes)):
                return webp_bytes, "image/webp", ".webp"
            return raw_bytes, clean_mime, ".webp" if clean_mime == "image/webp" else ""
    except Exception as exc:
        logger.debug("WebP optimization skipped (%s): %s", clean_mime, exc)
        return raw_bytes, clean_mime, ""
