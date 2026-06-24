# prototype-review

> 把"看一份产品原型并挑出问题"这件事**标准化**的 AI Skill。

原型评审常被"看一眼凭感觉"，容易漏掉空状态、字数限制、异常态、并发资损这些高频盲区。
本 skill 用一套固定的工作流，让评审从"主观挑刺"变成"对照清单逐项核对"，产出结构统一、
研发 / 设计 / PM 都能逐条认领的报告。

## ✨ 核心能力

1. **能读懂普通工具打不开的 Axure `.rp` 二进制文件**——自带逆向解析脚本，提取页面名 / 字段 / 批注 / 示例文案，无需 Axure 软件。
2. **固定的检查清单保证覆盖面**——基础清单 + 营销 / 流程 / 看板 / 支付四类专项清单，按原型类型自动加载。
3. **交互式追问校准认知**——遇到"业务背景 / 产品决策"类存疑点会主动追问，且追问答案会与原型标注**交叉核对**，揪出"用户口头补充但原型里没画 / 画错了"的偏差。
4. **标准化 HTML 报告**——带可勾选复选框、进度统计、优先级筛选、localStorage 持久化，落盘为单文件，直接转发跟进。

## 📥 支持的输入

| 输入 | 处理方式 |
|------|----------|
| **Axure `.rp` 文件**（二进制） | `scripts/parse_axure_rp.py` 逆向解析（跨平台、纯标准库） |
| **Axure HTML 导出包**（含 `data/document.js` 的文件夹） | `scripts/parse_axure_html.py`，`.rp` 失败时的首选降级 |
| **截图 / 图片** | 视觉能力直接看图分析 |
| **PDF** | Read 工具读取 |
| **设计稿链接**（CoDesign / Figma / 蓝湖 等） | SPA 抓取只能拿空壳，引导用户改提供截图 / PDF / `.rp` |
| **文字描述** | 直接基于描述分析 |

> **优先级建议**：`截图/PDF > .rp > HTML 导出包 > 文字描述`。

## 🚀 如何使用

本 skill 面向支持 Skill 机制的 AI 编码助手（如 ZCode）。安装后，遇到以下场景会**自动触发**：

- 明确说"原型评审 / 原型分析 / 检查原型 / 设计稿 review / PRD 检查 / 功能完整性检查"
- 发来 `.rp` 文件、原型截图、设计稿链接
- 问"这个原型还有什么要补充 / 哪里不清晰 / 需要完善"

也可以直接发一句"**帮我看看这个设计**"，只要是评审意图就会触发。

### 一次评审的典型流程

1. **识别输入并提取内容**——按输入类型分流到对应解析器或视觉分析
2. **通读内容，判定原型类型**——CRUD / 流程 / 看板 / 营销 / 支付（多类型取主导），决定加载哪个清单
3. **对照检查清单逐项评审**——遇到 A 类（业务决策）追问，B 类（设计缺陷）直接写报告
4. **按模板输出 HTML 报告**——大报告（>50 项 / 多端）强制分批生成，防崩溃
5. **落盘存档**到 `<项目>/.prototype-reviews/<原型名>-<日期>.html`，便于追溯对比

## 🗂️ 项目结构

```
prototype-review/
├── SKILL.md                          # Skill 主指令（工作流 / 约束 / 话术）
├── CHANGELOG.md                      # 版本演进记录
├── scripts/
│   ├── parse_axure_rp.py             # .rp 解析器（默认主路径，跨平台）
│   ├── parse_axure_rp.ps1            # .rp 解析器（Windows 无 Python 时离线兜底）
│   ├── parse_axure_html.py           # Axure HTML 导出包解析器
│   ├── file_to_ascii.ps1             # 中文路径转 ASCII（PowerShell 5.x 兜底用）
│   └── labels.zh.txt                 # PowerShell 版中文输出标签
├── references/
│   ├── report_template.html          # HTML 报告模板（最终输出格式）
│   ├── report_template.md            # 检查清单与评审维度参考（评审时对照用）
│   ├── json_schema.md                # 解析器 JSON 输出格式规范
│   ├── checklist_marketing.md        # 营销活动类专项清单
│   ├── checklist_flow.md             # 流程类专项清单
│   ├── checklist_dashboard.md        # 数据看板类专项清单
│   └── checklist_payment.md          # 支付交易类专项清单
└── tests/
    └── smoke_test.py                 # 解析器自检（现场合成最小 Axure 字节流）
```

## 🔧 解析器命令速查

```bash
# 解析 Axure .rp 文件（默认主路径，跨平台）
python3 scripts/parse_axure_rp.py "<文件.rp>" -o "<输出.txt>"
# 结构化 JSON 输出（schema 见 references/json_schema.md）
python3 scripts/parse_axure_rp.py "<文件.rp>" --format json -o "<输出.json>"

# 解析 Axure HTML 导出包
python3 scripts/parse_axure_html.py "<导出文件夹>" -o "<输出.txt>"

# 解析器自检（新机器安装后跑一遍确认链路正常）
python3 tests/smoke_test.py
```

> Windows 上若 `python3` 不识别，用 `python` 或 `py` 代替。

## 🧠 关键设计决策

- **A 类 vs B 类判别**：业务背景 / 产品决策（AI 无法替用户定）→ 追问；设计缺陷（原型层面就该有答案）→ 直接写报告，不把评审义务推给用户。
- **追问答案必做交叉核对**：用户的口头回答与原型已有标注核对，缺失写进"需要补充"，矛盾写进"标注不够清晰"并指明冲突出处。
- **管好上下文与输出预算**：解析产物 > 30KB 不全量读取（按需 Grep + 分段）；评审项 > 50 必须分批生成 HTML（先落空壳 + 分批 Edit 补 DATA），这是防崩溃的硬规则。
- **HTML 模板不手搓**：复制模板 → 填 `META` 和 `DATA` 两个占位区 → 落盘，不改模板的 CSS / JS 逻辑。
- **报告强制中文**：最终报告全部中文撰写，仅技术 key / 代码 / 原文引用保留原文。

## 📜 许可与版本

- 安装 / 分发版本以 `SKILL.md` frontmatter 的 `version` 字段为准（当前 **0.8.1**）。
- 版本演进详见 [CHANGELOG.md](./CHANGELOG.md)。
