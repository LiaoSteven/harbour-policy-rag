# Harbour Policy RAG 学习手册

这个作品把企业知识库拆成入库、检索、回答和评测四条可观察的链路。语料是虚构的香港运营制度，金额和流程只用于演示。可以先用默认数据走通，再在自己准备的脱敏文档上复验。

```mermaid
flowchart LR
    A[PDF DOCX Markdown TXT] --> B[解析与结构化切分]
    B --> C[SQLite 文档和段落索引]
    Q[已登录的用户提问] --> D[按角色过滤可见段落]
    C --> D
    D --> K[BM25]
    D --> V[稀疏向量余弦]
    K --> R[RRF 融合]
    V --> R
    R --> X[候选重排]
    X --> Y[证据门槛]
    Y --> Z[摘录或模型回答与引用]
```

## 1. 先跑一次完整请求

按 [README](../README.md) 启动。从浏览器选 **Taxi expenses**，点 **Find answer**。右边打开 **Candidate ranking**。将检索方式切换为 BM25、Vector、Hybrid 和 Hybrid + rerank，比较同一问题的首条结果与分数。再用 `How much can I claim for a cab ride?` 观察同义词如何改变排名。

源码从 [api.py](../policy_rag/api.py) 的 `POST /api/ask` 开始。浏览器请求认证后，服务读取当前角色可见的段落，调用检索，最后把答案、引用和候选都送回界面。

## 2. 把文档变成可定位的段落

读 [parsing.py](../policy_rag/parsing.py) 的 `parse` 及各格式入口。Markdown 按章节、段落和表格行切分。表格行带列名，避免金额与字段拆开。DOCX 按段落和表格块记录位置。PDF 保留页码，原生表格抽取后保留行号，图像页在启用 OCR 时读取文字。OCR 输出以页级文字进入索引，扫描表格的版面与行列需要人工核查。

读 [store.py](../policy_rag/store.py) 的 `Index.ingest`。文件名、权限和内容共同计算文档 ID，段落及特征同一事务提交。重传同一文件返回原有文档，修改内容会保留独立版本。练习时上传带两行数据的 Markdown 表格，问第二行的值，再比较相同内容重传的结果。

## 3. 拆开 BM25、向量、RRF 与重排

读 [search.py](../policy_rag/search.py)。BM25 适合字段名和术语，考虑词频、逆文档频率和段落长度。这里的向量分支将同义词和部分英中词汇映射到共同特征，再算余弦。RRF 相加的是名次倒数。每个分支只给前 24 个正分候选参与融合。重排在同一候选池内综合覆盖率、余弦和融合分。

试着移除一条同义词映射，用评测重跑同一个数据集。观察变化出在哪个模式及哪条用例。更大语料可进一步比较多语种预训练 embedding、ANN 索引和交叉编码器的延迟与召回。本项目使用 SQLite 与可解释的稀疏特征，便于在普通电脑上复现。

## 4. 验证授权与拒答路径

用 Staff 查询 `What is the Project Seaglass wire transfer threshold?`，再用 Analyst 重试。读 `Index.chunks` 的 SQL 条件和 `GET /api/chunks/{chunk_id}`。权限过滤排在打分之前，引用详情也重新检查该身份的访问权。

用 `What is the reimbursement limit for a hotel?` 对照的士报销，区分「候选相关」与「证据能回答问题」。服务先检查向量覆盖和关键概念，再决定是否引用。英文和中文分词策略不同，小语料上的证据阈值适用于演示，真实部署需要收集近邻负例并重新校准。

## 5. 重跑评测，理解每个指标

读 [evaluate.py](../policy_rag/evaluate.py) 的标注用例，并运行 README 的评测命令。每条可回答样本标出文档、段落及答案中的核对词，个别表格题还标了行位置。

- **Recall@3** 统计正确证据是否出现在前三条。
- **MRR@3** 用第一个正确结果的名次倒数奖励靠前的结果。
- **Grounded answer rate** 同时检查回答里的核对词和正确引文。
- **Abstention rate** 在拒答用例上独立计算，其中包含只有 Analyst 可读的政策。
- **Ragas ID-based context recall** 复核同一批标注的前三条证据覆盖，运行无需模型。它衡量检索命中，生成事实性仍需另建标注和评审。

[实际运行报告](evaluation.json) 保留了逐题结果。比较模式时保留相同语料、角色、题集与 cutoff。用新文档和人工标注做下一轮留出评测，才能判断策略能否泛化。 [Ragas 指标说明](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_recall/)

## 6. 配置边界与面试解释

- 默认演示使用本地摘录，运行时无需模型密钥。可通过 `POLICY_LLM_MODEL`、`POLICY_LLM_API_KEY`、`POLICY_LLM_BASE_URL` 启用模型综合。此时问题和经过权限过滤的证据会发给配置的提供方。输出引用编号经过校验，人工仍需检查综合句是否得到来源支持。
- 本地 SQLite 位于 `POLICY_DATA_DIR`，默认 `data/`。Docker 用命名卷保存。原文件以字节流解析，数据库保存提取的文本和索引。8 MiB/40 页等边界适合本地演示。处理不可信的大批量文档时需要独立解析进程、资源限制、恶意文件检测和生命周期管理。
- `POLICY_DEMO=0` 配合 `POLICY_STAFF_PASSWORD` 和 `POLICY_ANALYST_PASSWORD` 可换掉演示密码。服务默认用进程内密钥发一小时的令牌。显式配置 `POLICY_SIGNING_KEY` 可以跨启动保留签名。真实企业接入时需要 SSO、租户权限同步和审计策略。
- 面试可以从「权限如何作用在检索前」讲到「如何用无答案近邻验证拒答」，再打开评测逐题解释一个失败。报告中的数字来自虚构语料，请在简历中按这个范围表述。
