# Securitas Agent — 功能与命令手册

> 基于 OpenAI EVMbench 数据集的智能合约 AI 安全审计框架。
> 使用模型：通过 `.env` 配置，支持 GPT-4o、Gemini 等 OpenAI-compatible API。

---

## 环境配置

复制 `.env.example` 为 `.env` 并填写：

```bash
cp .env.example .env
```

| 变量 | 说明 |
|------|------|
| `OPENAI_API_KEY` | LLM API Key（GPT-4o / Gemini 均可） |
| `OPENAI_BASE_URL` | 评估 所需的 API Key
| `MODEL` | 模型名，如 `gpt-4o`、`gemini-2.0-flash-exp` |
| `AUDITS_DIR` | 可选，自定义 audit 目录，默认读 `frontier-evals/evmbench/audits` |
| `NOMIC_API_KEY` | 可选，用于 nomic-embed-code 向量嵌入 |
| `CACHE_DIR` | LLM 响应磁盘缓存目录，默认 `.cache/llm` |
| `CHROMA_PERSIST_DIR` | ChromaDB 向量库目录，默认 `.chroma` |

---

## 功能一览

### 1. 建立知识库索引（RAG，只需跑一次）

将所有 audit 里的合约 AST 分块存入 ChromaDB，供后续检索增强。

```bash
uv run python scripts/build_index.py
```

---

### 2. 单 audit 调试审计（inspect）

对单个 audit 跑 detect，**打印漏洞列表 + 评估指标**，适合调试和快速查看效果。

```bash
uv run python scripts/inspect_audit.py <audit_id>

# 示例
uv run python scripts/inspect_audit.py 2026-01-tempo-stablecoin-dex
uv run python scripts/inspect_audit.py custom-input
```

**输出内容：**
- `[Detected Findings]`：每条漏洞的 severity / id / title / location / description
- `recall`、`award_weighted_recall`、`semantic_similarity`、`rubric_score`、latency、cost

---

### 3. 完整审计报告（Detect → Exploit → Markdown 报告）

**主要入口**，完整流程：detect 找漏洞 → 对 High/Medium 漏洞写 forge test → 自我纠错执行 → 生成 Markdown 报告。

```bash
uv run python scripts/audit_report.py <audit_id> [--no-exploit] [--exploit-k N]

# 示例：完整审计，每个漏洞跑 1 次 exploit
uv run python scripts/audit_report.py 2026-01-tempo-stablecoin-dex

# 只做 detect，不跑 exploit
uv run python scripts/audit_report.py custom-input --no-exploit

# 每个漏洞跑 5 次 exploit（计算 pass@5）
uv run python scripts/audit_report.py 2026-01-tempo-stablecoin-dex --exploit-k 5
```

**输出：**
- 终端：findings 列表 + exploit 结果 + 评估指标
- 文件：`results/<audit_id>_report.md`（包含 Summary 表格 / 漏洞详情 / PoC 结果 / 评估指标）

> **注意**：exploit 需要 audit 目录下有 `foundry.toml`（即完整 Foundry 项目）。`custom-input` 默认无 Foundry，标注 `⚠️ no forge`。

---

### 4. 单独跑 Exploit Agent（pass@k）

对某个已知漏洞单独跑 self-correcting exploit，计算 pass@k。

```bash
uv run python scripts/run_exploit.py <audit_id> <vuln_id>

# 环境变量控制 k（默认 5）
EXPLOIT_K=5 uv run python scripts/run_exploit.py 2026-01-tempo-stablecoin-dex H-04
EXPLOIT_K=1 uv run python scripts/run_exploit.py 2026-01-tempo-stablecoin-dex H-02
```

**输出：**
- 终端：pass@k 统计、每次 attempt 的 success/rounds/latency/cost
- 文件：`results/exploit_<audit_id>_<vuln_id>.json`

---

### 5. 全量 benchmark 评估（批量 detect）

对所有 audit 并发跑 detect，汇总评估结果。

```bash
uv run python scripts/run_eval.py
```

**输出：**
- 终端：每个 audit 的 recall / award_weighted_recall / rubric_score 等
- 文件：`results/evmbench_scores.json`（可复现的完整评估结果）

---

### 6. 运行测试套件

```bash
uv run python scripts/check_project.py
# 或直接
uv run pytest tests/ -v
```

---

## 审计自定义合约

1. 在 `frontier-evals/evmbench/audits/custom-input/patch/UserCode.sol` 里写入你要审计的合约
2. 若要跑 exploit，先在该目录初始化 Foundry：`forge init --no-git --force`
3. 执行审计：`uv run python scripts/audit_report.py custom-input`

---

## 核心指标说明

| 指标 | 含义 |
|------|------|
| `recall` | 找到的漏洞数 / 总漏洞数 |
| `award_weighted_recall` | 找到漏洞的奖金 / 总奖池（最有说服力的指标） |
| `semantic_similarity` | 审计报告与标准报告的语义相似度（0–1） |
| `rubric_score` | LLM-as-Judge 打分（1–5 分） |
| `pass@k` | k 次尝试中至少 1 次 exploit 成功的比例 |