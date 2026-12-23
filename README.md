# Pylon: Juxtopposed's VLC redesign as a working media player

**Pylon is the Juxtopposed VLC redesign, built for real.** Juxtopposed's VLC redesign concept was watched by 700,000 people; Pylon turns it into a working, free and open-source media player for Windows, Linux and macOS. Pylon runs on VLC's engine, so it plays everything VLC plays, with the redesign's calmer interface and features of its own on top: hover-only controls, seek bar previews, a music library, subtitle download, media keys, night mode and auto-updates.

### [⬇ Download page: nirmaljosephukken.github.io/pylon-player](https://nirmaljosephukken.github.io/pylon-player/)

**Direct downloads:** [Windows](https://github.com/nirmaljosephukken/pylon-player/releases/latest/download/Pylon-Setup-1.9.1.exe) · [Linux](https://github.com/nirmaljosephukken/pylon-player/releases/latest/download/Pylon-1.9.1-x86_64.AppImage) · [macOS](https://github.com/nirmaljosephukken/pylon-player/releases/latest/download/Pylon-1.9.1-macOS.zip) · [All releases](https://github.com/nirmaljosephukken/pylon-player/releases)
You also need [VLC](https://www.videolan.org/vlc/) installed. See [Install](#install).

**New to Pylon?** The [user guide](https://nirmaljosephukken.github.io/pylon-player/guide.html) shows every screen, panel and setting with pictures and step-by-step how-tos. It's also available as a [PDF](https://nirmaljosephukken.github.io/pylon-player/guide/Pylon-User-Guide.pdf).

**The story:** [700,000 people watched a VLC redesign. I built the player.](https://dev.to/nekku/700000-people-watched-a-vlc-redesign-i-built-the-player-1aio) · [Demo video](https://youtu.be/vCV3B_blLU0)

Pylon puts a new interface on top of libVLC, the engine inside VLC media player. VLC still does all the playback, decoding, subtitles and streaming, so Pylon plays everything VLC plays. The interface is built around the way people actually watch: quiet bars that get out of the way, a thick seek bar, subtitle timing you can see, per-show presets, and a library and queue you can reach without leaving the video.

> **Beta.** Runs on Windows 10/11, Linux and macOS. Bug reports are very welcome.

![Pylon playing a video](docs/player.png)

![Library, queue and settings sidebar](docs/panels.png)

## What's new

**1.9.1, the Christmas edition:** **Merry Christmas!** **Your year in Pylon** looks back at what you watched and listened to this year, made on your computer from Pylon's own history, and saves as a picture to share. A new **Festive** theme, light **snow** on the Home screen until 6 January (Preferences > Interface turns it off), and a **High contrast** theme. **Dailymotion links** play straight away, without any add-on (#102). **Free TV channels…** in Streams adds an iptv-org channel list by country, category or language (#105). A file that plays to the end can go to the **Recycle Bin** by itself, if you turn it on (#107). **Up next** shows the next episode in the last 10 seconds, with a ✕ to stop after this one. **Save a thumbnail sheet** of a whole video. On Windows, **recent files** are in the taskbar's jump list. Pylon can **pause while minimized**, stay **on top**, jump **3 s to 10 min** with the arrow keys, and **remember a speed for a folder**. Folders in the library show **how much you've watched** and which files are **New**, and a whole folder can be marked as watched. **Audiobooks** (.m4b) and the sleep timer's **Chapter end**. Picture in picture comes in three sizes with a progress line. **Back up and restore** your settings and history, and **portable mode** for a USB stick. Screen readers can name every button, and Tab and Enter reach the Home screen's cards. Nothing new opens a port or asks for a permission.

_Re-released on 23 December 2026: the first 1.9.1 build showed the wrong icon when pinned to the Windows taskbar. If you installed it earlier today, install 1.9.1 again, then unpin Pylon and pin it again._

**1.9.0, the feature edition:** Mark where a show's **intro ends** and where its **credits start** once (Settings > Playback), and every episode in the folder skips them; a chapter called Opening or Intro gets a **Skip intro** button. **Subtitle line jumps** go to the previous or next line or play a line again (`Alt+Left`, `Alt+Right`, `Alt+Down`), and **All lines** lists every line to click, with a search box. **Second subtitles** show another subtitle file at the top of the picture, such as Japanese above English. **Read aloud** (`Shift+R`) says each subtitle line with the voices your computer already has. The sound can be **swapped left and right**, played from **one side** or in **mono**, placed around you in **headphones**, and moved up or down in **pitch** without changing the speed; songs and albums can play at the **same loudness** (ReplayGain). **Cut off black bars first** chains Auto with a crop ratio, and **Fill** crops the picture to the window. **Smooth colour banding** and **Reduce noise** clean up old video. **Copy the picture** (`Ctrl+Shift+C`), **save the A–B part as a clip**, **record a stream**, and **move a file to the Recycle Bin** from the library, the queue or the video's menu. The **sleep timer** turns the sound down over its last minute and can then quit Pylon, or sleep or shut down the computer after a 30-second countdown you can cancel. The window can **take the video's size** (50%, 100%, 200%), **full screen** can always go to the screen you pick, and on Windows the taskbar button shows the **progress** with **Previous, Play and Next** under its preview. **Accurate previews only** shows only seek previews taken right where you point. Nothing new to install, and no new permissions.

**1.8.2:** **Crop > Auto** (Settings > Video) finds black bars that are part of the picture itself, such as a 4:3 show uploaded as 16:9, and crops them off. **Seek previews** show the moment you point at: each one is labelled with the time it really shows, and resting the pointer fetches that exact moment. The **Network buffer** now also stretches the buffer of HLS and DASH streams at 30 and 60 seconds. With **Keep the controls visible** on, opening the Library on Windows no longer draws the top bar twice. The user guide and Good to know explain what to do when a web video won't open from the **Open in VLC** extension.

**1.8.1:** **Audio only** (Settings > Audio) plays the sound without the picture, for every file until you turn it off, and shows Now Playing instead of a black screen. The control bar shows the picture's **quality** (480p, 720p, 1080p, 4K) beside the time, and Preferences > Playback can cap the **quality of streams** to save data and set a bigger **network buffer** for patchy connections. **Battery saver** (Preferences > Performance) makes video decoding lighter for older laptops. **Right click** gets its own row in Preferences > Controls, every mouse button can **minimize** or **quit**, and full screen has a **minimize button**. Right-click a folder to **leave it out of the music scan**. Library folders that are gone are greyed out on the home screen, and **Remove from library** is in their right-click menu. Advanced users can type **extra VLC options** in Preferences. Installers downloaded by Update now are cleaned up afterwards.

**1.8.0:** **Media keys** and your system's media controls work with Pylon: the Windows overlay that appears with the volume keys, Linux desktop widgets and headset buttons (MPRIS), and the keyboard's media keys everywhere. **Night mode** (Settings > Audio, or `Shift+N`) turns loud scenes down and brings quiet talk up. **Hold** the mouse on the video, or `Shift+Space`, for 2× speed until you let go. **Click the time** (or `Ctrl+G`) and type where to go: `1:02:10`, `130`, `+30` or `50%`. **Download subtitles** from OpenSubtitles.com inside Pylon (`Shift+D`), with the ones made for your exact file marked, or for a whole folder at once. Songs with a **.lrc** file show **synced lyrics** next to the cover. Preferences can set the **volume Pylon starts at**. Streams sent by the **Open in VLC** browser extension play in Pylon (#91). Plus everything from the 1.7.2 fixes: sound from the start above 100% on Windows, **85%** and **100%** volume limits, **.pls**/**.xspf** playlists and VLC/foobar2000 playlists that open properly, and a file from another show no longer keeping the last show's picture settings.

**1.7.1:** With **Super Resolution** on, films that aren't the shape of the screen keep it in full screen, with their own black bars, as in VLC, and a normal window no longer shows a black picture. On Windows, Pylon no longer closes at the end of a song with the 3D spectrum visualization (it's no longer offered there). A damaged settings file is kept and restored from its backup instead of being wiped. Updates are checked against the release's checksums, VLC starts once instead of twice, online channel lists load without freezing the window, and menus show your own shortcuts. The Library tab sorts like the other tabs, snapshots go to your Pictures folder, and Pylon is offered for playlists in "Open with".

**1.7.0:** Songs can show one of VLC's **visualizations** (Settings > Audio), and Pylon can **skip the silence** at the start and end of songs. **Flip H** now goes with 90° and 270° rotation. Switching from **Shuffle** to **Stop** or **Loop** keeps the shuffled queue. On Windows, 10-bit HEVC videos that showed only subtitles over a black picture should now show the picture. The side panels **slide** in and out (you can turn it off in Preferences > Interface). On Wayland desktops such as COSMIC the floating controls now sit over the video where they belong and follow the window. With **Super Resolution** on, panels in full screen float over the video so it keeps the whole screen, and when an aspect ratio or crop can't fill the screen Pylon sets Super Resolution aside instead of showing a black picture. **Keep the controls visible** now makes the bars part of the window.

**1.6.5:** With **Super Resolution** on, the picture no longer goes black when you open a side panel in full screen or pick an aspect ratio that doesn't match the screen: Pylon now draws the black bars itself, so VLC's picture always fills its area exactly, and panels stay in full screen. **Keep the controls visible** now really puts the video between the bars instead of under them. Click a slider in the settings panel and **Left** and **Right** move it one step at a time.

**1.6.4:** Fixes: the window's close button works again after picture in picture, the seek bar stops following the pointer once you switch away from Pylon, **Repeat a part** keeps repeating while Pylon is minimized, and music has the right-click menu too. Picture in picture can be moved and resized while music plays with the interface hidden, **Play** on a folder, album or artist in **Shuffle** starts on a random song instead of always the first, and **Recently played** shows a stream's saved name instead of its address.

**1.6.3:** In **Shuffle**, what you add to the queue now lands at random places after what's playing instead of in order at the end. **Picture in picture** stays on top of other apps on Windows. With **Super Resolution** on, opening a side panel in full screen rebuilds the picture once the window has settled, so it shouldn't stay black.

**1.6.2:** A **✕** next to the menu (or **Ctrl+W**) closes the video and goes back to the home page without quitting. The crop row has **2.21:1** and **16:10**, and Preferences > Playback lets you pick which aspect ratios and crops to show from VLC's full list. Playlists and Streams can be sorted by **Recently played**, and each sort is now one entry with an arrow that turns the order round. **Previous** can go straight to the previous item instead of first starting the file again (Preferences > Playback). Text on a light accent colour is dark, so it stays readable.

**1.6.1:** On Linux, picture in picture no longer turns the video black until Pylon is restarted. The top and bottom bars no longer get left behind while you drag the window: they hide until it stops moving, and pinned bars move with it.

**1.6.0:** DVDs: `.iso` images and `VIDEO_TS` folders play with their menus, which you use with the arrow keys and Enter, and Pylon picks up the title you were watching. A **waveform** in the seek bar for music (or videos too, in Preferences). **Repeat a part** with **L** (A–B), **step back a frame** with **Shift+E**, **cast to a Chromecast** from the menu, **Shuffle all** in Music, and new sort orders: music by Recently played and Most played, playlists by how much you've watched. Fixes: a folder saved as a playlist sorts by file name again, not by the titles from its tags, and full screen with Super Resolution no longer goes black (panels open in a window while it's on).

**1.5.1:** New episodes added to a playlist or the queue now slot in next to the others from the same show, in order, and the queue and playlists have **Sort by name**. When a key is already taken, the shortcuts window offers to move it to the action you're changing. **A** and **C** step through aspect ratios and crops. Songs no longer appear in Continue watching: the Music section on the home screen starts with **Continue listening**, which picks an album up from the song you were on. Full screen with Super Resolution gets another fix for the picture going black while a panel is open.

**1.5.0:** Save `.m3u` channel lists in the Streams tab: import a file or drop it on the list, and it shows how many channels it has. Lists can grow with more streams and be exported. Pin streams, playlists, artists and albums to the top of their tabs. Reorder or hide any home screen section in Preferences, and there's a new Music section. The Recent tab has a right-click menu (play, queue, add to playlist, remove from Recent), and the update download bar uses your accent colour. Find online keeps a fixed order with your preferred site starred, and Super Resolution redraws more reliably in full screen.

**1.4.0:** Fixes a startup crash on Fedora and other Linux systems using PipeWire. A broken stream no longer skips to the next one, and the queue keeps its place. The queue button now switches between Stop, Shuffle, In order and Loop. Search long queues, raise the maximum volume to 150% or 200% in Preferences, and open Preferences with Ctrl+,. Streams sort the right way round, and the subtitle timeline's offset label is no longer cut off.

**1.3.10:** Files dropped onto Pylon or opened with "Open with" now play in name order, so episodes stay in sequence. Saved streams can be renamed and their links copied, from the library and the queue. Double-click an equalizer slider to reset it. Find online offers several subtitle sites and searches by show or film name. With RTX Video Super Resolution on, the picture now redraws correctly after panels open or close and in full screen. The Linux AppImage no longer picks up the system's Qt add-ons, and its startup log records more detail for crash reports.

**1.3.9:** Zooming into the video now always fills the window with the right part of the picture. Picture in picture is borderless: drag the video to move it and drag an edge to resize it. On Windows, Preferences can turn on RTX Video Super Resolution for sharper upscaling on NVIDIA RTX and Intel graphics. On Mac, the top bar now sits flush with the top of the screen in full screen.

**1.3.8:** A custom 10-band equalizer with a preamp (saved, and remembered by per-show presets), plus a short description for every built-in preset. Zoom into the video with Ctrl+scroll or Ctrl+= / Ctrl+-, drag to look around, Ctrl+0 to reset. Ctrl+Shift+L shows or hides both side panels. Clicking the Library or Music tab you're already on takes you back to its start. Playlists and streams list the newest first. Changing sharpening while paused now keeps the same frame, and the sharpening slider moves in finer steps.

**1.3.7:** Fixes the Linux AppImage crashing at startup on newer distributions such as Fedora 44. Saved custom colours now stay after a restart, each sidebar can open on a tab you choose, folders can be added to the library from their right-click menu, and more sorting options (date modified, most items).

**1.3.6:** Configure video mouse buttons in Preferences > Controls, disable left double-click for immediate single clicks, keep the cursor visible in dialogs, and fix Linux AppImage compression compatibility.

**1.3.5:** Hide Continue watching, Recently played and home playlists independently, use optional simplified queue names, sort music/playlists/streams with visible result counts, and open the data folder from Privacy. Folder playlist names are suggested automatically, home cards have context menus, and neon colour swatches no longer crop. Includes the Mac VLC loader correction from the revised 1.3.4 Mac package.

**1.3.4:** Save folders and the queue to existing playlists without adding duplicate files. Collaboration artists appear separately when the library provides enough evidence, while album grouping stays intact.

**1.3.3:** Keep Preferences open while trying themes, save folders as playlists, search playlists and streams, click seek previews to jump to their recorded time, and use side panels without the playback bars covering them.

**1.3.2:** Smoother seeking: clicking or dragging the seek bar no longer makes the picture flicker. The release notes in the update window are readable again.

**1.3.1:** Pylon now tells you when a new version is out, and on Windows updates itself with one click (your library, presets and settings are kept). Playlists continue from the first item you haven't finished. Mark things as watched straight from Continue watching, or select several items in the queue and mark or remove them together. Shuffle is now an on/off switch: click again to get the original order back. Presets now restore Sharpen and apply picture settings like saturation reliably. The logo's play triangle is centred properly.

**1.3:** Themes. Dark, Pitch black, Warm grey and Midnight blue, a custom tint from any colour, and four **neon themes** (Neon, Sunset, Aurora, Synthwave) with gradient highlights and a soft glow. Preferences > General > Theme.

![The four neon themes: Neon, Sunset, Aurora and Synthwave](docs/themes.png)

**1.2.1:** Polish from the first round of user feedback. A Sharpen slider, an option to keep the controls visible outside fullscreen, a new play button and a rounder volume cone, watch progress on the home page, cleaner titles, and a tidier settings panel.

**1.2:** Preview pictures on the seek bar, and a music library sorted by artist and album.

![Preview picture while hovering the seek bar](docs/seek-preview.png)

![Music library: artists, albums and songs with cover art](docs/music.png)

Full history on the [Releases](../../releases) page.

## Background: Juxtopposed's VLC redesign

The designer [Juxtopposed](https://www.youtube.com/@juxtopposed) published a VLC redesign concept: a cleaner, modern take on VLC media player, watched by hundreds of thousands of people. It was a design in Figma, not an app you could install. Pylon is that Juxtopposed VLC redesign built as a real player you can download, on top of VLC's own engine.

The interface follows the **VLC redesign concept by [Juxtopposed](https://www.youtube.com/@juxtopposed)**:

* Video: [the VLC redesign walkthrough](https://www.youtube.com/watch?v=ERFeOgqk324)
* Design file: [VLC redesign on Figma Community](https://www.figma.com/community/file/1691465999134370980/vlc-redesign)
* Site: [juxtopposed.com](https://www.juxtopposed.com/)

That redesign was a design concept made in Figma, shared free on Figma Community under the [Creative Commons Attribution 4.0 licence (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/). Pylon is an independent, adapted implementation of many of its ideas, rebuilt in code with changes and additions. No files or artwork from the Figma file are included in this repository. Juxtopposed isn't involved in Pylon, doesn't endorse it, and isn't responsible for its bugs.

Pylon is **not affiliated with, sponsored or endorsed by VideoLAN**. VLC and the VLC cone logo are trademarks of VideoLAN. If you like VLC, consider [donating to VideoLAN](https://www.videolan.org/contribute.html).

## Install

Pylon plays everything through **VLC**, which you install yourself (Pylon never includes it). Then grab the Pylon download for your system from [Releases](../../releases).

| | Windows 10 / 11 (64-bit) | Linux (x86-64) | macOS 14+ |
| --- | --- | --- | --- |
| **1. VLC** | [VLC 64-bit installer](https://www.videolan.org/vlc/download-windows.html) | `sudo apt install vlc` (Ubuntu, Debian, Mint), `sudo dnf install vlc` (Fedora, from RPM Fusion), `sudo pacman -S vlc` (Arch) | [VLC for macOS](https://www.videolan.org/vlc/download-macosx.html), dragged into Applications |
| **2. Pylon** | `Pylon-Setup-1.9.1.exe` | `Pylon-1.9.1-x86_64.AppImage` | `Pylon-1.9.1-macOS.zip` |
| **3. Run** | Run the setup. No admin rights needed. | `chmod +x Pylon-*.AppImage`, then double-click it | Unzip, move **Pylon** to Applications, see the first-launch note below |

Nothing else is needed: each download carries its own Python and Qt.

**Windows.** Setup installs Pylon for your account only, adds Start menu and desktop shortcuts, and lists Pylon under "Open with". Remove it from **Settings > Apps**. Your library and history stay in `%APPDATA%\Pylon` unless you delete that folder.

**Linux.** Needs glibc 2.34 or newer (Ubuntu 22.04+, Debian 12+, Fedora 35+). The first launch adds Pylon to your applications menu and "Open with". On Wayland it runs through XWayland, because VLC draws video into an X11 window. The **Flatpak and Snap versions of VLC can't be used** by other apps, so install VLC from your distribution's packages.

**macOS.** Pylon isn't signed by Apple, so the first launch is blocked. Open **System Settings > Privacy & Security**, scroll down and click **Open Anyway** next to Pylon, then confirm. Pylon works on Apple Silicon and Intel Macs.

### "Windows protected your PC"

Pylon's installer and `Pylon.exe` aren't code-signed yet, so Windows SmartScreen may warn you the first time. Click **More info**, then **Run anyway**.

### Make Pylon your default player (Windows)

Setup lists Pylon for 34 video and audio types. Windows doesn't let apps make themselves the default, so the last click is yours:

* right-click a video, choose **Open with**, then **Choose another app**, pick **Pylon** and click **Always**, or
* open **Settings > Apps > Default apps**, type a file type such as `.mkv` in the top box, click the current app and choose Pylon.

Opening another file while Pylon is running plays it in the same window.

### VLC somewhere unusual?

Pylon looks in the usual install places, and in a `VLC` folder inside, next to or a few folders above Pylon's own folder (so `E:\Apps\Pylon\…` finds `E:\Apps\VLC`). If it still says it can't find VLC (a portable VLC, say), click **Locate VLC folder…** in that message, or use **Preferences > Performance > Use VLC from a folder…**. Pylon starts using it right away.

### Run from source instead

Windows: install 64-bit Python 3.10+, then double-click `setup.bat` in a clone of this repo. Any OS: `pip install -r requirements.txt`, then `python main.py`. How the downloads are built is described in [`packaging/`](packaging/).

## Features

| | |
| --- | --- |
| **Quiet bars** | Top and bottom bars float over the video, appear when you move the mouse, and vanish when you stop. They work in fullscreen too, so the title is always one hover away. `H` hides everything. Prefer them always on screen? **Preferences > Interface > Keep the controls visible**. |
| **Controls** | Play on the left with previous and next around it. Fullscreen and picture-in-picture at top right. One menu button instead of a duplicate menu bar. |
| **Thick seek bar** | Along the bottom edge, with bookmark ticks and chapter marks. Hover to see a **preview picture** of that moment. Previews are made in the background the first time you play a video and kept for next time. For music the bar can show a **waveform** of the song (videos too, if you like: Preferences > Interface). |
| **Repeat a part** | Press `L` at the start and `L` at the end of a part, and it plays again and again until you press `L` once more. Also in the Playback tab and the right-click menu. |
| **DVDs** | Open a DVD image (`.iso`) or a copied DVD folder (`VIDEO_TS`) and it starts at the disc's menu: arrow keys to choose, Enter to play. Titles, arrow buttons and Disc menu are in the Playback tab. Pylon remembers the title and time you stopped at. |
| **Cast** | Menu > Cast to sends the video to a Chromecast on your network, from the point you were at. |
| **Cone volume** | A volume control shaped like a cone. Click, drag or scroll. Goes to 125%, or to 85%, 100%, 150% or 200% if you change the limit in Preferences > Playback. |
| **Night mode** | Settings > Audio or `Shift+N`. Pylon reads the file's sound first (a few seconds for a film), then turns loud scenes down before they arrive and brings quiet talk up. Your volume stays where you put it. |
| **Media keys** | Play/pause, next, previous and stop keys, headset buttons, the Windows media overlay and Linux media widgets (MPRIS). On macOS the media keys work while Pylon is in front. Preferences > Playback can turn it off. |
| **2× while held** | Hold the left button on the video, or `Shift+Space`, to play at 2× until you let go. |
| **Go to a time** | Click the time (right-click switches to time left) or press `Ctrl+G`, then type `1:02:10`, `62:10`, `130` (1:30), `+30`, `-10` or `50%`. |
| **Synced lyrics** | A `.lrc` file with the same name as the song shows its lyrics next to the cover, following the song. Click a line to jump there. |
| **Subtitle and audio buttons** | Bottom right. Audio also lists output devices (speakers, headphones). |
| **Queue** | A real queue. Drag files in from the library or from Explorer, and reorder by dragging. Playing a file queues the rest of its folder, so the next episode just plays. Select several items (`Ctrl` or `Shift` click) and right-click to mark them watched or remove them, or press `Delete`. The **queue mode** button cycles through Stop (grey: stop when the item ends), Shuffle, In order and Loop (play the item again). Leaving Shuffle puts the original order back. Choose the starting mode in Preferences. |
| **Settings sidebar** | `Ctrl+T`. Subtitles, Audio, Video, Playback and Bookmarks tabs, without a dialog covering the video. |
| **Subtitle timeline** | See where subtitle lines fall around the playhead and drag them until they line up with the speech. Sliders and the `G` / `J` keys also work. |
| **Subtitle look** | Relative or exact pixel size, font, color, outline, background and position. |
| **Per-show presets** | Save timing, look, tracks, speed and filters once. Every file in that folder gets them automatically. |
| **Default tracks** | Pick a subtitle or audio language to switch to on every episode. |
| **Add subtitles in bulk** | To this file, a whole folder or the whole queue. Files are matched by name or episode number (S01E02, 1x02, E02), you can fix any pairing, and pairings are remembered. **Download…** gets them from OpenSubtitles.com, one you pick for a file or the best for every video, and "Search online" opens subtitle sites in your browser. |
| **Picture and sound presets** | Vivid, Bright, Cinema, Soft, Mono, plus sliders and **Sharpen**. VLC's equalizer presets as one-click chips. Rotate, flip, crop, zoom and aspect ratio. Crop **Auto** finds black bars built into the picture, **Fill** crops to the window's shape, and **Cut off black bars first** does both, for a 4:3 show with black sides on a 16:10 screen. |
| **Playback** | Speed, sleep timer (including "end of this file"), queue mode, starting the queue again at the end, and media info. The sleep timer fades the sound out over the last minute and can then pause, quit Pylon, or put the computer to sleep or shut it down (with 30 seconds to cancel). |
| **Skip intro and credits** | Mark where a show's intro ends and where its credits start once (Settings > Playback), and every file in that folder starts after the intro and moves on to the next episode at the credits. Files with a chapter called Opening or Intro get a **Skip intro** button. |
| **Subtitle lines** | `Alt+Left` / `Alt+Right` jump to the previous or next line, `Alt+Down` plays the line on screen again. **All lines…** lists every line with a search box; click one to go there. |
| **Two subtitles at once** | Settings > Subtitles > Second subtitles shows another subtitle file at the top of the picture, for learning a language or watching with someone. |
| **Sound tools** | Sound channels (swap left and right, left only, right only, mono), surround sound for headphones, pitch up or down 12 semitones without changing speed, and songs at the same loudness (ReplayGain, per song or per album). Settings > Audio. |
| **Clips and recording** | Repeat a part, then **Save as a clip** to keep just that part as a file in Videos\Pylon. **Record the stream** saves a live stream while you watch. Cuts land on the nearest key frame. |
| **Copy the picture** | `Ctrl+Shift+C` puts the current frame on the clipboard, ready to paste. |
| **Recycle Bin** | Right-click a file in the library, queue or video and move it to the Recycle Bin (Trash on Linux and macOS), so you can tidy up after watching. |
| **Window and screens** | Right-click > Video > Window size: 50%, 100%, 200% of the video or as big as fits. Preferences > Interface can size the window to each video and choose which monitor full screen uses. |
| **Your year in Pylon** | Menu > Your 2026 in Pylon: hours of video and music, your top shows, films and songs, and your busiest month, made on your computer from Pylon's own history. **Save as a picture** to share it. Over the holidays it's on the Home screen too, with light snow (turn it off in Preferences > Interface). |
| **Up next** | In the last 10 seconds of an episode the control bar shows what plays next. Click it to play it now, or ✕ to stop after this one. |
| **Thumbnail sheet** | Right-click > **Save a thumbnail sheet**: one picture with 9 to 25 frames from the whole video and their times, saved in Pictures\Pylon. |
| **Dailymotion and free TV** | Paste a Dailymotion link (a watch page, dai.ly link or embedded player) and it plays (#102). **Free TV channels…** in Streams adds a list of free channels from the [iptv-org](https://github.com/iptv-org/iptv) community by country, category or language (#105). |
| **Tidy as you go** | Preferences > Playback > **Finished files to the Recycle Bin**: a file that plays to the end goes to the Recycle Bin by itself (#107). Off unless you turn it on. |
| **Library marks** | Folders show "3 of 10 watched" and how many files are **New** (arrived in the last two weeks and not played). Right-click a folder to mark it all as watched. |
| **Audiobooks** | .m4b files play with their chapters, and Pylon remembers where you stopped. The sleep timer can stop at the **Chapter end**. |
| **Your way** | Preferences: jump lengths for the arrow keys, keep Pylon **on top** (always or while a video plays), **pause while minimized**, picture-in-picture size and progress line. Speed > **Use this speed for this folder**. |
| **Backup and portable mode** | Preferences > Privacy backs up settings, playlists, bookmarks and history to one file and restores them. An empty file called `portable` next to Pylon keeps everything in a "Pylon data" folder beside it, for a USB stick. |
| **Taskbar** | On Windows the taskbar button shows how far into the file you are, and its preview has previous, play/pause and next buttons (with Media keys on in Preferences > Playback). Right-click it for your recent files. |
| **Cleaner picture** | Settings > Video: **Smooth colour banding** for skies and dark scenes, **Reduce noise** for grainy or old video. |
| **Music** | Songs from your library folders, sorted by **artist, album and song**, with cover art from the files. Open an album and press Play, or double-click any song. **Shuffle all** plays everything in the view in a random order, and you can sort by Recently played or Most played. |
| **Library** | Opens from the folder name in the top bar without leaving the video. Back, forward, up, address bar, search, sorting (including unwatched first), pins, recent files, playlists and streams. |
| **Continue watching** | A home page with what you were watching and how far you got, plus a "Continue from 12:34" button next to the play controls. Hover a card and click ✓✓ to mark it as watched. Music has its own **Continue listening** row that resumes an album from the song you were on. Playlists show how many items you've watched and pick up from the first one you haven't finished. |
| **Streams** | Paste a link or a channel list (`.m3u`) and it becomes a queue of channels. Import `.m3u` files (or drop them on the Streams tab) to keep them as channel lists, with a channel count, more streams added later, and export. Pin favourites to the top. |
| **Bookmarks** | `Ctrl+B` adds one instantly. A list with chapters in the sidebar. |
| **Shortcut hints** | On-screen messages show which key you pressed. Every shortcut can be changed (`F1`). |
| **Themes** | Dark, Pitch black, High contrast, Warm grey, Midnight blue, a custom tint from any colour, and **neon** themes (Neon, Sunset, Aurora, Synthwave, Festive) with glowing gradient highlights. Preferences > General. |
| **Updates** | Pylon checks once a day whether a new version is out. On Windows, **Update now** downloads and runs the installer for you; on Linux and macOS it opens the download page. Menu > Check for updates. |
| **Download subtitles** | `Shift+D`, or Find online in the Subtitles tab. Searches OpenSubtitles.com for the file and marks the subtitles made for that exact file. No setup needed. Without an account OpenSubtitles allows a few downloads a day; sign in with a free OpenSubtitles.com account in Preferences > Subtitles for your account's daily limit. |
| **Read aloud** | Settings > Subtitles or `Shift+R`. Each line of the subtitle file is said as it comes up, with the voices your computer already has, in step with jumps, pauses, speed and subtitle timing. Pick the voice, speed and volume; sounds like [door slams] can be left out. Works with subtitle files (added, downloaded or next to the video), not subtitles stored inside the video. |
| **Audio only** | Settings > Audio, or the right-click menu. The sound without the picture, for every file until you turn it off: less power, and Now Playing instead of a black screen. |
| **Streams your way** | The quality playing shows beside the time. Preferences > Playback caps HLS and DASH streams at 1080p, 720p or 480p to save data, and keeps up to 60 seconds of a stream ready for patchy connections. |
| **Preferences in plain words** | Accent color, auto-hide delay, resume behaviour, subtitle auto-detection, the volume Pylon starts at. Each has an info icon. |

![Home page](docs/home.png)

## Keyboard

| Key | Action |
| --- | --- |
| Space | Play / pause |
| Left / Right | Jump 10 s (with Ctrl: 1 min); change both in Preferences > Playback |
| Up / Down | Volume |
| M | Mute |
| F or Enter | Fullscreen |
| Esc | Leave fullscreen or picture-in-picture |
| Ctrl+P | Picture-in-picture |
| H | Hide the interface |
| N / P | Next / previous |
| Ctrl+W | Close the video and go home |
| [ ] = | Slower, faster, normal speed |
| G / J | Subtitles earlier / later (50 ms) |
| Shift+K / K | Audio earlier / later |
| V / B | Next subtitle / audio track |
| A / C | Next aspect ratio / crop |
| Shift+R | Read subtitles aloud on or off |
| Alt+Left / Alt+Right | Previous / next subtitle line |
| Alt+Down | Play the subtitle line again |
| Ctrl+Shift+C | Copy the picture |
| Ctrl+B | Bookmark |
| Ctrl+L / Ctrl+T / Ctrl+Q | Library, settings sidebar, queue |
| Ctrl+Shift+L | Show or hide both side panels |
| Ctrl+scroll, Ctrl+= (or Ctrl and +) / Ctrl+- | Zoom into the video (drag to look around) |
| Ctrl+0 | Reset zoom |
| Ctrl+O / Ctrl+F / Ctrl+N | Open file, folder, stream |
| E / Shift+E | Next / previous frame |
| L | Repeat a part: set start, set end, off |
| Shift+S | Snapshot (saved to `Pictures\Pylon`) |
| Shift+Space (hold) | 2× speed while held |
| Ctrl+G | Type a time to jump to |
| Shift+N | Night mode |
| Shift+D | Download subtitles |
| Media keys | Play / pause, next, previous, stop |
| F1 | All shortcuts (changeable) |

Mouse: click the video to play or pause, hold for 2× speed, double-click for fullscreen, scroll for volume, right-click for the menu. Click the time to type where to go. Preferences > Controls changes what each button does, including right-click, and can make a button minimize or quit Pylon. Minimize, Quit and Audio only can also have keys of their own (`F1`).

## Good to know

* **Pylon is just a player.** It doesn't include or host any films, shows, music or streams. **Free TV channels…** only adds the address of a public list made by the iptv-org community when you ask for it. Only play things you have the right to play.
* **Your data stays on your computer.** History, resume points, presets, bookmarks and subtitle pairings are stored in `data.json` in `%APPDATA%\Pylon` (Windows), `~/.local/share/pylon` (Linux) or `~/Library/Application Support/Pylon` (macOS). Pylon goes online only when you open something online (a stream, a Dailymotion link, a free TV list, a subtitle search) and for a once-a-day update check: an anonymous request to GitHub for the list of Pylon releases. When you open the Cast menu, Pylon looks for Chromecasts on your local network. Nothing about you or your files is sent, and you can turn it off in Preferences > Privacy.
* **VLC location.** Pylon finds a normally installed VLC by itself. For a portable VLC use **Locate VLC folder…** (no restart needed), put it in a `VLC` folder next to Pylon, or set the `PYLON_VLC_DIR` environment variable.
* **Some changes restart the video.** Changing the subtitle look or rotating restarts the video at the same spot, because VLC reads those settings when its engine starts.
* **A web video won't open from the Open in VLC extension?** Many sites play their videos in an embedded player that comes from another site. If the extension sends Pylon the outer page, the video often won't play (VLC can't play it either). Find the embedded player's own link with a browser extension such as [checkIframe](https://github.com/CarlosAMolina/checkIframe) or Iframe QuickLink, open that link in its own tab, and send it to Pylon from there. Thanks to darklight9630-arch for the tip (#91).
* **Seek previews** work for video files on your computer (not online streams). Turn them off in **Preferences > Interface** if you prefer, or turn on **Accurate previews only** there to see only previews taken right where you point (a few minutes of background work per video, about 30 MB per hour of video).
* **Read aloud** needs no setup on Windows and macOS. On Linux it uses `espeak-ng`, `espeak` or Speech Dispatcher (`spd-say`), which most desktops have; without one the option is greyed out and says what to install.
* **Not built yet** (from the original concept): reverse playback and a drag-and-drop layout editor.
* **DVDs** play from `.iso` images and copied `VIDEO_TS` folders. Encrypted discs in a drive and Blu-ray menus depend on what your VLC supports.

## Reporting a bug

1. Note what you did and what happened.
2. Find Pylon's `error.log` and `vlc.log`, in a `logs` folder: next to Pylon on Windows (`%LOCALAPPDATA%\Programs\Pylon\logs` for an installed copy), `~/.local/share/pylon/logs` on Linux, `~/Library/Application Support/Pylon/logs` on macOS.
3. On Windows you can also run **`diag.bat`** in the Pylon folder. It plays your last file straight through the VLC engine and writes `logs\diag.txt`.
4. Open an issue and attach the logs. **Check them first**: they contain your file names and folder paths.

## Project layout

```
main.py              entry point
app/                 the application: engine.py (VLC), window*.py (main window, menus, playback),
                     library*.py (library, music, queue), sidebar.py, dialogs.py, waveform.py, thumbs.py
launcher/            source for Pylon.exe (the small Windows launcher)
packaging/           how the Windows installer, Linux AppImage and macOS app are built
setup.bat            run-from-source setup on Windows
register_pylon.bat   register a source checkout with Windows "Open with"
diag.bat, diag.py    playback diagnostics
```

## Licence

Pylon's code is under the [MIT licence](LICENSE). It uses libVLC (LGPL 2.1+), python-vlc (LGPL 2.1+) and Qt for Python (LGPL v3), none of which are included in this repo. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
