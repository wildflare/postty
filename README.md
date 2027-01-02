# postty

English | [日本語](README.ja.md)

A **web terminal that works with plain POST requests**, without WebSocket.

It connects xterm.js in the browser to a PTY with only two HTTP endpoints.

```
POST /?cmd=w&sid=X           send keys to the PTY (the body is raw bytes)
POST /?cmd=r&sid=X&since=N   come and fetch the PTY's output
```

There is just one trick for server push: **the reply to `cmd=r` is held back**. The moment output
appears, it is written into that held reply, so it feels as quick as WebSocket: one round trip.
If nothing happens, an empty reply comes back after 45 seconds and the client asks again from the
same position.

![The Mandelbrot set drawn by BASIC, in a browser](docs/mandel.png)

| | |
|---|---|
| **Terminal** | vim, less, curses, Japanese input, copy and paste, search, mouse |
| **Pictures and sound** | Sixel and iTerm2 images, musical notes (DECPS) |
| **Files** | `,files` uploads and downloads, whole folders too |
| **Safety** | It speaks plain HTTP by itself. Use it inside your LAN, or put nginx in front for HTTPS (see "Limits") |

## Why no WebSocket

| | |
|---|---|
| Works through anything | Proxies that drop `Upgrade`, load balancers that cut WebSocket, HTTP/2 and 3: all fine |
| A lost connection is normal | A result always comes back every 45 seconds, so a "silently dead connection" cannot exist |
| Nothing to reattach | No state machine for detached sessions and takeovers. Just read on from the next `since` |
| Few dependencies | The server uses libevent, PAM and zlib. No WebSocket library |

## Running it

It runs on Linux (tested on Raspberry Pi OS). The browser loads xterm.js from a CDN, so it needs
an internet connection.

```sh
sudo apt install build-essential libevent-dev libpam0g-dev zlib1g-dev
make
./postty
```

```
listening on 0.0.0.0:22888
authentication: PAM (the login service)
open: http://192.168.1.50:22888/
      (also written to /home/pi/postty/postty.url)
```

Open the URL in a browser and log in. The URL is also written to `postty.url` (mode 0600) next to
the program. The page is in Japanese when the
browser's language is Japanese, and in English otherwise. Server messages follow `LANG` in the
same way. (Comments and the design documents are in Japanese.)

| Variable | Meaning | Default |
|---|---|---|
| `PT_PORT` | Port to listen on. Use 22889 behind nginx | `22888` |
| `PT_HOST` | Address to listen on. `127.0.0.1` keeps it off the LAN | `0.0.0.0` |
| `PT_WORKERS` | Number of worker processes. Uses ports `PORT` to `PORT+N-1` | `1` |
| `PT_EXPIRE` | Login lifetime in seconds, counted from the last use | `604800` (7 days) |
| `PT_TOKEN` | Shared token for scripts, up to 127 characters | none |
| `PT_FILES` | Command name that opens the file panel, up to 63 characters | `,files` |

**A login expires after 7 days without use.** A visible tab does not expire; tabs left in the
background or closed do. Keys typed after it expired are kept, and sent once you log in again
(if the shell has been replaced meanwhile, they are not sent and the page says so). With
`PT_EXPIRE` under 60 seconds, a tab you are only looking at expires too.

`PT_TOKEN` never expires. With it, a URL with `?t=<token>` skips the login. The page removes the
token from the URL at once, so that it does not stay in proxy logs or `Referer`.

## Running it as a service

Set the paths and `User=` in `postty.service` first.

```sh
sudo cp postty.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now postty
```

| | |
|---|---|
| Status | `systemctl status postty` |
| Log | `journalctl -u postty -f` |
| Restart | `sudo systemctl restart postty` |
| Stop | `sudo systemctl stop postty` |

With `Restart=always` it comes back 3 seconds after a crash. Change the port and other settings
with `Environment=` in the unit, then `daemon-reload` and `restart`.

**`User=` must be the account you log in with.** Without root, PAM checks passwords through
`unix_chkpwd`, which can only check the user the server runs as.

**Restart after rebuilding.** The running process keeps the old program.

## Pictures

Sixel and iTerm2 images (OSC 1337) are shown as they are.

```sh
convert photo.jpg -resize 800x sixel:-          # ImageMagick
curl -sLO https://iterm2.com/utilities/imgcat && bash imgcat photo.png
```

`chafa` and `img2sixel` work too. It shows Sixel, PNG, JPEG and GIF (not animated). Reloading the
page brings back only the last 256KB of output, so large pictures disappear. Inside `tmux` is untested.

## Sound

The bell (`\a`) and DECPS, which plays notes (the same sequence as Windows Terminal), are supported.

```sh
printf '\033[5;8;1;3;5;6;8,~'      # volume 0-7; length in 1/32 s; notes 1-25 (C5 to C7, 0 is a rest)
```

Browsers stay silent until you press a key or click in the page. Ctrl-C stops the sound.

## Files

![The file panel](docs/filer.png)

Type `,files` in the terminal and a panel opens over it.

```sh
,files            # open the current directory
,files /etc       # open a given place
```

It can only **browse, download and upload**. It cannot delete or rename: do that in the terminal,
and the API stays small. (Folders are created only when you upload a folder.)

| | |
|---|---|
| Move | Click a folder, or choose with `↑` `↓` and press `Enter` (`Backspace` goes up) |
| Download | `↓` on the row, or `⇧Enter`. **A folder comes down as a `.zip`** |
| Upload | Drag and drop onto the panel, or `Upload…` |
| Upload a folder | Drop the folder itself, or `Folder…`. **The whole tree is recreated** |
| Close | `×` or `Escape` |

**The comma avoids name clashes.** A shell function is found before any program in PATH, so a
function named `files` would silently hide a command of that name. No standard command starts with
a comma, and `,`+Tab completes it. Change the name with `PT_FILES` (`@` and `!` cannot be used,
because `extglob` reads them as patterns).

The command is a shell function planted by the server. It prints OSC 9993, which the page picks up.
No key of the terminal is taken away, and the shell's current directory is passed along.

### Stopping halfway

| | |
|---|---|
| Upload | `Cancel` stops it. **What was written so far stays** (delete it in the terminal) |
| Download | It belongs to the **browser's download list**, so cancel it there. The server notices and stops |

Closing the page does the same: **uploads stop, downloads finish**.

### Paths are not restricted

**The terminal already gives you a shell with the same rights, so limiting the panel would protect
nothing** (you could just `cat`). The panel adds no new rights.

### Large files

Downloads are read and sent 64KB at a time, folders are zipped while they are being sent, and the
browser uploads 1MB at a time. **Nothing is held in the server's memory as a whole.**

## Copy and paste

The same keys as PowerShell.

| | |
|---|---|
| Copy | Select, right-click, "Copy" (the browser's menu). Or select and press `Ctrl-C` |
| Paste | `Ctrl-V` |
| Open a link | `Ctrl`+click (`Cmd` on a Mac). A plain click or drag selects |
| Search the terminal | `Ctrl+F` (`Ctrl+Shift+F` inside vim or less, where `^F` is kept). Searches the scrollback too, newest first. `Enter` or ↓ goes down, `Shift+Enter` or ↑ goes up, `Esc` closes |

**Without a selection, `Ctrl-C` is `^C` as always** and stops the running command. The selection is
cleared when you copy **or press any key**; otherwise the next `Ctrl-C` would copy again and you
could not stop anything.

In programs that take the mouse, such as `vim -c 'set mouse=a'`, a drag goes to the program.
**Hold `Shift` and drag** to select in the terminal instead. If nothing is selected, a right-click in
such a program goes to the program's own menu.

### When the program does the copying (OSC 52)

Editors and other **TUIs with their own selection** hand text to the clipboard with `OSC 52`.
**xterm.js does not implement it**, so postty does. It does not answer requests to *read* the
clipboard (`OSC 52 ; c ; ?`): any text shown in the terminal could steal its contents.

Over plain HTTP, browsers want a user action for this, so **only an OSC 52 that arrives within
5 seconds of a key press is copied**. An editor's `Ctrl+C` works; a long-running command that copies
at its end does not. With HTTPS the limit goes away.

`^V` (insert the next character literally) can no longer be typed. If you need it, move it with `stty lnext`.

## Running it on Monocs

On [Monocs](https://github.com/wildflare/monocs), a bare-metal OS for the Raspberry Pi Zero 2 W,
**the same folder** runs as a service. You use the Monocs shell from a browser, and the file panel
works too.

The Monocs Release image (0.1.10 or later) already contains it. In the Monocs shell:

```sh
passwd                                   # choose the user name and password
svc start /root/postty                   # start it (-p PORT changes the port)
```

Then open `http://<address of Monocs>:22888/` (`192.168.7.2` over USB). To start it at boot,
remove the `# ` in front of `/root/postty` in `/etc/services.txt` (add the line if it is not there).

If your SD card does not have it, or to replace it with a newer version, send this folder to
`/root/postty` (`tools/uart/nos.py pushdir` in the Monocs repository does it; only `src/`, `web/`,
`tools/` and `Makefile` are needed), then in the Monocs shell:

```sh
cd /root/postty
sh tools/page.sh && make                 # build the page, then compile
cp tools/,files.c /root/apps/            # the command that opens the file panel
```

What differs from Linux:

- **Log in** with the user and password set by Monocs's `passwd` (the same as ssh over Wi-Fi)
- **There is one shell**, showing the same screen as ssh, telnet and USB serial. If it is in use,
  you are asked whether to take it over, just as with ssh. A running program keeps running when
  the screen is taken over or the tab is closed
- No workers and no `PT_*` variables. The log goes to `dmesg`

`python3 tests/monocs.py <address> <Monocs repository>` puts a test copy on the device and checks it.

## Logging in

You log in with **the same system accounts as SSH**, through PAM (the `login` service).

PAM blocks for about 3 seconds after a wrong password. Called directly, that would freeze every
terminal, so **it runs in a child process that returns one byte through a pipe**.

Five failures within 60 seconds give a 429. Scripts can use `PT_TOKEN`.

## How it is designed

- **Output is one stream of bytes, not a list of messages.** Reading does not remove anything; it asks
  for an absolute position. A POST reply can be lost on the way, and a terminal breaks when one byte is
  missing, so the same `since` must be readable again. `make stress` cuts a fifth of all reads on purpose.
- **Keys that did not arrive are sent again.** `cmd=w` gives up after 10 seconds and resends with the
  same number, and the server writes each number only once: nothing lost, nothing doubled.
- **Only one upload of keys is in flight.** Parallel POSTs can arrive out of order, turning `ls` into
  `sl`. Waiting keys go together in the next request.
- **`cmd=w` is not answered until everything is written.** When the tty's input buffer is full, `write`
  returns `EAGAIN`; dropping the rest would silently lose part of a large paste.

`SPEC.md` (in Japanese) has the full design and the measurements.

## Limits

- **No TLS. Over plain HTTP, passwords, keys and the screen can be read by others on the way.** It is
  meant for your own use inside a LAN. nginx with HTTPS in front solves this (an example is
  `nginx/postty.conf`; run postty with `PT_HOST=127.0.0.1`)
- "Remember on this browser" keeps the password as plain text in `localStorage`
- One held request per session: the same `sid` open in two windows will compete
- **A single line without a newline is cut at 4095 bytes when pasted.** This is the tty's canonical mode,
  the same as over SSH. It affects programs like `cat`, `wc` and `read`, not editors or the shell prompt
- **Empty folders are skipped when chosen with `Folder…`**, because the browser passes only files.
  Dropping the folder keeps them
- Uploading folders works only in desktop browsers
- The output buffer is 256KB. Older output falls off
- Emoji widths follow glibc's `wcwidth`. Programs that count a combined emoji as one may be off by a cell
- The fixes for Japanese input touch the insides of xterm.js 6.0.0. Run `make uitest` after changing its version
- Downloads carry the token in the URL, because `<a>` cannot send a header

## What is where

| | |
|---|---|
| `SPEC.md` | Design and specification (Japanese) |
| `HACKING.md` | Guide for working on the code: a map, known traps, what is left to do (Japanese) |
| `postty.service` | systemd unit |
| `nginx/postty.conf` | Example nginx configuration for HTTPS and HTTP/2 |
| `src/` | The server, in C |
| `web/` | The page (`index.html`, `css/`, `js/`), joined into one file and embedded at build time |
| `tests/` | Tests: `make test`, `make stress`, `make uitest` (needs chromium) |
| `tools/` | Build tools and scripts that regenerate the font and the width table |

## License

[MIT](LICENSE) (Copyright (c) 2026 asamizu). The font for the single character "※" embedded in
`web/css/fonts.css` is made from Noto Sans CJK JP and is under the [SIL Open Font License 1.1](web/css/OFL.txt).
The terminal itself, [xterm.js](https://github.com/xtermjs/xterm.js) (MIT), is not included: the
browser loads it from jsDelivr.
