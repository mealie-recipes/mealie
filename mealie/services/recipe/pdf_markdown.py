from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_ASCII_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_INLINE_HTML_TAGS = frozenset({"em", "i", "strong", "b", "u", "del", "s"})

_FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$")
_HR_RE = re.compile(r"^[ \t]{0,3}(?:(\*[ \t]*){3,}|(-[ \t]*){3,}|(_[ \t]*){3,})$")
_HEADING_RE = re.compile(r"^[ \t]{0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_BLOCKQUOTE_RE = re.compile(r"^[ \t]{0,3}> ?(.*)$")
_UL_RE = re.compile(r"^([ \t]*)[-*+] +(.*)$")
_OL_RE = re.compile(r"^([ \t]*)(\d{1,9})[.)] +(.*)$")
_BR_RE = re.compile(r"^<br\s*/?>", re.IGNORECASE)
_CODE_TAG_RE = re.compile(r"^<code\s*>(.*?)</code>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"^<(/?)(em|i|strong|b|u|del|s)\s*>", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class InlineSpan:
    """A styled span of inline text produced by Markdown parsing."""

    text: str
    bold: bool = False
    italic: bool = False
    strikethrough: bool = False
    underline: bool = False
    code: bool = False
    link: str | None = None


@dataclass(frozen=True, slots=True)
class ParagraphBlock:
    text: str


@dataclass(frozen=True, slots=True)
class HeadingBlock:
    level: int
    text: str


@dataclass(frozen=True, slots=True)
class ListItemBlock:
    ordered: bool
    number: int
    indent_level: int
    text: str


@dataclass(frozen=True, slots=True)
class BlockquoteBlock:
    text: str


@dataclass(frozen=True, slots=True)
class CodeBlock:
    text: str


@dataclass(frozen=True, slots=True)
class HorizontalRuleBlock:
    pass


MarkdownBlock = ParagraphBlock | HeadingBlock | ListItemBlock | BlockquoteBlock | CodeBlock | HorizontalRuleBlock


@dataclass(slots=True)
class _TextNode:
    text: str


@dataclass(slots=True)
class _CodeNode:
    text: str


@dataclass(slots=True)
class _LinkNode:
    label: str
    url: str | None


@dataclass(slots=True)
class _ImageNode:
    alt: str


@dataclass(slots=True)
class _DelimNode:
    char: str
    length: int
    can_open: bool
    can_close: bool
    orig_length: int


@dataclass(slots=True)
class _HtmlTagNode:
    tag: str
    is_close: bool
    raw: str


@dataclass(slots=True)
class _EmphOpen:
    index: int
    style: str  # "bold", "italic", "strike", "underline", "code"


_InlineNode = _TextNode | _CodeNode | _LinkNode | _ImageNode | _DelimNode | _HtmlTagNode


def _is_punctuation(ch: str) -> bool:
    return ch in _ASCII_PUNCTUATION or unicodedata.category(ch).startswith("P")


def _flanking_flags(text: str, start: int, end: int) -> tuple[bool, bool, str, str]:
    before = text[start - 1] if start > 0 else " "
    after = text[end] if end < len(text) else " "
    before_ws = before.isspace()
    after_ws = after.isspace()
    before_punct = _is_punctuation(before)
    after_punct = _is_punctuation(after)

    left_flanking = (not after_ws) and ((not after_punct) or before_ws or before_punct)
    right_flanking = (not before_ws) and ((not before_punct) or after_ws or after_punct)
    return left_flanking, right_flanking, before, after


def _find_closing_backticks(text: str, start: int, count: int) -> int:
    pos = start
    n = len(text)
    while pos < n:
        if text[pos] == "`":
            end = pos
            while end < n and text[end] == "`":
                end += 1
            if end - pos == count:
                return pos
            pos = end
        else:
            pos += 1
    return -1


def _parse_bracketed_label(text: str, start: int) -> tuple[str, int] | None:
    """Parse `[label]` starting at `start` (the `[`), returning `(label, after_bracket)`."""
    n = len(text)
    depth = 1
    pos = start + 1
    while pos < n:
        ch = text[pos]
        if ch == "\\" and pos + 1 < n and text[pos + 1] in _ASCII_PUNCTUATION:
            pos += 2
            continue
        if ch == "`":
            tick_end = pos
            while tick_end < n and text[tick_end] == "`":
                tick_end += 1
            close = _find_closing_backticks(text, tick_end, tick_end - pos)
            if close != -1:
                pos = close + (tick_end - pos)
                continue
            pos = tick_end
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return text[start + 1 : pos], pos + 1
        pos += 1
    return None


def _parse_link_destination(text: str, start: int) -> tuple[str, int] | None:
    """Parse `(url ...)` starting at `start` (the `(`), returning `(url, after_paren)`."""
    n = len(text)
    if start >= n or text[start] != "(":
        return None
    pos = start + 1
    while pos < n and text[pos].isspace():
        pos += 1
    if pos >= n:
        return None

    if text[pos] == "<":
        pos += 1
        url_chars: list[str] = []
        while pos < n and text[pos] != ">":
            if text[pos] == "\n":
                return None
            if text[pos] == "\\" and pos + 1 < n and text[pos + 1] in _ASCII_PUNCTUATION:
                url_chars.append(text[pos + 1])
                pos += 2
                continue
            url_chars.append(text[pos])
            pos += 1
        if pos >= n or text[pos] != ">":
            return None
        pos += 1
        url = "".join(url_chars)
    else:
        url_chars = []
        paren_depth = 0
        while pos < n:
            ch = text[pos]
            if ch.isspace():
                break
            if ch == "\\" and pos + 1 < n and text[pos + 1] in _ASCII_PUNCTUATION:
                url_chars.append(text[pos + 1])
                pos += 2
                continue
            if ch == "(":
                paren_depth += 1
                url_chars.append(ch)
            elif ch == ")":
                if paren_depth == 0:
                    return "".join(url_chars), pos + 1
                paren_depth -= 1
                url_chars.append(ch)
            else:
                url_chars.append(ch)
            pos += 1
        url = "".join(url_chars)

    while pos < n and text[pos].isspace():
        pos += 1
    if pos < n and text[pos] in ('"', "'", "("):
        close_quote = ")" if text[pos] == "(" else text[pos]
        pos += 1
        while pos < n and text[pos] != close_quote:
            if text[pos] == "\\" and pos + 1 < n and text[pos + 1] in _ASCII_PUNCTUATION:
                pos += 2
            else:
                pos += 1
        if pos >= n:
            return None
        pos += 1
        while pos < n and text[pos].isspace():
            pos += 1

    if pos < n and text[pos] == ")":
        return url, pos + 1
    return None


def _safe_external_url(url: str) -> str | None:
    stripped = url.strip()
    if stripped.lower().startswith(("http://", "https://")):
        return stripped
    return None


def _consume_code_span(text: str, pos: int) -> tuple[_InlineNode, int]:
    n = len(text)
    tick_end = pos
    while tick_end < n and text[tick_end] == "`":
        tick_end += 1
    count = tick_end - pos
    close = _find_closing_backticks(text, tick_end, count)
    if close == -1:
        return _TextNode(text[pos:tick_end]), tick_end
    code = text[tick_end:close].replace("\n", " ")
    if len(code) >= 2 and code.startswith(" ") and code.endswith(" ") and code.strip(" "):
        code = code[1:-1]
    return _CodeNode(code), close + count


def _consume_link_or_image(text: str, pos: int) -> tuple[_InlineNode, int] | None:
    is_image = text[pos] == "!"
    bracket_start = pos + 1 if is_image else pos
    if bracket_start >= len(text) or text[bracket_start] != "[":
        return None
    bracketed = _parse_bracketed_label(text, bracket_start)
    if bracketed is None:
        return None
    label, after_bracket = bracketed
    dest = _parse_link_destination(text, after_bracket)
    if dest is None:
        return None
    node: _InlineNode = _ImageNode(label) if is_image else _LinkNode(label, _safe_external_url(dest[0]))
    return node, dest[1]


def _consume_inline_html(text: str, pos: int) -> tuple[_InlineNode, int] | None:
    if br_match := _BR_RE.match(text[pos:]):
        return _TextNode("\n"), pos + br_match.end()
    if code_match := _CODE_TAG_RE.match(text[pos:]):
        return _CodeNode(code_match.group(1)), pos + code_match.end()
    if tag_match := _HTML_TAG_RE.match(text[pos:]):
        is_close = bool(tag_match.group(1))
        tag = tag_match.group(2).lower()
        if tag in _INLINE_HTML_TAGS:
            return _HtmlTagNode(tag=tag, is_close=is_close, raw=tag_match.group(0)), pos + tag_match.end()
    return None


def _consume_delimiter(text: str, pos: int) -> tuple[_InlineNode, int]:
    ch = text[pos]
    n = len(text)
    end = pos
    while end < n and text[end] == ch:
        end += 1
    length = end - pos
    left_flank, right_flank, before, after = _flanking_flags(text, pos, end)
    if ch == "*":
        can_open, can_close = left_flank, right_flank
    elif ch == "_":
        can_open = left_flank and (not right_flank or _is_punctuation(before))
        can_close = right_flank and (not left_flank or _is_punctuation(after))
    else:
        can_open = length == 2 and left_flank
        can_close = length == 2 and right_flank

    if can_open or can_close:
        return _DelimNode(ch, length, can_open, can_close, length), end
    return _TextNode(text[pos:end]), end


def _tokenize_inline(text: str) -> list[_InlineNode]:
    nodes: list[_InlineNode] = []
    buf: list[str] = []
    pos = 0
    n = len(text)

    def flush_text() -> None:
        if buf:
            nodes.append(_TextNode("".join(buf)))
            buf.clear()

    def append_node(node: _InlineNode) -> None:
        if isinstance(node, _TextNode):
            buf.append(node.text)
        else:
            flush_text()
            nodes.append(node)

    while pos < n:
        ch = text[pos]

        if ch == "\\" and pos + 1 < n and (text[pos + 1] in _ASCII_PUNCTUATION or text[pos + 1] == "\n"):
            buf.append(text[pos + 1])
            pos += 2
            continue

        if ch == "`":
            node, pos = _consume_code_span(text, pos)
            append_node(node)
            continue

        if (ch == "[" or ch == "!") and (consumed := _consume_link_or_image(text, pos)) is not None:
            node, pos = consumed
            append_node(node)
            continue

        if ch == "<" and (consumed := _consume_inline_html(text, pos)) is not None:
            node, pos = consumed
            append_node(node)
            continue

        if ch in ("*", "_", "~"):
            node, pos = _consume_delimiter(text, pos)
            append_node(node)
            continue

        buf.append(ch)
        pos += 1

    flush_text()
    return nodes


def _resolve_emphasis(nodes: list[_InlineNode]) -> tuple[dict[int, list[_EmphOpen]], dict[int, list[str]], set[int]]:
    """
    Match CommonMark emphasis/strikethrough delimiters and inline HTML formatting tags.

    Returns `(opens_at, closes_at, matched_html_indices)`.
    """
    opens_at: dict[int, list[_EmphOpen]] = {}
    closes_at: dict[int, list[str]] = {}
    matched_html: set[int] = set()

    delim_stack: list[int] = []
    openers_bottom: dict[str, int] = {}

    for idx, node in enumerate(nodes):
        if isinstance(node, _DelimNode):
            if node.can_close:
                while node.length > 0:
                    bottom = openers_bottom.get(node.char, 0)
                    match_pos = None
                    for stack_i in range(len(delim_stack) - 1, -1, -1):
                        cand_idx = delim_stack[stack_i]
                        if cand_idx < bottom:
                            break
                        cand = nodes[cand_idx]
                        if not isinstance(cand, _DelimNode) or not cand.can_open or cand.char != node.char:
                            continue
                        if node.char in ("*", "_") and (cand.can_close or node.can_open):
                            if (cand.orig_length + node.orig_length) % 3 == 0 and (
                                cand.orig_length % 3 != 0 or node.orig_length % 3 != 0
                            ):
                                continue
                        if node.char == "~" and (cand.length < 2 or node.length < 2):
                            continue
                        match_pos = stack_i
                        break

                    if match_pos is None:
                        openers_bottom[node.char] = idx
                        break

                    opener_idx = delim_stack[match_pos]
                    opener = nodes[opener_idx]
                    assert isinstance(opener, _DelimNode)
                    if node.char == "~":
                        use = 2
                        style = "strike"
                    elif opener.length >= 2 and node.length >= 2:
                        use = 2
                        style = "bold"
                    else:
                        use = 1
                        style = "italic"

                    opener.length -= use
                    node.length -= use
                    opens_at.setdefault(opener_idx, []).append(_EmphOpen(opener_idx, style))
                    closes_at.setdefault(idx, []).insert(0, style)

                    # Drop unmatched openers between the matched pair.
                    del delim_stack[match_pos + 1 :]
                    if opener.length == 0:
                        delim_stack.pop()

            if node.can_open and node.length > 0:
                delim_stack.append(idx)

    html_stack: list[tuple[int, str]] = []
    for idx, node in enumerate(nodes):
        if not isinstance(node, _HtmlTagNode):
            continue
        if not node.is_close:
            html_stack.append((idx, node.tag))
            continue
        for stack_i in range(len(html_stack) - 1, -1, -1):
            open_idx, open_tag = html_stack[stack_i]
            if open_tag == node.tag:
                style = {
                    "em": "italic",
                    "i": "italic",
                    "strong": "bold",
                    "b": "bold",
                    "u": "underline",
                    "del": "strike",
                    "s": "strike",
                }[open_tag]
                opens_at.setdefault(open_idx, []).append(_EmphOpen(open_idx, style))
                closes_at.setdefault(idx, []).insert(0, style)
                matched_html.add(open_idx)
                matched_html.add(idx)
                del html_stack[stack_i:]
                break

    return opens_at, closes_at, matched_html


def parse_inline_markdown(text: str) -> list[InlineSpan]:
    """Parse inline CommonMark/GFM Markdown into merged `InlineSpan` segments."""
    if not text:
        return []

    nodes = _tokenize_inline(text)
    opens_at, closes_at, matched_html = _resolve_emphasis(nodes)

    spans: list[InlineSpan] = []
    counts = {"bold": 0, "italic": 0, "strike": 0, "underline": 0, "code": 0}

    def emit(
        segment: str,
        *,
        force_code: bool = False,
        link: str | None = None,
        extra_bold: bool = False,
        extra_italic: bool = False,
        extra_strike: bool = False,
        extra_underline: bool = False,
    ) -> None:
        if not segment:
            return
        span = InlineSpan(
            text=segment,
            bold=counts["bold"] > 0 or extra_bold,
            italic=counts["italic"] > 0 or extra_italic,
            strikethrough=counts["strike"] > 0 or extra_strike,
            underline=counts["underline"] > 0 or extra_underline or (link is not None),
            code=counts["code"] > 0 or force_code,
            link=link,
        )
        if spans and (
            spans[-1].bold == span.bold
            and spans[-1].italic == span.italic
            and spans[-1].strikethrough == span.strikethrough
            and spans[-1].underline == span.underline
            and spans[-1].code == span.code
            and spans[-1].link == span.link
        ):
            prev = spans[-1]
            spans[-1] = InlineSpan(
                text=prev.text + span.text,
                bold=prev.bold,
                italic=prev.italic,
                strikethrough=prev.strikethrough,
                underline=prev.underline,
                code=prev.code,
                link=prev.link,
            )
        else:
            spans.append(span)

    for idx, node in enumerate(nodes):
        if idx in closes_at:
            for style in closes_at[idx]:
                counts[style] = max(0, counts[style] - 1)

        if isinstance(node, _TextNode):
            emit(node.text)
        elif isinstance(node, _CodeNode):
            emit(node.text, force_code=True)
        elif isinstance(node, _DelimNode):
            if node.length > 0:
                emit(node.char * node.length)
        elif isinstance(node, _HtmlTagNode):
            if idx not in matched_html:
                emit(node.raw)
        elif isinstance(node, _ImageNode):
            for inner in parse_inline_markdown(node.alt):
                emit(
                    inner.text,
                    force_code=inner.code,
                    extra_bold=inner.bold,
                    extra_italic=inner.italic,
                    extra_strike=inner.strikethrough,
                    extra_underline=inner.underline,
                )
        elif isinstance(node, _LinkNode):
            for inner in parse_inline_markdown(node.label):
                emit(
                    inner.text,
                    force_code=inner.code,
                    link=node.url,
                    extra_bold=inner.bold,
                    extra_italic=inner.italic,
                    extra_strike=inner.strikethrough,
                    extra_underline=inner.underline,
                )

        if idx in opens_at:
            for opener in opens_at[idx]:
                counts[opener.style] += 1

    return spans


def _is_block_boundary(line: str) -> bool:
    if not line.strip():
        return True
    if _HR_RE.match(line) or _HEADING_RE.match(line) or _BLOCKQUOTE_RE.match(line):
        return True
    if _UL_RE.match(line) or _OL_RE.match(line):
        return True
    if fence := _FENCE_RE.match(line):
        fence_str, info = fence.groups()
        if not (fence_str.startswith("`") and "`" in info):
            return True
    return False


def parse_markdown_blocks(text: str) -> list[MarkdownBlock]:
    """Parse block-level Markdown into paragraphs, headings, lists, blockquotes, code blocks, and rules."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    blocks: list[MarkdownBlock] = []
    paragraph_lines: list[str] = []

    def flush_paragraph() -> None:
        if paragraph_lines:
            blocks.append(ParagraphBlock("\n".join(paragraph_lines)))
            paragraph_lines.clear()

    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]

        if not line.strip():
            flush_paragraph()
            i += 1
            continue

        if fence := _FENCE_RE.match(line):
            fence_str, info = fence.groups()
            if not (fence_str.startswith("`") and "`" in info):
                flush_paragraph()
                fence_char = fence_str[0]
                fence_len = len(fence_str)
                close_re = re.compile(rf"^[ \t]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")
                code_lines: list[str] = []
                i += 1
                while i < n and not close_re.match(lines[i]):
                    code_lines.append(lines[i])
                    i += 1
                if i < n:
                    i += 1
                blocks.append(CodeBlock("\n".join(code_lines)))
                continue

        if _HR_RE.match(line):
            flush_paragraph()
            blocks.append(HorizontalRuleBlock())
            i += 1
            continue

        if heading := _HEADING_RE.match(line):
            flush_paragraph()
            hashes, content = heading.groups()
            cleaned = re.sub(r"(?:^|[ \t]+)#+$", "", (content or "").strip()).strip()
            blocks.append(HeadingBlock(level=len(hashes), text=cleaned))
            i += 1
            continue

        if bq := _BLOCKQUOTE_RE.match(line):
            flush_paragraph()
            quote_lines = [bq.group(1)]
            i += 1
            while i < n and (next_bq := _BLOCKQUOTE_RE.match(lines[i])):
                quote_lines.append(next_bq.group(1))
                i += 1
            blocks.append(BlockquoteBlock("\n".join(quote_lines)))
            continue

        if ul := _UL_RE.match(line):
            flush_paragraph()
            indent_raw, item_text = ul.groups()
            indent_level = min(len(indent_raw.expandtabs(4)) // 2, 4)
            item_lines = [item_text]
            i += 1
            while i < n and not _is_block_boundary(lines[i]):
                item_lines.append(lines[i].strip())
                i += 1
            blocks.append(ListItemBlock(ordered=False, number=0, indent_level=indent_level, text="\n".join(item_lines)))
            continue

        if ol := _OL_RE.match(line):
            flush_paragraph()
            indent_raw, num_str, item_text = ol.groups()
            indent_level = min(len(indent_raw.expandtabs(4)) // 2, 4)
            item_lines = [item_text]
            i += 1
            while i < n and not _is_block_boundary(lines[i]):
                item_lines.append(lines[i].strip())
                i += 1
            blocks.append(
                ListItemBlock(ordered=True, number=int(num_str), indent_level=indent_level, text="\n".join(item_lines))
            )
            continue

        paragraph_lines.append(line)
        i += 1

    flush_paragraph()
    return blocks
