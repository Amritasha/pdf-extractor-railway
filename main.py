import io
import os
import tempfile
from pathlib import Path

import pandas as pd
from docling.document_converter import DocumentConverter
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse

from storage import get_storage

app = FastAPI(title="PDF Extractor")
converter = DocumentConverter()
storage = get_storage()


def _page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html>
<head>
  <title>{title}</title>
  <style>
    body {{ font-family: sans-serif; max-width: 700px; margin: 60px auto; padding: 0 20px; }}
    h1 {{ font-size: 1.4rem; }}
    nav a {{ margin-right: 16px; text-decoration: none; color: #2563eb; }}
    label {{ display: block; margin: 16px 0 6px; font-weight: 600; }}
    input, select {{ width: 100%; padding: 8px; box-sizing: border-box; }}
    button {{ margin-top: 20px; padding: 10px 24px; background: #2563eb; color: #fff;
              border: none; border-radius: 4px; cursor: pointer; }}
    button:hover {{ background: #1d4ed8; }}
    #status {{ margin-top: 16px; color: #555; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
    th, td {{ text-align: left; padding: 8px 12px; border-bottom: 1px solid #e5e7eb; font-size: .9rem; }}
    th {{ background: #f9fafb; font-weight: 600; }}
    a.dl {{ color: #2563eb; text-decoration: none; }}
    .empty {{ color: #9ca3af; margin-top: 20px; }}
  </style>
</head>
<body>
  <nav><a href="/">Extract</a><a href="/files">History</a></nav>
  {body}
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def index():
    body = """
<h1>PDF → Spreadsheet Extractor</h1>
<form id="form">
  <label>PDF file</label>
  <input type="file" name="file" accept=".pdf" required>
  <label>Output format</label>
  <select name="fmt">
    <option value="csv">CSV</option>
    <option value="xlsx">Excel (.xlsx)</option>
  </select>
  <button type="submit">Extract</button>
</form>
<div id="status"></div>
<script>
  document.getElementById('form').addEventListener('submit', async e => {
    e.preventDefault();
    const status = document.getElementById('status');
    status.textContent = 'Processing…';
    const fd = new FormData(e.target);
    const fmt = fd.get('fmt');
    const res = await fetch('/extract?fmt=' + fmt, { method: 'POST', body: fd });
    if (!res.ok) { status.textContent = 'Error: ' + await res.text(); return; }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = res.headers.get('X-Filename') || 'extracted.' + fmt;
    a.click();
    status.innerHTML = 'Done — file downloaded. <a href="/files">View history →</a>';
  });
</script>
"""
    return _page("PDF Extractor", body)


@app.post("/extract")
async def extract(file: UploadFile = File(...), fmt: str = "csv"):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")
    if fmt not in ("csv", "xlsx"):
        raise HTTPException(400, "fmt must be csv or xlsx")

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        result = converter.convert(tmp_path)
        doc = result.document

        frames = [table.export_to_dataframe() for table in doc.tables]
        if not frames:
            text = doc.export_to_markdown()
            frames = [pd.DataFrame({"text": text.splitlines()})]

        buf = io.BytesIO()
        stem = Path(file.filename).stem

        if fmt == "xlsx":
            with pd.ExcelWriter(buf, engine="openpyxl") as writer:
                for i, df in enumerate(frames):
                    df.to_excel(writer, sheet_name=f"Table_{i+1}", index=False)
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            combined = pd.concat(
                frames,
                keys=[f"Table_{i+1}" for i in range(len(frames))],
            ).reset_index(level=0).rename(columns={"level_0": "_table"})
            combined.to_csv(buf, index=False)
            content_type = "text/csv"

        buf.seek(0)
        out_name = f"{stem}.{fmt}"
        url = storage.save(out_name, buf.getvalue(), content_type)

        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type=content_type,
            headers={
                "Content-Disposition": f'attachment; filename="{out_name}"',
                "X-Filename": out_name,
                "X-Storage-URL": url,
            },
        )
    finally:
        os.unlink(tmp_path)


@app.get("/files", response_class=HTMLResponse)
def list_files():
    files = storage.list()
    if not files:
        rows = '<p class="empty">No files yet. <a href="/">Extract a PDF →</a></p>'
    else:
        rows = "<table><thead><tr><th>File</th><th>Size</th><th>Extracted at</th></tr></thead><tbody>"
        for f in files:
            size_kb = f"{f['size'] / 1024:.1f} KB"
            rows += f'<tr><td><a class="dl" href="{f["url"]}">{f["name"]}</a></td><td>{size_kb}</td><td>{f["created_at"]}</td></tr>'
        rows += "</tbody></table>"

    body = f"<h1>Extraction History</h1>{rows}"
    return _page("History", body)


@app.get("/files/{filename}")
def download_file(filename: str):
    try:
        data, content_type = storage.get(filename)
    except FileNotFoundError:
        raise HTTPException(404, "File not found")
    return StreamingResponse(
        io.BytesIO(data),
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
