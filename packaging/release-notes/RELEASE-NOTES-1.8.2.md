## Pylon 1.8.2

An automatic crop for black bars that are part of the picture, seek previews that show the moment you point at, a fix for a top bar drawn twice, and a Network buffer that now reaches HLS and DASH streams. Thank you for the reports.

### New
- **Crop > Auto (#100).** Some videos carry their black bars inside the picture, such as a 4:3 show uploaded as 16:9 with black sides. The aspect ratio and crop choices can't take those away exactly. Settings > Video > Crop and zoom > **Auto** looks at a few moments spread over the file, finds the bars at each edge and crops them off. A dark scene can't fool it: an edge is cut only as far as every picture it looked at agrees. It stays on for the next episodes in the same folder, and looks at each file afresh. It works for files on your computer, not online streams. The `C` key steps through the other crops and skips Auto.

### Improved
- **Seek previews show the right moment (#100).** Hovering the seek bar sometimes showed a picture from a while before or after the time shown, and a different one a moment later. Pylon now takes each preview only once VLC has really jumped there, labels it with the time it shows, and shows a preview only when one is close to where you point. Rest the pointer on a spot and Pylon fetches that exact moment. Previews made by earlier versions are made again the first time you play each video.
- **Network buffer for HLS and DASH streams (#99).** Streams such as `.m3u8` and `.mpd` links are read by VLC's adaptive-streaming module, which keeps its own buffer, about 15 seconds behind a live stream and up to 30 seconds ahead, and ignored the Network buffer setting. Choosing 30 or 60 seconds in Preferences > Playback > **Network buffer for streams** now stretches that buffer too. Shorter choices already fit inside it, and the setting's description now says so.

### Fixed
- **Top bar drawn twice (#99).** With **Keep the controls visible** on (Preferences > Interface), opening the Library on Windows drew a second copy of the top bar's library button, folder name and title, one panel-width to the right, over the first copy's title. Pylon now keeps the bars from becoming separate windows of their own, so they are drawn once.

### Docs
- **Web videos from the Open in VLC extension (#91).** The user guide (Troubleshooting) and the README (Good to know) now say what to do when a site's video won't open: send the embedded player's own link instead of the outer page. Thanks to darklight9630-arch for the tip.

### Downloads
| | Download |
|---|---|
| Windows 10/11 (64-bit) | `Pylon-Setup-1.8.2.exe` (installs over earlier versions, settings kept) |
| Linux x86-64 | `Pylon-1.8.2-x86_64.AppImage` |
| macOS 14+ | `Pylon-1.8.2-macOS.zip` |

Install VLC separately. Checksums are in `SHA256SUMS.txt`. Not affiliated with VideoLAN.

### Testing
New automated checks for 1.8.2:
- `tests/check_autocrop_previews.py` (#100, #99): black bars found at each edge (sides, top and bottom, uneven), in source pixels; every picture must agree, dark pictures are left out, thin lines and a bright dot in a bar don't count; the engine's crop for Auto; Auto is in the crop row, says what it found once per pick, ignores an answer for another file and explains why it can't crop a stream; the `C` key skips Auto; previews show only close frames, by the time they show, and a resting pointer asks for its exact frame; the Network buffer's options for HLS and DASH; with real VLC, the bars are found in a real file, and every preview shows the second it is labelled with.
- `tests/check_pinned_bar_once.py` (#99): `main.py` keeps native widgets' neighbours ordinary before the app is made; with the controls pinned and the Library open, only VLC's video is a native window, and the bars sit beside the Library; floating bars are still windows of their own.

All 64 test files pass on Linux with real VLC 3.0, at 100% and 150% display scaling and with the Windows-only engine paths on.

The #99 fix was first reproduced and then tried on a Windows 11 laptop at 150% display scaling: the doubled bar shows in Pylon 1.8.1 and is gone with the change, with the video and the floating bars working as before.
