#!/usr/bin/env python
"""在已登录的 PyPI 会话中打开邮箱验证链接。

用法：python verify_pypi_email.py "<完整验证链接>"
"""
import sys
import urllib.parse

VERIFY_PREFIX = "https://pypi.org/account/verify-email/"


def normalize(link: str) -> str:
    link = link.strip().strip("<>\"'")
    if link.startswith("www."):
        link = "https://" + link[len("www."):]
    if not link.startswith("http"):
        link = "https://" + link
    return link


def main():
    if len(sys.argv) < 2:
        print("用法: python verify_pypi_email.py '<验证链接>'", file=sys.stderr)
        return 2
    link = normalize(sys.argv[1])
    if "verify-email" not in link:
        print("这不像 PyPI 验证链接（缺少 verify-email）:", link, file=sys.stderr)
        return 2
    parsed = urllib.parse.urlparse(link)
    query = urllib.parse.parse_qs(parsed.query)
    if "token" not in query:
        print("链接里没有 token 参数:", link, file=sys.stderr)
        return 2
    print("验证链接格式正确")
    print(f"token 长度: {len(query['token'][0])}")
    print()
    print("接下来在已登录 PyPI 的浏览器会话中打开该链接：")
    print(link)
    return 0


if __name__ == "__main__":
    sys.exit(main())
