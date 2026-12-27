# 09 · Automatic textbook listening

**Design decision · 26 December 2026**  
Use document structure first, an optional local classifier for ambiguous material, then a separate narration engine. The app controls the queue and the files. A language model may label a passage. It cannot delete a chapter, open a link, run tools, alter the scientific content or send the book anywhere.

## What the reader experiences

1. **Drop the PDF.** The window shows “Recognizing chapters” and starts reading local metadata and native text. The entire book is selected. No prompt writing, page extraction, model names, installer commands or copy/paste.
2. **Start listening mode automatically.** A recognized textbook uses Drive. A novel keeps its narrative intact. Unknown documents get conservative cleanup. A brief, cancelable status panel shows the selected voice and settings. Once the user has chosen an output folder and accepted any needed voice pack on first run, use the last preferences and begin automatically. A visible option can require approval before each long job.
3. **Play a short preview while it works.** Start with the first complete lesson paragraph, skipping chapter furniture. Do not make the user wait for every chapter. Offer “Change voice,” “What did you skip?” and “Pause.” Use a text-only fallback if no voice is ready. Never start audible playback without user action.
4. **Get useful output early.** Finish, validate and make each chapter available independently. Offer one chapter, selected units, today's queue or the whole book. Resume automatically from the last complete passage. Create a chaptered M4B only after all selected chapters pass coverage checks. Keep chapter MP3s available for simple car stereos.
5. **Recover without hunting through a PDF.** “Skipped material” shows categories and representative excerpts by chapter. Restore one span, all terms, all review questions or the entire original selection. Reuse unchanged recordings. No click is needed per exclusion. Source content always stays available privately.

![Reading plan in the functioning prototype](screens/reading-plan.png)

## What the actual PDF revealed

OpenStax publishes the [chapter text](https://openstax.org/books/anatomy-and-physiology-2e/pages/19-1-heart-anatomy), [Key Terms](https://openstax.org/books/anatomy-and-physiology-2e/pages/12-key-terms), [Chapter Review](https://openstax.org/books/anatomy-and-physiology-2e/pages/12-chapter-review), [Interactive Link Questions](https://openstax.org/books/anatomy-and-physiology-2e/pages/12-interactive-link-questions) and [Review Questions](https://openstax.org/books/anatomy-and-physiology-2e/pages/12-review-questions) as distinct sections. The local PDF has enough evidence to find these sections without looking up a single page online during conversion.

| Measured feature | Result | How to use it |
| --- | ---: | --- |
| Pages / bookmarks | 1,347 / 409 | Resolve destinations to physical page and vertical position |
| Numbered chapters | 28 | PDF pages 23–1,320 contain the chapters in this copy |
| Key Terms / Chapter Review | 28 / 28 | Mute the first interval and resume at the second |
| Chapter reviews beginning below the top heading position | 27 of 28 | Never omit whole pages solely because they contain definitions |
| Review Questions / Critical Thinking Questions | 28 / 28 | Keep as optional study material |
| Interactive Link Questions | 24 | Do not require the heading in all chapters |
| Confirmed end-section heading matches | 136 of 136 | Exact heading text, page, typography and destination within 3 PDF points |
| In-lesson INTERACTIVE LINK boxes | 187 | All contained an address. Eight crossed a page boundary |
| Link annotations in the entire PDF | 5,852 internal, 475 URI | There are thousands of linked words worth keeping |
| Chapter-region lines with a visible address pattern | 326 | 188 in activity boxes, 136 in interactive questions, two elsewhere |
| Opening passages in activities worth inspecting | 20 candidates | Preserve standalone facts before instructions. Some openings introduce media and need a second check |

The native line and link scan took about 2.57 seconds locally after opening the file. A separate geometry and counting pass took about 0.64 seconds with previously extracted drawing boundaries. Neither measurement includes model loading, OCR, the initial drawing pass, the entire application's overhead or narration. The pilot used [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html) for measurement. Its AGPL/commercial licensing needs separate review before distribution. The planned .NET product can instead use PdfPig for positioned text, path evidence and bookmarks with a tested renderer.

### Four cases that break naive filtering

- **PDF 50.** Glossary entries fill both columns above a Chapter Review heading near y = 541 points. The review continues below it on that same page. PDF 51 begins with more review text before questions start. Cut at the heading's actual text box. A top running header already says “Chapter Review” and must never act as the boundary.
- **PDF 486–487.** One activity continues across a footer and page turn. Its web address is on the second page. Carry the activity's state across the break and stop at the horizontal closing rule before the next subsection.
- **PDF 843.** Chapter 19's glossary started on page 839. The recap starts about 75 points down page 843. Page 844 then contains two types of questions. One page-level label cannot express this.
- **PDF 203 and 791.** A website prompt outside an interactive box and a media reference embedded in a longer discussion survive an activity-only filter. Remove the web-only instruction or clause, preserve unrelated sentences on both sides, and recheck punctuation.

## How much listening is saved?

The estimates use one word-like token per sequence of letters or numbers with certain internal apostrophes or hyphens. They include some figure labels, learning objectives, tables and abbreviations. They exclude the front matter, references, index and repeated margin text. They are planning estimates, not finished spoken-word counts.

| Content in the 28 chapter bodies | Approximate units | At 150 words/minute |
| --- | ---: | ---: |
| Normal chapter regions, before two inline address fixes | 417,599 | 46 h 24 min |
| Chapter reviews | 36,984 | 4 h 07 min |
| Key Terms lists | 55,928 | 6 h 13 min |
| Three question categories combined | 37,470 | 4 h 10 min |
| Interactive boxes including their introductory text | 9,828 | 1 h 06 min |
| All chapter regions, before exclusions | 557,809 | 61 h 59 min |
| **Drive estimate** | **455,092** | **50 h 34 min** |
| **Difference** | **102,717** | **11 h 25 min** |

Drive counts the core plus recaps, removes seven visible address tokens outside boxed material and adds back 516 candidate introductory tokens from interactive boxes. The pilot identifies candidate passages, not a word-perfect final script. A later pass should catch instructions, credits, tables and wrapped URLs missed by a simple count. Independently rounded time columns may differ by a minute.

**Why progressive rendering matters.** At the earlier short Qwen measurement of 1.6764 seconds of rendering per second of audio, 50 h 34 min projects to about 84 h 46 min of generation before retries, mastering or verification. The 11 h 25 min cut would avoid about 19 hours of synthesis at that rate. A first chapter on the same settings could take about two hours. Render short sections immediately and benchmark a fast narration pack before assuming a whole textbook will finish overnight.

## Listening profiles

| Material | Drive, default for textbooks | Study | Recaps |
| --- | --- | --- | --- |
| Lesson prose, including definitions used in context | Keep | Keep | Skip |
| Chapter review summaries | Keep | Keep | Keep |
| End-of-chapter term lists | Skip | Include | Skip |
| Review, critical thinking and web questions | Skip | Include with addresses removed | Skip |
| Web-only activity instructions | Skip | Skip unless enabled | Skip |
| Meaningful science inside a callout | Keep the useful sentence | Keep | Skip |
| Clickable technical terms | Say visible words | Say visible words | Say when present |
| Raw URLs, tracking parameters, page numbers and running headers | Silent | Silent | Silent |

The prototype's Study preset includes all question categories. For production, add a separate web-dependent question switch so a car listener need not hear questions about an unseen animation. Treat skipped terms as optional glossary tracks. Build those tracks only when requested. A skipped glossary is still useful as a local spelling index for later pronunciation checks.

For a textbook without summaries, disable Recaps or offer the detected section endings. Never silently generate a new summary under the original author's name. A separate, explicitly labeled study aid could come later.

## Implementation in seven passes

### 1 · Recognize the book and selection

Read outlines, page labels, file metadata and a sample of native text. Verify a proposed textbook match by recurring heading sequences and body evidence. Detect OpenStax-like structure even if the file has been renamed. The title alone is insufficient. Do not apply a biology template to a novel with one chapter called “Key Terms.” Resolve the selected physical page spans first. An outline from outside a range may explain where a selected glossary starts, but no excluded text reaches narration.

### 2 · Recover a stable reading order

Keep page, normalized rectangle, source character range, style, baseline, link rectangles and a stable block ID. Detect furniture from recurrent positions and typography across odd/even pages. Band the page at full-width heading boundaries. Within each band read down the left column and then the right. Classify content inside that ordered region. Do not sort every line by y-coordinate across two columns.

If a heading spans only one column in another book, apply the boundary in the logical reading sequence. Confirm whether a new region really spans both columns. Keep a low-confidence block when uncertain. For scans, OCR only damaged or textless regions and resolve overlaps. Trial [Docling](https://github.com/docling-project/docling), [Granite Docling 258M](https://huggingface.co/ibm-granite/granite-docling-258M) or [PP-StructureV3](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/pipeline_usage/PP-StructureV3.en.md) only when geometry and local OCR fail.

### 3 · Learn the section template

Normalize case, whitespace, Roman or Arabic numbering and punctuation before matching a heading lexicon. Discover aliases such as Vocabulary, Terms to Know, Review and Practice, Chapter Summary and Self-Test. Require adjacent heading evidence, font role, sequence or a term/definition pattern. Repeated title-like headings in the top margin do not count.

On the reference copy, all 136 matched section headings use a 13-point semibold style near x = 72. These are observations to learn, never universal constants. A repeated template can be reused across chapters after confirming each destination. Unbookmarked PDFs need independent layout evidence. A confident match starts a new region. It ends at the next validated sibling, parent or selected-range boundary. If the ending is uncertain, retain the disputed text. Reset section state at a chapter boundary.

### 4 · Silence addresses without losing the lesson

- Never read annotation destinations, open a URL or request the content behind it. Most internal links should simply sound like the visible words.
- Reconstruct wrapped addresses within a reading region, including split domains, schemes, query strings, fragments, trailing line breaks and visible tracking codes. Link geometry can help join tokens. Keep a source-offset map. Never consume the start of the following paragraph or cross an unrelated column.
- Detect raw HTTP(S), www, bare domains with credible domain evidence, DOI and email strings. Remove the address span only. Balance punctuation and remove leftover empty parentheses. Protect decimals, dates, abbreviated names, gene symbols, pH and concentrations.
- A sentence whose sole purpose is visiting a site can be omitted. In a mixed passage, remove just the call to action. Preserve adjacent factual sentences, contraindications, negations, measurements and explanations. Never drop an entire paragraph simply because a link appears.
- Re-scan the actual spoken string after normalizing symbols and immediately before TTS. Quarantine an unresolved address span, log a finding and continue the rest of the book. A separate private reading companion can retain the source link.

### 5 · Ask a local classifier only when necessary

Group repeated uncertain structures by heading, layout, nearby text roles and list pattern. Sample examples from different chapters. Start with the high-value uncertainties such as a mixed activity, vocabulary sidebar or suspicious chapter ending. Reuse a decision only when its evidence still matches. Randomly audit later instances.

Give the classifier an opaque ID, preceding and following heading roles, position in the chapter, list and link features and a bounded excerpt. A 300–600 character sample often suffices for triage. Ask for a class, never a rewritten chapter. The app derives the permitted action. If a passage is mixed, split into sentences with IDs and classify only the likely directives. Never accept model-generated replacement biology.

### 6 · Protect completeness

Apply a policy to each span. Store the original text privately alongside source coordinates, evidence, selected class, action, reason, policy version and undo pointer. Every span must be spoken, intentionally skipped, structural, blank, linked to a joined span or unresolved. Validate no missing coverage or unintended duplication. Require review for unresolved essential content before marking final. Continue rendering other chapters.

Any unclear lesson defaults to inclusion after safe URL masking. Model or runtime failure changes the job to rules-only. Strange jumps in exclusion rates, a whole chapter disappearing, unexpected units removed or a missing recap stop the relevant automatic exclusion. Report issues once at the end instead of asking a question on each page.

### 7 · Speak, verify and deliver

Use one narrator anchor and stable pronunciation rules. Protect distinctions such as “afferent” and “efferent.” Read units and abbreviations using context. A Roman numeral in a chapter heading and the letters IV inside a clinical example need different handling. Treat the glossary as spelling evidence, never as automatic pronunciation authority.

Keep one reversible recording per sentence or short coherent group. Validate the final spoken script with local ASR and audio checks, reuse approved takes, and generate a private page-to-time index. Preserve short chapter markers, section navigation and per-chapter resume for long drives. Deliver a single book and an optional folder of ordered tracks. All interactions should be completed before driving.

## Release evidence

Run both the deterministic and optional AI paths. Require 28 correctly located glossaries and recaps, 24 interactive question starts, zero missing ordinary chapter openings, no spoken URL in an adversarial URL set and no unintended loss of author-written facts in a human-labeled mixed-content test. Include the eight cross-page boxes and page 50 in regression tests. Test an unbookmarked copy, a rotated scan, a different OpenStax subject, an unrelated publisher, a paper with citations, a novel, a glossary-only selection and a course handout.

The next engineering tasks and local benchmark are documented in [the model and release plan](10-Local-AI.md).

## Attribution and private use

Keep source credit in the book details and private manifest while muting raw addresses in narration. Do not send the original PDF or its narrated text to GitHub. A private listening copy and publishing an adaptation are different workflows. Review the [edition's preface](https://openstax.org/books/anatomy-and-physiology-2e/pages/preface) and the specific PDF notice before distributing textbook material.

Access for free at openstax.org. [Anatomy and Physiology 2e](https://openstax.org/books/anatomy-and-physiology-2e/pages/1-introduction), OpenStax, © 2026 Rice University. The adapted chapter map and textbook-derived portions are shared under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The adaptation groups sections for listening and adds word counts. The textbook PDF is excluded.
