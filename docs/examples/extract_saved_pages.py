"""Build offline text, table and navigation indexes from sanitized REA snapshots."""
import argparse
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

arguments = argparse.ArgumentParser(description=__doc__)
arguments.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2] / "private-export", help="Export directory containing pages/*.json")
ROOT = arguments.parse_args().root.resolve()
if not (ROOT / "pages").is_dir():
    arguments.error("The selected root must contain a pages directory")


class PageParser(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.text = []
        self.links = []
        self.link_stack = []
        self.forms = []
        self.current_form = None
        self.select = None
        self.option = None
        self.tables = []
        self.table_stack = []
        self.annotations = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("style", "script"):
            self.skip += 1
        if self.skip:
            return
        if tag in ("p", "div", "tr", "br", "h1", "h2", "h3", "li"):
            self.text.append("\n")
        if tag == "a":
            item = {"url": urljoin(self.base, a.get("href", "")), "text": [], "attributes": a}
            self.links.append(item)
            self.link_stack.append(item)
        if tag == "form":
            self.current_form = {"action": urljoin(self.base, a.get("action", "")), "method": a.get("method", "get").upper(), "fields": []}
            self.forms.append(self.current_form)
        if tag in ("input", "select", "textarea", "button"):
            item = {"tag": tag, "attributes": a}
            if self.current_form is not None:
                self.current_form["fields"].append(item)
            if tag == "select":
                item["options"] = []
                self.select = item
        if tag == "option" and self.select is not None:
            self.option = {"attributes": a, "text": []}
            self.select["options"].append(self.option)
        if tag == "table":
            table = {"attributes": a, "rows": [], "row": None, "cell": None}
            self.tables.append(table)
            self.table_stack.append(table)
        if tag == "tr" and self.table_stack:
            table = self.table_stack[-1]
            table["row"] = []
            table["rows"].append(table["row"])
        if tag in ("td", "th") and self.table_stack:
            table = self.table_stack[-1]
            cell = {"tag": tag, "attributes": a, "text": []}
            if table["row"] is not None:
                table["row"].append(cell)
            table["cell"] = cell
        notes = {k: v for k, v in a.items() if k in ("title", "original-title", "data-original-title", "data-content", "aria-label") and v}
        if notes:
            self.annotations.append({"tag": tag, **notes})

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag == "a" and self.link_stack:
            self.link_stack.pop()
        if tag == "form":
            self.current_form = None
        if tag == "select":
            self.select = None
        if tag == "option":
            self.option = None
        if tag in ("td", "th") and self.table_stack:
            self.table_stack[-1]["cell"] = None
        if tag == "tr" and self.table_stack:
            self.table_stack[-1]["row"] = None
        if tag == "table" and self.table_stack:
            self.table_stack.pop()

    def handle_data(self, value):
        if self.skip:
            return
        self.text.append(value)
        if self.link_stack:
            self.link_stack[-1]["text"].append(value)
        if self.option is not None:
            self.option["text"].append(value)
        for table in self.table_stack:
            if table["cell"] is not None:
                table["cell"]["text"].append(value)


def compact(value):
    return re.sub(r"\s+", " ", "".join(value)).strip()


index = []
for path in sorted((ROOT / "pages").glob("*.json")):
    page = json.loads(path.read_text())
    parser = PageParser(page["url"])
    parser.feed(page["html"])
    for link in parser.links:
        link["text"] = compact(link["text"])
    for form in parser.forms:
        for field in form["fields"]:
            for option in field.get("options", []):
                option["text"] = compact(option["text"])
    for table in parser.tables:
        table.pop("row")
        table.pop("cell")
        for row in table["rows"]:
            for cell in row:
                cell["text"] = compact(cell["text"])
    text = "\n".join(line for line in (re.sub(r"\s+", " ", x).strip() for x in "".join(parser.text).splitlines()) if line)
    name = path.stem
    (ROOT / "text").mkdir(exist_ok=True)
    (ROOT / "text" / (name + ".txt")).write_text(text + "\n")
    (ROOT / "data").mkdir(exist_ok=True)
    result = {"url": page["url"], "evidence_id": page["evidence_id"], "snapshot": str(path.relative_to(ROOT)), "text": text, "tables": parser.tables, "annotations": parser.annotations, "links": parser.links, "forms": parser.forms}
    (ROOT / "data" / (name + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    index.append({"snapshot": str(path.relative_to(ROOT)), "data": "data/" + name + ".json", "text": "text/" + name + ".txt", "url": page["url"], "status": page["status"], "table_count": len(parser.tables), "link_count": len(parser.links)})
(ROOT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n")
print(json.dumps({"saved_snapshots": len(index), "unique_urls": len({x['url'] for x in index})}))
