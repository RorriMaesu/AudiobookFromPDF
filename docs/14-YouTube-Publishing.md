# In-App YouTube Channel Sign-In & Automated AI Publishing

**AudiobookFromPDF** can take any digital PDF all the way from text extraction to a published YouTube study video with **zero cloud AI fees** and **zero manual copy-pasting**:

1. **Audiobook** (Qwen3-TTS GPU narration + ACE-Step 1.5 auto-balanced music at −19 LUFS)
2. **1080p Study Video** (Qwen3-VL 4B Visual Director + Z-Image-Turbo / FLUX.2 art + synced 220 DPI PDF diagrams + live captions & waveform)
3. **AI Copywriter & 4-Candidate Vision Thumbnail Lab** (`Qwen3-VL 4B` writes titles, description, tags, playlist name & evaluates 4 `1280×720` thumbnails at mobile-feed scale)
4. **Automated 9-Point QA Gate** (blocks publishing automatically if `QA-Report.txt` flags a `FAIL`)
5. **Resumable YouTube Publishing** (8 MB chunked MP4 upload + winning AI thumbnail + auto-created/ordered playlist + synced English `.srt` captions + duplicate-safe ledger)

---

## 1. Secure Desktop Sign-In (RFC 8252 PKCE + Windows DPAPI)

Open **YouTube video (`Ctrl+Y`) → Tab 2: Channel & Auto-Publish**.

![Channel and Auto-Publish tab showing YouTube sign-in, automation controls, CC BY-NC-SA compliance banner, AI Copywriter, and 4 Vision-ranked thumbnail candidates.](screens/youtube-publish.png)

- **Zero plain-text credentials:** Both your Google OAuth Desktop client and your YouTube refresh token are encrypted at rest inside `<Library>/credentials/` using Windows **DPAPI (`CryptProtectData`)**, tied strictly to your Windows user account. Any OAuth token pattern is also automatically redacted from diagnostic logs.
- **Standard browser sign-in:** Clicking **Sign in with YouTube** opens a temporary local loopback listener (`http://127.0.0.1:<port>/callback`) with PKCE `S256`, opens your normal browser to Google's official channel picker (supporting personal channels and Brand Accounts), and returns automatically to the app.
- **Sign out anytime:** Revokes the token with Google and wipes the local encrypted vault.

### Built-in 5-Step Guided Setup Wizard (2 minutes, 100% free)

Because Google requires each personal app installation to authorize through a Google Cloud project (until a shared verified app client is published), **AudiobookFromPDF** includes a built-in **Guided Setup Wizard** (**YouTube video (`Ctrl+Y`) → Tab 2: Channel & Auto-Publish → Guided setup…**) that removes the technical guesswork:

![Guided 5-step YouTube Setup Wizard showing deep-link buttons, Downloads auto-detection, DPAPI encryption, and paste fallback.](screens/youtube-wizard.png)

1. **Step 1 — Create Free Project:** Click **Open Google 'New Project' Page ↗**, name it `AudiobookFromPDF` (one-click **Copy** button included), and click **Create**. *(YouTube Data API v3 is 100% free with no paid charges; if Google asks you to select an existing billing account, you can select it to create the project and optionally unlink billing right afterward.)*
2. **Step 2 — Enable YouTube API:** Click **Open YouTube Data API v3 Page ↗**, confirm `AudiobookFromPDF` is selected in the top bar, and click **Enable**.
3. **Step 3 — Authorize Your Channel Email:** Click **1. Open Google Auth Setup ↗** → **Get Started** → App name `AudiobookFromPDF` → Audience: **External** → **Create**. Then click **2. Open Test Users Page ↗** → **+ Add users** and add the **exact Gmail address that owns your YouTube channel** *(especially important if your channel uses a different Gmail than your Google Cloud login!)*.
4. **Step 4 — Download & Auto-Import Key File:** Click **Open Clients Page ↗** → **+ Create client** → Application type: **Desktop app** → **Create** → click **Download JSON** right in the popup *(Google hides secrets after you close that popup; if you missed it, click the client → `(i)` Additional information → `+ Add secret` → Download JSON)*. Return to AudiobookFromPDF — the wizard **automatically detects `client_secret_*.json` in your `Downloads` folder** and offers one-click **Import & Encrypt Now** (using Windows DPAPI and deleting the plaintext download), plus drag-and-drop and manual paste support.
5. **Step 5 — One-Time YouTube Studio Check & Sign In:** Click **Sign in with YouTube →**, pick your YouTube channel (personal or Brand Account), and click **Continue / Allow**.

> **Two Quick YouTube Studio Tips for Beginners**
> - **Videos longer than 15 minutes & Custom AI Thumbnails:** Complete YouTube's free one-time phone verification under **YouTube Studio → Settings → Channel → Feature eligibility → Intermediate features**.
> - **Private vs Public uploads:** For Google Cloud projects created after July 28, 2020, YouTube keeps API-uploaded videos **Private** until the project passes Google's free [YouTube API Services Compliance Audit](https://support.google.com/youtube/contact/yt_api_form). Even before auditing, AudiobookFromPDF uploads your full 1080p MP4, AI-chosen thumbnail, AI title/description/tags, chapters, `.srt` captions, and adds it to your book series playlist automatically, then gives you a **1-click Open in YouTube Studio ↗** button to flip Private → Public.
> - **OpenStax / CC BY-NC-SA 4.0 Compliance:** When a non-commercial license is detected in your PDF, AudiobookFromPDF locks the required `Access for free at openstax.org` and `CC BY-NC-SA 4.0` attribution into the description. Keep YouTube monetization **OFF** on non-commercial study channels.

---

## 2. Book-Series Playlists (Auto-Created on Video 1, Reused Automatically)

On your first uploaded chapter of a book (e.g., Chapter 13 of *Anatomy and Physiology 2e*), AudiobookFromPDF automatically creates one clean book-level playlist (`Anatomy and Physiology 2e — Full Audiobook + Synced Diagrams`) and links its exact `playlist_id` in `<BookDir>/youtube_series.json`. Every future chapter you publish from that book automatically appends to that exact same playlist with zero duplicates (and auto-recreates/relinks if you ever delete the playlist on YouTube).

---

## 2. Local AI Copywriter & Vision Thumbnail Lab

Click **✦ Generate AI copy & 4 thumbnails** inside **Channel & Auto-Publish** (or enable **Full Auto**):

- **AI Copywriter (`studio/youtube_ai.py`):** Uses local **Qwen3-VL 4B Instruct** (or a clean rule-based fallback on CPU-only PCs) to draft:
  - **3 ranked SEO titles** (`<= 100` chars) with 1-click switching and manual editing
  - **Above-the-fold study hook** + prominent companion study link (e.g., *Osteon — Anatomy in dimension*) in the opening lines
  - **4–5 grounded learning bullets** derived from the chapter's spoken content
  - **Clickable `0:00` YouTube Chapter Timestamps** + targeted tags (`<= 500` chars) + `#hashtags` + locked CC attribution
- **4-Candidate Vision Thumbnail Lab (`studio/thumbnail_lab.py`):** Renders four distinct `1280×720` (`< 2 MB` JPEG) thumbnails per chapter:
  1. **Hero Editorial** — Bold left title + glowing chapter artwork + chapter pill
  2. **Diagram Study Split** — Bold study headline + real 220 DPI extracted OpenStax PDF diagram card on the right
  3. **Bold Mobile Centerpiece** — Oversized phone-readable hook over full-bleed artwork
  4. **Alternate Scene** — Secondary chapter artwork with right-aligned editorial framing
  - **Qwen3-VL 4B Vision Judge** inspects all four at mobile-feed scale (`480×270`), scores mobile legibility and visual appeal (`1–10`), and automatically selects the **★ AI Pick** while letting you click any card to override.

---

## 3. Resumable Publishing, Playlists, Captions & Update-in-Place

- **8 MB Chunked Resumable Uploads (`studio/youtube_publish.py`):** Uploads stream in 8 MB HTTP `Content-Range` chunks with live MB/s progress, automatic retries, and saved session URIs so an interrupted upload resumes where it left off.
- **Full Post-Upload Automation:** Sets the winning custom thumbnail, finds or creates the book's **YouTube Playlist** in chapter order, and uploads our sample-accurate English **`.srt` closed captions** track.
- **Duplicate-Safe Publish Ledger:** Tracks uploaded chapters per book in `<BookDir>/youtube_uploads.json` so re-running batches never uploads duplicate chapters — and enables **Update metadata & thumbnail** to refresh titles, descriptions, or thumbnails on YouTube in seconds without re-uploading the MP4.
- **One-Click Full Auto:** Turn on **Automatically create a YouTube video** (Tab 1) + **Automatically publish to YouTube** (Tab 2) — the main studio button updates to **Create + publish to YouTube**, chaining narration → music → 1080p video → 9-point QA → AI copy & thumbnail pick → YouTube upload in a single click.
