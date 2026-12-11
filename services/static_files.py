"""Resolve public files without allowing paths to escape their owned roots."""
from pathlib import Path


def _within(root: Path, target: Path):
    root = root.resolve()
    target = target.resolve()
    try:
        target.relative_to(root)
        return target
    except ValueError:
        return None


def resolve_static_file(path, public_dir, uploads_dir, videos_dir):
    """Return a readable file or None; React routes receive the SPA shell."""
    public_dir, uploads_dir, videos_dir = map(Path, (public_dir, uploads_dir, videos_dir))
    if path in ("/react", "/react/"):
        target = public_dir / "react" / "index.html"
    elif path.startswith("/data/uploads/"):
        target = uploads_dir / Path(path).name
        target = _within(uploads_dir, target)
    elif path.startswith("/data/videos/"):
        target = videos_dir / Path(path).name
        target = _within(videos_dir, target)
    else:
        target = _within(public_dir, public_dir / path.lstrip("/"))
    if target and target.is_file():
        return target
    # Only client-side routes fall back to the SPA shell.  A missing bundle,
    # stylesheet, image, or other dotted asset must stay a 404; otherwise the
    # browser can cache index.html as JavaScript for a year.
    if path.startswith("/react/") and not Path(path).suffix:
        fallback = public_dir / "react" / "index.html"
        return fallback if fallback.is_file() else None
    return None


def cache_control(path, target):
    if path.startswith("/react/assets/") and target.suffix != ".html":
        return "public, max-age=31536000, immutable"
    if target.suffix in (".html", ".js", ".css"):
        return "no-store"
    return "public, max-age=3600"
