# usbfluxd-blood: a usbfluxd alternative in Blood for remote iOS usbmuxd sockets

usbfluxd-blood is a macOS-only port of Corellium's [usbfluxd](https://github.com/corellium/usbfluxd) to [Blood](https://github.com/anomalyco/blood) that exposes local and remote `usbmuxd` iOS devices on one socket so remote devices appear connected locally. It is part of the Mac on Blood project and builds both `usbfluxd-blood` and `usbfluxctl-blood` with no other language or library needed. It has not yet been tried with a real iPhone or iPad, and Blood is pre-alpha software, so prefer the original for anything you depend on.

**Not yet tried with a real iPhone or iPad.** Blood is pre-alpha software, so
prefer the original for anything you depend on.

Part of [Mac on Blood](https://github.com/Angroys/mac-on-blood), a collection of open source tools and Python libraries rebuilt in Blood.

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

## Questions

### Can usbfluxd-blood replace usbfluxd right now?

No, prefer the original usbfluxd for anything you depend on, because Blood is pre-alpha and this port has not been tested with real iPhones or iPads, the real /var/run/usbmuxd socket, root privileges, a second physical machine, IPv6, or long-term use. Taking over the system socket also requires --replace-socket, and if a bug causes an abort, Blood runs no cleanup code so you must restart it or run --restore. It is an independent port under GPL-2.0-only or GPL-3.0-only and is not affiliated with Corellium.

### How does usbfluxd-blood perform compared to usbfluxd?

In tests measured by this project over two runs on an Apple M4 against mock devices, usbfluxd-blood used 2.2 MB of idle memory versus 6.0 MB for usbfluxd. Processor time was 0.08 to 0.09 s versus 0.12 to 0.16 s for 4,000 device lists and 0.31 to 0.41 s versus 0.35 to 0.47 s for 150 MiB sent and returned, with about the same transfer speed.

### How does running usbfluxd-blood without root compare to usbfluxd, and is traffic encrypted?

Unlike usbfluxd, which always takes over the system socket, usbfluxd-blood can run without root on a separate socket path via --socket and USBMUXD_SOCKET_ADDRESS, or use sudo with --replace-socket for /var/run/usbmuxd. The protocol has no authentication or encryption, so only use it on trusted networks and pass --no-mdns to disable automatic mDNS discovery.
