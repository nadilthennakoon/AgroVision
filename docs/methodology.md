# Dataset and evaluation methodology

## Provenance

- PlantVillage RGB uses the author-published Hugging Face snapshot `9e97599868962bd0079b8db4b7f1efa9185fa1e7`. The archive SHA-256 is pinned in the source lock. The original distribution publishes 80/20 color lists, which the inventory retains as provenance. AgroVision produces its own approximately 70/15/15 split. The dataset is declared CC BY-SA 3.0 and the original release addresses trained algorithms. [PlantVillage release](https://huggingface.co/datasets/mohanty/PlantVillage) · [Original release paper](https://arxiv.org/pdf/1511.08060)
- Cropped-PlantDoc uses the classification repository at commit `5467f6012d78d1c446145d5f582da6096f852ae8`. It is a web-sourced collection with a declared CC BY 4.0 dataset license. Keep source images and diagnostic examples private. Review attribution and publication terms before distributing weights or imagery. [Cropped-PlantDoc](https://github.com/pratikkayal/PlantDoc-Dataset)

## Integrity and split

The inventory decodes each file, reconciles the author-provided color lists, and records source labels, dimensions, image format, content hashes, and available leaf identifiers. A Windows-safe PlantDoc filename retains its original path in metadata. EDA plots report class imbalance, geometry, and sampled RGB and intensity distributions.

Connected components use physical-leaf IDs, byte and decoded-pixel equality, and near-duplicate evidence. The first data review found that a perceptual hash alone incorrectly joined some leaves with similar silhouettes. The final default requires both pHash distance at most 4 and a 128-bit gradient-hash distance at most 8, with aspect ratios within 10%. Cross-label components are excluded and exact-pixel duplicates keep one representative. All members of a component go to the same partition. The audit includes a sample of accepted and borderline candidates. The grouping still has partial leaf-ID coverage and can miss transformed copies.

## Model selection and testing

- Custom CNN, ResNet50, and EfficientNet-B0 share the grouped split and direct PyTorch loop. Compare classifier-only, partial, and full transfer learning. EfficientNet-B4 uses a 380-pixel crop and is opt-in on CUDA hardware.
- Measure augmentation, crop geometry, and class weighting on validation. Optuna maximizes macro F1 under a fixed trial budget. Repeat promising settings across multiple seeds if compute permits. The default selection ranks complete runs on the same split by validation macro F1, then by accuracy and checkpoint size.
- Freeze the candidate, normalization, score temperature, and uncertainty threshold before scoring a held-out dataset. Report macro and weighted classification metrics, support by class, confusion, errors, score reliability, and cluster-resampled confidence intervals. A multiclass one-vs-rest AUC requires examples both inside and outside the target class.
- PlantDoc uses the eligible union of the original folders after conservative label review and dataset overlap checks. Its classifier retains the full PlantVillage output catalog. Predictions outside the mapped subset count as errors. Its comparison slice uses the same ground-truth classes from PlantVillage’s locked test set.
- Explainability uses Grad-CAM with spatially aligned overlays, plus a border-masking sensitivity probe. This probe can change leaf and background pixels. The images show where the model responds and support error investigation.

## Deployment

The release binds weights, preprocessing, confidence policy, ordered classes, source revision, split digest, MLflow run ID, and report lineage. FastAPI verifies the bundle and loads the model once on CPU. The browser stores up to 200 prediction records locally and discards image data after use. Application data never enters the training pipeline.
