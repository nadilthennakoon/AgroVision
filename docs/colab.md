# AgroVision in Colab

Use Colab's **Connect to local runtime** option to keep the repository, datasets, and MLflow server on your machine. Follow the [README setup](../README.md#train-and-evaluate) to install notebook dependencies and start MLflow in a separate terminal.

From the repository root, start Jupyter with the Colab origin enabled.

```powershell
uv run --no-sync jupyter lab --ServerApp.allow_origin=https://colab.research.google.com --ServerApp.allow_credentials=True --ServerApp.port=8888 --ServerApp.port_retries=0
```

Open a notebook in Colab, choose **Connect to local runtime**, and paste the token URL printed by Jupyter. Run the eight notebooks in README order. If the kernel starts outside the local clone, switch to the clone's directory before running the setup cell. [Google's local runtime guide](https://research.google.com/colaboratory/local-runtimes.html)

A hosted Colab kernel has its own localhost. To use one, keep a checkout of the repository in that environment and give it an MLflow tracking URI it can reach. Local runtime lets the notebook share the loopback MLflow server and release files with JupyterLab.

Notebook 08 prints the release archive path. Use the [local dashboard instructions](../README.md#run-agrovision-locally) to activate it.
