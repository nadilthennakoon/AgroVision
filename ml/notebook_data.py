"""Data loading and transforms shared by the experiment notebooks."""

import random
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, Dataset
from torchvision.transforms import v2

from backend.app.inference.images import load_rgb
from backend.app.inference.transforms import Recipe, preprocess
from ml.dataset_sources import read_json, read_rows, sha256

PARTITIONS = ("train", "validation", "test")


def plantvillage(state):
    prepared = state / "prepared" / "plantvillage"
    split = read_json(prepared / "split.json")
    catalog_path = prepared / "classes.json"
    if sha256(catalog_path) != split["class_catalog_sha256"]:
        raise ValueError("Class mapping changed. Check the prepared split from notebook 02.")
    images = (
        state / "datasets" / "plantvillage" / split["dataset"]["revision"] / "images"
    ).resolve()
    if not images.is_dir():
        raise FileNotFoundError(f"Run notebook 01 to get the PlantVillage images: {images}")
    return images, prepared, split, read_json(catalog_path)


def partition(prepared, split, name):
    path = prepared / f"{name}.jsonl"
    if sha256(path) != split["manifest_sha256"][name]:
        raise ValueError(f"{name} manifest changed. Check the prepared split from notebook 02.")
    return list(read_rows(path))


class LeafDataset(Dataset):
    """Read one RGB image and return its tensor and integer class ID."""

    def __init__(self, root: Path, rows, recipe: Recipe, transform=None):
        self.root = root
        self.rows = rows
        self.recipe = recipe
        self.transform = transform

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        row = self.rows[index]
        image = load_rgb(self.root / row["path"])
        pixels = self.transform(image) if self.transform else preprocess(image, self.recipe)
        return pixels, row["class_id"]


def training_transform(recipe):
    return v2.Compose(
        [
            v2.RandomResizedCrop(recipe.crop, scale=(0.8, 1.0), interpolation=recipe.mode),
            v2.RandomHorizontalFlip(p=0.5),
            v2.RandomRotation(15, interpolation=v2.InterpolationMode.BILINEAR),
            v2.ColorJitter(brightness=0.15, contrast=0.15, saturation=0.15, hue=0.03),
            v2.ToImage(),
            v2.ToDtype(torch.float32, scale=True),
            v2.Normalize(recipe.mean, recipe.std),
        ]
    )


def seed_everything(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True


def image_batches(dataset, batch_size, *, shuffle=False, seed=42):
    # A single process works in Windows and Colab notebook kernels.
    generator = torch.Generator().manual_seed(seed)
    return DataLoader(dataset, batch_size=batch_size, shuffle=shuffle, generator=generator)


def choose_rows(rows, per_class, seed):
    """Use a reproducible, class-balanced subset for a quick run."""
    if per_class is None:
        return rows
    by_class = {}
    for row in rows:
        by_class.setdefault(row["class_id"], []).append(row)
    rng = random.Random(seed)
    return [
        row for group in by_class.values() for row in rng.sample(group, min(per_class, len(group)))
    ]


def model_recipe(architecture, input_size=None, geometry="native"):
    sizes = {
        "custom_cnn": (232, 224),
        "resnet50": (232, 224),
        "efficientnet_b0": (256, 224),
        "efficientnet_b4": (384, 380),
    }
    resize, crop = sizes[architecture]
    if input_size is not None:
        resize, crop = round(input_size * resize / crop), input_size
    interpolation = "bicubic" if architecture.startswith("efficientnet") else "bilinear"
    return Recipe(resize=resize, crop=crop, interpolation=interpolation, geometry=geometry)
