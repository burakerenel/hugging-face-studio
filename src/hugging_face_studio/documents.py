"""Reading tables and texts that the user attaches."""

from pathlib import Path


def read_table(path: Path):
    import pandas as pd

    if path.suffix.lower() == ".xlsx":
        return pd.read_excel(path)
    text = _decode(path)
    import io

    frame = pd.read_csv(io.StringIO(text), sep="\t" if path.suffix.lower() == ".tsv" else None, engine="python")
    for name in frame.columns:  # 1.234,56 as written in Turkey and much of Europe
        if frame[name].dtype.kind not in "OTUS" and str(frame[name].dtype) not in ("object", "str", "string"):
            continue
        values = frame[name].dropna().astype(str).str.strip()
        if len(values) and values.str.fullmatch(r"-?\d{1,3}(\.\d{3})*,\d+|-?\d+,\d+").all():
            frame[name] = pd.to_numeric(
                frame[name].astype("string").str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
    return frame


def describe_table(path: Path) -> dict:
    frame = read_table(path)
    numbers = frame.describe(include="number").round(3).to_dict() if len(frame) else {}
    return {"rows": len(frame), "columns": {str(c): str(t) for c, t in frame.dtypes.items()},
            "first_rows": frame.head(8).astype(str).to_dict("records"), "numbers": numbers}


def read_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        return "\n\n".join(page.extract_text() or "" for page in PdfReader(path).pages).strip()
    return _decode(path).strip()


def _decode(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1254"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def whole(path: Path) -> str:
    """The text of a text file or of a transcript."""
    import json

    if path.suffix.lower() == ".json":
        return json.loads(path.read_text(encoding="utf-8")).get("text") or ""
    return read_text(path)


def lines(path: Path | None, prompt: str, limit: int = 400) -> list[str]:
    """Separate texts: the lines of the prompt, the paragraphs of a file, or the wordiest column of a table."""
    import json
    import re

    if path is None:
        found = prompt.splitlines()
    elif path.suffix.lower() in (".csv", ".tsv", ".xlsx"):
        frame = read_table(path)
        texts = {c: frame[c].dropna().astype(str) for c in frame.columns}
        if not texts:
            raise ValueError("The table is empty.")
        wordiest = max(texts, key=lambda c: texts[c].str.len().mean() if len(texts[c]) else 0)
        found = list(texts[wordiest])
    elif path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        found = [c["text"] for c in data.get("chunks", [])] or (data.get("text") or "").splitlines()
    else:
        text = read_text(path)
        found = text.splitlines()
        if sum(len(x) > 400 for x in found) or text.count("\n\n") > 2:
            found = re.split(r"\n\s*\n", text)
    found = [" ".join(x.split()) for x in found if x.strip()]
    if not found:
        raise ValueError("There is no text to work on.")
    return found[:limit]
