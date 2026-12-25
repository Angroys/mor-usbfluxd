#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only
"""Runs the built programs against mock usbmuxd servers on temporary Unix
sockets and localhost TCP ports. Never touches the system's usbmuxd.

  python3 tests/daemon.py path/to/usbfluxd-blood path/to/usbfluxctl-blood [--dns]

--dns adds the host name and mDNS tests. They use the system's DNS-SD service,
which may make macOS ask for permission to use the local network."""
import os, plistlib, resource, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time, unittest

DNS = "--dns" in sys.argv
if DNS: sys.argv.remove("--dns")
if len(sys.argv) < 3: sys.exit(__doc__)
DAEMON, CTL = (os.path.abspath(p) for p in sys.argv[1:3])
del sys.argv[1:3]
PATIENCE = 10
LOCAL, REMOTE = 1, 0x01000001
RESULT, CONNECT, LISTEN, ADD, REMOVE, PLIST = 1, 2, 3, 4, 5, 8
BADCOMMAND, BADDEV, REFUSED, BADVERSION = 1, 2, 3, 6

def encode(version, message, tag, payload=b""):
    return struct.pack("<IIII", 16 + len(payload), version, message, tag) + payload

def encode_plist(tag, d): return encode(1, PLIST, tag, plistlib.dumps(d))
def result(tag, n): return encode_plist(tag, {"MessageType": "Result", "Number": n})

def read_exact(s, n):
    out = bytearray()
    while len(out) < n:
        part = s.recv(min(n - len(out), 1 << 16))
        if not part: raise EOFError
        out += part
    return bytes(out)

def read_packet(s):
    n, version, message, tag = struct.unpack("<IIII", read_exact(s, 16))
    return version, message, tag, read_exact(s, n - 16)

def attached(id, serial):
    return {"MessageType": "Attached", "DeviceID": id, "Properties": {
        "ConnectionType": "USB", "DeviceID": id, "ProductID": 0x12a8, "LocationID": 77, "SerialNumber": serial}}

def swapped(port): return socket.htons(port)
def connect_request(id, port): return {"MessageType": "Connect", "DeviceID": id, "PortNumber": swapped(port)}
def pair(kind, record, id): return {"MessageType": kind, "PairRecordID": record, "DeviceID": id}

def eventually(f, what="condition"):
    end = time.monotonic() + PATIENCE
    while True:
        value = f()
        if value is not None and value is not False: return value
        if time.monotonic() > end: raise AssertionError("timed out: " + what)
        time.sleep(0.02)

class Mock:
    """A usbmuxd with one device whose ID is 1. Port 7 of the device greets and then echoes."""
    def __init__(self, name, path=None):
        self.name, self.seen, self.listeners = name, [], []
        self.server = socket.socket(socket.AF_UNIX if path else socket.AF_INET)
        self.server.bind(path or ("127.0.0.1", 0))
        self.server.listen(64)
        self.port = None if path else self.server.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try: s, _ = self.server.accept()
            except OSError: return
            threading.Thread(target=self.serve, args=(s,), daemon=True).start()

    def serve(self, s):
        try:
            while True:
                _, _, tag, payload = read_packet(s)
                d = plistlib.loads(payload)
                kind = d["MessageType"]
                self.seen.append(d)
                if kind == "Listen":
                    s.sendall(result(tag, 0) + encode_plist(0, attached(1, self.name)))
                    self.listeners.append(s)
                elif kind == "Connect" and d["DeviceID"] != 1: s.sendall(result(tag, BADDEV))
                elif kind == "Connect" and d["PortNumber"] != swapped(7): s.sendall(result(tag, REFUSED))
                elif kind == "Connect":
                    s.sendall(result(tag, 0) + self.name.encode())
                    while part := s.recv(1 << 16): s.sendall(part)
                    s.close()
                    return
                elif kind in ("ReadBUID", "ReadPairRecord"): s.sendall(encode_plist(tag, {"From": self.name}))
                else: s.sendall(result(tag, 0))
        except (OSError, EOFError): pass

    def requests(self, kind): return [d for d in self.seen if d["MessageType"] == kind]

    def notify(self, data):
        for s in self.listeners:
            try: s.sendall(data)
            except OSError: pass

    def drop_listeners(self):
        for s in self.listeners:
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
        self.listeners.clear()

class Client:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.settimeout(PATIENCE)
        try: self.s.connect(path)
        except OSError:
            self.s.close()
            raise

    def send(self, data): self.s.sendall(data)
    def packet(self): return read_packet(self.s)
    def number(self):
        version, message, _, payload = self.packet()
        return struct.unpack("<I", payload)[0] if message == RESULT else plistlib.loads(payload)["Number"]

    def request(self, d):
        self.send(encode_plist(42, d))
        version, _, tag, payload = self.packet()
        assert (version, tag) == (1, 42)
        return plistlib.loads(payload)

    def result(self, d): return self.request(d)["Number"]
    def read(self, n): return read_exact(self.s, n)

    def ignored(self):
        """Nothing is answered, but the connection stays."""
        self.s.settimeout(0.3)
        try: raise AssertionError(f"answered with {self.s.recv(4096)}")
        except socket.timeout: pass

    def closed(self):
        try:
            while self.s.recv(4096): pass
        except ConnectionResetError: pass  # as good as an orderly end

class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="usbfluxd")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def path(self, name): return os.path.join(self.dir, name)

    def spawn(self, sock, *args, mdns=False):
        p = subprocess.Popen([DAEMON, "-f", *([] if mdns else ["-m"]), "--socket", sock, *args], stderr=subprocess.DEVNULL)
        def end():
            if p.poll() is None: p.kill()
            p.wait()
        self.addCleanup(end)
        p.sock = sock
        return p

    def try_devices(self, p):
        # Until the daemon has taken over the socket, a mock answers, without a list.
        try: return Client(p.sock).request({"MessageType": "ListDevices"}).get("DeviceList")
        except (OSError, EOFError): return None

    def wait_devices(self, p, count):
        def look():
            self.assertIsNone(p.poll(), "daemon exited")
            d = self.try_devices(p)
            return d if d is not None and len(d) == count else None
        return eventually(look, f"{count} devices")

    def ctl(self, *args): return subprocess.run([CTL, "--socket", self.d.sock, *args], capture_output=True, text=True)

    def start(self):
        """A daemon with one local and one remote instance."""
        self.local, self.remote = Mock("LOCAL-UDID", self.path("local")), Mock("REMOTE-UDID")
        self.address = f"127.0.0.1:{self.remote.port}"
        self.d = self.spawn(self.path("mux"), "--local", self.path("local"), "-r", self.address)
        self.wait_devices(self.d, 2)
        return self.d

    def client(self): return Client(self.d.sock)

    def stop(self, p, sig):
        p.send_signal(sig)
        return p.wait(PATIENCE)

class Daemon(Case):
    def test_devices_are_merged_with_distinct_ids(self):
        devices = self.wait_devices(self.start(), 2)
        for d in devices:
            self.assertEqual(d["DeviceID"], d["Properties"]["DeviceID"])
            self.assertEqual(d["Properties"]["LocationID"], 77)
        self.assertEqual([(d["DeviceID"], d["Properties"]["SerialNumber"]) for d in devices],
                         [(LOCAL, "LOCAL-UDID"), (REMOTE, "REMOTE-UDID")])

    def test_connections_are_proxied_to_the_right_instance(self):
        self.start()
        data = bytes(i % 251 for i in range(8_000_000))  # several times all buffers on the way
        errors = []
        def run(id, name):
            try:
                c = self.client()
                assert c.result(connect_request(id, 7)) == 0
                assert c.read(len(name)) == name
                w = threading.Thread(target=c.send, args=(data,))
                w.start()
                echoed = c.read(len(data))
                w.join()
                assert echoed == data, "data was corrupted"
            except BaseException as e: errors.append(repr(e)[:300])
        threads = [threading.Thread(target=run, args=a) for a in [(LOCAL, b"LOCAL-UDID"), (REMOTE, b"REMOTE-UDID")]]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(errors, [])
        for mock in (self.local, self.remote):
            self.assertEqual([r["DeviceID"] for r in mock.requests("Connect")], [1])

    def test_data_sent_along_with_a_connect_request_is_forwarded(self):
        self.start()
        c = self.client()
        c.send(encode_plist(1, connect_request(REMOTE, 7)) + b"early")
        self.assertEqual(c.number(), 0)
        self.assertEqual(c.read(16), b"REMOTE-UDIDearly")

    def test_failed_connects_leave_the_client_usable(self):
        self.start()
        c = self.client()
        for id, port, code in [(REMOTE, 8, 3), (REMOTE + 1, 7, 2), (0x09000001, 7, 1), (REMOTE, 7, 0)]:
            self.assertEqual(c.result(connect_request(id, port)), code)

    def test_binary_protocol(self):
        self.start()
        c = self.client()
        c.send(encode(0, LISTEN, 9))
        self.assertEqual(c.packet(), (0, RESULT, 9, bytes(4)))
        for id, name in [(LOCAL, b"LOCAL-UDID"), (REMOTE, b"REMOTE-UDID")]:
            _, message, _, payload = c.packet()
            self.assertEqual(message, ADD)
            self.assertEqual(struct.unpack_from("<I", payload)[0], id)
            self.assertEqual(payload[6:].split(b"\0")[0], name)
        c = self.client()
        c.send(encode(0, CONNECT, 3, struct.pack("<I", REMOTE) + struct.pack(">H", 7) + b"\0\0"))
        self.assertEqual(c.packet(), (0, RESULT, 3, bytes(4)))
        self.assertEqual(c.read(11), b"REMOTE-UDID")

    def test_pair_records_are_routed_by_device(self):
        self.start()
        c = self.client()
        for record, sender in [("REMOTE-UDID",) * 2, ("LOCAL-UDID",) * 2, ("other", "LOCAL-UDID")]:
            self.assertEqual(c.request(pair("ReadPairRecord", record, 0))["From"], sender)
        save = pair("SavePairRecord", "REMOTE-UDID", REMOTE) | {"PairRecordData": b"\1\2\3"}
        self.assertEqual(c.result(save), 0)
        saved = self.remote.requests("SavePairRecord")[0]
        self.assertEqual((saved["DeviceID"], saved["PairRecordData"]), (REMOTE, b"\1\2\3"))  # passed on as it is
        self.assertEqual(c.result(pair("DeletePairRecord", "LOCAL-UDID", 1)), 0)
        self.assertEqual(len(self.local.requests("DeletePairRecord")), 1)
        self.assertEqual(c.request({"MessageType": "ReadBUID"})["From"], "LOCAL-UDID")

    def test_losing_a_remote_detaches_its_devices_and_connections(self):
        self.start()
        listener = self.client()
        listener.send(encode_plist(1, {"MessageType": "Listen"}))
        for _ in range(3): listener.packet()
        tunnel = self.client()
        self.assertEqual(tunnel.result(connect_request(REMOTE, 7)), 0)
        self.remote.drop_listeners()
        self.assertEqual(plistlib.loads(listener.packet()[3]), {"MessageType": "Detached", "DeviceID": REMOTE})
        tunnel.closed()
        self.assertEqual(self.wait_devices(self.d, 1)[0]["Properties"]["SerialNumber"], "LOCAL-UDID")

    def test_control_tool(self):
        self.start()
        r = self.ctl("list")
        self.assertEqual((r.returncode, r.stdout), (255, f"0: Local (1)\n\tLOCAL-UDID\n1: {self.address} (1)\n\tREMOTE-UDID\n"))
        self.assertIn("Instances", plistlib.loads(self.ctl("list", "xml").stdout.encode()))
        self.assertEqual(self.ctl("add", self.address).returncode, 2)
        self.assertEqual(self.ctl("del", self.address).stdout, "SUCCESS\n")
        self.wait_devices(self.d, 1)
        self.assertEqual(self.ctl("del", self.address).returncode, 2)
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))  # bound but not listening
            closed = "127.0.0.1:%d" % unused.getsockname()[1]
            self.assertEqual(self.ctl("add", closed).returncode, 3)
            self.assertEqual(self.ctl("add", self.address).stdout, "SUCCESS\n")
            self.wait_devices(self.d, 2)
            self.assertEqual(self.ctl("add", closed).returncode, 2)  # one instance per host
        listener = self.client()
        listener.send(encode_plist(1, {"MessageType": "Listen", "ProgName": "harness"}))
        listener.packet()
        self.assertIn("<string>harness</string>", self.ctl("listeners").stdout)
        self.assertEqual(self.ctl("nonsense").returncode, 255)

    def test_malformed_client_input(self):
        self.start()
        for length in (0, 15, 0x10001, 0xffffffff):
            c = self.client()
            c.send(struct.pack("<I", length) + encode(1, 8, 1)[4:])
            c.closed()
        c = self.client()
        c.send(encode(1, PLIST, 5, b"<plist><dict>"))
        c.ignored()
        c = self.client()
        c.send(encode_plist(5, {"MessageType": "ReadPairRecord"}))
        c.ignored()
        c = self.client()
        c.send(encode(0, CONNECT, 5, b"\1\0"))
        self.assertEqual(c.number(), BADCOMMAND)
        c.send(encode(7, LISTEN, 5))
        self.assertEqual(c.number(), BADVERSION)
        for kind in ("Nonsense", "AddInstance", "RemoveInstance"):
            self.assertEqual(c.result({"MessageType": kind}), BADCOMMAND)
        self.assertEqual(c.result({"MessageType": "Connect"}), BADDEV)
        self.client().send(encode(1, 8, 1, bytes(100))[:50])
        self.client().send(encode_plist(1, connect_request(REMOTE, 7)))
        self.wait_devices(self.d, 2)

    def test_malformed_remote_input_only_affects_that_remote(self):
        self.start()
        send = self.remote.notify
        send(encode(1, PLIST, 0, b"junk"))
        send(encode(1, ADD, 0, b"\1" * 10))
        send(encode(1, 99, 0))
        send(encode_plist(0, attached(0x05000002, "BIG-ID")))  # only the low 24 bits count
        send(encode_plist(0, attached(4, "x" * 100_000)))
        send(encode_plist(0, attached(3, "THIRD")))
        self.assertEqual([(d["DeviceID"], d["Properties"]["SerialNumber"]) for d in self.wait_devices(self.d, 4)[2:]],
                         [(REMOTE + 1, "BIG-ID"), (REMOTE + 2, "THIRD")])
        for id in range(10, 400): send(encode_plist(0, attached(id, "FLOOD")))
        self.wait_devices(self.d, 1 + 128)
        send(b"\xff" * 64)
        self.wait_devices(self.d, 1)
        self.assertEqual(self.ctl("add", self.address).returncode, 0)
        self.wait_devices(self.d, 2)

    def test_client_count_is_limited(self):
        self.start()
        def connect():
            try: return self.client()
            except ConnectionRefusedError: return None  # the system's backlog is full for a moment
        clients = [eventually(connect, "a connection") for _ in range(1024)]
        # Answered, so all of them have been accepted.
        self.assertIn("DeviceList", clients[-1].request({"MessageType": "ListDevices"}))
        extra = self.client()  # waits in the backlog
        extra.send(encode_plist(1, {"MessageType": "ListDevices"}))
        extra.s.settimeout(0.5)
        with self.assertRaises(socket.timeout): extra.packet()
        for c in clients: c.s.close()
        extra.s.settimeout(PATIENCE)
        extra.packet()
        extra.s.close()

    def direct(self, path):
        try: return Client(path).request({"MessageType": "ReadBUID"})["From"]
        except OSError: return None

    def test_socket_is_replaced_and_restored(self):
        sock, moved = self.path("usbmuxd"), self.path("usbmuxd.orig")
        Mock("LOCAL-UDID", sock)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            d = self.spawn(sock)
            eventually(lambda: os.path.exists(moved))
            self.wait_devices(d, 1)
            self.assertEqual(self.direct(moved), "LOCAL-UDID")
            self.assertEqual(self.spawn(sock).wait(PATIENCE), 0)  # a second one refuses to start
            self.wait_devices(d, 1)
            self.assertEqual(self.stop(d, sig), 0)
            self.assertFalse(os.path.exists(moved))
            self.assertEqual(self.direct(sock), "LOCAL-UDID")
        # A killed daemon leaves the socket moved; the next one picks it up.
        for _ in range(2):
            d = self.spawn(sock)
            self.wait_devices(d, 1)
            self.stop(d, signal.SIGKILL)
            self.assertTrue(os.path.exists(moved) and self.direct(sock) is None)
        # Or it can be put back without running the daemon.
        self.assertEqual(self.spawn(sock, "--restore").wait(PATIENCE), 0)
        self.assertTrue(not os.path.exists(moved) and self.direct(sock))
        # If something else took over the path, it is left alone.
        d = self.spawn(sock)
        self.wait_devices(d, 1)
        os.remove(sock)
        Mock("OTHER", sock)
        self.stop(d, signal.SIGTERM)
        self.assertEqual((self.direct(sock), self.direct(moved)), ("OTHER", "LOCAL-UDID"))

    def test_files_that_are_not_sockets_are_never_touched(self):
        sock, moved = self.path("usbmuxd"), self.path("usbmuxd.orig")
        with open(sock, "w") as f: f.write("precious")
        for args in ([], ["-n"], ["-n", "--local", self.path("none")]): self.spawn(sock, *args).wait(PATIENCE)
        with open(sock) as f: self.assertEqual(f.read(), "precious")
        os.rename(sock, moved)
        Mock("LOCAL-UDID", sock)
        self.spawn(sock).wait(PATIENCE)
        with open(moved) as f: self.assertEqual(f.read(), "precious")

    def test_background_daemon(self):
        sock, local = self.path("mux"), self.path("local")
        def run(): return subprocess.run([DAEMON, "-m", "--socket", sock, "--local", local], capture_output=True, text=True, timeout=PATIENCE)
        failed = run()
        self.assertEqual((failed.returncode, failed.stderr), (0, ""))  # reported to syslog only
        self.assertFalse(os.path.exists(sock))
        Mock("LOCAL-UDID", local)
        self.assertEqual(run().returncode, 0)
        # The socket is ready as soon as the command returns.
        c = Client(sock)
        pid = struct.unpack("i", c.s.getsockopt(0, 2, 4))[0]  # SOL_LOCAL, LOCAL_PEERPID
        self.assertGreater(pid, 1)
        os.kill(pid, signal.SIGTERM)
        eventually(lambda: not os.path.exists(sock))

@unittest.skipUnless(DNS, "needs --dns")
class Names(Case):
    def test_host_names(self):
        self.start()
        other = Mock("NAMED")
        self.assertEqual(self.ctl("add", f"localhost:{other.port}").stdout, "SUCCESS\n")
        self.wait_devices(self.d, 3)
        self.assertEqual(self.ctl("add", "does-not-exist.invalid").returncode, 3)

    def test_announced_remotes_come_and_go(self):
        mock = Mock("ANNOUNCED")
        self.d = self.spawn(self.path("mux"), "-n", "--local", self.path("none"), mdns=True)
        self.wait_devices(self.d, 0)
        # Announced on this machine only.
        ad = subprocess.Popen(["dns-sd", "-lo", "-R", "usbfluxd-blood test", "_remote-mobdev._tcp", "local", str(mock.port)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.wait_devices(self.d, 1)
            self.assertIn("(1)\n\tANNOUNCED", self.ctl("list").stdout)
        finally:
            ad.terminate()
            ad.wait()
        self.wait_devices(self.d, 0)

if __name__ == "__main__":
    # For the test with more than 1000 clients.
    limit = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(limit[0], 4096), limit[1]))
    unittest.main(warnings="ignore")
