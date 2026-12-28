<p align="center"><img src="docs/images/icon.png" width="112" alt="Model Librarian Gallery"></p>

<h1 align="center">Model Librarian Gallery</h1>

<p align="center"><b>Every picture and video you've made, and exactly what made it.</b></p>

<p align="center">
  <a href="https://github.com/EY4O/Model-Librarian-Gallery/releases/latest"><img src="https://img.shields.io/github/v/release/EY4O/Model-Librarian-Gallery?label=Download&color=2563eb" alt="Download the latest version"></a>
  <a href="https://github.com/EY4O/Model-Librarian-Gallery/blob/main/LICENSE"><img src="https://img.shields.io/github/license/EY4O/Model-Librarian-Gallery?color=blue" alt="License"></a>
  <a href="https://ko-fi.com/looneth"><img src="https://img.shields.io/badge/Ko--fi-Support-FF813F?logo=ko-fi&logoColor=white" alt="Support on Ko-fi"></a>
</p>

A free Windows app for browsing large collections of AI images and videos. Point it at your ComfyUI output folder: it reads the prompt, models and settings saved in each file, and makes them all searchable. Your files stay where they are, on your PC.

![The library: a grid of generations grouped by day, with ratings and batches](docs/images/hero.png)

**[Download for Windows](https://github.com/EY4O/Model-Librarian-Gallery/releases/latest)** · [Website](https://librarian.eternalpose.io/#gallery) · [Guide](docs/GUIDE.md) · [Changelog](CHANGELOG.md)

## ✨ What it does

- 🧬 **See what made it** — the prompt, seed, checkpoint, LoRAs and workflow of every image and video, from ComfyUI, A1111 / Forge, NovelAI, InvokeAI and more.
- 🔍 **Find anything** — search by prompt, model, LoRA, colour, rating or date, or press **S** for pictures that look like this one.
- 🆚 **Choose the best one** — compare up to eight side by side, with only the settings that differ, or **Swipe** through a batch to keep or delete.
- 🗂️ **Stay organised** — ratings, tags, albums and smart folders that fill themselves. Almost everything can be undone.
- 👤 **Follow your characters** — give one a name and a LoRA or trigger word, and the Gallery finds the pictures they're in.
- 📊 **Know your habits** — which models, LoRAs and settings you use most, and how that changes over time.
- 📱 **Use it on your phone** — pair a phone or tablet with a QR code to browse, rate and swipe.
- 🔗 **Back to ComfyUI** — reopen a picture's workflow, or queue it again with new seeds.
- 🛡️ **Private** — no account and no tracking, and nothing leaves your PC unless you send it.

It handles photos and illustrations too, imports from Eagle and camera cards, and more: **[everything it can do](docs/GUIDE.md)**.

## 📸 Screenshots

| | |
|---|---|
| ![A picture in the viewer](docs/images/viewer.png) **Viewer** — the picture, and everything that made it | ![Four pictures compared](docs/images/compare.png) **Compare** — zoomed together, showing only what differs |
| ![Find similar](docs/images/similar.png) **Find similar** — the pictures that look most like one | ![Grouped by LoRA](docs/images/grouped.png) **Group by** — checkpoint, LoRA, character or folder |
| ![Statistics](docs/images/stats.png) **Statistics** — what you make, and what you make it with | ![On a phone](docs/images/phone.png) **Phone and tablet** — your library on a paired device |

<sub>Screenshots use sample pictures made for them.</sub>

## 📦 Installation

1. Download **Model-Librarian-Gallery-&lt;version&gt;-setup.exe** from the [latest release](https://github.com/EY4O/Model-Librarian-Gallery/releases/latest) (about 115 MB).
2. Run it and choose **Install**. It needs no administrator.

> **The installer isn't signed yet**, so Windows may warn you the first time: choose **More info → Run anyway**.

<details>
<summary><b>Portable version, or run from source</b></summary>

**Portable:** download **Model-Librarian-Gallery-&lt;version&gt;-portable.zip** from the [latest release](https://github.com/EY4O/Model-Librarian-Gallery/releases/latest), unzip it outside OneDrive, and start **Model Librarian Gallery.exe**.

**From source:** needs [uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches the right Python by itself.

```bash
git clone https://github.com/EY4O/Model-Librarian-Gallery.git
cd Model-Librarian-Gallery
run.bat
```

Updating, uninstalling and building it yourself are in the [guide](docs/GUIDE.md#installing-updating-and-removing).
</details>

## 🚀 Getting Started

1. Click **Add a folder** and pick your ComfyUI `output` folder. New pictures appear by themselves from then on.
2. Click a picture to see what made it. **←** **→** move on, **1**–**5** rate, **F** marks a favourite.
3. Type in the search box: `lora:` or `model:` and a name, or `rating:4` for your best.

## 🤝 Works with the rest of the suite

The Gallery works on its own. With these two, it does more:

- **[Model Librarian for ComfyUI](https://github.com/EY4O/ComfyUI-Model-Librarian)** finds and downloads the models a picture needs, and shares its recipes and characters.
- **[Model Librarian for Chrome](https://github.com/EY4O/Chrome-Model-Librarian)** saves pictures from the web with their artist, source and tags.

---

## 🧪 Development

Tests, builds and releasing are described in **[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)**. Issues and pull requests are welcome; please run the test suite before opening a PR.

## 🙏 Credits

[pywebview](https://pywebview.flowrl.com/), [aiohttp](https://docs.aiohttp.org/), [Pillow](https://python-pillow.org/), [watchdog](https://github.com/gorakhargosh/watchdog), [Send2Trash](https://github.com/arsenetar/send2trash) and [FFmpeg](https://ffmpeg.org/).

## ☕ Support

If the Gallery helps you find your way around your generations, you can support its development:

[![Support me on Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/looneth)

## 📄 License

[MIT](LICENSE)

<br><br>

<p align="center"><img src="mlgallery/ui/hang-in-there.webp" width="220" alt="A black cat hanging from a branch, and the words Hang in there"></p>
