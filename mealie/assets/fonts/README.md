# PDF fonts

`RecipePdfRenderer` loads the fonts in this directory with `FPDF.add_font`.
Mealie ships the files so PDF export works without system fonts.

## Pre-existing fonts

`NotoSans-*.ttf` and `NotoSerif-*.ttf` cover Latin, Greek, and Cyrillic. They
carry no Hebrew glyphs. The Noto Project publishes them under the SIL Open
Font License 1.1.

## Hebrew fonts

`NotoSansHebrew-*.ttf` and `NotoSerifHebrew-*.ttf` come from the Google Fonts
repository at `https://github.com/google/fonts`. The Noto Project Authors own
the copyright at `https://github.com/notofonts/hebrew`.

| Output files | Source file | Source commit |
| --- | --- | --- |
| `NotoSansHebrew-*.ttf` | `ofl/notosanshebrew/NotoSansHebrew[wdth,wght].ttf` | `4c1913251a6dd1ba34a6ef4b7a630178d01b88ff` |
| `NotoSerifHebrew-*.ttf` | `ofl/notoserifhebrew/NotoSerifHebrew[wdth,wght].ttf` | `e15c6c27700f6171543fa80d772956492eef65e1` |

Full source file SHA-256 values:

```
7ef36a2c3593758cdb622e1bdef4f84523e92fbc3ccc667438dd80ff54c2de88  NotoSansHebrew[wdth,wght].ttf
93caef921360788dc3b0e32136bb26f16bc57717ec482d48fc7fd43820617165  NotoSerifHebrew[wdth,wght].ttf
```

The files at these commits match the `main` branch of `google/fonts`.

### Generation

The source files are variable fonts with `wght` and `wdth` axes. fpdf2 loads the
default instance. The renderer needs a Regular and a SemiBold weight. This
script pins `wght` and writes the name table for each output file:

```python
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

font = instantiateVariableFont(TTFont(source), {"wght": weight}, inplace=False, optimize=True)
name = font["name"]
for nid, value in (
    (1, family),
    (2, subfamily),
    (4, f"{family} {subfamily}"),
    (6, postscript),
    (16, family),
    (17, subfamily),
):
    name.setName(value, nid, 3, 1, 0x409)
    name.setName(value, nid, 1, 0, 0)
font.save(output)
```

Set `weight` to 400 for Regular and 600 for SemiBold. Set `family` to
`Noto Sans Hebrew` or `Noto Serif Hebrew`. The `wdth` axis keeps its default
value 100. The output files keep the variable font tables with one pinned
weight axis.

## License

`OFL.txt` holds the SIL Open Font License 1.1. The first copyright line covers
the pre-existing fonts. The second line covers the Hebrew fonts. The Google
Fonts directories ship identical license text, so one file covers every font
in this directory.
