# 供应商评估报告内容规范（事实版）

默认 direct-mcp 只整理工商、风险、经营、渠道、工厂、招聘六类公开事实，不生成自定义综合分或准入评级。

## 一、章节与字段

1. 查询对象与口径：主体确认、匹配方式、覆盖数据源、时间、局限。
2. 数据总览：风险、投资、处罚、资本、融资、账期标签、招聘、开庭、股东、成立年限；每项带口径提示。
3. 核心分析：供应商概况、工厂平台线索、渠道事实、股东、对外投资、风险维度、开庭/处罚明细、经营、招聘；空章节跳过。
4. 代表性记录：只复述同报告事实。
5. 特征与洞察：证据字段 + 解释 + 边界。
6. 数据口径与来源。

## 二、内容整理（原始值 → 标签 → 证据）

| 原始字段 | 规范展示 | 证据位置 | 禁止 |
| --- | --- | --- | --- |
| `factoryAddress` | 省市区 + 详细地址，去重去引号 | `se_profile.工厂地址` | 输出 dict/JSON 字符串 |
| `managementSystemCertification` | 按上游条目逐项列出 | `se_factory_platform_clues` | 输出 list 的 Python 表示 |
| `financialStat.categoryCount` | 财务维度同行总数 | `se_channel` | 写成“财务分类样本数” |
| `salesStat.categoryCount` | 销售维度同行总数 | se_channel | 写成“销售分类样本数” |
| `regCapitalRank` | 注册资本超过同行的数量 | se_channel（如展示） | 当作名次/排名 |
| `accountPeriodRisk` | “低（上游原始标签）” | metrics / insight | 推断账期风险低或财务稳健 |
| `assemblyLine` / 人员 / 设备 / 月产能 | 缺一项写一项 | se_factory_platform_clues | 用渠道/招聘替代产能 |
| `recruitingCurrentCount` / `LastThreeMonthCount` | 同值时合并观察并注明窗口不可区分 | se_recruitment | 当作两个独立信号 |
| `holders` | 股东名称/股份类别原样展示 | se_holders note | 把股份类别写成自然人股东 |

- 英文 key 转中文标签；金额、比例、日期保留上游精度；未知写“未返回”，不得写成 `0`。
- 渠道搜索返回条数与目标法人的关系未逐条确认，不得写成覆盖能力或渠道领先。

## 三、语义审校门禁

1. **相关性**：工厂平台字段、渠道统计、招聘数量只作线索；供货能力必须有产能字段，财务稳健必须有审计财务/现金流指标。
2. **主题归类**：同行总数、样本数、目标记录数分别归类；不得把同行规模当作本企业证据。
3. **同义合并**：仅在上游明确别名或字段含义一致时合并；不确定时保留原名并标“待核验”。
4. **主体口径**：工厂记录归属需信用代码/主体ID核验；主体未确认时全部记录只作“同名检索线索”。
5. **时间口径**：账期标签、招聘窗口、处罚/开庭日期分别标注；历史记录不得写成当前状态。
6. **冲突处理**：上游总量、明细、标签不一致时并列展示并写“待核验”，不擅自择一。
7. **置信度**：样本、单页预算、未纳入条数必须披露；不得把渠道统计当本企业全量。
8. **保留风险**：行政处罚、开庭、限高、空维度不删除；不得用融资轮次或注册资本抵消司法/合规风险。

## 四、AI 审校交付门禁（草稿 → final）

`compose_*` 正常生成与 `--dry-run` 只产出草稿：JSON 标记 `data_source.semantic_review.status=pending`，同名 HTML/Markdown 带“数据草稿（待AI语义审校）”提示，不能交付。`apply_content_review`/`organize_report` 是确定性整理，不是 AI 审校。

```bash
python scripts/review_report.py --input output/draft.json --request output/review-request.json
# 当前 AI 阅读请求中的 report 后写 output/ai-review.json
python scripts/review_report.py --input output/draft.json --review output/ai-review.json \
  --output output/final/report.json --report-output output/final/report.html
```

请求含 `source_sha256`、`report`、`visible_section_keys`、`instructions`、`response_fields`；响应：

```json
{
  "source_sha256": "<与请求一致>",
  "summary": [{"text": "逐句摘要", "sources": ["/core_analysis/..."], "kind": "fact"}],
  "normalizations": [{"sources": ["/core_analysis/..."], "category": "类别", "normalized": "规范表达", "evidence": "原文摘录", "reason": "理由"}],
  "insights": [{"feature": "特征", "evidence": "证据摘录", "interpretation": "解读", "sources": ["/metrics/0"]}]
}
```

- `source_sha256` 必须与请求一致；不一致须重新请求，不能沿用旧判断。
- `sources` 使用 JSON Pointer，只能指向本报告实际存在的 `/subject/…`、`/core_analysis/…`、`/metrics/…`、`/caliber/…`、`/data_source/…`、`/analysis_request/…`；`/core_analysis/sections`、`/data_source/semantic_review` 与旧 `abstract`/`summary`/`insights` 不是事实依据。
- 每项至少一个来源且不能重复路径；同一来源可支持多项判断；不能借其他企业、案例、记录或常识补本记录。
- `summary` 写 3–5 句有信息量的逐句摘要，`kind` 只能是 `fact`/`interpretation`/`limitation`；无数据依据只能写 `limitation`。`normalizations` 是独立视图，原文不改写；`evidence` 必填，由当前 AI 选择简洁可读的原文摘录作为“原文依据”列，并由同项 `sources` 支撑，完整原值仍保留在 draft/request 与来源 SHA 记录中；必须保留否定、最高、至少、至多、试用期、转正后、仅限、部分、疑似、待定、已失效等限定；不同主体、互斥金额或比例不能合并；没有实际归类需要时可为空；`insights` 的 `feature`、`evidence`、`interpretation` 都须由同一 `sources` 支撑；`evidence` 是实际 AI 写的简洁可读证据摘录，保留来源数字、单位与限定。
- 所有文本（含 `normalized`、`category`、`reason`、`evidence`、洞察）中的数字必须逐字出现在所引 values 中，不新造派生数字、不改精度；需要派生指标先在脚本计算再引用。
- 只使用本次数据，不调用 MCP/外部模型 API/新增查询。应用后 `status=reviewed` 并记录来源 SHA-256、原 `generated_at`、审校时间与判断证据；原查询时间和原件不变。`summary` 写入 `abstract`/`summary`/`executive_summary`，`normalizations` 写入 `core_analysis.ai_normalization`（独立表格），`insights` 写入 `insights`；原始字段不改写。

**展示与交付**：空板块连标题和目录一起隐藏，但只能影响展示，不能从 `quality_report` 分母抹去未覆盖维度或提高覆盖率；真实 `0`/`False` 保留，缺失/未查询不等于 0；失败只写口径限制，不推断“无风险”。AI 标准化/摘要是解释视图，不新增数据来源或覆盖率。核对最终 JSON/HTML/Markdown 后才交付；请求文件、草稿或手工润色件不算完成。

## 五、离线复核

`compose_direct.apply_content_review(report, calls=None)` 对冻结报告做纯本地整理：格式化工厂地址与认证列表，把 `categoryCount` 改标为同行总数，补写股东股份类别说明、招聘窗口提示与账期标签口径，修正风险等级措辞。不调用 MCP，不改证据文件。

正常生成 `compose_direct.build_direct_payload`（`compose_fusion_report.py` 默认直连模式）在返回前调用同一函数，JSON/HTML/Markdown 使用同一整理结果；重复调用保持幂等。整理只重算章节填充数并保留构建时声明的章节总数，缺失维度不会被折叠成 100% 覆盖；`data["calls"]` / `_meta["calls"]` 存在时作为既有调用证据传入，不触发二次查询。

审校复核：完整保留有来源的摘要句子及采集层“数据缺口／主体解析受阻”提示；重审不得引用 `/core_analysis/ai_normalization` 等既有 AI 视图作为原始证据。HTML 与 Markdown 应使用一致的样本数量、趋势顺序及数据列，单元格中的竖线和换行不得破坏表格结构。

<!-- DOMAIN_DELIVERABLES_REFOUT_DOC -->
## 领域原生交付物契约

除统一骨架报告外，`compose_*.py` 在 `prepare_draft()` 后与 `review_report.py` 在 `apply_review()` 后均会在同目录触发领域交付物渲染，并将元数据写入顶层 `deliverables` 列表（每项含 `kind` / `path` / `title`）：

- **`供应商准入透明加权打分卡_<主体>.xlsx`**（`deliverables[].kind = "`xlsx`"`）：5-Sheet 准入打分卡（供应商准入评审总览 / 可编辑透明加权打分卡 / 红线一票否决与合规核查 / 产能产线与渠道供货线索 / 履约压力测试与隐性关联排查），内置 `SUMPRODUCT` 公式与 1–5 分下拉校验。
- **`供应商准入评审备忘录_<主体>.docx`**（`deliverables[].kind = "`docx`"`）：5 章评审备忘录（合规红线核查 / 产线与渠道线索 / 加权评估框架 / 现场审厂验收清单 / 履约压力、资质标讯与采购冲突及同行陪标排查），通过 OOXML Schema 校验。
- **`供应商准入交互打分看板_<主体>.html`**（`deliverables[].kind = "`board_html`"`）：纯离线交互打分看板（支持权重即时调优、红线门禁与 L3/L4 履约承压及利益冲突排查 + 静态 `<svg>` 保底），零外部 CDN。

- **开关与依赖**：需安装 `openpyxl`、`python-docx`（及本机 Node.js 用于静态 SVG 预渲染）；支持 `--no-deliverables`、`--buyer-company`、`--peer-suppliers`、`--probe-top 10` / `--no-deep-probe`。
- **离线与空值保底**：所有 Office 产物需通过 OOXML Schema 校验；所有 HTML 交付物零外部 CDN，稀疏/空数据回退渲染真实证据覆盖率仪表盘 `<svg>`，不编造业务数值。
- **领域防幻觉底线**：仅提供客观合规证据与透明权重框架，未填采购委员会人工评分前不自动输出“准入通过/淘汰”结论。
