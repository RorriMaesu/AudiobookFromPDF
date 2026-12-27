# 02 · From PDF to script

A PDF page is a drawing surface. Even a perfect narrator sounds ridiculous when the script says “Chapter Four, page forty-two” in the middle of a sentence. The importer's most important output is a reviewable reading order.

## Keep three representations

| Layer | Immutable evidence | Editable decisions |
| --- | --- | --- |
| Source | PDF fingerprint, physical index, label, page rotation, raw glyphs or OCR words and boxes | Selected pages, crop regions, corrections and exclusions as overlays |
| Script | Ordered source spans, original text and transform versions | Display text, spoken form, role, emphasis, pauses, pronunciation and joins |
| Performance | Actual input sent to each engine, reference version, audio hash and duration | Active take, trim, boundary pause, chapter ordering and export edition |

Each transform emits an input-to-output map. A spoken phrase can reference several rectangles across pages. A deliberately added credit has an author-created source ID. An omitted line retains a reason and an undo action. Never overwrite the source PDF.

## Selection semantics

- Physical mode uses one-based page positions. Support `3`, `5-12`, `1, 4-8, 11`, `18-`, All and a thumbnail selection. Parse spaced or Unicode dashes. Validate against the document, deduplicate overlaps and sort into book order. Reject reversed ranges, zero, missing endpoints where ambiguous and out-of-range positions. Reordering is a separate action.
- Printed mode uses PDF page labels where present. Support Roman numerals and prefixed labels. A label can occur twice. Show candidate thumbnails and require a choice. If labels are absent, let the user calibrate from a known page and preview the offset for each section. Never infer a single offset across restarted numbering.
- Show “PDF 17 of 214 · printed 9” in the editor. Store physical indices internally once with a documented zero-based convention. All human views are one-based. Save the explicit resolved set and original selection expression.
- By default read only selected spans. A sentence cut by a range boundary gets a warning and an explicit option to include the rest with a highlighted scope change. Never read across a missing page. Start a new section or insert a labeled break at each gap.
- Bookmarks and headings outside the selection may supply structural labels. They cannot silently append spoken words. Do not use excluded page text as language-model context without explicit opt-in. An excerpt can start halfway through a chapter.
- Show coverage as selected pages, intentional blanks, excluded pages, unresolved pages and pages contributing speech. Empty selection or zero speakable words ends with a diagnosis before starting TTS.

## Extraction pipeline

1. **Open defensively.** Fingerprint the original, record size and page count, detect password or permission restrictions and request a password in memory when allowed. Do not bypass protection. Keep a linked copy by default and offer a managed copy on the selected volume. Recheck the fingerprint before relinking or resuming after change.
2. **Sample cheaply.** Obtain outlines, labels, rotation, crop boxes, fonts and native words. Sample the beginning, middle, end and page types for warnings, then classify each selected page individually. A mostly digital book can contain three scanned inserts.
3. **Recover physical order.** Normalize rotations and coordinate origins into a consistent page rectangle. Group glyphs into words and lines, recover columns and identify full-width headings between bands. Compare candidate orders. Preserve coordinates for highlight and override. [PdfPig](https://github.com/UglyToad/PdfPig) exposes bookmarks and positioned text. Evaluate its [layout analysis tools](https://github.com/UglyToad/PdfPig/wiki/Document-Layout-Analysis) against hand-ordered fixtures.
4. **Route scans locally.** Use [PDFium](https://pdfium.googlesource.com/pdfium/+/refs/heads/main/public/fpdfview.h) for bounded rasterization in an isolated process. Start at 300 dpi for OCR with a per-page pixel cap around 25 megapixels, deskew and rotate when supported. Run [Tesseract](https://github.com/tesseract-ocr/tesseract) with installed language packs, retaining word boxes and confidence. Release raster buffers immediately after analysis.
5. **Resolve overlaps.** If a page has a searchable layer and a scanned image, compare text quality and bounding boxes. Choose one reading per region. A scanned figure caption can need OCR on an otherwise digital page. Never append the entire OCR transcript underneath native text.
6. **Classify blocks.** Prose, dialogue, heading, running title, folio, footnote, endnote, figure, caption, list, table, code, equation, marginalia, blank or unresolved. Every block gets a disposition and source link. Provide keyboard reorder, split/merge and a numbered page overlay.
7. **Propose the script.** Apply reversible whitespace, ligature and line-break fixes, then pronunciation rules. Show before/after text and the block ledger. Freeze a script revision for each render batch so edits cannot be mixed into an earlier recording.

### Starting thresholds to calibrate

These are initial test parameters. They are not measured guarantees. Flag sparse pages under 40 printable characters when imagery covers most of the page, malformed font mappings above 2% replacement glyphs, or obvious duplicated text. An illustrated title page can legitimately be sparse. Never assume “blank” from word count alone.

Treat header/footer candidates in the top or bottom 10% as likely furniture only when normalized strings recur in stable positions on at least three pages and 60% of comparable pages. Compare odd and even pages independently. Mask changing page numbers during matching. Require extra evidence on short excerpts. Preserve a chapter title repeated at the start of its actual chapter. Show examples before applying a removal rule.

For OCR, start review at usable word confidence below 80 on a 0–100 scale, ignoring non-word sentinel values. Highlight uncertain names, digits, punctuation and negations. Confidence scores vary by engine. If two plausible column orders disagree, render a visual reading order for correction before final approval.

## Reading policy by content

| Source feature | Default | Available correction |
| --- | --- | --- |
| Contents pages | Use for navigation evidence, propose exclusion from narration | Read as written or keep chapter names only |
| Front matter | Keep meaningful foreword, preface and dedication | Mark half-title, notices, index, bibliography or credits individually |
| Notes and citations | Retain substantive notes, group by chapter with a return cue when mapped | Inline, after paragraph, after chapter, skip markers only or explicitly omit |
| Figures | Preserve captions. Flag image-only content | Author-written description, deliberate silence or exclusion |
| Tables | Offer row-by-row reading with repeated column labels for simple tables | Approved prose description, appendix, skip, or manual ordering |
| Lists | Group related items, respect nesting and ordered numbers | Set pause, speak bullets, remove decorative marks |
| Equations, code and URLs | Flag and preserve the literal source | Approved spoken form, spell out, link label or deliberate omission |
| Verse, prayer or quotations | Preserve line structure and deliberate repetition | Set line spacing, switch voice or retain narrator |
| Sidebars and study questions | Place after the relevant paragraph and flag ambiguity | Move to chapter end or a separate section |

Never invent what a diagram shows. Separate exact reading from author-approved adaptation. A later optional local language model may suggest corrections with a diff. It cannot silently rewrite a sentence, alter a number or erase a disputed claim.

## Chapter reconstruction

1. Prefer explicit user markers, then a trustworthy outline with monotonic destinations, then corroborated contents entries, then heading typography and patterns such as Part, Act, Prologue, Chapter and Appendix.
2. Score candidates by agreement. An outline entry plus a matching heading at the destination is strong evidence. A centered large line alone is weak. Reject contents entries that all point to the same page unless actual within-page positions differ.
3. Resolve each boundary to a block or sentence ID. A chapter can start midway down a page. Separate the title displayed in a player from what is spoken. Avoid reading the same title twice. Preserve nested part and chapter labels internally.
4. Offer a manual outline with drag, rename, split, merge, move, exclude and speak-title controls. If no reliable chapters exist, use one section per contiguous page run. Optional time-based divisions occur at paragraph boundaries and are labeled as generated sections.
5. For a changed PDF, create a new edition. Match sections by normalized text, adjacent anchors and structure. Surface ambiguous repetitions and moved blocks. Reuse recordings only when the resolved synthesis inputs still match.

## Pronunciation is an editorial feature

Keep typography on the page. Use a second field for what the narrator should say. Apply the most specific approved match in order of occurrence, passage, chapter, book, optional series dictionary, then general locale. At equal priority choose the longest matching token sequence. Offer case sensitivity, whole-word boundaries, exclusions and previews. Never recursively feed generated replacements back into the same rule set.

| Text on page | Spoken instruction | Trap to catch |
| --- | --- | --- |
| Dr. Lee read pp. 9–12. | Doctor Lee read pages nine through twelve. | Avoid a false break after Dr. |
| The sample weighed 2.5 mg. | The sample weighed two point five milligrams. | Never silently turn milligrams into grams |
| Chapter IV | Chapter four | “IV” in a clinical sentence may be different |
| 3/4 | Ask whether it means a fraction or a date | Use the book's locale and context |
| I read it yesterday. I read every morning. | Audition each tense separately | A global replacement can break the second sentence |
| Jyotisha, Turya, Yehoshua | Present an audition with an author-entered spoken alias | Do not prescribe a preferred pronunciation |
| Light- followed by house on the next line | Join only with evidence for “lighthouse” | Keep real compounds and minus signs intact |

Allow phonemes only for adapters with verified support. Otherwise use plain spoken aliases. Escape untrusted engine tags so a literal “[laugh]” or markup example in a book cannot direct the voice. Store pause events outside the words. A rule edit previews affected occurrences, locked takes and incremental cost before any generation.

## What becomes one recording

Split on natural sentence boundaries, then dialogue turns and paragraph edges. Protect initials, decimals, abbreviations, ellipses, quotes and names. Start around 8–24 seconds of predicted speech, typically 20–60 words, shortened for dialogue. Each adapter enforces its own token limit with safety margin. Split long sentences at clause boundaries. If no safe boundary exists, request a manual split.

A logical sentence remains independently addressable even if several sentences share one audio take. Start with one sentence or short coherent group per request. Compare continuity to a longer grouped take on the same passage. Never send the previous spoken sentence as part of the target to fake context. If context is supported separately, include it in the cache identity and bound its reach.

### A hard completeness rule

Every selected source block must be accounted for exactly once as narrated, intentionally excluded with a reason, structural only, attached to another block, blank or unresolved. Joins link to all original spans. Intentional repeats carry an explicit repeat event. Show a ledger grouped by page. A complete final edition requires zero unresolved source spans and one current accepted recording for every required spoken group.
