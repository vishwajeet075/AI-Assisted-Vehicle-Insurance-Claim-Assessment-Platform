from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageOps


def compute_image_dhash(image_bytes: bytes, hash_size: int = 8) -> str | None:
    """Compute a 64-bit difference hash (dHash) hex string for near-duplicate detection."""
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            oriented = ImageOps.exif_transpose(img).convert("L")
            resized = oriented.resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
            get_pixels = getattr(resized, "get_flattened_data", resized.getdata)
            pixels = list(get_pixels())
    except Exception:
        return None

    bits = 0
    for row in range(hash_size):
        row_start = row * (hash_size + 1)
        for col in range(hash_size):
            left = pixels[row_start + col]
            right = pixels[row_start + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return f"{bits:0{(hash_size * hash_size) // 4}x}"


def dhash_hamming_distance(first_hex: str, second_hex: str) -> int:
    if len(first_hex) != len(second_hex):
        return 64
    return (int(first_hex, 16) ^ int(second_hex, 16)).bit_count()
