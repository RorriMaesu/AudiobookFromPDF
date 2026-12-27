# Fix a pronunciation across one book

The studio uses your book’s Key Terms sections to find medical vocabulary. Drive mode keeps the definitions silent. When you open a book with a recognized anatomy glossary and choose a supported narrator, a small set of voice-specific corrections takes effect for new previews and exports. Existing audio files stay as they were.

![A selected phrase in context with the original and corrected listening buttons.](screens/pronunciations.png)

## What happens automatically

Look for **Pronunciations · Auto** in the script panel. Open it and choose **Review automatic** to hear the original wording alongside the correction. The term list covers the entire book, even when you have selected one chapter.

- **Keep original** skips that term for the book, including after you change voices. **Restore automatic** brings the correction back for a supported narrator.
- **Turn off for book** disables the automatic set. **Turn on for book** restores it and respects individual exceptions. These buttons save the choice immediately.
- To replace the automatic reading with your own, edit **Read aloud as** and select **Apply to book**. A personal rule takes priority across voices. Removing the rule lets the automatic reading return unless you previously chose to skip it.

The studio looks for at least four different anatomy terms from a short recognition list and checks glossary evidence for each proposed correction. For example, *superior vena cava* supports the singular and plural forms. The program takes the spoken spelling from its built-in [voice settings](../studio/medical.py). Text in the PDF cannot supply automatic replacement instructions.

| Narrator | Eligible automatic terms |
| --- | --- |
| Mira and Rowan | *vena cava*, *venae cavae*, *chordae tendineae*, *Purkinje*, *sinoatrial*, *bronchi* |
| Microsoft Zira, US English | *Purkinje*, *chyme*, *ischemia*, *anastomoses*, *bradycardia*, *chordae tendineae* |
| Microsoft David, US English | The same six as Zira plus *diastole*, *precentral*, *disinhibition*, *cortices* and *plexuses* |
| Other voices | Manual rules and auditionable suggestions |

The sets come from listening to short paired recordings. They can still sound different in a longer sentence. In testing, one spelling for *ischemia* prompted a Qwen voice to spell out letters. The Windows voices benefited from a different spelling. Only the Windows set changes this word automatically.

## Try your own correction

1. Choose a narrator. Highlight a word or short phrase in the script and click **Pronunciations**. You can also open the dialog without selecting anything and type in **All terms**. Choose **Use** for a phrase that isn’t listed.
2. Check the match count and use **Prev** or **Next** to hear the term in different surroundings. The page number refers to the physical PDF page.
3. Compare **Original** with **Correction**. Both use the selected narrator. Original leaves out the rule you’re testing and keeps the others. Try editing **Read aloud as** if a syllable sounds rushed or the stress falls in the wrong place. The highlighted text shows what goes to the voice.
4. Select **Apply to book** to save. **Cancel** leaves the rules alone. A preview can cache a short audio clip without changing the selected take or exporting a chapter.
5. Choose **Create audiobook** for the chapters you want. With the same voice and settings the studio reuses unchanged recordings it still has on disk. A new spelling can also shift a nearby sentence break. Previous exports retain their audio.
6. To undo a personal correction, open **Pronunciations → My rules**, select it and choose **Remove rule**. Export again to hear the change. Original takes are reusable if they’re still cached.

Rules belong to this book. If you switch narrators, listen again. A spelling that works with Mira can sound quite different with Rowan or an installed Windows voice.

## Where the suggestions come from

| Filter | What you’ll find |
| --- | --- |
| Audio report | Differences grouped by the words the narrator was supposed to say. A partial difference such as *tendineae* can be grouped under *chordae tendineae*. Each recording contributes at most one flag for a given term. |
| Pronunciation guide | 225 editable English spellings plus suggestions built from longer glossary phrases. For *hyaline cartilage*, the studio preserves *hyaline* and suggests a reading for *cartilage*. Phrase suggestions require your approval. |
| Glossary | Headwords found in included narration. The studio handles labels such as *sinoatrial (SA) node* and *acetylcholine (ACh)* without treating the initials as new rules. PDF layouts vary, so some labels may be missed. |
| Automatic for this voice | The corrections available to the selected narrator, including any you chose to skip. |
| My rules | Saved corrections for this book, including rules entered in **Speech settings**. |

If a report is available, **Audio report → Fix pronunciation** opens a supported difference at the relevant passage. Listen before changing it. Whisper can mishear a perfectly good reading. The studio never uses Whisper’s guess as the replacement. Term discovery runs locally on the CPU and works without a transcript or another language model.

To compare several flagged recordings, use [Audio report → Recurring terms](11-Desktop.md#review-recurring-terms). Its counts can be lower than those in **Pronunciations** because the report leaves recordings with unrelated differences in individual review. You can try a correction without losing your place.

## What a rule actually changes

The left list counts written appearances in included text across the book, ignoring capitalization, or shows how many recordings were flagged. Select an entry to see the matches for the proposed rule on the right. That count respects your reading mode, saved edits, skipped passages and capitalization choice. It includes supported expansions such as *myocardial infarction* from *MI* when the chapter defines it. **In current selection** narrows the count to checked chapters and the chosen page range.

- Whole words and phrases match within a passage. The longer phrase wins when two rules start at the same word. A personal substitution never triggers another personal substitution. A phrase split between two extracted passages may need a script edit.
- *Vena cava* and *venae cavae* need separate rules. **Include other capitalizations** covers variants such as *Venae cavae*. Short codes, numbers and units such as *mmHg* require exact capitalization.
- Use a longer phrase if a word has two meanings. For a change in one place only, edit that passage in the script.
- A book can hold up to 512 personal rules. Enter up to 64 characters for the term and 120 for the spoken form. Use plain words without links or markup. Neither the PDF nor its printed spelling changes.

## Checks on a full-length textbook

The 1,347-page OpenStax Anatomy and Physiology 2e test PDF yielded 3,018 distinct glossary labels. In Drive mode, 2,974 of them appeared in the included text. Building the term list took about 0.2 seconds on the test desktop after import. This step runs on the CPU without loading a speech model or an LLM.

| Voice | Suggestions including phrases | Automatic term occurrences | Chapters affected | Recordings requiring synthesis if the original takes are cached |
| --- | ---: | ---: | ---: | ---: |
| Mira or Rowan | 445 | 147 | 12 | 125 of 16,402 |
| David | 448 | 154 | 9 | 140 of 16,404 |
| Zira | 448 | 127 | 9 | 112 of 16,402 |

These figures compare full-book narration plans with corrections off and on. The original plan had 16,400 recordings. Longer spellings can shift nearby sentence breaks. Several occurrences can share a recording. The counts describe spelling changes, not a measured error rate.

Audio testing included short previews with all four voices, a Mira comparison on physical PDF page 801 and a two-chapter Windows voice export. Choosing **Keep original** reused every cached recording in that export. The entire book was not synthesized for this comparison.

## Pronunciation references

The [editable spellings](../studio/medical.py) are prompts for a speech engine. They approximate English pronunciations, and a voice may interpret hyphens or stress differently. Try a few contexts before rendering a textbook. See the [OpenStax Key Terms layout](https://openstax.org/books/anatomy-and-physiology-2e/pages/19-key-terms) and the pronunciation references below. The app works offline without contacting these sites.

- **Voice comparisons** · [chyme](https://dictionary.cambridge.org/pronunciation/english/chyme) · [sinoatrial](https://dictionary.cambridge.org/us/pronunciation/english/sinoatrial) · [bronchi](https://dictionary.cambridge.org/pronunciation/english/bronchi) · [bradycardia](https://dictionary.cambridge.org/pronunciation/english/bradycardia)

- **Heart and circulation** · [chordae tendineae](https://www.collinsdictionary.com/us/dictionary/english/chorda-tendinea) · [vena cava](https://dictionary.cambridge.org/dictionary/english/vena-cava) · [venae cavae](https://dictionary.cambridge.org/pronunciation/english/venae-cavae) · [Purkinje fiber](https://dictionary.cambridge.org/pronunciation/english/purkinje-fiber) · [systole](https://dictionary.cambridge.org/pronunciation/english/systole) · [diastole](https://dictionary.cambridge.org/pronunciation/english/diastole) · [anastomoses](https://dictionary.cambridge.org/pronunciation/english/anastomoses) · [ischemia](https://dictionary.cambridge.org/us/pronunciation/english/ischemia) · [myocardial](https://dictionary.cambridge.org/us/pronunciation/english/myocardial) · [aorta](https://dictionary.cambridge.org/us/pronunciation/english/aorta)
- **Blood and immunity** · [erythrocyte](https://dictionary.cambridge.org/pronunciation/english/erythrocyte) · [phagocytosis](https://dictionary.cambridge.org/pronunciation/english/phagocytosis) · [leukocyte](https://dictionary.cambridge.org/us/pronunciation/english/leukocyte)
- **Tissues, cells and organs** · [epithelium](https://dictionary.cambridge.org/pronunciation/english/epithelium) · [cerebellum](https://dictionary.cambridge.org/pronunciation/english/cerebellum) · [mitochondria](https://dictionary.cambridge.org/pronunciation/english/mitochondria) · [duodenum](https://dictionary.cambridge.org/us/pronunciation/english/duodenum) · [esophagus](https://dictionary.cambridge.org/us/pronunciation/english/esophagus)

[Back to the Windows guide](11-Desktop.md)
