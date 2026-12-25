"""Pinned dataset acquisition, image auditing, and the shared duplicate index."""

import hashlib
import json
import os
import random
import re
import shutil
import stat
import tarfile
import tempfile
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.request import Request, urlopen

import cv2
import numpy as np
from PIL import Image

from backend.app.inference.images import ImageError, load_rgb


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(value: Any) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path: Path, data: Any) -> None:
    content = json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n"
    write_bytes(path, content.encode())


def read_rows(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def write_rows(path: Path, rows: Iterable[dict]) -> None:
    content = "".join(json.dumps(row, sort_keys=True, allow_nan=False) + "\n" for row in rows)
    write_bytes(path, content.encode())


def within(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Path lies outside its root: {relative}")
    return path


SOURCE_LOCK = {
    "plantvillage": {
        "repository": "mohanty/PlantVillage",
        "revision": "9e97599868962bd0079b8db4b7f1efa9185fa1e7",
        "source": "https://huggingface.co/datasets/mohanty/PlantVillage",
        "license": "CC BY-SA 3.0",
        "files": {
            "data.zip": "fba30c6a7965e49be94b47a62f8aff6cfb1c35c27f475f22092b56db41745e84",
            "leaf_grouping/leaf-map.json": "3b4b253683c6911744959a3870a92509b1faa1ee34e9f8585e21d0fe6337a25b",
            "splits/color_train.txt": "c43e0205b321d1c929116f5df1842348ac1e5c4861306e081416785d3c439dbd",
            "splits/color_test.txt": "7a7257dcb5f9456feae6ae81248d29c28f45dc4cd41a00c13a5c5c198c5f2f8b",
        },
    },
    "plantdoc": {
        "repository": "pratikkayal/PlantDoc-Dataset",
        "revision": "5467f6012d78d1c446145d5f582da6096f852ae8",
        "source": "https://github.com/pratikkayal/PlantDoc-Dataset",
        "license": "CC BY 4.0",
    },
}


def _color_parts(name: str) -> tuple[str, ...] | None:
    parts = PurePosixPath(name).parts
    for index in range(len(parts) - 1):
        if parts[index : index + 2] == ("raw", "color"):
            tail = parts[index + 2 :]
            if len(tail) == 2 and tail[0] not in {".", ".."} and tail[1] not in {".", ".."}:
                return tail
    return None


def _extract_color(archive: Path, target: Path) -> None:
    with zipfile.ZipFile(archive) as source:
        for member in source.infolist():
            parts = _color_parts(member.filename)
            if parts is None or member.is_dir():
                continue
            if stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError("Unexpected symlink in PlantVillage archive")
            path = within(target, "/".join(parts))
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.open(member) as incoming, path.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)


def _extract_plantdoc(archive: Path, target: Path) -> None:
    filenames = {}
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            parts = PurePosixPath(member.name).parts
            if len(parts) != 4 or parts[1] not in {"train", "test"} or not member.isfile():
                continue
            original = "/".join(parts[1:])
            filename = PurePosixPath(parts[-1])
            stem = re.sub(r"[^A-Za-z0-9._-]", "_", filename.stem)[:90]
            suffix = re.sub(r"[^A-Za-z0-9.]", "", filename.suffix.lower())
            relative = "/".join((*parts[1:3], f"{stem}-{digest(original)[:12]}{suffix}"))
            path = within(target, relative)
            filenames[relative] = original
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(member) as incoming, path.open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
    write_json(target.parent / "original-filenames.json", filenames)


def acquire(name: str, state: Path) -> Path:
    """Reuse a local pinned dataset or download and extract it once."""
    spec = SOURCE_LOCK[name]
    revision = spec["revision"]
    target = (state / "datasets" / name / revision).resolve()
    if (target / "source.json").is_file() and (target / "images").is_dir():
        return target

    cache = state / "downloads" / name / revision
    cache.mkdir(parents=True, exist_ok=True)
    if name == "plantvillage":
        from huggingface_hub import hf_hub_download

        files = {}
        for relative, expected in spec["files"].items():
            path = cache / relative
            if not path.exists():
                path = Path(
                    hf_hub_download(
                        spec["repository"],
                        relative,
                        repo_type="dataset",
                        revision=revision,
                        local_dir=cache,
                    )
                )
            if expected and sha256(path) != expected:
                raise ValueError(f"Checksum mismatch for {path.name}")
            files[relative] = path
        archive = files["data.zip"]
    else:
        archive = cache / "release.tar.gz"
        if not archive.exists():
            url = f"https://codeload.github.com/{spec['repository']}/tar.gz/{revision}"
            partial = archive.with_suffix(".partial")
            try:
                request = Request(url, headers={"User-Agent": "AgroVision/0.1"})
                with urlopen(request, timeout=90) as incoming, partial.open("wb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                partial.replace(archive)
            finally:
                partial.unlink(missing_ok=True)
        if sha256(archive) != "9cfc8e56b0655e1e66a28c69f0f2d4a157117ffbbe8fb1dd035da7ea7fdc33b2":
            raise ValueError("PlantDoc archive checksum mismatch")
        files = {"release.tar.gz": archive}

    checksums = {
        key: {"sha256": sha256(path), "bytes": path.stat().st_size} for key, path in files.items()
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="extract-") as temporary:
        staging = Path(temporary) / "dataset"
        images = staging / "images"
        images.mkdir(parents=True)
        if name == "plantvillage":
            _extract_color(archive, images)
            for key, path in files.items():
                if key != "data.zip":
                    shutil.copyfile(path, staging / Path(key).name)
        else:
            _extract_plantdoc(archive, images)
        if not any(path.is_file() for path in images.rglob("*")):
            raise ValueError("Archive contained no files in the expected image structure")
        write_json(
            staging / "source.json",
            {
                **spec,
                "dataset": name,
                "retrieved_at": datetime.now(UTC).isoformat(),
                "files": checksums,
            },
        )
        staging.replace(target)
    return target


def original_color_path(line: str) -> str:
    parts = _color_parts(line.strip())
    if parts is None:
        raise ValueError(f"Unrecognized official color path: {line!r}")
    return "/".join(parts)


EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def leaf_id(path: Path, label: str, mapping: dict) -> str | None:
    key = path.stem.replace("_final_masked", "").rsplit("___", 1)[-1]
    key = key.lower().split("copy", 1)[0].strip()
    matches = {value for value in mapping.get(key, []) if value.split(":::")[0] == label}
    if len(matches) == 1:
        return matches.pop()
    return None


def perceptual_hash(image: Image.Image) -> str:
    compact = np.asarray(image.convert("L").resize((32, 32), Image.Resampling.LANCZOS))
    coefficients = cv2.dct(compact.astype(np.float32))[:8, :8].flatten()
    bits = coefficients > np.median(coefficients[1:])
    bits[0] = False
    return np.packbits(bits).tobytes().hex()


def gradient_hash(image: Image.Image) -> str:
    pixels = np.asarray(image.convert("L").resize((9, 9), Image.Resampling.LANCZOS))
    horizontal = pixels[:8, 1:] > pixels[:8, :-1]
    vertical = pixels[1:, :8] > pixels[:-1, :8]
    return np.packbits(np.concatenate((horizontal.ravel(), vertical.ravel()))).tobytes().hex()


def inspect_one(root: Path, entry: tuple[str, str, str | None, str | None]) -> dict:
    relative, label, partition, physical = entry
    path = root / relative
    row = {
        "id": digest(relative)[:20],
        "path": relative,
        "label": label,
        "source_split": partition,
        "leaf_id": physical,
    }
    if not path.is_file():
        return {**row, "status": "missing"}
    try:
        rgb = load_rgb(path)
        with Image.open(path) as image:
            image_format = image.format
        header = f"{rgb.width}x{rgb.height}:".encode()
        pixel_hash = hashlib.sha256(header + rgb.tobytes()).hexdigest()
        small = np.asarray(rgb.resize((32, 32), Image.Resampling.BOX))
        return {
            **row,
            "status": "valid",
            "width": rgb.width,
            "height": rgb.height,
            "format": image_format,
            "bytes": path.stat().st_size,
            "sha256": sha256(path),
            "pixels": pixel_hash,
            "phash": perceptual_hash(rgb),
            "dhash": gradient_hash(rgb),
            "rgb_mean": small.reshape(-1, 3).mean(axis=0).round(4).tolist(),
        }
    except (ImageError, OSError, ValueError, SyntaxError) as exc:
        return {**row, "status": "corrupt", "reason": str(exc)}


def inventory(dataset: Path, output: Path, workers: int) -> dict:
    source = read_json(dataset / "source.json")
    root = dataset / "images"
    primary = source["dataset"] == "plantvillage"
    paths = {}
    leaf_map = read_json(dataset / "leaf-map.json") if primary else {}
    if primary:
        for split in ("train", "test"):
            official = (dataset / f"color_{split}.txt").read_text(encoding="utf-8-sig")
            for line in official.splitlines():
                if not line.strip():
                    continue
                relative = original_color_path(line)
                if relative in paths:
                    raise ValueError(f"Repeated path in official color lists: {relative}")
                paths[relative] = split

    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in EXTENSIONS:
            relative = path.relative_to(root).as_posix()
            parts = Path(relative).parts
            if (primary and len(parts) == 2 and "___" in parts[0]) or (
                not primary and len(parts) == 3 and parts[0] in {"train", "test"}
            ):
                paths.setdefault(relative, None if primary else parts[0])

    entries = []
    for relative, split in sorted(paths.items()):
        path = Path(relative)
        label = path.parent.name
        entries.append((relative, label, split, leaf_id(path, label, leaf_map)))
    if not entries:
        raise ValueError("No image paths discovered")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(partial(inspect_one, root), entries))
    if not primary and (dataset / "original-filenames.json").exists():
        filenames = read_json(dataset / "original-filenames.json")
        for row in rows:
            row["original_path"] = filenames.get(row["path"], row["path"])
    valid = [row for row in rows if row["status"] == "valid"]
    if not valid:
        raise ValueError("No valid images discovered")
    write_rows(output / "inventory.jsonl", rows)
    rng = random.Random(42)
    pixel_counts = np.zeros((3, 256), dtype=np.int64)
    intensity = np.zeros(256, dtype=np.int64)
    sample = rng.sample(valid, min(1600, len(valid)))
    for record in sample:
        image = load_rgb(root / record["path"]).resize((64, 64), Image.Resampling.BOX)
        rgb = np.asarray(image)
        for channel in range(3):
            pixel_counts[channel] += np.bincount(rgb[..., channel].ravel(), minlength=256)
        intensity += np.bincount(np.asarray(image.convert("L")).ravel(), minlength=256)
    summary = {
        "dataset": source,
        "inventory_id": sha256(output / "inventory.jsonl"),
        "total": len(rows),
        "status": dict(Counter(row["status"] for row in rows)),
        "labels": dict(Counter(row["label"] for row in valid)),
        "formats": dict(Counter(row["format"] for row in valid)),
        "dimensions": dict(Counter(f"{row['width']}x{row['height']}" for row in valid)),
        "source_partitions": dict(Counter(row["source_split"] or "unlisted" for row in valid)),
        "exact_byte_duplicate_rows": len(valid) - len({row["sha256"] for row in valid}),
        "exact_pixel_duplicate_rows": len(valid) - len({row["pixels"] for row in valid}),
        "leaf_ids_found": sum(row["leaf_id"] is not None for row in valid),
        "pixel_histogram": pixel_counts.tolist(),
        "intensity_histogram": intensity.tolist(),
        "pixel_sample_size": len(sample),
        "pixel_sample_resolution": [64, 64],
    }
    write_json(output / "audit.json", summary)
    return summary


class Components:
    def __init__(self, count: int):
        self.parent = list(range(count))
        self.size = [1] * count

    def root(self, node: int) -> int:
        while node != self.parent[node]:
            self.parent[node] = self.parent[self.parent[node]]
            node = self.parent[node]
        return node

    def join(self, first: int, second: int) -> None:
        first, second = self.root(first), self.root(second)
        if first == second:
            return
        if self.size[first] < self.size[second]:
            first, second = second, first
        self.parent[second] = first
        self.size[first] += self.size[second]


class NearIndex:
    """Index disjoint hash blocks. Any pair within the radius shares a block."""

    def __init__(self, radius: int = 4, aspect_tolerance: float = 0.10, gradient_radius: int = 8):
        self.radius = radius
        self.aspect_tolerance = aspect_tolerance
        self.gradient_radius = gradient_radius
        self.blocks = radius + 1
        self.lookup: dict[tuple[int, int], list[int]] = defaultdict(list)
        self.entries: list[tuple[int, int, float]] = []

    def _keys(self, value: int) -> Iterator[tuple[int, int]]:
        for block in range(self.blocks):
            start = block * 64 // self.blocks
            width = (block + 1) * 64 // self.blocks - start
            yield block, (value >> start) & ((1 << width) - 1)

    def add(self, row: dict) -> None:
        value = int(row["phash"], 16)
        index = len(self.entries)
        self.entries.append((value, int(row["dhash"], 16), row["width"] / row["height"]))
        for key in self._keys(value):
            self.lookup[key].append(index)

    def matches(self, row: dict, *, radius: int | None = None) -> Iterator[tuple[int, int]]:
        maximum = self.radius if radius is None else radius
        value = int(row["phash"], 16)
        gradient = int(row["dhash"], 16)
        ratio = row["width"] / row["height"]
        candidates = set()
        for key in self._keys(value):
            candidates.update(self.lookup.get(key, ()))
        for index in sorted(candidates):
            other, other_gradient, other_ratio = self.entries[index]
            distance = (other ^ value).bit_count()
            if (
                distance <= maximum
                and (gradient ^ other_gradient).bit_count() <= self.gradient_radius
                and max(ratio, other_ratio) <= min(ratio, other_ratio) * (1 + self.aspect_tolerance)
            ):
                yield index, distance
