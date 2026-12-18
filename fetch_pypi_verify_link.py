#!/usr/bin/env python
"""从 QQ 邮箱读取 PyPI 验证邮件，提取验证链接。

用法：python fetch_pypi_verify_link.py <IMAP授权码>
"""
import email
import imaplib
import re
import socket
import ssl
import sys
from email.header import decode_header

USER = "38222540@qq.com"
HOST = "imap.qq.com"
PORT = 993


def decode_mime_header(raw):
    if not raw:
        return ""
    parts = []
    for chunk, charset in decode_header(raw):
        if isinstance(chunk, bytes):
            try:
                parts.append(chunk.decode(charset or "utf-8", errors="replace"))
            except LookupError:
                parts.append(chunk.decode("utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts)


def main():
    if len(sys.argv) < 2:
        print("用法: python fetch_pypi_verify_link.py <IMAP授权码>", file=sys.stderr)
        return 2
    auth_code = sys.argv[1].strip()

    ctx = ssl.create_default_context()
    try:
        sock = socket.create_connection((HOST, PORT), timeout=20)
    except OSError as exc:
        print(f"连接 {HOST}:{PORT} 失败: {exc}", file=sys.stderr)
        return 1
    conn = ctx.wrap_socket(sock, server_hostname=HOST)
    conn.recv(300)

    try:
        conn.sendall(f'a1 LOGIN "{USER}" "{auth_code}"\r\n'.encode())
        resp = conn.recv(400).decode(errors="replace")
        if "LOGIN completed" not in resp:
            print("登录失败:", resp.strip()[:200], file=sys.stderr)
            return 1

        found = []
        for mailbox in ("INBOX", "Junk", "Trash"):
            conn.sendall(f'a2 LIST {mailbox}\r\n'.encode())
            listing = conn.recv(400).decode(errors="replace")
            if mailbox not in listing:
                continue

            conn.sendall(f'a3 SELECT {mailbox}\r\n'.encode())
            conn.recv(400)

            conn.sendall(b'a4 SEARCH SUBJECT "Email verification"\r\n')
            data = b""
            while True:
                chunk = conn.recv(4096)
                data += chunk
                if b")" in data or b"\r\n" in data and data.endswith(b"\r\n"):
                    break

            ids = re.findall(rb"(\d+)", data.split(b"SEARCH", 1)[-1])
            num_ids = [i.decode() for i in ids]
            if not num_ids:
                continue

            for num in num_ids[-3:]:
                conn.sendall(f'a5 FETCH {num} (RFC822)\r\n'.encode())
                raw = b""
                while True:
                    chunk = conn.recv(8192)
                    raw += chunk
                    if b")" in raw[-20:] and raw.endswith(b")\r\n"):
                        break
                    if b"\r\n)" in raw[-10:]:
                        break

                body = raw.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in raw else raw
                msg = email.message_from_bytes(body)
                subject = decode_mime_header(msg.get("Subject", ""))
                if "verification" not in subject.lower():
                    continue

                for part in msg.walk() if msg.is_multipart() else [msg]:
                    ctype = part.get_content_type()
                    if ctype not in ("text/plain", "text/html"):
                        continue
                    payload = part.get_payload(decode=True)
                    if not payload:
                        continue
                    text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    for m in re.finditer(r"https://pypi\.org/account/verify-email/\?token=[A-Za-z0-9._~%-]+", text):
                        found.append((subject, m.group(0)))

        print(f"找到 {len(found)} 个验证链接")
        for subject, link in found:
            print(f"主题: {subject}")
            print(f"链接: {link}")
            print()
        return 0 if found else 1
    finally:
        try:
            conn.sendall(b"a0 LOGOUT\r\n")
            conn.close()
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
