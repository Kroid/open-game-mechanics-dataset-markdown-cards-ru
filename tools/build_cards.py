#!/usr/bin/env python3
"""Собирает карточки хранилища из source/repo.

Виды карточек:
    source/cards/mechanics/<category>/<stem>.md   223  (полный перенос, проверяется round-trip)
    source/cards/categories/<category>.md          26
    source/cards/games/<slug>.md                  192
    source/cards/reference/<name>.md               13

Примеры:
    python tools/build_cards.py
    python tools/build_cards.py --check
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from card_format import diff_report, parse, render  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "source" / "repo"

DISPLAY = {"ui_ux": "UI/UX", "ai": "AI"}


def load_mechanics() -> list[dict]:
    files = sorted((SOURCE / "data").glob("*/*.json"))
    return [json.loads(path.read_text(encoding="utf-8")) for path in files]


def display_name(slug: str) -> str:
    if slug in DISPLAY:
        return DISPLAY[slug]
    return " ".join(part.capitalize() for part in slug.split("_"))


def slugify(text: str) -> str:
    text = text.lower().replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


def section_map(text: str, prefix: str) -> dict[str, str]:
    """Заголовки вида '## slug' или '### `slug`' -> текст до следующего заголовка."""
    pattern = re.compile(rf"^{prefix} (.+)$", re.MULTILINE)
    matches = list(pattern.finditer(text))
    out: dict[str, str] = {}
    for i, match in enumerate(matches):
        title = match.group(1).strip().strip("`").strip()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out[title] = text[match.end():end].strip()
    return out


def first_line(body: str, prefix: str) -> str:
    for line in body.split("\n"):
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return ""


def bullets(body: str) -> list[tuple[str, str]]:
    """Строки '- `value`: text' -> [(value, text)]."""
    out = []
    for line in body.split("\n"):
        match = re.match(r"- `([^`]+)`: (.+)$", line.strip())
        if match:
            out.append((match.group(1), match.group(2).strip()))
    return out


def markdown_tables(text: str) -> list[list[list[str]]]:
    """Все таблицы файла: список «строки без разделителя»."""
    tables: list[list[list[str]]] = []
    current: list[list[str]] = []
    for line in text.split("\n"):
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(c and set(c) <= {"-"} for c in cells):
                continue
            current.append(cells)
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


def frontmatter(fields: dict) -> str:
    body = yaml.safe_dump(fields, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return "---\n" + body + "---\n"


def build_mechanics(docs: list[dict]) -> dict[Path, str]:
    cards = {}
    for doc in docs:
        category, stem = doc["id"].split(".")[0], doc["id"].split(".")[-1]
        cards[Path("mechanics") / category / f"{stem}.md"] = render(doc)
    return cards


def build_categories(docs: list[dict], taxonomy: dict[str, str]) -> dict[Path, str]:
    by_category: dict[str, list[dict]] = defaultdict(list)
    for doc in docs:
        by_category[doc["category"]].append(doc)
    cards = {}
    for category in sorted(by_category):
        members = sorted(by_category[category], key=lambda d: d["name"])
        lines = [frontmatter({"id": category, "name": display_name(category)}), "## Description", ""]
        lines += [taxonomy.get(category, "Not described in the source taxonomy."), ""]
        lines += ["## Mechanics", ""]
        lines += [f"- {doc['name']} ({doc['id']})" for doc in members]
        cards[Path("categories") / f"{category}.md"] = "\n".join(lines) + "\n"
    return cards


def build_games(docs: list[dict]) -> dict[Path, str]:
    by_game: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for doc in docs:
        for game in doc["example_games"]:
            by_game[game["title"]].append((doc["name"], doc["id"], game["note"]))
    cards = {}
    for title in sorted(by_game):
        entries = sorted(by_game[title], key=lambda item: item[1])
        lines = [frontmatter({"name": title}), "## Mechanics", ""]
        lines += [f"- {name} ({mid}) — {note}" for name, mid, note in entries]
        cards[Path("games") / f"{slugify(title)}.md"] = "\n".join(lines) + "\n"
    return cards


def build_relationship_reference(docs: list[dict]) -> dict[Path, str]:
    text = (SOURCE / "docs" / "relationship-semantics-and-direction.md").read_text(encoding="utf-8")
    semantics = section_map(text, "###")
    usages: dict[str, list[str]] = defaultdict(list)
    for doc in docs:
        for rel in doc.get("relationships") or []:
            usages[rel["type"]].append(f"- {doc['id']} → {rel['target']} ({rel['strength']})")
    cards = {}
    for rel_type in sorted(semantics):
        body = semantics[rel_type]
        lines = [
            frontmatter({"name": rel_type, "kind": "relationship type"}),
            "## Meaning",
            "",
            first_line(body, "Meaning:"),
            "",
            "## Direction Rule",
            "",
            first_line(body, "Direction rule:"),
            "",
            "## Usage",
            "",
        ]
        lines += sorted(usages.get(rel_type, []))
        cards[Path("reference") / f"{rel_type}.md"] = "\n".join(lines) + "\n"
    return cards


def build_difficulty_reference() -> dict[Path, str]:
    text = (SOURCE / "docs" / "difficulty-scale.md").read_text(encoding="utf-8")
    intro = text.split("## ")[0].split("\n", 1)[1].strip()
    axes = section_map(text, "##")
    lines = [frontmatter({"name": "difficulty", "kind": "scale"}), "## Scale", "", intro, ""]
    for axis, body in axes.items():
        lines += [f"## {axis}", "", "| level | meaning |", "| --- | --- |"]
        lines += [f"| {level} | {meaning} |" for level, meaning in bullets(body)]
        lines.append("")
    return {Path("reference") / "difficulty.md": "\n".join(lines) + "\n"}


def build_scope_reference() -> dict[Path, str]:
    text = (SOURCE / "docs" / "relationships-and-scope.md").read_text(encoding="utf-8")
    tables = markdown_tables(text)

    def clean(row: list[str]) -> list[str]:
        return [cell.strip().strip("`").strip() for cell in row]

    def pick(header: list[str], first_key: str) -> list[list[str]]:
        for table in tables:
            rows = [clean(row) for row in table]
            if rows[0] == header and rows[1] and rows[1][0] == first_key:
                return rows
        raise ValueError(f"таблица {header} с ключом {first_key} не найдена")

    def render_table(rows: list[list[str]]) -> list[str]:
        out = [f"| {rows[0][0]} | {rows[0][1]} |", "| --- | --- |"]
        return out + [f"| {row[0]} | {row[1]} |" for row in rows[1:]]

    lines = [frontmatter({"name": "scope-profile", "kind": "scale"})]
    lines += ["## Score Scale", ""] + render_table(pick(["Score", "Meaning"], "0")) + [""]
    lines += ["## Cost Fields", ""] + render_table(pick(["Field", "What To Consider"], "implementation_cost")) + [""]
    lines += ["## Risk Fields", ""] + render_table(pick(["Field", "What To Consider"], "networking_risk")) + [""]
    lines += ["## MVP Roles", ""] + render_table(pick(["Role", "Meaning"], "core")) + [""]
    return {Path("reference") / "scope-profile.md": "\n".join(lines) + "\n"}


def build_all() -> tuple[dict[Path, str], list[dict]]:
    docs = load_mechanics()
    taxonomy_text = (SOURCE / "docs" / "taxonomy.md").read_text(encoding="utf-8")
    taxonomy = section_map(taxonomy_text, "##")
    cards: dict[Path, str] = {}
    cards |= build_mechanics(docs)
    cards |= build_categories(docs, taxonomy)
    cards |= build_games(docs)
    cards |= build_relationship_reference(docs)
    cards |= build_difficulty_reference()
    cards |= build_scope_reference()
    return cards, docs


def count_bullets(text: str) -> int:
    return sum(1 for line in text.split("\n") if line.startswith("- "))


def verify(out: Path, docs: list[dict]) -> list[str]:
    problems: list[str] = []

    # 1. Механики: обратный разбор должен совпасть с исходным JSON.
    for doc in docs:
        category, stem = doc["id"].split(".")[0], doc["id"].split(".")[-1]
        path = out / "mechanics" / category / f"{stem}.md"
        if not path.exists():
            problems.append(f"нет карточки механики: {path}")
            continue
        back = parse(path.read_text(encoding="utf-8"))
        for issue in diff_report(doc, back):
            problems.append(f"{path}: {issue}")

    # 2. Категории: каждая механика упомянута ровно в одной категории.
    expected_per_category = Counter(doc["category"] for doc in docs)
    for path in sorted((out / "categories").glob("*.md")):
        actual = count_bullets(path.read_text(encoding="utf-8"))
        expected = expected_per_category[path.stem]
        if actual != expected:
            problems.append(f"{path}: механик {actual}, ожидалось {expected}")

    # 2б. У каждой категории есть описание из таксономии.
    for path in sorted((out / "categories").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if "Not described in the source taxonomy." in text:
            problems.append(f"{path}: нет описания категории")

    # 2в. В справке по сложности три оси по четыре уровня.
    difficulty = (out / "reference" / "difficulty.md").read_text(encoding="utf-8")
    for axis in ("Design Difficulty", "Implementation Difficulty", "Tuning Difficulty"):
        if f"## {axis}" not in difficulty:
            problems.append(f"reference/difficulty.md: нет оси {axis}")
    if difficulty.count("| easy |") + difficulty.count("| expert |") != 6:
        problems.append("reference/difficulty.md: уровни сложности не разобраны")

    # 3. Игры: сумма строк равна числу пар игра-механика.
    pairs = sum(len(doc["example_games"]) for doc in docs)
    actual_pairs = sum(count_bullets(p.read_text(encoding="utf-8")) for p in (out / "games").glob("*.md"))
    if actual_pairs != pairs:
        problems.append(f"games: пар {actual_pairs}, ожидалось {pairs}")

    # 4. Справочник связей: каждая связь попала ровно в один тип.
    usage = Counter(rel["type"] for doc in docs for rel in (doc.get("relationships") or []))
    for rel_type, expected in usage.items():
        path = out / "reference" / f"{rel_type}.md"
        if not path.exists():
            problems.append(f"нет справки по типу связи: {rel_type}")
            continue
        actual = count_bullets(path.read_text(encoding="utf-8"))
        if actual != expected:
            problems.append(f"{path}: связей {actual}, ожидалось {expected}")

    # 5. Имена файлов не должны сталкиваться между видами карточек.
    names: dict[str, list[str]] = defaultdict(list)
    for path in out.rglob("*.md"):
        names[path.stem].append(str(path.parent.name))
    for stem, owners in sorted(names.items()):
        if len(owners) > 1:
            problems.append(f"имя «{stem}» занято несколько раз: {owners}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать карточки хранилища из source/repo.")
    parser.add_argument("--out", type=Path, default=ROOT / "source" / "cards")
    args = parser.parse_args()

    cards, docs = build_all()
    for relative, text in cards.items():
        path = args.out / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    problems = verify(args.out, docs)
    kinds = Counter(relative.parts[0] for relative in cards)
    print("собрано: " + ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items())))
    if problems:
        print(f"проблем: {len(problems)}")
        for problem in problems[:20]:
            print(f"  - {problem}")
        return 1
    print("проверка пройдена")
    return 0


if __name__ == "__main__":
    sys.exit(main())
