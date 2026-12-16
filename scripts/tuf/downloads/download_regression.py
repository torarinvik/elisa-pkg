#!/usr/bin/env python3
"""Read a signed registry from an HTTPS server, also from servers that misbehave.

No elisapkg command can do this yet, so a small Elisa program stands in for one.
The server runs on this machine, with a certificate made for the test.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures import CODES, OPENSSL, ROOT, compile_probe
from registry_fixture import Registry, needs


PROBE = f'''include "{ROOT / "src/platform.elisa"}"
include "{ROOT / "src/cli/output.elisa"}"
include "{ROOT / "src/registry/tuf/client.elisa"}"
include "{ROOT / "src/registry/tuf/location.elisa"}"

# `read ADDRESS NAME LIMIT` prints what reading one file gave, then the file.
# `collect ADDRESS PACKAGE` refreshes a registry, then prints the outcome and
# how many release lists it read. `enroll ROOT` trusts a root.
def main(argument_count: i64, argument_vector: mutable void&) -> i64 can[Global{{Read,Write}}, Console.Write, Memory.Allocate, Abort.Panic, Unsafe.PointerCast]:
    can Global{{Read,Write}}:
        arguments: cstr&& = argument_vector.cast[cstr&&]
        registry: darray[u8] = ByteText::with_text([], "main")
        second: darray[u8] = ByteText::with_text([], arguments[2].cast[cstr])
        if argument_count == 3:
            root: mutable darray[u8] = []
            return 90 if not Platform::read_bounded_file(second, 1048576.usize(), &root)
            return TufStore::enroll(registry, root).i64()
        place: TufLocation::Place = get TufLocation::server(second) else return 80
        third: darray[u8] = ByteText::with_text([], arguments[3].cast[cstr])
        if argument_count == 5:
            content: mutable darray[u8] = []
            code: TufLocation::Code = TufLocation::read(place, third, ByteText::with_text([], arguments[4].cast[cstr]).count, &content)
            CliOutput::write_bytes(1, content)
            return code.i64()
        roots: mutable darray[Solver::Constraint] = []
        roots.push(Solver::Constraint{{package: third.clone(), requirement: ByteText::with_text([], "*")}})
        collection: mutable TufClient::Collection = TufClient::empty_collection()
        outcome: TufClient::Outcome = TufClient::collect(registry, place, TufClient::Origin.Registry, roots, &collection)
        CliOutput::write_bytes(1, ByteText::with_decimal([], outcome.code.u64()))
        CliOutput::write_ok(" ")
        CliOutput::write_bytes(1, ByteText::with_decimal([], outcome.refusal.u64()))
        CliOutput::write_ok(" ")
        CliOutput::write_bytes(1, outcome.file)
        CliOutput::write_ok(" ")
        CliOutput::write_bytes(1, ByteText::with_decimal([], collection.packages.count.u64()))
        0
'''

FOUND, ABSENT, UNREADABLE, NO_ADDRESS = 0, 1, 2, 80
GOOD, REFUSED, UNAVAILABLE = "0", "2", "3"


class Server(ThreadingHTTPServer):
    """Serves `folder`, except for the paths in `answers`."""

    daemon_threads = True

    def __init__(self, work: Path) -> None:
        self.folder, self.answers, self.asked = work / "empty", {}, []
        self.certificate = work / "certificate.pem"
        settings = work / "certificate.cnf"
        settings.write_text("[req]\ndistinguished_name=name\nx509_extensions=extensions\nprompt=no\n[name]\nCN=localhost\n[extensions]\nsubjectAltName=DNS:localhost\nbasicConstraints=critical,CA:TRUE\n", encoding="utf-8")
        subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-config", str(settings), "-keyout", str(work / "server.pem"), "-out", str(self.certificate)], check=True, capture_output=True, timeout=60)
        super().__init__(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.certificate, work / "server.pem")
        self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
        self.address = f"https://localhost:{self.server_port}"

    def handle_error(self, request: object, client_address: object) -> None:
        """Clients that hang up are part of the test."""


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, *arguments: object) -> None:
        pass

    def do_GET(self) -> None:
        self.server.asked.append(self.path)
        if self.path in self.server.answers:
            self.wfile.write(self.server.answers[self.path])
            return
        path = self.server.folder / self.path.lstrip("/")
        body = path.read_bytes() if path.is_file() else b"nothing here"
        self.wfile.write(b"HTTP/1.0 %s\r\nContent-Length: %d\r\n\r\n" % (b"200 OK" if path.is_file() else b"404 Not Found", len(body)) + body)


class Client:
    def __init__(self, work: Path, server: Server) -> None:
        self.probe, self.work, self.server = compile_probe(work, PROBE), work, server
        self.trust = work / "trust"
        self.trust.mkdir(mode=0o700)

    def run(self, *arguments: object, **environment: str) -> subprocess.CompletedProcess[bytes]:
        settings = {**os.environ, "ELISAPKG_TRUST_STATE": str(self.trust / "state"), "CURL_CA_BUNDLE": str(self.server.certificate), "no_proxy": "localhost", **environment}
        return subprocess.run([str(self.probe), *map(str, arguments)], env=settings, capture_output=True, timeout=120, check=False)

    def read(self, description: str, code: int, body: bytes, name: str, limit: int = 100, address: str | None = None, **environment: str) -> None:
        # A program argument is at most as long as its limit here.
        result = self.run("read", address or self.server.address, name, "x" * limit, **environment)
        assert (result.returncode, result.stdout) == (code, body), f"{description}: exit {result.returncode}: {result.stdout!r} {result.stderr!r}"

    def collect(self, description: str, code: str, refusal: str, file: str, packages: int, **environment: str) -> None:
        result = self.run("collect", self.server.address, "alpha", **environment)
        expected = f"{code} {CODES[refusal]} {file} {packages}"
        assert result.stdout.decode() == expected, f"{description}: expected {expected}, got {result.stdout!r} {result.stderr!r}"


def check_single_files(client: Client) -> None:
    server = client.server
    server.answers = {
        "/plain": b"HTTP/1.0 200 OK\r\nContent-Length: 5\r\n\r\nhello",
        "/empty": b"HTTP/1.0 200 OK\r\nContent-Length: 0\r\n\r\n",
        "/a/b-1.0.0.tar": b"HTTP/1.0 200 OK\r\n\r\npart",
        "/hints": b"HTTP/1.1 103 Early Hints\r\nLink: </x>\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhints",
        "/missing": b"HTTP/1.0 404 Not Found\r\nContent-Length: 4\r\n\r\ngone",
        "/gone": b"HTTP/1.0 410 Gone\r\nContent-Length: 4\r\n\r\ngone",
        "/broken": b"HTTP/1.0 500 Error\r\nContent-Length: 5\r\n\r\nwrong",
        "/forbidden": b"HTTP/1.0 403 Forbidden\r\nContent-Length: 5\r\n\r\nwrong",
        "/moved": b"HTTP/1.0 302 Found\r\nLocation: /plain\r\nContent-Length: 5\r\n\r\nmoved",
        "/lying": b"HTTP/1.0 404 Not Found\r\nX-Note: HTTP/1.0 200 OK\r\nContent-Length: 4\r\n\r\ngone",
        "/short": b"HTTP/1.0 200 OK\r\nContent-Length: 50\r\n\r\nhalf",
        "/nonsense": b"200 hello\r\n\r\n",
    }
    client.read("a file", FOUND, b"hello", "plain")
    client.read("a file in folders", FOUND, b"part", "a/b-1.0.0.tar")
    client.read("an empty file", FOUND, b"", "empty")
    client.read("an answer before the answer", FOUND, b"hints", "hints")
    client.read("no such file", ABSENT, b"", "missing")
    client.read("another status in a header", ABSENT, b"", "lying")
    for name in ("gone", "broken", "forbidden", "moved", "short", "nonsense"):
        client.read(f"a server that answers `{name}`", UNREADABLE, b"", name)
    client.read("exactly the limit", FOUND, b"hello", "plain", limit=5)
    client.read("over the limit", UNREADABLE, b"", "plain", limit=4)
    client.read("over the limit without a length", UNREADABLE, b"", "a/b-1.0.0.tar", limit=3)


def check_addresses(client: Client) -> None:
    server = client.server
    port = server.server_port
    for address in (f"http://localhost:{port}", f"https://user@localhost:{port}", f"https://localhost:{port}/", f"https://localhost:{port}/a?b", f"https://localhost:{port}/a#b", f"https://localhost:{port}/a/../b", f"https://localhost:{port}/{{a,b}}", "https://", "https:///plain", "file:///etc", str(client.work), "https://" + "a" * 2048):
        client.read(f"the address {address[:60]}", NO_ADDRESS, b"", "plain", address=address)
    for name in ("../plain", "plain?x", "plain#x", "pl%61in", "plain x", "{plain,empty}", ""):
        client.read(f"the name {name!r}", UNREADABLE, b"", name)
    assert "/plain?x" not in server.asked, "a refused name was asked for"


def check_transport(client: Client) -> None:
    client.read("a certificate that nobody vouches for", UNREADABLE, b"", "plain", CURL_CA_BUNDLE="/dev/null")
    client.read("a certificate for another name", UNREADABLE, b"", "plain", address=f"https://127.0.0.1:{client.server.server_port}")
    # Settings that would weaken the download are not read.
    home = client.work / "curl-home"
    home.mkdir()
    (home / ".curlrc").write_text("insecure\nlocation\n", encoding="utf-8")
    settings = {"CURL_HOME": str(home), "HOME": str(home)}
    client.read("a settings file that skips the certificate", UNREADABLE, b"", "plain", CURL_CA_BUNDLE="/dev/null", **settings)
    client.read("a settings file that follows redirects", UNREADABLE, b"", "moved", **settings)
    client.read("a host without curl", UNREADABLE, b"", "plain", PATH=str(home))


def check_registry(client: Client) -> None:
    server, registry = client.server, Registry(client.work)
    registry.extra = {role: {"expires": "2099-01-01T00:00:00Z"} for role in registry.signers}
    registry.packages = {"alpha": {"1.0.0": needs("beta", "^1.0.0")}, "beta": {"1.0.0": {}}}
    assert client.run("enroll", registry.trust("enrolled", root_only=True) / "root.json").returncode == 0, "could not enroll the root"
    server.answers, server.folder, server.asked = {}, registry.publish("served"), []
    client.collect("a registry on a server", GOOD, "WellFormed", "beta", 2)
    assert server.asked == ["/2.root.json", "/timestamp.json", "/1.snapshot.json", "/1.targets.json", "/1.package-alpha.json", "/1.package-beta.json"], server.asked

    # Only a clear 404 may end the search for newer roots. Otherwise a server
    # could hide that a key was replaced by answering with errors.
    error = b"HTTP/1.0 503 Busy\r\nContent-Length: 0\r\n\r\n"
    server.answers = {"/2.root.json": error}
    client.collect("a server that may hide a newer root", UNAVAILABLE, "WellFormed", "2.root.json", 0)
    server.answers = {"/timestamp.json": error}
    client.collect("a server without an answer for the timestamp", UNAVAILABLE, "WellFormed", "timestamp.json", 0)
    server.answers = {"/1.package-beta.json": b"HTTP/1.0 404 Not Found\r\nContent-Length: 0\r\n\r\n"}
    client.collect("a missing release list", REFUSED, "MissingMetadata", "1.package-beta.json", 0)

    # The server is not trusted: what it changes is noticed.
    listed = (server.folder / "1.package-alpha.json").read_bytes()
    server.answers = {"/1.package-alpha.json": b"HTTP/1.0 200 OK\r\n\r\n" + listed.replace(b"2099", b"2098")}
    result = client.run("collect", server.address, "alpha").stdout.decode().split()
    assert result[0] == REFUSED and result[2:] == ["1.package-alpha.json", "0"], f"a changed release list: {result}"
    server.answers = {}
    client.collect("the registry as it was", GOOD, "WellFormed", "beta", 2)


def main() -> int:
    if shutil.which("curl") is None:
        raise SystemExit("error: this test needs curl")
    (ROOT / "build").mkdir(exist_ok=True)
    # A trust folder below the shared /tmp is refused, so use the build folder.
    with tempfile.TemporaryDirectory(prefix="download-", dir=ROOT / "build") as directory:
        work = Path(directory).resolve()
        server = Server(work)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        client = Client(work, server)
        for check in (check_single_files, check_addresses, check_transport, check_registry):
            check(client)
        server.shutdown()
    print("registry download regression passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
