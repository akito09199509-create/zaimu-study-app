#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / ".vendor"
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))

import fitz  # type: ignore

PDF_DIR = Path("/Users/akitomatsubara/Downloads/財務諸表論　要点チェック　分割版")
DATASET_JSON = ROOT / "generated" / "pdf_dataset.json"
OUT_JSON = ROOT / "generated" / "written_generated_data.json"
OUT_JS = ROOT / "generated" / "written_generated_data.js"


def clean_text(text: str) -> str:
    text = (text or "").replace("\u3000", " ")
    text = re.sub(r"\\x[0-9a-fA-F]{2}", "", text)
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped in {"＜問 題＞", "＜問　題＞", "＜解 答＞", "＜解　答＞"}:
            continue
        if re.fullmatch(r"第?\s*[0-9０-９]+\s*章.*", stripped):
            continue
        if stripped in {"専門課程税理士コース復習用", "要点チェック", "理論チェック", "〇×チェック"}:
            continue
        if "\\" in stripped and not re.search(r"[一-龠ぁ-んァ-ン]", stripped):
            continue
        lines.append(stripped)
    return "\n".join(lines).strip()


def collect_bold_spans(pdf_path: Path, pages: list[int]) -> list[str]:
    doc = fitz.open(pdf_path)
    spans: list[str] = []
    seen = set()
    try:
        for page_no in pages:
            if page_no < 1 or page_no > len(doc):
                continue
            page = doc[page_no - 1]
            text = page.get_text()
            if "＜解　答＞" not in text and "＜解 答＞" not in text:
                continue
            data = page.get_text("dict")
            for block in data["blocks"]:
                if block.get("type") != 0:
                    continue
                for line in block["lines"]:
                    for span in line["spans"]:
                        raw = span.get("text", "").strip()
                        font = span.get("font", "")
                        if not raw or "Bold" not in font:
                            continue
                        if raw in {"＜解　答＞", "＜問　題＞", "要点チェック", "理論チェック", "〇×チェック"}:
                            continue
                        if re.fullmatch(r"[0-9０-９]+", raw):
                            continue
                        value = clean_text(raw)
                        if not value or value in seen:
                            continue
                        seen.add(value)
                        spans.append(value)
    finally:
        doc.close()
    return spans


def main() -> None:
    payload = json.loads(DATASET_JSON.read_text())
    result = []
    for chapter in payload["chapters"]:
        chapter_key = chapter["chapter_key"]
        if chapter_key == "ch14":
            continue

        bold_spans: list[str] = []
        for source_file in chapter["source_files"]:
            source_pages = chapter["source_pages_by_file"].get(source_file, [])
            bold_spans.extend(collect_bold_spans(PDF_DIR / source_file, source_pages))
        bold_spans = list(dict.fromkeys(bold_spans))

        for index, qa in enumerate(chapter.get("qa_items", []), start=1):
            question = clean_text(qa.get("question", ""))
            answer = clean_text(qa.get("answer", ""))
            if not question or not answer:
                continue
            if not re.search(r"[一-龠ぁ-んァ-ン]", question + answer):
                continue

            matching_bold = [span for span in bold_spans if span and span in answer]
            result.append(
                {
                    "id": f"wg_{chapter_key}_{index:03d}",
                    "chapter": chapter_key,
                    "question": question,
                    "answer": answer,
                    "boldPhrases": matching_bold,
                }
            )

    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_JS.write_text("window.WRITTEN_GENERATED_DATA = " + json.dumps(result, ensure_ascii=False, indent=2) + ";\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON}")
    print(f"Wrote {OUT_JS}")
    print(f"Items: {len(result)}")


if __name__ == "__main__":
    main()
