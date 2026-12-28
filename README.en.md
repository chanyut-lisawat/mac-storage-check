**[ไทย](README.md) | English**

# Storage Check

Your Mac is full, but you don't know what is safe to delete?

Storage Check finds what takes up space on your Mac, tells you what each thing is, which app it belongs to and what you lose by deleting it, then helps you free the amount of space you need. Everything you delete goes to the Trash and can always be put back.

## Why you can trust it

- **Nothing is deleted for good.** Everything goes to the Trash, every move is recorded, and a Restore button puts items back where they were.
- **It explains before you delete.** Each item has one of five risk labels, the app it belongs to, and what you lose by deleting it.
- **It stays on your Mac.** Nothing to install, it runs on the Python that comes with macOS, and the list of your files never leaves your Mac.

## What it looks like

All screenshots are made from sample data, not anyone's real files.

![The main page after a scan, with cards showing how much space each kind of item can free](docs/images/home-en.png)

## Getting started

You need macOS and Python 3.9 or newer. If your Mac doesn't have them yet, the first time you type `python3` or `git` in Terminal, macOS offers to install the Command Line Tools: accept.

Open the Terminal app and type

```bash
git clone https://github.com/chanyut-lisawat/mac-storage-check.git
cd mac-storage-check
python3 gui.py
```

If you'd rather not use `git`, click **Code → Download ZIP** on GitHub, unzip it, go into that folder and run `python3 gui.py`.

Your browser opens `http://127.0.0.1:8765` on its own. If it doesn't, type that address into your browser. This page runs on your Mac, not on the internet. When you are done, go back to Terminal and press `Ctrl+C` to close it.

The **TH | EN** button in the top right switches the language, and your browser remembers your choice.

## Freeing 20 GB, step by step

This is the path most people take.

1. **Scan.** The first scan checks your whole home folder and may take several minutes. The result is kept, so next time you see it straight away along with when it was made. Click **Scan again** when you want fresh results.
2. **Look at the overview.** The cards on the main page show how much space you can free from caches, large files, duplicate files and duplicate folders.
3. Click **Free up a target**, type `20` and click **Make plan**. The app gathers items from every card into one plan, lowest risk first, and stops once it reaches the target.
4. **Check the plan.** Every item shows where it is, its size, its risk label and what it is. Untick anything you want to keep, or untick a whole step. The totals follow your ticks.
5. Click **Do what is selected** and confirm. The selected items go to the Trash as one batch, and the app shows the free space before and after.
6. **Changed your mind?** Under **More options → Trash history**, click **Recently moved to Trash**, then **Restore** on any item. It goes back where it was.
7. **Empty the Trash** once you are sure. That is when the space is actually freed. The "Reclaimed" line under the page title shows the total this app has moved to the Trash.

![A reclaim plan, each item with a checkbox, a risk label and an explanation](docs/images/plan-en.png)

![The Trash history, with each item's status and a Restore button](docs/images/history-en.png)

The plan never picks your personal data (🔴) for you. If you want to delete it, choose it yourself from a card, which asks for one more confirmation. Developer-tool cache commands sit at the end of the plan in their own section. They are not ticked for you and need a separate confirmation, because those commands delete right away instead of going through the Trash.

## Reading the risk labels

| Label | Meaning |
|---|---|
| 🟢 Regenerates | Apps recreate it on their own, such as the pip or npm cache. At worst things are slower the first time. |
| 🔵 Rebuildable | It can come back, but has to be downloaded or built again, such as downloaded AI models. |
| 🟡 Your call | The app can't tell whether you still use it, such as files in Downloads. Open it and look first. |
| 🔴 Your data | Things that can't be recreated, such as Messages attachments or iPhone backups. Without a backup, they are gone for good once you empty the Trash. |
| ⛔ Never delete | Deleting it can break macOS or an app, such as iCloud Drive, Photos or Keychains. It can't be selected at all. |

What each folder is comes from the explanation book in `static/explain.json`. Folders the book doesn't know yet get 🟡 to be safe, except ordinary cache folders, which get 🟢. If a folder belongs to an app that is no longer on your Mac, it gets an **App not found** badge: it may be left over from an uninstall, or the app may live elsewhere, such as an external drive.

## What else it does

| Part | What it does |
|---|---|
| **App caches** | Temporary files apps create. Choose some and move them to the Trash. |
| **Large files** | Files of 100 MB or more. Filter by type, by risk label, or to files you haven't opened in a long time. |
| **Duplicate files** | Files with byte-for-byte identical content. The most recently modified copy is always kept. |
| **Duplicate folders** | Folders whose contents are all identical. The most recently modified folder is always kept. |
| **Developer tools** | Clears the caches of Docker, Homebrew, conda, pnpm, npm and pip, always showing the commands first, and upgrades outdated Homebrew packages. |
| **Check Mac health** | Free space, time since restart, FileVault, Firewall, battery, Login Items and the programs using the most CPU. It only looks and never changes anything. |
| **Whole-disk overview** | Shows where all used space is, including outside your home folder, compares free space now with what macOS reports, and shows what can't be seen. It only looks and never changes anything. |
| **Folders using the most space** | Click through folder by folder, and click **Exclude** to stop scanning a folder. |
| **Save and compare** | Save results now and later see which folders grew and which large files are new. **Weekly summary** compares with results saved at least 7 days ago. |
| **Settings** | The large-file size, the duplicate-file size, how many months counts as not opened for a long time, and excluded folders. |

Every row has a **Show in Finder** button so you can look at the real thing before deciding, and the list in each window can be exported as CSV.

## Safety

- **Only to the Trash.** It uses the same mechanism as Finder, so Finder's Put Back works too.
- **Never delete means never.** ⛔ items and anything outside your home folder are refused at the step that moves files, whether the request comes from the web page or from Terminal, including shortcuts that point outside your home folder.
- **Personal data needs one more confirmation**, and the reclaim plan never picks it.
- **Duplicates never lose every copy.** Each group keeps at least one, and the plan checks again before moving that the kept copy is still there.
- **Counts real space.** Files copied in Finder on APFS can be clones that share disk space, so deleting one frees almost nothing. Such items get a **Shares space with other files** badge, and totals and the plan count only what really comes back (an estimate).
- **Restore never overwrites.** If something else already sits in the original place, that item is skipped.
- **Commands that can't be undone need their own confirmation**, and Docker volumes are never touched.
- **Other websites can't control it.** The server only answers requests from this Mac and from its own page.

## Using it from Terminal

Everything on the web page can also be done from Terminal. Commands that delete only show what they would do until you add `--yes`.

```bash
python3 scan.py <mode> [--yes] [--lang th|en]
```

| Mode | What it does | Deletes? |
|---|---|---|
| `scan` | The largest files and folders, with risk labels | No |
| `report` | Saves `reports/report_*.md` and `.csv` plus a comparison point | No |
| `diff` | Compares with the latest comparison point: what grew and which files are new | No |
| `plan <size>` | A plan to free a target amount, such as `plan 20GB` or `plan 500MB`, from the web page's latest scan | Moves to the Trash only with `--yes` |
| `trash-log` | The Trash history, with each item's status and id | No |
| `restore <id>…` | Puts items from `trash-log` back where they were. Give the id of a whole batch or of one item | Puts back only with `--yes` |
| `clean-cache` | Moves caches in `~/Library/Caches` and `~/.cache` above the size threshold to the Trash | With `--yes` |
| `duplicates` | Duplicate files, keeping the most recently modified copy | With `--yes` |
| `folder-duplicates` | Duplicate folders (slower than `duplicates`), keeping the most recently modified folder | With `--yes` |
| `interactive` | Pick large files by number, then confirm before moving | Always asks first |
| `tools` | Clears the caches of Docker, Homebrew, conda, pnpm, npm and pip | With `--yes`, deleted for good, not through the Trash |
| `brew-upgrade` | Upgrades outdated Homebrew packages | With `--yes` |
| `health` | Mac health check. Add `--updates` to also check for system updates (uses the internet) | No |

Examples

```bash
python3 scan.py plan 20GB           # see a plan to free 20 GB
python3 scan.py plan 20GB --yes     # move the plan's items to the Trash
python3 scan.py trash-log           # see the history and ids
python3 scan.py restore <id>        # see what would go back, and where
python3 scan.py restore <id> --yes  # put it back for real
python3 scan.py report              # save a comparison point
python3 scan.py diff                # what grew since last time
```

`plan --yes` refuses to run when the scan is more than 7 days old. Open `python3 gui.py` and click **Scan again** first.

Both the web page and Terminal use 1 GB = 1024³ bytes. macOS's Storage page in System Settings uses 1 GB = 1000³ bytes, so sizes here look about 7% smaller than macOS shows.

Choose the language of messages with `--lang th|en` or the `STORAGECHECK_LANG` variable. Output from outside commands such as `brew` and `docker` stays in that command's language.

## Common problems

- **Some folders don't show up, or `~/Library` can't be read.** Give the Terminal app **Full Disk Access** in System Settings → Privacy & Security → Full Disk Access, then reopen Terminal.
- **`Address already in use`.** The app is already open in another window. Press `Ctrl+C` in that window, or start it on another port with `STORAGECHECK_PORT=8766 python3 gui.py`.
- **Deleted things but got no space back.** They are still in the Trash. The space is freed when you empty the Trash.
- **Cards show errors after a Homebrew update.** If Homebrew upgraded the Python that is running this app, press `Ctrl+C` and run `python3 gui.py` again. If you upgrade through this app's button, it warns you about this.
- **The page says it got a response that isn't JSON.** Open it only through `python3 gui.py`. Don't double-click `static/index.html` or open it with Live Server.
- **"Not opened in a long time" looks wrong after a duplicate search.** Finding duplicates reads file contents, so macOS records those files as just opened. This value is an estimate anyway.

## Your data

The app writes files only inside its own folder, and every file below is listed in `.gitignore`, so none of it goes into git.

| File | What it holds |
|---|---|
| `cache/last_scan.json` | The latest scan, loaded when the page opens |
| `cache/hash_cache.json` | File fingerprints already computed, so the next duplicate search is faster |
| `cache/trash_log.json` | The Trash history, used by the Restore button |
| `cache/overview.json`, `overview_sizes.json` | The latest whole-disk overview and top-level folder sizes |
| `snapshots/` | Comparison points for `diff` and the weekly summary |
| `reports/` | `.md` and `.csv` reports |
| `settings.json` | Settings and excluded folders |

These files contain your file names. Don't share them or send them to anyone. Deleting the app's folder removes all of it.

## For developers

The code uses only the Python standard library and must run on the Python 3.9 that ships with macOS.

```
scan.py                 CLI entry point
gui.py                  Web server and API (checks Host, Origin and Content-Type on every POST)
storagecheck/
  config.py             Paths, constants and settings.json
  i18n.py               Two-language messages, read from static/locales
  platforms/macos.py    Trash through NSFileManager, restore, APFS clone info, Finder, the never-delete list and installed apps
  safety.py             Risk labels, the explanation book, moving to the Trash and restoring
  ledger.py             The Trash history and the reclaimed total
  plan.py               Building the reclaim plan and vetting items before moving them
  plan_cli.py           The CLI plan command
  walk.py               Walking the home folder and finding large files
  clones.py             Space really freed when files are APFS clones
  hashing.py            File hashes, with a cache and parallel hashing
  duplicates.py         Duplicate files and folders
  history.py            Latest scan, snapshots, reports and comparisons
  tools.py              Developer-tool commands
  cleanup.py            Cache cleanup and the interactive mode
  health.py             Mac health check
  overview.py           Whole-disk overview
  util.py               Shared helpers
  cli.py                Dispatches commands to modes
static/
  index.html, css/, js/ The web page (ES modules, no build step)
  locales/th.json, en.json  Every message, shared by the web page and Python
  explain.json          The explanation book
tests/                  Test suite
```

Run the tests on your current Python and on the Python 3.9 that ships with macOS

```bash
python3 -m unittest discover tests
/usr/bin/python3 -m unittest discover tests
```

**Changing messages:** edit both `th.json` and `en.json`. The tests check that the keys match and that no Thai text is left in the code.

**Adding to the explanation book** is the easiest way to help the project. Each entry in `static/explain.json` has

- `id`, a unique name such as `pip.cache`
- `match`, paths from home such as `Library/Caches/pip`. `*` works inside a folder name, and when several entries match, the longer path wins
- `app`, the app that owns it
- `risk`, one of the five levels: `regenerates`, `rebuildable`, `review`, `personal`, `never`
- `source`, a link to documentation showing it is safe to delete, required for `regenerates` and `rebuildable`
- `text.th` and `text.en`, each with `what` (what it is) and `loss` (what you lose by deleting it)
- Optional: `bundle_id` (a list of the app's bundle ids, used for the "App not found" badge) and `manage_in` (the app to manage this data in instead of deleting it yourself)

The book only changes labels and explanations. It never lets anything on the never-delete list be deleted.
