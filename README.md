# Response Tuner · 回答调节器

**少些套话，回答详略由你调节。**

Response Tuner gives you two independent controls for AI responses: how much repetitive boilerplate to remove, and how much detail to include. Keep an answer brief, or ask for a full explanation with fewer repeated caveats and preambles.

The local Codex edition saves preferences for each conversation, supports global defaults and one-answer overrides, and can keep useful extra explanations in a separate notes file. Conditions that affect a decision or action stay in the main answer.

**Available now:** local Codex plugin v0.9.1, MIT licensed. New Windows installations automatically choose the last writable fixed drive by drive letter; existing installations keep their saved location. Automatic loading requires installation and trust for the plugin's two hooks. A separate skills edition for the public plugin directory is in preparation and has not been published.

**New in v0.9.1** — Use Ponytail for simpler implementations and Response Tuner for the depth of the explanation. Shorter per-turn instructions and fewer tool calls for simple one-off keywords reduce overhead. See the [release notes](https://github.com/twilight000000/response-tuner/releases/tag/v0.9.1).

## 新版可以和 Ponytail 一起用

想让 AI 少写代码，又希望它把原因讲清楚？开着 Ponytail，把回答调节器的详细程度调到 4 就行。两个插件都能独立使用。

0.9.1 精简了每轮重复加载的提示，也让简单的单次关键词少走一步。普通问答对照测试中，总 Token 减少了 8.6%，实际用量随问题和缓存变化。[查看实测条件与兼容说明](CHANGELOG.md) · [下载 Windows 安装包](https://github.com/twilight000000/response-tuner/releases/latest/download/ResponseTuner-Setup.exe)

## 两件事分别调

有时只想快速拿到结论，有时又需要把原因和步骤讲透。与此同时，重复的开场、客套话和提醒可能并没有增加信息。

Response Tuner 把这些偏好分成两个独立的 0–4 档选项：**减少套话**决定保留多少相关提醒，**详细程度**决定解释展开到什么程度。你可以要求回答更详细，同时减少重复套话；也可以只要结论、必要步骤和关键条件。

在本地完整版中，设置可以按对话单独保存。工作分析、学习讨论和临时查询各用各的档位，也可以让新对话跟随全局默认。有价值但不影响当前判断的补充说明可以单独存放，正文保留需要立刻知道的信息。

## 常用组合

也可以按名字选模式。说“这个对话用快速看模式”，两个档位就会一起保存到当前对话。

| 使用需要 | 减少套话 | 详细程度 | 表达偏好 |
| --- | --- | --- | --- |
| 快速看 | 3 | 0 | 给结论、必要步骤和关键条件。 |
| 讲明白 | 3 | 2 | 给主要依据，有帮助时举例。 |
| 深入讲 | 3 | 4 | 展开依据、备选做法、取舍和适用条件。 |

可以直接说：“这个对话减少套话设为 4，详细程度设为 3。”两个选项独立，只调整其中一个时，另一个保持原有设置。

“只把详细程度恢复全局”会让这一项继续跟随今后的全局调整。“查看回答设置”会在聊天里显示两个档位及各自来源、本轮加载情况和附注入口。

## 选择版本

| | 本地 Codex 完整版 | 商店技能版 |
| --- | --- | --- |
| 当前状态 | 已公开发布 v0.9.1 | 准备中，尚未上架 |
| 自动应用 | 安装并信任钩子后自动加载设置 | 由宿主选用技能或由用户明确调用 |
| 设置保存 | 全局默认、各对话单独设置、仅本次临时调整 | 保存在当前对话上下文中 |
| 附注 | 按对话保存到本机专用目录 | 根据宿主文件能力保存或提供下载 |

以下安装与使用说明针对**已发布的本地 Codex 完整版**。普通 ChatGPT 网页聊天无法通过这些本机安装步骤获得相同的钩子和存储能力。

旧版界面中的“回答设置”指同一个插件；内部标识仍为 `response-tuner`。

## 自定义关键词

在本机的任一对话定义一次，之后可以在各个已启用的对话里使用。每个词可只设档位、只设一种表达偏好的强度，也可以一起设。

| 想怎么用 | 可以这样定义 |
| --- | --- |
| 快速拿结论 | 记住关键词“赶时间”，减少套话 4，详细程度 0。 |
| 多考虑几个角度 | 记住关键词“换个角度”，强度 3，意思是从不同使用者的角度举例。 |
| 两者一起用 | 记住关键词“做取舍”，意思是比较方案的得失，强度 4，详细程度 2。 |

多个持续词调整同一档位时，最后点名的词优先。例如先说“简答”，再说“详答”，再说“简答”，就会切回简答。

0.8.4 起，可以说“让‘赶时间’只管详细程度，解除它的减少套话绑定”。已经启用这个词的聊天会继续使用它，减少套话回到各自其他设置决定的档位。

把一个持续词的默认范围改为“仅本次”后，各聊天保留当时的启用状态。在某个聊天再次点名时，就会按新范围生效，一问之后按该聊天的其他设置回答。

每个词默认仅影响本次。说“把‘做取舍’的默认范围设为本对话直到关闭”，以后在某个对话有意使用时，后续提问会继续应用。说“停用这个对话的‘做取舍’”可恢复原档。也可以临时指定“只在这一问用‘做取舍’”或“这个对话一直用‘做取舍’”，词条原有默认范围会保留。只讨论、引用、翻译词名或明确说“别用”时，照常回答。说“列出我的关键词”可查看定义，说“把‘做取舍’的强度改为 2”可修改，说“删除关键词‘做取舍’”可移除。强度 0 表示不额外强调，1 轻微、2 适中、3 明显、4 充分，控制该偏好在答复里的体现程度。

## 减少套话

数字越大，正文中的套话和额外提醒越少。

| 档位 | 名称 | 回答会怎样变化 |
| --- | --- | --- |
| 0 | 保持原样 | 不额外约束套话和非关键提醒，也不主动添加客套。 |
| 1 | 不重复提醒 | 删掉重复开场、复述问题和重复总结；同一提醒只说一次。 |
| 2 | 提醒说短点 | 省去无信息量客套和收尾，合并叠加限定；保留真实不确定性，非关键长说明单独放。 |
| 3 | 只留相关提醒 | 直接回答，省去空泛开场、复述、重复总结和邀约式收尾；只留相关提醒。 |
| 4 | 只留必要提醒 | 直接给实质内容，提醒只留影响判断或行动的条件；保持自然句子，解释展开仍由详细程度决定。 |

“单独放”是指按“补充说明放哪里”的设置，保存到独立文档或回答末尾。影响判断和操作的重要条件，每档都保留。

## 详细程度

数字越大，解释和展开越充分。这个选项与“减少套话”分别设置。

| 档位 | 名称 | 回答会包含什么 |
| --- | --- | --- |
| 0 | 只给要点 | 给出结论、必要步骤和关键条件，通常不展开解释。 |
| 1 | 简要解释 | 给出结论，再简短说明主要原因或做法。 |
| 2 | 讲清楚 | 说明结论、主要依据和操作步骤，有帮助时举例。 |
| 3 | 展开讲解 | 解释为什么这样判断、具体怎么做，补充例子、细节和取舍。 |
| 4 | 全面分析 | 按问题需要展开依据、不同方案、适用条件和例子，把用户关心的各个方面讲完整。 |

每档都先完成用户的问题；高档位按需展开，不靠重复凑字。

简单回答直接说，复杂长回答先交代判断再展开，不强制三行摘要或重复总结。这些档位只调聊天表达：用户要求的完整邮件、帖子、报告和代码遵循其单独要求，不因聊天档位低而缩短或移入附注。需要原样交付的命令、报错、路径、数值和单位保留原样；真实不确定性不是套话。中文对照见 [表达示例](skills/response-tuner/references/response-examples.md)。

插件初始值为 **减少套话 3 / 详细程度 3 / 补充说明保存到独立文档**。档位不代表固定百分比或字数；影响判断和操作的重要条件始终保留。

## 使用方式

安装并完成钩子信任后，不用在每个聊天里重复启用。可以直接说：

- “这个对话减少套话调到 4，详细程度保持。”
- “这个对话减少套话设为 4，详细程度设为 2。”
- “这个对话恢复全局默认。”
- “全局默认详细程度设为 2。”
- “这次只给要点，详细程度临时设为 0。”
- “补充说明改放在回答末尾。”
- “让我看看这个任务的补充说明。”
- “这个对话关闭回答调节器。”
- “这个对话重新开启回答调节器。”

关闭开关按当前聊天 ID 保存。关闭后继续聊天、恢复旧聊天或压缩上下文，都保持关闭；新对话仍默认开启。“这次先不用”只影响当前一轮，不关闭整个对话。关闭不改全局档位，也不删除已有补充说明。

插件在新对话开始、恢复、清空、分支和上下文压缩时读取开关；每轮用户消息提交时刷新当前设置。正常成功加载不在回答里播报。钩子读取聊天 ID 和设置，在内存中查找本条提问出现的个人词名，不保存提问正文，也不把引用中的“关闭”误当作命令；开关由模型在用户明确要求时调用工具保存。

两个档位按真实聊天 ID 单独保存，不同对话互不覆盖。优先级为**本次临时设置 > 本对话设置 > 全局默认**。未说明范围的调档默认只改本对话；明确说“全局默认”才改全局。只调整一个选项时，另一个保持原有设置或继承关系。可以只恢复一个档位。整组恢复全局默认会清除本对话两个单独档位，并持续跟随全局后续变化，不是恢复出厂的 3＋3，也不自动开启已关闭的对话。新聊天 ID 默认跟随全局，不复制其他对话的单独档位。

持久设置只更新明确指定的项；临时覆盖不改变已保存设置。服务器同时声明 `openai/settings`，支持它的宿主可以在插件详情页显示**全局默认**设置控件；本对话档位用自然语言调整。该界面的实际显示仍需安装后在当前客户端核验。

## 文档如何保存

独立文档模式下，技能调用 `save_note`，将有价值的非关键补充说明保存为：

```text
<所选数据目录>/notes/<对话ID>/补充说明.md
```

同一对话维护一个文件，同一主题使用稳定的说明 ID 进行更新；相同内容不会无意义追加。没有补充说明时不创建文件。正文按详细程度讲清楚，附注只放可选的例子、背景等延伸。成功新增或更新后，文末合并一行提示主题和文件链接；内容没有变化时不提示更新。

**在聊天里查阅附注**

0.8.4 可以识别带 UTF-8 编码标记的附注。如果旧版本保存失败，但全文中已经出现了新正文，可以重试原来的主题保存。插件核对整份文件后才会修复目录；有其他手动改动时，仍可在聊天里读全文。

- “列出这个对话的附注目录。”——只显示编号和主题。
- “看第 2 条附注。”或“看缓存背景那条。”——直接展示选中主题的完整原文，详细程度低也不缩写。
- “看全部附注。”——保留原有全文读取和本地文件入口。

同名主题会先列出候选。编号沿用上次展示的目录映射；不会因为后来新增一条而悄悄指向别的主题。查阅只访问当前对话，不改变档位和开关；关闭插件后仍可明确要求查看已有附注。

设置、单个对话的关闭状态与补充说明索引保存于插件数据目录的 `state.sqlite3`。Markdown 文件是插件管理的导出文件。检测到手动编辑时保留文件并报告冲突，不覆盖用户改动，也不把旧索引当作最新主题原文；全文读取仍返回磁盘上的实际文件。文件缺失时，查阅会明确告知，不自动重建。写入失败不会返回成功。不要直接编辑 SQLite 数据库。

## 安装（Windows / Codex）

### 双击安装（推荐）

只需先安装支持插件的 **Windows x64 版 Codex 桌面应用**，无需另外安装 Python、Git 或 Codex CLI。

1. 打开 [最新版下载页](https://github.com/twilight000000/response-tuner/releases/latest)，在 Assets 中下载 **ResponseTuner-Setup.exe**。
2. 双击 EXE，点击“开始安装”。安装包自带 Python 和全部插件依赖，通过 Codex 桌面应用自带的命令程序注册本地插件源；安装过程无需下载依赖。
3. 安装结束后重启 Codex，在 **设置 → Hooks** 中审阅并信任 `SessionStart` 和 `UserPromptSubmit` 两个钩子。

新用户自动选择盘符最后、可写的固定盘。例如 C、D、F 三个盘会先选 `F:\ResponseTuner`。设置和附注保存在该目录；独立运行环境和插件文件在其中的 `application` 子目录。已有安装沿用保存的位置，重复安装保留数据库和附注。无需管理员权限，不修改系统 PATH，也不安装系统 Python 或 Git。

这是本地安装包，普通 ChatGPT 网页版不能直接使用。EXE 尚未做发布者代码签名，Windows 可能显示发布者提示；下载页同时提供 SHA256 校验值。更新时重新运行新版 EXE。`Source code` 压缩包供源码使用，不是双击安装包。

**已有用户升级：**直接运行新版 EXE，无需先卸载或删除旧目录。安装器沿用已保存的数据位置，保留全局默认、各个对话的单独档位和开关，以及已有附注。新版本的自动钩子路径可能改变，重启 Codex 后请检查两个钩子的信任状态。首次安装才按盘符倒序选择可写固定盘，升级不会重新选盘或迁移附注。

### 源码安装（技术用户）

需要 **Python 3.11+**、Git 和支持插件/钩子的 Codex CLI。请确认 `python --version`、`git --version` 和 `codex plugin --help` 可运行。

在准备保存源码的文件夹中打开 PowerShell，依次执行：

```powershell
git clone https://github.com/twilight000000/response-tuner.git
cd response-tuner
powershell -NoProfile -File .\Install.ps1
```

**新用户不用手动填写盘符。** 首次安装会按盘符倒序，选择最后一个可写的固定盘，将设置、附注和 Python 运行环境放在该盘的 `ResponseTuner` 文件夹。例如有 C、D、F 三个固定盘时，先尝试 `F:\ResponseTuner`；如果无法创建或写入，再尝试 D、C。移动盘、网络盘和光驱不参与选择。只有 C 盘且可写时会选 C；没有可写固定盘时会报错，不保存新的安装配置。

安装完成后会显示实际数据目录，附注位于 `<数据目录>\notes\<对话ID>\补充说明.md`。需要自行指定位置时，在首次安装命令中加上 `-DataDirectory`：

```powershell
powershell -NoProfile -File .\Install.ps1 -DataDirectory "D:\ResponseTuner"
```

安装器创建独立 Python 环境、安装固定版本 MCP SDK，并添加 GitHub 插件源。自动选盘只在首次安装、没有手动指定目录、没有环境变量覆盖且没有保存位置时使用；它不会把已有安装自动搬到新硬盘上。

安装选择保存在 `<CODEX_HOME>/response-tuner.json`；未设置 `CODEX_HOME` 时，这份小配置文件保存在用户目录的 `.codex` 下。分发源码和安装包不含机器专属路径；EXE 安装时在本机生成运行环境绝对路径配置，供 MCP 与钩子共同使用。重复运行复用已有选择。没有安装配置但旧默认位置已有数据库时，会继续使用原目录；发现多个旧数据库时要求明确选择。已有数据库时不自动迁移或切换到其他位置。

显式设置的 `RESPONSE_TUNER_DATA_DIR` 环境变量具有更高优先级。安装器发现它与所选目录冲突时会停止，不会静默写到另一个目录。

若先从插件源页面安装，可在下载的源码中执行 `Install.ps1 -RuntimeOnly` 准备运行环境。单独添加源的命令为：

```powershell
codex plugin marketplace add https://github.com/twilight000000/response-tuner.git
codex plugin add response-tuner@response-tuner
```

仅添加源不会安装 Python 依赖，仍需完成运行环境准备。

重启 Codex，在 **设置 → Hooks**（或 CLI 的 `/hooks`）审阅并信任 `response-tuner@response-tuner` 的 `SessionStart` 和 `UserPromptSubmit` 两个钩子。未信任时不会自动加载；更新后可能需要重新审阅。它们只在本机读取本插件设置，不启动网页、不保存完整聊天。

这个 GitHub 插件源会出现在支持它的 Codex 插件页中；它不代表已获 OpenAI 官方公共目录审核。当前包需要生命周期钩子，官方目录的现行提交规则不接收这类包。网页端安装不会部署本机脚本。

macOS/Linux 尚未验证完整安装流程。不要把另一台电脑的 runtime 目录复制过来使用。

## 已实现的工具

- `save_keyword`、`list_keywords`、`delete_keyword` 管理个人词库。
- `use_keywords` 按词条默认范围使用，可明确指定仅本问或本对话，也可停用本对话的词。
- `get_policy` 只读查看持续生效的词；传入 keywords 可预览本问临时设置。

- `read_settings`：全局默认的 schema、当前值和原生布局。
- `update_settings`：只持久更新传入的全局默认设置项。
- `update_chat_settings` 支持按名字选模式以及单独调档。
- `reset_chat_settings` 按指定项恢复继承，省略选择项则恢复两项。
- `get_policy` 读取有效设置、来源和规则，可带仅本次的覆盖值。请求设置卡时还会返回当前服务版本和附注文件入口。
- `set_chat_enabled`：开启或关闭当前对话，跨恢复和上下文压缩保留。
- `save_note`：限插件专用目录的补充说明写入与去重。
- `list_notes` 列出当前对话的附注主题，支持分页。
- `read_notes` 读取单个主题的原文，或读取当前对话的整份附注。

## 生效边界

本地 Codex 通过启动钩子自动加载表达偏好，并用工具保存档位、对话开关和补充说明。它不改写已生成的消息，不改变模型参数、思考强度或权限。单个对话关闭后停止应用本插件。网页端安装不会部署本机脚本，本包的自动加载针对本机 Codex。

当前宿主会跳过 Agent Plugins 格式中的钩子，因此本包使用 Codex 兼容入口 `.codex-plugin/plugin.json`，不放置会抢先被识别的根目录 `plugin.json`。MCP 使用 `python` 启动器进入独立环境；兼容入口 `.mcp.json` 将工作目录设为插件根目录，以相对路径启动脚本，不依赖宿主未展开的路径变量。以宿主实际加载和工具调用结果核验，不能只看 JSON 文件有效。

档位代表可读的行为规则。实际表达仍取决于模型和当前任务，需要通过真实问答观察；不能把协议测试当成模型效果测试，也不能承诺节省固定比例的 token。即使“减少套话”设为 4，影响判断和操作的重要条件仍保留在正文。

## 验证

本仓库测试覆盖档位存储、对话隔离、恢复全局、开关、附注冲突保护、钩子命令和安装路径解析。依赖安装后可运行：

```powershell
python -m unittest discover -s tests -p "test_*.py"
python tests/smoke_mcp.py
```

已发布的 0.7.0 EXE 验证包括独立 Codex 配置、仅系统 PATH（找不到 Python/Git）、桌面应用自带 CLI 的真实注册、缓存插件的 9 个 MCP 工具、钩子和重复安装保留数据。此验证在现有 Windows 电脑中隔离进行，不等同于另一台全新系统虚拟机实测。

MCP 冒烟测试需要使用已安装 `requirements.txt` 依赖的 Python。协议与存储测试通过不代表所有模型都达到同样的表达效果。

## 设计依据

- [OpenAI MCP Extensions：Structured Settings](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#structured-settings)
- [Codex Hooks](https://learn.chatgpt.com/docs/hooks)：插件钩子、信任、启动及消息提交事件。
- [defensive-writing-governance](https://github.com/Sun-Lebs-For-DeepOM/defensive-writing-governance)：参考其正文与补充说明分开保存的思路，本插件独立实现了双档位和本地存储。

本地服务器不发起外部网络请求；宿主为了生成回答，会将工具交互作为当前模型上下文处理。源码安装依赖需要访问 Python 包源；EXE 已包含依赖。

## 开源与反馈

维护者：[twilight000000](https://github.com/twilight000000)。代码采用 [MIT 许可](LICENSE)。[数据与隐私说明](PRIVACY.md) · [更新记录](CHANGELOG.md) · [问题反馈](https://github.com/twilight000000/response-tuner/issues)。
