#!/usr/bin/env python3
"""JSON -> Markdown -> JSON round-trip for mechanic cards.

Цель: доказать, что перенос механики в карточку ничего не теряет.
Рендерер печатает ограниченную грамматику, разбор читает только её.
Проверка: parse(render(x)) == x после канонизации.

Примеры:
    python tools/card_format.py render source/repo/data/movement/dash.json cards/movement/dash.md
    python tools/card_format.py check source/repo/data/movement/dash.json cards/movement/dash.md
    python tools/card_format.py all source/repo/data cards
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

SPECIAL = "[(-*#>`"

# Описание разделов карточки: поле схемы -> вид блока.
# Заголовок раздела — имя поля схемы, чтобы язык карточки совпадал с языком источника.
SECTION_SPEC: list[tuple[str, str, list[str] | None]] = [
    ("description", "paragraph", None),
    ("design_notes", "paragraph", None),
    ("design_purpose", "list", None),
    ("player_fantasy", "paragraph", None),
    ("required_systems", "list", None),
    ("parameters", "table", ["name", "type", "typical_range", "description"]),
    ("common_variants", "list", None),
    ("edge_cases", "list", None),
    ("common_bugs", "list", None),
    ("balancing_notes", "list", None),
    ("accessibility_notes", "list", None),
    ("implementation_notes", "engine", None),
    ("related_mechanics", "list", None),
    ("combines_well_with", "list", None),
    ("relationships", "table", ["target", "type", "strength", "reason"]),
    ("example_games", "table", ["title", "note"]),
]
OPTIONAL = {"relationships"}


def heading(field: str) -> str:
    return field.replace("_", " ").title()


# Вложенные объекты схемы раскладываются в плоские свойства:
# панель свойств Obsidian не редактирует вложенные объекты.
DIFFICULTY_KEYS = [
    ("design", "difficulty_design"),
    ("implementation", "difficulty_implementation"),
    ("tuning", "difficulty_tuning"),
]
SCOPE_KEYS = [
    ("mvp_role", "scope_mvp_role"),
    ("implementation_cost", "scope_implementation_cost"),
    ("design_cost", "scope_design_cost"),
    ("tuning_cost", "scope_tuning_cost"),
    ("content_cost", "scope_content_cost"),
    ("networking_risk", "scope_networking_risk"),
    ("save_load_risk", "scope_save_load_risk"),
    ("ui_risk", "scope_ui_risk"),
]


def escape(text: str) -> str:
    """Обратимое экранирование: backslash, |, краевого пробела и ведущего символа разметки."""
    last = len(text) - 1
    out = []
    for i, ch in enumerate(text):
        if ch == "\\":
            out.append("\\\\")
        elif ch == "|":
            out.append("\\|")
        elif ch == " " and i in (0, last):
            out.append("\\ ")
        else:
            out.append(ch)
    result = "".join(out)
    if result and result[0] in SPECIAL:
        result = "\\" + result
    return result


def unescape(text: str) -> str:
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            out.append(text[i + 1])
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def yaml_block(doc: dict) -> list[str]:
    front: dict = {
        "id": doc["id"],
        "name": doc["name"],
        "aliases": doc["aliases"],
        "category": doc["category"],
        "subcategory": doc["subcategory"],
        "status": doc["status"],
        "dimensions": doc["dimensions"],
    }
    for src, dst in DIFFICULTY_KEYS:
        front[dst] = doc["difficulty"][src]
    front["genres"] = doc["genres"]
    front["tags"] = doc["tags"]
    if "scope_profile" in doc:
        for src, dst in SCOPE_KEYS:
            front[dst] = doc["scope_profile"][src]
    front["source_confidence"] = doc["source_confidence"]
    front["last_updated"] = doc["last_updated"]
    body = yaml.safe_dump(front, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return ["---"] + body.rstrip("\n").split("\n") + ["---"]


def paragraph_block(title: str, text: str) -> list[str]:
    return [f"## {title}", "", escape(text), ""]


def list_block(title: str, items: list[str]) -> list[str]:
    out = [f"## {title}", ""]
    out += [f"- {escape(item)}" for item in items]
    out.append("")
    return out


def table_block(title: str, headers: list[str], rows: list[list[str]]) -> list[str]:
    out = [f"## {title}", "", "| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        out.append("| " + " | ".join(escape(cell) for cell in row) + " |")
    out.append("")
    return out


def render(doc: dict) -> str:
    lines = yaml_block(doc)
    lines.append("")
    for field, kind, headers in SECTION_SPEC:
        if field not in doc:
            continue
        title = heading(field)
        if kind == "paragraph":
            lines += paragraph_block(title, doc[field])
        elif kind == "list":
            lines += list_block(title, doc[field])
        elif kind == "table":
            rows = [[str(item[h]) for h in headers] for item in doc[field]]
            lines += table_block(title, headers, rows)
        elif kind == "engine":
            lines += [f"## {title}", ""]
            for engine, text in doc[field].items():
                lines += [f"### {engine}", "", escape(text), ""]
        else:
            raise ValueError(f"неизвестный вид блока: {kind}")
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def split_sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in lines:
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return sections


def section_body(lines: list[str]) -> list[str]:
    body = list(lines)
    while body and body[0] == "":
        body.pop(0)
    while body and body[-1] == "":
        body.pop()
    return body


def read_paragraph(lines: list[str]) -> str:
    return unescape("\n".join(section_body(lines)))


def read_list(lines: list[str]) -> list[str]:
    return [unescape(line[2:]) for line in section_body(lines) if line.startswith("- ")]


def take_cell(raw: str) -> str:
    """Снимает ровно один пробел-отступ с краёв ячейки, не трогая экранированные."""
    cell = raw
    if cell.startswith(" "):
        cell = cell[1:]
    if cell.endswith(" ") and not cell.endswith("\\ "):
        cell = cell[:-1]
    return unescape(cell)


def read_table(lines: list[str]) -> list[list[str]]:
    rows = []
    for line in section_body(lines):
        if not line.startswith("|"):
            continue
        cells = [take_cell(cell) for cell in line.strip()[1:-1].split("|")]
        if all(cell and set(cell) <= {"-"} for cell in cells):
            continue
        rows.append(cells)
    return rows[1:]  # первая строка — заголовок


def flatten(front: dict) -> dict:
    """Возвращает frontmatter с собранными вложенными объектами."""
    difficulty = {}
    for src, dst in DIFFICULTY_KEYS:
        if dst not in front:
            raise ValueError(f"нет свойства {dst}")
        difficulty[src] = front.pop(dst)
    front["difficulty"] = difficulty

    present = [dst in front for _, dst in SCOPE_KEYS]
    if all(present):
        scope = {}
        for src, dst in SCOPE_KEYS:
            value = front.pop(dst)
            scope[src] = value if src == "mvp_role" else int(value)
        front["scope_profile"] = scope
    elif any(present):
        raise ValueError("scope_profile разложен не полностью")
    return front


def read_kv_object(lines: list[str]) -> dict[str, str]:
    return {key: text for key, text in read_table(lines)}

def parse(text: str) -> dict:
    lines = text.split("\n")
    if lines[0] != "---":
        raise ValueError("frontmatter не найден")
    end = lines.index("---", 1)
    doc: dict = flatten(yaml.safe_load("\n".join(lines[1:end])))
    sections = split_sections(lines[end + 1:])

    for field, kind, headers in SECTION_SPEC:
        title = heading(field)
        if title not in sections:
            if field not in OPTIONAL:
                raise ValueError(f"нет раздела «{title}»")
            continue
        body = sections[title]
        if kind == "paragraph":
            doc[field] = read_paragraph(body)
        elif kind == "list":
            doc[field] = read_list(body)
        elif kind == "table":
            doc[field] = [dict(zip(headers, row)) for row in read_table(body)]
        elif kind == "engine":
            impl: dict[str, str] = {}
            engine = None
            buffer: list[str] = []
            for line in section_body(body):
                if line.startswith("### "):
                    if engine is not None:
                        impl[engine] = read_paragraph(buffer)
                    engine, buffer = line[4:].strip(), []
                elif engine is not None:
                    buffer.append(line)
            if engine is not None:
                impl[engine] = read_paragraph(buffer)
            doc[field] = impl
    return doc


def canon(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1)


def diff_report(before: dict, after: dict) -> list[str]:
    problems: list[str] = []
    for key in sorted(set(before) | set(after)):
        if key not in after:
            problems.append(f"потеряно поле: {key}")
        elif key not in before:
            problems.append(f"лишнее поле: {key}")
        elif canon(before[key]) != canon(after[key]):
            problems.append(f"расхождение в поле: {key}")
    return problems


def cmd_render(src: Path, dst: Path) -> int:
    doc = json.loads(src.read_text(encoding="utf-8"))
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(render(doc), encoding="utf-8", newline="\n")
    print(f"rendered {src} -> {dst}")
    return 0


def cmd_check(src: Path, dst: Path) -> int:
    doc = json.loads(src.read_text(encoding="utf-8"))
    try:
        back = parse(dst.read_text(encoding="utf-8"))
    except (ValueError, KeyError, yaml.YAMLError) as exc:
        print(f"FAIL {src}")
        print(f"  - разбор не удался: {exc}")
        return 1
    problems = diff_report(doc, back)
    if problems:
        print(f"FAIL {src}")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"OK   {src}")
    return 0


def cmd_all(src_root: Path, dst_root: Path) -> int:
    files = sorted(src_root.glob("*/*.json"))
    failed = 0
    for src in files:
        dst = dst_root / src.parent.name / (src.stem + ".md")
        cmd_render(src, dst)
        failed += cmd_check(src, dst)
    print(f"\n{len(files)} файлов, провалов: {failed}")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    if len(argv) < 4:
        print(__doc__)
        return 2
    cmd, src, dst = argv[1], Path(argv[2]), Path(argv[3])
    if cmd == "render":
        return cmd_render(src, dst)
    if cmd == "check":
        return cmd_check(src, dst)
    if cmd == "all":
        return cmd_all(src, dst)
    print(f"неизвестная команда: {cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
