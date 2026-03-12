#!/usr/bin/env python3
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WRITTEN_JSON = ROOT / "generated" / "written_generated_data.json"
DATASET_JSON = ROOT / "generated" / "pdf_dataset.json"
OUT_JSON = ROOT / "generated" / "blackletter_generated_data.json"
OUT_JS = ROOT / "generated" / "blackletter_generated_data.js"

MAX_ANSWERS = 4
MAX_CHOICE_POOL = 10
MIN_PHRASE_LEN = 2
MAX_PHRASE_LEN = 24
NOISE_PHRASES = {
    "もの",
    "こと",
    "場合",
    "方法",
    "内容",
    "理由",
    "必要性",
    "定義",
    "原則",
    "会計",
    "企業",
    "利益",
    "資産",
    "負債",
    "資本",
    "収益",
    "費用",
    "財務諸表",
    "貸借対照表",
    "損益計算書",
}


def normalize_text(text: str) -> str:
    text = (text or "").replace("\u3000", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return text.strip()


def compact_text(text: str) -> str:
    text = normalize_text(text)
    text = re.sub(r"(?<=[一-龠ぁ-んァ-ン])\n(?=[一-龠ぁ-んァ-ン])", "", text)
    text = re.sub(r"(?<=[A-Za-z0-9])\n(?=[A-Za-z0-9])", "", text)
    return text


def chapter_title_map() -> dict[str, str]:
    payload = json.loads(DATASET_JSON.read_text())
    return {chapter["chapter_key"]: chapter["chapter_title"] for chapter in payload["chapters"]}


def is_good_phrase(phrase: str, answer: str) -> bool:
    phrase = normalize_text(phrase)
    if len(phrase) < MIN_PHRASE_LEN or len(phrase) > MAX_PHRASE_LEN:
        return False
    if phrase in NOISE_PHRASES:
        return False
    if not re.search(r"[一-龠ぁ-んァ-ン]", phrase):
        return False
    if answer.count(phrase) != 1:
        return False
    return True


def choose_phrases(answer: str, phrases: list[str]) -> list[str]:
    usable = []
    seen = set()
    for phrase in sorted(phrases, key=lambda value: (-len(value), value)):
        phrase = normalize_text(phrase)
        if phrase in seen:
            continue
        if not is_good_phrase(phrase, answer):
            continue
        seen.add(phrase)
        usable.append(phrase)

    chosen: list[str] = []
    masked_ranges: list[tuple[int, int]] = []
    for phrase in usable:
        start = answer.find(phrase)
        if start < 0:
            continue
        end = start + len(phrase)
        if any(not (end <= s or start >= e) for s, e in masked_ranges):
            continue
        chosen.append(phrase)
        masked_ranges.append((start, end))
        if len(chosen) >= MAX_ANSWERS:
            break
    return sorted(chosen, key=lambda value: answer.find(value))


def build_sentence(answer: str, answers: list[str]) -> str:
    sentence = answer
    for index, phrase in enumerate(answers):
        sentence = sentence.replace(phrase, f"__{index}__", 1)
    return sentence


def build_choices(item_answers: list[str], chapter_pool: list[str], global_pool: list[str]) -> list[str]:
    choices: list[str] = []
    seen = set()
    for phrase in item_answers + chapter_pool + global_pool:
        phrase = normalize_text(phrase)
        if not phrase or phrase in seen or phrase in item_answers and phrase not in item_answers:
            continue
        seen.add(phrase)
        choices.append(phrase)
        if len(choices) >= MAX_CHOICE_POOL:
            break
    return choices


def question_title(question: str) -> str:
    first_line = normalize_text(question).splitlines()[0]
    return first_line[:60]


def main() -> None:
    chapter_titles = chapter_title_map()
    written_items = json.loads(WRITTEN_JSON.read_text())

    chapter_phrase_pool: dict[str, list[str]] = {}
    global_phrase_pool: list[str] = []
    for item in written_items:
        phrases = [normalize_text(p) for p in item.get("boldPhrases", []) if normalize_text(p)]
        chapter_phrase_pool.setdefault(item["chapter"], []).extend(phrases)
        global_phrase_pool.extend(phrases)

    result = []
    for item in written_items:
        answer = compact_text(item.get("answer", ""))
        phrase_pool = [compact_text(phrase) for phrase in item.get("boldPhrases", [])]
        phrases = choose_phrases(answer, phrase_pool)
        if not phrases:
            continue

        sentence = build_sentence(answer, phrases)
        if "__0__" not in sentence:
            continue

        chapter = item["chapter"]
        chapter_pool = [p for p in chapter_phrase_pool.get(chapter, []) if p not in phrases]
        global_pool = [p for p in global_phrase_pool if p not in phrases]
        choices = build_choices(phrases, chapter_pool, global_pool)

        result.append(
            {
                "id": f"blg_{item['id']}",
                "chapter": chapter,
                "title": question_title(item.get("question", "")),
                "section": chapter_titles.get(chapter, chapter),
                "page": "",
                "sentence": sentence,
                "answers": phrases,
                "choices": choices,
            }
        )

    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_JS.write_text("window.BLACKLETTER_GENERATED = " + json.dumps(result, ensure_ascii=False, indent=2) + ";\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON}")
    print(f"Wrote {OUT_JS}")
    print(f"Items: {len(result)}")


if __name__ == "__main__":
    main()
