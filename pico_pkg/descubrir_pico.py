#!/usr/bin/env python3
"""Busca la Pico en la LAN probando /api/health en el puerto 80."""
import argparse
import concurrent.futures
import ipaddress
import socket
import sys


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "192.168.1.2"
    finally:
        s.close()


def probe(ip, port, timeout):
    try:
        s = socket.create_connection((str(ip), port), timeout=timeout)
    except OSError:
        return None
    chunks = []
    total = 0
    try:
        s.sendall(b"GET /api/health HTTP/1.0\r\nHost: pico\r\n\r\n")
        while total < 2048:
            try:
                chunk = s.recv(512)
            except OSError:
                break
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    finally:
        s.close()
    data = b"".join(chunks)
    if b'"free_bytes"' in data or b'"videos"' in data:
        return str(ip)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=80)
    ap.add_argument("--timeout", type=float, default=1.0)
    args = ap.parse_args()

    candidates = ["192.168.4.1"]  # modo AP de la Pico
    ip = local_ip()
    net = ipaddress.ip_network(ip + "/24", strict=False)
    candidates += [str(h) for h in net.hosts() if str(h) != ip]

    found = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        futures = {pool.submit(probe, c, args.port, args.timeout): c for c in candidates}
        for fut in concurrent.futures.as_completed(futures):
            r = fut.result()
            if r:
                found.append(r)

    if not found:
        print("No se encontró la Pico. Comprueba que está encendida y en la red.", file=sys.stderr)
        return 1
    for f in sorted(found):
        print(f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
