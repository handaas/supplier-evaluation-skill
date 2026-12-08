# 供应商准入评审与多候选比选（`supplier-evaluation-skill`）

面向采购寻源、供应链管理与风控团队，对单家或多家候选供应商开展红线否决核查、6 维加权评分、资质与产线验证及关联利益冲突排查，输出评审网页看板、A4 PDF 报告、带封面与统计图的 Word 准入备忘录、可编辑公式 Excel 打分卡（支持多候选供应商横向比选）、文字速报及 `data.json`。

## 一句话安装

```bash
pip install -r supplier-evaluation-skill/requirements.txt

# （可选）配置远端各业务域 MCP 服务地址与令牌；未配置时自动连接本地 handaas-mcp-server
export ENTERPRISE_MCP_URL="https://mcp.handaas.com/enterprise/enterprise_bigdata"
export ENTERPRISE_MCP_TOKEN="<你的专属令牌>"
```

> **令牌安全提示**：专属 `*_MCP_TOKEN` 由你妥善保管，仅通过受控环境变量或客户端密钥设置注入，请勿写入 URL、代码仓库、日志或对话记录中，如发生泄露请立即轮换。

## 使用方法

### 1. 离线样例快速验证（含多候选比选）

```bash
python3 supplier-evaluation-skill/scripts/collect_data.py \
  --enterprise "示例候选供应商A" \
  --peer-suppliers "示例候选供应商B,示例候选供应商C" \
  --dry-run \
  --output-dir supplier-evaluation-skill/output/v2/dry_demo \
  --build
```

### 2. 真实多候选供应商横向比选定标（含 PDF 与 Word）

```bash
python3 supplier-evaluation-skill/scripts/collect_data.py \
  --enterprise "宁德时代新能源科技股份有限公司" \
  --peer-suppliers "惠州亿纬锂能股份有限公司,国轩高科股份有限公司" \
  --buyer-company "比亚迪股份有限公司" \
  --output-dir supplier-evaluation-skill/output/v2/supp_compare \
  --build --pdf
```

### 3. 交付质量检查

```bash
python3 supplier-evaluation-skill/scripts/verify_gate.py \
  --dir supplier-evaluation-skill/output/v2/supp_compare
```

## 输出文件

- `供应商准入评审看板_<企业>.html` / `.pdf`：含评分分布、风险结构与多候选横向对比图表。
- `供应商准入评审备忘录_<企业>.docx`：含单页封面、执行摘要、嵌入式高清统计图与比选总表。
- `供应商准入透明加权打分卡_<企业>.xlsx`：含可编辑加权打分公式与「多候选供应商横向比选总表」。
- `供应商评审速报_<企业>.md`：精简结论与核心核查项。
- `data.json`：结构化分析数据包。
