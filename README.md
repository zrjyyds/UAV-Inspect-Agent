# UAV-Inspect-Agent

**面向工业场景的无人机具身智能巡检系统** —— 自然语言下令，Agent 自主完成环境查询、路径规划、仿真飞行与巡检报告。

一个可运行的完整原型：本地 LLM Agent 负责高层决策，远程机器人服务负责确定性执行，中间通过受控的 SSH 工具通道连接。

<p align="center">
  <img src="docs/screenshots/01-agent.png" width="900" alt="Agent 智能巡检"/>
</p>

**技术栈**

`LLM Agent (Function Calling)` · `Python` · `ROS Noetic` · `PX4 SITL` · `Gazebo` · `MAVROS` · `A-LOAM` · `PointNet++` · `aiohttp` · `Three.js / Canvas 3D` · `TsFile` · `Windows DPAPI`

---

## 五个核心模块

### 1 · Agent 智能巡检

用自然语言下达巡检任务，Agent 自主选择工具、读取真实数据、多轮执行并生成带证据的巡检报告。工具调用过程、参数与结果来源在界面中完整可见，语义模型未通过质量验收时会被安全门禁拒绝而不是编造结论。

<p align="center"><img src="docs/screenshots/01-agent.png" width="880" alt="Agent 智能巡检"/></p>

### 2 · 无人机数据采集

Gazebo 场景中驱动 PX4 仿真机体自主起飞、悬停、飞航点并安全降落，同步采集激光雷达点云与飞控状态。界面可回放任一次采集记录，并在三维空间中查看累计点云与语义着色。

<p align="center"><img src="docs/screenshots/02-capture.png" width="880" alt="无人机数据采集"/></p>

### 3 · 数据存储与查询

统一的数据资产平台：ROS Bag、TsFile 时序索引、PCD 点云统一编目，支持按类型、文件名、实验、场景、日期组合检索与分页；可查询 Bag 内部时间范围、TsFile 帧时间范围，并读取指定点云帧校验 SHA256。

<p align="center"><img src="docs/screenshots/03-storage.png" width="880" alt="数据存储与查询"/></p>

### 4 · 三维环境感知

基于 ResPointNet++ 的 LiDAR 语义分割（height-only 几何版本），在真实采集的无人机累计地图上输出逐点类别与置信度；支持类别筛选、置信度过滤、点级属性查询，以及原始点云帧的三维预览。

<p align="center"><img src="docs/screenshots/04-semantic.png" width="880" alt="三维环境感知"/></p>

### 5 · 自主路径规划

基于覆盖率地图生成扫描航点，经安全包络校验后执行；Agent 侧获得的是带来源与质量标注的结构化规划结果，实际运动指令始终由确定性执行器二次校验后下发。

<p align="center"><img src="docs/screenshots/05-planning.png" width="880" alt="自主路径规划"/></p>

---

## 架构概览

```
┌──────────── Windows 本地（决策中心）────────────┐        ┌──────── Linux 远程（执行中心）────────┐
│  浏览器  http://127.0.0.1:18765/               │        │  Robot Tool Server  127.0.0.1:18766   │
│    ├─ /agent  /api/agent/*   → 本地 Agent      │   SSH  │    · 25 个工具 · 令牌鉴权 · 白名单    │
│    └─ 其余页面 → 反向代理                       │  隧道  │    · 远程侧参数校验与安全门禁          │
│                                                │ ⇄      │  工作台  127.0.0.1:8765               │
│  LLM Agent：多轮决策 / 工具注册 / 预算 / Trace  │        │    · 数据平台 · 三维感知 · 点云预览    │
│  凭证：Windows DPAPI，仅存本机                  │        │  PX4 SITL + Gazebo + MAVROS + A-LOAM  │
└────────────────────────────────────────────────┘        └───────────────────────────────────────┘
```

决策与执行严格分离：**高层任务由 LLM 决策，底层实时控制、路径安全与运动授权由远程确定性模块负责**，LLM 无法绕过安全门禁直接控制飞控。

---

## 仓库结构

```
agent/        本地 Agent（模型适配、工具注册、多轮运行时、凭证管理、统一入口）
robot/        远程机器人端（工具服务、数据平台、感知与规划模块、工作台页面）
docs/         架构 / 部署 / 使用 / 评价文档与产品截图
tests/        核心模块单元测试
```

---

## 快速开始

```bash
# 远程（Linux + ROS Noetic）
cd robot && python tools/robot_tool_server.py          # 工具服务，回环地址 + 令牌

# 本地（Windows）
cd agent && powershell -ExecutionPolicy Bypass -File start.ps1
# 浏览器打开 http://127.0.0.1:18765/
```

详见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

---

## 当前状态与边界

本项目为**仿真环境下的研发原型**，非量产系统：

- 全部飞行在 Gazebo + PX4 SITL 中完成，未连接真实无人机；
- 语义分割模型在工业点云数据集上训练，无人机实测数据上的质量仍待进一步评估，类别 ID 与设备名称的映射尚未核验；
- 运动范围受安全包络限制（水平 0.5 m、高度 0.3–1.0 m），仅支持小范围局部巡检；
- 自动语义标注与高精度三维标定仍处于实验阶段。

详细技术说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) 与 [docs/EVALUATION.md](docs/EVALUATION.md)。
