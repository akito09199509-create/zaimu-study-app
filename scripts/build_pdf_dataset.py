#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / ".vendor"
if str(VENDOR) not in sys.path:
    sys.path.insert(0, str(VENDOR))

import fitz  # type: ignore

PDF_DIR = Path("/Users/akitomatsubara/Downloads/財務諸表論　要点チェック　分割版")
OUT_DIR = ROOT / "generated"
OUT_JSON = OUT_DIR / "pdf_dataset.json"
OUT_JS = OUT_DIR / "pdf_dataset.js"

CHAPTER_RE = re.compile(r"第\s*([０-９0-9]+)\s*章[　 ]*([^\n]+)")
SECTION_MARK_RE = re.compile(r"＜問\s*題＞|＜解\s*答＞")
QUESTION_LINE_RE = re.compile(r"^\s*([0-9０-９]+)(?:\s+|(?=[⑴⑵⑶⑷⑸⑹⑺⑻⑼⑽①②③④⑤⑥⑦⑧⑨⑩]))(.*\S.*)$")
QUESTION_HINT_RE = re.compile(
    r"(述べ|答え|示し|説明|選び|指摘|完成|当てはまる|理由|定義|必要性|採用根拠|認識時点|認識基準|名称)"
)


@dataclass
class QAItem:
    number: str
    question: str = ""
    answer: str = ""


@dataclass
class ChapterChunk:
    chapter_no: int
    chapter_title: str
    source_file: str
    source_pages: list[int] = field(default_factory=list)
    question_sections: list[str] = field(default_factory=list)
    answer_sections: list[str] = field(default_factory=list)
    question_block: str = ""
    answer_block: str = ""
    qa_items: list[QAItem] = field(default_factory=list)


def z2h_digits(text: str) -> str:
    return text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))


def normalize_text(text: str) -> str:
    text = z2h_digits(text or "")
    text = text.replace("\u3000", " ")
    text = re.sub(r"－\s*\d+\s*－", "", text)
    text = re.sub(r"\\x[0-9a-fA-F]{2}", "", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)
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


def iter_chapter_chunks(path: Path, pages: list[str]) -> Iterable[ChapterChunk]:
    return iter_chapter_chunks_with_continuation(path, pages, None)


def iter_chapter_chunks_with_continuation(
    path: Path,
    pages: list[str],
    continuation: tuple[int, str] | None,
) -> Iterable[ChapterChunk]:
    current: ChapterChunk | None = None
    for index, page_text in enumerate(pages, start=1):
        if not page_text:
            continue
        match = CHAPTER_RE.search(page_text)
        if match:
            chapter_no = int(z2h_digits(match.group(1)))
            chapter_title = normalize_text(match.group(2)).splitlines()[0]
            if current:
                yield current
            current = ChapterChunk(
                chapter_no=chapter_no,
                chapter_title=chapter_title,
                source_file=path.name,
                source_pages=[index],
            )
        elif current is None and continuation:
            current = ChapterChunk(
                chapter_no=continuation[0],
                chapter_title=continuation[1],
                source_file=path.name,
                source_pages=[index],
            )
        elif current:
            current.source_pages.append(index)

        if current:
            sections = split_problem_answer_blocks(page_text)
            for kind, body in sections:
                if kind == "question":
                    current.question_sections.append(body)
                else:
                    current.answer_sections.append(body)
            if current.question_sections:
                current.question_block = normalize_text("\n\n".join(current.question_sections))
            if current.answer_sections:
                current.answer_block = normalize_text("\n\n".join(current.answer_sections))

    if current:
        yield current


def split_problem_answer_blocks(text: str) -> list[tuple[str, str]]:
    matches = list(SECTION_MARK_RE.finditer(text))
    if not matches:
        return []

    sections: list[tuple[str, str]] = []
    for idx, match in enumerate(matches):
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = normalize_text(text[match.end():end])
        if not body:
            continue
        kind = "question" if "問" in match.group(0) else "answer"
        sections.append((kind, body))
    return sections


def split_numbered_items(block: str, *, for_questions: bool) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    current_number = ""
    current_lines: list[str] = []
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = QUESTION_LINE_RE.match(line)
        if m:
            if current_number:
                items.append((current_number, normalize_text("\n".join(current_lines))))
            current_number = z2h_digits(m.group(1))
            current_lines = [m.group(2)]
        else:
            current_lines.append(line)
    if current_number:
        items.append((current_number, normalize_text("\n".join(current_lines))))
    deduped: list[tuple[str, str]] = []
    seen = set()
    for num, body in items:
        if should_skip_numbered_item(body, for_questions=for_questions):
            continue
        key = (num, body)
        if key in seen:
            continue
        seen.add(key)
        deduped.append((num, body))
    return deduped


def should_skip_numbered_item(body: str, *, for_questions: bool) -> bool:
    body = normalize_text(body)
    if not body:
        return True
    if body == "専門課程税理士コース復習用":
        return True
    if not for_questions:
        return False
    if QUESTION_HINT_RE.search(body):
        return False
    if len(body) <= 40 and "\n" not in body:
        return True
    return False


def pair_qas(question_block: str, answer_block: str) -> list[QAItem]:
    questions = split_numbered_items(question_block, for_questions=True)
    answers = split_numbered_items(answer_block, for_questions=False)
    pairs: list[QAItem] = []
    for idx, (num, body) in enumerate(questions):
        answer = answers[idx][1] if idx < len(answers) else ""
        pairs.append(QAItem(number=num, question=body, answer=answer))
    return pairs


def pair_sectioned_qas(question_sections: list[str], answer_sections: list[str]) -> list[QAItem]:
    pairs: list[QAItem] = []
    for question_block, answer_block in zip(question_sections, answer_sections):
        questions = split_numbered_items(question_block, for_questions=True)
        answers = split_numbered_items(answer_block, for_questions=False)
        for idx, (num, body) in enumerate(questions):
            answer = answers[idx][1] if idx < len(answers) else ""
            pairs.append(QAItem(number=num, question=body, answer=answer))
    return pairs


def merge_chapters(chapters: list[dict]) -> list[dict]:
    merged: dict[int, dict] = {}
    for chapter in chapters:
        key = chapter["chapter_no"]
        if key not in merged:
            merged[key] = {
                "chapter_no": chapter["chapter_no"],
                "chapter_key": chapter["chapter_key"],
                "chapter_title": chapter["chapter_title"],
                "source_files": [chapter["source_file"]],
                "source_pages_by_file": {chapter["source_file"]: chapter["source_pages"]},
                "question_sections": list(chapter.get("question_sections", [])),
                "answer_sections": list(chapter.get("answer_sections", [])),
                "question_block": chapter["question_block"],
                "answer_block": chapter["answer_block"],
            }
            continue

        dest = merged[key]
        if chapter["source_file"] not in dest["source_files"]:
            dest["source_files"].append(chapter["source_file"])
        dest["source_pages_by_file"].setdefault(chapter["source_file"], [])
        dest["source_pages_by_file"][chapter["source_file"]].extend(chapter["source_pages"])
        dest["question_sections"].extend(chapter.get("question_sections", []))
        dest["answer_sections"].extend(chapter.get("answer_sections", []))
        if chapter["question_block"]:
            dest["question_block"] = normalize_text((dest["question_block"] + "\n\n" + chapter["question_block"]).strip())
        if chapter["answer_block"]:
            dest["answer_block"] = normalize_text((dest["answer_block"] + "\n\n" + chapter["answer_block"]).strip())

    result = []
    for chapter_no in sorted(merged):
        item = merged[chapter_no]
        item["qa_items"] = [asdict(qa) for qa in pair_sectioned_qas(item["question_sections"], item["answer_sections"])]
        result.append(item)
    return result


def build_dataset() -> dict:
    dataset: list[dict] = []
    pdf_files = sorted(PDF_DIR.glob("*.pdf"))
    continuation: tuple[int, str] | None = None
    for pdf_path in pdf_files:
        pages = extract_pdf_text(pdf_path)
        file_chunks = list(iter_chapter_chunks_with_continuation(pdf_path, pages, continuation))
        if file_chunks:
            continuation = (file_chunks[-1].chapter_no, file_chunks[-1].chapter_title)
        for chunk in file_chunks:
            chunk.qa_items = pair_qas(chunk.question_block, chunk.answer_block)
            dataset.append(
                {
                    "chapter_no": chunk.chapter_no,
                    "chapter_key": f"ch{chunk.chapter_no}",
                    "chapter_title": chunk.chapter_title,
                    "source_file": chunk.source_file,
                    "source_pages": chunk.source_pages,
                    "question_sections": chunk.question_sections,
                    "answer_sections": chunk.answer_sections,
                    "question_block": chunk.question_block,
                    "answer_block": chunk.answer_block,
                    "qa_items": [asdict(item) for item in chunk.qa_items],
                }
            )

    dataset = merge_chapters(dataset)
    return {
        "source_dir": str(PDF_DIR),
        "pdf_count": len(pdf_files),
        "chapter_count": len(dataset),
        "chapters": dataset,
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = build_dataset()
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_JS.write_text(
        "window.PDF_NOTE_DATA = " + json.dumps(payload, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )
    print(f"Wrote {OUT_JSON}")
    print(f"Wrote {OUT_JS}")
    print(f"Chapters: {payload['chapter_count']}, PDFs: {payload['pdf_count']}")


if __name__ == "__main__":
    main()
