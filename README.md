# usbfluxd-blood

Makes the iOS devices of local and remote `usbmuxd` instances available on one
socket, so remote devices appear to be connected locally. A copy of Corellium's
[usbfluxd](https://github.com/corellium/usbfluxd) 1.2.1 and its control tool,
rewritten in [Blood](https://github.com/anomalyco/blood). macOS only.

This is an independent port, not made or endorsed by Corellium. **It has not
been tried with a real iPhone or iPad**, and Blood is pre-alpha software, so
prefer the original for anything you depend on.

## Build

Written for Blood 0.0.23. No other language or library is needed.

```sh
blood build usbfluxd.main -o usbfluxd-blood
blood build usbfluxctl.main -o usbfluxctl-blood
```

## Use

```sh
sudo usbfluxd-blood -r 192.0.2.10:5000

usbfluxctl-blood add HOST[:PORT] | del HOST[:PORT] | list [xml]
```

Like the original, the daemon needs root, moves `/var/run/usbmuxd` to
`/var/run/usbmuxd.orig`, listens in its place, and puts it back when it ends.
`usbfluxd-blood --help` lists the options.

The remote has to expose its usbmuxd socket, for example with
`socat tcp-listen:5000,fork unix-connect:/var/run/usbmuxd`. Remotes that
announce `_remote-mobdev._tcp` are found with mDNS unless `--no-mdns` is given.

The protocol has no authentication or encryption: only use it on networks you
trust. Any local user can use the socket, and mDNS makes the daemon connect to
any host that announces the service.

### Additions

These are not in the original and not shown by `--help`:

- `usbfluxd-blood --restore` puts the system's socket back if the daemon was
  killed or crashed. Starting the daemon again also works.
- `--socket PATH` uses another socket than `/var/run/usbmuxd`, without needing
  root. `usbfluxctl-blood --socket PATH ...` talks to it.
- `--local PATH`, together with `--socket`, uses the usbmuxd at `PATH` and moves
  nothing:

```sh
usbfluxd-blood -f --socket /tmp/mux --local /var/run/usbmuxd -r 192.0.2.10
USBMUXD_SOCKET_ADDRESS=UNIX:/tmp/mux idevice_id -l
```

## Compared with the original

Both were run against the same mock devices in 24 situations, with ordinary,
odd and malformed messages from clients and remotes. All replies, forwarded
messages, exit codes and log messages up to level 4 were the same, apart from
what is listed below. The property list code was compared with libplist on
40,000 generated documents, of which 7, all with
NUL characters, were read differently. The original was built with its socket paths
redirected and its root check removed.

Four runs each on a busy Apple M4, so times are approximate:

| | usbfluxd | usbfluxd-blood |
|---|---|---|
| Peak memory, idle | 6.3 MB | 2.5 MB |
| Peak memory, 100 clients | 8.7 to 8.8 MB | 2.5 MB |
| Peak memory, 1 MiB sent and returned | 6.2 to 6.5 MB | 2.7 to 2.9 MB |
| Peak memory, 150 MiB sent and returned | 6.4 to 7.0 MB | 3.2 to 3.3 MB |
| Processor time, 4,000 device lists | 0.09 to 0.14 s | 0.04 to 0.05 s |
| Processor time, 150 MiB sent and returned | 0.28 to 0.59 s | 0.34 to 0.42 s |
| Start-up (`-V`) | 6 ms | 4 ms |

The 150 MiB row covers two sets of runs. The original was faster in one and slower in
the other, so treat it as a tie.

The original's bugs are kept, such as `list` always exiting with 255, or a
client not being told when a device ends a connection. These differences are
deliberate, for security or because the original crashes or hangs:

- Files that are not sockets are never deleted, and a socket that another
  program has put in place meanwhile is not overwritten.
- Messages the original gets stuck on, using a whole processor core and filling
  the log, are ignored without that.
- It does not crash or hang on a pair record request without an ID, a binary message
  about an attached device, or an unknown host, and a binary connect request
  that is too short is refused instead of completed with old memory contents.
- A slow or unreachable remote does not hold up everything else.
- Limits: 1024 clients, 64 connections being made, 128 devices per remote,
  8 KiB per device message, 1024 characters per program name.
- Data sent right behind a connect request is passed on instead of lost, and
  replies queued for a client that is then disconnected are still sent.
- SIGHUP also ends the daemon properly.
- Control characters in names are replaced in logs and in `list`.
- Property lists with invalid UTF-8 or hexadecimal real numbers are refused.
  Some with NUL characters are read differently.

If a bug makes the program abort, Blood runs no cleanup code. The system's
socket then stays moved until the next start or `--restore`.

### Missing

- The USBFlux menu bar app, and Linux support.
- Most log messages of level 5 and above (`-v`), and the warning about a full
  buffer.

## Tests

```sh
blood check && blood lint && blood test
python3 tests/daemon.py ./usbfluxd-blood ./usbfluxctl-blood [--dns]
```

`tests/daemon.py` runs the built programs against mock servers on temporary
sockets and never touches the system's usbmuxd. `--dns` adds tests for host
names and mDNS. All 16 pass on macOS 27.

Not tested: real devices, the real `/var/run/usbmuxd`, running as root, a
second machine as the remote, and long-term use.

## Credit and licence

Translated from Corellium's [usbfluxd](https://github.com/corellium/usbfluxd),
which is based on usbmuxd: Copyright (C) 2009 Hector Martin, Nikias Bassen, Paul
Sladen; 2013-2014 Martin Szulecki; 2018 Nikias Bassen.

Like the original, GPL-2.0-only OR GPL-3.0-only: see `LICENSE` for version 2 and
`LICENSE-GPL-3.0` for version 3.
