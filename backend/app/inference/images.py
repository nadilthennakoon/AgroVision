from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

UPLOAD_BYTES = 8 * 1024 * 1024
REQUEST_BYTES = 9 * 1024 * 1024
FORMATS = {"JPEG", "PNG", "WEBP"}


class ImageError(ValueError):
    def __init__(self, code: str, detail: str, status: int = 422):
        super().__init__(detail)
        self.code = code
        self.status = status


def load_rgb(source: Path | bytes, *, upload: bool = False) -> Image.Image:
    if upload and isinstance(source, bytes) and len(source) > UPLOAD_BYTES:
        raise ImageError("upload_too_large", "Use an image of 8 MiB or less.", 413)
    try:
        with Image.open(BytesIO(source) if isinstance(source, bytes) else source) as image:
            if upload:
                if image.format not in FORMATS or getattr(image, "is_animated", False):
                    raise ImageError("unsupported_format", "Use a still JPEG, PNG, or WebP image.", 415)
                width, height = image.size
                if max(width, height) > 8192 or width * height > 20_000_000:
                    raise ImageError("image_too_large", "Use an image within the pixel limits.", 413)
                if min(width, height) < 32:
                    raise ImageError("invalid_dimensions", "Both image sides must be at least 32 pixels.")
            return ImageOps.exif_transpose(image).convert("RGB")
    except Image.DecompressionBombError as exc:
        raise ImageError("image_too_large", "Use an image within the pixel limits.", 413) from exc
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ImageError("invalid_image", "The image could not be decoded.") from exc
