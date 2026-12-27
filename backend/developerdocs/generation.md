# Documentation generation

## Reference files

From backend with the project virtual environment activated and its normal
configuration loaded, generate the contract and references. The schema command
does not need a database connection for this implementation. Use a safe
placeholder DATABASE_URL if the local database must remain inaccessible.

```sh
python manage.py spectacular --validate --fail-on-warn --format openapi-json --file developerdocs/reference/openapi.json
python developerdocs/tools/generate_references.py
```

The reference script reads the contract, the default RBAC catalog and Django
model metadata. It does not query or modify database records. Review generated
changes for sensitive examples and scope accuracy. Live customized permissions
are not represented by the default matrix.

## PDF guides

Use a separate documentation environment with Python 3.10 or later and
ReportLab 4.x. From the repository root

```sh
python3 -m venv /tmp/hms-docs-venv
source /tmp/hms-docs-venv/bin/activate
python -m pip install 'reportlab>=4,<5'
python backend/developerdocs/tools/generate_pdfs.py
```

The script writes the two versioned PDFs in backend/developerdocs. Edit the
Markdown sources and the figure definitions in the generator. Update the
version and date in the script for a release. The PDFs include vector figures,
page numbers, a linked contents page and bookmarks. Render and review them
after changes using Poppler

```sh
mkdir -p /tmp/hms-pdf-review
pdftoppm -png -scale-to 1000 backend/developerdocs/HMS_Developer_Guide.pdf /tmp/hms-pdf-review/guide
pdftoppm -png -scale-to 1000 backend/developerdocs/HMS_Backend_Architecture_and_API.pdf /tmp/hms-pdf-review/api
```

Inspect page transitions, long tables, code, diagrams and the contents links.
Do not overwrite the stakeholder architecture report. No application code or
database changes are required to regenerate the guides.
