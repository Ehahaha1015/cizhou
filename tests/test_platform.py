import concurrent.futures
import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROFILE_A = "a" * 32
PROFILE_B = "b" * 32
PASSWORD = "test-fixture-only"

class Peer:
    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.reader = self.sock.makefile("rb")

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.reader.close()
        self.sock.close()

    def read(self):
        return self.reader.readline().decode("utf-8").rstrip("\n").split("\t")

    def send(self, *fields):
        self.sock.sendall(("\t".join(fields) + "\n").encode())
        head = self.read()
        count = int(head[2]) if head[:2] in (
            ["OK", "LOOKUP"], ["OK", "PREFIX"], ["OK", "HISTORY"]
        ) else 0
        return head, [self.read() for _ in range(count)]

class Platform(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.db = self.state / "dictionary.db"
        self.config = self.state / "admin.conf"
        self.seed = ROOT / "data/dictionary.tsv"
        self.key = self.state / "deepseek.key"
        self.api_url = ""
        salt = b"t" * 16
        digest = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), salt, 600_000)
        self.config.write_text(f"{salt.hex()}:{digest.hex()}\n", encoding="ascii")
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            self.port = reserve.getsockname()[1]
        self.start()
        self.addCleanup(self.stop)

    def start(self, lexicon=None):
        env = os.environ.copy()
        env.pop("DEEPSEEK_API_KEY", None)
        env.pop("LINGO_DEEPSEEK_MODEL", None)
        env["LINGO_DEEPSEEK_KEY_FILE"] = str(self.key)
        env["LINGO_DEEPSEEK_TEST_URL"] = self.api_url
        args = [ROOT / "build/lingoserver", str(self.port), self.db, self.seed, self.config]
        if lexicon is not None:
            args.append(lexicon)
        self.process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
        )
        if not self.process.stdout.readline().startswith("READY"):
            self.fail(self.process.communicate(timeout=5)[1])

    def stop(self):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
        out, err = self.process.communicate(timeout=10)
        self.assertEqual(self.process.returncode, 0, err)
        return out

    def open(self, profile=PROFILE_A):
        peer = Peer(self.port)
        self.assertEqual(peer.send("HELLO", profile)[0], ["OK", "HELLO", "1"])
        return peer

    def test_open_lexicon_upgrade_preserves_existing_data(self):
        with self.open() as peer:
            self.assertEqual(peer.send("LOGIN", PASSWORD)[0], ["OK", "ADMIN"])
            self.assertEqual(peer.send("PUT", "en-zh", "hello", "自定义释义", "")[0], ["OK", "SAVED"])
            self.assertEqual(peer.send("LOOKUP", "en-zh", "hello")[1][0][3], "自定义释义")
        self.stop()
        lexicon = ROOT / "data/open-lexicon.tsv"
        self.start(lexicon)
        with self.open() as peer:
            self.assertEqual(peer.send("HISTORY", "1")[1][0][3], "hello")
            self.assertEqual(peer.send("LOOKUP", "en-zh", "hello")[1][0][3], "自定义释义")
            self.assertIn("你好", peer.send("LOOKUP", "en-zh", "hi")[1][0][3])
            self.assertIn("hello", peer.send("LOOKUP", "zh-en", "你好")[1][0][3])
            self.assertIn("library", peer.send("LOOKUP", "zh-en", "圖書館")[1][0][3])
            self.assertGreaterEqual(int(peer.send("PREFIX", "en-zh", "appl", "8")[0][2]), 2)
            self.assertEqual(peer.send("LOGIN", PASSWORD)[0], ["OK", "ADMIN"])
            self.assertEqual(peer.send("DELETE", "zh-en", "你好")[0], ["OK", "DELETED", "1"])
        self.stop()
        self.start(lexicon)
        with self.open() as peer:
            self.assertEqual(peer.send("LOOKUP", "zh-en", "你好")[0], ["OK", "LOOKUP", "0"])

    def cli(self, *args, input=None):
        env = {**os.environ, "LINGO_PROFILE_FILE": str(self.state / "shell.profile")}
        return subprocess.run(
            ["bash", "client.sh", str(self.port), str(self.state), *args],
            cwd=ROOT, env=env, text=True, input=input, capture_output=True, timeout=10,
        )

    @contextmanager
    def api_fixture(self, status=200, translation="Bonjour", finish="stop"):
        calls = []

        class Fixture(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                calls.append((self.path, self.headers["Authorization"], json.loads(raw)))
                body = json.dumps({"choices": [{
                    "finish_reason": finish, "message": {"content": translation}
                }]}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.stop()
        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as api:
            thread = threading.Thread(target=api.serve_forever, daemon=True)
            thread.start()
            try:
                self.api_url = f"http://127.0.0.1:{api.server_port}/chat/completions"
                self.start()
                yield calls
            finally:
                api.shutdown()
                thread.join()

    def setup_fixture_key(self):
        self.key.write_text("sk-fixture-translation\n")
        self.key.chmod(0o600)

    def test_translate_missing_key_preserves_dictionary(self):
        result = self.cli("translate", "ja", "你好")
        self.assertEqual(result.returncode, 1)
        self.assertIn("AI_CONFIG", result.stderr)
        self.assertIn("套接字", self.cli("lookup", "en-zh", "socket").stdout)

    def test_translate_shell_multiline_round_trip(self):
        original = "你好\n\n请保留这一段\t和制表符。\n"
        translation = "第一段\n\n第二段\tavec une tabulation。"
        with self.api_fixture(translation=translation) as calls:
            self.setup_fixture_key()  # The server discovers a key added while running.
            original_path = self.state / "original text.txt"
            original_path.write_text(original)
            result = self.cli("translate-file", "法语", str(original_path), "zh")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, translation + "\n")
            path, auth, payload = calls[0]
            self.assertEqual(path, "/chat/completions")
            self.assertEqual(auth, "Bearer sk-fixture-translation")
            self.assertEqual(payload["model"], "deepseek-v4-flash")
            self.assertEqual(payload["thinking"], {"type": "disabled"})
            self.assertEqual(json.loads(payload["messages"][1]["content"]), {
                "source_language": "zh", "target_language": "法语", "text": original,
            })
            result = self.cli(input="/translate ja\n你好\n第二行\n.end\n/quit\n")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(translation, result.stdout)
            self.assertEqual(json.loads(calls[1][2]["messages"][1]["content"]), {
                "source_language": "auto", "target_language": "ja", "text": "你好\n第二行",
            })

    def test_translate_large_response_is_reassembled(self):
        # The first wire chunk ends inside a UTF-8 code point.
        translation = "x" + "日" * 1600 + "\n日本語"
        with self.api_fixture(translation=translation):
            self.setup_fixture_key()
            result = self.cli("translate", "ja", "你好")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, translation + "\n")

    def test_translate_validates_requests_before_api_call(self):
        with self.api_fixture() as calls:
            self.setup_fixture_key()
            data = base64.b64encode(b"hello").decode()
            with self.open() as peer:
                for target, payload in (("auto", data), ("en", "!!!!"), ("en", "AA==")):
                    self.assertEqual(peer.send("TRANSLATE", "auto", target, payload)[0][1], "INPUT")
            result = self.cli("translate", "en", "s" * 5701)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(calls, [])

    def test_translate_rate_limit_keeps_shell_session_usable(self):
        with self.api_fixture(status=429):
            self.setup_fixture_key()
            result = self.cli(input="/translate ja 你好\nsocket\n/quit\n")
            self.assertIn("AI_RATE", result.stderr)
            self.assertIn("套接字", result.stdout)

    def test_four_directions_and_prefix(self):
        with self.open() as peer:
            self.assertEqual(peer.send("STATS")[0], ["OK", "STATS", "24", "24", "24", "24"])
            for direction, term in (
                ("zh-en", "套接字"), ("zh-zh", "事务"),
                ("en-zh", "SoCKeT"), ("en-en", "thread")
            ):
                self.assertEqual(peer.send("LOOKUP", direction, term)[0][2], "1")
            self.assertEqual(peer.send("PREFIX", "en-zh", "pro", "8")[0][2], "2")
            self.assertEqual(peer.send("PREFIX", "en-zh", "%", "8")[0][2], "0")
            self.assertEqual(peer.send("LOOKUP", "en-zh", "file descriptor")[0][2], "1")

    def test_history_hit_miss_and_profile_isolation(self):
        with self.open() as peer:
            peer.send("LOOKUP", "en-zh", "socket")
            peer.send("LOOKUP", "en-zh", "missing")
            _, rows = peer.send("HISTORY", "10")
            self.assertEqual([row[3:] for row in rows], [["missing", "0"], ["socket", "1"]])
        with self.open(PROFILE_B) as peer:
            self.assertEqual(peer.send("HISTORY", "10")[0][2], "0")
        with self.open() as peer:
            self.assertEqual(peer.send("HISTORY", "10")[0][2], "2")

    def test_admin_restrictions_and_crud(self):
        with self.open() as peer:
            change = ("PUT", "en-zh", "classroom", "教室", "")
            self.assertEqual(peer.send(*change)[0][1], "FORBIDDEN")
            self.assertEqual(peer.send("LOGIN", "incorrect")[0][1], "AUTH")
            self.assertEqual(peer.send("LOGIN", PASSWORD)[0][1], "ADMIN")
            self.assertEqual(peer.send(*change)[0][1], "SAVED")
            peer.send("PUT", "en-zh", "classroom", "课堂", "A classroom.")
            with self.open(PROFILE_B) as other:
                self.assertEqual(other.send("LOOKUP", "en-zh", "classroom")[1][0][3], "课堂")
                self.assertEqual(other.send("DELETE", "en-zh", "classroom")[0][1], "FORBIDDEN")
            self.assertEqual(peer.send("DELETE", "en-zh", "classroom")[0][2], "1")
            peer.send("LOGOUT")
            self.assertEqual(peer.send(*change)[0][1], "FORBIDDEN")

    def test_login_attempts_and_disabled_admin(self):
        with self.open() as peer:
            for _ in range(3):
                self.assertEqual(peer.send("LOGIN", "incorrect")[0][1], "AUTH")
            self.assertEqual(peer.send("LOGIN", PASSWORD)[0][1], "LOCKED")
        self.stop()
        self.config.unlink()
        self.start()
        with self.open() as peer:
            self.assertEqual(peer.send("LOGIN", PASSWORD)[0][1], "DISABLED")

    def test_fragmented_and_combined_requests(self):
        with self.open() as peer:
            payload = "LOOKUP\tzh-en\t套接字\nSTATS\n".encode()
            peer.sock.sendall(payload[:15])
            time.sleep(0.03)
            peer.sock.sendall(payload[15:])
            self.assertEqual(peer.read(), ["OK", "LOOKUP", "1"])
            self.assertEqual(peer.read()[:4], ["ROW", "zh-en", "套接字", "socket"])
            self.assertEqual(peer.read()[:2], ["OK", "STATS"])

    def test_bad_input_and_frame_recovery(self):
        with self.open() as peer:
            self.assertEqual(peer.send("LOOKUP", "en-zh", "x" * 121)[0][1], "INPUT")
            peer.sock.sendall(b"LOOKUP\ten-zh\t\xff\n")
            self.assertEqual(peer.read()[:2], ["ERR", "INPUT"])
            peer.sock.sendall(b"x" * 8193 + b"\n")
            self.assertEqual(peer.read()[:2], ["ERR", "FRAME"])
        with self.open() as peer:
            self.assertEqual(peer.send("STATS")[0][1], "STATS")

    def test_concurrent_history_writes(self):
        def worker(_):
            with self.open() as peer:
                return all(peer.send("LOOKUP", "en-zh", "socket")[0][2] == "1"
                           for _ in range(8))
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            self.assertTrue(all(pool.map(worker, range(8))))
        with sqlite3.connect(self.db) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM history").fetchone()[0], 64)

    def test_capacity_releases_slots_and_shutdown(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            peers = [self.open() for _ in range(16)]
            try:
                with Peer(self.port) as surplus:
                    self.assertEqual(surplus.read()[:2], ["ERR", "BUSY"])
                peers.pop().__exit__()
                for _ in range(50):
                    with Peer(self.port) as peer:
                        result = peer.send("HELLO", PROFILE_B)[0]
                        if result[:2] == ["OK", "HELLO"]:
                            break
                    time.sleep(0.02)
                self.assertEqual(result[:2], ["OK", "HELLO"])
                out = pool.submit(self.stop).result(timeout=10)
                self.assertIn("STOPPED", out)
                self.assertEqual(peers[0].read(), [""])
            finally:
                for peer in peers:
                    peer.__exit__()

    def test_restart_preserves_edits_deletes_and_history(self):
        with self.open() as peer:
            peer.send("LOGIN", PASSWORD)
            peer.send("PUT", "en-zh", "thread", "改过的释义", "")
            peer.send("DELETE", "en-zh", "socket")
            peer.send("LOOKUP", "en-zh", "thread")
        self.stop()
        self.start()
        with self.open() as peer:
            self.assertEqual(peer.send("HISTORY", "10")[0][2], "1")
            self.assertEqual(peer.send("LOOKUP", "en-zh", "thread")[1][0][3], "改过的释义")
            self.assertEqual(peer.send("LOOKUP", "en-zh", "socket")[0][2], "0")

    def test_shell_batch_and_export(self):
        result = self.cli("batch", "en-zh", "data/batch-demo.txt")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("读取 4 个", result.stdout)
        self.assertIn("未找到", result.stdout)
        target = self.state / "history.tsv"
        result = self.cli("export", str(target))
        self.assertEqual(result.returncode, 0, result.stderr)
        content = target.read_text()
        self.assertEqual(len(content.splitlines()), 5)
        self.assertIn("\ten-zh\tsocket\t1", content)
        self.assertNotEqual(self.cli("export", str(target)).returncode, 0)
        self.assertEqual(target.read_text(), content)

    def test_shell_interactive_admin(self):
        output = self.cli(input=(
            f"/login\n{PASSWORD}\n/put\nnotebook\n笔记本\n\nnotebook\n"
            "/delete\nnotebook\ny\n/logout\n/quit\n"
        ))
        self.assertEqual(output.returncode, 0, output.stderr)
        for phrase in ("已登录", "已保存", "笔记本", "已删除 1 条", "已退出管理员"):
            self.assertIn(phrase, output.stdout)
