"""python3 -m unittest test_gamesrv.py"""
import importlib.machinery
import importlib.util
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("gamesrv", str(Path(__file__).with_name("gamesrv")))
g = importlib.util.module_from_spec(importlib.util.spec_from_loader("gamesrv", loader))
loader.exec_module(g)


def servers(text=None):
    cfg = tomllib.loads(text or g.config_text())
    return {n: g.Server(n, r, cfg.get("global", {})) for n, r in cfg["servers"].items()}


def tcp(handler):
    srv = socket.create_server(("127.0.0.1", 0))

    def work():
        conn, _ = srv.accept()
        with conn, srv:
            handler(conn)
    threading.Thread(target=work, daemon=True).start()
    return srv.getsockname()[1]


class Config(unittest.TestCase):
    def test_default_ports_do_not_clash(self):
        ports = [(p, proto) for s in servers().values() for p, proto, _ in s.port_specs()]
        self.assertEqual(len(ports), len(set(ports)))

    def test_adopts_existing_unit(self):
        s = servers(g.config_text("sat.service", "fivem.service"))
        self.assertTrue(s["satisfactory"].external)
        self.assertEqual(s["fivem"].unit, "fivem.service")
        self.assertFalse(s["satisfactory"].get("auto_restart"))

    def test_rejects_bad_values(self):
        for body in ('[servers."../x"]\ntype="rust"', '[servers.a]\ntype="nope"',
                     '[servers.a]\ntype="ark"\nserver_name="a?b"',
                     '[servers.a]\ntype="rust"\nport=70000',
                     '[servers.a]\ntype="rust"\nextra_args="-x"',
                     '[servers.a]\ntype="rust"\ndir="/"'):
            with self.subTest(body), self.assertRaises(g.Error):
                servers(body)

    def test_properties_keep_user_settings(self):
        out = g.merge_properties("#c\npvp=false\nserver-port=1\n", {"server-port": 2, "x": "y"})
        self.assertEqual(out, "#c\npvp=false\nserver-port=2\nx=y\n")

    def test_units_are_valid(self):
        with tempfile.TemporaryDirectory() as d:
            for s in servers().values():
                s.title = "100% $HOME 鯖"
                text = g.unit_text(s)
                self.assertNotIn("100% ", text)
                # 検証環境に無いユーザー・実行ファイルだけ置き換える
                text = text.replace("User=gamesrv", "User=root").replace(g.BIN, "/bin/true")
                text = text.replace(g.quote(g.command(s)[0]), '"/bin/true"', 1)
                path = Path(d, s.unit)
                path.write_text(text)
                r = subprocess.run(["systemd-analyze", "verify", "--man=no", path],
                                   capture_output=True, text=True)
                self.assertNotIn(s.unit, r.stderr)


class Protocols(unittest.TestCase):
    def test_source_rcon(self):
        def pkt(rid, kind, body):
            data = struct.pack("<ii", rid, kind) + body + b"\0\0"
            return struct.pack("<i", len(data)) + data

        def read(c):
            return g.recv_exact(c, struct.unpack("<i", g.recv_exact(c, 4))[0])

        def server(good):
            def h(c):
                ok = read(c)[8:-2] == b"pw" and good
                c.sendall(pkt(1, 0, b"") + pkt(1 if ok else -1, 2, b""))
                if ok:
                    c.sendall(pkt(2, 0, b"re:" + read(c)[8:-2]) + pkt(2, 0, b"+more"))
            return h
        self.assertEqual(g.source_rcon(tcp(server(True)), "pw", "list", 3), "re:list+more")
        with self.assertRaises(g.Error):
            g.source_rcon(tcp(server(False)), "pw", "list", 3)

    def test_web_rcon(self):
        def h(c):
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                head += c.recv(1)
            assert head.startswith(b"GET /pw ")
            c.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
            n = g.recv_exact(c, 2)[1] & 127
            mask = g.recv_exact(c, 4)
            req = json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(g.recv_exact(c, n))))
            log = b'{"Identifier":0,"Message":"log"}'
            c.sendall(bytes([0x81, len(log)]) + log)
            body = json.dumps({"Identifier": req["Identifier"], "Message": req["Message"] * 50}).encode()
            c.sendall(b"\x01" + bytes([10]) + body[:10])
            c.sendall(b"\x80\x7e" + struct.pack(">H", len(body) - 10) + body[10:])
        self.assertEqual(g.web_rcon(tcp(h), "pw", "save", 3), "save" * 50)

    def test_a2s_with_challenge(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))

        def work():
            _, a = sock.recvfrom(99)
            sock.sendto(b"\xff\xff\xff\xffAabcd", a)
            data, a = sock.recvfrom(99)
            assert data.endswith(b"abcd")
            sock.sendto(b"\xff\xff\xff\xffI\x11name\0map\0dir\0game\0\0\0\x03\x0a\0dl", a)
        threading.Thread(target=work, daemon=True).start()
        self.assertEqual(g.a2s(sock.getsockname()[1]), (3, 10))
        sock.close()

    def test_minecraft_ping(self):
        def h(c):
            c.recv(99)
            body = json.dumps({"players": {"online": 2, "max": 20}, "description": "x" * 50}).encode()
            n = len(body)
            self.assertLess(n, 127)
            c.sendall(bytes([n + 2, 0, n]) + body)
        self.assertEqual(g.minecraft_ping(tcp(h)), (2, 20))

    def test_probe_dead(self):
        with socket.create_server(("127.0.0.1", 0)) as x:
            port = x.getsockname()[1]
        for s in servers().values():
            s.ports = dict.fromkeys(s.ports, port)
            self.assertEqual(g.probe(s), (False, "-"))


class Monitor(unittest.TestCase):
    up = {"ActiveState": "active", "InvocationID": "a"}

    def test_startup_is_not_a_hang(self):
        st = {}
        for i in range(20):
            self.assertEqual(g.judge(st, self.up, False, True, i), ([], False))

    def test_hang_restarts_with_limit(self):
        st, restarts = {}, 0
        for i in range(10):
            info = self.up | {"InvocationID": str(i)}
            g.judge(st, info, True, True, i)
            restarts += sum(g.judge(st, info, False, True, i)[1] for _ in range(3))
        self.assertEqual(restarts, 3)

    def test_adopted_only_alerts_once(self):
        st = {}
        g.judge(st, self.up, True, False, 0)
        results = [g.judge(st, self.up, False, False, i) for i in range(10)]
        self.assertEqual(sum(len(n) for n, _ in results), 1)
        self.assertFalse(any(r for _, r in results))

    def test_failure_and_manual_stop(self):
        st = {}
        g.judge(st, self.up, True, True, 0)
        self.assertEqual(g.judge(dict(st), self.up | {"ActiveState": "inactive"}, None, True, 1)[0], [])
        self.assertEqual(len(g.judge(st, self.up | {"ActiveState": "failed"}, None, True, 1)[0]), 1)


class Operations(unittest.TestCase):
    def test_backup_rotates_and_restores(self):
        with tempfile.TemporaryDirectory() as d:
            save = Path(d, "save")
            save.mkdir()
            (save / "w").write_text("world")
            s = servers(f'[servers.a]\ntype="custom"\nbackup_paths=["{save}"]')["a"]
            conf = {"backup_dir": d + "/b", "backup_keep": 2}
            for i in range(4):
                with mock.patch.object(g.time, "strftime", lambda f, i=i: f"a-{i}.tar.gz"):
                    g.backup(s, conf)
            files = sorted(Path(d, "b/a").iterdir())
            self.assertEqual([f.name for f in files], ["a-2.tar.gz", "a-3.tar.gz"])
            self.assertEqual(files[0].stat().st_mode & 0o777, 0o600)
            subprocess.run(["tar", "xzf", files[0], "-C", d], check=True)
            self.assertEqual(Path(d + str(save), "w").read_text(), "world")

    def test_start_refuses_low_memory_and_used_port(self):
        s = servers()["rust"]
        with mock.patch.multiple(g, active=lambda s: False, prepare=lambda s: None,
                                 mem_available=lambda: 1, used_ports=lambda: set()), \
                mock.patch.object(g, "sh") as run:
            with self.assertRaisesRegex(g.Error, "メモリ"):
                g.start(s)
            run.assert_not_called()
            g.start(s, force=True)
            with mock.patch.object(g, "used_ports", lambda: {(28015, "udp")}), \
                    self.assertRaisesRegex(g.Error, "28015"):
                g.start(s, force=True)


if __name__ == "__main__":
    unittest.main()
