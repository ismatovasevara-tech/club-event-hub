"""Safe server-side image upload validation and storage."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB


def _detect_image_extension(header: bytes) -> str | None:
    """Validate image file signature from leading magic bytes."""
    if header.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return ".webp"
    return None


def save_uploaded_image(file_storage: Any, upload_root: str, subdir: str) -> str | None:
    """Validate and save an uploaded image into upload_root/subdir, returning its safe filename."""
    if file_storage is None:
        return None

    original_name = (getattr(file_storage, "filename", None) or "").strip()
    if not original_name:
        return None

    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Please upload an image in JPG, PNG, WebP, or GIF format.")

    data = file_storage.read(MAX_IMAGE_BYTES + 1)
    if not data:
        raise ValueError("The uploaded image file is empty.")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image file must be 5 MB or smaller.")

    detected_ext = _detect_image_extension(data[:16])
    if detected_ext is None:
        raise ValueError("The uploaded file does not appear to be a valid JPG, PNG, WebP, or GIF image.")

    target_dir = Path(upload_root) / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid.uuid4().hex}{detected_ext}"
    target_path = target_dir / safe_name
    target_path.write_bytes(data)
    return safe_name


def save_uploaded_images(
    file_storages: list[Any],
    upload_root: str,
    subdir: str,
    max_files: int = 8,
) -> list[str]:
    """Validate and save multiple uploaded images, rolling back on error."""
    non_empty = [
        f for f in (file_storages or [])
        if f is not None and (getattr(f, "filename", None) or "").strip()
    ]
    if len(non_empty) > max_files:
        raise ValueError(f"You can upload up to {max_files} photos per post.")

    saved: list[str] = []
    try:
        for file_storage in non_empty:
            filename = save_uploaded_image(file_storage, upload_root, subdir)
            if filename:
                saved.append(filename)
    except Exception:
        for name in saved:
            delete_uploaded_image(upload_root, subdir, name)
        raise
    return saved


def delete_uploaded_image(upload_root: str, subdir: str, filename: str | None) -> None:
    """Best-effort cleanup of an old uploaded image file."""
    if not filename:
        return
    # Restrict to single path segment.
    safe_name = Path(filename).name
    target = Path(upload_root) / subdir / safe_name
    try:
        if target.is_file():
            target.unlink()
    except OSError:
        pass
