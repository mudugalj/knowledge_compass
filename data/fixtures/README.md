# Test data

`documents/` and `queries/foundation_queries.json` contain synthetic fixtures,
not official MAS610 requirements or regulatory content. Regenerate them with:

```sh
python scripts/generate_test_fixtures.py
```

The generated set includes a one-page PDF, a two-sheet workbook, an XSD and
matching XML instance, and a representative JSON lineage mapping. The 12
foundation queries include expected answers and source locators; they are
smoke fixtures, not the 50-query accuracy evaluation planned for Task 6.1.
The lineage structure awaits comparison with a real lineage export.

Official MAS610 material remains under `mas610_artefacts/`. Tests must treat
both source artefacts and generated fixtures as read-only, creating temporary
files for modified inputs.

Run `.venv/bin/python -m pytest -m unit` or
`.venv/bin/python -m pytest -m integration` from the repository root.
