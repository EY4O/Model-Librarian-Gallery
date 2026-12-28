# Guide

Everything Model Librarian Gallery does, in detail. New here? Start with the [README](../README.md).

## Contents

- [Everything it can do](#everything-it-can-do): [Browsing](#browsing), [What made it](#what-made-it), [Finding and choosing](#finding-and-choosing), [Organising](#organising), [Getting pictures in and out](#getting-pictures-in-and-out), [With ComfyUI and Model Librarian](#with-comfyui-and-model-librarian), [The app](#the-app)
- [How it works](#how-it-works): [Folders, the index and thumbnails](#folders-the-index-and-thumbnails), [Artists, sources and new downloads](#artists-sources-and-new-downloads), [Leaving Eagle](#leaving-eagle), [Colour sets](#colour-sets), [Libraries you can take anywhere](#libraries-you-can-take-anywhere), [What's read from each file](#whats-read-from-each-file), [Recipes](#recipes), [The Gallery Info node](#the-gallery-info-node), [Characters](#characters), [Statistics and model families](#statistics-and-model-families), [Phone and tablet](#phone-and-tablet), [Safety](#safety)
- [Installing, updating and removing](#installing-updating-and-removing)

# Everything it can do

## Browsing

- ⚡ **Fast at any size** — a virtual grid that scrolls the same at 200 files or 250,000; searches and filters answer in a fraction of a second.
- 👀 **New ones as they're saved** — the folders you add are watched: a new generation is in the grid within seconds of ComfyUI saving it, and a file you move or rename keeps its ratings, tags and characters.
- 🖼️ **Grid or Waterfall** — square tiles or each picture at its own shape, with a heading over each day, or **grouped** by checkpoint, LoRA, character or folder (click a heading for only those), and **Stack batches**: what one run made (the same prompt and settings, minutes apart) as one tile with how many it holds, a click on that showing them all, a zoom bar (Ctrl + wheel), names and an info line under the tiles, and a viewer where the picture fills the stage: zoom, pan, actual size.
- ▶️ **Videos scrub and play on hover** — move across a video's tile to see the frame under the pointer, rest on it and it plays from there, silently. In the viewer, `,` and `.` step a frame back or on, and **Save this frame** (Shift+S) keeps the frame you're on as a PNG beside the video, with its ComfyUI workflow (ffmpeg makes them both).
- 🎞️ **Slideshow** — P in the viewer plays the view at the pace you choose.
- 🎨 **Your sidebar** — folders open to show their subfolders, and albums nest inside albums (by keyboard too, as in File Explorer's tree; moving or renaming one is undoable) ("Trips / Coast" is in Trips: drag one onto another, or **Move to…**), each showing everything inside it; **Tidy up** (beside the Albums heading) finds the albums that only repeat a folder, as an Eagle library brings in, and deletes the ones you tick in one undoable step; give any folder or album an icon (or a number, or an emoji) and a colour, from its right-click menu.
- ↩️ **A way back** — follow a tag, a model, a colour or **Find similar** out of a picture, or a bar out of Statistics, and **Back** (Alt+←, or the mouse's back button) returns to the picture or the row you were on.

## What made it

- 🧬 **What made it** — the prompt, settings, checkpoint, LoRAs with their strengths and the ComfyUI workflow of every image and video (ComfyUI, A1111 / Forge, NovelAI, InvokeAI and more), read by Model Librarian's own readers. With Model Librarian, each checkpoint and LoRA is ticked when it's in your models folder or marked **Missing** (click it to look for it on CivitAI), and **Get it with Model Librarian** opens the picture's recipe in ComfyUI's Model Librarian to download what's missing.
- 🏷️ **Tags** — every tag with some of its pictures and how many have it, in a page of its own (**Pictures**, or **List** for more of them at once): rename one, merge several into one, or delete them, in every picture at once, with Undo. Tags written two ways (`soft_light`, `Soft Light`) are pointed out to merge. Smart albums, smart folders and characters that look for a renamed tag follow it; a tag that came with a picture stays renamed when the picture is read again.
- 📊 **Statistics** — what you made with over time (by model family, in Model Librarian's colours), the colours you make most, your most used checkpoints, LoRAs, prompt parts and settings, and the models you have but never use; in a library for more than one kind, for AI generations, photos or illustrations, or any of them together.
- 🎨 **Colour sets** — each picture's main colours as swatches, like Eagle's: hover for the value and share, click to copy it or find every picture with that colour (`color:#140d17`, `color:red`).

## Finding and choosing

- 🔍 **Search that knows generations** — words in prompts and names, plus `model:`, `lora:`, `tag:`, `character:`, `artist:`, `color:`, `rating:4`, `is:fav`, `is:photo`, `seed:`, `after:` and more, suggested as you type, down to a LoRA's strength (`lora:paper_cut@0.6-0.8`); group with brackets and `OR` (`(lora:a OR lora:b) -tag:wip`); right-click any picture for **Find similar** (S: the pictures that look most like it, laid out alike in like colours, most alike first), **More like this** (its checkpoint and LoRA) or **Same seed**.
- 🔎 **Smart folders** — rules that keep collecting what meets them, in an **Edit Rules** dialog like Eagle's: any or all of them true or false, groups of rules inside, a count as you go. Eagle's fields (name begins with, tags, albums, colour, dates, size, shape, rating, note, link…) plus the Gallery's own (checkpoint, LoRA, prompt, settings, character, artist); or save any search as one.
- 🆚 **Compare and Survey** — pick two to eight pictures and press **C** (or **Compare** in the bar): side by side, zoomed and panned together (the wheel, a drag, a double-click), each showing only what made it different (the seed, steps, sampler, a LoRA's strength, the parts of the prompt only it has). Rate them with 1–5, drop the ones you don't want with X, then keep the rest selected or send the dropped ones to the Trash.
- 👆 **Swipe** — go through a folder, an album, a search or the last few days one picture at a time, big: swipe left (or A) to delete, right (or D) to keep, up (or W) to keep as a favourite, tap a star (or 1–5) to rate it, or tap an album in **Sort to album** to put it there (the ones you use most come first); Z takes the last one back. The picker at the top switches what you're going through. What you kept is remembered, so the next time starts where you left off.
- 🚩 **Pick and reject** — going through a batch in the viewer, ↑ picks and ↓ (or X) rejects, each moving on to the next picture (U clears it, Ctrl+Z takes it back); rejected tiles are dimmed and picked ones flagged, and `is:picked`, `is:rejected` and `is:unflagged` find them, to delete the rejects in one go.
- ♻️ **Duplicates** — exact copies, and the same picture saved twice in another format or size; **Compare** shows them side by side at full size before you choose (videos play together), and **Keep both** leaves a group alone for good. The one kept is the one with the most of yours on it (tags, albums, a note, stars) unless you pick another.

## Organising

- 🗂️ **Organise with Undo** — ratings, favourites, tags, albums, moving, renaming by a pattern (`{artist}_{date}_{n}`) and deleting many files at once; every change is in **History** and Ctrl+Z undoes it. Deleting goes to the Gallery's own Trash first.
- 📁 **Folders from the sidebar** — right-click a folder for **New folder…**, and a subfolder for **Rename…**, **Move to…**, **Show in Explorer** and **Delete…** (its pictures go to the Trash); drag one folder onto another to move it. Every change is undoable.
- 🔒 **Private** — right-click a folder, an album or a tag (on the Tags page) and choose **Make Private…**: its pictures leave every screen, search, Statistics, History and your phone, with whatever goes into it later. **Ctrl+Shift+P**, or **Settings → Private**, shows them on this PC, each marked with a lock, until you hide them again. It's out of sight, not locked: see [Private](#private).
- 👤 **Characters and People** — a name plus its LoRA, trigger words or tags finds every image it's in; anything uncertain waits in **To review** for a yes or no (Z takes the last one back, and History has every run of answers). In a photo library they're People, tagged by hand.
- 🖌️ **Artists and sources** — in a library for illustrations, who made each picture and where it's from: read from the file, the name a site gives its downloads (Pixiv, Danbooru, DeviantArt, X and more), where Windows says it was downloaded from, or an `Artists\<name>` folder; or typed by you, for one picture or many. An **Artists** list with a page for each (their other names on other sites make them one artist), and `artist:`, `site:`, `has:source` in the search.
- ✂️ **Light editing** — flip, rotate and crop in the viewer (PNG, JPEG, WebP, HEIC, TIFF); the prompt, workflow and EXIF the file carries are kept, Save as copy keeps the original, or replace it (undoable). A picture with 16 bits a colour is only edited as a copy: an edit is saved with 8.

## Getting pictures in and out

- 📥 **New downloads** — the pictures in your Downloads folder (and any others you add) are offered for filing (**Refresh** looks again), with who made them and where they're from: one click moves one into the library, into the folder their other pictures are in; one the library has already is marked, to delete instead.
- 🌐 **Save from the browser** — with the [Model Librarian Chrome extension](https://chromewebstore.google.com/detail/model-librarian/dnopofnpaeindcbbgfhfjkbnjmmjjkcc) (0.6.0+), right-click any picture, or use its **Save** button on Pixiv, X, DeviantArt, the boorus and Pawchive: it's saved full size with its page, artist, title and tags, and New downloads files it with all of that. Its **+ Character** on booru posts adds characters to your list (the Gallery's and Model Librarian's); when ComfyUI isn't running, the Gallery adds them while it's open. A picture saved from a booru post offers its characters you don't have yet, to make or link to one of yours, and once filed it counts as theirs.
- 📸 **Import from a camera card** — put a card in and the Gallery offers it (or **+**, **Import from a camera card…**, for any folder): its pictures and videos are copied into one of your folders by the day (or month) each was taken, checked, and indexed; what the library has already is skipped, so a card can be imported again after more shots, or after an import that was cut short (the Gallery says so when it's opened again). Nothing on the card is changed, and files on it that aren't pictures or videos, or are hidden or empty, are counted for you before you wipe it. Phones that only show up as a device (MTP, every iPhone) aren't drives: copy their pictures to a folder first.
- 📷 **Photos and illustrations too** — each library is for AI generations, photos, illustrations, or any mix of them (with a sidebar shortcut to each part, and `is:ai`, `is:photo`, `is:illustration`), and shows what fits: iPhone HEIC (in a photo library, Live Photos are one item that plays on hover), TIFF, BMP, AVIF, AVI and 3GP alongside PNG, JPEG, WebP and MP4; grouped by the day each photo was taken (EXIF, a video's recorded date, or the date in its name), and People in a photo library (People & characters, each marked, in a mixed one).
- 🖱️ **Drag pictures out, and in** — drag a tile (or the selection, or the picture in the viewer) to Explorer or the desktop for a copy, or straight into ComfyUI to load its workflow or use it as an input; drop tiles on an album in the sidebar to add them to it, or on a folder to move them there. Drop files or whole folders from Explorer on a folder in the sidebar (or on the pictures while a folder is open) and they're copied in, subfolders and all.
- 📋 **Copy and paste** — **Ctrl+C** copies the selected files (or the one you're looking at), to paste in Explorer, a chat, a mail or ComfyUI, with their workflow in them. **Copy as an image**, in a picture's menu and its details, copies only what it shows, without how it was made, for a picture editor. With a folder open, **Ctrl+V** pastes files copied in Explorer into it, or a picture copied in a browser or a screenshot (saved as `Pasted` and the time); Undo sends them to the Trash.
- 📤 **Export** — copies of the selection in a folder you pick (**More**, **Export…**): as they are, or as JPEG, PNG or WebP, made smaller to a longest side, with what made them kept (the prompt and workflow carried across formats, so they still read as generations) or taken out. Videos and moving pictures are always copied as they are, with what made them still inside, and the Gallery says so when you asked for it to be taken out. A colour picture of 16 bits has 8 once it's changed on the way (made smaller, say). Nothing in the library changes, and nothing in the folder is replaced.
- 🦅 **Leaving Eagle** — bring an Eagle library in as plain files, laid out by its folders, into a library of its own or this one, with its tags, ratings, notes, links, colours and smart folders (Eagle's library is only read); or send any selection to Eagle.
- 🧭 **Your marks follow the picture** — a file renamed or moved outside the Gallery keeps its rating, tags and albums. Copied to another drive and then deleted, the copy gets them, a minute or so after the original is gone (if it has none of its own).
- 🏷️ **XMP sidecars** — off unless you turn it on (**Settings → XMP sidecars**): ratings, tags, notes and characters written beside each file as `name.ext.xmp`, for Lightroom, Bridge, digiKam or darktable, kept up to date and moved with the file (when you rename or swap files outside the Gallery too); one another program wrote is added to, never replaced, and a rating or note you've changed there since stays until you change it here. **Bring in from sidecars** reads the ratings, tags and notes they hold for files that have none here yet.
- 📎 **Other programs' .xmp files go along** — the `name.ext.xmp` or `name.xmp` that darktable, Lightroom and others keep beside a picture goes with it when you move or rename it here, to the Trash and back, and to the Recycle Bin when you empty the Trash, whether Write sidecars is on or not. A `name.xmp` stays where it is while another file of that name, such as a RAW, is beside it; and one never takes the place of another.

## With ComfyUI and Model Librarian

- 🔗 **Model Librarian and ComfyUI** — **Open in ComfyUI** opens a file's workflow in a new ComfyUI tab, **Queue variations** puts a ComfyUI picture's graph back in ComfyUI's queue with new seeds (2 to 16, random or the next ones), **Save as recipe** puts it in Model Librarian's recipes, and the **Gallery Info** node tags images as they're made.
- 🔁 **Run through a workflow** — pick up to 50 pictures and send them all through a ComfyUI workflow you've used before that starts from a picture: an upscale, an image to video, an image to image. It's in **More** and on a right-click; the workflows are found in your newest pictures and videos. It says how many it will queue before it does, copies each picture into ComfyUI's input folder (`model-librarian-gallery`), and gives each run a new seed, or the workflow's own.
- 🧾 **Recipes** — turn on **Recipes** in Settings and Model Librarian's recipes are in the sidebar as cards, with a page each: the prompt, settings and every model with its strength, to copy, tag, favourite, find the pictures made with them, or open in Model Librarian's Recipes tab in ComfyUI (to download what's missing) or as a new workflow. Bring them in from pictures in the library, files dropped from Explorer, CivitAI links and recipe files, and from the Chrome extension when ComfyUI isn't running.
- 🎭 **One character list with ComfyUI** — your characters are the same ones Model Librarian's **Character Select** node offers, kept in step both ways: each one's page has a **Prompt** card for its booru tag, series, appearance tags and outfits, and characters added from Danbooru with the Chrome extension arrive here with their picture and a rule to recognise them. Link a LoRA (with its trigger words) for Character Select, and pick up tags common in a character's images.

## The app

- 📱 **Phone and tablet** — pair a phone or tablet by scanning a QR code and look through the library on it, anywhere over Tailscale (only your own Tailscale account's devices, with HTTPS if you like) or on your home Wi-Fi: big tiles, swipe from one picture to the next, pinch to zoom; rate, favourite, tag, albums, Swipe and the Trash, and save a picture or video to the phone's own photos. Add it to the home screen and it opens like an app. Only the devices you pair get in.
- 🧺 **In the tray** — turn on **Keep running in the tray** and closing the window leaves the Gallery by the clock: phones, new-download notifications and the folder watcher keep working, and its menu opens New downloads, turns Phone and tablet on or off, pauses watching and quits. It can start there when you sign in, too.
- 💼 **A library you can take anywhere** — make any folder a library and its index, thumbnails and backups live inside it: copy it to an external drive and open it on any PC, whatever drive letter it gets.
- 🔄 **Updates when you want them** — turn on **Updates** in Settings and the Gallery asks GitHub once a day for a new version, then installs it at its next start.
- 🛡️ **Your files stay yours** — indexing only reads (sidecars, when you turn them on, are the one thing written beside them); your pictures never leave your PC unless you send them somewhere.

# How it works

## Folders, the index and thumbnails

- The Gallery indexes the folders you add where they are. A rescan only looks at files that changed; a folder watcher picks up new generations within seconds.
- Each file gets a quick fingerprint (its size and first and last 64 KB), so a file you move or rename keeps its ratings, tags and characters. A drive that isn't plugged in keeps its files, shown again when it's back.
- Thumbnails are small WebP files kept by fingerprint, made in the background, newest first. Videos get a poster frame from ffmpeg.
- While the Gallery works in the background (indexing, thumbnails, reading prompts, dates and artists), the status bar shows a bar and about how long is left.
- The index is one SQLite file, backed up daily (the last 7 kept, and never the only full ones). If the index is damaged or gone when the Gallery starts, it offers to put the newest good backup back; a damaged index is kept beside it. Your files' own data can always be read again from them; your ratings, tags, albums and characters live in the index (and in XMP sidecars too, if you turn them on). This PC's library keeps it in `%LOCALAPPDATA%\Model Librarian Gallery`.
- **Settings → Space** (1.47.0+) shows what the Gallery's own data takes, and clears what isn't needed. It never touches your pictures and videos.
  - **Thumbnails** of pictures that aren't in your folders any more, and in sizes that aren't used now. One that's needed after all is made again. Those of what you empty from the Trash go at once, and leftovers once a day.
  - **Pictures that are gone**: deleted or moved away outside the Gallery. It keeps their prompt, ratings and tags, for if they come back. **Look through them…** lists them; clearing leaves out the ones you've rated, tagged or put somewhere, unless you tick that. It can't be undone, so a backup of the index is made first. Pictures on a drive that's away, or in a folder that can't be read, aren't counted as gone, and nothing is cleared while folders are still being looked through.
  - **Backups**: the older ones, keeping the newest good one (and the fullest, if that has far more of yours in it). A damaged index that a backup took the place of has its own line, as it may hold ratings and tags that are nowhere else.
  - **Index**: written anew without the empty room in it, when there's enough of that to matter.
- **Settings → Nuclear option** (1.48.0+) makes the Gallery forget everything about the library that's open, and starts it again empty. Your pictures and videos aren't touched. **Show the nuke button** is off each time you open Settings; the button then shows what goes, has you type NUKE, and counts down five seconds, with **Abort**. It's only on the PC, never on a phone.
  - **Gone**: ratings, tags, albums, notes, characters, prompts, History, what's marked Private, the thumbnails (also those the window kept) and every backup.
  - **Stays**: your files and the `.xmp` files beside them, the settings, your paired devices, your other libraries, and Model Librarian's characters and recipes. Its characters come back into the Gallery from there.
  - Files in the Gallery's Trash are yours too, so empty it or put them back first. Originals kept for undoing edits stay in the hidden `.mlg-trash` folder in each of your folders. Nothing uses them after this, so you can delete that folder yourself.
  - **Save a copy of it first…** puts a copy of the index in a folder you pick. To go back to it: close the Gallery, open the data folder (`%LOCALAPPDATA%\Model Librarian Gallery`, or the hidden `.mlgallery` folder of a library you made), delete `library.db-wal` and `library.db-shm` if they're there, and put the copy there as `library.db` in place of the one there. Prompts and what's Private are in the copy too.
- Hidden and system folders, and Eagle libraries (`*.library`), are never indexed.

## Artists, sources and new downloads

- In a library for illustrations, each picture's artist and source are looked for in the background: in the file's own details (EXIF Artist, XMP creator, a PNG's Author, a source link written in it), in where Windows says it was downloaded from (the page, kept with the file), in the name a site gives its downloads (`12345678_p0.png` from Pixiv, `…_drawn_by_<artist>__<md5>` from Danbooru, `…_by_<artist>_d1a2b3c` from DeviantArt, Twitter Media Downloader's names, yande.re, Konachan, Fur Affinity), in gallery-dl's `<site>\<artist>` folders, and in an `Artists\<name>` folder of yours. AI generations are left out.
- What you type wins, then the file, then where it was downloaded from, then its name, then its folder; the details panel says where each came from and what else was found. **Set the artist** (the selection's More menu) does many at once, with Undo.
- Every artist found is in the **Artists** list, with a page: the sites their pictures came from, the folders they're kept in, their links. Give an artist another name (their handle on another site) and the artist with that name becomes the same one.
- **New downloads** can tell you when new pictures arrive (a Windows notification; Settings, New downloads), and has keys of its own: the arrows move, F files, E files elsewhere, D dismisses, X selects.
- **New downloads** (in a library for illustrations; in one for AI generations, for what the Chrome extension saved and folders you add) lists the pictures and videos in your Downloads folder (and others set in Settings; only the folders themselves, not the ones inside), newest first. **File** moves one into the library, into the folder its artist's other pictures are in, or an `Artists\<name>` folder of their own; **Elsewhere** picks the folder and the artist. A download the library has already (the same bytes) is marked, to send to the Recycle Bin instead. **Dismiss** stops offering one (Undo, or Settings, offers it again). Filing is in History, and Undo puts the download back.
- Bringing in an Eagle library records each item's source link as its source too.
- Pictures saved by the Chrome extension (in `Downloads\Model Librarian Gallery`, offered with your Downloads) come with a note: the page they're from, the artist and the artist's own page, the title and the tags. Filing one gives it its artist and source, the tags (marked as from the site: one you take off stays off), the title as its note, and the artist's page as one of their links. Notes are only read in that folder (one beside a file anywhere else could have been put there by any site). If Chrome saves somewhere other than your Downloads folder, add that folder's `Model Librarian Gallery` in **Settings → New downloads**.
- **A saved booru picture's characters** (1.19.0+, with the extension 0.9.0): its note lists the post's characters, and New downloads shows each under the picture: a ✓ and the name for one you have, otherwise **Add** (a new character, its series and look from the post) or **Link…** (one of yours: it gets the booru tag, the post's look and an outfit; its name stays yours). One of yours with the same name in either order and no tag yet is offered first, as **Add to *name***. A character's booru tag (or its name) also matches a picture's tags, not only its prompt, so the saved picture is theirs as soon as it's filed, and so are the ones saved with that tag later.
- Characters the extension saves from a booru post (**+ Character**) while ComfyUI isn't running wait in that same folder as `.mlchar.json` files. While the Gallery is open it adds each to Model Librarian's character list (`characters.json` in Model Librarian's data folder, found as for Statistics or set in Settings) and removes the file. Without Model Librarian's folder they wait.
- **Characters are shared with Model Librarian** (1.16.0+, with Model Librarian 1.25.1): every character (not people) is in both, in a library for AI generations or illustrations (one only for photos keeps out), and while the Gallery is open they're kept in step (when it starts, every 15 seconds, and right after you change one). A character's page has a **Prompt** card: its booru tag, series, appearance tags and outfits, as the **Character Select** node writes them in ComfyUI. Click a tag's × to take it out, type in the box beside them (Enter; several separated by commas) to add, and rename, delete or add outfits. When a character changed in both places, each part keeps the latest change. Deleting a character here deletes it from Model Librarian's list too, and one deleted there, or in another of your libraries, goes here (a step in **History**), unless you've said yes or no to pictures of it here: then it stays, in this library only. One you make a person leaves the list too. When the sync can't happen (Model Librarian's list unreadable, or from a newer version), the character's page says why. A character that comes from the list is recognised by its booru tag in the prompt (a strong word rule); remove it and it stays removed. Until the Gallery has a file of it, a character shows the list's picture (from Danbooru); the portrait you pick (right-click a picture on its page) becomes its picture in Character Select.
- **LoRA** (1.17.0+, with Model Librarian 1.26.0): on the Prompt card, link one of the LoRAs Model Librarian has; Character Select loads it, with its trigger words first (filled in from its metadata; take out the ones you don't want, or add your own). A linked LoRA doesn't change how the Gallery recognises the character: its rules are yours. It can also be linked in ComfyUI (on the node, or from the Library) and from the Chrome extension on CivitAI.
- **From your images:** once a few images of a character count, the Prompt card suggests the hair, eyes and clothing tags common in their prompts (with how often), leaving out the ones it has: click one to add it to Appearance, or to the outfit picked beside the outfit suggestions.

## Leaving Eagle

- **Settings → Eagle → Bring in an Eagle library** reads its `.library` folder (only reads: nothing in it changes) and asks where it goes: into a new library of its own, in a folder you pick, or into the library that's open.
- Each item is copied out, checked against the original, laid out by its Eagle folder (`Characters\Aurelia\…`; an item in several goes into the first, items in none into `Unfiled`), under the name Eagle shows, keeping the date it was added to Eagle.
- Its tags, star rating and note come along; its source link goes on a line of its own at the end of the note; every Eagle folder becomes an album too; Eagle's colours become its colour set. A file the library already has (the same bytes) just gets the marks, without a second copy.
- A bar shows how far it's got and about how long is left (worked out from the pace so far, by the bytes while copying). **Keep using the Gallery** hides it: the status bar carries on, and a click there opens it again. **Stop** stops after the file in hand; what's copied so far stays, with its marks.
- It's one step in History: Undo takes the marks off and moves the copies to the Gallery's Trash. Once you're happy, delete the Eagle library yourself.

## Colour sets

- Every picture gets a colour set: its main colours and how much of it each covers, worked out from its thumbnail in the background (pictures from Eagle start with Eagle's).
- The viewer shows them as swatches under the file's name; hover for the value and share, click to find every picture with that colour or its family, or to copy its value.
- `color:#140d17` finds pictures with a colour that looks like it (covering at least 5%); `color:red` (or orange, yellow, green, cyan, blue, purple, pink, brown, black, gray, white) a colour of that family covering at least 10%.
- Statistics shows the colours of what you made, over time.

## Libraries you can take anywhere

- **Settings → Library → New library** makes any folder a library: everything in it is indexed, and the Gallery keeps the index, thumbnails and backups in a hidden `.mlgallery` folder inside it. Your files stay ordinary files in ordinary folders.
- Copy or move the whole folder to an external drive or another PC and open it there (**Open library**): its folders follow it to the new place or drive letter, with their ratings, tags, albums, characters, notes and History.
- A new library can bring the ratings, tags, albums, characters and notes the same files have in the library you're in, matched by their bytes, and its smart folders. It's one step in History, so Undo takes it back.
- The Gallery opens the library you used last; if its drive isn't plugged in, this PC's library opens instead and says so. The portable Gallery kept inside a library's folder opens that library.
- Settings such as ComfyUI's address, ffmpeg and Updates belong to each PC and stay on it. Folders added from outside a library keep their full path, so another PC shows them as not reachable.

## What's read from each file

The readers are Model Librarian's, kept identical by a test: ComfyUI's `prompt` and `workflow` (PNG, WebP, and videos from Save Video and Video Helper Suite), A1111 / Forge `parameters` (with LoRA tags and hashes), NovelAI, InvokeAI, SwarmUI and Fooocus. The workflow is stored compressed and unpacked only when you open it; prompts are split into their parts for statistics.

## Recipes

- **Recipes** is off until you turn it on (**Settings → Model Librarian and ComfyUI**). They're Model Librarian's own: each is a file in the `recipes` folder of its data folder (found as for Statistics, or set in Settings), the same ones its Recipes tab shows, so there's nothing to keep in step. Without Model Librarian's folder there are none to show.
- **Bringing them in:** drop pictures, videos or recipe files (Model Librarian's `.json`, or LoRA Manager's) on the Recipes page or use **Choose files…**; **Paste a link…** takes a CivitAI image or post (pick one of a post's images) or a link to a picture; **Save as recipe(s)** in the selection's More menu takes pictures from the library. Each is a new recipe with a 512 px picture; a file with no generation data is skipped and said so.
- **From the Chrome extension** (0.10.0+): on a CivitAI image, while ComfyUI isn't running, **Save for the Gallery** leaves the image's link in `Downloads\Model Librarian Gallery` as a `.mlrecipe.json` file. While the Gallery is open (with Recipes on) it reads the image from CivitAI, saves the recipe and removes the file; one CivitAI can't be reached for is tried again later.
- **A recipe's page:** the picture, where it came from, the prompt and negative prompt, the settings and each model with its strength. **Copy all** copies it as A1111-style text; rename it, tag it, favourite it, write notes, or delete it (it goes to `recipes\_deleted`). **Find its pictures** searches the library for its checkpoint and LoRAs. The Recipes list searches titles, prompts, models and tags, with Favourites and a tag filter.
- **To ComfyUI:** **Open in Model Librarian** opens it in Model Librarian's Recipes tab in your ComfyUI (Model Librarian 1.29.0 or newer), to download what's missing and fill the workflow; **Open as a new workflow** opens the workflow it was made with in a new tab, when it has one.

## The Gallery Info node

A node in Model Librarian's pack: put **Gallery Info (Model Librarian)** before your save node and fill in albums, tags, characters, a project, a rating or a note. Every save node writes it into the file with the workflow, and the Gallery files the image under it straight away: albums and tags are added, characters count as confirmed, and the rating applies unless you've set your own. Its folder pattern (`{project}/{character}/{date}/`) can also save each file straight into its folder.

## Characters

A character is a name, aliases, and rules: a **LoRA** (any version or strength) or **trigger words** are strong and count straight away; a **tag** is weak and sends matches to **To review**. Your yes and no stick: a file you rejected is never suggested again, and a weak rule you mostly reject goes quiet. Names from a workflow's Gallery Info node count as confirmed. A name is the same in either order (Danbooru's family name first, as in `vale_lumen`, or yours), so a trigger word that is the character's name matches prompts written either way. Each character has a page with its LoRA strengths, the checkpoints it's made with, and its files by month.

## Statistics and model families

Statistics count the files made in a range (7 days to all time): what they were made with over time, by model family (Illustrious, Qwen, Flux, ...), your top checkpoints, LoRAs with their average strength, prompt parts, samplers, schedulers, steps, CFG and sizes, and storage per folder and drive. The newest picture of each checkpoint, LoRA, character and folder is beside its bar, and the range's pictures you rated 4 or 5 are in a row at the top. A model's family comes from where Model Librarian's organizer filed it (including folders of your own), the CivitAI base model next to it, or its name. All of a library of many years is shown by month (or year). With Model Librarian's library found, **Never used** lists the models no file was made with, your Private ones counted. Every bar opens those files.

## Phone and tablet

- Turn it on in **Settings, Phone and tablet**. The first time, Windows asks whether the Gallery may use the network: allow it on private networks.
- **How they reach it**, one way at a time:
  - **Over Tailscale** (chosen by itself when [Tailscale](https://tailscale.com) is installed on the PC): the Gallery listens only on the PC's Tailscale addresses, so the Wi-Fi can't reach it, and answers only devices signed in to Tailscale with the PC's own account (never a tagged device; a PC that's itself tagged has no account to check against, so it needs to be signed in as you). With the tailnet's HTTPS certificates on (Tailscale's admin console, DNS), Settings offers HTTPS with a real certificate for the PC's tailnet name; it asks first, since certificates are listed in public logs (which shows the PC's name), and renews it by itself. It works away from home, and it's encrypted either way.
  - **Home Wi-Fi**: only on the PC's home network address, and unencrypted, so anyone on that network who can watch its traffic could see what's shown. Settings asks you to agree to that the first time, and labels it. It's for the network you agreed on: with the PC on another one it doesn't listen, and goes on by itself once it's back.
- **Pair a device…** shows a QR code: scan it with the phone or tablet's camera and open the link. Or open the address it shows and type the code. A code lasts 10 minutes and pairs one device; a device that types 5 wrong codes can't try it again. The device is remembered by a key in a cookie (the PC keeps only a hash of it); Settings lists each one, to rename or remove, and a device not seen for 30 days is forgotten.
- A device's key changes now and then as it opens the library: a new one is offered, and the old one stops working once the device has the new one. If an old copy of a key turns up after that, that device is unpaired at once and you're told, in Settings and by a Windows notification. (It can't stop someone watching an unencrypted Wi-Fi all along, who sees each new key too: that's what Tailscale is for. Opening the Gallery on one device from two places, a browser and its home-screen icon, can look like a copy: pair each.)
- **As an app:** Browse has **Install app** (and the first visit a one-time hint). On an iPhone or iPad it's Share, then Add to Home Screen; on Android, over Tailscale with HTTPS, it installs as a full app with its own window, and long-pressing its icon offers Swipe, Favourites and Recently viewed. The app keeps only its own files on the phone, never your pictures, and shows a clear "Can't reach the PC" screen when the PC is away. An installed app keeps its own sign-in: pair it once with a new code.
- **Save to the phone's photos** (1.18.0+, over Tailscale with HTTPS): the save button at the top of a picture, or **Save** for a selection (up to 20 at once), hands the file to the phone's share sheet: **Save Image** or **Save Video** on an iPhone or iPad, the gallery (or Photos) on Android. It's the file itself (a PNG keeps its prompt and workflow); HEIC and TIFF go as a full-size JPEG, with when and where they were taken. The phone only takes files from a page over HTTPS, so on home Wi-Fi there's no Save.
- On a phone the library is big tiles with a bar at the bottom: **Library**, **Browse** (folders, smart folders, albums, artists, characters and the Trash), **Swipe** and **Search**. A tap opens a picture (swipe to the next, pinch or double-tap to zoom, pull down to close); a long press selects, to rate, favourite, tag, put in an album or a character, save, or delete. A picture's details show its tags, albums, characters, artist and note, to change there.
- **Albums, tags and characters** come from a list (1.46.0+): tap one, or type to find it or to name a new one. Several tags can go on at once. **Take out of** and **Take off** at the top do the opposite for a selection.
- **Back**, the phone's own, closes one thing at a time: a picture's details, the picture, a selection, a search, then the album or folder, back to Browse or the library as you left it. At the library itself it leaves the Gallery.
- **Find** at the top of Browse looks through the names of folders, albums, artists and characters. **Search** looks for pictures: in everything from Browse or the library, and in the album, folder or Trash that's open otherwise (the box says which).
- Settings, folders, moving and renaming files, bringing in Eagle and filing downloads stay on the PC.

## Private

A folder, an album or a tag you make Private is out of sight until you ask for it: a present you're planning, work for a client, anything you'd rather not have come up while someone looks on.

- **What it covers:** its pictures, in the grid, search and its suggestions, Similar, Duplicates, Statistics, History, the Trash and the counts beside every folder and album; folders inside a Private folder and albums inside a Private album; and a tag, album, character or artist that only Private pictures have. Batches and covers show what's left. The counts Model Librarian gets leave them out too.
- **It's out of sight, not locked.** The files stay where they are, not encrypted: Explorer and every other program show them as before, and anyone at this PC who opens the Gallery can press Show. For something that has to be secret, use an encrypted drive.
- **Showing it:** Ctrl+Shift+P, or **Settings → Private**. The sidebar says **Private is showing** for as long as it is. It's hidden again when you say so, when you close the window (into the tray too) and each time the Gallery starts. Phones and tablets never show it.
- **It stays Private** when you rename or move the folder, album or tag in the Gallery, and when you rename the folder in Explorer and its pictures are found again there (with new ones in it as well). A tag merged with a Private one is Private. A picture you take out of the folder or album, or take the tag off, is in sight again; an edited copy of a Private picture is Private as well, as long as it's in the same folder, album or tag.
- New pictures are Private only if they arrive in a Private folder. ComfyUI saves where it always did.
- **While it's hidden** nothing you do to other pictures touches it, with one exception: renaming, merging or deleting a tag, or deleting an artist or an album, does so in every picture that has it, the Private ones too (**Undo** puts them all back). A step you make that reaches something Private is in **History** without its names, and can be undone for ten minutes; after that, show what's Private first. Deleting a folder that has something Private in it asks you to show it first, and emptying the Trash leaves what's Private there.
- **Not covered:** recipes and characters, which are lists shared with Model Librarian; copies you exported; sidecar files beside the pictures; and the Gallery's own data folder (its index, thumbnails and backups). A smart folder or album can't be Private itself: make what it looks for Private.

## Safety

- In **History**, deletes, picks and rejects made one after another (up to ten minutes apart) are one line, with **Undo all**. Open it to see each step and undo just one. Ctrl+Z still undoes the latest step only.
- Indexing only reads. Files are moved or deleted only when you ask, and what you change about them is in **History** with **Undo** (Ctrl+Z), their notes, artists and characters too. Two things aren't: the **Prompt** card on a character's page (its series, tags and outfits), and recipes.
- A move shows what will happen first and only goes into your library folders. Across drives it copies, compares the copy with the original from start to end, then removes the original.
- **Delete** moves a file to the Gallery's Trash (a hidden `.mlg-trash` folder in its own library folder), from where **Put back** restores it. Emptying the Trash sends files to the Windows Recycle Bin.
- The Gallery listens on 127.0.0.1 only, with a new token each start; other programs and web pages can't use it. What goes out, and when:
  - **Open in ComfyUI**, **Queue variations**, **Run through a workflow** (which sends it a copy of the pictures you pick) and **Get it with Model Librarian** talk to the ComfyUI address you set, and **Send to Eagle** to Eagle at the address in Settings (this PC's own, unless you change it).
  - A model's **Missing** chip opens a CivitAI search for its name in your browser.
  - Recipes reads a CivitAI image or a picture you give it a link to (public `https://` addresses only, never one on your own network). The links you save with the Chrome extension's recipe button wait in your Downloads, and with Recipes on the Gallery reads those by itself while it's open.
  - **Updates**, only if you turn them on, ask GitHub for the latest version: once a day, and when you press **Check now** or **Install**.
  - Nothing else: no account, no statistics, nothing about you or your library.
- What goes wrong is noted in a small file, `log.txt`, beside the Gallery's settings on your PC (half a megabyte at most). It's never sent. **Settings → If something goes wrong → Copy details** shows it, with the versions and the library's size, to paste into a bug report; file names, paths, prompts and keys are left out as it's written.
- **Phone and tablet** is off until you turn it on. Then the Gallery also listens on one network, on a port of its own: Tailscale's addresses (answering only your own account's devices) or the home network's address. It answers only devices you've paired and only private addresses: a request from the internet isn't answered, even if a router forwards the port. A paired device can look and organise; it can't change Settings or folders, move, rename or empty anything. Its key changes as it's used, and an old copy that turns up gets the device unpaired. Only the Gallery's own address or name is answered, and the Tailscale command is only ever the one Tailscale installs.
- **Starting at sign-in** is off until you turn it on in Settings, In the background: it adds the Gallery to your own Windows user's sign-in list (the Run key), and turning it off takes it out again.
- **Updates** are off until you turn them on, and while they're off the Gallery never asks GitHub (**Check now** and **Install** wait for the switch). Checking only reads GitHub's list of releases. An update is checked against its SHA-256 before it's unpacked beside the app, and the Gallery swaps it in at its next start, while it's closed.

# Installing, updating and removing

## Run the installer (Recommended)

1. From the [latest release](https://github.com/EY4O/Model-Librarian-Gallery/releases/latest), download **Model-Librarian-Gallery-&lt;version&gt;-setup.exe** (about 115 MB; it brings its own Python and ffmpeg).
2. Run it. The program isn't signed yet, so Windows SmartScreen may warn you the first time: choose **More info → Run anyway**.
3. Choose **Install**. It installs for you alone, without asking for an administrator, into `%LOCALAPPDATA%\Programs\Model Librarian Gallery`; adds the Gallery to the Start menu (and the desktop, if you tick it) and to **Settings → Apps**; and starts it.

To keep it up to date, turn on **Settings → Updates**; running a newer installer over it works too (close the Gallery first). To remove it, use **Settings → Apps → Model Librarian Gallery → Uninstall**: your index, thumbnails and settings stay unless you tick the box, and your pictures and libraries are never touched.

## Download the portable folder

1. From the [latest release](https://github.com/EY4O/Model-Librarian-Gallery/releases/latest), download **Model-Librarian-Gallery-&lt;version&gt;-portable.zip**.
2. Unzip it somewhere outside OneDrive, such as `%LOCALAPPDATA%\Programs`.
3. Start **Model Librarian Gallery.exe** in the unzipped folder, then use **Settings → Add the Gallery to the Start menu**. To keep it up to date, turn on **Settings → Updates**.

## Build the portable folder

Build it once from a checkout. It copies a standalone Python 3.12 and ffmpeg from your PC; only the app's packages are fetched, if uv doesn't have them yet:

```bash
git clone https://github.com/EY4O/Model-Librarian-Gallery.git
cd Model-Librarian-Gallery
uv run --python 3.12 --no-project tools/build_portable.py
```

It lands in `%LOCALAPPDATA%\Programs\Model Librarian Gallery`. Start **Model Librarian Gallery.exe** there, then use **Settings → Add the Gallery to the Start menu**. To keep it up to date, turn on **Settings → Updates**.

## Run from the checkout

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/), which fetches the right Python by itself:

```bash
git clone https://github.com/EY4O/Model-Librarian-Gallery.git
cd Model-Librarian-Gallery
run.bat
```

The first start sets up the app's own Python in `.venv`; later starts open straight away. `run.bat --browser` opens it in your browser instead of its own window.

## Optional companions

- **ffmpeg** — for video posters and lengths. The portable folder (downloaded or built) brings its own; otherwise the one on PATH is used, or set its path in **Settings**.
- **Model Librarian** — found by itself in your models folder (`.sm_model_fetcher`), or asked for from a ComfyUI running on this PC. It links your files to the models you have, in every folder ComfyUI knows and in Model Librarian's archive (with 1.33 or newer; a model there says **Archived**, not **Missing**), shows the ones you never use, and receives **Save as recipe**.
  It also tells Model Librarian how much you use each model (`gallery_use.json` in that folder, on this PC): how many pictures, when the newest was made, and the strengths with their average rating, for a recent Model Librarian to show on the model's card. Counts only: no names, folders, prompts, tags or characters. **Settings → Model Librarian and ComfyUI → Your pictures' models** turns it off and deletes the file.
- **ComfyUI with Model Librarian 1.23 or newer** — for **Open in ComfyUI** (1.29.0 or newer to open a recipe in its Recipes tab); set ComfyUI's address in **Settings** if it isn't `http://127.0.0.1:8188`. **Queue variations** and **Run through a workflow** need only ComfyUI itself.
