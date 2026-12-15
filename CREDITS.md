# Credits and licences

AK Book Works itself is licensed under the [GNU AGPL v3](LICENSE).

This project contains only its own code. The voices, the Telugu scanner and the packages below are **downloaded from their makers** during installation, or from inside the app, and each keeps its own licence.

## Voices

| What | Made by | Licence |
|---|---|---|
| English voices: [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), as ONNX files from [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) | hexgrad; thewh1teagle | Apache-2.0 (voices); MIT (kokoro-onnx) |
| Telugu voices: [indic-tiny-tts-telugu](https://huggingface.co/sulabhkatiyar/indic-tiny-tts-telugu) | Sulabh Katiyar | Voice weights [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); code MIT; some word tables have their own licences, listed in the model's `LICENSE.md` |
| Sound generator inside the Telugu voices: [Vocos](https://github.com/gemelo-ai/vocos) | Charactr / Gemelo AI | MIT |
| Training data of the Telugu voices: [Rasa](https://huggingface.co/datasets/ai4bharat/Rasa) | AI4Bharat – Praveen Srinivasa Varadhan, Ashwin Sankar, Giri Raju and Mitesh M. Khapra, *Rasa: Building Expressive Speech Synthesis Systems for Indian Languages in Low-resource Settings*, INTERSPEECH 2024 | CC BY 4.0 |

The voices are used unchanged. Please don't use them to pretend to be a real person.

## Telugu scanner (optional)

**Built with IndicOCR from Bodhan AI / AI4Bharat.**

[IndicOCR](https://huggingface.co/bodhan-ai/indic-ocr) is released under the Indic Open Model License. It is not part of this project: you accept its terms on Hugging Face yourself, and the app then downloads it to your Mac. The licence has conditions on use (for example, no hosting it for others without approval, and no harmful uses), so please read it.

## Main packages

| Package | Used for | Licence |
|---|---|---|
| [Gradio](https://github.com/gradio-app/gradio) | the window's pages | Apache-2.0 |
| [pywebview](https://github.com/r0x0r/pywebview), [py2app](https://github.com/ronaldoussoren/py2app) | the Mac app | BSD-3-Clause; MIT |
| [PyMuPDF and PyMuPDF4LLM](https://github.com/pymupdf/PyMuPDF) | reading PDFs | AGPL-3.0 (or commercial) |
| [EbookLib](https://github.com/aerkalov/ebooklib) | reading EPUBs | AGPL-3.0 |
| [Docling](https://github.com/docling-project/docling) | Word files and complex PDFs | MIT |
| [Docling's layout and table models](https://huggingface.co/docling-project) | downloaded only if you choose the Docling PDF reader | Apache-2.0; CDLA-Permissive-2.0 |
| [MarkItDown](https://github.com/microsoft/markitdown) | PowerPoint, Excel and more | MIT |
| [pypdf](https://github.com/py-pdf/pypdf), [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) | reading PDFs | BSD-3-Clause; BSD-3-Clause / Apache-2.0 |
| [ocrmac](https://github.com/straussmaximilian/ocrmac) | Apple's scanner for English pages | MIT |
| [LAME](https://lame.sourceforge.io) through [lameenc](https://github.com/chrisstaite/lameenc) | making MP3s | LGPL |
| [FFmpeg](https://ffmpeg.org) through [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) | making M4B files | GPL / LGPL; BSD-2-Clause |
| [Mutagen](https://github.com/quodlibet/mutagen) | book name, author and cover in audio files | GPL-2.0-or-later |
| [eSpeak NG](https://github.com/espeak-ng/espeak-ng) through [phonemizer](https://github.com/bootphon/phonemizer) and espeakng-loader | pronunciation for the English voices | GPL-3.0-or-later |
| [PyTorch](https://pytorch.org), [Transformers](https://github.com/huggingface/transformers), [ONNX Runtime](https://onnxruntime.ai) | running the voices and scanner | BSD-3-Clause; Apache-2.0; MIT |

The complete list, with exact versions, is in [app/requirements.lock](app/requirements.lock).

*Smart AudioBook Player*, *Obsidian* and *Claude* are separate products. This project isn't connected with them.
