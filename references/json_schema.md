# 解析器 JSON 输出格式（schema）

> `parse_axure_rp.ps1` / `parse_axure_rp.py` / `parse_axure_html.py` 在 `--format json`
> （PowerShell 为 `-Format json`）时输出此结构。三份脚本的 schema 保持一致，
> 下游工具（Jira/飞书导入、diff 对比、自定义分析）可跨平台消费。
>
> 所有字符串均为 UTF-8 编码。中文内容在 `cjk` 数组，英文/结构性内容在 `eng` 数组。

## 顶层结构

```json
{
  "path": "C:\\...\\file.rp",
  "size": 788935,
  "axure": true,
  "version": "9.0.0.3646",
  "gzip_blocks": 18,
  "total_strings": 4300,
  "cjk_count": 443,
  "eng_count": 777,
  "cjk": ["页面名1", "字段标签", "..."],
  "eng": ["fill-color", "Axure:Page", "..."]
}
```

> 注：`parse_axure_html.py` 的字段略有不同（无 `axure`/`version`/`gzip_blocks`，
> 改为 `folder`/`has_document_js`/`page_data_count`/`page_names`），见下方。

## 字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `path` | string | 源文件绝对路径（.rp 解析器）|
| `size` | int | 文件字节数 |
| `axure` | bool | 是否检测到 Axure 9 魔数（AC EF 09 00）|
| `version` | string | Axure 版本号（如 "9.0.0.3646"），无法识别时为空串 |
| `gzip_blocks` | int | 扫描到的 GZIP 压缩块数量 |
| `total_strings` | int | 提取的字符串总数（去重前）|
| `cjk_count` | int | 去重后的中文内容条数 |
| `eng_count` | int | 去重后的英文/结构性内容条数 |
| `cjk` | string[] | 去重后的中文内容数组（页面名/字段/批注/示例文案）|
| `eng` | string[] | 去重后的英文/结构性内容数组（字段 key/样式属性/Axure 内部名）|

## parse_axure_html.py 的差异字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `folder` | string | HTML 导出包根目录绝对路径 |
| `has_document_js` | bool | 是否成功读取 `data/document.js` |
| `page_data_count` | int | 扫描到的 `files/*/data.js` 页面数据文件数 |
| `page_names` | string[] | 从 document.js 提取的页面名列表 |
| （其余 `total_strings`/`cjk_count`/`eng_count`/`cjk`/`eng` 同上）| | |

## 消费示例

### Python：读取并按类型分类
```python
import json
data = json.load(open("prproto_out.json", encoding="utf-8"))
pages = [s for s in data["cjk"] if len(s) <= 8]  # 粗略识别页面名（短字符串）
```

### 用于 diff 对比（优化对比模式）
```python
old = set(json.load(open("v1.json", encoding="utf-8"))["cjk"])
new = set(json.load(open("v2.json", encoding="utf-8"))["cjk"])
added = new - old    # 新版本新增的内容
removed = old - new  # 新版本删除的内容
```

## 稳定性承诺

- 顶层字段名（`path`/`size`/`cjk`/`eng` 等）在 v0.5+ 保持稳定，新增字段会追加不替换
- `cjk`/`eng` 数组内字符串顺序为提取顺序（非字母序），跨平台可能略有差异，**做集合运算时用 set 不依赖顺序**
- 数组内容受步进策略影响（见 CHANGELOG v0.3），跨平台条数可能不完全一致，但业务关键词覆盖率一致
