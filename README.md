# 供应商准入评审与多候选比选（`supplier-evaluation-skill`）

提供单家供应商准入评审和多家供应商比较。报告包含准入风险、证照有效期、产线与供货资料、采购方利益冲突和子公司司法记录。交付 Word 评审备忘录与 `data.json`。

## 核查内容

- **司法及处罚记录**。分别列出当前及近12个月风险与更早的已结记录，并区分供应商自身被申请破产和其作为债权人对下游债务人的申请。
- **证照有效期及续证**。核对高新技术企业认定、排污许可证、企业资质和管理体系认证，列出90日内到期、91至180日内到期及已过期且未见续证的证照。
- **候选供应商比较**。使用 `--peer-suppliers`（别名 `--peers` / `--compare`）比较候选，报告列出综合参考得分、首选及备选建议。
- **采购方利益冲突**。比对第1至4级股东、实际控制人、董事监事高管、登记地址及电话，排除港股通及公募基金等公开托管账户。

## 一句话安装

### 给智能体的一句话安装指引（旷湖 SKILL 平台）

将下方整段复制给你的 AI 智能体，仅替换最后一行的 Token 即可完成安装、配置并按需正式执行真实查询：

```text
请帮我安装并配置 supplier-evaluation-skill：
1. 阅读并遵循本 Skill 的 SKILL.md 与 README.md，仓库地址按网络环境二选一：
   国外环境：https://github.com/handaas/supplier-evaluation-skill
   国内环境：https://gitee.com/handaas/supplier-evaluation-skill
   按当前环境规范安装到实际包含 SKILL.md 的目录；保留已有配置，不默认全局注册。
2. 使用旷湖 SKILL 平台在线 MCP：按本 README「运行环境与接入说明」配置所需多域地址变量（ENTERPRISE_MCP_URL、ENTERPRISE_RISK_MCP_URL、ENTERPRISE_OPERATION_MCP_URL、FACTORY_CHANNEL_MCP_URL、FACTORY_INSIGHT_MCP_URL、RECRUITMENT_MCP_URL、BIDDING_MCP_URL、QUALIFICATION_MCP_URL；平台返回地址优先）；不部署本地 MCP，不索要 INTEGRATOR_ID / SECRET_ID / SECRET_KEY。
3. 将下方提供的完整 SUPPLIER_EVALUATION_MCP_TOKEN 仅作为本 Skill 专属环境变量 SUPPLIER_EVALUATION_MCP_TOKEN 注入运行 Python 的进程（支持各域独立 Token 覆盖），不要配置或复用其他共享或跨 Skill 令牌变量；环境变量必须真正到达该进程，原样保留逗号等字符，不拆分、不解码、不放进 URL、不手动加 Bearer，不写入仓库、README、SKILL.md、示例配置、报告或终端历史，也不回显 Token 或原始鉴权错误。
4. 按本指引正式执行真实查询：使用 collect_data.py --build 按业务场景生成 Word 专报（.docx）、结构化 data.json，并通过 verify_gate.py 完成交付质量验收。安装依赖后在 Skill 目录运行 scripts/install_charts.py 校验离线 ECharts（隔离网络可用 --from-dir 指定本地资源目录），生成离线图表需要 Node.js，Word 高清图谱嵌入需本机可用 Chromium / Chrome / Edge。
5. 仅返回脱敏结果：安装目录、服务连接与工具元数据状态、真实查询数据范围与交付文件路径；缺少地址或 Token 时明确指出缺失项。

SUPPLIER_EVALUATION_MCP_TOKEN：<在此粘贴本人在旷湖 SKILL 平台获取的 supplier-evaluation-skill 专属完整 Token>
```

### 命令行手动安装与环境变量配置

```bash
python3 -m pip install -r supplier-evaluation-skill/requirements.txt
python3 supplier-evaluation-skill/scripts/install_charts.py

# （可选）配置远程多域在线 MCP 服务地址与专属令牌；未配置时自动连接本地 handaas-mcp-server
export ENTERPRISE_MCP_URL="https://mcp.handaas.com/enterprise/enterprise_bigdata"
export ENTERPRISE_RISK_MCP_URL="https://mcp.handaas.com/enterprise_risk/enterprise_risk_insight"
export ENTERPRISE_OPERATION_MCP_URL="https://mcp.handaas.com/operation_insight/operation_insight_bigdata"
export FACTORY_CHANNEL_MCP_URL="https://mcp.handaas.com/factory_channel/channel_insight"
export FACTORY_INSIGHT_MCP_URL="https://mcp.handaas.com/factory_insight/factory_insight_bigdata"
export RECRUITMENT_MCP_URL="https://mcp.handaas.com/recruiting/recruiting_bigdata"
export BIDDING_MCP_URL="https://mcp.handaas.com/bidding/bidding_bigdata"
export QUALIFICATION_MCP_URL="https://mcp.handaas.com/qualification/qualification_bigdata"
export SUPPLIER_EVALUATION_MCP_TOKEN="<你的专属令牌>"
```

独立检出时从 Skill 根目录运行同一组命令，路径去掉前面的 `supplier-evaluation-skill/` 前缀即可。隔离网络可用 `python3 scripts/install_charts.py --from-dir <本地图表资源目录>` 校验并安装 ECharts 及许可证；图表生成和成品查看均支持离线。

> **令牌安全提示**：专属 `SUPPLIER_EVALUATION_MCP_TOKEN`（及按需配置的各域 `*_MCP_TOKEN`）由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，**切勿提交到 Git 代码仓库、写入 URL、日志或对话记录中**；如发生泄露请立即轮换。

## 运行环境与接入说明

- **运行依赖**：Python 3.10+（核心依赖见 [requirements.txt](requirements.txt)）；Node.js（推荐当前 LTS，用于本地 ECharts 静态 SVG 预渲染及 HTML 内联脚本校验；查看已生成成品无需 Node.js）；Word 专报依赖 `python-docx` 与 `Pillow`（本地生成 A4 场景封面插图），2x 高清图表通过 Playwright Chromium 或本机 Chrome / Edge 确定性软件渲染；若尚未安装浏览器，可执行 `python3 -m playwright install chromium`。
- **多域远程在线接入（推荐）**：本融合 Skill 通过 `scripts/multi_mcp_client.py` 并行直连 8 个业务域 MCP 服务：工商与股权（`ENTERPRISE_MCP_URL`）、企业风险（`ENTERPRISE_RISK_MCP_URL`）、企业经营（`ENTERPRISE_OPERATION_MCP_URL`）、渠道供应链（`FACTORY_CHANNEL_MCP_URL`）、工厂产能（`FACTORY_INSIGHT_MCP_URL`）、招聘用工（`RECRUITMENT_MCP_URL`）、招投标（`BIDDING_MCP_URL`）、资质认证（`QUALIFICATION_MCP_URL`）。统一通过 `SUPPLIER_EVALUATION_MCP_TOKEN` 提供专属令牌（也支持按域单独设置对应 `*_MCP_TOKEN` 覆盖），且客户端直接读取进程环境变量。
- **本地 STDIO 联调（可选）**：未配置对应域的远程 URL 时，通过 `scripts/mcp_server_wrapper.py` 自动拉起同级 `handaas-mcp-server` 下对应服务，网关凭据仅留在服务端 `.env` 中；可使用 `MultiMcpClient` 逐域检查 `list_tools` 元数据。
- **查询边界与质量口径**：传入 `--dry-run` 仅使用离线样例验证链路、不消耗接口额度；省略 `--dry-run` 且连接配置就绪时将发起真实业务查询。所有示例命令中的 `output/` 路径均为本机输出目录，不包含在远端 Git 仓库中；`data.json` 在 `data_source.quality_report` 中分列章节覆盖率（`section_coverage_pct`）、各范围明细覆盖（`detail_coverage`）与字段完整率（`field_completeness`），并在 `data_source.call_usage` 记录调用统计与 `BILLING_UNKNOWN` 保护状态；分页与断点环境变量支持 `HANDAAS_TAIL_PAGES`（0–10，调整满足条件时的尾页补采上限）、`HANDAAS_STRATIFIED_PAGES=1`（超百页大样本场景按位置分段抽样）、`HANDAAS_CHECKPOINT_BATCH`（同自然日同条件复用已校验分页断点，存放在本机 `output/.page-checkpoints/`）。
- **Word 跨平台版式与零截断门禁**：Word 专报采用场景化 A4 全出血封面、跨平台无衬线字体回退链（`微软雅黑` → `PingFang SC` / `Noto Sans CJK SC`，避免 macOS/Linux 字体变形）与分句完整性保护；每次构建由 `scripts/verify_gate.py` 自动核验文件组合、图文一致、括号闭合、无截断残尾与零内部工程术语泄露。

## 使用方法

### 1. 离线验证单家和多家候选情况

```bash
python3 supplier-evaluation-skill/scripts/collect_data.py \
  --enterprise "示例候选供应商A" \
  --peer-suppliers "示例候选供应商B,示例候选供应商C" \
  --buyer-company "示例核心采购方股份有限公司" \
  --dry-run \
  --output-dir supplier-evaluation-skill/output/dry_demo \
  --build
```

### 2. 真实单家供应商准入评审（含采购方利益冲突核查）

```bash
python3 supplier-evaluation-skill/scripts/collect_data.py \
  --enterprise "宁德时代新能源科技股份有限公司" \
  --buyer-company "比亚迪股份有限公司" \
  --output-dir supplier-evaluation-skill/output/supp_byd_catl \
  --build
```

### 3. 比较多家候选供应商

```bash
python3 supplier-evaluation-skill/scripts/collect_data.py \
  --enterprise "宁德时代新能源科技股份有限公司" \
  --peer-suppliers "惠州亿纬锂能股份有限公司,国轩高科股份有限公司" \
  --buyer-company "比亚迪股份有限公司" \
  --output-dir supplier-evaluation-skill/output/supp_peers_catl_eve_gotion \
  --build
```

### 4. 检查交付文件

```bash
python3 supplier-evaluation-skill/scripts/verify_gate.py \
  supplier-evaluation-skill/output/supp_peers_catl_eve_gotion
```

## 输出文件

全部场景均产出两项最终交付物（不输出 `.html` / `.xlsx` / `.md` / `.pdf`）：

- **Word 准入评审备忘录（`供应商准入评审备忘录_<企业>.docx`）**。包括准入建议、司法及处罚记录、证照到期与续证、多候选供应商比较、现场审核清单及数据范围和术语附录。
- **结构化数据包（`data.json`）**：完整结构化分析数据、`data_insights`、`risk_dual_track`、`cert_expiry`、`peer_comparison` 与 `quality_report`。

> 编译完成后运行 `verify_gate.py`，检查交付文件组合、Word 内容和图表、附录，以及与数据包的一致性。

### 快速查看示例交付物

全部业务场景示例成品已整理在 [examples/README.md](examples/README.md)，点击下方链接可直接快速查看：

| 示例场景 | 模式 | 快速查看 |
| --- | --- | --- |
| 宁德时代新能源科技股份有限公司 供应商评估报告 | `enterprise` | [Word](examples/supp_byd_catl/供应商准入评审备忘录_宁德时代新能源科技股份有限公司.docx) · [JSON](examples/supp_byd_catl/data.json) · [说明](examples/supp_byd_catl/README.md) |
| 宁德时代新能源科技股份有限公司 供应商评估报告 | `enterprise` | [Word](examples/supp_peers_catl_eve_gotion/供应商准入评审备忘录_宁德时代新能源科技股份有限公司.docx) · [JSON](examples/supp_peers_catl_eve_gotion/data.json) · [说明](examples/supp_peers_catl_eve_gotion/README.md) |

## 目录结构与延伸阅读

```text
supplier-evaluation-skill/
├── README.md                      # 安装、配置与使用指南
├── PRODUCT_README.md              # 面向业务用户的产品介绍与场景说明
├── SKILL.md                       # 智能体使用契约、场景路由与写作规范
├── requirements.txt               # 本 Skill 独立运行依赖
├── agents/openai.yaml             # 智能体元数据定义
├── assets/config.example.json     # 脱敏示例配置
├── examples/                      # 业务场景示例交付物与说明（见 examples/README.md）
├── references/
│   ├── deliverable-spec.md        # 交付物规格说明
│   ├── dimension-matrix.md        # 维度矩阵
│   └── evidence-scoring.md        # 证据评分模型
└── scripts/
    ├── collect_data.py            # 数据采集、清洗、建模与 data.json 生成
    ├── build_deliverables.py      # 按场景清单离线编译交付物
    ├── verify_gate.py             # 交付物结构、图文、零截断与防泄露门禁
    ├── install_charts.py          # 离线 ECharts 校验与安装
    ├── multi_mcp_client.py        # 多域 MCP 并行直连客户端
    └── mcp_server_wrapper.py      # 本地 STDIO 服务安全启动器
```

- [使用流程、意图路由与执行契约（SKILL.md）](SKILL.md)
- [产品介绍与业务场景说明（PRODUCT_README.md）](PRODUCT_README.md)
- [业务场景示例交付物总览（examples/README.md）](examples/README.md)
- [交付物规格说明（`supplier-evaluation-skill`）](references/deliverable-spec.md)
- [维度矩阵](references/dimension-matrix.md)
- [证据评分模型](references/evidence-scoring.md)
