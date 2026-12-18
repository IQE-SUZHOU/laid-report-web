from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urlencode


class EditorFormExtractor(HTMLParser):
    """Extract browser-style form pairs from the real editor template.

    Skips <template> rows so only rendered rows and controls are included;
    checkboxes without `checked` are omitted, exactly like a browser submit.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_form = False
        self.form_depth = 0
        self.template_depth = 0
        self.pairs: list[tuple[str, str]] = []
        self.textarea_name: str | None = None
        self.textarea_chunks: list[str] = []
        self.select_name: str | None = None
        self.select_options: list[str] = []
        self.select_selected: str | None = None

    def handle_starttag(self, tag, attrs):
        attributes = {name: (value if value is not None else "") for name, value in attrs}
        attr_names = {name for name, _ in attrs}
        if tag == "form":
            if self.in_form:
                self.form_depth += 1
            elif attributes.get("id") == "report-form":
                self.in_form = True
                self.form_depth = 1
            return
        if not self.in_form:
            return
        if tag == "template":
            self.template_depth += 1
            return
        if self.template_depth > 0:
            return
        if tag == "input":
            name = attributes.get("name")
            if not name:
                return
            kind = attributes.get("type", "text").lower()
            if kind in ("submit", "button", "reset", "file"):
                return
            if kind == "checkbox":
                if "checked" in attr_names:
                    self.pairs.append((name, attributes.get("value", "1")))
                return
            self.pairs.append((name, attributes.get("value", "")))
        elif tag == "textarea":
            self.textarea_name = attributes.get("name", "")
            self.textarea_chunks = []
        elif tag == "select":
            self.select_name = attributes.get("name", "")
            self.select_options = []
            self.select_selected = None
        elif tag == "option" and self.select_name is not None:
            value = attributes.get("value", "")
            self.select_options.append(value)
            if "selected" in attr_names:
                self.select_selected = value

    def handle_endtag(self, tag):
        if tag == "form" and self.in_form:
            self.form_depth -= 1
            if self.form_depth == 0:
                self.in_form = False
            return
        if not self.in_form:
            return
        if tag == "template":
            if self.template_depth > 0:
                self.template_depth -= 1
            return
        if self.template_depth > 0:
            return
        if tag == "textarea" and self.textarea_name is not None:
            self.pairs.append((self.textarea_name, "".join(self.textarea_chunks)))
            self.textarea_name = None
            self.textarea_chunks = []
        elif tag == "select" and self.select_name is not None:
            if self.select_selected is not None:
                value = self.select_selected
            elif self.select_options:
                value = self.select_options[0]
            else:
                value = ""
            self.pairs.append((self.select_name, value))
            self.select_name = None
            self.select_options = []
            self.select_selected = None

    def handle_data(self, data):
        if self.in_form and self.template_depth == 0 and self.textarea_name is not None:
            self.textarea_chunks.append(data)


def extract_form_pairs(html: str) -> list[tuple[str, str]]:
    parser = EditorFormExtractor()
    parser.feed(html)
    parser.close()
    return parser.pairs


def replace_value(
    pairs: list[tuple[str, str]], name: str, value: str
) -> list[tuple[str, str]]:
    replaced = False
    result = []
    for key, current in pairs:
        if key == name:
            result.append((key, value))
            replaced = True
        else:
            result.append((key, current))
    if not replaced:
        result.append((name, value))
    return result


def without_name(pairs: list[tuple[str, str]], name: str) -> list[tuple[str, str]]:
    return [(key, value) for key, value in pairs if key != name]


async def post_form(client, url: str, pairs, headers: dict[str, str] | None = None):
    request_headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if headers:
        request_headers.update(headers)
    return await client.post(
        url,
        content=urlencode(pairs).encode("utf-8"),
        headers=request_headers,
    )
