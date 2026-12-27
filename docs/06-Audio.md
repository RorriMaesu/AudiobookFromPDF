# 06 · Sound and export

The finished book should sound like one person reading in one room. Listen at the joins. A beautiful sentence followed by a sharp click or an abrupt change of pace still sounds stitched together.

## Three layers of quality control

| When | Automatic check | Response |
| --- | --- | --- |
| Immediately after synthesis | Decode, validate rate and frames, reject empty, non-finite or corrupt output | Preserve evidence, retry a bounded number of times |
| Before accepting a passage | Silence, abnormal duration, repeated phrases, clipping, likely omissions and speaker changes | Keep original, label issue, compare alternate take or ask for review |
| After mastering and encoding | Ordered chapters, marker placement, duration, levels, codec, tags, artwork, seek and complete decode | Leave old export intact on failure and identify the exact chapter or file |

**Initial thresholds to test.** Flag an unexpected rate change, effectively silent output, a run of near-full-scale samples, an internal silence over 1.5 seconds without an explicit break, or duration outside about 0.55–1.8 times the voice's expected time. Learn speaking rate from approved passages. Relax the thresholds for headings, numbers, poetry and very short dialogue. Never delete a breath solely on a waveform threshold.

### Does it say what the author wrote?

Run local ASR on a resampled copy. Compare against the resolved spoken text, without feeding that text to the verifier as a prompt. Normalize locale, punctuation, acceptable contractions and number equivalents. Keep original tokens for inspection. Align recognized words to expected words and flag substitutions, insertions, deletions and repeated clauses. An ASR disagreement is a lead, not proof.

- Always show mismatched digits, units, negations, people and glossary entries. “Can” and “cannot” may differ by one token and reverse the meaning. Never normalize those away.
- For longer passages, start review around 10% normalized word error or two consecutive missing content words. For short passages use direct spot checks. Proper names need a listener's decision or an approved spoken alias.
- Separate text errors from performance errors. ASR may accept a rushed question, a new accent or a whispered speech tag that sounds wrong. Compare loudness, tempo and optional speaker similarity to a baseline. Flag outliers. Never replace a voice on that evidence alone.
- Offer fast checks, full transcript comparison and a strict author review profile. When ASR is missing, label verification incomplete. No green “verified” state for an unrun test.

### The review inbox

Sort by missing or wrong words, corrupted output, speaker changes, timing, then cosmetic notes. Each item shows page and bounding box, script, detected words, reason, confidence, playback interval, neighboring clips and retry history. Allow acknowledge, edit, audition, retry or mark intentional. Recheck only relevant findings after an edit. Preserve accepted intent for that exact revision.

## Build one sample-accurate timeline

1. Preserve the native-rate take as lossless audio or float PCM. Store edit points as metadata. Do not run lossy encoders between synthesis and mastering. Do not remove embedded watermarks.
2. Choose one output rate per edition. A pure 24 kHz book can stay at 24 kHz for compatible targets. Use 48 kHz when required for mixed sources or delivery. Upsampling cannot restore lost frequencies. Use a tested high-quality resampler once on the production path.
3. Detect leading and trailing quiet regions, keep consonants and breaths, and let the editor move trim handles. Apply short fades only on safe quiet edges, typically 3–8 ms. Never blindly crossfade spoken words.
4. Represent each boundary as a desired **total** gap. Subtract existing retained edge silence and add only the missing pause. If there is too much silence, shorten only verified quiet material or flag the join. Use the most specific explicit author choice over all presets.
5. Build an edit list with section IDs, take digests, in/out samples, gain, fades and gap frames. Count actual resampled frames. Use 64-bit counts. Cumulative integer offsets determine chapter and transcript positions. Regenerate offsets after every accepted replacement.
6. Apply restrained gain across the book. Analyze a long representative program or the complete timeline. Use chapter-level correction for real outliers. Normalizing every line independently destroys dynamics. Keep an unprocessed master and a bypass comparison.
7. For personal listening, start with a configurable target near −19 LUFS integrated mono and a −2 dBTP ceiling. This is a product preset. Verify both on the decoded output. Use two-pass [FFmpeg loudness measurement](https://ffmpeg.org/ffmpeg-filters.html#loudnorm) where appropriate, inspect whether linear normalization was feasible and explicitly set output rate.
8. Stream the timeline to encoders or short temporary parts. Standard RIFF WAV size limits matter for long books. Use per-chapter files, RF64 or FLAC where needed. Never hold the whole book in RAM.

| Boundary | Starting total gap | Listener control |
| --- | ---: | --- |
| Within a sentence split for length | 0–120 ms | Keep a single natural clause boundary |
| Sentence | 220–350 ms | Shorten for urgent dialogue |
| Paragraph | 450–700 ms | Preserve reflection or mood |
| Scene | 900–1,400 ms | Save per scene |
| Chapter | 1,500–2,500 ms | Avoid doubling tail and head silence |

A page turn is never a pause by itself. Put a chapter break at the next chapter's actual opening. When several break types coincide, choose one gap. Never stack a paragraph, scene and chapter gap automatically.

## Export profiles

| Deliverable | Initial settings | Verification |
| --- | --- | --- |
| Complete M4B | AAC-LC mono, 96 kb/s starting point, chapter titles, cover and book metadata | Reopen with ffprobe, compare marker times, decode and seek in two target players |
| MP3 folder | One file per chapter, mono 128 kb/s default, optional 192 kb/s, ordered filenames and track tags | Verify sort order, tags, duration and complete decodability |
| Lossless masters | Per-chapter FLAC or WAV, preserve source detail, optional processed and raw sets | Frame counts, format, no clipping, file signatures |
| Reading companion | UTF-8 chapter list, optional text, SRT or WebVTT and private JSON time map | Monotonic cue boundaries and correct source links |
| Production report | Settings, voice credits, unresolved warnings, omissions, edit count, lengths and verification results | Redact local paths, reference data and private text in shareable version |

Store title, subtitle, author, narrator credit, series, series position, language, release year, publisher, rights, description, edition and cover. Where player support varies, mirror essential data in a small sidecar. Derive filenames with padded track numbers, sanitize Windows reserved names and punctuation, trim trailing spaces and dots, and detect collisions after Unicode normalization. Preserve the unsanitized chapter title in metadata.

### M4B engineering details

Create a UTF-8 [FFmetadata chapter file](https://ffmpeg.org/ffmpeg-formats.html#Metadata-1) with explicit rational timebase, start and end per chapter. Escape reserved characters in metadata and use structured process arguments. Encode the book from the continuous master to avoid per-chapter AAC priming gaps. Request a compatible MP4 audiobook muxer explicitly for staging files. Map audio, chapters, metadata and optional validated cover deliberately.

Measure after muxing. Require exactly the expected chapter count, ordered unique boundaries, a playable audio stream and duration matching the planned end within codec/container tolerance. Start with a 100 ms marker tolerance and 250 ms end tolerance. Investigate encoder delay, edit lists and player rounding before changing thresholds. Seek just before and after boundaries in representative Windows and phone players. Do a full decode to catch corruption near the end.

Re-encoding can change compressed bytes outside a pickup. Prove unchanged narration by comparing original accepted asset hashes and decoded timeline regions before global processing. A retake invalidates affected masters and offsets. It never requires synthesizing untouched chapters.

### Safe publication to disk

Freeze the selection manifest, validate coverage and rights warnings, calculate peak space, write a new same-volume staging edition, verify outputs, then promote to a new revision directory. Keep the previous export until the user explicitly replaces or removes it. If script edits arrive meanwhile, label the resulting export with its original revision and show newer changes separately. Allow draft previews with an omissions report. Never mark a partial book complete.

## Distribution matters

Owning a manuscript, having permission to use a voice, being allowed to use a model commercially and meeting a storefront's submission terms are four separate checks. Maintain a dated rights record with the project. Include an honest synthetic narration credit and let the author review disclosure language.

Amazon's [KDP virtual voice program](https://kdp.amazon.com/en_US/help/topic/GFAQU3LUEHCRB8KD) describes creating audiobooks from eligible eBooks within its own workflow. That does not establish acceptance of externally synthesized recordings. Review the destination's current [ACX submission rules](https://www.acx.com/help/article/what-are-the-acx-audio-submission-requirements) or other distributor terms before offering any platform badge. No automatic submission or guarantee of listing. Check the specific [FFmpeg build and redistribution obligations](https://ffmpeg.org/legal.html) separately.
