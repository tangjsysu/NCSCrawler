# NCS Crawler

批量爬取 **Nature**、**Cell**、**Science** 三大顶刊的研究论文元数据（标题、作者、单位）。

## 快速开始

```bash
pip install -r requirements.txt

# 测试模式（每刊 1 期）
python ncs_crawler.py --email your@email.com

# 爬取全部期刊的研究论文
python ncs_crawler.py --catalog journal_issues.json --email your@email.com

# 只爬 Cell 2024 年起
python ncs_crawler.py --catalog journal_issues.json --journal Cell --from 2024 --email your@email.com
```

## 输出示例

### 测试模式（默认）

```bash
python ncs_crawler.py --email your@email.com
```

生成三个 JSON 文件：
- `Cell_Vol187_Issue5.json`
- `Nature_Vol628_Issue8009.json`
- `Science_Vol378_Issue6625.json`

### 目录模式（批量爬取）

```bash
python ncs_crawler.py --catalog journal_issues.json --journal Cell --from 2024 --email your@email.com
```

生成三个文件夹，每个期刊一个文件夹，里面按期号命名：

```
Cell/
  Vol187_Issue5.json
  Vol187_Issue6.json
  Vol188_Issue1.json
  ...
Nature/
  Vol628_Issue8009.json
  ...
Science/
  Vol378_Issue6625.json
  ...
```

### 数据格式

```json
{
  "doi": "10.1016/j.cell.2024.01.042",
  "title": "Past, present, and future of CRISPR genome editing technologies",
  "date": "2024-1",
  "type": "article",
  "volume": "187",
  "issue": "5",
  "authors": [
    {
      "name": "Jennifer A. Doudna",
      "affiliations": ["Department of Chemistry, University of California, Berkeley, CA 94720, USA"]
    }
  ]
}
```

## 研究论文过滤规则

只保留 OpenAlex `type = "article"` 的文章：

| 刊物 | 保留 | 排除 |
|------|------|------|
| **Cell** | Article, Short Article, Resource | Editorial, Preview, Correspondence, Review, Erratum... |
| **Nature** | Article | News & Views, Correspondence, Letter, Correction... |
| **Science** | Research Article | Perspective, Policy Forum, News, Editorial... |

## 数据来源

- **OpenAlex API**: DOI 发现（精确按卷/期筛选）+ 文章类型分类 + 单位补全
- **Crossref API**: 作者姓名、发表日期

## 期刊号目录

`journal_issues.json` 包含三个刊物所有已发表的卷/期编号：

| 刊物 | 卷数 | 期数 | 年份跨度 |
|------|------|------|---------|
| Cell | 189 | 1,273 | 1974-至今 |
| Science | 392 | 6,832 | 1880-至今 |
| Nature | 654 | 8,449 | 1869-至今 |

当新一期发表后，运行 `python generate_catalog.py --email your@email.com` 更新目录。

## 命令行参数

### ncs_crawler.py

| 参数 | 说明 | 示例 |
|------|------|------|
| `--email EMAIL` | API 请求邮箱（必填） | `--email your@email.com` |
| `--catalog FILE` | 期刊号目录 JSON 文件 | `--catalog journal_issues.json` |
| `--journal NAME` | 只爬取指定刊物 | `--journal Cell` |
| `--from YEAR` | 从指定年份开始 | `--from 2024` |

### generate_catalog.py

| 参数 | 说明 | 示例 |
|------|------|------|
| `--email EMAIL` | API 请求邮箱（必填） | `--email your@email.com` |

## 文件说明

| 文件 | 用途 |
|------|------|
| `ncs_crawler.py` | 主爬虫程序 |
| `journal_issues.json` | 期刊号目录（输入文件） |
| `generate_catalog.py` | 目录生成/更新脚本 |
| `requirements.txt` | Python 依赖 |
