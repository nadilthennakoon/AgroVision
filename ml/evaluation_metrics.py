"""Prediction and metric calculations shared by internal and external evaluation."""

from collections import defaultdict

import numpy as np
import torch
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)

from ml.notebook_data import LeafDataset, image_batches


@torch.inference_mode()
def predict_logits(model, recipe, root, rows, device):
    if not rows:
        raise ValueError("Evaluation requires at least one image")
    model.eval()
    batches = image_batches(LeafDataset(root, rows, recipe), batch_size=16)
    logits = torch.cat([model(images.to(device)).float().cpu() for images, _ in batches])
    if not torch.isfinite(logits).all():
        raise ValueError("Evaluation produced nonfinite logits")
    return logits.numpy()


def score_reliability(labels, probabilities, threshold):
    confidence = probabilities.max(axis=1)
    correct = probabilities.argmax(axis=1) == labels
    observed = probabilities[np.arange(len(labels)), labels]
    bins = []
    for index in range(10):
        lower = index / 10
        upper = (index + 1) / 10
        mask = (confidence >= lower) & (
            (confidence < upper) if index < 9 else (confidence <= upper)
        )
        if mask.any():
            bins.append(
                {
                    "lower": lower,
                    "upper": upper,
                    "count": int(mask.sum()),
                    "mean_score": float(confidence[mask].mean()),
                    "accuracy": float(correct[mask].mean()),
                }
            )
    coverage = []
    for cutoff in sorted({0.0, 0.25, 0.5, 0.75, 0.9, float(threshold)}):
        accepted = confidence >= cutoff
        coverage.append(
            {
                "threshold": cutoff,
                "coverage": float(accepted.mean()),
                "accuracy": float(correct[accepted].mean()) if accepted.any() else None,
            }
        )
    return {
        "nll": float(-np.log(np.clip(observed, 1e-15, 1)).mean()),
        "brier": float(np.mean(np.square(probabilities).sum(axis=1) - 2 * observed + 1)),
        "bins": bins,
        "coverage_curve": coverage,
    }


def classification_metrics(
    labels, probabilities, catalog: list[dict], threshold: float, active=None
) -> dict:
    predicted = probabilities.argmax(axis=1)
    class_ids = list(range(len(catalog)))
    active = sorted(set(labels.tolist())) if active is None else list(active)
    raw = confusion_matrix(labels, predicted, labels=class_ids)
    norm = np.divide(
        raw,
        raw.sum(axis=1, keepdims=True),
        out=np.zeros_like(raw, dtype=float),
        where=raw.sum(axis=1, keepdims=True) != 0,
    )
    aggregate = {"accuracy": float(accuracy_score(labels, predicted))}
    for average in ("macro", "weighted"):
        precision, recall, f1, _ = precision_recall_fscore_support(
            labels,
            predicted,
            labels=active,
            average=average,
            zero_division=0,
        )
        aggregate.update(
            {
                f"{average}_precision": float(precision),
                f"{average}_recall": float(recall),
                f"{average}_f1": float(f1),
            }
        )
    precision, recall, f1, support = precision_recall_fscore_support(
        labels,
        predicted,
        labels=class_ids,
        zero_division=0,
    )
    per_class = []
    valid_auc = []
    for entry in catalog:
        index = entry["class_id"]
        truth = labels == index
        auc = None
        if truth.any() and not truth.all():
            auc = float(roc_auc_score(truth, probabilities[:, index]))
            valid_auc.append(auc)
        per_class.append(
            {
                **entry,
                "precision": float(precision[index]),
                "recall": float(recall[index]),
                "f1": float(f1[index]),
                "support": int(support[index]),
                "auc_ovr": auc,
                "false_positives": int(raw[:, index].sum() - raw[index, index]),
                "false_negatives": int(raw[index].sum() - raw[index, index]),
            }
        )
    errors = [
        {"actual": first, "predicted": second, "count": int(raw[first, second])}
        for first in class_ids
        for second in class_ids
        if first != second and raw[first, second]
    ]
    errors.sort(key=lambda item: -item["count"])
    accepted = probabilities.max(axis=1) >= threshold
    return {
        "metrics": aggregate,
        "per_class": per_class,
        "confusion": raw.tolist(),
        "normalized_confusion": norm.tolist(),
        "samples": len(labels),
        "scored_classes": active,
        "mean_ovr_auc": float(np.mean(valid_auc)) if valid_auc else None,
        "ovr_classes": len(valid_auc),
        "most_frequent_errors": errors[:20],
        "uncertainty": {
            "threshold": threshold,
            "coverage": float(accepted.mean()),
            "retained_accuracy": float((labels[accepted] == predicted[accepted]).mean())
            if accepted.any()
            else None,
        },
        "reliability": score_reliability(labels, probabilities, threshold),
    }


def bootstrap(rows, labels, probabilities, classes, repeats=400):
    grouped = defaultdict(list)
    for index, row in enumerate(rows):
        grouped[row["group_id"]].append(index)
    by_class = defaultdict(list)
    for indices in grouped.values():
        by_class[int(labels[indices[0]])].append(indices)
    rng = np.random.default_rng(42)
    accuracy_values = []
    macro_values = []
    predictions = probabilities.argmax(axis=1)
    for _ in range(repeats):
        selected = [
            index
            for groups in by_class.values()
            for group in rng.integers(0, len(groups), len(groups))
            for index in groups[group]
        ]
        actual = labels[selected]
        predicted = predictions[selected]
        cm = np.bincount(actual * classes + predicted, minlength=classes**2).reshape(
            classes, classes
        )
        denom = cm.sum(axis=0) + cm.sum(axis=1)
        f1 = np.divide(2 * np.diag(cm), denom, out=np.zeros(classes), where=denom > 0)
        accuracy_values.append(float(np.trace(cm) / cm.sum()))
        macro_values.append(float(f1.mean()))
    return {
        "unit": "duplicate component",
        "stratified_by_class": True,
        "repeats": repeats,
        "accuracy_95": np.quantile(accuracy_values, [0.025, 0.975]).tolist(),
        "macro_f1_95": np.quantile(macro_values, [0.025, 0.975]).tolist(),
    }
