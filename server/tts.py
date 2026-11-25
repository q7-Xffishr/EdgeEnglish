# -*- coding: utf-8 -*-
"""
发音生成：用 Windows 自带的 System.Speech 把英文单词离线合成 WAV。

不联网、不需要 pip 装任何东西。默认用 Microsoft Zira（en-US 女声）。

    from tts import ensure_audio
    name = ensure_audio('apple', 'anki/media')      # -> 'apple.wav'
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

SAFE_RE = re.compile(r"[^A-Za-z0-9_\-]+")


def safe_name(word: str) -> str:
    """把单词变成安全的文件名（去掉引号、空格、重音符号等）。"""
    s = (word or "").strip().lower()
    s = s.replace("'", "").replace("’", "")
    s = SAFE_RE.sub("-", s).strip("-")
    return s or "word"


def audio_path(word: str, out_dir: str) -> str:
    return os.path.join(out_dir, safe_name(word) + ".wav")


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _run_powershell(script: str, timeout: int = 90) -> tuple[int, str]:
    with tempfile.NamedTemporaryFile(
        "w", suffix=".ps1", delete=False, encoding="utf-8-sig"
    ) as f:
        f.write(script)
        path = f.name
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path],
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        out = (proc.stdout or b"").decode("utf-8", "replace")
        err = (proc.stderr or b"").decode("utf-8", "replace")
        return proc.returncode, (out + "\n" + err).strip()
    except subprocess.TimeoutExpired:
        return -1, "生成发音超时"
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def list_voices() -> list[str]:
    script = (
        "Add-Type -AssemblyName System.Speech\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture }\n"
        "$s.Dispose()\n"
    )
    code, out = _run_powershell(script, timeout=40)
    voices = []
    for line in out.splitlines():
        line = line.strip()
        if "|" in line and not line.startswith("At line"):
            voices.append(line)
    return voices


def pick_english_voice(preferred: str = "") -> str:
    """挑一个英文声音；preferred 有效就用它。"""
    voices = list_voices()
    names = [v.split("|")[0].strip() for v in voices]
    if preferred and preferred in names:
        return preferred
    for v in voices:
        name, _, culture = v.partition("|")
        if culture.strip().lower().startswith("en-us"):
            return name.strip()
    for v in voices:
        name, _, culture = v.partition("|")
        if culture.strip().lower().startswith("en"):
            return name.strip()
    return preferred or ""


def ensure_audio_batch(
    items: list[tuple[str, str]],
    out_dir: str,
    voice: str = "",
    rate: int = 0,
    force: bool = False,
) -> dict[str, str | None]:
    """
    items: [(word, 要朗读的文本), ...]
    返回 {word: 文件名 或 None}
    已存在且非空的文件默认跳过（force=True 强制重新生成）。
    """
    os.makedirs(out_dir, exist_ok=True)
    result: dict[str, str | None] = {}
    todo: list[tuple[str, str, str]] = []

    for word, text in items:
        path = audio_path(word, out_dir)
        name = os.path.basename(path)
        if not force and os.path.exists(path) and os.path.getsize(path) > 2000:
            result[word] = name
            continue
        todo.append((word, text or word, path))

    if not todo:
        return result

    voice = pick_english_voice(voice)

    entries = []
    for word, text, path in todo:
        entries.append(
            "@{w=%s; t=%s; o=%s}" % (_ps_quote(word), _ps_quote(text), _ps_quote(path))
        )

    script = f"""$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName System.Speech
$items = @(
{chr(10).join('  ' + e for e in entries)}
)
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ({_ps_quote(voice)} -ne '') {{
  try {{ $s.SelectVoice({_ps_quote(voice)}) }} catch {{ }}
}}
$s.Rate = {int(rate)}
foreach ($it in $items) {{
  try {{
    $s.SetOutputToWaveFile($it.o)
    $s.Speak($it.t)
    $s.SetOutputToNull()
    Write-Output ('OK ' + $it.w)
  }} catch {{
    Write-Output ('FAIL ' + $it.w + ' :: ' + $_.Exception.Message)
  }}
}}
$s.Dispose()
Write-Output 'DONE'
"""
    code, out = _run_powershell(script, timeout=max(90, 20 * len(todo)))
    ok_words = set()
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("OK "):
            ok_words.add(line[3:].strip())

    for word, _text, path in todo:
        if os.path.exists(path) and os.path.getsize(path) > 2000:
            result[word] = os.path.basename(path)
        else:
            result[word] = None
    return result


def ensure_audio(word: str, out_dir: str, voice: str = "", rate: int = 0) -> str | None:
    return ensure_audio_batch([(word, word)], out_dir, voice, rate).get(word)


if __name__ == "__main__":
    # 自测：python server/tts.py apple banana
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "anki", "media")
    words = sys.argv[1:] or ["apple", "postpone", "serendipity"]
    print("可用声音：")
    for v in list_voices():
        print("   ", v)
    print("选中声音：", pick_english_voice())
    res = ensure_audio_batch([(w, w) for w in words], out, force=True)
    for w, n in res.items():
        p = audio_path(w, out)
        size = os.path.getsize(p) if os.path.exists(p) else 0
        print(f"  {w:16} -> {n or '失败'}  {size} 字节")
