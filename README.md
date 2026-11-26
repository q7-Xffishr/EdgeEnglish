# EdgeEnglish 划词词典

> 双击英文单词秒出释义，划选句子出中文讲解，一键存进 Excel，并自动生成**带发音的 Anki 卡片**。
> 词库、AI、发音全部跑在你自己电脑上 —— **不联网、不上传、不花钱**。

一个 Edge 浏览器扩展 + 一个 Python 本地服务。
离线查词用 [ECDICT](https://github.com/skywind3000/ECDICT)（77 万词），
AI 讲解用你本机的 [Ollama](https://ollama.com/)，卡片推进 [Anki](https://apps.ankiweb.net/)（通过 [AnkiConnect](https://ankiweb.net/shared/info/2055492159)）。

---

## 特性

| | |
|---|---|
| 🔍 **双击查词** | 英文单词上方浮出半透明圆角释义框：音标 + 词性释义 + 英文释义 + 词形变化；`went → go`、`apples → apple` 这类变形自动还原 |
| 📖 **划句讲解** | 鼠标拖选一段英文，出中文译文 + 主干结构 + 重点词汇 + 用法语气（本地模型生成） |
| 📊 **存进 Excel** | 一键保存到 `词汇本.xlsx`，自动表头 / 冻结首行 / 筛选；同一个词只累加「重复次数」，不占新行 |
| 🎴 **自动生成 Anki 卡片** | 牌组与卡片类型自动创建；正面单词+音标+发音，背面中英释义+例句（目标词高亮）+例句译文+AI 记忆技巧 |
| 🔊 **卡片带发音** | 用 Windows 系统英文语音离线合成 22kHz WAV，写进 Anki 媒体库，点一下就读 |
| 🎧 **离线词库** | ECDICT 完整版转 SQLite，77 万词毫秒级查询，查不到的词自动转 AI |
| 🌐 **任意网站可用** | 默认所有网站生效；可一键关掉当前网站，或切换成「只在指定网站」白名单模式 |
| 💾 **Anki 没开也不丢** | 卡片先落在本地 `anki/` 目录，Anki 打开后「一键补同步」即可 |
| 🖥️ **桌面词典小窗** | 常驻置顶的中英双向翻译小窗，`Ctrl+Alt+E` 随时唤起；不装浏览器也能查词、存词、做卡 |
| 🔄 **中 → 英反查** | 词库反查给候选词（9.4 万中文词条），整句走本地模型；和英→中同一套视觉与保存链路 |

## 两种用法

### 1. 浏览器里划词（Edge 扩展）

双击英文单词 → 释义浮在单词上方；拖选句子 → 中文讲解。适合读网页、看文档时随手查。

### 2. 桌面常驻小窗（不看浏览器也能用）

无边框、半透明、**始终置顶**的中英双向翻译窗，输入中文出英文、输入英文出中文，
查到满意的词一键存进同一个生词本、同一个 Anki 牌组。

`Ctrl+Alt+E` 在任何程序里都能把它唤到最前；点 ✕ 收进系统托盘不退出。

## 截图

| 双击查词 | 划句讲解 |
|---|---|
| ![查词](docs/screenshots/word-popup.png) | ![句子讲解](docs/screenshots/sentence-explain.png) |

| 扩展弹窗（含 Anki 面板） | 设置页（含 Anki 设置） |
|---|---|
| ![弹窗](docs/screenshots/popup.png) | ![设置](docs/screenshots/options.png) |

| 桌面窗：英 → 中 | 桌面窗：中 → 英 | 桌面窗：整句讲解 |
|---|---|---|
| ![桌面英中](docs/screenshots/desktop-en-zh.png) | ![桌面中英](docs/screenshots/desktop-cn-en.png) | ![桌面句子](docs/screenshots/desktop-sentence.png) |

## 工作原理

```
   Edge 浏览器                         你的电脑（全部本地）
┌──────────────────┐      ┌──────────────────────────────────────┐
│  content.js      │      │  Python 本地服务  127.0.0.1:8766     │
│  双击/划选/悬浮框 │ ───▶ │  ├─ 查词    ECDICT SQLite (77 万词)  │
│  （Shadow DOM）   │      │  ├─ 中→英   cn_index.db (9.4 万条)   │
└──────────────────┘      │  ├─ 讲解    Ollama qwen2.5:7b        │
                          │  ├─ 保存    xlsx_lite → 词汇本.xlsx  │
┌──────────────────┐      │  └─ 卡片    tts.py → wav             │
│  桌面词典小窗     │ ───▶ │             anki_cards.py            │
│  Qt 无边框置顶    │      └───────────────┬──────────────────────┘
└──────────────────┘                      │ AnkiConnect (8765)
                                          ▼
                          ┌──────────────────────────────┐
                          │  Anki 牌组 EdgeEnglish        │
                          │  └─ 卡片含 [sound:word.wav]  │
                          └──────────────────────────────┘
```

> 端口说明：**8765 留给 AnkiConnect**（它固定用这个端口），本项目自己的服务用 **8766**。

## 目录结构

```
EdgeEnglish/
├─ extension/              Edge 扩展本体（加载这个文件夹）
│  ├─ manifest.json        MV3 清单
│  ├─ content.js           双击查词 / 划句讲解 / 悬浮框
│  ├─ background.js        转发请求、站点开关、右键菜单
│  ├─ popup.html/js        工具栏弹窗
│  └─ options.html/js      设置页
├─ desktop/                桌面词典小窗（Qt）
│  └─ main.py              无边框置顶窗 + 托盘 + 全局热键
├─ server/                 本地服务
│  ├─ server.py            接口：查词 / 翻译 / AI / 保存 / Anki 流水线
│  ├─ translate.py         中英双向翻译核心逻辑
│  ├─ anki_cards.py        AnkiConnect 客户端 + 卡片渲染
│  ├─ tts.py               系统语音 → WAV 发音
│  ├─ xlsx_lite.py         纯标准库读写 xlsx（不依赖 openpyxl）
│  ├─ config.json          配置
│  └─ data/                词库（需自行构建，不入库）
├─ anki/                   卡片数据（cards.jsonl / media / 导入文件）
├─ tools/                  构建与测试脚本
├─ 桌面词典.vbs            启动桌面小窗（无窗口）
└─ 词汇本.xlsx             生词本（运行后自动生成）
```

## 快速开始

**环境要求**：Windows 10/11 · Python 3.10+ · Node.js 18+ · [Ollama](https://ollama.com/) · [Anki](https://apps.ankiweb.net/) · Microsoft Edge

### 1. 拉代码并装依赖

```bash
git clone <你的仓库地址>
cd EdgeEnglish
ollama pull qwen2.5:7b        # 中文讲解效果最好的小模型
```

### 2. 构建离线词库（只需一次）

```bash
node tools/download_ecdict.mjs   # 下载 ECDICT 词表（约 63 MB）
python tools/build_dict.py       # 英→中词库（约 110 MB，含 6.9 万条变形索引）
python tools/build_cn_index.py   # 中→英反查索引（约 7 MB，9.4 万中文词条）
```

> 词库文件不进 Git，所以克隆后必须自己跑这几步。

### 3. 启动本地服务

| 方式 | 操作 |
|---|---|
| 推荐 | 双击 `后台静默启动.vbs`（无窗口） |
| 看日志 | 双击 `启动 EdgeEnglish.bat` |
| 开机自启 | 双击 `设为开机启动.bat` |
| 停止 | 双击 `停止服务.bat` |

### 4. 装 AnkiConnect（要 Anki 功能就需要）

Anki → **工具 → 插件 → 获取插件** → 输入 `2055492159` → 确定 → 重启 Anki。

用的时候 Anki 要开着；没开也不会丢数据（见下）。

### 5. 装桌面词典（可选，想用桌面小窗就装）

只需要 Qt 运行库（约 200 MB，装进项目自带的 `server/vendor`，不污染系统 Python）：

```bash
python -m pip install --target server/vendor -i https://pypi.tuna.tsinghua.edu.cn/simple PySide6-Essentials
```

然后双击 `桌面词典.vbs`（或运行 `创建桌面快捷方式.bat` 把图标放到桌面）。


### 5. 加载扩展

1. Edge 打开 `edge://extensions/`
2. 打开左下角 **开发人员模式**
3. 点 **加载解压缩的扩展** → 选择 `extension` 文件夹
4. 把蓝色 **E** 图标固定到工具栏

之后随便开个英文网页，双击单词试试。

## 配置

改 `server/config.json`，重启服务生效：

```json
{
  "port": 8766,
  "model": "qwen2.5:7b",          // 换成 ollama list 里任意模型
  "anki": {
    "enabled": true,              // 关掉则只存 Excel，不推 Anki
    "deck": "EdgeEnglish",        // 牌组名
    "model": "EdgeEnglish 单词",   // 卡片类型名
    "voice": "Microsoft Zira Desktop"
  }
}
```

牌组名、卡片类型名、发音声音也可以在**设置页**里直接改，会自动写回配置。

## 桌面词典怎么用

| 操作 | 效果 |
|---|---|
| 双击桌面 `EdgeEnglish 桌面词典` | 打开小窗（已在运行就直接唤到最前，不会开第二个） |
| `Ctrl+Alt+E` | 任何程序里都能把它唤到最前并聚焦输入框 |
| 输入中文 / 英文 + 回车 | 自动判断方向：中文出英文候选，英文出音标释义 |
| 点右边的候选词 | 跳去查这个英文词的中文释义 |
| `⭐ 保存单词` | 写进同一个 `词汇本.xlsx`，并自动做 Anki 卡片 |
| `🤖 AI` | 让本地模型给更地道的英译 / 更详细的单词讲解 |
| `🔊` | 用系统语音朗读 |
| `Esc` 或点 `✕` | 收进系统托盘（不退出）；托盘图标点一下再弹出 |
| 拖动窗口任意位置 | 移动位置，下次打开还在原地 |

## 常见问题

**双击没反应？**
`edge://extensions/` 确认扩展已启用 → 点插件图标看「本机服务」是否在线 → 确认本站开关是开的 → 刷新页面（刚装完插件时已打开的标签页需要刷新）。

**桌面词典打不开 / 一闪而过？**
多半是没装 Qt：按上面第 5 步执行那条 `pip install` 命令。也可以双击 `桌面词典（调试）.bat`，黑窗口里会写具体错误。

**桌面词典一直盖住别的窗口？**
它本来就是置顶的。点 `✕` 收进托盘，需要时用 `Ctrl+Alt+E` 唤出来。

**`Ctrl+Alt+E` 没反应？**
可能被别的软件占用了（某些截图/输入法工具会占用）。小窗标题栏右侧会显示「热键被占用」，这时从桌面图标或托盘打开即可。

**桌面词典点了没反应 / 看不到窗口？**
先看它的日志：`logs\desktop.log`，里面按时间记录了启动、显示、隐藏（连"为什么隐藏"都有）、热键注册结果。
常见情况：
- 日志里最后一条是「隐藏到托盘」→ 窗口在系统托盘里，点托盘图标或按 `Ctrl+Alt+E`
- 日志里没有「显示窗口」→ 用 `桌面词典（调试）.bat` 启动，黑窗口会打印具体错误
- 日志里「全局热键注册失败」→ 快捷键被别的软件占了，用桌面图标打开

**卡片没进 Anki？**
1. Anki 是否开着？
2. 设置页点「测试连接」，看 AnkiConnect 是否连通
3. 没装插件就按上面第 4 步装
4. 都好了还不行 → 插件图标里点「🔄 一键补同步」

**不想装 AnkiConnect 怎么办？**
在 Anki 里「文件 → 导入」选 `anki/导入到Anki.txt`（制表符 + 允许 HTML），把列映射到对应字段即可。发音文件已复制进 Anki 媒体库。

**卡片没声音？**
Anki 里「工具 → 检查媒体」刷新媒体索引；设置页可以换发音声音并「试听」。

**句子解释第一次很慢？**
7B 模型首次加载要十几秒。服务启动会自动预热，也可以在设置页点「🔥 预热模型」。

**哪些页面不支持？**
`edge://` 开头的页面（含扩展商店、设置页）和 PDF 阅读器内部，浏览器禁止任何扩展注入。

## 自测

仓库自带真实环境测试（会启动无头 Edge 和真实 Qt 窗口）：

```bash
python server/server.py &          # 先起服务
node tools/smoke_test.mjs          # 接口冒烟（查词 / 变形 / AI / 存表 / 去重）
node tools/e2e_test.mjs            # 浏览器端到端：模拟双击 / 划选 / 保存 / 站点开关
node tools/ui_test.mjs             # 弹窗与设置页界面
python tools/test_xlsx.py          # xlsx 读写往返
python tools/test_translate.py     # 中英双向翻译与反查
python tools/test_desktop.py       # 桌面窗：窗口属性 / 像素 / 双向翻译 / 保存 / 显示隐藏回归
python desktop/main.py --selftest  # 生成桌面窗截图
```

## 致谢

- [ECDICT](https://github.com/skywind3000/ECDICT) —— 开源英汉词典数据
- [AnkiConnect](https://ankiweb.net/shared/info/2055492159) —— Anki 的本地 HTTP 接口
- [Ollama](https://ollama.com/) 与 Qwen 模型
- [Qt for Python (PySide6)](https://doc.qt.io/qtforpython/) —— 桌面小窗

## 许可证

[MIT](LICENSE)。词典数据的版权归 ECDICT 项目所有，请遵循其许可。
