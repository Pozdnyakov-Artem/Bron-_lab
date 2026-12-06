from hashlib import sha256
from io import BytesIO

from PIL import Image, ImageOps

from .errors import LabError

MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_PHOTO_PIXELS = 20_000_000
FORMATS = ("JPEG", "PNG", "WEBP")


def normalize_photo(upload):
    source = upload.stream.read(MAX_PHOTO_BYTES + 1)
    if len(source) > MAX_PHOTO_BYTES:
        raise LabError("PHOTO_TOO_LARGE", "Фотография должна быть не больше 5 МБ", 413)
    try:
        with Image.open(BytesIO(source), formats=FORMATS) as image:
            if image.width * image.height > MAX_PHOTO_PIXELS:
                raise LabError("INVALID_PHOTO", "Уменьшите разрешение фотографии до 20 мегапикселей")
            if getattr(image, "is_animated", False):
                raise LabError("INVALID_PHOTO", "Загрузите фотографию без анимации")
            image.thumbnail((1200, 1200))
            oriented = ImageOps.exif_transpose(image)
            rgba = oriented.convert("RGBA")
            clean = Image.new("RGB", rgba.size, "white")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            output = BytesIO()
            clean.save(output, format="JPEG", quality=83, optimize=True)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise LabError("INVALID_PHOTO", "Откройте и пересохраните фотографию в формате JPG, PNG или WebP") from None
    content = output.getvalue()
    return sha256(content).hexdigest()[:20], content
