# AK Book Works – what's new

## 2.0.0 – Where is what
- **A small guide for your AI:** every converted book now has a file called *00 - Where is what*. It lists every chapter and
  topic with the file it is in, so an AI reads one small file and then opens just the part it needs. Even a law book of 2,300
  pages gets a guide of only a few thousand tokens. The Claude connection uses the same lists.
- **Chapters in books without bookmarks:** scans and older PDFs often have no list of chapters inside. The app now finds them
  from the printed contents page and from the chapter headings on the pages.
- **Tidier topics:** lines printed at the top of every page (*Chapter XI*) no longer turn into topics.
- **Red and bronze, and dark by default:** a flat, matte look without shine, with a matching logo. Prefer light, or the same as
  your Mac? Choose it in *Settings → Dark mode and colours*. Each big update brings new colours; keep a favourite there too.
- **Fits your screen:** the window opens at a size that suits your Mac, uses the full width, and remembers the size you choose.
- **Auto size for the small files:** the app now decides where to cut. Each topic gets a file of its own, short topics stay
  together and very long ones are cut. Prefer a fixed number of words? Untick *Auto size* on *Books → Markdown*.
- **Fewer buttons:** buttons for a book appear when you tap it, and *Stop*, *Undo* and *Clear* only when there is something to
  stop, undo or clear.
- **Auto folder: Done means done.** An original moves to *Done* only when its Markdown and audiobook are both finished. If
  something went wrong it goes to *Not converted*, and *Try again* picks it up from there.
- **No silent gaps in audiobooks:** a sentence the voice can't say is tried again; if it still fails, the book is finished and
  the sentence is listed in *Not read aloud.txt*.
- **Faster ebooks:** reading an EPUB takes about half the time.
- **More private:** the app's window can only open files from the app's own folders, not from the rest of your home folder.

## 1.8.0 – Any book to Markdown, and your AI can read them
- **Ebooks and much more:** EPUB, Kindle (.mobi, .azw, .azw3, .prc), FB2, Word, PowerPoint, Excel, OpenDocument, web pages,
  comics, subtitles and notebooks, for Markdown and for audiobooks. Books locked by a shop can't be read.
- **Books → Markdown comes first:** drop in any book and get clean files, chapter by chapter. Copyright pages, contents,
  adverts and the index move to one *Left out* note, and a check confirms that every word of the chapters was saved.
- **Connect Claude:** one button lets Claude list your books, open one small section, search all of them or convert a new one.
  Other AI apps that support MCP can use the same connection.

## 1.7.0 – A new look
- **New logo:** the open book now has cream pages and a gold cover, and a glowing sound wave rises from it, under the
  AK monogram. It stays clear even at the small sizes in the Dock and Finder. If you chose your own logo in Settings,
  it's kept.
- **Fresher colours:** a deeper header with a faint sound-wave pattern, softer page backgrounds, warmer step numbers,
  sleeker buttons and a richer night mode.
- **Rounded headings** in the app window, to match the logo.

## 1.6.1 – Clearer scanned pages
- **No more run-together words:** on some scanned books (tables of cases, contents pages) the PDF reader used to glue
  words together – *StatecannotSeekReference*. Each page is now checked against the PDF's own text, and a page that
  came out glued (or with much less text) is read again in a way that keeps the spaces. Pages that were already fine
  are left exactly as they were. The note after converting says how many pages were fixed.

## 1.6.0 – Study sections and a books vault
- **Small study sections:** *PDF → Markdown* can now split a big book into **parts › chapters › small files** of about
  1,500 words each (you choose the size). Made for law, medical and science books: ask Claude for just the section you
  need and it reads a few thousand tokens instead of the whole book.
- **Easy to find:** every file starts with a line saying the book, part, chapter and pages, links back to its chapter and
  the book's contents, and has search words – for an Act, *Section 302* and *s.302* (or *Article 21*, *Art. 21*). Bold
  section lines in bare Acts become real headings, so Obsidian's outline and search show them.
- **Nothing missed:** each book's contents note checks that every word read from the PDF is in the files, and lists
  pages that had no text (pictures or blank pages) or less text than the PDF – worth a look.
- **A books vault:** study books go to their own folder (*Documents › AK Book Works › Study Books*, or one click for
  *Google Drive › Obsidian Books*). Open it in Obsidian as a second vault; a *My books* note lists every book.
- **New editions are kept:** converting the same PDF again moves the older copy into *Older versions* – nothing is deleted.
- **Auto folder when the app is closed:** a new switch lets a tiny helper make books from the auto folder even when
  AK Book Works isn't open. It checks every 2 minutes, steps aside the moment you open the app, and is off unless you
  turn it on. A Mac notification says when each book is ready.
- **A calmer look:** quieter labels, outlined choices, shorter page descriptions, progress bars in the lists, and a
  *Study books* button at the bottom of the window.
- *Make audiobook* on a study book's contents note reads the whole book, in order.

## 1.5.1 – First public release
- **Free and open source:** AK Book Works is now on GitHub for everyone, with a one-step installer for Apple silicon Macs.
- **Telugu scanner in one press:** Settings → *Hugging Face sign-in* now has a **Download the Telugu scanner** button.
  It shows how far it is, and carries on where it stopped if the internet drops.
- **More private:** the anonymous usage statistics of the window toolkit and of the voice engine (Microsoft's ONNX Runtime
  could send the Mac model and macOS version, never any text) are switched off. The app also only answers its own window:
  web pages, other programs and other people's accounts on the same Mac can't use it.
- The Telugu voice is fixed to one tested version, and downloads are checked before they are used.
- **No silent audiobooks:** if a voice is missing and can't be downloaded, recording stops with a clear message.
- **Safer quitting:** the app now also asks before quitting in the middle of *Make audiobook now*, and a background book
  cut off by quitting no longer leaves a half-made copy behind.
- **Folders:** a typed folder may start with ~, a folder on an external drive works straight away, and a folder that
  isn't a full path is refused instead of ending up inside the app.
- Photos and scans that can't be read now say when the Telugu scanner still has to be downloaded.
- If macOS doesn't let the app use your Documents folder, the window still opens and tells you how to fix it.
- **Tidier window:** the page uses more of the window, so all the tabs fit on one row, and the time on the Instant read
  player is easier to see in light mode.
- New **Credits** card in *Help* for the people whose voices and tools make this possible.

## 1.5.0 – Instant read
- **Hear any text straight away:** the new **⚡ Instant read** tab reads pasted text aloud in a moment – no book,
  no saving. Telugu starts in under a second; English in one to two seconds.
- **📋 Read what I copied:** copy text anywhere on the Mac (a Telugu news story, a WhatsApp message, a web page),
  then press this one button – it pastes and starts reading.
- **Telugu first:** Telugu words, numbers and dates are read by the Telugu voice; whole English sentences inside
  Telugu text go to the English narrator. Web links, e-mail addresses, emoji and Wikipedia-style [1] marks are
  skipped, and a typed | or || counts as a full stop.
- **A proper player:** play/pause, ↺ 10 and 10 ↻, and tap the bar to jump. It keeps reading smoothly while the
  rest is made, and **Play it again** starts over at the end.
- **Light on the Mac:** only a few minutes are made ahead of you, the sound is deleted when you stop, start another
  reading or quit, and the Mac can still go to sleep after a reading ends. Up to about 50 minutes is read at a
  time – for longer texts, **📖 Make it an audiobook** sends the text to *One book*.

## 1.4.1 – Free up space
- **Delete books you've copied to your phone:** *My files* has a new **Free up space** card. Tick one book or
  several (or **Select all**) – each shows its chapters, size and date – then press **Delete the ticked books**.
  The app shows exactly what will go and asks first.
- **Trash or for good:** books go to the Mac's Trash, so you can still get them back – or choose
  **Delete for good** to free the space at once (it then shows how much space your Mac has free).
- **Safe by design:** only books in your Audiobooks folder are listed, a book that is being recorded can't be
  deleted, and nothing outside that folder can be touched.
- *Show the book folder* no longer makes an empty folder again after a book was deleted, and the list buttons say
  so when a finished book's files were deleted.

## 1.4.0 – A fresh, easier window
- **New look:** a slim top bar instead of the big banner, cleaner cards with numbered steps, and the tabs now
  stay at the top while you scroll. Empty players and boxes stay hidden until there is something in them.
- **One book on one screen:** the text is on the left, the voice and the *Make audiobook* button on the right,
  so there is much less scrolling.
- **Live status button** (top right): shows what is being made – e.g. "⏳ Working: 2 audiobooks". Press it to
  jump straight to that list (or to *My files* when nothing is running).
- **Make it in the background:** on *One book*, put the checked text on the *Many books* list – with its name,
  author and cover – and start the next book straight away.
- **Find and replace:** fix a word a scan misread all through a book in one go (*Count* shows where it is;
  *Undo replace* puts it back).
- **Show chapters:** see the chapter files the audiobook will have before you record it.
- **Save text** keeps the checked text as a Markdown file, and **Start over** clears the screen for a new book.
- **Lists:** tap a row and the buttons light up – new **▶ Play** (listen right there), *Show file*, *Do sooner*,
  *Try again*, *Stop this one*, *Remove*, plus **📂 Open the folder** for the whole list.
- **My files:** a count of everything you've made, *Show in Finder*, *Open* a Markdown file in your usual app,
  and **Make audiobook** from any saved Markdown file. M4B audiobooks are listed too.
- **PDF → Markdown:** the result appears only after converting, the preview leaves out the technical details
  block, and the full text has a copy button.
- **Settings:** the *Save settings* button stays in view at the bottom; the logo and Hugging Face sign-in are
  tucked into their own sections. **Help** is now a set of easy cards. Quick folder buttons at the bottom.
- **Fixes:** pressing *Stop* right as a book starts no longer shows an error, and leaves no empty file or
  folder behind (also after the app was closed mid-book). *Make audiobook* on a study pack's *Contents* file
  now reads the whole book, not the contents list. A new book no longer keeps the last book's author and cover.
  *Pause all* shows the same on every list. After *Save settings*, *PDF → Markdown* uses the new Markdown folder.

## 1.3.1 – Better audiobooks from old scanned Telugu books
- **Archive scans are re-read properly.** Many old Telugu books (e.g. from the Internet Archive) carry hidden text
  made by another scanner, which is usually full of wrong letters. The app now spots this and reads every page
  again with its own Telugu scanner, which is far more accurate.
- **No more page clutter in the audio:** page numbers, running titles (the book name at the top of every page)
  and headers are left out exactly, using what the Telugu scanner sees on the page.
- **Chapter and section titles** found by the scanner become chapter breaks. Telugu chapter titles are now
  recognised properly (before, the Telugu vowel signs made them look like junk). A verse metre's name printed
  above a poem ("మత్తకోకిల.—", "కందము") stays inside its chapter, and a part title is joined to its first
  chapter ("మూడవ భాగము · 1. నిజమయిన వివాహము"). English books are unchanged.
- **Words split at the end of a line are joined back** (old books split words without a hyphen), checked against
  the book's own words – so the voice no longer pauses in the middle of a word. This also works when a word is
  split across two pages, and words broken with a hyphen are still joined as before.
- **Old-print 'ra' sign fixed:** where the old typeface's ్ర was read as a bracket ("(బాన్"), it is put back ("బ్రాన్").
  Real brackets – stage directions, "(గమనిక: …)" notes, and ones that close on the next page – are left alone,
  and a play's speaker names are checked against how the book writes them elsewhere ("బ్రా : …").
- **Word-joining is careful with real words:** words that genuinely start with an unusual letter pair (మ్లేచ్ఛులు)
  are left alone, while a word the scanner keeps splitting the same way is still joined.
- **Tidier messages:** after adding a book you now see a neat card with the word count and one line per thing the
  scanner did, instead of one long sentence. New "📜 Old Telugu scans" badge on the banner.

## 1.3.0 – Claude-ready chapters
- Study Markdown now uses the book's **own chapter list** (PDF bookmarks) when it has one.
- Smarter chapter finding for other books: "Chapter 1" lines, ignores code comments, contents pages and page headers; "Part I" pages join their first chapter.
- Books with no chapters (e.g. scans) are cut into parts named after their first section.
- Long chapters are split into parts of about **6,000 words** by default, at a sub-heading when possible.
- The contents file now shows how each chapter starts, plus tips for studying the book with Claude.
- **New file types:** PowerPoint (.pptx), Excel (.xlsx, .xls), CSV, JSON and XML – read with Microsoft **MarkItDown**.
- **Word (.docx)** is now read with IBM **Docling** – headings and tables come through properly.
- **Optional PDF reader: Docling** (Settings → Reading PDFs) – best layout for tables and code examples, slower.
  The standard reader stays the default. All engines run on this Mac – no cloud, no AI calls.
- Saved Markdown shows **--- Page N ---** lines with the real page numbers (blank pages skipped, numbering kept).
- **Scanned PDFs** are recognised: "Scanned PDF – needs OCR". With scanning on, the built-in scanner reads them;
  with scanning off, nothing empty is saved and you're told why.
- Every conversion shows an **approximate token count** (characters ÷ 4).
- PDFs over 150 pages are converted in the background list, so the window never freezes.
- Damaged, locked or unsupported files give a clear message instead of an error.
- Fixed: clean-up no longer removes code blocks, or chapter headings that differ only by number ("Chapter 1", "Chapter 2").
- Short documents are saved as one file instead of a chapter folder.
- **Telugu voice updated** to indic-tiny-tts 0.4.4 (same voices, newest fixes).
- **New look:** indigo-and-gold theme, banner with version and feature chips, pill tabs, card-style steps,
  softer drop zones – in both light and dark mode.

## 1.2.0
- **✨ Book clean-up**: page numbers, running headers/footers, contents & copyright pages, index, footnote numbers,
  links, captions and scanning junk are removed automatically – with a preview, per-item switches and Undo.
- **Two clean-up styles**: *Audiobook* (remove everything) and *Study* (footnotes become proper notes, captions stay
  as one line, page numbers become hidden markers).
- **Study Markdown packs**: one file per chapter + a contents file, a details block on every file, word counts and
  optional splitting of long chapters – ready for AI study tools and Obsidian.
- **Chapter samples**: hear a few seconds from chapters across the book before recording it all.
- **Smart AudioBook Player–ready audiobooks**: a folder per book with cover.jpg, numbered chapter MP3s with book,
  author, chapter and cover inside – and an optional single M4B with chapter markers.
- Book name, author and cover are picked up from the file automatically (you can change them).

## 1.1.0
- **Telugu scanning**: scanned Telugu pages and photos are now read with IndicOCR (by Bodhan AI & AI4Bharat), on the Mac's graphics chip.
- **Old Telugu PDFs fixed automatically**: pages made with old non-Unicode Telugu fonts (text comes out as gibberish) are spotted and re-read by scanning.
- The app picks the scanner by itself: Apple's fast scanner for English, IndicOCR for Telugu.
- Hugging Face sign-in box in Settings.

## 1.0.0
- First release as a standalone Mac app (own window, own icon).
- Audiobooks in English (12 voices) and Telugu (2 voices), one at a time or many at once.
- PDF / documents → Markdown, one or many, with Apple scanning for English pages.
- Auto folder: drop files in, get Markdown and/or audiobooks out.
- Settings: folders, sound quality, pauses, chapter files, scanning, keep-awake, logo.
