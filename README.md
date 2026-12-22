# AK Book Works

**Turn your books into audiobooks and tidy Markdown, in English and తెలుగు. Free, and everything runs on your own Mac.**

![The Instant read tab with a Telugu story ready to read](docs/screenshot.jpg)

## What it does

- **📖 Audiobooks:** give it a PDF, EPUB, Word file, saved web page (.html) or plain text, and it makes an audiobook with a cover and numbered chapters. Save as MP3 files or one M4B. The folders work in Smart AudioBook Player on Android.
- **⚡ Instant read:** paste any text, or copy it anywhere on your Mac (a news story, a message), and hear it straight away. Good for web articles too. Telugu starts in about a second.
- **🗣 14 voices:** 12 English (American and British) and 2 Telugu (female and male).
- **✨ Book clean-up:** page numbers, running headers, contents pages, footnote numbers and links are left out of the audio.
- **📝 PDF to Markdown:** one tidy file per chapter plus a contents file, ready for Obsidian or AI study tools. Also reads PowerPoint, Excel, CSV and more.
- **📑 Study sections for big books:** law, medical or science books become parts › chapters › small files of about 1,500 words, each with a "where am I" line and search words such as *s.302*. Open the folder in Obsidian as a books vault, or give an AI just the section you need. A check confirms no text went missing.
- **🔍 Scanned books:** Apple's built-in scanner reads English pages. An optional scanner reads Telugu pages, including old print.
- **📚 Many at once, or automatic:** queue a pile of books, or drop files into a folder and let the app do the rest – even while it's closed, if you switch that on.

## What you need

- A Mac with an Apple chip (M1 or newer). Intel Macs and Windows don't work.
- macOS 15 (Sequoia) or later.
- About 6 GB of free disk space, and internet for the first installation.

## Install

1. Open **Terminal** (press ⌘ Space, type *Terminal*, press Return).
2. Copy this line, paste it into Terminal and press Return:

```bash
cd "$(mktemp -d)" && curl -fsSLO https://github.com/krushnaallam/ak-book-works/archive/refs/heads/main.tar.gz && tar -xzf main.tar.gz && zsh ak-book-works-main/install.sh
```

3. Wait until it says **✓ AK Book Works is ready**. It downloads about 1 GB, so the time depends on your internet.
4. Open **AK Book Works** from Applications or Spotlight. If macOS asks whether it may use your Documents folder, press **Allow**: that's where your Markdown is saved.

It doesn't ask for your password, and it keeps everything it downloads in its own folder. If the download stops halfway, run the same line again and it carries on.

**To upgrade,** quit the app and run the same line again. Your settings and books stay as they are.

## Telugu scanner (optional)

You only need this for *scanned* Telugu books or photos of Telugu pages. Telugu voices and ordinary Telugu text work without it.

The scanner, IndicOCR, is free, but its makers ask each person to accept their terms and fill in a short form first. In the app, open **Settings → Hugging Face sign-in** and follow the four steps there. It needs a free Hugging Face account and downloads about 1.8 GB.

## Privacy

Your books, text and audio never leave your Mac. The app uses the internet only to download what it needs: the voices, the Telugu scanner if you want it, and about 500 MB of extra files if you choose the *Docling* PDF reader in Settings. If you sign in to Hugging Face for the scanner, it also checks that sign-in.

## Where things are kept

| What | Where |
|---|---|
| Audiobooks | `Music/AK Book Works` |
| Markdown | `Documents/AK Book Works` |
| Study books (small sections) | `Documents/AK Book Works/Study Books` |
| The app's own files, voices and settings | `~/Library/Application Support/AK Book Works` |
| The auto-folder helper (only if you switch it on) | `~/Library/LaunchAgents/com.akbookworks.autosync.plist` |

You can change the first three in Settings.

## Remove it

Quit the app, then paste this into Terminal. It shows what will go and asks first. Your audiobooks and Markdown are kept.

```bash
cd "$(mktemp -d)" && curl -fsSLO https://github.com/krushnaallam/ak-book-works/archive/refs/heads/main.tar.gz && tar -xzf main.tar.gz && zsh ak-book-works-main/uninstall.sh
```

## Good to know

- An hour of English audio takes roughly 15 minutes to make on a recent Mac, and up to about twice that on older ones. Telugu is faster.
- Please use it for books you own or that are free to copy. Audiobooks of copyrighted books are for your own listening, not for sharing.
- It's a personal project, shared as it is, with no warranty. If something goes wrong, open an [issue](https://github.com/krushnaallam/ak-book-works/issues) and say what you did and what you saw. Please don't post your Hugging Face key or private documents there.

## Licence and credits

AK Book Works is free software under the [GNU AGPL v3](LICENSE): you may use, share and change it, and if you share a changed version you must share its code under the same licence.

The voices and tools it uses belong to their makers. **Telugu scanner: Built with IndicOCR from Bodhan AI / AI4Bharat.** English voices: Kokoro-82M by hexgrad. Telugu voices: indic-tiny-tts-telugu by Sulabh Katiyar, trained on AI4Bharat's Rasa dataset. See [CREDITS.md](CREDITS.md) for the full list.
