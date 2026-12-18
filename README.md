<p align="center">
  <img src="Hyphae/assets/hyphae-logo.png" width="220" alt="Hyphae logo">
</p>

<h1 align="center">Hyphae</h1>
<p align="center">Python apps for <a href="https://www.hyphanet.org/">Hyphanet</a> (formerly Freenet)</p>

---

## Read this first: protect yourself

**Do not open, play or run anything that comes from people you do not trust.**

Hyphae is a set of tools. It is not a shield, and it cannot protect you if you do not protect yourself.

- Hyphanet hides who you are. It does **not** make a file safe. A video, an audio file, a website or a link from a stranger is as dangerous here as anywhere else.
- Hyphae Tube and Hyphae Movie hand videos to your player **without** the filter of the Hyphanet web proxy.
- Your private keys are in `~/.config/hyphae/`. Anybody who can read that folder can publish in your name. Never share it, and keep it out of backups that other people can read.
- Keep your Hyphanet node, `mpv` and your system up to date.
- Links in posts and chats are never opened for you. Copy them yourself, and only when you know where they come from.

---

## Contents

1. [What it is](#1-what-it-is)
2. [Status](#2-status)
3. [Install](#3-install)
4. [Run](#4-run)
5. [The apps](#5-the-apps)
6. [Hyphae Social in detail](#6-hyphae-social-in-detail)
7. [Folders, settings and environment variables](#7-folders-settings-and-environment-variables)
8. [How the project is built](#8-how-the-project-is-built)
9. [Security and privacy in depth](#9-security-and-privacy-in-depth)
10. [Problems](#10-problems)
11. [Coming from FreeSnake](#11-coming-from-freesnake)
12. [Credits and license](#12-credits-and-license)

---

## 1. What it is

Hyphanet is a network where people publish and read data without a server in the middle. Hyphae is a set of small desktop programs (Python and Tkinter) that talk to your own Hyphanet node over **FCP**, the node's control protocol, and make everyday things easy: a radio, a website, a video channel, a movie library, a private chat and a public feed.

Every app runs on its own. The **menu** (`python -m Hyphae`) is only a convenient way to start them and to come back.

| App | What it does |
|---|---|
| **Hyphae Radio** | Publish folders of audio files as a radio, and listen to radios. |
| **Hyphae Site** | Publish a folder as a website (a freesite). |
| **Hyphae Tube** | Publish videos with a title and a description, watch videos, and make a website of your videos. |
| **Hyphae Movie** | Publish movies and series with seasons and episodes, and watch them. |
| **Hyphae Chat** | Private, encrypted chat between two friends. |
| **Hyphae Social** | Public posts, and the feed of the people you follow. |
| **Hyphae Drive** | Keep your files in Hyphanet, share them, and have them repaired when they fade. *(planned)* |
| **Hyphae** (the menu) | Choose an app, open it and come back to the menu. |

Everything is slow compared with the normal internet. That is how Hyphanet works: a message or a post needs seconds to minutes, a video needs a long time to insert.

---

## 2. Status

All testing was done by the project owner, on a real Hyphanet node, on Linux and FreeBSD only. Windows and macOS have not been tested.

| Part | State |
|---|---|
| Radio, Site, Chat | Tested on a real node on Linux and FreeBSD. Stable. |
| Tube, Movie | Tested on a real node on Linux and FreeBSD. Movie occasionally shows an X11 `BadWindow` error. The cause is not yet identified. |
| Tube, Website tab | Tested on a real node on Linux and FreeBSD. It builds a static page of your videos and can publish it to Hyphanet. |
| Social, the menu | Tested on a real node on Linux and FreeBSD. |
| Drive (a file vault with repair) | Planned. Its card in the menu shows "not installed" until the app is released. |

If something fails, the application log contains the details (see [Problems](#10-problems)).

---

## 3. Install

You need Python 3.12 or newer with Tk, and a running Hyphanet node with FCP on `127.0.0.1:9481` (the default). Hyphae is developed on Arch Linux and runs on Linux, FreeBSD, OpenBSD, macOS and Windows.

### What your system needs first

| System | Command | What it installs |
|---|---|---|
| Arch Linux | `sudo pacman -S python tk file mpv` | Python, Tk, libmagic, mpv |
| Debian, Ubuntu | `sudo apt install python3 python3-venv python3-tk libmagic1 libmpv2` | the same |
| Fedora | `sudo dnf install python3 python3-tkinter file-libs mpv-libs` | the same |
| FreeBSD | `sudo pkg install python3 py311-tkinter libmagic mpv gmake` | the same (use the `py3xx-tkinter` of your Python) |
| OpenBSD | `doas pkg_add python3 python-tkinter libmagic mpv` | the same |
| macOS | `brew install python python-tk libmagic mpv` | the same, with [Homebrew](https://brew.sh) |
| Windows | nothing: use the setup program (below) | |

| Package | Needed by |
|---|---|
| `tk` (Tkinter) | every app |
| `cerberus` | every app (it checks the messages to the node) |
| `python-magic` and `file` (libmagic) | Radio, Site, Tube, Movie, Drive |
| `python-mpv` and `mpv` | Radio, Tube, Movie (playing) |
| `cryptography` | Chat, Drive |

The Python packages (the second table) are installed for you by every way below.

### Install on Linux, FreeBSD, OpenBSD or macOS

From the project folder:

```sh
make install
```

This makes a Python environment of its own for Hyphae, installs Hyphae and its packages in it (pip downloads them once), and adds a command and a desktop menu entry with its icon for the menu and for every app. Then start the menu with `hyphae`, or one app with `hyphae-chat`, `hyphae-radio`, ... On FreeBSD and OpenBSD `make` works the same; `gmake` works too.

What is where after the install:

```
~/.local/lib/hyphae/                       the program (its own Python environment)
~/.local/bin/hyphae, hyphae-radio, ...     the commands
~/.local/share/applications/hyphae*.desktop    the entries in the menu of your desktop (not on macOS)
~/.local/share/icons/hicolor/*/apps/hyphae*.png    their icons (not on macOS)
~/.config/hyphae/                          your data, settings and logs (section 7)
```

| Command | What it does |
|---|---|
| `make install` | installs for you, in `~/.local` |
| `sudo make install PREFIX=/usr/local` | installs for everybody on the computer |
| `make status` | shows what is installed |
| `make uninstall` | removes the program, the commands, the entries and the icons. **Your data in `~/.config/hyphae` stays.** |

If the shell says `hyphae: command not found`, `~/.local/bin` is not in your `PATH`. Add the line `export PATH="$HOME/.local/bin:$PATH"` to `~/.profile` and log in again.

### Install on Windows

Run `Hyphae-<version>-windows-setup.exe` (see [Packages for other systems](#packages-for-other-systems)). It needs no administrator rights, and puts Hyphae and every app in the Start menu, each with its own icon. For playing, put `libmpv-2.dll` (from an mpv build for Windows) next to `Hyphae.exe`, or pack it in with `--libmpv` (below). Your data is in `%APPDATA%\Hyphae`; the uninstaller leaves it there.

### Packages for other systems

```sh
make package
```

makes one program with its own Python inside (with [PyInstaller](https://pyinstaller.org)), for the system you run it on. PyInstaller can only pack for the system it runs on, so run it once on every system:

| System | What `make package` makes in `dist/` | How people install it |
|---|---|---|
| Linux, FreeBSD, OpenBSD | `Hyphae-<version>-<system>-<machine>.tar.gz` | unpack it, then `./install.sh` (or `sudo ./install.sh /usr/local`); `./uninstall.sh` removes it |
| macOS | `Hyphae-<version>-macos-<machine>.dmg` and `.zip` | open the dmg and drag Hyphae to Applications |
| Windows | `Hyphae-<version>-windows-setup.exe` (with [Inno Setup 6](https://jrsoftware.org/isinfo.php) installed) and a `.zip` | run the setup |

On Windows there is no `make`: run `py -m venv build\venv`, `build\venv\Scripts\pip install -r requirements.txt pyinstaller`, then `build\venv\Scripts\python tools\package.py`. To put libmpv into the program, add `--libmpv C:\path\to\libmpv-2.dll`.

The packed program still uses mpv (libmpv) and, except on Windows, libmagic from the system: see the first table. On FreeBSD and OpenBSD PyInstaller is built from source the first time; when that is not possible, use `make install`, which needs no PyInstaller.

`make dist` makes a wheel and a source archive, for `pip install hyphae-<version>-py3-none-any.whl`.

### Try it without installing

```sh
make setup        # makes .venv in the project folder with the packages of requirements.txt
make run          # starts the menu from the project folder
make check        # compiles everything and runs the tests
```

The menu has a **Check setup** button that tests which packages are missing.

---

## 4. Run

After `make install`:

```sh
hyphae                           # the menu
hyphae-chat                      # one app directly: hyphae-radio, -site, -tube, -movie, -chat, -social, -drive
```

Or every app from its entry in the menu of your desktop, with its own icon.

Without installing, start everything from the folder that contains the package folders (`Fcp/`, `Hchat/`, `Hyphae/`, ...):

```sh
cd /path/to/Hyphae
. .venv/bin/activate             # made by "make setup"
python -m Hyphae                 # the menu
python -m Hyphae chat            # one app directly: radio, site, tube, movie, chat, social, drive
python -m Hyphae --list
```

The menu shows a card for every app with its icon and an **Open** button, and whether your node answers. Each app is started as a program of its own, so a crash of one never touches the menu or the others. The menu stays open by default; the option "Hide this menu while an app is open" hides it and brings it back when you close the app. If an app stops with an error, the menu shows the end of its log.

Every app can still be started alone:

```sh
python -m Hradio.Gui.RadioGui
python -m Hsite.Gui.SiteGui
python -m Htube.Gui.TubeGui
python -m Hmovie.Gui.MovieGui
python -m Hchat.Gui.ChatGui
python -m Hsocial.Gui.SocialGui
python -m Hdrive.Gui.DriveGui        # planned
```

(The name of the window file of each app is in `Hyphae/Apps.py`. If a card says "not installed", that name does not match your folder.)

---

## 5. The apps

### Hyphae Radio
Choose a folder of audio files, give the radio a name and publish it. Other people open your radio and play it. Playing uses `mpv`.

### Hyphae Site
Publish a folder as a freesite (a website on Hyphanet). The folder needs an index page. The app inserts the files and gives you the address.

### Hyphae Tube
Publish videos with a title and a description, and watch videos with `mpv`. The **Website** tab makes a static page for your channel from the videos you uploaded: pages of 50 items by default, a page for each video, optional playlists, a local preview, and publication with Hyphae Site. The `<video>` tag is off by default, because it is not confirmed that the Hyphanet web proxy lets WebM play in it.

### Hyphae Movie
Publish movies and series with seasons and episodes, and watch them with `mpv`.

### Hyphae Chat
A private chat between two people, Alice and Bob. Each of you gives the other a **card** once, over a channel you trust. The card holds the address and the secret key of what you write. Messages are encrypted (AES-GCM), each one is a small insert, and the app reconnects by itself. You can search a conversation and filter it by date. A message that is being sent stays in the list when you switch to another contact.

**A chat card is secret. Never post it.** (A Hyphae Social profile link is different: it holds no secret.)

### Hyphae Drive (planned)
A personal vault for your files, a little like decentralised cloud storage, but honest about what Hyphanet can and cannot do.

- **Files:** add files, see them in a list with their health, and copy a share link. Inserting the same data normally gives the same link, so a repaired file keeps its link; the app checks this and warns you if a link changes.
- **Repair:** every so often the app tests whether each file can still be fetched. If not, it inserts the file again from your local copy, or from what it can still download.
- **Backup of the list:** your list of files is saved encrypted in the network under one key, so you can restore it on a new computer.
- **What it is not:** Hyphanet has no payment and no network that repairs files for you, and data that nobody requests slowly fades. Hyphae Drive repairs files while you keep your local copies and run the app now and then. It does not promise that a file stays. Never keep the only copy of anything in it.

Planned layout: `Hdrive/Base` holds `Core.py`, `Logger.py`, `DataBase.py`, `Protocol.py`, `Health.py`, `Crypto.py`, `Drive.py` and `Backup.py`; `Hdrive/Gui` holds `Common.py`, `Dialogs.py`, `FilesTab.py`, `HealthTab.py`, `BackupTab.py`, `DriveGui.py` and `XGuard.py`.


---

## 6. Hyphae Social in detail

Hyphae Social is a small social app without a company in the middle. You write **public posts**, and you read the posts of the **people you follow**. You only see people you chose.

### How it works

- **One key pair per person.** Under your key the app inserts numbered posts (`posts-0`, `posts-1`, ...) and revisions of your profile (`profile-0`, ...). Only you can write under your key. Everybody who has the public half can read.
- **A post** is a small JSON document of at most about 1 KB (a few hundred characters; Cyrillic and emoji take more bytes, and the window counts them for you). It may share a title: a link and a name, shown as a card.
- **A profile link** (`fsocial1:...`) holds a name and the public address. It holds **no secret**, so you may publish it. Anybody who follows it can read your posts.
- **A reply** is simply a post of your own. Nobody writes under another person's key.
- **No likes, no search of strangers, no private posts.** Use Hyphae Chat for private messages.

### Using it

1. **Connect**. In the **Me** tab choose **Create my profile** (a name and a few lines about you). **Copy link** gives you your profile link.
2. In **Following** choose **Follow...** and paste somebody's profile link. Get it in a way you trust, for example in a Hyphae Chat message. A name is not proof of who somebody is.
3. In **Feed** write a post and press **Post** (Ctrl+Enter). **Share a title...** attaches a link and a name. You can filter by person, search words, and show only unread posts.
4. A post that could not be sent stays in the list as **NOT SENT**. **Retry** sends it again. A post that did arrive is recognised, so it is never published twice. **Discard** removes it.

### Safety

- Everything from the network is cleaned (control characters and text-direction tricks) and shown as plain text.
- A broken or wrong post is skipped and never blocks the posts after it. A post dated in the future gets the date it arrived.
- A profile link that holds a **private** key is refused.
- Everything under one profile is linked together, and posts show the time you wrote them (UTC). Use another `HYPHAE_SOCIAL_HOME` for another identity.

Without a window:

```python
from Hsocial.Base.Social import Social

alice = Social()
alice.create_profile('Alice', 'I make videos')
link = alice.my_link()
alice.publish_post('Hello!')

bob = Social()
bob.create_profile('Bob')
bob.follow(link)
bob.check()                      # the new posts of everybody you follow
bob.feed(search='hello')
```

---

## 7. Folders, settings and environment variables

Everything of the user is in one folder:

| System | Folder |
|---|---|
| Linux, FreeBSD, OpenBSD | `~/.config/hyphae/` (or `$XDG_CONFIG_HOME/hyphae/`) |
| macOS | `~/Library/Application Support/Hyphae/` |
| Windows | `%APPDATA%\Hyphae\` |

Below it is written `~/.config/hyphae/`:

| App | Folder | Files |
|---|---|---|
| Radio | `~/.config/hyphae/radio/` | `conf`, `radio.db`, `gui.conf` |
| Site | `~/.config/hyphae/site/` | `conf`, `site.db`, `gui.conf` |
| Tube | `~/.config/hyphae/tube/` | `conf`, `tube.db`, `gui.conf` |
| Movie | `~/.config/hyphae/movie/` | `conf`, `movie.db`, `gui.conf` |
| Chat | `~/.config/hyphae/chat/` | `conf`, `chat.db`, `gui.conf` |
| Social | `~/.config/hyphae/social/` | `conf`, `social.db`, `gui.conf` |
| Drive (planned) | `~/.config/hyphae/drive/` | `conf`, `drive.db`, `gui.conf`, `tmp/` |
| Menu | `~/.config/hyphae/menu/` | `gui.conf` |
| Logs of all of them | `~/.config/hyphae/logs/` | see below |

Hyphae Site used the folder `freewebsite/` before. It is renamed to `site/` (and `freewebsite.db` to `site.db`) the first time the new version starts.

### Logs

Every app writes one log file a day, so no file grows without end:

```
~/.config/hyphae/logs/
    chat-2026-12-18.log           what Hyphae Chat and its connection to the node did that day
    chat-2026-12-18.1.log         the same day, after the first file reached 10 MB
    menu-chat-2026-12-18.log      what Hyphae Chat printed when the menu started it (errors, a crash)
    radio-2026-12-18.log  ...
```

Files older than 14 days are deleted by themselves. The logs from before this version (`chat.log` in the folder of each app) are no longer written; delete them when you like.

The databases hold your **private keys**. Treat them like passwords.

To run two users on one computer (a test, or two identities), give each its own folder:

| Variable | App |
|---|---|
| `HYPHAE_RADIO_HOME`, `HYPHAE_SITE_HOME`, `HYPHAE_TUBE_HOME`, `HYPHAE_MOVIE_HOME` | Radio, Site, Tube, Movie |
| `HYPHAE_CHAT_HOME` | Chat |
| `HYPHAE_SOCIAL_HOME` | Social |
| `HYPHAE_DRIVE_HOME` | Drive (planned) |
| `HYPHAE_MENU_HOME` | the menu |
| `HYPHAE_HOME` | everything (instead of `~/.config/hyphae`) |

```sh
HYPHAE_CHAT_HOME=/tmp/alice python -m Hchat.Gui.ChatGui
HYPHAE_CHAT_HOME=/tmp/bob   python -m Hchat.Gui.ChatGui
```

An app with its own folder keeps its logs in that folder too (`/tmp/alice/logs/`), so the logs of Alice and Bob never mix.

The node address (host and port, default `127.0.0.1:9481`) is in each app's **Settings**.

---

## 8. How the project is built

```
Hyphae/                 the menu       Apps.py  Launcher.py  Icon.py  Paths.py  XGuard.py  __main__.py
    assets/             hyphae-logo.png, icons/<app>/<size>.png, icons/<app>.ico (Windows), .icns (macOS)
Fcp/                    the FCP library by James Axl (Node.py, Schema.py), and Logs.py (the dated logs)
Hradio/  Hsite/  Htube/  Hmovie/  Hchat/  Hsocial/  Hchannel/  Hdrive/ (planned)
    Base/               no windows: protocol, database, the logic
    Gui/                Tkinter only: tabs, dialogs, the main window
tests/                  tests without a window or a node (make check)
tools/                  install.py (make install), package.py (make package), make_icons.py (make icons)
packaging/              install.sh and uninstall.sh of the packed program, hyphae.iss (the Windows setup)
pyproject.toml          the package: its Python packages and the commands hyphae, hyphae-chat, ...
Makefile                the targets above (type make)
```

`Hyphae/Paths.py` decides where the files of the user go (section 7), `Fcp/Logs.py` writes the logs by date. The icons are drawn by `tools/make_icons.py` and kept in the repository, so nobody needs Pillow to build or run Hyphae.

The rule: **Base** works without a window and can be used from a script or tested without a screen. **Gui** only draws and calls Base. Base never imports Gui. Every folder, `Base` and `Gui` included, needs an empty `__init__.py`.

Both parts of an app that talk to the node share one connection. Long jobs run on worker threads, and the window only changes from the main thread through a queue.

---

## 9. Security and privacy in depth

- **Hyphanet protects your location, not your files.** Treat everything you receive as untrusted. Do not run programs from it, do not open documents from unknown people, and be careful with links.
- **Players are programs too.** `mpv` and its libraries read data from strangers. Keep them updated.
- **Keys.** Your private keys are in `~/.config/hyphae/`. Anybody who can read them can publish as you. Do not copy them into a cloud backup, and do not put the folder in a repository.
- **Chat cards** hold a secret key. Give them only over a channel you trust. **Social profile links** hold none.
- **Identity.** One profile is one identity, and everything under it is linked. Posts and profiles show UTC dates. Use separate folders for separate identities.
- **Public means public.** Posts, radios, sites and videos can be read by anybody who has the address.
- **Hyphae is slow and best effort.** Hyphanet may drop data that nobody requests. Do not keep the only copy of anything in it.

---

## 10. Problems

| Problem | What to do |
|---|---|
| The menu says "node: not running" | Start Hyphanet. The menu tests the FCP port (9481) and the web proxy (8888). |
| An app opened from the menu closes at once | The menu shows the end of its log. The whole log is behind the **Log** button and in `~/.config/hyphae/logs/menu-<app>-<date>.log`. Most often a package is missing: press **Check setup**. |
| A card says "not installed" | The folder of the app is not next to `Hyphae/`, or the window file has another name than in `Hyphae/Apps.py`. Start the menu from the folder that contains all the packages. |
| `ModuleNotFoundError` for an app | After `make install`, start it with its command (`hyphae-chat`). Without installing, start from the project folder with the virtual environment active (`make run`), and check that every folder has an `__init__.py`. |
| `hyphae: command not found` | `~/.local/bin` is not in your `PATH`: see section 3. |
| No icon in the task bar | Log out and in again after `make install`, so that the desktop reads the new entries. |
| A post, a message or an insert does not arrive | Hyphanet is slow. Wait, press **Check now**, and look at the log of the app. |
| Movie closes with `BadWindow` | An X11 error that appears now and then. The cause is not found; the log has the details. |

Logs are in `~/.config/hyphae/logs/`, one file per app and day (`chat-2026-12-18.log` and so on). When you report a problem, send the last lines of the log, and remove anything private first.

---

## 11. Coming from FreeSnake

The project was called FreeSnake, and its apps FreeRadio, FreeChat and so on, because Hyphanet was still called Freenet. The script `hyphae_rename.py` moves a project and its settings to the new names:

```sh
python hyphae_rename.py            # only looks
python hyphae_rename.py --apply    # does it
```

Close all apps first, and make a copy or a git commit. The script copies `~/.config/freesnake` to `~/.config/hyphae` and renames the folders inside it; the old folder stays as your backup until you delete it. Then it renames the package folders and the text of the code.

---

## 12. Credits and license

- **Hyphae**, formerly FreeSnake, was revived by **[thomas666-beast](https://github.com/thomas666-beast)**.
- Many thanks to **James Axl**, who wrote the original FCP library in Python (2018). It lives on in `Fcp/`.
- Thanks to the people who build and run [Hyphanet](https://www.hyphanet.org/).

Hyphae is an independent project. It is not made by, endorsed by or part of the Hyphanet project.

**License:** not decided yet. Until a license file is added, all rights stay with the authors; ask before you copy or change the code.
