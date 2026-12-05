# -*- coding: utf-8 -*-
"""
隐私清理：把 git 历史里所有提交的作者/提交者改成一个中性身份。

本地仓库还没推送过，所以改写历史是安全的。保留：
  · 提交信息、文件内容、提交顺序、原始时间戳
只替换：
  · author / committer 的 name 与 email

    python tools/git_sanitize.py [--name 名字] [--email 邮箱] [--dry-run]
"""
from __future__ import annotations

import io
import os
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

NAME = "EdgeEnglish"
EMAIL = "edgeenglish@users.noreply.github.com"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

args = sys.argv[1:]
if "--name" in args:
    NAME = args[args.index("--name") + 1]
if "--email" in args:
    EMAIL = args[args.index("--email") + 1]
DRY = "--dry-run" in args


def git(*cmd, env=None, text_input=None):
    r = subprocess.run(["git", *cmd], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, input=text_input)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(cmd)} 失败: {r.stderr.strip()}")
    return r.stdout


# 1) 当前分支与全部提交
branch = git("rev-parse", "--abbrev-ref", "HEAD").strip()
commits = git("rev-list", "--reverse", "--topo-order", "HEAD").split()
print(f"分支: {branch}   提交数: {len(commits)}")

old_authors = set()
mapping: dict[str, str] = {}
new_head = None

for sha in commits:
    raw = git("cat-file", "commit", sha)
    header, _, message = raw.partition("\n\n")
    lines = header.splitlines()
    tree = next(l.split()[1] for l in lines if l.startswith("tree "))
    parents = [l.split()[1] for l in lines if l.startswith("parent ")]
    author_line = next(l for l in lines if l.startswith("author "))
    committer_line = next(l for l in lines if l.startswith("committer "))
    # 保留原始时间戳，只换名字与邮箱
    author_date = author_line.split("> ")[-1]
    committer_date = committer_line.split("> ")[-1]
    old_authors.add(author_line[len("author "):].split(">")[0] + ">")

    mapped_parents = [mapping.get(p, p) for p in parents]
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": NAME, "GIT_AUTHOR_EMAIL": EMAIL,
        "GIT_AUTHOR_DATE": author_date,
        "GIT_COMMITTER_NAME": NAME, "GIT_COMMITTER_EMAIL": EMAIL,
        "GIT_COMMITTER_DATE": committer_date,
    })
    if DRY:
        mapping[sha] = sha
        new_head = sha
        continue
    args_cmd = ["commit-tree", tree]
    for p in mapped_parents:
        args_cmd += ["-p", p]
    new_sha = git(*args_cmd, env=env, text_input=message).strip()
    mapping[sha] = new_sha
    new_head = new_sha

print("原作者信息:", *sorted(old_authors), sep="\n  ")
print(f"新身份: {NAME} <{EMAIL}>")

if DRY:
    print("\n[dry-run] 未做任何修改")
    sys.exit(0)

if not new_head:
    print("没有需要处理的提交")
    sys.exit(0)

# 2) 把分支指向新历史，并清理旧引用
git("update-ref", f"refs/heads/{branch}", new_head)
for sha in commits:
    subprocess.run(["git", "update-ref", "-d", f"refs/original/refs/heads/{branch}"],
                   capture_output=True)
git("reflog", "expire", "--expire=now", "--all")
subprocess.run(["git", "gc", "--prune=now", "--quiet"], capture_output=True)

# 3) 设仓库级身份，避免以后新提交又带上旧邮箱
git("config", "user.name", NAME)
git("config", "user.email", EMAIL)

print("\n✅ 历史已重写")
print(git("-c", "core.quotepath=false", "log", "--format=%h  %an <%ae>  %s"))
