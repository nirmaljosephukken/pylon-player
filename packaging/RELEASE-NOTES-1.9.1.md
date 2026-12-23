## Pylon 1.9.1: Merry Christmas edition

Merry Christmas, everyone. Pylon started this year as a redesign I liked too much to leave as a video, and it ended up as a player people actually use every day. Thank you for the downloads, the bug reports and all the feature requests (darklight9630-arch, this release has three of yours). This one is a bit of a gift: everything that was parked, plus a few things for the holidays. Have a lovely break, and enjoy whatever you're watching.

Nothing in this release opens a network port, asks for a permission or needs an add-on.

### For the holidays
- **Your year in Pylon.** Menu > **Your 2026 in Pylon**, or the card on the Home screen over the holidays. Hours of video and music, your top shows, films and songs, how many files you watched to the end and your busiest month. It's worked out on your computer from the history Pylon already keeps, and nothing is sent anywhere. **Save as a picture** puts it in Pictures\Pylon to share.
- **Festive theme.** Preferences > General: deep pine green with red, gold and green highlights.
- **Snow on the Home screen** from 1 December to 6 January. It only runs while Home is on screen, never over a video, and Preferences > Interface turns it off. Battery saver keeps it off.

### New
- **Dailymotion links play (#102).** Paste a Dailymotion watch page, a dai.ly short link or an embedded player link (geo.dailymotion.com/player/...?video=...) and it plays, with no yt-dlp and nothing to install. Pylon asks Dailymotion's own player for the video's stream, the same way the website does, and VLC plays it. Dailymotion's own subtitles show up in the Subtitles menu. If Dailymotion won't play a video (private, removed, not in your country), Pylon says why. YouTube still isn't supported.
- **Free TV channels (#105).** Streams > **Free TV channels…** adds a list of free, publicly available TV channels from the [iptv-org](https://github.com/iptv-org/iptv) community, by country, category or language, or all of them. Pylon still doesn't bundle any channels: it only saves the address of the list you pick, fetches it when you open it, and puts the channels in the queue like any other .m3u list. Some channels may be offline or only work in their own country.
- **Finished files to the Recycle Bin (#107).** Preferences > Playback > **Finished files to the Recycle Bin**: Never (the default), Videos, or Videos and songs. When a file plays right to the end, Pylon moves it to the Recycle Bin (Trash on Linux and macOS) as it goes on to the next one. Only files on this computer, never discs or streams, and never a file the queue is looping. Pylon asks once before turning it on, and you can bring files back from the Recycle Bin until you empty it. What you watched still counts in your year in Pylon.
- **Up next.** In the last 10 seconds of an episode (5 minutes or longer), the control bar shows "Up next: Show · S01E05 · 8 s". Click it to play the next one now, or ✕ to stop after this one. With the credits skipped, it counts down to the credits.
- **Thumbnail sheet.** Right-click > **Save a thumbnail sheet**: one picture with a grid of frames from the whole video, each with its time, and the file's name, size, length and picture size at the top. 3×3, 4×4 (the default), 5×5 or 4×6 in Preferences > Interface. Saved in Pictures\Pylon.
- **Recent files in the jump list (Windows).** Right-click Pylon's taskbar button or Start menu entry for your last 10 files. Picking one opens it in the Pylon that's already running. Files you remove from the jump list stay out, and turning history off empties it.
- **Pause while minimized.** Preferences > Interface. A video pauses when you minimize Pylon and carries on when you bring it back. Music, audio only and picture in picture keep playing.
- **Keep Pylon on top.** Preferences > Interface: Never, Always, or While a video plays.
- **Your own jump lengths.** Preferences > Playback: Left and Right jump 3, 5, 10, 15, 20 or 30 seconds, and Ctrl+Left and Ctrl+Right 30 seconds to 10 minutes.
- **Speed per folder.** Right-click > Speed > **Use 1.5x for every file in this folder** (for lectures and podcasts), and **Stop using** it again. A folder's speed wins over a preset's.
- **Mini player.** Picture in picture comes in Small, Medium or Large (Preferences > Interface) and shows a thin progress line along its bottom edge while the controls are hidden.
- **Library marks.** Folders in the library show "3 of 10 watched" (or "all watched") and how many files are **New**: arrived in the last two weeks and not played yet. New files are marked too. Right-click a folder > **Mark folder as watched** (or unwatched).
- **Audiobooks.** .m4b files open in Pylon (and are offered in "Open with"), play with their chapters and pick up where you stopped. The sleep timer has **End of chapter**, which follows jumps and speed changes; in a file without chapters it stops at the end of the file instead.
- **Back up and restore.** Preferences > Privacy > **Back up settings and history…** saves settings, shortcuts, library folders, playlists, streams, bookmarks, presets and history in one file, without your OpenSubtitles password. **Restore from a backup…** puts them back, on this computer or another one.
- **Portable mode.** Put an empty file called `portable` next to Pylon and it keeps everything in a "Pylon data" folder beside it instead of your user folder, for a USB stick. If that folder can't be written (Program Files), Pylon uses the usual place.
- **High contrast theme.** Preferences > General: pure black, brighter secondary text and clear white edges.

### Improved
- **Screen readers and the keyboard.** Every icon button has a name a screen reader can say. Tab reaches the cards on the Home screen, which show a clear outline, and Enter or Space opens them. Buttons, tick boxes and lists show where the keyboard focus is.
- The Home screen's key hints show your jump length.

### Downloads
| | Download |
|---|---|
| Windows 10/11 (64-bit) | `Pylon-Setup-1.9.1.exe` (installs over earlier versions, settings kept) |
| Linux x86-64 | `Pylon-1.9.1-x86_64.AppImage` |
| macOS 14+ | `Pylon-1.9.1-macOS.zip` |

Install VLC separately. Checksums are in `SHA256SUMS.txt`. Not affiliated with VideoLAN.

### Testing
New automated checks for 1.9.1, in `tests/check_features_1_9_1.py` (31 tests): every kind of Dailymotion link, the player's answer and its errors, and the window looking the stream up first while the page link stays the file's name in Recent; iptv-org list addresses (the UK is "uk" there) and the picker; jump list quoting and which files go in it; thumbnail sheet times, file names and the picture's size; the holiday dates, the year's numbers (including files moved to the Recycle Bin) and the recap picture; snow that keeps falling inside the window; folder watched counts and New files; portable mode; screen reader names and Enter on a Home card; the Recycle Bin after a file ends (not when looping, and letting go of the last file first); jump lengths; Up next (hidden until the last 10 seconds, counting to the credits, cancel stops once); speed per folder; sleep at the end of a chapter; pause while minimized and keep on top; every new setting in Preferences, the confirmation before the Recycle Bin setting, and backup and restore without the password.

All 67 test files pass on Linux with real VLC 3.0, at 100% and 150% display scaling. The jump list and the Windows-only parts are checked on Windows before release.
