"""Wi-Fi Link Monitor: TCP download and UDP echo measurements over IPv4."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import socket
import socketserver
import statistics
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

REQUEST = b"WLM1"
FILE_SIZE = 8 * 1024 * 1024
PROBE = struct.Struct("!8sI")
PROBE_COUNT = 40
INTERVAL = 0.05
GRACE = 1.0


def receive_exact(conn, size):
    data = bytearray()
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            raise ConnectionError("TCP stream ended before the expected bytes arrived.")
        data.extend(chunk)
    return data


class DownloadHandler(socketserver.BaseRequestHandler):
    def handle(self):
        conn = self.request
        conn.settimeout(5)
        try:
            if receive_exact(conn, len(REQUEST)) == REQUEST:
                conn.sendall(self.server.digest)
                conn.sendall(self.server.payload)
        except OSError:
            # Interrupted transfers do not stop the receiver.
            return


class EchoHandler(socketserver.BaseRequestHandler):
    def handle(self):
        data, sock = self.request
        if len(data) == PROBE.size:
            sock.sendto(data, self.client_address)


def make_receiver(bind, port):
    tcp = socketserver.TCPServer((bind, port), DownloadHandler)
    try:
        udp = socketserver.UDPServer(tcp.server_address, EchoHandler)
        tcp.payload = os.urandom(FILE_SIZE)
        tcp.digest = hashlib.sha256(tcp.payload).digest()
    except BaseException:
        tcp.server_close()
        raise
    return tcp, udp


def measure_tcp(peer):
    with socket.create_connection(peer, timeout=5) as conn:
        conn.sendall(REQUEST)
        expected = receive_exact(conn, 32)
        start = time.monotonic()
        remaining = FILE_SIZE
        digest = hashlib.sha256()
        while remaining:
            chunk = conn.recv(min(remaining, 65536))
            if not chunk:
                raise ConnectionError("TCP download was incomplete.")
            remaining -= len(chunk)
            digest.update(chunk)
        elapsed = time.monotonic() - start
    return {"bytes": FILE_SIZE, "mbps": FILE_SIZE * 8 / elapsed / 1e6,
            "sha256": digest.hexdigest(), "verified": digest.digest() == expected}


def measure_udp(peer, simulate=False):
    token = os.urandom(8)
    sent = {}
    replies = {}
    skipped = []
    sequence = 1
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as conn:
        conn.connect(peer)
        start = time.monotonic()
        deadline = start + (PROBE_COUNT - 1) * INTERVAL + GRACE
        while (now := time.monotonic()) < deadline:
            if sequence <= PROBE_COUNT and now >= start + (sequence - 1) * INTERVAL:
                if simulate and sequence % 5 == 0:
                    skipped.append(sequence)
                else:
                    sent[sequence] = now
                    conn.send(PROBE.pack(token, sequence))
                sequence += 1
            next_send = start + (sequence - 1) * INTERVAL if sequence <= PROBE_COUNT else deadline
            ready, _, _ = select.select([conn], [], [], max(0, next_send - time.monotonic()))
            if ready:
                packet = conn.recv(65535)
                if len(packet) == PROBE.size:
                    reply_token, number = PROBE.unpack(packet)
                    if reply_token == token and number in sent and number not in replies:
                        replies[number] = (time.monotonic() - sent[number]) * 1000

    samples = [replies[number] for number in sorted(replies)]
    changes = [abs(b - a) for a, b in zip(samples, samples[1:])]
    return {
        "sent": len(sent), "received": len(replies),
        "loss_percent": 100 * (len(sent) - len(replies)) / len(sent),
        "median_rtt_ms": statistics.median(samples) if samples else None,
        "rtt_variation_ms": statistics.mean(changes) if changes else None,
        "probes": [
            {"sequence": number, "rtt_ms": replies.get(number),
             "status": "simulated" if number in skipped else "received" if number in replies else "missing"}
            for number in range(1, PROBE_COUNT + 1)
        ],
    }


def dashboard(peer, port):
    page = Path(__file__).with_name("dashboard.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def respond(self, data, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def get_origin(self):
            return f"http://127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            self.respond(page, "text/html; charset=utf-8")

        def do_POST(self):
            if self.path not in ("/measure", "/simulate"):
                self.send_error(404)
                return
            if self.headers.get("Origin") != self.get_origin():
                self.send_error(403)
                return
            result = {"peer": f"{peer[0]}:{peer[1]}", "simulated": self.path == "/simulate"}
            for name, measure in [
                ("udp", lambda: measure_udp(peer, result["simulated"])),
                ("tcp", lambda: measure_tcp(peer)),
            ]:
                try:
                    result[name] = measure()
                except OSError as error:
                    result[name] = {"error": str(error)}
            self.respond(json.dumps(result).encode(), "application/json")

    with HTTPServer(("127.0.0.1", port), Handler) as web:
        print(f"Open http://127.0.0.1:{web.server_port}", flush=True)
        web.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    receiver = sub.add_parser("receiver")
    receiver.add_argument("--bind", default="127.0.0.1", help="IPv4 interface to listen on")
    receiver.add_argument("--port", type=int, default=5010)
    client = sub.add_parser("dashboard")
    client.add_argument("host", help="IPv4 address of the receiver")
    client.add_argument("--port", type=int, default=5010)
    client.add_argument("--web-port", type=int, default=8080)
    demo = sub.add_parser("demo")
    demo.add_argument("--web-port", type=int, default=8080)
    args = parser.parse_args()

    if args.command == "dashboard":
        dashboard((args.host, args.port), args.web_port)
        return

    bind, port = (args.bind, args.port) if args.command == "receiver" else ("127.0.0.1", 0)
    tcp, udp = make_receiver(bind, port)
    with tcp, udp:
        for service in (tcp, udp):
            threading.Thread(target=service.serve_forever, daemon=True).start()
        try:
            if args.command == "demo":
                dashboard(tcp.server_address, args.web_port)
            else:
                print(f"TCP and UDP listening on {tcp.server_address[0]}:{tcp.server_address[1]}", flush=True)
                threading.Event().wait()
        finally:
            tcp.shutdown()
            udp.shutdown()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
