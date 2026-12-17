#!/usr/bin/env bash
set -euo pipefail

export HOME="/Users/loyui"
export PATH="/Users/loyui/.gemini/antigravity-cli/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG="en_US.UTF-8"
export LC_ALL="en_US.UTF-8"

PIPELINE_DIR="/Users/loyui/paper-pipeline"
LOG_DIR="${PIPELINE_DIR}/logs"
LOG_FILE="${LOG_DIR}/daily.log"
BRIEF_FILE="${LOG_DIR}/last_brief.txt"
LOCK_DIR="/tmp/paper-pipeline-daily.lock"

mkdir -p "${LOG_DIR}"

if ! mkdir "${LOCK_DIR}" 2>/dev/null; then
  echo "[$(date '+%F %T')] Another daily_update run is already active; exiting." >> "${LOG_FILE}"
  exit 0
fi
trap 'rmdir "${LOCK_DIR}" 2>/dev/null || true' EXIT

# Load local 0600 credentials (GEMINI_API_KEY / GOOGLE_GEMINI_BASE_URL / proxy if any)
if [ -f "${PIPELINE_DIR}/.env.local" ]; then
  set -a
  # shellcheck disable=SC1091
  source "${PIPELINE_DIR}/.env.local"
  set +a
fi

# Wait for DNS + HTTPS readiness after Mac wake-up (up to 3 minutes, every 5s)
echo "[$(date '+%F %T')] Waiting for HTTPS network readiness..." >> "${LOG_FILE}"
count=0
until curl -sS --max-time 4 "https://huggingface.co/api/daily_papers?limit=1" >/dev/null 2>&1 || [ "${count}" -ge 36 ]; do
  sleep 5
  count=$((count + 1))
done

cd "${PIPELINE_DIR}"

{
  echo "============================================================"
  echo "[$(date '+%F %T')] Starting daily Paper Pipeline update"
  echo "============================================================"

  # Stage 1: Prioritize HuggingFace Trending Papers + supplement with past 3-6 months high-impact papers
  ./paper ingest-hf --days 2 --min-upvotes 5 --top 15 || true
  ./paper ingest-window --months 6 --per-topic 4 || true

  PROMPT='你正在执行 /Users/loyui/paper-pipeline 的每日早间全自动论文更新（无人值守，禁止提问）：
1. 运行 `./paper triage --list` 查看所有 RAW 待筛论文。**优先从 HuggingFace Trending 热门论文（source=hf-trending）里挑**，不足 8 篇时从近 3~6 个月高引用硬货（window-6m）补充。以下方向全部欢迎：
   - RSI / 自进化 / Autoresearch / Harness 演化
   - Benchmark 评测基准（Agent / RSI / AI4S / LLM 相关）
   - AI4Science（尤其是 Agent 相关）
   - Long-Horizon 长程任务
   - HuggingFace Trending 上的高赞通用 LLM 热门论文
2. 自主初筛：把纯视觉渲染/语音合成/无关垂直领域标为 `SKIP`；挑出 **约 8 篇（6~8 篇）** 最值得看的未审计论文，逐篇执行 `./paper triage <id> --decision TRIAGED --note "..."` 和 `./paper audit <id>`。
3. 对挑出的每篇论文，下载其 arXiv 全文 HTML（`https://arxiv.org/html/<id>v1`，如无 HTML 则读取可用正文/摘要并如实标注），重点读摘要、核心方法、主实验表、附录与 Limitations，严格按 templates/audit_card.md（费曼 + Karpathy 讲人话标准）撰写裁决卡写入 `papers/<id>.md`：
   - 最高红线（禁用黑话堆砌）：严禁把论文自造名词、缩写和公式符号串成一串！任何核心做法必须先用大白话 + 1 个具体例子讲清底层怎么运转，真有必要提原词再放括号里。
   - 严格控长：每篇控制在 1,200~1,600 中文字（3 分钟轻松读完），按 4 个清爽板块写（1.解决什么真问题 / 2.具体怎么做的+例子 / 3.结果靠不靠谱：真干货vs水分 / 4.好不好+我能带走什么）。
   - 顶部 tldr 和 one_liner 完全说人话；未披露成本/方差等标注 `[论文未披露]`。
4. 每写完 2~3 篇及全部完成后运行 `./paper sync && ./paper matrix && ./paper render` 同步总表、对比矩阵、脑图与 index.html，清理 `/tmp` 临时文件。
5. 输出一份极简大白话早报（今日筛掉几篇、精读了哪几篇 + 每篇 1 句大白话亮点与裁决）。'

  /Users/loyui/.gemini/antigravity-cli/bin/agy \
    -p "${PROMPT}" \
    --print-timeout 2400s \
    < /dev/null | tee "${BRIEF_FILE}"

  echo "[$(date '+%F %T')] Daily update finished."
} >> "${LOG_FILE}" 2>&1

osascript -e 'display notification "今日论文自动筛选与 6 维精读已完成，刷新 index.html 查看" with title "Paper Pipeline 早报已更新"' 2>/dev/null || true
