# -*- coding: utf-8 -*-
"""
绕过 DNS 污染推送 GitHub。

背景：本机把 github.com 解析到了错误 IP（连不上），但 GitHub 的真实 IP
是通的。这里起一个本地 HTTP CONNECT 代理，把 github.com 的流量转给真实 IP，
其余域名照常走系统 DNS。**TLS 仍是端到端**，证书照常校验，不改系统 hosts。

    python tools/github_push_via_proxy.py --args "push" "--force" "origin" "main"
    python tools/github_push_via_proxy.py --test        # 只测连通性
"""
from __future__ import annotations

import io
import os
import select
import socket
import subprocess
import sys
import threading

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LISTEN = ("127.0.0.1", 8899)
# GitHub 官方 IP 段（实测均可达）
GOOD_IPS = [
    "20.205.243.166", "20.27.177.113", "20.200.245.247",
    "140.82.113.3", "140.82.112.3", "140.82.114.3", "140.82.116.3",
]
OVERRIDE_HOSTS = {"github.com", "www.github.com", "codeload.github.com",
                  "objects.githubusercontent.com", "github-releases.githubusercontent.com"}

_stop = threading.Event()


def _relay(a: socket.socket, b: socket.socket):
    socks = [a, b]
    try:
        while not _stop.is_set():
            r, _, x = select.select(socks, [], socks, 0.5)
            if x:
                break
            for s in r:
                other = b if s is a else a
                data = s.recv(65536)
                if not data:
                    return
                other.sendall(data)
    except OSError:
        pass
    finally:
        for s in socks:
            try:
                s.close()
            except OSError:
                pass


def _connect_upstream(host: str, port: int):
    if host in OVERRIDE_HOSTS:
        for ip in GOOD_IPS:
            try:
                return socket.create_connection((ip, port), timeout=6)
            except OSError:
                continue
        return None
    try:
        return socket.create_connection((host, port), timeout=10)
    except OSError:
        return None


def _handle(client: socket.socket):
    try:
        client.settimeout(20)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = client.recv(8192)
            if not chunk:
                client.close()
                return
            data += chunk
            if len(data) > 65536:
                break
        head = data.split(b"\r\n\r\n")[0].decode("latin-1", "replace")
        first = head.split("\r\n")[0]
        parts = first.split()
        if len(parts) < 2 or parts[0].upper() != "CONNECT":
            client.sendall(b"HTTP/1.1 405 Only CONNECT supported\r\n\r\n")
            client.close()
            return
        target = parts[1]
        host, _, port_s = target.partition(":")
        port = int(port_s or 443)
        upstream = _connect_upstream(host, port)
        if upstream is None:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            client.close()
            return
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        client.settimeout(None)
        upstream.settimeout(None)
        threading.Thread(target=_relay, args=(client, upstream), daemon=True).start()
    except OSError:
        try:
            client.close()
        except OSError:
            pass


def start_proxy():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(LISTEN)
    srv.listen(64)

    def loop():
        while not _stop.is_set():
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=_handle, args=(conn,), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return srv


def test() -> int:
    print("测试 github.com 的真实 IP...")
    ok = []
    for ip in GOOD_IPS:
        s = socket.socket()
        s.settimeout(4)
        try:
            s.connect((ip, 443))
            ok.append(ip)
            print(f"  ✅ {ip}")
        except OSError:
            print(f"  ❌ {ip}")
        finally:
            s.close()
    print(f"可用 {len(ok)}/{len(GOOD_IPS)}")
    return 0 if ok else 1


def main() -> int:
    args = sys.argv[1:]
    if "--test" in args:
        return test()

    if "--args" in args:
        idx = args.index("--args")
        git_args = args[idx + 1:]
    else:
        git_args = args or ["push", "origin", "main"]

    print(f"[proxy] 启动本地代理 {LISTEN[0]}:{LISTEN[1]}（github.com → 真实 IP）")
    srv = start_proxy()
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["HTTPS_PROXY"] = f"http://{LISTEN[0]}:{LISTEN[1]}"
    env["HTTP_PROXY"] = f"http://{LISTEN[0]}:{LISTEN[1]}"
    env["NO_PROXY"] = "127.0.0.1,localhost"

    cmd = ["git", *git_args]
    print(f"[git] {' '.join(cmd)}")
    try:
        proc = subprocess.run(cmd, cwd=ROOT, env=env, text=True,
                              encoding="utf-8", errors="replace",
                              capture_output=True, timeout=600)
        out = (proc.stdout or "") + (proc.stderr or "")
        for line in out.splitlines():
            print("   " + line)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        print("   [超时] 推送超过 10 分钟未完成")
        code = 124
    finally:
        _stop.set()
        try:
            srv.close()
        except OSError:
            pass
    print(f"\n[结果] git 退出码 = {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
