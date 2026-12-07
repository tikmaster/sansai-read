# sansai-read

Reads text protected by RMIT's "Sans AI" (Chrome extension 4.5.8) back into plain Unicode. It handles all three output modes: web HTML with an embedded cipher font, social-media text, and PDF.

Time from first opening the Sans AI page to a reader that passed every test: under 7 minutes.

## Use

```
pip install -r requirements.txt
python sansai_read.py protected.html
python sansai_read.py protected.pdf
python sansai_read.py - < pasted.txt
python sansai_read.py page-text.txt --font cipher.ttf
```

On first run, the three template fonts are downloaded from the extension's public Chrome Web Store package into `~/.cache/sansai-read` (set `SANSAI_CACHE` to change the location). No RMIT files are included in this repo.

## How each layer comes off

**Web.** Each character becomes a random private-use code point, and a per-document font draws those code points as the right letters. The outlines get about 2 units of jitter, random extra points, and shuffled contours, so no two fonts share bytes. Every glyph is still one of 77 template shapes, though. Rasterising each glyph on a 48 px em grid removes the jitter, and the nearest template bitmap (Hamming distance) gives the character. The font's own cmap then maps code points to text. The hidden notice block in the page is ignored.

**Social (LinkedIn, X).** This mode has no font. The extension swaps 24 Latin letters for Cyrillic look-alikes, scatters zero-width characters, and stores 2 to 4 character runs backwards inside right-to-left override marks so they still display forwards. These are all Unicode tricks, so the reader strips the invisibles, reverses each override run, and maps the look-alikes back.

**PDF.** The same cipher font is embedded as a subset. Glyphs are drawn one at a time in shuffled order at absolute positions. About 60% of them have an invisible decoy glyph on top, and an invisible notice is the only thing ordinary text extraction returns. The reader skips invisible text (render mode 3), which drops the decoys and the notice. It then reads the embedded font with the same glyph matcher and rebuilds lines from glyph positions.

## Verified

The test set was 630 documents produced by the extension's own code, with random text over the full 77-character set:

- 300 web documents, covering the regular, italic and sans styles, with both random and variation-code fonts
- 300 social texts
- 30 PDFs

All 630 decoded exactly. `python test_sansai_read.py` runs an offline check.

Rendered text was always readable by OCR, as RMIT notes. The encoding layer does not hold either.
