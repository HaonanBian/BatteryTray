"""Shared plain text for the WebView2 and classic update windows."""

import re


def clean_notes(text: str) -> str:
    """Returns the release notes as plain lines, without Markdown marks.

    A release body is Markdown: headings carry ``##``, lists carry ``-`` and
    emphasis carries ``**``. Shown as it comes from GitHub, the user reads
    the punctuation instead of the words. Headings lose their marks, list
    markers become a bullet, links keep their text, and blank runs collapse
    to one empty line.
    """
    cleaned: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if re.fullmatch(r"[-*_]{3,}", line):
            continue
        line = re.sub(r"^#{1,6}\s*", "", line)
        line = re.sub(r"^>\s?", "", line)
        line = re.sub(r"^\[(?:x|X| )?\]\s*", "", line)
        line = re.sub(r"^[-*+•]\s+", "· ", line)
        line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"<[^>]+>", "", line)
        line = line.replace("`", "").replace("**", "").replace("__", "")
        line = re.sub(r"(?<!\w)[*_]([^_*]+)[*_](?!\w)", r"\1", line)
        line = line.replace("~~", "").strip()
        if line:
            cleaned.append(line)
        elif cleaned and cleaned[-1]:
            cleaned.append("")
    while cleaned and not cleaned[-1]:
        cleaned.pop()
    return "\n".join(cleaned)
