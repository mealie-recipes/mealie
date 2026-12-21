from mealie.services.recipe.pdf_markdown import (
    BlockquoteBlock,
    CodeBlock,
    HeadingBlock,
    HorizontalRuleBlock,
    InlineSpan,
    ListItemBlock,
    ParagraphBlock,
    parse_inline_markdown,
    parse_markdown_blocks,
)


def test_parse_inline_emphasis_and_strong() -> None:
    assert parse_inline_markdown("*italics*") == [InlineSpan("italics", italic=True)]
    assert parse_inline_markdown("_italics_") == [InlineSpan("italics", italic=True)]
    assert parse_inline_markdown("**bold**") == [InlineSpan("bold", bold=True)]
    assert parse_inline_markdown("__bold__") == [InlineSpan("bold", bold=True)]
    assert parse_inline_markdown("***both***") == [InlineSpan("both", bold=True, italic=True)]
    assert parse_inline_markdown("___both___") == [InlineSpan("both", bold=True, italic=True)]
    assert parse_inline_markdown("~~old~~") == [InlineSpan("old", strikethrough=True)]


def test_parse_inline_nested_and_mixed() -> None:
    spans = parse_inline_markdown("Mix **warm *salted* butter** gently.")
    assert spans == [
        InlineSpan("Mix "),
        InlineSpan("warm ", bold=True),
        InlineSpan("salted", bold=True, italic=True),
        InlineSpan(" butter", bold=True),
        InlineSpan(" gently."),
    ]


def test_parse_inline_preserves_non_flanking_and_escapes() -> None:
    assert parse_inline_markdown("2 * 3 = 6") == [InlineSpan("2 * 3 = 6")]
    assert parse_inline_markdown("snake_case_name") == [InlineSpan("snake_case_name")]
    assert parse_inline_markdown("10--15 minutes") == [InlineSpan("10--15 minutes")]
    assert parse_inline_markdown(r"\*literal\* and \_same\_") == [InlineSpan("*literal* and _same_")]
    assert parse_inline_markdown("unclosed *asterisk") == [InlineSpan("unclosed *asterisk")]


def test_parse_inline_code_and_links() -> None:
    assert parse_inline_markdown("Use `*not italic*` here") == [
        InlineSpan("Use "),
        InlineSpan("*not italic*", code=True),
        InlineSpan(" here"),
    ]
    assert parse_inline_markdown("See [the *source*](https://example.com/a_(b))") == [
        InlineSpan("See "),
        InlineSpan("the ", underline=True, link="https://example.com/a_(b)"),
        InlineSpan("source", italic=True, underline=True, link="https://example.com/a_(b)"),
    ]
    assert parse_inline_markdown("[bad](javascript:alert(1))") == [InlineSpan("bad")]
    assert parse_inline_markdown("![step *photo*](/api/media/x.png)") == [
        InlineSpan("step "),
        InlineSpan("photo", italic=True),
    ]


def test_parse_inline_html_formatting_tags() -> None:
    assert parse_inline_markdown("A <em>bit</em> of <strong>salt</strong><br/>now") == [
        InlineSpan("A "),
        InlineSpan("bit", italic=True),
        InlineSpan(" of "),
        InlineSpan("salt", bold=True),
        InlineSpan("\nnow"),
    ]
    assert parse_inline_markdown("<code>*raw*</code> and 1 < 2") == [
        InlineSpan("*raw*", code=True),
        InlineSpan(" and 1 < 2"),
    ]


def test_parse_markdown_blocks() -> None:
    src = (
        "# Heading\n\n"
        "First paragraph\nwith soft break.\n\n"
        "- Bullet one\n"
        "  - Nested bullet\n"
        "1. First step\n"
        "2. Second step\n\n"
        "> Chef tip\n\n"
        "---\n\n"
        "```\n*literal*\n```"
    )
    assert parse_markdown_blocks(src) == [
        HeadingBlock(level=1, text="Heading"),
        ParagraphBlock(text="First paragraph\nwith soft break."),
        ListItemBlock(ordered=False, number=0, indent_level=0, text="Bullet one"),
        ListItemBlock(ordered=False, number=0, indent_level=1, text="Nested bullet"),
        ListItemBlock(ordered=True, number=1, indent_level=0, text="First step"),
        ListItemBlock(ordered=True, number=2, indent_level=0, text="Second step"),
        BlockquoteBlock(text="Chef tip"),
        HorizontalRuleBlock(),
        CodeBlock(text="*literal*"),
    ]
