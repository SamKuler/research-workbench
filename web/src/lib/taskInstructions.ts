export const AGENT_INSTRUCTIONS_TEMPLATE = `## 实验目标与范围
- 说明本次实验需验证的假设、数据集与基线对照组

## 运行命令与环境
- 执行入口：
- 关键参数与随机种子：

## 预算与分项上报要求
- 执行中定期调用 \`run.heartbeat(...)\` 上报进度与 \`usage_breakdown\`
- 若代理接口不返回金额，保持 \`cost_usd=None\` 由项目费率表自动估算

## 交付标准与验收
- 必交结果（指标、表格、图表或附件）与完成判定标准`;
