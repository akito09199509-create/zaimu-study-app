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
OUT_JSON = OUT_DIR / "ox_generated_data.json"
OUT_JS = OUT_DIR / "ox_generated_data.js"

NUM_ONLY_RE = re.compile(r"^\s*([0-9０-９]+)\s*$")
MARK_RE = re.compile(r"^[〇○×]$")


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


def is_ox_question_page(text: str) -> bool:
    return "〇×チェック" in text and "問 題" in text and "✓欄" in text


def is_ox_answer_page(text: str) -> bool:
    return "〇又は×" in text and "正しい内容" in text


def parse_question_items(text: str) -> list[tuple[str, str]]:
    body = text.split("✓欄", 1)[1]
    lines = [line.strip() for line in body.splitlines() if line.strip() and "専門課程税理士コース" not in line]
    items: list[tuple[str, str]] = []
    current_number = ""
    current_lines: list[str] = []
    for line in lines:
        m = NUM_ONLY_RE.match(line)
        if m:
            if current_number:
                items.append((current_number, " ".join(current_lines).strip()))
            current_number = z2h_digits(m.group(1))
            current_lines = []
            continue
        current_lines.append(line)
    if current_number:
        items.append((current_number, " ".join(current_lines).strip()))
    return items


def parse_answer_items(text: str) -> list[tuple[str, str, str]]:
    body = text.split("正しい内容", 1)[1]
    lines = [line.strip() for line in body.splitlines() if line.strip() and "専門課程税理士コース" not in line]
    items: list[tuple[str, str, str]] = []
    index = 0
    while index < len(lines):
        m = NUM_ONLY_RE.match(lines[index])
        if not m:
            index += 1
            continue
        number = z2h_digits(m.group(1))
        index += 1
        mark = ""
        if index < len(lines) and MARK_RE.match(lines[index]):
            mark = lines[index].replace("○", "〇")
            index += 1
        explanation_lines: list[str] = []
        while index < len(lines) and not NUM_ONLY_RE.match(lines[index]):
            explanation_lines.append(lines[index])
            index += 1
        items.append((number, mark, " ".join(explanation_lines).strip()))
    return items


def load_page_chapter_map() -> dict[tuple[str, int], int]:
    data = json.loads(PDF_DATASET_JSON.read_text())
    page_map: dict[tuple[str, int], int] = {}
    for chapter in data.get("chapters", []):
        chapter_no = int(chapter["chapter_no"])
        for source_file, pages in chapter.get("source_pages_by_file", {}).items():
            for page in pages:
                page_map[(source_file, int(page))] = chapter_no
    return page_map


def build_ox_items() -> list[dict]:
    items: list[dict] = []
    page_chapter_map = load_page_chapter_map()
    pending_questions: list[tuple[str, str]] | None = None

    for pdf_path in sorted(PDF_DIR.glob("*.pdf")):
        for page_index, page_text in enumerate(extract_pdf_text(pdf_path), start=1):
            if is_ox_question_page(page_text):
                pending_questions = parse_question_items(page_text)
                continue
            if not is_ox_answer_page(page_text) or pending_questions is None:
                continue

            chapter_no = page_chapter_map.get((pdf_path.name, page_index))
            if chapter_no is None:
                pending_questions = None
                continue

            answer_map = {number: (mark, explanation) for number, mark, explanation in parse_answer_items(page_text)}
            for number, question in pending_questions:
                mark, explanation = answer_map.get(number, ("", ""))
                if mark not in {"〇", "×"}:
                    continue
                items.append(
                    {
                        "id": f"c{chapter_no}_ox{int(number):02d}",
                        "chapter": f"ch{chapter_no}",
                        "type": "select",
                        "q": f"次の記述の正誤を答えなさい。\n「{question}」",
                        "opts": ["○（正しい）", "×（誤り）"],
                        "ans": 0 if mark == "〇" else 1,
                        "exp": explanation or ("正しい記述です。" if mark == "〇" else "誤りです。"),
                    }
                )
            pending_questions = None

    items.sort(key=lambda item: (int(item["chapter"][2:]), item["id"]))
    return items


def main() -> None:
    items = build_ox_items()
    payload = {
        "item_count": len(items),
        "chapter_range": "ch2-ch28",
        "items": items,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    OUT_JS.write_text("window.OX_GENERATED = " + json.dumps(items, ensure_ascii=False, indent=2) + ";\n")
    print(f"Wrote {len(items)} OX items to {OUT_JSON}")


if __name__ == "__main__":
    main()
