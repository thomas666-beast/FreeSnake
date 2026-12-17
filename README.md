<p align="center">
  <img src="Hyphae/assets/hyphae-logo.png" width="220" alt="Hyphae logo">
</p>

<h1 align="center">Hyphae</h1>
<p align="center">Python apps for Hyphanet (formerly Freenet)</p>


Hyphae is a set of Python programs for [Hyphanet](https://www.hyphanet.org/) (formerly Freenet): a Python library that speaks to your node (**Fcp**), and desktop applications built on it for publishing and using websites, radio, videos, private chat, and movies and series.

| Program | What it is |
|---|---|
| **Fcp** | The library: talks FCP (the Freenet Client Protocol) to your node. Everything else is built on it. |
| **Hyphae** | The menu: choose an app, open it, and come back to the menu. Every app still runs on its own. |
| **Hsite** (Hyphae Site) | Publish a folder as a freesite (website). |
| **Hradio** (Hyphae Radio) | Publish folders of audio files as a radio, and play radios. |
| **Htube** (Hyphae Tube) | Publish single videos with a title and description, and watch videos of other people. |
| **Hchat** (Hyphae Chat) | Private, encrypted, one-to-one chat between friends. |
| **Hmovie** (Hyphae Movie) | Publish movies (one video) and series (seasons of episodes), and watch them. |
| **Hsocial** (Hyphae Social) | Public posts, and a feed of the people you follow. You follow people by a profile link; there is no search and no spam. |
| **Hchannel** | Make a freesite (website) with a list of your Hyphae Tube videos, and publish it. Used from the **Website** tab of Htube. |

Every application has a **Base** part (a Python package that you can use from your own scripts, no window needed) and a **Gui** part (Tkinter windows).

---

## Read this first: security

> **Do not play, open, or run anything that comes from people you do not trust.**
> Hyphae is a tool, not a shield. It cannot protect you if you do not protect yourself.

Hyphanet protects who you are while you move data around. It does **not** make a file safe. A video, an audio file, a website, a document or a program that was published by a stranger is exactly as dangerous as the same file downloaded from any other place, and sometimes more, because on Hyphanet you often cannot tell who made it.

What this means in practice:

- **Only watch and listen to what comes from people you know and trust.** A link (`SSK@...`, `CHK@...`) from a stranger is an invitation to download something that you have not seen. Media players and the libraries behind them (mpv, ffmpeg and others) are large programs that parse complicated formats. A crafted file can try to exploit them, or can try to make the player contact the normal internet, which would reveal your real address.
- **Hyphae deliberately switches off a Hyphanet protection when it plays media.** Hyphanet's web proxy (fproxy) normally filters content and shows a "Potentially dangerous content" warning page for files it does not trust. To hand a video straight to mpv, Htube and Hmovie ask fproxy for the file with the `force=` token, which skips that warning (the token comes from fproxy's warning page). **The Hyphanet content filter does not protect you while you play a video or a radio track with Hyphae.** Never paste such a URL into a web browser.
- **Do not open files that you saved from the network** in other programs, and never run programs or scripts that came from the network.
- **Keep everything up to date:** your Hyphanet node, mpv, ffmpeg, your browser, your kernel. Hyphanet itself has had security fixes for problems that could be triggered just by getting someone to open a file (see the release notes of the node).
- **Use a sandbox when you are unsure:** a separate Unix user, a container, a virtual machine, or a tool like firejail or bubblewrap. A throw-away virtual machine is the safest place to look at something you do not trust.
- **Your private keys are on your disk.** Anyone who can read `~/.config/hyphae/` can publish in your name and, for chat, read your conversations. Protect the folder (disk encryption, `chmod -R go-rwx ~/.config/hyphae`), and back it up safely.
- **Anonymity is not automatic.** Publishing files with metadata (camera data, GPS, author names, subtitles, file names) publishes that metadata. Using the same link or the same key for everything lets people connect your works. In opennet mode your node talks to strangers; in darknet mode (only friends) it does not.

There is a longer explanation in [Security and privacy in depth](#13-security-and-privacy-in-depth). The software is provided as it is, without any warranty; it has not been audited by a security professional.

---

## Table of contents

1. [What Hyphae is, and how mature it is](#1-what-freesnake-is-and-how-mature-it-is)
2. [Hyphanet in ten minutes](#2-hyphanet-in-ten-minutes)
3. [Requirements and installation](#3-requirements-and-installation)
4. [Repository layout](#4-repository-layout)
5. [Where files and settings live](#5-where-files-and-settings-live)
6. [Fcp: the library](#6-fcp-the-library)
7. [Hradio: radio](#7-fradio-radio)
8. [Hsite: websites](#8-fsite-websites)
9. [Htube: videos](#9-ftube-videos) (with 9.1, the Website tab: Hchannel)
10. [Hchat: private chat](#10-fchat-private-chat)
11. [Hmovie: movies and series](#11-fmovie-movies-and-series) (and 11b, [Hsocial](#11b-fsocial-public-posts-and-following))
12. [Playing audio and video: fproxy, force, mpv](#12-playing-audio-and-video-fproxy-force-mpv)
13. [Security and privacy in depth](#13-security-and-privacy-in-depth)
14. [Troubleshooting](#14-troubleshooting)
15. [Limits and things that do not exist yet](#15-limits-and-things-that-do-not-exist-yet)
16. [For developers](#16-for-developers)
17. [Credits and license](#17-credits-and-license)

---

## 1. What Hyphae is, and how mature it is

Hyphae started as a small FCP library (Fcp, by James Axl, 2018) and grew into applications. The code was cleaned up in several rounds: one reader thread per connection, jobs that you wait for with `job.wait()`, Base and Gui separated, one worker thread for the Gui.

Be honest with yourself about the state of each part:

| Part | State |
|---|---|
| Fcp | Rewritten. Tested against a fake FCP server (framing, loss of connection, reconnect) and used by the applications on a real node. |
| Hradio, Hsite | Reported working by the author on a real node. |
| Hchat | Used by the author on a real node (sending, receiving, big messages, reconnect). Still new: expect rough edges. |
| Hsocial | New. The posts, following, collisions, broken data and the window logic were tested with a fake node and a fake window; nothing was tried yet on a real node or in a real Tk window. |
| Hchannel (Website tab) | New. The pages, the options and the tab were tested with fake data and a fake window; publishing through Hsite and the look of the pages in fproxy are not yet field-tested. |
| Htube, Hmovie | Newer. Publishing and the lists work in tests with a fake node; playback depends on your mpv, fproxy and graphics setup (see [section 12](#12-playing-audio-and-video-fproxy-force-mpv)). Less field-tested than the others. |

Nothing here has a full automatic test suite in the repository; the tests that were done used fake nodes and fake windows, then manual use. Treat the programs as experimental.

---

## 2. Hyphanet in ten minutes

You need to know a few things to use Hyphae without surprises.

**The node.** Hyphanet is a program (the *node*, written in Java) that runs on your computer. It stores encrypted pieces of data, talks to other nodes, and offers two doors to you:

| Door | Default address | For what |
|---|---|---|
| **fproxy** | `http://127.0.0.1:8888/` | The web interface and the *web proxy*: your browser and your media player download data from here. |
| **FCP** | `127.0.0.1:9481` | The programming interface. Hyphae (Fcp) uses it to insert and fetch data. |

**Keys.** Data is addressed by keys:

| Key | Meaning |
|---|---|
| **CHK** `CHK@...` | The key *is* a hash of the content. A file has one CHK; it cannot be changed. Used for videos, audio files, big text. |
| **SSK** `SSK@.../name-3` | A key pair. Only the owner of the *insert* (private) key can write under it; everybody with the *request* (public) key can read. A name and a number (the *revision*) are added: `name-0`, `name-1`, and so on. Used for small things: indexes, messages, websites. An SSK holds only a small amount of data (roughly 1 KiB directly; the node can store a bigger insert behind it). |
| **USK** `USK@.../name/7` | A key that points to the newest revision of an SSK series. Hyphae does not use USK keys. It follows revisions itself. |

An insert key is also called a *private* key (`prv`), a request key a *public* key (`pub`). **Never share the private key.** Hyphae keeps both in its database and only ever shows you links built from the public key.

**Insert, fetch, persistence.** *Inserting* uploads encrypted blocks to the network. *Fetching* downloads them. Data nobody requests slowly disappears from the network; very popular data stays. Big files take a long time, and the first fetch of something new can take minutes. Everything in Hyphanet is slow compared with the normal internet. The programs show progress and are written to survive that (long timeouts, resumable uploads).

**Opennet and darknet.** In *opennet* your node connects to strangers. In *darknet* mode your node connects only to friends whose nodes you added by hand, which makes it much harder to find out that you use Hyphanet at all. Htube, Hchat and Hmovie make the most sense between friends in darknet mode, but they work in both.

**The global queue.** Hyphae gives its requests to the node's *global queue* (persistent requests). The node continues them in the background; Hyphae removes finished requests from the queue. You can see them in the download and upload pages of the web interface.

**DDA.** To insert a file *from disk* (not from memory), the node must be sure that your program may read that file. The library does this automatically (a "TestDDA" handshake), once per directory and connection.

---

## 3. Requirements and installation

### What you need

| Needed for | Software |
|---|---|
| Everything | A running **Hyphanet node** with FCP on (default `127.0.0.1:9481`), **Python 3** (developed with 3.14 on Arch Linux), the **libmagic** library and the Python package `python-magic` (finds the type of files). |
| Windows with buttons | **Tk** (Python's Tkinter). On Arch Linux it is a separate package: `tk`. |
| Playing audio and video | **mpv** (with libmpv) and the Python package `python-mpv`. |
| Hchat | The Python package `cryptography`. |
| Nicer file choosers (Hmovie) | `zenity` or `kdialog` (optional). |

### Arch Linux

```sh
sudo pacman -S python tk mpv file zenity python-cryptography
python -m venv ~/venv/freesnake
. ~/venv/freesnake/bin/activate
pip install python-magic python-mpv cryptography
```

(`file` provides libmagic. If you use the system Python instead of a virtual environment, install `python-magic` from your distribution or with `pip` as you prefer.)

### Other systems

Install the same things with your package manager. Windows and macOS are not tested. Embedding the video in the window (`wid`) is an X11 feature, so on Windows and macOS set "Video inside the window" to `no`.

### Run

The easiest way is the **menu**, started from the folder that contains the package folders (`Fcp/`, `Hradio/`, ...):

```sh
cd /path/to/Hyphae
. ~/venv/freesnake/bin/activate
python -m Hyphae                 # the menu
python -m Hyphae chat            # one app directly: radio, site, tube, movie, chat, social
python -m Hyphae --list
```

The menu shows a card for every app with an **Open** button, and whether your Hyphanet node answers. Every app is started as a program of its own, so a crash of one never touches the menu or the other apps. The menu stays open by default, so you can always go back to it; the option "Hide this menu while an app is open" makes it hide, and come back when you close the app. If an app stops with an error, the menu shows the end of its log (the logs are in `~/.config/hyphae/menu/logs/`). **Check setup** tests which Python packages are missing, and **Security notes** shows the warning of this README.

Every application can still be started on its own:

```sh
cd /path/to/Hyphae
. ~/venv/freesnake/bin/activate

python -m Hradio.Gui.RadioGui      # radio
python -m Hsite.Gui.SiteGui        # websites
python -m Htube.Gui.TubeGui        # videos
python -m Hchat.Gui.ChatGui        # chat
python -m Hmovie.Gui.MovieGui      # movies and series
```

Start your Hyphanet node first. In every window press **Connect** (the first time it creates its configuration; see [section 5](#5-where-files-and-settings-live)).

---

## 4. Repository layout

```
Hyphae/
├── Fcp/
│   ├── Node.py            the connection: Node, NodeRequest, Reactor, JobTicket, JobStore
│   └── Schema.py          the FCP messages: how to write requests, how to read answers
├── Hradio/
│   ├── Base/  Core.py  Logger.py  DataBase.py
│   │          Radio.py    insert / update / get_radio
│   │          Track.py    uploads the audio files of one radio
│   └── Gui/   Common.py  Player.py  RadioTab.py  PlayerTab.py  RadioGui.py
├── Hsite/
│   ├── Base/  Core.py  Logger.py  DataBase.py
│   │          WebSite.py  insert / update
│   │          Manifest.py  Separate.py  Links.py    how a site is split and linked
│   └── Gui/   Common.py  SiteTab.py  FilesTab.py  AnalyzeTab.py  SiteGui.py
├── Htube/
│   ├── Base/  Core.py  Logger.py  DataBase.py  Index.py  Tube.py
│   └── Gui/   Common.py  Dialogs.py  Fproxy.py  Player.py  XGuard.py
│              VideoTab.py  LibraryTab.py  ChannelTab.py  WatchTab.py  TubeGui.py
├── Hyphae/
│   ├── Apps.py  Launcher.py  __main__.py  XGuard.py
├── Hsocial/
│   ├── Base/  Core.py  Logger.py  DataBase.py  Protocol.py  Social.py
│   └── Gui/   Common.py  FeedTab.py  FollowingTab.py  MeTab.py  XGuard.py  SocialGui.py
├── Hchannel/
│   └── Base/  Pages.py     makes the html pages and the stylesheet (no node needed)
│              Options.py   checks what the user typed (no window needed)
│              Channel.py   reads your Hyphae Tube videos, writes the site, publishes it with Hsite; command line
├── Hchat/
│   ├── Base/  Core.py  Logger.py  DataBase.py  Protocol.py  Crypto.py  Chat.py
│   └── Gui/   Common.py  Dialogs.py  ContactList.py  Conversation.py  ChatGui.py
├── Hmovie/
│   ├── Base/  Core.py  Logger.py  DataBase.py  Index.py  Naming.py  Cinema.py
│   └── Gui/   Common.py  Dialogs.py  Pickers.py  Fproxy.py  Player.py  XGuard.py
│              PublishTab.py  LibraryTab.py  WatchTab.py  MovieGui.py
├── requirements.txt
└── README.md
```

---

## 5. Where files and settings live

Every application keeps its data in its own folder below `~/.config/hyphae/`:

| Application | Folder | Files |
|---|---|---|
| Hradio | `~/.config/hyphae/radio/` | `conf`, `radio.db` |
| Hsite | `~/.config/hyphae/freewebsite/` | `conf`, `freewebsite.db` |
| Htube | `~/.config/hyphae/tube/` | `conf`, `tube.db`, `tube.log`, `gui.conf` |
| Hchat | `~/.config/hyphae/chat/` | `conf`, `chat.db`, `chat.log`, `gui.conf` |
| Hmovie | `~/.config/hyphae/movie/` | `conf`, `movie.db`, `movie.log`, `gui.conf` |
| Hyphae (menu) | `~/.config/hyphae/menu/` | `gui.conf`, `logs/` |
| Hsocial | `~/.config/hyphae/social/` | `conf`, `social.db`, `social.log`, `gui.conf` |

**`conf`** (connection to the node) looks like this and is created on first start:

```ini
[DEFAULT]
host = 127.0.0.1
port = 9481
name_of_connection = freechat_3f9a...
engine_mode = socket
log = file
```

`name_of_connection` is the name this program gives itself at the node. It must be **unique per running program** (two programs with the same name confuse the node), which is why it contains random characters. Do not copy a `conf` file to another running program.

**`*.db`** are SQLite databases. They contain **your private keys** (see [security](#13-security-and-privacy-in-depth)). Back them up; do not share them.

**`gui.conf`** holds window settings. Keys (not every application has every key):

| Key | Default | Meaning |
|---|---|---|
| `fproxy_host`, `fproxy_port` | `127.0.0.1`, `8888` | Where fproxy is, for playing media. |
| `network_timeout` | `300` | Seconds mpv and the fproxy preparation wait for Freenet. |
| `embed_video` | `yes` | Draw the video inside the window (X11 / XWayland). `no` opens mpv's own window. |
| `video_output` | `x11` | mpv `--vo`. `x11` works everywhere; `gpu,x11` uses the graphics card and needs a working OpenGL/DRI3. |
| `hwdec` | `no` | Hardware decoding: `no`, `auto-safe`, `vaapi`, ... |
| `volume` | `80` | Last volume. |
| `autonext` (Hmovie) | `yes` | Start the next episode when one ends. |
| `check_interval` (Hchat) | `30` | Seconds between two checks for new messages (minimum 15). |

The **Website** tab of Htube keeps its settings in the same `gui.conf` (keys `channel_title`, `channel_tagline`, `channel_folder`, `channel_accent`, `channel_per_page`, `channel_playlists`, `channel_video_tag`, `channel_css`, `channel_name`, `channel_uri`). The default folder of the generated site is `~/FreeTubeSite`.

You can change most of these in the **Settings** button of each window. The video settings apply after a restart.

**Environment variables**

| Variable | Application | Effect |
|---|---|---|
| `HYPHAE_CHAT_HOME` | Hchat | Use another folder instead of `~/.config/hyphae/chat`. Lets you run two users (Alice and Bob) on one computer. |
| `HYPHAE_MOVIE_HOME` | Hmovie | Same for Hmovie. |
| `HYPHAE_SOCIAL_HOME` | Hsocial | Same for Hsocial (two users on one computer). |
| `HYPHAE_MENU_HOME` | Hyphae | Another folder for the settings and logs of the menu. |
| `FMOVIE_XSYNC=1` | Hmovie | Make X11 requests synchronous: an X error appears at the call that caused it (for debugging). |
| `FMOVIE_NOIM=1` | Hmovie | Switch off the input method (ibus, fcitx) for Tk (for debugging X errors, see [troubleshooting](#14-troubleshooting)). |

---

## 6. Fcp: the library

### 6.1 The model

- **`Node`** is the connection. `connect_to_node()` opens the socket, says hello (`ClientHello`), and asks the node to tell about persistent requests (`WatchGlobal`).
- **`node.node_request`** (`NodeRequest`) has one method per FCP request. Each request that needs an answer returns a **`JobTicket`**.
- **One reader thread** (`Reactor`) reads every message from the node, with correct framing (a message ends with `EndMessage`; `AllData` is followed by raw bytes whose length is given), and finishes the matching job.
- **`job.wait(timeout)`** blocks until the job is done and returns its response. It raises `TimeoutError` when the time is over. There is no polling and no `sleep`.
- **`job.cancel()`** removes the request from the node's queue.
- **A lost connection is never silent.** When the connection ends, the log says why (`Reactor stopped (the node closed the connection)`, `(connection error: ...)` or `(closed by the program)`), every waiting job finishes at once with the response header `ConnectionLost`, and sending a new request raises `FCPError: not connected to the node`.

### 6.2 A first script

```python
from Fcp.Node import Node

node = Node(peer_addr='127.0.0.1', peer_port=9481, log_mode='stream')
node.name_of_connection = 'my_first_script'       # unique among your programs
node.connect_to_node()                            # raises FCPError if the node does not answer

request = node.node_request

# a key pair: pub is where people read, prv is where you write (keep it secret)
pub, prv = request.generate_keys(name='hello')    # 'SSK@.../hello'

# write revision 0 under the private key
job = request.put_data(uri=prv + '-0', data=b'Hello Hyphanet',
                       metadata_content_type='text/plain', global_queue=True)
result = job.wait(300)                            # a dict: result['header'] == 'PutSuccessful'
print(result['URI'])                              # the public link of what you wrote

# read it back (from anybody's node, with the public key)
job = request.get_data(uri=pub + '-0', max_size=1000, global_queue=True)
answer = job.wait(300)
if isinstance(answer, dict):                      # failed: GetFailed, ProtocolError, ConnectionLost
    print('failed:', answer.get('CodeDescription') or answer['header'])
else:
    data, content_type, length = answer           # (bytearray, 'text/plain', 14)
    print(bytes(data))

node.disconnect_from_node()
```

### 6.3 What `job.wait()` returns

| Request | Success | Failure |
|---|---|---|
| `generate_keys` | `(public, private)` | raises `FCPError` |
| `put_data`, `put_file`, ... | a dict, header `PutSuccessful`, with `URI` | a dict with header `PutFailed` (`Code`, `CodeDescription`, `ExtraDescription`), or `ProtocolError`, or `ConnectionLost` |
| `get_data` | a tuple `(bytearray, content_type, length)` | a dict: `GetFailed`, `ProtocolError`, `ConnectionLost` |
| `get_stream` | `(stream, content_type, length)` (the data was written to your stream) | a dict |
| `get_file` | `(filename, content_type, length)` | a dict |

So the rule: **if the answer is a dict, it is a failure (or `PutSuccessful`); if it is a tuple, it is data.** For puts, always look at `result['header']`.

### 6.4 The requests

| Method | What it does |
|---|---|
| `generate_keys(uri_type='SSK', name=None)` | A key pair. With a name, `/name` is appended to both keys. `'KSK'` is made locally. |
| `put_data(uri=, data=, metadata_content_type=, target_filename=, global_queue=True, callback=, ...)` | Insert bytes. `uri='CHK@'` for a content key, `prv + '-N'` for an SSK revision. |
| `put_file(uri='CHK@', file_path=, global_queue=True, callback=)` | Insert a file from disk (runs the DDA test for its directory). |
| `put_redirect`, `put_complex_directory_files / _redirect / _data`, `put_directory_disk` | Redirects and whole directories (used by Hsite). |
| `get_data(uri=, max_size=, max_retries=, priority_class=, global_queue=)` | Fetch into memory. A redirect is followed automatically. |
| `get_stream(stream=, ...)`, `get_file(filename=, ...)` | Fetch into a stream or a file. |
| `remove_request(identifier)` | Remove a request from the node's queue (`job.cancel()` does it for you). |
| `list_peer(s)`, `add_peer_from_*`, `modify_peer*`, `remove_peer`, `get_node`, `get_config`, `load_plugin` | Node management messages. They send the request; the answers arrive in `node.list_peers`, `node.node_data`, ... |
| `subscribe_usk` and a few others | Not written yet. They raise `NotImplementedError`. |

**callbacks.** Most requests accept `callback=function(header, payload)`. It is called from the reader thread for progress messages (`SimpleProgress`, `Persistent get`, `PutFetchable`, ...). Do not touch a window from a callback (see [for developers](#16-for-developers)).

### 6.5 Connection management

```python
node.connect_to_node()       # raises FCPError('You are connected') if it already is
node.disconnect_from_node()  # sends Disconnect, closes the socket; raises FCPError if not connected
node.reconnect_to_node()     # works also after the connection was lost; a fresh reactor each time
node.connected               # True while the node said hello and the connection lives
```

`Node(peer_addr, peer_port, log_mode='stream'|'file', log_file=...)`. Logging goes to the logger named `Hyphae`; `log_mode` only chooses where it is printed.

### 6.6 The `Core` of every application

Each application has a `Core` class with the same shape: it creates its config folder, writes `conf` on first use, builds a `Node` from it, and offers `connect_to_node()`, `disconnect_from_node()`, `reconnect_to_node()`, `is_connected`, `get_config()`, `set_config(host=..., port=..., ...)`. The backends (`Radio`, `WebSite`, `Tube`, `Chat`, `Cinema`) take a `Core` (or create one) and a database.

---

## 7. Hradio: radio

A **radio** is a folder of audio files published in Hyphanet. Every file is inserted as a CHK; a list of the CHKs (with sizes) is published under the SSK of the radio. Anybody with the public SSK can get the list and play the tracks.

### Backend

```python
from Hradio.Base.Radio import Radio

radio = Radio()
radio.insert('my_radio', '/path/to/audio/files')      # blocks until uploaded
radio.update('my_radio', '/path/to/audio/files')      # a new version (new files are added)
radio.get_radio('PUBLIC_SSK_OF_RADIO', '/path/to/save', 'list.txt')   # get the list of CHKs
```

Uploading goes in two passes (`Track.py`): first the CHK of every file is computed (nothing is sent), then every file is inserted. All methods block until the node is done; in a program with windows run them in a worker thread.

Play from the command line (VLC example):

```sh
cvlc `sed 's,.*,url:port/&,' file_that_you_get_from_freenet`
```

### The window (`python -m Hradio.Gui.RadioGui`)

- **Radios** tab: create, upload and update radios (name, folder of audio files).
- **Player** tab: choose a radio and a track, play with mpv. The URL is
  `http://127.0.0.1:8888/freenet:CHK@.../track.mp3?max-size=SIZE`.

Playing needs only fproxy, not FCP. **Read the [security warning](#read-this-first-security): play radios from people you trust.**

---

## 8. Hsite: websites

A **freesite** is a website inside Hyphanet. Hsite uploads a folder.

### How a site is made

- Small files go **into one manifest**: that is the site itself, under one SSK.
- Bigger files are inserted **on their own as CHKs** (`Separate.py`), and the links to them in your HTML and CSS are **replaced** by the CHK (`Links.py`), so the site stays small and loads fast.
- Updating inserts the next revision of the same site.

### Backend

```python
from Hsite.Base.WebSite import WebSite

site = WebSite()
site.insert('name_of_your_web_site', '/absolute/path/of/your/site', 'index.html')
# later:
site.update('name_of_your_web_site', '/absolute/path/of/your/site', 'index.html')
```

### Two rules of Hsite

- **A site folder is flat.** Hsite uploads every file in the folder and refuses a folder that has sub-folders.
- **The type of a web file comes from its extension.** `.html`, `.htm`, `.css`, `.txt` and `.m3u` are sent as `text/html`, `text/css`, `text/plain` and `audio/x-mpegurl`. libmagic alone often calls a stylesheet `text/plain`, and a browser then ignores it. Every other file gets its type from libmagic.

### The window (`python -m Hsite.Gui.SiteGui`)

- **Site** tab: your sites, upload and update.
- **Files** tab: the files of the selected site and what happened to them.
- **Analyze** tab: look at a folder before you upload (which files fit the manifest, which are inserted on their own).

### Security of freesites

Visiting freesites happens in your **browser**, through fproxy, which filters content (it removes or blocks things that could identify you or attack the browser). Do not weaken those filters. Do not run a freesite's scripts or download its programs. Hsite only **publishes** your own site; it does not display sites of others.

---

## 9. Htube: videos

Htube publishes **single videos** with a title and a description, and plays videos of other people. It is meant to be used in **darknet mode** (between friends).

### What is inserted for one video

1. The video file, as `CHK@.../my_video.mp4`.
2. The description (UTF-8 text), as `CHK@.../description.txt`.
3. The **index**, a small JSON file, as `SSK@.../my_video-<version>`:

```json
{
  "format": "freetube-1",
  "title": "My video",
  "date": "2026-12-15T17:11:00+00:00",
  "video":       {"uri": "CHK@.../my_video.mp4",   "size": 123456789, "type": "video/mp4"},
  "description": {"uri": "CHK@.../description.txt", "size": 456,       "type": "text/plain"}
}
```

The date is made by Python (UTC). The sizes are needed to play the video through fproxy (`max-size`). The link you give to friends is the SSK with the version: `SSK@.../my_video-0`.

### Backend

```python
from Htube.Base.Tube import Tube

tube = Tube()
tube.insert('my_video', '/path/video.mp4', 'Some description', title='My video')
tube.update('my_video', description='A better description')      # a new version
index = tube.fetch_index('SSK@.../my_video', version=0)         # title, date, CHKs
tube.add_to_library('SSK@.../my_video-0')                       # keep it locally
```

A video name may contain letters, digits, `.`, `_` and `-`.

### The window (`python -m Htube.Gui.TubeGui`)

- **My videos**: your videos with their state, a **search box** (title, name, description or date; all words must match; case does not matter, also for Russian and other scripts), paging, upload, update, delete.
- **Library**: the videos of other people that you keep. Paste a link to add one.
- **Watch**: the video (mpv inside the window), a scrollable description, seek bar, volume. Your own videos play from your local file.
- **Website**: make a freesite with a list of your videos and publish it (see [9.1](#91-the-website-tab-fchannel)).

Playing uses the same method as Hmovie ([section 12](#12-playing-audio-and-video-fproxy-force-mpv)). **Only watch videos from people you trust.**

### 9.1 The Website tab (Hchannel)

The **Website** tab makes a freesite with a list of your videos and publishes it in Hyphanet. The pages are made by **Hchannel** (`Hchannel/Base`), the upload is done by Hsite. Only your own uploaded Hyphae Tube videos are on the site.

**Steps**

1. Upload your videos in **My videos** first. A video that is not uploaded yet is left out.
2. Open the **Website** tab and choose the settings (below). Use an **empty folder** for the site: everything in it is uploaded, and the tab refuses a folder with other files.
3. **Generate** writes the site into the folder. **Open locally** opens `index.html` in your browser (the `/freenet:` links only work once it is published).
4. **Publish in Hyphanet** generates again, so the site is up to date, and uploads it with the connection of the Htube window (press Connect first). The first publish creates the freesite; later ones publish the next version at the same address. The address is shown with **Copy** and **Open in browser** (through your fproxy).

| Setting | Meaning |
|---|---|
| Title, Tagline | Shown in the header of every page. |
| Folder | Where the site is made. |
| Main colour | The accent colour. The dark theme gets a lighter version of it. |
| Videos per page | 10 to 500; the default is 50. |
| Playlists | Which videos get a `.m3u` playlist for an external player: Ogg only (default), all, or none. |
| Video player | Which videos get a `<video>` tag: none (default), WebM, or all. See below. |
| Own stylesheet | A CSS file of your own instead of the default look. |
| Name in Hyphanet | The name of the freesite (letters, digits, `.`, `_`, `-`). |

**The site**

```
index.html            the newest videos and the list of archive pages
page-0001.html ...    the archive: fixed groups of 50, filled from the OLDEST video
video-<name>.html     one page per video: title, day, size, description, how to watch
video-<name>.m3u      a playlist for an external player (only for the chosen types)
style.css             the look
```

All files are in one flat folder. The archive is filled from the oldest video, so adding a video changes only the last archive page and `index.html`. Links go front page, archive page, video page, back to the front page; no page links to a neighbour, so there is no circle of links if Hsite has to insert a bigger page as a CHK. A page is never bigger than about 256 KB: a new page is started first.

Titles and descriptions are HTML-escaped, there is no JavaScript, and every page ends with a warning to play only what you trust.

**The look.** fproxy's content filter removes CSS it does not know and every link to the outside (`url()`, `@import`, web fonts, inline images). The default stylesheet therefore uses plain CSS only, no variables, and every fancy rule comes after a plain one. A stylesheet of your own is checked for the things the filter removes, and the tab shows a warning. The real test is the node's "Filter a file" page.

**From a terminal**

```sh
python -m Hchannel.Base.Channel --title "My videos" --tagline "Videos from me" --out ~/mysite
python -m Hchannel.Base.Channel --title "My videos" --out ~/mysite --publish my_channel
```

Options: `--per-page 30`, `--playlists ogg|all|none`, `--video-tag none|webm|all`, `--accent '#c0392b'`, `--accent-dark '#f5a09a'`, `--css my_style.css`, `--fproxy http://127.0.0.1:8888`.

**Video in a web page: not yet.** fproxy's content filter does not accept the usual video types, and browsers removed Ogg Theora, the one video type the filter can stream. A `<video>` tag therefore cannot play your MP4, MKV or WebM videos today, and a `force=` token cannot be put into a static page: it comes from fproxy's own warning page, and using it would switch off the filter for every visitor. So each video page offers an `.m3u` playlist (Ogg only by default), the link of the title to add to Hyphae Tube or Hyphae Movie, and a direct link. The **Video player** setting is **off** by default. When a Hyphanet release adds WebM filtering (VP8, VP9 or AV1), set it to WebM; the page then gets `<video controls preload="none">` with the links kept below it as a fallback. Re-encode a video to WebM only after that release, and keep your originals.

---

## 10. Hchat: private chat

Hchat is **one-to-one, encrypted, slow chat between people who know each other**. It has no servers and no accounts. It is built from SSK inserts, so it is as private as Hyphanet is, but it is not instant: a message needs from some seconds to a few minutes to arrive.

### 10.1 How it works

**One channel per direction.** Alice writes to Bob in a *channel* that she made: an SSK key pair (only Alice has the private key, so only Alice can write) and a secret AES-256 key. Bob has the mirror image for Bob-to-Alice. A **message number n** of a channel is inserted at `<private key>-n` and fetched at `<public key>-n`.

**Cards.** To start, Alice and Bob exchange **cards**, once, through a way they trust (a friend on the darknet, another encrypted chat, face to face). A card is one line of text starting with `freechat1:`. It holds the name of the sender, the public address of the channel, and the secret key.

> **A card is a key.** Whoever has your card for Bob can read everything you write to Bob. Treat it like a password.

**A message** is a small JSON (`seq`, date made by Python in UTC, sender name, text) encrypted with AES-256-GCM. The address of the message (channel and number) is part of the authentication, so a message cannot be moved to another number. Because only the owner of the private key can insert, a message that decrypts is also known to come from the holder of that channel.

**Sizes.**

| Size of your text | How it is sent |
|---|---|
| up to 600 bytes | one small SSK message |
| up to 2400 bytes | a few small messages, cut at spaces or line breaks |
| up to 1 MiB | one encrypted **CHK** insert; a small SSK message points to it |
| over 1 MiB | refused, with a clear message |

A big message takes much longer (minutes) to send and to arrive. The receiver keeps trying at every check and holds back the messages after it; after 5 failed checks it skips that message.

**Checking.** The window checks every 30 seconds (Settings, minimum 15), right after you connect, and when you press **Check now**. A check asks for the next number of every contact and goes on while messages are found. A missing message is normal ("nothing new yet"). Messages are accepted only in order: if message 7 is missing and 8 exists, 8 waits.

**Collisions.** A key cannot be written twice. If an earlier try reached the network although it reported an error, the next insert at the same number is refused ("collided with different, pre-existing data"). Hchat then reads what is at that number: if it is its own earlier message it records it as sent (and does not send the same text twice), and it goes on with the next number.

**Dates.** Every message carries the date of the sender. If it is more than 10 minutes in the future (a wrong clock), the arrival time is used instead, so the conversation keeps its order. The conversation view can be **filtered by date** (Today, Yesterday, Last 7 days, Last 30 days, or a custom range `YYYY-MM-DD`) and by **words**.

**Reconnect.** If the connection to the node is lost, the window reconnects at once, then after 5, 10, 20, 40 and every 60 seconds, until you press Disconnect. A failed check is written to the log; no window gets in your way.

### 10.2 Using it, step by step

1. Start the window, enter **your name** when asked (your contacts see it), press **Connect**.
2. **Add contact**: enter the name you want to see for the other person. You may paste their card now, or later. A dialog shows **your card for them**: it is copied for you. Send it to them over a channel you trust.
3. When you get their card: select the contact, **Import card**, paste it. The status under the list should say `ready`.
4. Type in the box, **Ctrl+Enter** sends. Your message appears as "sending..." until the node confirms the insert. The "sending..." line stays when you switch to another contact and back. If a send fails, the error is shown and your text comes back (also when you were looking at another contact: it is kept as a draft).
5. New messages: the window title shows `(N) Hyphae Chat`, the contact is shown in bold, and the conversation opens at the first unread message. Messages become *read* only when the window really has the focus.

Typing in a box is also kept per contact: switch to another contact and back and your half-written text is still there.

### 10.3 Testing on one computer

Two users on one computer need two folders:

```sh
HYPHAE_CHAT_HOME=/tmp/alice python -m Hchat.Gui.ChatGui
HYPHAE_CHAT_HOME=/tmp/bob   python -m Hchat.Gui.ChatGui
```

Start each, press Connect, add each other as contacts, exchange cards (copy and paste), and send messages. Both talk to your single node, so this tests the programs and the encryption, but not how long messages take between different nodes.

Without windows:

```python
from Hchat.Base.Chat import Chat

alice = Chat(db_filename='/tmp/alice.db')
bob   = Chat(core=alice.core, db_filename='/tmp/bob.db')     # same node connection
alice.set_name('Alice'); bob.set_name('Bob')
bob.import_card('Alice', alice.my_card('Bob'))
alice.import_card('Bob', bob.my_card('Alice'))
alice.send('Bob', 'Hello Bob')
print([m['text'] for m in bob.check()])                      # ['Hello Bob']
print(bob.messages('Alice', since=None, until=None, search='hello'))
```

### 10.4 What Hchat does not do

- **No groups**, no read receipts, no typing indicators, no attachments (a big text is possible, a file is not).
- **No forward secrecy.** The AES key lives as long as the channel. If a card or a database leaks, the conversation in that direction is readable.
- **The database is not encrypted.** It holds the keys of the channels and the messages in clear text.
- **You cannot tell if the other side imported your card.**
- **It shows text only.** It never opens links or files. Do not copy links from strangers into your browser.

---

## 11. Hmovie: movies and series

Hmovie publishes **movies** and **series** and plays them. A movie is one video (a CHK). A series is a list of videos (CHKs) in seasons, inside an SSK. Title, year and description are part of the index, so one link is enough.

### 11.1 What is inserted

| For | What |
|---|---|
| every video | `CHK@.../name.mkv` (one insert per file; it is never uploaded twice) |
| the title | `SSK@.../name-<revision>`: the **index**, JSON, format `freemovie-1` |

The link that you give to friends: `SSK@.../name-3`. Adding an episode or changing the description publishes the next revision (`name-4`) of the same key; videos that are already uploaded are not uploaded again.

A **movie** index:

```json
{
  "format": "freemovie-1",
  "kind": "movie",
  "title": "My movie",
  "year": "1991",
  "description": "About the movie ...",
  "date": "2026-12-16T08:00:00+00:00",
  "video": {"uri": "CHK@.../my_movie.mkv", "size": 1234567890, "type": "video/x-matroska"}
}
```

A **series** index:

```json
{
  "format": "freemovie-1",
  "kind": "series",
  "title": "My series",
  "year": "2019",
  "description": "About the series ...",
  "date": "2026-12-16T08:00:00+00:00",
  "seasons": [
    {"number": 1, "episodes": [
      {"number": 1, "title": "Pilot",  "description": "", "video": {"uri": "CHK@...", "size": 123, "type": "video/mp4"}},
      {"number": 2, "title": "Second", "description": "", "video": {"uri": "CHK@...", "size": 456, "type": "video/mp4"}}
    ]}
  ]
}
```

Rules that are checked when an index is read: a known `format`, a title, a valid date, CHK links with sizes, every `(season, episode)` once, at least one episode, and an index not bigger than 2 MiB. An index that breaks a rule is refused. Season `0` is allowed (specials).

### 11.2 The window (`python -m Hmovie.Gui.MovieGui`)

Three tabs: **Library**, **Watch**, **My titles**.

**My titles: publish**

1. **New movie...**: title, year, description, and the video file (the title is suggested from the file name). **Create**.
2. **New series...**: title, year, description. Then add the episodes:
   - **Add episodes...**: choose many files; it asks for the season that is used for files whose name does not say it.
   - **Add a folder...**: every video of a folder; a folder called `Season 2` sets the season.
3. Season and episode numbers and titles are **guessed from the file names**:

   | File name | Season | Episode | Title |
   |---|---|---|---|
   | `Show.Name.S02E05.The.Wall.720p.mkv` | 2 | 5 | The Wall |
   | `Breaking Bad 1x04 Cancer Man.avi` | 1 | 4 | Cancer Man |
   | `ep07 - Rain.mp4` | (chosen) | 7 | Rain |
   | `03. Pilot.mkv` | (chosen) | 3 | Pilot |
   | `Episode 3.mkv` | (chosen) | 3 | Episode 3 |

   Files are taken in natural order (`ep2` before `ep10`). A number that is taken, or missing, becomes the next free number of the season. Quality tags (`720p`, `x264`, ...) are removed from titles.
4. Select an episode: **Edit...** changes season, number, title and description; **Remove** takes it off the list (your file is not deleted). **Title and description...** edits the whole title. **Change the video...** replaces the file of a movie.
5. **Publish.** It tells you how many videos will be uploaded; then uploads them one by one with a progress bar, then inserts the index. At the end you get the **link**, already copied to your clipboard. After any change, **Publish** again: you get the next revision.

If you quit during an upload, videos that already finished are kept (their CHK is stored); publish again to continue.

Status of a title: *not published*, *changes to publish*, or *published (revision)*.

**Library: collect**

- **Add by link...**: paste a link (`SSK@...`; with or without `-N`). The title is fetched. A link without a revision starts at revision 0; **newer revisions are looked for** and the newest is taken, so an old link still gives you the newest episodes.
- **Check for updates**: looks for newer revisions of everything in the library (one asked revision per title, up to 45 seconds when nothing newer exists). It also runs by itself after you connect, in a separate worker, so it never blocks an upload.
- **Watch**, **Copy link**, **Remove** (it also forgets what you have seen).
- Columns: type, year, content (`2 seasons, 24 episodes`), *Seen* (`5/24`), revision, when it was checked.

**Watch: play**

- Left: title, year, size, a scrollable description, and for a series the seasons and episodes with a mark for *seen*, *playing*, or the position where you stopped.
- Right: the video (mpv inside the window), seek bar, volume, Play/Pause, Stop.
- When you open a title, the next episode that you have not seen starts (a movie starts at once). **Double-click** an episode to play it. **Next episode** goes on.
- **Resume:** the position is saved every 15 seconds and when you stop; a video that you stopped after 20 seconds or more continues there.
- **Seen:** an episode counts as seen from 90 % or when it ends. **Seen / not seen** toggles it by hand.
- **Play the next episode automatically:** when an episode ends, the next one starts after 1.5 seconds, unless you did something else.
- Your own titles play from your local files while they exist; others through fproxy (see [section 12](#12-playing-audio-and-video-fproxy-force-mpv)).

### 11.3 The backend (no window)

```python
from Hmovie.Base.Cinema import Cinema

cinema = Cinema()
name = cinema.create_movie('My movie', '/path/movie.mkv', 'About the movie', year='1991')
link = cinema.publish(name, progress=lambda text, percent: print(text, percent))

name = cinema.create_series('My series', 'About the series', year='2019')
cinema.add_episodes(name, ['/path/S01E01.mkv', '/path/S01E02.mkv'])     # numbers from the names
cinema.add_folder(name, '/path/Season 2')
link = cinema.publish(name)

base, title = cinema.add_to_library(link)         # the title of somebody else
cinema.check_updates()                            # [(base, Title, old revision, new revision)]
cinema.mark_watched(base, 1, 1)                   # season, episode
```

The key names (`name`) are made from the title (`My Show` becomes `my-show`; Russian letters are transliterated); a number is added when the name is taken.

### 11.4 What Hmovie does not do (yet)

- No posters or pictures (Tk shows only PNG and GIF without extra libraries).
- No catalogs (one link for many titles), no search in the library.
- No subtitles as separate files.
- Revisions are followed one by one, not with a USK. A title that was published many revisions ago needs one fetch per revision on first add.

---

## 11b. Hsocial: public posts and following

Hsocial is a small social app without a company in the middle: you write **public posts**, and you read the posts of the **people you follow**. You only see people you chose, so there is nothing to filter and nothing to spam.

### How it works

- **One key pair per person.** Under your key you insert numbered posts (`posts-0`, `posts-1`, ...) and revisions of your profile (`profile-0`, ...). Only you can write under your key; everybody who has the public half can read.
- **A post** is a small JSON document of at most about 1 KB (a few hundred characters; Cyrillic and emoji take more bytes, the window counts them for you). It may share a title: a Hyphae Tube, Hyphae Movie or freesite link with a name, shown as a card.
- **A profile link** (`fsocial1:...`) holds a name and the public address. It holds **no secret**, so you may publish it anywhere. Anybody who follows it can read your posts. A reply is simply a post of your own.
- **No likes, no comments written into other people's keys, no search, no private posts.** Chat (Hchat) is for private messages.
- **Slow, like everything here.** A post needs seconds to minutes to arrive. The window checks every 2 minutes (Settings) and when you follow somebody.

### Using it

```sh
python -m Hsocial.Gui.SocialGui
```

1. **Connect**, then in the **Me** tab **Create my profile** (a name and a few lines about you). **Copy link** gives you your profile link.
2. **Following**, then **Follow...**: paste the profile link of somebody. Get it in a way you trust (for example in a Hchat message): a name is not proof of who somebody is.
3. **Feed**: write in the box and press **Post** (Ctrl+Enter). **Share a title...** attaches a link and a name. The list shows your posts and the posts of the people you follow, newest first, with unread ones in bold. Filter by person, search words, show only unread.
4. A post that could not be sent stays in the list as **NOT SENT**: select it and press **Retry** or **Discard**. A post that did arrive is recognised, so it is never published twice.

Without a window:

```python
from Hsocial.Base.Social import Social

alice = Social()
alice.create_profile('Alice', 'I make videos')
link = alice.my_link()
alice.publish_post('Hello!')
alice.publish_post('New video', 'SSK@.../clip-0', 'My clip')

bob = Social()
bob.create_profile('Bob')
bob.follow(link)
bob.check()                     # new posts of everybody you follow
bob.feed(search='video')
```

### Safety

- Everything from the network is cleaned (control characters and text-direction tricks) and shown as **plain text**. Links are never opened automatically; copy them yourself.
- A broken or wrong post is skipped and never blocks the posts after it. A post dated in the future gets the arrival date.
- A profile link that holds a **private** key is refused, and so is a shared link that looks like one.
- A person's name in your list is the name you saw in the link, not a proof. The name he gives himself in his profile is shown next to it ("Calls itself").
- Everything under one profile is linked together, and posts show the time you wrote them (UTC). Make a second profile (another `HYPHAE_SOCIAL_HOME`) if you want two identities.
- The usual rule applies: do not open or play what you receive from people you do not trust.

---

## 12. Playing audio and video: fproxy, force, mpv

All players (Hradio, Htube, Hmovie) use **mpv** through **python-mpv**, and get the data from **fproxy** with a plain HTTP URL:

```
http://127.0.0.1:8888/freenet:CHK@.../Name%20With%20Spaces.mkv?type=video/x-matroska&max-size=SIZE&force=TOKEN
```

| Part | Meaning |
|---|---|
| `freenet:CHK@...` | The key. The file name at the end only helps the player to guess the format. |
| `type=` | The content type from the index. |
| `max-size=` | The size from the index (fproxy refuses bigger transfers than it was told). |
| `force=` | A token that **fproxy** makes. It is tied to the key and to the time, so a program cannot calculate it. It tells fproxy: "I know this file is not filtered, hand it over as it is". |

**How Hmovie and Htube get the token.** They ask fproxy for the URL without `force`, then wait (up to `network_timeout` seconds) until fproxy answers with its page that contains the link with `force=...`; they read the token from it and give mpv the finished URL. While waiting the status says "waiting for Freenet... N s". If fproxy does not offer the video in time, you get a message.

**Why this is a security issue:** see the [warning at the top](#read-this-first-security). The `force=` token exists so that you can decide to take a file unfiltered. Hyphae decides for you.

### mpv and graphics settings

mpv starts with: no `youtube-dl`, no default key bindings, and (when embedded) no on-screen controller, because the program has its own controls. With `embed_video = yes` the video is drawn inside a Tk frame by window id (`wid`); this works on X11 and XWayland.

If your graphics driver does not work well you may see messages like `MESA: error: vdrm_device_connect failed`, `radv/amdgpu: failed to initialize device` or `Could not get DRI3 device`. They come from mpv trying the GPU. The defaults `video_output = x11` and `hwdec = no` avoid it (the CPU draws the video; fine for normal sizes). If your graphics work, try `gpu,x11`.

On Arch Linux, if the window does not open, install Tk: `sudo pacman -S tk`. If mpv cannot be found: `sudo pacman -S mpv` and `pip install python-mpv`. libmpv is loaded only when the first video plays.

---

## 13. Security and privacy in depth

### 13.1 What Hyphae does for you

- Talks only to **your own node** on `127.0.0.1` (FCP) and your own fproxy.
- Reads indexes as **JSON with checks** (format, sizes, limits) and shows titles and descriptions as **plain text**. It does not interpret HTML or scripts in titles, descriptions or chat messages.
- Hchat encrypts messages with AES-256-GCM (library `cryptography`) and authenticates them with the key of the channel.
- mpv starts with `youtube-dl` support switched off.
- A damaged chat message or index is skipped; it does not stop the program.

### 13.2 What Hyphae cannot do

| Risk | Why it is yours |
|---|---|
| A video, audio file or subtitle that attacks the player | mpv and ffmpeg parse the file. Hyphae cannot make a media file safe. |
| A media file that makes the player reach the normal internet | Some formats can refer to other addresses. Your real IP address would be visible to that server. |
| The content filter of fproxy | It is switched off for media on purpose (`force=`). It has also had bypass bugs over the years; keep the node updated. |
| Files and links that you open outside Hyphae | Browser, file manager, office programs: out of control of Hyphae. |
| Malicious software that you run | Never run programs or scripts from the network. |
| Another program on your computer | Any local program can talk to FCP (port 9481) and to your databases. |
| Your disk | Databases with private keys and clear-text chat history are not encrypted by Hyphae. |
| Metadata in what you publish | Videos, audio and pictures can contain author, GPS, camera and software data. Hyphae uploads the file as it is. |
| Linking your works | One key means one identity: all revisions of a title belong together, and people can see that they come from the same key. |
| What a website shows | The pages of the Website tab show your titles, descriptions, the day and the size of each video, and the index of every title carries the date and time of publication (UTC). Many dates show when you are active. This is a privacy detail, not a danger to your keys; it matters most in opennet. |
| Your network position | In opennet, strangers' nodes connect to yours. Darknet (friends only) is much less visible. |

### 13.3 A checklist

Before you play or open something:

1. **Who gave me this link?** Do I know and trust that person, by a way that is not the network itself?
2. **Is my node, mpv and ffmpeg up to date?**
3. **Am I in a place where a crash or a surprise does little harm?** (A sandbox, a virtual machine, a separate user without access to your documents and keys.)
4. **Does the player have a reason to reach the internet?** If you can, run it where only `127.0.0.1:8888` can be reached.

Before you publish something:

1. Strip metadata (for example with `exiftool -all= file` for pictures, `ffmpeg -map_metadata -1 -c copy in.mkv out.mkv` for videos) and check file names.
2. Think about what the text of your title and description says about you.
3. Keep your keys: lose the database and you can not publish new revisions of what you made.
4. Do not publish under the same key what you do not want to be linked.

For your node and computer:

1. Keep FCP and fproxy bound to `127.0.0.1` (the node's configuration lists "allowed hosts"; do not widen them without a reason).
2. Update Hyphanet when a new build appears.
3. Encrypt your disk. `chmod -R go-rwx ~/.config/hyphae`.
4. Use darknet connections to friends when you can.

### 13.4 Content

Hyphanet stores encrypted blocks of data of other people on your disk, and you can meet material you do not want to see. What you publish and what you watch is your own responsibility under the laws that apply to you. Hyphae is a tool.

---

## 14. Troubleshooting

| Symptom | What to do |
|---|---|
| `ImportError: cannot import name ... from 'Hchat.Base.Protocol'` (or similar) | Some files are old and some are new. Replace the whole group: `Protocol.py`, `Chat.py`, `Core.py` together (they import from each other), then the Gui files. |
| `ModuleNotFoundError: magic module is required` | `pip install python-magic` and install libmagic (`sudo pacman -S file`). |
| `ModuleNotFoundError: cryptography module is required` | `pip install cryptography` (Hchat). |
| `No module named '_tkinter'` / Tk missing | `sudo pacman -S tk`. |
| `Node did not answer ClientHello`, `Connection refused` | The node is not running, or FCP is off or on another port. Check the node (`http://127.0.0.1:8888/config/`) and `conf` or Settings. |
| `Reactor stopped (...)` in the log | The text in brackets says why: the node closed the connection, a connection error, or the program closed it. Hyphae Chat reconnects by itself; the other windows: press Connect again. |
| The node closes the connection with `CloseConnectionDuplicateClientName` | Two running programs use the same `name_of_connection`. Do not copy `conf`; delete `name_of_connection` from one of them (a new one is made) or use `HYPHAE_CHAT_HOME` / `HYPHAE_MOVIE_HOME`. |
| "Insert collided with different, pre-existing data at the same key" (chat) | Handled by Hchat (it reads what is there and uses the next number). Use the current `Chat.py`. |
| A chat message does not arrive | Normal for a while: wait a few minutes. Press **Check now**. Check that both cards are imported (status `ready`) and that both nodes are connected to the network. |
| "Potentially dangerous content" in a browser | That is fproxy's warning page. Do not click "force" on files you do not trust. |
| The video does not start, "waiting for Freenet..." | The data is not found yet. The first fetch can take minutes; the video may not exist in the network any more (data nobody requests disappears). |
| Mesa / radv / DRI3 / VDPAU messages | Harmless noise from the graphics driver. Use `video_output = x11`, `hwdec = no` (the defaults). |
| `X Error of failed request: BadWindow ... X_QueryTree` | An X11 error that Xlib answers by ending the program. Htube and Hmovie install a guard (`XGuard.py`) that ignores exactly this error and prints one line with the window it was (the first time for each window; the message starts with `Hyphae:`). Start with `FMOVIE_NOIM=1` to test if your input method (ibus, fcitx) is the reason, and with `FMOVIE_XSYNC=1` to see where it happens. |
| `No module named 'Hchannel.Base'` | The folder must be `Hchannel/Base/` with `Pages.py`, `Options.py` and `Channel.py` in it (and an `__init__.py` in `Hchannel/` and `Hchannel/Base/`). |
| `cannot import name 'XGuard'` (Htube) | `Htube/Gui/XGuard.py` is missing: copy it. |
| `AttributeError: ... has no attribute ...` right when a window opens | A method of the window has the name of a tkinter method (for example `_options`), and tkinter calls it while it builds the widget. Rename it. |
| "The folder ... contains other files" (Website tab) | Use an empty folder: Hsite uploads everything in it and refuses sub-folders. |
| The menu says "not installed (files not found)" for an app | The folder of the app (for example `Hchat/Gui/ChatGui.py`) is not next to `Hyphae/`. Run `python -m Hyphae` from the folder that contains all of them. |
| An app opened from the menu closes at once | The menu shows the end of its log; the whole log is behind the **Log** button. Most often a package is missing: press **Check setup**. |
| Hsocial: `cannot import name ...` or `No module named 'Hsocial.Base'` | The folders are `Hsocial/Base/` (Core, Logger, DataBase, Protocol, Social) and `Hsocial/Gui/` (Common, FeedTab, FollowingTab, MeTab, XGuard, SocialGui), each with an `__init__.py`. Replace the files of a group together. |
| Website tab: `unexpected keyword argument` | `Pages.py`, `Channel.py`, `Options.py` and `ChannelTab.py` belong together: replace all of them. |
| The Tk file dialog looks odd or crashes | Install `zenity` (or use KDE's `kdialog`); Hmovie then uses it. |
| A window freezes while the node works | Report it with the log: all node work should be in a worker thread. |
| Upload stops half-way | Press **Publish** again: finished videos are kept and only the rest is uploaded. |
| `Reactor is running` / `You are connected` | The call was made twice; ignore, or use `reconnect_to_node()`. |

The log pane of every window shows what the library does. The log files (`*.log`) in the config folders keep it.

---

## 15. Limits and things that do not exist yet

- Everything is **slow** by nature: seconds for a message, minutes for the first fetch of a video, hours for a big upload.
- A single process talks to one node. Several windows at the same time need different `name_of_connection`s (they have them).
- **Hchat:** no groups, no attachments, no forward secrecy (see [10.4](#104-what-fchat-does-not-do)).
- **Hyphae:** the menu starts apps, it does not put them in one window (on purpose: one Tk window per program is the safe way, and a crash stays inside one app). If you pack everything into one executable, the apps are started again with `--run`.
- **Hsocial:** public posts only, one profile per computer folder, text of at most about 1 KB per post, no likes, no search of strangers, no replies attached to a post (a reply is a new post).
- **Hmovie / Htube:** no posters, no subtitles files, no catalogs.
- **Hchannel:** only your own Hyphae Tube videos (not your library, not Hmovie titles), no thumbnails, and no video playback inside the page until fproxy's filter supports WebM.
- **Fcp:** `subscribe_usk`, `modify_config`, plugin messages and a few more are not written (`NotImplementedError`). The WebSocket engine is a placeholder.
- No automatic test suite in the repository. No packaging (`pip install`) yet.

---

## 16. For developers

### 16.1 Architecture of a window

Tkinter is single-threaded. Every window follows the same rules:

1. **Backend calls run in worker threads**, never in the Tk thread. Windows have one worker for what you do (and in Hchat and Hmovie a second one for background checks), each with its own backend object and so its own SQLite connection (the connections are opened with `check_same_thread=False` and each is used by one thread).
2. **Workers, loggers and mpv never touch a widget.** They put tuples on a `queue.Queue`:
   - `('log', text)`: a log line
   - `('call', function, args)`: run this in the Tk thread (progress, mpv events)
   - `('done', callback, result, tracked)` and `('error', callback, exception, tracked)`: the end of a task
3. **The window empties the queue every 100 ms** with `root.after(100, ...)`.
4. **The window reads the database itself** (fast lists) and uses the worker only for what talks to the node.
5. While a task runs the action buttons are disabled; reading lists still works.

### 16.2 Rules the code follows

- A **key** is never overwritten: every state change is a new revision (SSK) or a new CHK.
- An **upload is resumable**: a CHK is stored right after its upload, so a second `publish()` uploads only what is missing.
- A **failed insert does not use up a number** (Hchat): the counter moves only after a success. A taken number is detected and skipped.
- **A broken message or index is skipped**, never allowed to block what follows.
- **Dates** are made by Python in UTC (`datetime.now(timezone.utc)`), shown in local time.
- **Files are written whole**: when you change a module, replace the whole file.
- **Do not give a method of a window the name of a tkinter method.** tkinter calls `_options`, `state`, `destroy`, `select` and many more by itself; a method with the same name replaces it and breaks the widget (the Website tab once did this with `_options`).

### 16.3 Testing without a node

The Base classes only need `core.node.node_request` with `generate_keys`, `put_data`, `put_file`, `get_data` returning jobs with `wait()` and `cancel()`. A fake node with a dictionary as the store is enough to test publishing and reading end to end; the same trick with a fake `mpv` module and fake Tk classes tests the windows' logic. Pure helpers (`Index.py`, `Naming.py`, `Protocol.py`, `Crypto.py`) need nothing at all.

### 16.4 Adding an application

Copy the shape: `Base/` (`Core`, `Logger`, `DataBase`, the work class) and `Gui/` (`Common`, tabs, main window). Give it its own folder name in `Core.py` (`CONFIG_DIR`) and its own `name_of_connection` prefix. Put every node call in a worker.

### 16.5 Reading the code

Every module starts with a docstring that says what it is for and shows the use. Start with `Fcp/Node.py` (connection), `Hchat/Base/Protocol.py` (a wire format), and `Hmovie/Base/Cinema.py` (a whole workflow).

---

## 17. Credits and license

### Credits

- **Hyphae was brought back to life by [thomas666-beast](https://github.com/thomas666-beast).** The applications (Hsite, Hradio, Htube, Hchat, Hmovie) and the cleaned-up and extended library in this repository are his work.
- **Thanks to James Axl for Fcp.** The FCP library in Python was created by **James Axl** in 2018. Everything here started from it.
- The Hyphanet developers, for the node and for the protocol that all of this talks to.
- The mpv developers, for the player that plays everything.

### Links

- FCP documentation: <https://wiki.freenetproject.org/FCPv2>
- Hyphanet: <https://www.hyphanet.org/>
- mpv: <https://mpv.io/>
- The author: <https://github.com/thomas666-beast>

### License

No license is declared in this document. Put the license file you choose in the repository root and name it here.

---

*Remember: the programs can help you publish and watch, but they cannot judge what you open. Trust people, not links.*
