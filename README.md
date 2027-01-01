<p align="center"><img src="pets.gif" width="495" alt="Pippin the red panda, Luma the bunny and Clover the dragon working and celebrating"></p>

<h1 align="center">Carly Pet</h1>

<p align="center">A little desktop companion for Carly in <a href="https://stencil.so/tern">Tern</a>.</p>

<p align="center"><a href="https://github.com/betizzel/carly-pet/releases/latest/download/CarlyPet-macOS.zip"><b>Download for Mac</b></a> · <a href="https://github.com/betizzel/carly-pet/releases/latest/download/CarlyPet-Linux.tar.gz"><b>Download for Linux</b></a> · <a href="https://github.com/betizzel/carly-pet/releases/latest">Checksums</a></p>

Pick a pet, drag it to a favorite corner and click to chat. Ask about a screenshot, start a voice conversation, or let your pet wander while you work. It reacts when Carly replies. Right-click to rename it, change its size or ask it to stay put.

**Bring your own Tern.** The pets work offline. For chat, open a desktop Tern window with Carly configured. Carly Pet uses that conversation, account and model, not a separate AI service. Tested with Tern 1.0.7. Voice and image support depend on your Tern setup. This is an independent project, not an official Stencil app.

While Carly works, a bubble above your pet shows progress, including completed steps when available. Reply bubbles stay up for 15 seconds, even if quick chat automatically hides after a minute without input. Click your pet to resume with your draft and images intact. Expanded chat and active voice sessions stay open.

At rest, your pet faces toward the center of each display: right on the left half, left on the right half. When a sheet loads, the app compares its idle frames with the run-right and run-left rows to estimate which way the artwork faces. If the poses are too similar to tell, it assumes right-facing art. Walking, dragging and directional glances still use their own poses.

**Wander & rest** keeps walks near your chosen side of the screen, leaving the middle third clear unless you drag your pet there. Your pet leaves space around the pointer and pauses if you move into its path. This protects likely typing areas without reading what you type or tracking the text caret. Pointer tracking works on Mac, X11 and Hyprland; other Wayland desktops may only report the pointer over the pet.

**Head pats:** On macOS and Linux, move the pointer back and forth across your pet’s head without clicking. Your pet dips and a little pixel heart floats up. Pats stay on your device and don’t send a message.

## Longer conversations

While your pet is working, type a follow-up and press **Enter**. Tern queues text messages in order without interrupting the current reply. The progress bubble shows how many are waiting. You can prepare an image while you wait, but send it after the last reply.

Click the recent reply or the arrow to expand quick chat into a larger reading window with up to 30 recent exchanges. **Open in Tern** brings up the conversation in a Carly block, reusing one on the current tab when available. The pet and Tern share the conversation, not unsent drafts: text and images you haven’t sent stay with your pet.

## Attach a screenshot

Press **Control + .** (period) on Mac or **Ctrl + .** on X11 with `python-xlib` and `maim` installed. Drag to select a region. Your pet opens chat with the screenshot attached to your draft, ready for a caption. Nothing is sent until you press Enter. Press **Esc** to cancel, or use **Take Screenshot…** in the pet menu if the shortcut is taken. macOS may ask for Screen Recording permission.

On Wayland with `slurp` and `grim`, bind **Ctrl + .** in your desktop settings to:

```sh
python3 ~/.local/share/carly-pet/linux/carly_pet.py --snapshot
```

## Show or hide your pet

Press **Control + Option + P** on Mac or **Ctrl + Alt + P** on Linux/X11, even while another app has focus. This hides the pet, chat and bubbles together. Press again to bring the pet back. The shortcut does not quit Tern or stop an agent. If another app owns the shortcut, use the menu instead.

On X11 the shortcut uses `python-xlib`. On Wayland, bind the same keys in your desktop's keyboard settings to the command below (adjust the path if you use a custom `XDG_DATA_HOME`). This also works without `python-xlib`:

```sh
python3 ~/.local/share/carly-pet/linux/carly_pet.py --toggle
```

## Mac

1. Download and unzip **CarlyPet-macOS.zip**. Move **CarlyPet.app** to Applications. Requires macOS 14 or later, Apple silicon or Intel.
2. Open it and choose a pet. Tern should be in `/Applications` or `~/Applications`.
3. Click your pet to type. Use **+** to select a region or attach images, or paste an image. Expand the chat to see recent messages. The paw in the menu bar brings a hidden pet back.

**Gatekeeper:** This build is ad-hoc signed, not Apple-notarized. macOS may block it. Check the release checksum (`shasum -a 256 CarlyPet-macOS.zip`). If you trust the download, use **System Settings → Privacy & Security → Open Anyway** after the first launch attempt, or build it yourself. Don't disable Gatekeeper.

<details><summary>Homebrew or build from source</summary>

```sh
brew tap betizzel/carly-pet https://github.com/betizzel/carly-pet.git
brew install --cask betizzel/carly-pet/carly-pet
```

For a local build, install Xcode or the macOS command line tools, then run `sh build.sh` from this repository. It creates a universal app and ZIP in `dist/`. Pass a new output folder for another build. No developer account is needed.
</details>

## Linux

Use X11 or XWayland. Native Wayland placement is experimental and needs a compositor with layer-shell support and `gtk-layer-shell`. Install Python 3.10+, GTK 3, PyGObject, Pycairo and Pillow. Make the `tern` command available on your desktop's PATH for chat and open a Tern window.

```sh
# Debian / Ubuntu
sudo apt install python3-gi python3-gi-cairo python3-cairo python3-pil gir1.2-gtk-3.0 python3-xlib
# Or Arch Linux
sudo pacman -S gtk3 python-gobject python-cairo python-pillow python-xlib
```

Extract **CarlyPet-Linux.tar.gz**. From the extracted `CarlyPet` folder, run `sh linux/install.sh`, then open **Carly Pet** from your applications menu. The installer is per-user; don't use sudo. To try it without installing, run `python3 linux/carly_pet.py`. To remove the installed app, use `sh linux/install.sh --uninstall` from the extracted folder.

Linux starts with Pippin. Right-click to choose a different pet. Launching the app again brings it back. `python3 linux/carly_pet.py --show-chat` opens chat directly. If your compositor won't position the pet, try `python3 linux/carly_pet.py --x11` with XWayland enabled.

Click the pet for quick chat. Click the recent message or the arrow to expand the conversation, then the top-left arrow to go back. Your draft and images stay with you. Press **Esc** to close or **Ctrl+O** to open the conversation in Tern. On Wayland, you can enable compositor blur for the `carly-pet-chat` layer only.

## Carly block in Tern (optional)

With Tern 1.0.8, run `tern plugin install ./tern-block` from this repository, then choose **New Carly block** in Tern. The header and empty message field use Pippin by default. To customize them before installing, replace `portrait.png` with a square PNG and change `--pet-name: "Pippin"` in `block.css` to your pet’s name. The block’s portrait and name are independent of the desktop pet.

- Copy a screenshot or image file, click the message field and press **⌘V** on Mac or **Ctrl+Shift+V** on Linux. You can also choose **Paste image into Carly** in the command palette. Tern’s normal paste rules apply, including for text. Review the attachment, add a caption if you like, then press Enter.
- With an empty draft, click the green phone to call and the red phone to hang up. Voice requires a local desktop Carly with microphone access. Hold Space for Tern’s normal dictation.
- **Right-click a reply** in the focused Carly block to toggle its heart. Double-click still selects text. Links, buttons and code blocks keep their normal actions. This uses Swift (Xcode or Command Line Tools) on Mac or `python-xlib` on X11. While the block has focus, a local helper listens for mouse button presses and sends only right-click coordinates inside its Tern window to the plugin. It doesn't intercept clicks or monitor keys.
- On native Wayland, use the picker below or bind a compositor shortcut to `TERN_PANE_SOCKET="$XDG_RUNTIME_DIR/tern/daemon.sock" tern ctl plugins run plugin.carly-block.heart_hovered` to toggle the reply under your pointer in the default Tern window.
- Press **Control+Option+H** on Mac or **Ctrl+Alt+H** on Linux, or choose **Heart a reply** in the command palette. Pick a reply from the last 50 turns to add a heart. Pick it again to remove it. This doesn't send a message or change your draft.
- Your assistant can also choose to heart a message during a turn, for example when you share good news. Hearts are local to the open Carly blocks in that window. They aren't saved to the transcript or restored after a plugin reload.

Run `tern plugin remove carly-block` to restore the stock block. This plugin is separate from agent alerts.

## Agent alerts (optional)

Normal chat doesn't need a plugin. To get a message when a delegated agent finishes, right-click the Mac pet and choose **Install agent alerts**. On either platform you can also run `tern plugin install ./plugin` from this repository or the extracted Linux folder.

**Just want alerts in Tern?** [Download the standalone plugin](https://github.com/betizzel/carly-pet/releases/latest/download/CarlyPet-Plugin.zip), extract it and run `tern plugin install ./carly-pet` from the folder containing the extracted `carly-pet` directory. No desktop pet required.

Ask Carly to delegate a task and watch that agent. **Watching agent #…** means a one-shot watch is registered for that pane. A finished turn isn't proof that the task succeeded. If the pane closes early or no final message is available, the alert says so. Agents started outside the integration aren't watched automatically.

The plugin adds delegation guidance to Carly's context and exposes `plugins["carly-pet"].start(spec)` and `.watch(pane)`. The alert uses Tern's native scheduler, not another model prompt. Use `tern plugin list` to inspect the installation or `tern plugin remove carly-pet` to remove it. Check scheduled tasks in Tern separately for outstanding watches.

## Make it yours

On Mac, **Pet → Open Pets Folder** opens `~/Library/Application Support/CarlyPet/Pets`. The Mac app also looks in `~/.codex/pets`. On Linux, use `~/.local/share/carly-pet/pets` (or `$XDG_DATA_HOME/carly-pet/pets`). Add a PNG or WebP sheet, or a folder with `pet.json` (`displayName`, `spritesheetPath`) and the image.

Open the **Pet** menu to see new artwork without restarting. Adding a pet won’t switch your selection. Replace the selected sheet and the pet and chat portrait refresh automatically within a few seconds. If the sheet is removed or unreadable, the last working artwork stays on screen until you restore it or choose another pet.

Sheets have eight columns of 96 × 104 or 192 × 208 cells. The six built-in rows are idle, run right, run left, celebrate, error and working. In 9-, 11- or 17-row sheets the same poses use rows 1, 2, 3, 5, 6 and 8. See [art.py](art.py) for the original pets; regenerating them requires Pillow. Use artwork you have permission to share.

## Privacy

- No analytics, bundled account, memory profile, API keys or background sync. Names and preferences stay local. A nickname changes the pet's label, not the model's identity.
- The app reads local Tern state, including recent conversation text, to display messages and react to replies. It uses the same chat as Tern. A draft in Tern can block sending from the pet.
- Messages and chosen attachments go to Tern when you send them. Your Tern configuration and provider determine where that data goes, what it costs and what is retained.
- Closing pet chat or quitting asks Tern to stop voice if you started it from the pet. If Tern disconnects, check its microphone indicator and stop voice there. Hiding the pet does not stop a voice session you started in Tern.
- Desktop reply previews start **off**. If enabled, they can show private text on screen. A watched agent's final message can be copied into Carly's conversation. Only delegate work you want there.

[MIT](LICENSE) · Includes the three original pets. Third-party apps and user-added artwork belong to their respective owners.
