## Pylon 1.9.0: feature edition

A big one. Subtitles read aloud, a crop that first cuts off black bars built into the picture, accurate seek previews, and a long list of things other players have that Pylon didn't: skip intro and credits, subtitle line jumps, two subtitles at once, sound channels, pitch, ReplayGain, clips and stream recording, copy the picture, the Recycle Bin, sleep timer extras, window sizes, full screen on a chosen monitor, taskbar buttons and a cleaner picture. Nothing new needs an add-on, an internet connection or a permission. Thank you for the requests.

### New
- **Read subtitles aloud (#103).** Settings > Subtitles > **Read aloud**, `Shift+R`, or the Subtitles menu. Pylon says each subtitle line as it comes up, with the voices your computer already has. Nothing is downloaded or installed and no permission is asked for: Windows uses its own speech voices, a Mac its own voices, and Linux `espeak-ng`, `espeak` or Speech Dispatcher, which most desktops have. Without one, the option is greyed out and says what to install. Pylon reads the subtitle file from start to end rather than whatever is on screen, so every line is said once, when it starts, and it stays in step when you jump, pause, change the speed or move the subtitle timing. A long line with little time is read a bit faster, so it's finished before the next one starts. Pick the voice, speed and volume, which subtitle file to read when there are several, and whether to leave out sounds like [door slams], ♪ music ♪ and speaker names. It works with subtitle files (.srt, .vtt, .ass) you add, download from OpenSubtitles or keep next to the video. Subtitles stored inside the video file can't be read aloud, because VLC doesn't hand their text to other programs.
- **Crop chain: cut off black bars first (#100).** Settings > Video > Crop > **Cut off black bars first**. With it ticked, a crop ratio first takes off the black bars built into the picture (as **Auto** finds them) and then crops what's left to that ratio. A 4:3 show uploaded as 16:9 with black sides can lose the sides and then be cropped to 16:10 to fill a 16:10 screen. The `C` key and presets keep the choice.
- **Fill (#100).** A new crop that crops the picture to the shape of the window, so it fills it with no black bars, and follows the window when it changes size or goes full screen. With **Cut off black bars first**, the built-in bars go first.
- **Accurate previews only (#100).** Preferences > Interface. Pylon makes a seek preview for every second of a video (at most 3,600, so one every 2 seconds for a two-hour film) in the background, and shows one only when it was taken within about half a second of where you point. Until it has that one, you see the time and how far along the previews are. It takes a few minutes per video and about 30 MB of disk space per hour of video, and a video closed halfway carries on from where it stopped next time. Off by default.

- **Skip intro and credits.** Settings > Playback > **Intro ends here** and **Credits start here**. Mark them once while watching an episode and every file in that folder starts after the intro and goes on to the next episode when the credits start. A file with a chapter called Opening, Intro or OP gets a **Skip intro** button while that chapter plays.
- **Subtitle lines.** `Alt+Left` and `Alt+Right` jump to the previous or next subtitle line, `Alt+Down` plays the line on screen again. **All lines…** in Settings > Subtitles lists every line with a search box and follows along as the video plays; click a line to go there.
- **Two subtitles at once.** Settings > Subtitles > **Second subtitles** shows a second subtitle file at the top of the picture, handy for learning a language.
- **Sound channels.** Settings > Audio or Audio > Channels in the menu: Normal, Swap left and right, Left only, Right only, or Mono. Also **Surround sound for headphones**.
- **Pitch.** Settings > Audio. Move the sound up or down by up to 12 semitones without changing the speed.
- **Songs at the same loudness.** Settings > Audio. Uses the ReplayGain values stored in your music, per song or per album, so you don't have to touch the volume between albums.
- **Save a clip.** Repeat a part (`L` twice), then **Save as a clip** in the Playback tab or the Repeat menu. Pylon saves that part as a new file in Videos\Pylon without re-encoding, so it's quick and keeps the quality. The cut lands on the nearest key frame, so it can start a moment early.
- **Record a stream.** Right-click > **Record the stream**, or the button in the Playback tab, saves a live stream to Videos\Pylon while you watch. Press it again to stop.
- **Copy the picture.** `Ctrl+Shift+C`, the main menu or the right-click menu puts the current frame on the clipboard.
- **Move to the Recycle Bin.** Right-click a file in the library, the queue, recent files or the video itself and move it to the Recycle Bin (Trash on Linux and macOS). The video that's playing moves on to the next one first.
- **Sleep timer extras.** The sound fades out over the last minute, and when the timer ends Pylon can pause, quit, or put the computer to sleep or shut it down. Sleep and shut down give you 30 seconds to cancel.
- **Window size.** Right-click > Video > Window size: 50%, 100% or 200% of the video, or as big as fits. **Size the window to each video** in Preferences > Interface does it for every video.
- **Full screen on a chosen monitor.** Preferences > Interface > **Fullscreen on**.
- **Taskbar progress and buttons (Windows).** The taskbar button fills as the file plays, and its preview has previous, play/pause and next buttons. They come with **Media keys and the system's media controls** in Preferences > Playback, which is on unless you turned it off.
- **Cleaner picture.** Settings > Video: **Smooth colour banding** for skies and dark scenes, and **Reduce noise** for grainy or old video.

### Improved
- **Seek previews take less memory and disk space.** Previews are now kept as small pictures in a file that grows as they're made, instead of one big contact sheet, and the cache is capped at 1 GB. Previews from earlier versions are made again the first time you play each video.

### Downloads
| | Download |
|---|---|
| Windows 10/11 (64-bit) | `Pylon-Setup-1.9.0.exe` (installs over earlier versions, settings kept) |
| Linux x86-64 | `Pylon-1.9.0-x86_64.AppImage` |
| macOS 14+ | `Pylon-1.9.0-macOS.zip` |

Install VLC separately. Checksums are in `SHA256SUMS.txt`. Not affiliated with VideoLAN.

### Testing
New automated checks for 1.9.0:
- `tests/check_crop_chain_previews_read_aloud.py` (#100, #103): crop values and their names; black bars then a ratio, then Fill, worked out in source pixels the way VLC cuts a ratio, with anamorphic pictures and turned pictures; a plain ratio still goes to VLC as before; Fill follows the window's shape; the panel's box, the `C` key and presets keep the chain; previews for every second, shown only within 0.6 s, a file closed halfway carries on, the cache's limits; with real VLC, every accurate preview shows the second it is labelled with; subtitle lines cleaned for speaking; every line said once, on time, through jumps, pauses, double speed and subtitle delay, and a long line read faster; the speech programs' commands and voice lists; on Linux, real espeak-ng starts, pauses and stops; on Windows, the real Windows speech speaks (silently) with each of the first voices; the window finds the subtitle file next to the video, switches to one just downloaded, and says why it can't read when there's no file or no voice.
- `tests/check_features_1_9.py`: intro and credits marks per folder, the chapter skip and the credits jump; previous, next and again subtitle lines, the line list (one at a time, closed when the next file starts) and the second subtitle (only the video's own files); channels, pitch, ReplayGain, deband and noise reduction reaching VLC; clip names and recording options; Recycle Bin for the library, queue and playing file; sleep timer fade and end actions (the countdown going ahead without saying it won't, the fade turned off half way); the taskbar buttons added once, hidden when Media keys is turned off and shown again; window sizes clamped to the screen; full screen on a chosen screen; taskbar progress steps and buttons; every new shortcut free of clashes.

All 66 test files pass on Linux with real VLC 3.0 and espeak-ng, at 100% and 150% display scaling. Skip intro, subtitle lines, the second subtitle, copy picture, channels, pitch, deband, saving a clip, window size and the credits jump were also tried by hand in the app with real VLC. The Windows checks (including the real Windows voices and the taskbar) run on Windows before release.
