from collections.abc import Iterable

from torch import nn
from torchvision import models

from .transforms import Architecture


class CropCNN(nn.Module):
    def __init__(self, classes: int, channels: Iterable[int], dropout: float):
        super().__init__()
        stages = []
        previous = 3
        for current in channels:
            stages.append(nn.Sequential(
                nn.Conv2d(previous, current, kernel_size=3, padding=1, bias=False),
                nn.BatchNorm2d(current), nn.ReLU(inplace=False), nn.MaxPool2d(2),
            ))
            previous = current
        self.features = nn.Sequential(*stages)
        self.pool = nn.AdaptiveAvgPool2d(1)
        self.classifier = nn.Sequential(nn.Dropout(dropout), nn.Linear(previous, classes))

    def forward(self, inputs):
        return self.classifier(self.pool(self.features(inputs)).flatten(1))


def build_model(
    architecture: Architecture, classes: int, *,
    dropout: float = 0.25, channels: Iterable[int] = (32, 64, 128, 256),
) -> nn.Module:
    if architecture == "custom_cnn":
        return CropCNN(classes, channels, dropout)
    if architecture == "resnet50":
        model = models.resnet50(weights=None)
        model.fc = nn.Sequential(nn.Dropout(dropout), nn.Linear(model.fc.in_features, classes))
        return model
    if architecture == "efficientnet_b0":
        model = models.efficientnet_b0(weights=None)
    elif architecture == "efficientnet_b4":
        model = models.efficientnet_b4(weights=None)
    else:
        raise ValueError(f"Unknown architecture: {architecture}")
    model.classifier = nn.Sequential(
        nn.Dropout(dropout), nn.Linear(model.classifier[-1].in_features, classes),
    )
    return model
