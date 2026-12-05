import uuid
from pathlib import Path
from flask import current_app
from PIL import Image, UnidentifiedImageError
from werkzeug.utils import secure_filename


class UploadValidationError(ValueError):
    """Raised when an uploaded file fails security validation."""


def _allowed_ext(filename: str, allowed: set[str]) -> str:
    if "." not in filename:
        raise UploadValidationError("File must have a valid extension.")
    ext = filename.rsplit(".", 1)[1].lower()
    if ext not in allowed:
        raise UploadValidationError(f"Unsupported file type '.{ext}'. Allowed: {', '.join(sorted(allowed))}.")
    return ext


def save_validated_image(file_storage, subfolder: str = "donations", public: bool = True, max_bytes: int = 5 * 1024 * 1024) -> dict:
    """
    Validate an uploaded image strictly (extension + Pillow decode + size limit),
    strip EXIF metadata by re-encoding, and store under a random UUID filename.
    """
    if not file_storage or not file_storage.filename:
        raise UploadValidationError("No image file provided.")

    safe_orig = secure_filename(file_storage.filename)
    ext = _allowed_ext(safe_orig, current_app.config["ALLOWED_IMAGE_EXTENSIONS"])

    stream = file_storage.stream
    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(0)
    if size <= 0:
        raise UploadValidationError("Uploaded image is empty.")
    if size > max_bytes:
        raise UploadValidationError(f"Image exceeds maximum size of {max_bytes // (1024 * 1024)} MB.")

    try:
        with Image.open(stream) as img:
            img.verify()
        stream.seek(0)
        with Image.open(stream) as clean_img:
            if clean_img.mode in ("RGBA", "P") and ext in ("jpg", "jpeg"):
                clean_img = clean_img.convert("RGB")
            base_root = (
                Path(current_app.config["PUBLIC_UPLOAD_FOLDER"])
                if public
                else Path(current_app.config["PRIVATE_UPLOAD_FOLDER"])
            )
            target_dir = base_root / subfolder
            target_dir.mkdir(parents=True, exist_ok=True)
            filename = f"{uuid.uuid4().hex}.{ext}"
            dest = target_dir / filename

            save_format = "JPEG" if ext in ("jpg", "jpeg") else ext.upper()
            clean_img.save(dest, format=save_format, optimize=True)
    except (UnidentifiedImageError, OSError) as exc:
        raise UploadValidationError("File is not a valid, uncorrupted image.") from exc

    rel_path = f"{subfolder}/{filename}"
    return {
        "rel_path": rel_path,
        "abs_path": str(dest),
        "original_filename": safe_orig[:200],
        "mime_type": f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}",
        "file_size": dest.stat().st_size,
    }


def save_validated_document(file_storage, subfolder: str = "receiver_docs", max_bytes: int = 8 * 1024 * 1024) -> dict:
    """
    Validate an organization registration document (PDF or image) and store it
    in PRIVATE_UPLOAD_FOLDER so it is never publicly served.
    """
    if not file_storage or not file_storage.filename:
        raise UploadValidationError("No document provided.")

    safe_orig = secure_filename(file_storage.filename)
    ext = _allowed_ext(safe_orig, current_app.config["ALLOWED_DOC_EXTENSIONS"])

    stream = file_storage.stream
    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(0)
    if size <= 0:
        raise UploadValidationError("Uploaded document is empty.")
    if size > max_bytes:
        raise UploadValidationError(f"Document exceeds maximum size of {max_bytes // (1024 * 1024)} MB.")

    if ext == "pdf":
        header = stream.read(5)
        stream.seek(0)
        if header != b"%PDF-":
            raise UploadValidationError("Invalid PDF signature.")
        target_dir = Path(current_app.config["PRIVATE_UPLOAD_FOLDER"]) / subfolder
        target_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4().hex}.pdf"
        dest = target_dir / filename
        file_storage.save(dest)
        return {
            "rel_path": f"{subfolder}/{filename}",
            "abs_path": str(dest),
            "original_filename": safe_orig[:200],
            "mime_type": "application/pdf",
            "file_size": dest.stat().st_size,
        }

    return save_validated_image(file_storage, subfolder=subfolder, public=False, max_bytes=max_bytes)
