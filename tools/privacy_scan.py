# -*- coding: utf-8 -*-
"""
隐私体检：扫描将要上传的所有内容（工作区文件 + git 历史 blob + 图片元数据）。

特点：**代码里不写任何个人信息**。本机的用户名/邮箱在运行时从 git 配置读取，
所以这个脚本可以安全地公开。
"""
from __future__ import annotations

import glob
import io
import os
import re
import struct
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)


def git(*cmd, text_input=None) -> str:
    r = subprocess.run(["git", *cmd], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", input=text_input)
    return r.stdout if r.returncode == 0 else ""


# ---------- 规则：通用特征 + 运行时读取的本机身份 ----------
PATTERNS: dict[str, str] = {
    "Windows 用户目录绝对路径": r"[A-Za-z]:\\+Users\\+[^\s\"'<>|,)]+",
    "疑似本机盘符路径": r"\b[A-Za-z]:[\\/]{1,2}(?:AAA|Projects|Desktop|Documents|Users)\b",
    "QQ 邮箱": r"[0-9]{5,}@qq\.com",
    "邮箱地址": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "GitHub Token": r"gh[pousr]_[A-Za-z0-9]{20,}",
    "API Key": r"\bsk-[A-Za-z0-9]{20,}",
    "私钥": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
}

# 本机 git 身份：不写死，运行时从**全局**配置读取
# （仓库级 identity 是刻意设成的中性占位，不需要当成敏感词，否则会和项目名撞车）
for key in ("user.name", "user.email"):
    val = git("config", "--global", key).strip()
    if val and len(val) >= 3:
        PATTERNS[f"全局 git {key}"] = re.escape(val)

COMPILED = {k: re.compile(v, re.I) for k, v in PATTERNS.items()}

# 这些是允许出现在代码里的（程序正常读取系统目录）
ALLOW_SUBSTR = (
    "os.environ.get(\"APPDATA\")",
    "Anki2",
    "collection.media",
)

problems: list[tuple[str, str, str]] = []


def scan_text(label: str, text: str):
    for name, pat in COMPILED.items():
        for m in pat.finditer(text):
            hit = m.group(0)
            if any(a in hit for a in ALLOW_SUBSTR):
                continue
            # 公开的 noreply 邮箱不算隐私
            if "users.noreply.github.com" in hit:
                continue
            problems.append((label, name, hit[:48]))


print("=== 1) 扫描工作区被跟踪的文件 ===")
files = git("-c", "core.quotepath=false", "ls-files").splitlines()
for f in files:
    try:
        with open(f, "r", encoding="utf-8", errors="ignore") as fh:
            scan_text(f, fh.read())
    except (IsADirectoryError, FileNotFoundError, OSError):
        pass
print(f"    已扫描 {len(files)} 个文件")

print("=== 2) 扫描 git 历史里的所有 blob ===")
revs = git("rev-list", "--all").split()
seen: set[str] = set()
TEXT_EXT = (".py", ".js", ".mjs", ".json", ".md", ".html", ".ps1",
            ".bat", ".vbs", ".txt", ".css", ".yml", ".yaml", ".toml")
for rev in revs:
    for line in git("ls-tree", "-r", rev).splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        sha, path = parts[2], parts[3]
        if sha in seen or not path.endswith(TEXT_EXT):
            continue
        seen.add(sha)
        scan_text(f"{rev[:7]}:{path}", git("cat-file", "-p", sha))
print(f"    已扫描 {len(seen)} 个历史 blob")

print("=== 3) 扫描图片元数据 ===")
meta_found = False
for p in sorted(glob.glob("docs/screenshots/*.png")) + sorted(glob.glob("extension/icons/*.png")):
    with open(p, "rb") as f:
        data = f.read()
    i = 8
    while i < len(data) - 8:
        ln = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8].decode("ascii", "replace")
        if typ in ("tEXt", "iTXt", "zTXt", "eXIf"):
            meta_found = True
            print(f"    {os.path.basename(p)}: {typ}")
            scan_text(p, data[i + 8:i + 8 + min(ln, 200)].decode("latin-1", "replace"))
        i += 12 + ln
if not meta_found:
    print("    所有 PNG 均无文本/EXIF 元数据")

print("=== 4) .gitignore 是否挡住了运行时数据 ===")
must_ignore = ["server/vendor", "server/data/ecdict.db", "data/ecdict.csv",
               "词汇本.xlsx", "anki/cards.jsonl", "logs/desktop.log", "prompt.txt"]
for path in must_ignore:
    r = subprocess.run(["git", "check-ignore", "-q", path], capture_output=True)
    print(f"    {'✅ 已忽略' if r.returncode == 0 else '❌ 未忽略'}  {path}")

print("=== 5) 提交作者信息 ===")
idents = sorted({line.strip() for line in git("log", "--all", "--format=%an <%ae>|%cn <%ce>")
                 .splitlines() if line.strip()})
for ident in idents:
    print(f"    {ident}")
    for part in ident.split("|"):
        email = re.search(r"<([^>]+)>", part)
        if email and not email.group(1).endswith("@users.noreply.github.com"):
            problems.append(("提交历史", "作者邮箱非中性", email.group(1)))

print("\n=== 结论 ===")
if problems:
    print(f"❌ 发现 {len(problems)} 处隐私风险：")
    for label, name, hit in problems[:20]:
        print(f"   [{name}] {label} → {hit}")
    sys.exit(2)
print("✅ 未发现个人路径 / 用户名 / 私人邮箱 / 凭据，作者信息为中性身份")
