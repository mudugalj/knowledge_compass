# Fine-tuning (optional, later)

You do not need this. The app uses base models, which work for any project. Fine-tuning belongs to one project, so it
comes last: after the right passages are found, and only if the answers still have the wrong style or format.

Try these first, in this order. Each one is cheaper, and you can measure it with `python -m rag.evaluate`:

1. a `glossary.md` next to your tables;
2. another chunking strategy or retrieval setting ([lab](../docs/LAB.md), exercises 4 and 5);
3. a larger base model.

## Where the MAS610 work is

The training scripts, examples and results for MAS610 are on the `mas610` branch, in `finetune/` and
`docs/MAS610_FINETUNE_GUIDE.md`. They are not part of this branch.

## Using an adapter you trained

This works for MLX adapters, on Apple Silicon. Uncomment `mlx-lm` in `requirements.txt`, install, and add an entry to
`disk` in `rag/models.json`:

```json
"disk:my-adapter": {
  "roles": ["answer"], "name": "My fine-tuned model", "backend": "mlx", "scopes": ["my-project"],
  "filename": "/absolute/path/to/the/base-model-folder",
  "adapter": "/absolute/path/to/the/adapter-folder"
}
```

`scopes` limits the model to projects whose name contains that text. The base model still writes the SQL.

For a Linux server, merge the adapter into its base model, serve the result, and use it as a
[model server](../docs/SETUP_OPTIONS.md#c-linux-server-with-an-nvidia-gpu).
