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
OUT_DIR = ROOT / "generated"
PDF_DATASET_JSON = OUT_DIR / "pdf_dataset.json"
OUT_JSON = OUT_DIR / "theory_review_data.json"
OUT_JS = OUT_DIR / "theory_review_data.js"

ITEM_RE = re.compile(r"^\s*([0-9０-９]+[⑴⑵⑶⑷⑸]?)\s*(.*)$")


def z2h_digits(text: str) -> str:
    return text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))


def normalize_text(text: str) -> str:
    text = z2h_digits(text or "")
    text = text.replace("\u3000", " ")
    text = re.sub(r"－\s*\d+\s*－", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pdf_text(path: Path) -> list[str]:
    doc = fitz.open(path)
    try:
        return [normalize_text(page.get_text() or "") for page in doc]
    finally:
        doc.close()


def load_page_chapter_map() -> dict[tuple[str, int], int]:
    data = json.loads(PDF_DATASET_JSON.read_text())
    page_map: dict[tuple[str, int], int] = {}
    for chapter in data.get("chapters", []):
        chapter_no = int(chapter["chapter_no"])
        for source_file, pages in chapter.get("source_pages_by_file", {}).items():
            for page in pages:
                page_map[(source_file, int(page))] = chapter_no
    return page_map


def build_prompt_summary(body: str) -> list[str]:
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    prompts: list[str] = []
    current: list[str] = []
    current_no = ""

    for line in lines:
        match = ITEM_RE.match(line)
        if match:
            if current_no and current:
                prompts.append(f"{current_no} {summarize_block(current)}")
            current_no = match.group(1)
            current = [match.group(2)] if match.group(2) else []
            continue
        if current_no and len(current) < 2:
            current.append(line)

    if current_no and current:
        prompts.append(f"{current_no} {summarize_block(current)}")
    return prompts[:6]


def summarize_block(lines: list[str]) -> str:
    joined = " ".join(lines)
    joined = re.sub(r"［[^］]+］.*$", "", joined).strip()
    if len(joined) <= 84:
        return joined
    return joined[:84].rstrip() + "…"


def build_items() -> list[dict]:
    page_map = load_page_chapter_map()
    items: list[dict] = []

    for pdf_path in sorted(PDF_DIR.glob("*.pdf")):
        for page_index, page_text in enumerate(extract_pdf_text(pdf_path), start=1):
            if "理論チェック" not in page_text or "＜問 題＞" not in page_text:
                continue
            chapter_no = page_map.get((pdf_path.name, page_index))
            if chapter_no is None:
                continue
            body = page_text.split("＜問 題＞", 1)[1].strip()
            prompt_summary = build_prompt_summary(body)
            items.append(
                {
                    "id": f"theory_ch{chapter_no}_{page_index}",
                    "chapter": f"ch{chapter_no}",
                    "source_file": pdf_path.name,
                    "source_page": page_index,
                    "prompt_summary": prompt_summary,
                    "reference_text": body,
                }
            )

    items.sort(key=lambda item: (int(item["chapter"][2:]), item["source_file"], item["source_page"]))
    return items


def main() -> None:
    items = build_items()
    payload = {
        "item_count": len(items),
        "items": items,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    OUT_JS.write_text("window.THEORY_REVIEW_DATA = " + json.dumps(items, ensure_ascii=False, indent=2) + ";\n")
    print(f"Wrote {len(items)} theory review items to {OUT_JSON}")


if __name__ == "__main__":
    main()
