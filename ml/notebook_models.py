"""Initialize a training model with the same classifier layout used by FastAPI."""

from torch import nn
from torchvision import models

from backend.app.inference.models import build_model

PRETRAINED_WEIGHTS = {
    "resnet50": models.ResNet50_Weights.DEFAULT,
    "efficientnet_b0": models.EfficientNet_B0_Weights.DEFAULT,
    "efficientnet_b4": models.EfficientNet_B4_Weights.DEFAULT,
}


def initialize_model(architecture, class_count, dropout, channels, weights=None, tune="full"):
    if tune not in {"head", "partial", "full"}:
        raise ValueError("Choose head, partial, or full fine-tuning")
    if architecture == "custom_cnn" and (weights is not None or tune != "full"):
        raise ValueError("Train the custom CNN from scratch with tune='full'")

    if weights is None:
        model = build_model(architecture, class_count, dropout=dropout, channels=channels)
    else:
        model = getattr(models, architecture)(weights=weights)
        if architecture == "resnet50":
            model.fc = nn.Sequential(
                nn.Dropout(dropout), nn.Linear(model.fc.in_features, class_count)
            )
        else:
            model.classifier = nn.Sequential(
                nn.Dropout(dropout), nn.Linear(model.classifier[-1].in_features, class_count)
            )

    if tune != "full":
        model.requires_grad_(False)
        head = model.fc if architecture == "resnet50" else model.classifier
        head.requires_grad_(True)
        if tune == "partial":
            final_stage = model.layer4 if architecture == "resnet50" else model.features[-2:]
            final_stage.requires_grad_(True)
    return model


def freeze_batchnorm_statistics(model):
    # Frozen layers also keep their ImageNet running means and variances.
    for layer in model.modules():
        if isinstance(layer, nn.BatchNorm2d) and not layer.weight.requires_grad:
            layer.eval()
