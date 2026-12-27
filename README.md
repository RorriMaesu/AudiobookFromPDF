<div align="center">

# AudiobookFromPDF

**Listen to the lesson. Skip the links. Keep the recap.**

Windows desktop project &nbsp; · &nbsp; Local AI &nbsp; · &nbsp; Interactive prototype

[Try the listening studio](prototype/Listening-Studio.html) &nbsp; · &nbsp; [Explore the textbook study](docs/09-Textbook.md) &nbsp; · &nbsp; [Read the benchmarks](docs/10-Local-AI.md)

</div>

![The reading plan shows which textbook sections are included and estimates listening time as choices change.](docs/screens/reading-plan.png)

Imagine dropping a 1,347-page anatomy textbook into a Windows app and getting an audiobook you can actually follow on a long drive. No one spells out a web address. The explanations stay in the lesson. When a chapter ends, you hear the recap without sitting through a dictionary first.

**Current status** · The offline prototype is ready to explore. It uses a measured OpenStax chapter map, two synthetic voices and four locally recorded takes. General PDF drop, native Windows rendering and full-book export are in development planning. No installer is offered yet.

## Try the prototype

1. Download [Listening-Studio.html](prototype/Listening-Studio.html) using GitHub's raw-file download, or extract it from the repository ZIP. Open the saved file in a current desktop browser.
2. Choose **Drive** to keep lesson prose and chapter reviews, **Study** to add definitions and questions, or **Recaps** for a shorter review session. Use the switches to customize any preset.
3. Choose **Chapters** and try **Heart & circulation**. Adjust the estimated speaking rate. The book length updates as you change the plan.
4. Open **Narrator**, try Mira and Rowan, then compare takes A and B. **Save plan** downloads your choices as JSON. It does not make an audiobook yet.

The preview runs offline. It includes original speech examples and chapter metadata. The PDF, private reference recordings and AI models are excluded.

## What we measured

| OpenStax Anatomy and Physiology 2e | Local result |
| --- | ---: |
| PDF pages and chapter count | 1,347 pages · 28 chapters |
| Matched end-section headings | 136 of 136 |
| Interactive link boxes | 187, including 8 across page breaks |
| Glossary material identified | About 55,900 word-like units |
| Drive estimate at 150 words per minute | 50 hr 34 min |
| Estimated listening saved against all chapter regions | **11 hr 25 min** |

Those times come from extracted text. Tables, headings and pronunciation rules affect actual duration. The most revealing case was PDF page 50, where the glossary and the recap share a page. The reading plan switches at the heading instead of excluding the entire page.

## Choose a narrator by ear

![The narrator screen playing the second synthetic voice with take controls and a waveform of the selected recording.](docs/screens/narrators.png)

These are actual screenshots of the working HTML prototype. Both narrators read the same original passage based on the subject of [heart anatomy](https://openstax.org/books/anatomy-and-physiology-2e/pages/19-1-heart-anatomy). The synthetic voices were designed and rendered locally with Qwen3-TTS. No human voice was cloned for these examples.

<details>
<summary><strong>See chapter selection</strong></summary>

![Chapter selection with measured page ranges and time estimates.](docs/screens/chapters.png)

</details>

## How the Windows application will work

- **Read the PDF locally.** Use bookmarks, positioned text, recurring headings and OCR on the pages that need it.
- **Choose the spoken content.** Remove raw addresses. Treat ordinary definitions in the lesson differently from a list of terms at the end. Keep an undoable decision for each source span.
- **Ask a small model only when needed.** A local classifier can label uncertain material. It has no file or browser tools and cannot rewrite the book.
- **Generate in sections.** Keep a consistent narrator. Deliver the first finished chapter while the remaining queue runs. Restart from a checkpoint after an interruption.
- **Fix a line in context.** Compare recordings with the surrounding sentences and update chapter times without regenerating unaffected audio.
- **Export locally.** Plan for a chaptered M4B, ordered MP3 tracks, lossless masters and a private source map.

## Engineering notes

| Topic | Documentation |
| --- | --- |
| Product and editor | [Studio](docs/01-Studio.md) · [PDF to script](docs/02-Script.md) |
| Speech experiments | [Voice research](docs/03-Voices.md) · [Local models and rollout](docs/10-Local-AI.md) |
| Architecture | [Worker contracts and recovery](docs/04-Engineering.md) · [Storage and installation](docs/05-Storage.md) |
| Production | [Sound and export](docs/06-Audio.md) · [Acceptance tests](docs/08-Verification.md) |
| Textbooks | [Drive mode](docs/09-Textbook.md) · [Profile JSON](planning/drive-profile.json) · [Measured results](planning/local-results.json) |
| Roadmap | [Original roadmap](docs/07-Delivery.md) · [Prioritized textbook milestone](docs/10-Local-AI.md#revised-implementation-order) · [Issue backlog](planning/backlog.csv) |

The textbook milestone in documents 09 and 10 refines the original roadmap. Aim for one real chapter, verified exclusions and a playable correction before moving to larger models or optional ComfyUI workflows.

## Contributing safely

Use original fixtures and licensed synthetic samples. Keep PDFs, reference voices, weights, credentials and personal project data out of Git. The approved prototype contains four embedded synthetic demo clips. Review the release file list before publishing. Current source license is undecided. Review code, runtime, voice and weight licenses separately.

## Source and attribution

Chapter names and structure are derived from OpenStax, [Anatomy and Physiology 2e](https://openstax.org/details/books/anatomy-and-physiology-2e). The custom cover, demonstration script, interface and estimates are project materials. This independent project is unaffiliated with OpenStax. The screenshots show the prototype build only.

Access for free at openstax.org. [Anatomy and Physiology 2e](https://openstax.org/books/anatomy-and-physiology-2e/pages/1-introduction), OpenStax, © 2026 Rice University. The adapted chapter map and textbook-derived portions are shared under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The adaptation groups sections for listening and adds word counts. The textbook PDF is excluded.
