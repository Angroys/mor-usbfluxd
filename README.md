# usbfluxd-blood

Makes the iOS devices of local and remote `usbmuxd` instances available on one
socket, so remote devices appear to be connected locally. A port of
[usbfluxd](https://github.com/corellium/usbfluxd) to
[Blood](https://github.com/anomalyco/blood), part of the Mac on Blood project. macOS only.

**Not yet tried with a real iPhone or iPad.** Blood is pre-alpha software, so
prefer the original for anything you depend on.

## Build

Written for Blood 0.0.23. No other language or library is needed.

```sh
blood build usbfluxd.main -o usbfluxd-blood
blood build usbfluxctl.main -o usbfluxctl-blood
```

## Use

```sh
# Without root: a separate socket, and clients pointed to it
usbfluxd-blood -f --socket /tmp/mux --remote 192.0.2.10
USBMUXD_SOCKET_ADDRESS=UNIX:/tmp/mux idevice_id -l

# In place of the system's socket, which is put back on exit
sudo usbfluxd-blood -f --replace-socket --remote 192.0.2.10:5000

usbfluxctl-blood [--socket PATH] add HOST[:PORT] | del HOST[:PORT]
usbfluxctl-blood [--socket PATH] list [xml] | devices [xml] | listeners
```

`--replace-socket` renames `/var/run/usbmuxd` to `/var/run/usbmuxd.orig`. If the
daemon was killed or crashed, start it again or run
`sudo usbfluxd-blood --restore`. `usbfluxd-blood --help` lists all options.

The remote has to expose its usbmuxd socket, for example with
`socat tcp-listen:5000,fork unix-connect:/var/run/usbmuxd`. Remotes that
announce `_remote-mobdev._tcp` are found with mDNS unless `--no-mdns` is given.

The protocol has no authentication or encryption: only use it on networks you
trust. Any local user can use the replaced system socket, and mDNS makes the
daemon connect to any host that announces the service.

## Compared with the original

Two runs each on an Apple M4, against the same mock devices. The original was
built with its socket paths redirected and its root check removed for the test.

| | usbfluxd | usbfluxd-blood |
|---|---|---|
| Memory when idle | 6.0 MB | 2.2 MB |
| Processor time, 4,000 device lists | 0.12 to 0.16 s | 0.08 to 0.09 s |
| Processor time, 150 MiB sent and returned | 0.35 to 0.47 s | 0.31 to 0.41 s |

Transfer speed is about the same.

- Taking over the system's socket needs `--replace-socket`; the original always
  does it.
- If a bug makes the program abort, Blood runs no cleanup code. A replaced
  socket then stays moved until the next start or `--restore`.
- A port with a sign (`host:+1`), and anything after the end of a property
  list, is refused.

## Tests

```sh
blood check && blood lint && blood test
python3 tests/daemon.py ./usbfluxd-blood ./usbfluxctl-blood [--dns]
```

`tests/daemon.py` runs the built programs against mock servers on temporary
sockets and never touches the system's usbmuxd. `--dns` adds tests for host
names and mDNS.

Not tested: real devices, the real `/var/run/usbmuxd`, running as root, a second
physical machine as the remote, IPv6 connections, and long-term use.

## Credit and licence

A port of Corellium's [usbfluxd](https://github.com/corellium/usbfluxd), which
is based on usbmuxd: Copyright (C) 2009 Hector Martin, Nikias Bassen, Paul
Sladen; 2013-2014 Martin Szulecki; 2018 Nikias Bassen.

GPL-2.0-only OR GPL-3.0-only, see `LICENSE-GPL-2.0` and `LICENSE-GPL-3.0`.
