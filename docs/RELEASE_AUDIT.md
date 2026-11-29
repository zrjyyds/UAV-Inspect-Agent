# 发布审计报告（RELEASE AUDIT）

- 日期：2026-11-29
- 来源：远程 `/opt/uav-inspect-agent`（冻结 HEAD `28eb60c`）与本地 `local_agent`（冻结 HEAD `bb06b88`）
- 发布目录：`D:\基于三维语义感知与agent的无人机自主巡检系统\release\UAV-Inspect-Agent`
- 本地发布提交：`490f129`

## 1. 打包方式：白名单快照（未推送原始仓库历史）

原始两个研发仓库保持不动。发布目录由白名单复制生成，之后 `git init` 建立**全新单提交历史**，
因此不含任何原始提交历史、分支或开发日志。

**纳入**（101 个文件，1.2 MB）：

| 目录 | 内容 |
|---|---|
| `agent/` | 本地 Agent：agent_core / remote_client / config_store / server / start.ps1 / stop.ps1 / web 页面 |
| `robot/` | 远程机器人端：d2_03 工具与感知模块、p2_tsfile、p3_web 工作台页面、tools 关键脚本、configs |
| `docs/` | 架构、部署、使用、评价、工程笔记、研发笔记 + 5 张产品截图 |
| `tests/` | 核心单元测试（proc_guard、安全清理 lint、motion_verify 等） |

**排除**：`outputs/` 全部产物、`data/`、`bags/`、`*.bag *.pcd *.tsfile *.npz *.pth`、
`.agent_secret*`、`*.dpapi`、`robot_tool_token*`、`agent_config.json`、`__pycache__`，
以及全部 `D2_*.md` 研发/事故/门禁报告。

## 2. 敏感信息扫描结果（最终版）

| 检查项 | 结果 |
|---|---|
| DeepSeek API Key / `sk-*` | 未发现 |
| RPC 令牌 / Bearer token | 未发现 |
| DPAPI 密钥文件 | 未发现 |
| 私钥材料（`BEGIN * PRIVATE KEY`） | 未发现 |
| 内部绝对路径 `/workspace/code/as-24-zrj` | 已全部替换为 `/opt/uav-inspect-agent` |
| Windows 绝对路径 `D:\基于…` | 已全部替换为 `$PSScriptRoot` / `<本仓库>` |
| 私有服务器地址 / 账户 | 改为环境变量 `$env:UAV_SSH_HOST` / `$env:UAV_REMOTE_ROOT` |
| 原始数据（bag/pcd/tsfile/npz/pth） | 未发现 |
| 模型权重 | 未发现 |

最终复扫输出：**CLEAN**。

## 3. 第三方许可

| 组件 | 许可 | 使用方式 |
|---|---|---|
| ROS Noetic / PX4 / Gazebo / MAVROS | BSD-3 / Apache-2.0 / Apache-2.0 | 运行时依赖，未复制源码 |
| A-LOAM | MIT（上游） | 以外部工程方式调用，未包含其源码 |
| ResPointNet++ | 学术用途 | 未包含源码与权重，仅引用其网络设计结论 |

本仓库仅包含本项目自行编写的代码、文档与截图。

## 4. 校企合作成果公开范围

本项目涉及工业点云数据集（第三方提供）。发布内容**不含**：

- 原始数据集的任何样本、标签或统计明细；
- 模型权重与训练产物；
- 客户/合作方名称与场景标识。

仓库保持 **Private**，未经 Owner 明确授权不转 Public。

## 5. 已知限制（面向展示的诚实边界）

- 仿真原型：全部飞行在 Gazebo + PX4 SITL 内完成，未连接真实无人机；
- 语义分割的类别 ID 与设备名称映射未核验，无人机实测域精度仍在评估；
- 运动包络限制为水平 0.5 m、高度 0.3–1.0 m，仅支持小范围局部巡检；
- 自动语义标注与高精度三维标定仍处实验阶段。

## 6. 复核方法

```powershell
cd release\UAV-Inspect-Agent
Get-ChildItem -Recurse -File -Include *.py,*.ps1,*.js,*.html,*.json,*.md |
  Select-String -Pattern 'sk-[A-Za-z0-9]{16,}|secret-TEST|BEGIN .*PRIVATE KEY|/workspace/code/as-24-zrj|D:\\基于'
git ls-files | Measure-Object
```
