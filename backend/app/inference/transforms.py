from typing import Literal

import torch
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator
from torchvision.transforms import v2
from torchvision.transforms.v2 import functional as F

Architecture = Literal["custom_cnn", "resnet50", "efficientnet_b0", "efficientnet_b4"]
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    resize: int = Field(ge=32, le=1024)
    crop: int = Field(ge=32, le=1024)
    interpolation: Literal["bilinear", "bicubic"]
    geometry: Literal["native", "pad"] = "native"
    mean: tuple[float, float, float] = IMAGENET_MEAN
    std: tuple[float, float, float] = IMAGENET_STD

    @model_validator(mode="after")
    def bounds(self):
        if self.resize < self.crop or not all(0 <= x <= 1 for x in self.mean):
            raise ValueError("Invalid geometry or channel means")
        if not all(0 < x <= 1 for x in self.std):
            raise ValueError("Invalid channel standard deviations")
        return self

    @property
    def mode(self):
        return v2.InterpolationMode(self.interpolation)


def spatial(image: Image.Image, recipe: Recipe) -> Image.Image:
    if recipe.geometry == "pad":
        factor = recipe.crop / max(image.size)
        width, height = (max(1, round(side * factor)) for side in image.size)
        resized = F.resize(image, [height, width], interpolation=recipe.mode, antialias=True)
        left = (recipe.crop - width) // 2
        top = (recipe.crop - height) // 2
        fill = tuple(round(channel * 255) for channel in recipe.mean)
        output = Image.new("RGB", (recipe.crop, recipe.crop), fill)
        output.paste(resized, (left, top))
        return output
    resized = F.resize(image, [recipe.resize], interpolation=recipe.mode, antialias=True)
    left = round((resized.width - recipe.crop) / 2)
    top = round((resized.height - recipe.crop) / 2)
    rectangle = (left, top, left + recipe.crop, top + recipe.crop)
    return resized.crop(rectangle)


def preprocess(image: Image.Image, recipe: Recipe) -> torch.Tensor:
    image = spatial(image, recipe)
    pixels = F.to_dtype(F.to_image(image), torch.float32, scale=True)
    return F.normalize(pixels, recipe.mean, recipe.std)
