# -*- coding: utf-8 -*-
"""xlsx_lite 往返自测"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'server'))

from xlsx_lite import write_rows, read_rows  # noqa: E402

p = os.path.join(HERE, '_test.xlsx')
headers = ["序号", "单词", "音标", "中文释义", "上下文句子", "来源网站", "页面标题", "保存时间", "重复次数"]
rows = [
    [1, "apple", "/ˈæpl/", "n. 苹果", 'He said "an apple a day" & more.', "test.local", "测试 <页面>", "2026-11-25 10:00", 1],
    [2, "went", "/went/", "v. 去（go 的过去式）", "I went home.", "a.com", "T", "2026-11-25 10:01", 2],
]
write_rows(p, rows, headers=headers, widths=[6, 20, 18, 46, 52, 26, 34, 20, 10],
           wrap_cols=(3, 4, 6), bold_cols=(1,), center_cols=(0, 8))
back = read_rows(p)
data = back[1:]  # 去掉表头
print("写入数据行:", len(rows), " 读回总行(含表头):", len(back))
print("表头    :", back[0])
print("第1行   :", data[0])
print("第2行   :", data[1])

checks = {
    "表头一致": back[0] == headers,
    "单词正确": data[0][1] == 'apple',
    "数字成形": data[1][8] == '2',
    "引号&转义": '"an apple a day" & more.' in data[0][4],
    "尖括号转义": '<页面>' in data[0][6],
    "中文正常": data[0][3] == 'n. 苹果',
    "音标正常": data[0][2] == '/ˈæpl/',
    "行数正确": len(data) == len(rows),
}
for k, v in checks.items():
    print(("  OK  " if v else "  FAIL") + "  " + k)
print("文件大小:", os.path.getsize(p), "字节")
print("全部通过:", all(checks.values()))
