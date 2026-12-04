---
name: supplier-evaluation-report
description: Use for generating a 供应商评估报告 (供应商评估, 供应商准入, 合作伙伴评估, 供货能力评估). Directly connects to 6 MCP servers, confirms the subject, and produces an evidence-bound factual report without unvalidated custom scores or unsupported capacity conclusions.
---

# 供应商评估报告

## 定位

供应商 / 合作伙伴准入事实核查 skill。**直接连接 6 个 MCP server**（工商 / 风险 / 经营 / 渠道 / 工厂 / 招聘），确认主体后整理工厂平台字段、司法核验项和数据缺口；未知产能不转化为供货能力。

### 执行路径边界

- 默认 direct-mcp 路径仅发布可追溯事实和上游原始评分口径；不发布未经验证的自定义综合分、专项分或由平台字段直接推导的供货能力结论。
- `--reports-dir`、`--skills-dir`、`--no-direct-mcp` 会进入兼容保留的旧 `fusion_engine` 路径。该路径可能包含历史自定义评分，未完成本轮证据门禁验证，**不得用于供应商准入或低风险决策**。
- 两条路径不可混同；本说明中的主体确认、去自定义评分和司法冲突门禁仅保证默认 direct-mcp 最终出口。
- **按需开关直隐契约**：关闭的可选穿透模块（如 `--no-deep-probe`）必须在 Excel 打分卡、Word 评审备忘录与 HTML 交互看板中彻底隐藏，禁止展示“未启用 / 0 项”空壳。

## 分析前需求澄清（表单点选，内置猜想）

若用户仅提供候选供应商名称而未明确评审权重偏好或我方采购主体，**在拉取多域 MCP 数据前先发起一轮轻量表单澄清**（优先调用 `ask_question` 交互表单，每题首项内置 AI 猜想 `(推荐)`，用户点选即确认；若用户已提供完整条件或明确按默认执行，则跳过直接采用 `(推荐)`）：

1. **供应商准入评审场景（单选）**：`均衡型生产/设备制造供应商准入 (推荐)` / `强风控合规优先（金融/政企采购）` / `研发技术与定制交付导向`
2. **利益冲突排查对象（单选/填报）**：内置猜想采购方或选 `填写我方采购主体全称以排查隐性股权/高管利益冲突` / `暂不指定采购方，仅排查其历史合作甲方与同行关联 (推荐)` → 映射到 `--buyer-company` / `--peer-suppliers`
3. **L4 跨 MCP 扩展核验（多选，未选模块交付物直接隐藏）**：
   - `采购冲突/同行陪标穿透 + 标讯履历与高新资质核验 Top 10 (推荐)` → 未选传 `--no-deep-probe`

- **采样分页预算（单选，按需控制计费与统计置信度）**：`快速 1 页（默认初筛，--max-pages 1）` / `标准 5 页（推荐，兼顾复购/分布规律与成本，--max-pages 5）` / `深度 20 页（全量深挖，--max-pages 20）`。若单页截断样本 `< 30` 条，结论引擎自动将明细级发现标注为「样本观察」并在摘要提示扩页建议。

## MCP 回数第一步：数据质检与清洗加工（强制）

多域 MCP 回数后，**第一步必须先完成数据清洗与质检加工**：对标讯记录、渠道客户（兼容 `customName`/`customerName`）、资质证书、子公司与司法记录执行主体归一与去重，严格区分真实 `0` 与未知产能字段（`-`），写入 `data_source.data_hygiene` 后再执行履约承压测试与评分表组装。

## 查询成本与分页纪律（必读）

1. **每次调用、每一页都计费。** 想算总页数/总数不是拉全量的授权；没有明确预算时绝不自动翻到 total。
2. **先规划后调用。** 动手前先明确：报告需要哪些结论、每个结论需要哪些数据维度、要调哪些工具和参数、每接口必要页数、最大调用预算。总数未知时，第一页明细既是数据也是 total 发现，**同一页绝不付第二次费**。
3. **优先统计/画像/聚合接口。** 能由统计口径回答的不用明细接口；只取结论、图表、代表性记录或明确"全量/计数"需求所需的明细。只有用户真要求综合报告才跑全管线，绝不"因为工具存在就全调"。
4. **用 schema 允许且合理的大 pageSize，够了就停。** 在明确预算内取到所需证据/样本即停止；追加调用必须来自"缺结论"，而不是"想填满所有章节"。不得用样本分布冒充全量结论来省调用。
5. **同一任务内复用相同请求。** 相同 tool+参数只调一次（含第一页规划数据，一律复用）；渲染只用已落盘 JSON，不重跑 compose/MCP；不自动重试、不重复取统计/明细、不并行取相同数据。补充查询必须先列出具体缺口并复用已有记录。
6. **total_pages/remaining_pages 是按请求 pageSize 的估算。** 预算内短页但上游仍有剩余记录时继续翻页；只有稳定有效的 total 与实际扫描条数相等才算"完整"。错误、提前空页、重复页、total 漂移/缺失、超量都算"不完整"。预算或样本截停是部分采集，**绝不宣称全量**。禁止无关工具/维度调用。

预算不足以支撑关键结论时：先在报告中说明证据缺口与预计需要的额外页数，再请求扩大授权；不得悄悄降级结论，也不得擅自扩大计费范围。

### 分页实现口径

- `compose_fusion_report.py` 新增 `--max-pages N`（正整数，默认 1 页）；每接口的分页明细页数预算，非法值在任何真实调用前被拒绝。
- 直连模式下，分页明细接口（`risk_insight_court_hearings` 每页 ≤50、`risk_insight_consumption_restrictions` 每页 ≤50、`operation_insight_enterprise_rankings` 每页 ≤10、`channel_insight_channel_search` 每页 ≤50）走统一的 total 驱动采集：第 1 页同时用于分析与上游 total 发现，不重复计费；后续页仅在预算内按 total 规划翻页。
- 报告 `data_source.pagination` 与 `data_source.call_usage` 会披露每接口的上游 total、预计页数、实际请求页数、取得/未纳入条数与停止原因；`abstract`/`summary`/`caliber.limit` 同步可见。
- schema 受限的分页明细接口：`enterprise_get_enterprise_invest_info` 与 `enterprise_get_enterprise_main_person_info` 返回 resultList+total 但工具参数不含分页，保持单次调用并在报告中披露 total 与未纳入条数。
- 非分页接口保持单次调用不翻页：`risk_insight_litigation_risk_profile`、`risk_insight_penalties`、`risk_insight_business_anomalies`、`risk_insight_chattel_mortgage`、`channel_insight_channel_analysis`、`factory_insight_factory_profile` / `factory_insight_factory_capabilities` / `factory_insight_factory_product_stats`、`operation_insight_financing_info`、`operation_insight_business_scale`、`operation_insight_company_trends`、`recruitment_trend` / `recruitment_employer_profile`，以及主体模糊查询 `enterprise_get_keyword_search`。

## 与原子 skill 的区别

原子 skill 各自只连一个 MCP、产出单维度报告。本 skill 直连 6 个 MCP 拿原始数据，做交叉分析：

- **工厂平台字段与合规记录** — 分别呈现实际返回的产线、人员、设备及司法记录，不推断供货能力
- **账期公开标签与财务缺口** — 保留上游标签，同时明确其不能证明财务稳健或账期可控
- **渠道关联搜索事实** — 展示返回数量和关系核验状态，不作渠道竞争力或同行领先结论
- **产能证据边界** — 缺少核心产能字段时明确未知，不用招聘、产品数或规模标签代替

## 用户契约

1. 不要向用户索要 product_id、MCP 工具名、内部参数；只接受企业名称 / 统一信用代码 / 注册号。
2. 接受自然目标，自动补全企业全称、直连多 MCP、交叉分析。
3. 默认直连多 MCP；`--dry-run` 读缓存报告做交叉分析骨架；`--reports-dir` 走旧融合引擎。
4. 同时产出 facts-only HTML、Markdown、JSON；默认路径不生成雷达图或评分仪表盘。
5. 绝不打印密钥 / 签名 / token；默认 dry-run，真实查询需 MCP 配置完整。
6. 数据不足的维度如实标注，不臆造；空明细章节在 HTML/Markdown 及目录中整体跳过。

## 直连的 6 个 MCP

| MCP server | 工具 | 数据用途 |
| --- | --- | --- |
| enterprise-mcp-server | base_info / holders / invest / main_person | 工商基础、股权、关联方 |
| enterprise-risk-mcp-server | score / litigation / hearings / penalties / anomalies / restrictions / mortgage | 风险全景、诉讼结构 |
| enterprise-operation-mcp-server | business_scale / financing / trends / rankings | 经营规模、资本运作 |
| factory-channel-mcp-server | channel_analysis / channel_search | 渠道结构、供应商分析、同行对比 |
| factory-insight-mcp-server | factory_profile / factory_capabilities / product_stats | 工厂概况、产能设备、产品统计 |
| recruitment-mcp-server | trend / employer_profile | 招聘活跃度 |

## 交叉分析产出

| 产出 | 说明 |
| --- | --- |
| 事实指标 | 工商、司法、经营、工厂平台和招聘的可追溯公开字段 |
| 准入边界 | 主体确认状态、人工司法核验项、工厂归属和产能缺口；不生成自定义评级 |
| 跨维度洞察 | 供货风险 / 账期财务 / 渠道竞争力 / 产能匹配 |
| 明细章节 | 按实际有效数据动态生成；可能包括工商、工厂平台线索、渠道、司法、经营与招聘，空章节跳过 |

## 内容整理与语义审校（生成前必读）

按“原始值 → 规范标签/分类 → 证据位置”逐项整理，供应商结论不得越过字段证据：

1. **同行总数不是样本数。** 渠道 `financialStat.categoryCount` / `salesStat.categoryCount` 是“同行总数”，不得写成“财务/销售分类样本数”；`regCapitalRank` 是注册资本超过同行的数量，不是排名名次。
2. **地址与认证可读化。** 工厂 `factoryAddress` 的嵌套结构只保留省市区+详细地址，去掉重复拼接和 JSON 引号；`managementSystemCertification` 按上游条目逐项展示，不合并未确认的认证。
3. **股东口径。** 上市/股份公司可能返回“无限售流通股/限售流通股”等股份类别，必须在章节注中说明其不等同自然人股东名单。
4. **账期标签不推断财务。** “账期标签 低”是上游数据产品原始标签，不是账期风险低；缺少审计财务、现金流、应收账款账龄时不评价财务稳健。
5. **产能证据优先。** 产线/人员/设备/月产能未返回时写“不评价产能”，不得用渠道、招聘或工厂规模标签替代。
6. **招聘窗口不重复。** 当前在招与近三月同值时只作一个观察并注明窗口不可区分。
7. **主体、时间、冲突限定。** 工厂记录归属需信用代码/主体ID核验；主体未确认时全部记录只作检索线索；上游字段冲突并列标“待核验”。
8. **不新增事实、不删除风险。** 处罚、开庭、限高、空维度不删除；规则脚本只做整理，审校必须按下方门禁实际执行。

### 草稿 → AI 审校 → 最终交付

1. **采集一次，只出草稿**：本 Skill 的采集脚本（`compose_report.py` 或 `compose_fusion_report.py`，以脚本速查为准）在正常生成和 `--dry-run` 时都于写盘前标记 `data_source.semantic_review.status=pending`，产出 `output/draft.json` 与 `output/draft.html`/`draft.md`。后两者只是预览，不能交付；`apply_content_review`、`organize_report` 等确定性整理不等于实际 AI 审校。
2. **实际阅读再判断**：当前 AI 智能体打开 draft，逐项阅读 `subject`、`core_analysis`、`metrics`、`caliber`、`analysis_request`、`data_source`，按含义做标准化归类、3–5 句三层摘要和有证据的洞察；只引用本报告实际存在的 JSON Pointer，数字逐字取自所引 values，保留否定、最高/至少/至多、试用期/转正后、仅限/部分、疑似/待定/已失效等限定；无数据不生成事实或业务判断。
3. **准备审校请求**：`python scripts/review_report.py --input output/draft.json --request output/review-request.json`。该命令只读草稿，不调用 MCP、外部模型 API，也不新增查询。
4. **写回实际判断**：按请求的 `response_fields` 将逐句摘要、标准化和含 evidence 的洞察写入 `output/ai-review.json`；`source_sha256` 必须与请求一致。字段与 JSON Pointer 规则见 `references/report-output.md`。
5. **应用并核对成品**：`python scripts/review_report.py --input output/draft.json --review output/ai-review.json --output output/final/report.json --report-output output/final/report.html`；核对最终 JSON、HTML、Markdown（目录、图表、空章节）后才交付。不得停在审校请求文件，也不得另存手工润色件冒充最终报告。
6. **展示纪律**：空板块连标题和目录一起隐藏；真实 `0`/`False` 原样保留；失败或未查询只在口径限制中简述，不补 0、不推断“无风险”或“无数据”。空维度只影响展示，不从 `quality_report` 分母抹去未覆盖维度；AI 标准化/摘要是解释视图，不新增数据来源或源数据覆盖率。

- **渲染前置检查**：执行会产出含图表 HTML / PDF 的报告命令前，先验证 `node --version` 与本 skill 自带 `assets/vendor/echarts.min.js` 存在；内嵌静态 SVG 的生成需要 Node.js（推荐当前 LTS，无需 npm 包），缺失时报告生成明确报错。查看已生成的 HTML 与 Markdown 输出不需要 Node。

## 脚本速查
以下采集示例只生成待审校草稿（`data_source.semantic_review.status=pending`）；最终报告须按上方门禁用 `review_report.py` 生成。

```bash
# 默认：直连多 MCP 交叉分析（明细接口按默认 1 页预算采集并披露 total）
python scripts/compose_fusion_report.py \
  --enterprise "某公司" \
  --output output/供应商.json \
  --report-output output/供应商.html

# 明确扩大明细页数预算（每页计费，先规划结论与维度再定）
python scripts/compose_fusion_report.py \
  --enterprise "某公司" \
  --max-pages 3 \
  --output output/供应商.json \
  --report-output output/供应商.html

# dry-run：读缓存报告做交叉分析（不调真实 MCP）
python scripts/compose_fusion_report.py \
  --enterprise "某公司" \
  --dry-run \
  --output output/供应商.json \
  --report-output output/供应商.html

# 旧模式：聚合已有原子报告（fusion_engine）
python scripts/compose_fusion_report.py \
  --enterprise "某公司" \
  --reports-dir ../../reports_探迹 \
  --output output/供应商.json \
  --report-output output/供应商.html
```

## 输出字段

- `verdict` — 准入结论（recommendation / level / blockers / key_concerns / summary）。
- `specialty_scores` — 默认 direct-mcp 路径固定为空，不发布自定义评分。
- `metrics` — 事实指标卡；工厂平台实际字段不等于供货能力；上游原始风险分不是本报告综合评级，司法暴露时不展示正向等级。
- `insights` — 供应商场景跨维度洞察。
- `core_analysis.sections` — 按有效数据动态生成的事实明细；不含 gauge，空时 HTML/Markdown 与目录均不输出“核心分析”。


- MCP 返回的嵌套 JSON 字符串（如金额 `{"coinType":"人民币","value":430000000.0}`、地址 `{"city":"杭州市",...}`）必须解析为可读文本（如"4.30 亿 人民币"、"浙江省杭州市"），绝不在报告正文、表格或指标中输出原始 JSON 字符串。
- 报告所有章节标题、指标卡标签必须用中文；`core_analysis.sections` 的 `title` 字段必须中文，不可显示英文 key（如 `holders`、`investments`）。
- 指标值必须可读化：金额格式为"X 亿/万 + 币种"，地址拼接省市区，比率显示百分号。详见 `references/report-output.md` 的「数据格式约束」。

## 按需加载 references

- 报告结构规范：`references/report-output.md`。
- 历史评分参考（仅用于理解 legacy `fusion_engine`，默认 direct-mcp 不发布其分值）：`references/evidence-scoring.md`。
- 维度矩阵：`references/dimension-matrix.md`。

### 付费主体校验与批次

- 主体模糊查询也是付费请求，计入本任务调用次数并进入同一请求复用范围；存在多个候选或无法确认时立即停止其他维度查询，返回候选名称供选择，不能为不确定主体继续购买数据。显式企业标识不额外做名称模糊查询。
- 可分页标讯、开庭、限高和渠道明细采用接口允许的 50 条批次；企业上榜保持 schema 上限 10 条，减少相同采集范围的分页调用。预算仍为每数据源最多页数，不是全报告总调用次数。
- 招聘画像已包含趋势汇总所需字段，只购买一次同主体统计结果，在本地复用，不再另查招聘趋势工具。

<!-- DOMAIN_DELIVERABLES_SKILL_DOC -->
### 领域原生高价值交付物（Deliverables）

当传入 `--output` 或 `--report-output` 时，采集草稿与 `review_report.py` 终稿会在同目录自动生成下列领域原生交付物（写入 `payload["deliverables"]`）：

- `供应商准入透明加权打分卡_<主体>.xlsx`（``xlsx``）：5-Sheet 准入打分卡（供应商准入评审总览 / 可编辑透明加权打分卡 / 红线一票否决与合规核查 / 产能产线与渠道供货线索 / 履约压力测试与隐性关联排查），内置 `SUMPRODUCT` 公式与 1–5 分下拉校验
- `供应商准入评审备忘录_<主体>.docx`（``docx``）：5 章评审备忘录（合规红线核查 / 产线与渠道线索 / 加权评估框架 / 现场审厂验收清单 / 履约压力与采购冲突及同行陪标排查），通过 OOXML Schema 校验
- `供应商准入交互打分看板_<主体>.html`（``board_html``）：纯离线交互打分看板（支持权重即时调优 + L3 履约承压与 L4 采购方/同行隐性关联排查表 + 静态 `<svg>` 保底），零外部 CDN

- **控制参数**：`--no-deliverables` 可跳过上述扩展交付物生成；`--buyer-company <全称>` 与 `--peer-suppliers <逗号分隔>` 联动 L4 采购方利益冲突与同行疑似陪标穿透（`--probe-top` 默认 `10`，可用 `--no-deep-probe` 关闭）。
- **反幻觉边界**：仅提供客观合规证据、交叉关联证据链与透明权重框架，未填采购委员会人工评分前不自动输出“准入通过/淘汰”结论。
