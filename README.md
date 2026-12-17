# Paper Pipeline：单一统一的论文数据与批判阅读管线

> 核心理念（Karpathy 风格）：**把论文流与研究判断当成一条统一的数据管线来运营——以深度批判阅读和锤炼 Research Taste 为核心，笔记即结构化数据，写代码仅作为极少数高价值论文的可选旁路。**

## 一条管线的 5 个阶段

```text
[1. Ingest]     拉取 arXiv / 手动录入论文 ──► 去重进入 registry.jsonl (状态: RAW)
     │
[2. Triage]     5分钟 4把快刀初筛 ──────────► 淘汰(SKIP) 或 晋级(TRIAGED)
     │
[3. Deep Audit] 6维批判阅读 + 好/不好裁决 ──► 产出 papers/<id>.md (状态: AUDITED)
     │
[4. Synthesize] 自动回写索引 + 生成对比矩阵 ─► 更新 registry.jsonl & matrices/*.md
     │
[5. Code Probe] [可选] 仅对 verdict=CODE_PROBE 论文在 probes/ 跑最小证伪脚本
```

## 目录说明

- [index.html](file:///Users/loyui/paper-pipeline/index.html)：**自动更新的单文件阅读看板**（双击或浏览器直接打开即可看对比矩阵、筛选、点击展开完整 6 维裁决卡，无需翻裸 `.md`）
- [pipeline.py](file:///Users/loyui/paper-pipeline/pipeline.py)：唯一入口脚本（纯 Python 标准库，零外部依赖）
- [render_html.py](file:///Users/loyui/paper-pipeline/render_html.py)：Markdown → 静态 HTML 看板渲染器（在每次入库/初筛/同步时自动触发）
- [sources.json](file:///Users/loyui/paper-pipeline/sources.json)：arXiv 自动追踪源（LLM / Autoresearch / AI4S）
- [registry.jsonl](file:///Users/loyui/paper-pipeline/registry.jsonl)：所有论文的全生命周期状态账本
- [templates/audit_card.md](file:///Users/loyui/paper-pipeline/templates/audit_card.md)：6 维深度批判与好/不好裁决卡模板
- [templates/adversarial_reader.md](file:///Users/loyui/paper-pipeline/templates/adversarial_reader.md)：AI 对抗式伴读标准 Prompt
- `papers/`：每篇精读论文一个 Markdown（顶部 YAML Frontmatter 即结构化数据）
- `matrices/`：自动生成的跨论文横向对比表（看清同类工作的真实高下）
- `probes/`：可选代码验证抽屉（只放极少数 `CODE_PROBE` 论文的最小验证脚本）

## 最顺手的 CLI 日常命令

> 可选：在 `~/.zshrc` 加一行 `alias paper='/Users/loyui/paper-pipeline/paper'`，之后在任何目录直接敲 `paper ...` 即可。

```bash
cd /Users/loyui/paper-pipeline

# 1. 关键词实时搜 arXiv，终端直接输入编号（如 1,3 / all）勾选入库并刷新 index.html
./paper search "autonomous research" --limit 8 --topic autoresearch
./paper search "scientific discovery" --title-only --sort relevance --topic ai4s

# 2. 有现成的 arXiv ID 或链接（abs / html / pdf 都行），直接丢给 CLI 一键入库 + 刷新 index.html
./paper 2611.40962
./paper https://arxiv.org/html/2611.40962v1 --topic autoresearch --open

# 3. 每日拉取 HuggingFace 热门论文（自动按 Agent / RSI / AI4S / LLM 过滤并按点赞排序）
./paper ingest-hf --days 3 --top 8 --open
./paper ingest-hf --days 5 --dry-run          # 先预览不入库

# 4. 批量按 sources.json 订阅拉取 arXiv 最新论文
./paper ingest-arxiv --max-per-source 10

# 4. 初筛打标（淘汰 SKIP，或晋级 TRIAGED 待精读）
./paper triage --list
./paper triage <paper_id> --decision TRIAGED --note "有真实执行反馈闭环"

# 5. 一键复制某篇论文的「对抗式批判阅读 Prompt」到剪贴板（或直接把链接丢给 AI 助手）
./paper prompt 2611.40962 --copy

# 6. 生成 6 维裁决卡 / 同步总表与对比矩阵 / 浏览器打开一直更新的 HTML 看板
./paper audit <paper_id>
./paper sync && ./paper matrix
./paper open
./paper stats
```

## 裁决标签约定（Verdict）

- `STEAL_IDEA`：整篇不一定完美，但有 1~2 个极硬核的原子思想/实验设计值得吸收
- `TRACK`：方向极具潜力（符合 Bitter Lesson），当前尚粗糙，持续跟踪后续
- `CODE_PROBE`：触发可选代码旁路——只针对最核心机制或最大疑点写最小验证
- `PASS`：看清局限后归档，不再投入时间
