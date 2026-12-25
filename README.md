# AgroVision

AgroVision is a crop incident coordination system connecting farmers with agricultural extension officers. Farmers submit photos and symptoms; background workers run a provisional leaf classifier, route reports to eligible officers, and prepare review drafts. Officers control follow-up and decisions.

This portfolio and research demonstration extends a machine-learning pipeline into a human-reviewed application using React, FastAPI, PostgreSQL, a PyTorch model, an LLM coordination agent, and Langfuse evaluation.

[System workflow](#system-workflow) · [Agent safeguards](#coordination-agent) · [Judge results](#coordination-evaluation) · [Model results](#held-out-and-external-evaluation) · [Run locally](#run-agrovision-locally) · [Learning guide](learn.md)

## System workflow

1. **Submit:** A farmer signs in with Clerk and submits a crop photo and symptoms. The API stores the case in PostgreSQL and the image in private attachment storage.
2. **Process:** Background jobs run the verified classifier and initiate assignment. In live mode Choreo routes the case and calls back to commit the assignment; local mode simulates routing.
3. **Assist:** The coordination agent prepares an officer-facing summary, priority, evidence references, and an optional question. Its prediction tool is scoped to the current case.
4. **Review:** The assigned officer reviews the report and provisional prediction, chooses whether to send a question, and makes the decision. Farmers can respond and follow updates and notifications.
5. **Evaluate:** Langfuse records privacy-conscious telemetry. A separate LLM judge and code checks assess synthetic workflows; they do not approve or resolve reports.

```mermaid
flowchart LR
    Farmer --> Web[React app]
    Officer --> Web
    Web -->|Clerk identity| API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> Files[(Private attachments)]
    DB --> Worker[Background worker]
    Worker --> Model[PyTorch classifier]
    Worker --> Agent[Coordination agent]
    Agent -->|Scoped prediction read| Model
    Worker --> Choreo[Choreo routing]
    Choreo -->|Assignment callback| API
    Choreo --> Email[Resend assignment email]
    Worker --> Langfuse[Langfuse telemetry]
    Scenarios[Synthetic scenarios] --> Judge[LLM judge and code checks]
    Judge --> Langfuse
```

The diagram includes live integrations. Local mode simulates routing and coordination; Clerk and the model release are still required. Email is a live integration, and provider acceptance does not establish inbox delivery. See the [operations guide](docs/coordination.md) for setup and live acceptance checks.

## Coordination agent

The agent receives case facts and prediction availability through a configured gateway and returns a structured draft. It can request `get_prediction_details`; application code checks that the incident ID matches the current case. The agent has no tool to publish advice or change case state. Its policy treats farmer-submitted instructions as untrusted, asks for provisional language, and avoids treatment instructions. Missing or uncertain predictions force a higher review priority. These controls reduce risk but do not guarantee correct output.

The officer retains control of communication and decisions. The application enforces role and lifecycle checks; background operations use durable jobs, retries, and callback replay handling. See [coordination.py](backend/app/operations/coordination.py), [cases.py](backend/app/operations/cases.py), and [worker.py](backend/app/operations/worker.py).

## Coordination evaluation

The December 2026 experiment used 14 synthetic scenarios covering uncertainty, follow-up, tool policy, reliability, lifecycle, and grounding. A separate LLM judge extracts draft evidence; application checks assess recorded tool behavior, authorization, and lifecycle. A case passes when every applicable criterion passes.

| Run | Scored / attempted | Passed / scored | Mean criterion score |
| --- | ---: | ---: | ---: |
| Primary | 12 / 14 | 11 / 12 (91.7%) | 0.9861 |
| Retry of two connection errors | 2 / 2 | 2 / 2 (100%) | 1.0000 |
| Combined, using retries | 14 / 14 | 13 / 14 (92.9%) | 0.9881 |

The combined figure describes two runs. One human-approval scenario failed the decision criterion; its wording needs human review. **There are zero eligible trace-linked human reviews**, so judge–human agreement is unavailable. These small synthetic results do not establish production safety or diagnostic accuracy. [Full results and limitations](docs/langfuse-judge-results.md).

## Technology and repository map

| Area | Implementation | Starting point |
| --- | --- | --- |
| Interface | React, TypeScript, Vite, Clerk | [frontend/src](frontend/src) |
| API and workflow | FastAPI, SQLAlchemy, PostgreSQL, Alembic | [backend/app/operations](backend/app/operations) |
| Background processing | Python worker, durable jobs, private attachments | [worker.py](backend/app/operations/worker.py) |
| Agent and evaluation | OpenAI-compatible gateway, structured outputs, Langfuse | [coordination.py](backend/app/operations/coordination.py), [evaluation.py](backend/app/operations/evaluation.py) |
| Integrations | Ballerina/Choreo, Resend, Clerk webhooks | [integrations/choreo](integrations/choreo), [setup guide](docs/coordination.md) |
| Research | PyTorch, Optuna, MLflow, notebooks | [ml](ml), [methodology](docs/methodology.md) |
| Deployment | Docker Compose, Nginx | [compose.yaml](compose.yaml) |

## Data and leakage prevention

The PlantVillage RGB snapshot contained **54,305 decodable images**. The audit removed 21 exact-pixel duplicates and used known leaf IDs, exact matches, and near-duplicate checks to group related photos. Keeping each group in one partition reduces the chance that evaluation includes another photo of a leaf the model saw during training.

![PlantVillage audit retained 54,284 images after duplicate removal. Leaf groups were assigned to training with 37,992 images, validation with 8,166, or held-out test with 8,126.](assets/story-diagrams/01-dataset-split.png)

The split preserves class representation while keeping related images together. Training fits the weights, validation guides model selection and calibration, and the held-out partition evaluates the frozen model. [Dataset provenance and split methodology](docs/methodology.md)

## Six training runs

### Why these three architectures

| Architecture | Role in the comparison | Checkpoint |
|---|---|---:|
| **Custom CNN** | A small baseline trained from scratch. It shows what a simple convolutional network can learn from the project dataset alone. | 1.53 MiB |
| **ResNet50** | A higher-capacity transfer learning candidate. It uses a frozen ImageNet-pretrained residual backbone and a trainable classifier. [ResNet paper](https://www.cv-foundation.org/openaccess/content_cvpr_2016/html/He_Deep_Residual_Learning_CVPR_2016_paper.html) | 90.28 MiB |
| **EfficientNet-B0** | A compact transfer learning candidate with a frozen ImageNet-pretrained backbone. It tests how much validation performance a smaller checkpoint can retain. [EfficientNet paper](https://proceedings.mlr.press/v97/tan19a.html) | 15.76 MiB |

### Baseline and tuned results

Each architecture had a baseline and an Optuna-tuned run. All six full-data runs used the same split, seed 42, 224-pixel crops, AdamW, and an eight-epoch budget. Optuna searched learning rate, weight decay, dropout, and batch size on smaller subsets. The selected settings were then trained on all 37,992 training images and scored on all 8,166 validation images.

![Validation macro F1 for baseline and tuned runs. Custom CNN scored 91.76% and 92.73%, ResNet50 scored 95.20% and 96.04%, and EfficientNet-B0 scored 95.07% and 95.27%.](assets/story-diagrams/02-validation-comparison.png)

<details>
<summary>Full validation metrics, hyperparameters, and MLflow run IDs</summary>

| Rank | Architecture | Configuration | Val. accuracy | Val. macro F1 | Val. weighted F1 | Best epoch |
|---:|---|---|---:|---:|---:|---:|
| 1 | **ResNet50** | **Optuna-tuned** | **96.78%** | **96.04%** | **96.79%** | **6** |
| 2 | EfficientNet-B0 | Optuna-tuned | 96.20% | 95.27% | 96.19% | 6 |
| 3 | ResNet50 | Baseline | 95.87% | 95.20% | 95.84% | 7 |
| 4 | EfficientNet-B0 | Baseline | 95.65% | 95.07% | 95.64% | 6 |
| 5 | Custom CNN | Optuna-tuned | 94.48% | 92.73% | 94.43% | 8 |
| 6 | Custom CNN | Baseline | 93.75% | 91.76% | 93.66% | 7 |

| Configuration | Learning rate | Weight decay | Dropout | Batch size |
|---|---:|---:|---:|---:|
| Baseline, all three architectures | 3.00e-4 | 1.00e-4 | 0.2500 | 16 |
| Custom CNN tuned | 7.90e-4 | 4.81e-6 | 0.1260 | 32 |
| ResNet50 tuned | 1.56e-3 | 1.65e-5 | 0.1391 | 16 |
| EfficientNet-B0 tuned | 1.56e-3 | 1.65e-5 | 0.1391 | 16 |

MLflow stores the full-precision hyperparameters and per-epoch metrics.

| Configuration | MLflow run ID |
|---|---|
| ResNet50 tuned | `f52c9a8d97c343bd87086169f4ccf16f` |
| EfficientNet-B0 tuned | `a2cd21bd05b44b64a5d14a7e05d43302` |
| ResNet50 baseline | `1a5849dc3ca44378917830df1a3c3ddc` |
| EfficientNet-B0 baseline | `d33ad3381737441bb8d83cea56c8bdb6` |
| Custom CNN tuned | `559405a628734d5ebabdebc2425caae3` |
| Custom CNN baseline | `aa10aa4c408a4e40981161064bd51a65` |

</details>

### How ResNet50 was selected

Each run saved the epoch with the best validation macro F1. Because macro F1 gives every class equal weight, performance on smaller classes counts toward selection. Notebook 06 ranked the six checkpoints by that metric, with validation accuracy and smaller checkpoint size as tie-breakers.

Tuned ResNet50 led tuned EfficientNet-B0 by **0.78 percentage points**. EfficientNet-B0 remains a compact alternative at **15.76 MiB**, compared with the selected model's **90.28 MiB**. The ranking reflects a single seed and split. The project froze the winning checkpoint and calibrated confidence on validation data before scoring either test set. [Model selection and learning curves](ml/notebooks/06_model_evaluation.ipynb)

![Validation ranks six checkpoints and selects tuned ResNet50. Confidence is calibrated on validation data before the frozen model is scored on both test datasets.](assets/story-diagrams/03-model-selection.png)

## Held-out and external evaluation

The same frozen checkpoint scored all three rows. The matched PlantVillage subset contains only images whose true classes also appear in the Cropped-PlantDoc evaluation.

| Evaluation set | Images | Classes | Accuracy | Macro F1 |
|---|---:|---:|---:|---:|
| PlantVillage held-out test | 8,126 | 38 | 97.12% | 96.38% |
| PlantVillage test, matched classes | 2,389 | 13 | 93.80% | 94.75% |
| Cropped-PlantDoc external | 1,110 | 13 | 25.23% | 24.09% |

![On 13 matched ground-truth classes, macro F1 was 94.75% on PlantVillage and 24.09% on Cropped-PlantDoc, a gap of 70.66 percentage points.](assets/story-diagrams/04-external-generalization.png)

The external audit retained **1,110 of 2,578 decodable images** after label mapping, duplicate review, and overlap checks. The classifier could still predict any of its 38 labels. Predictions outside the 13 matched classes counted as errors. Matching the classes still leaves differences in how the images were collected and labeled. [PlantDoc evaluation and confusion matrix](ml/notebooks/08_external_evaluation.ipynb)

<details>
<summary>Precision, recall, uncertainty, and error analysis</summary>

| Evaluation set | Macro precision | Macro recall | Weighted F1 |
|---|---:|---:|---:|
| PlantVillage held-out test | 96.38% | 96.49% | 97.13% |
| PlantVillage test, matched classes | 97.10% | 92.74% | 95.38% |
| Cropped-PlantDoc external | 36.40% | 22.72% | 27.02% |

- **Common error.** Corn gray leaf spot was predicted as northern leaf blight 19 times, the most frequent error pair on the held-out test set. The 95% bootstrap interval for test macro F1 was **95.73%–96.89%**, resampling groups of related images. [Held-out error analysis](ml/notebooks/06_model_evaluation.ipynb)
- **Confidence.** Temperature scaling reduced validation negative log-likelihood from 0.1029 to 0.1014. The validation-calibrated threshold retained 90.11% of internal predictions and 31.80% of external predictions. Accuracy among the retained external predictions was 33.43%, showing that the threshold offered limited protection under this shift. [Confidence calibration](ml/notebooks/06_model_evaluation.ipynb)
- **Explainability.** Grad-CAM overlays and border masking were used to inspect individual errors and how predictions responded when image borders were hidden. [Grad-CAM and masking](ml/notebooks/07_model_explainability.ipynb)

</details>

## Run AgroVision locally

Start Docker Desktop and open PowerShell in the repository root. Notebook 08 identifies the
selected ResNet50 archive. Set a local `POSTGRES_PASSWORD` in your environment or `.env` before
Compose starts. When using an existing `.env`, add the missing value without replacing the
file. Set up Clerk and officer routing using the [Clerk setup guide](docs/coordination.md#set-up-clerk).
Use the verified archive in `state/exports/`.

```powershell
$release = 'agrovision-resnet50-f52c9a8d97c343bd87086169f4ccf16f-43623fc882'
if (-not (Test-Path -LiteralPath "./releases/$release/model.json")) {
  Expand-Archive -LiteralPath "./state/exports/$release.zip" -DestinationPath './releases'
}
$env:AGROVISION_RELEASE_PATH = "./releases/$release"
docker compose up -d --build --wait
```

FastAPI verifies the bundle before loading the model. Signed-in farmers submit a photo as part of a crop report. Officers can inspect provisional photo analysis while reviewing assigned reports. [Open AgroVision](http://localhost:8080)

<details>
<summary>Research inference benchmark</summary>

Notebook 07 measured 30 single-image predictions per stage after warm-up. End-to-end timing includes decoding, preprocessing, inference, and output formatting. The numbers describe the notebook environment. The application runs inference on CPU.

| Device | Forward pass p50 / p95 | End-to-end p50 / p95 |
|---|---:|---:|
| CPU, 4 threads | 67.47 / 84.82 ms | 71.21 / 87.59 ms |
| CUDA | 8.10 / 9.00 ms | 11.88 / 12.84 ms |

[Benchmark notebook](ml/notebooks/07_model_explainability.ipynb)

</details>

## Reproduce the experiments

### Train and evaluate

Install the notebook dependencies and start MLflow from the repository root.

```powershell
uv sync --locked --extra cpu --group notebooks
uv run --no-sync mlflow server --host 127.0.0.1 --port 5000 --backend-store-uri sqlite:///mlflow.db --serve-artifacts --artifacts-destination ./mlartifacts --workers 1
```

In a second terminal, run `uv run --no-sync jupyter lab`. Open **AgroVision → Model training → Runs** in MLflow to compare the full-data runs. The notebooks download pinned datasets on first use and reuse files in `state/`. Datasets, MLflow storage, checkpoints, and release ZIPs are generated locally.

For hosted Colab, set `MLFLOW_TRACKING_URI` to an endpoint the kernel can reach. A Colab local runtime can use the same server as JupyterLab. [Local MLflow UI](http://127.0.0.1:5000) · [Colab setup](docs/colab.md)

| Notebook | What it does |
|---|---|
| [01 Dataset exploration](ml/notebooks/01_dataset_exploration.ipynb) | Audits files, class counts, and duplicates |
| [02 Data preprocessing](ml/notebooks/02_data_preprocessing.ipynb) | Creates or verifies the group-disjoint split and label catalog |
| [03 Data augmentation](ml/notebooks/03_data_augmentation.ipynb) | Visualizes training transforms, MixUp, and CutMix |
| [04 Model training](ml/notebooks/04_model_training.ipynb) | Trains the chosen architecture, logs epochs to MLflow, and saves the best checkpoint |
| [05 Hyperparameter optimization](ml/notebooks/05_hyperparameter_optimization.ipynb) | Searches hyperparameters for the chosen architecture |
| [06 Model evaluation](ml/notebooks/06_model_evaluation.ipynb) | Ranks completed runs, calibrates the winner, and evaluates the held-out test set |
| [07 Model explainability](ml/notebooks/07_model_explainability.ipynb) | Produces Grad-CAM overlays and CPU and GPU benchmarks |
| [08 External evaluation](ml/notebooks/08_external_evaluation.ipynb) | Evaluates PlantDoc and exports the verified release ZIP |

Run **01–03** once for the split. Use `SMOKE = True` in **04** for a quick check or `SMOKE = False` for full baseline runs. For each tuned run, choose the same architecture in **05**, copy its best settings back into **04**, and retrain on the full split. Finish with **06 → 07 → 08** using the selected checkpoint.

<details>
<summary>CUDA, development checks, and frontend setup</summary>

For NVIDIA training, use a CUDA wheel that matches your driver. This example uses CUDA 12.8. Keep using `uv run --no-sync` afterward to retain those wheels. [PyTorch wheel options](https://pytorch.org/get-started/previous-versions/#v291)

```powershell
uv pip install --reinstall-package torch --reinstall-package torchvision --index https://download.pytorch.org/whl/cu128 torch==2.9.1 torchvision==0.24.1
uv run --no-sync python -c "import torch; print(torch.cuda.is_available())"
```

Run the checks after installing the notebook dependencies.

```powershell
uv run --no-sync ruff check backend ml
uv run --no-sync pytest -q
Set-Location frontend
npm.cmd ci
npm.cmd test
npm.cmd run build
npm.cmd exec -- playwright install chromium
npm.cmd run test:e2e
```

Playwright expects AgroVision at `http://localhost:8080`. Use `AGROVISION_E2E_URL` to test another address.

For frontend development, set `AGROVISION_RELEASE` to the extracted release directory and run `uv run --no-sync uvicorn app.main:app` from the repository root. Run `npm.cmd run dev` from `frontend/` in another terminal. Vite proxies API calls to port 8000.

To switch model releases, point `AGROVISION_RELEASE_PATH` at the desired extracted release and run `docker compose up -d --force-recreate backend worker`.

</details>

## Intended use

AgroVision is a portfolio and research demo for clear photos of a single leaf from a supported crop. The external evaluation shows that strong PlantVillage results can coexist with poor performance on another collection. Field use would require broader training and validation on representative field images.

[Dataset methodology](docs/methodology.md)
