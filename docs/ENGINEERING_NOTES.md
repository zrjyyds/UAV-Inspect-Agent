# 项目技术总结（面试用）

## 一句话
在无外网的隔离容器中，从零搭建"无人机自主巡检"具身智能系统：
PX4+Gazebo 仿真飞行、A-LOAM 建图、LiDAR 语义分割、数据资产平台、五模块 Web 工作台，
以及"本地 LLM Agent + 远程机器人工具服务"的分布式 Agent 架构。

## 个人职责
- 端到端负责：仿真环境搭建、飞控接口、建图、感知训练、数据平台、前端工作台、Agent 架构、验收体系
- 全部结论以可复现脚本 + 落盘证据交付，建立门禁表（PASS/PARTIAL/FAILED/BLOCKED/NOT_EXECUTED）

## 关键工程问题与根因

| 现象 | 定位过程 | 根因 | 方案 |
|---|---|---|---|
| PX4 启动 exit 255 | 逐层剥离 roslaunch | `required=true` + `-d` 组合 | 独立 px4 守护进程 |
| OFFBOARD 被拒 → RTL | 查 PX4 日志 rc_signal_lost | `COM_RCL_EXCEPT` 缺 OFFBOARD 位 | 设 `COM_RCL_EXCEPT=4` |
| 起飞"高度未达" | 对比墙钟与 /clock | RTF 0.31 导致墙钟超时 | 改用仿真时间 deadline |
| 落地"未验证" | 查模式回执 | AUTO.LAND 未确认 | 模式回执重试 + extended_state |
| 点云缺 time 字段（误判） | 读 A-LOAM 源码 | 标准实现用 PointXYZ+azimuth | 撤回误判并改正 |
| A-LOAM 无输出 | 对照订阅话题 | 我误加 remap 覆盖了原生话题 | 移除 remap |
| TsFile 查询段错误 | 逐步隔离 | 原生库偏移查询/畸形文件崩溃 | 子进程隔离 + 整表回退 |
| bag 筛选 0 条 | 前后端枚举对照 | kind 值 rosbag vs bag | 统一枚举 |
| 外部载荷显示"无" | 多布局比对 | 只认单一目录布局 | 多布局解析 + 状态细分 |
| 模型输入合同误判 | 读 PSNet5 源码 | 4 维是 RGB+Height 非 XYZI | 改 height-only 并实跑验证 |
| 配置丢失（事故） | 复盘脚本 | 我为清 mock 误调 clear_key + 无持久化 | 0600 落盘 + profile 隔离 + DPAPI |
| LLM 400 | 打印响应体 | DeepSeek thinking 需回传 reasoning_content | 适配器回传该字段 |

## 可验证成果
- 真实 DeepSeek 完成 Owner 原始巡检任务：7 步全 OK，报告含真实 Bag 大小/时长/消息数/Topic
- 55 场景 holdout 语义模型 OA 0.9549 / mIoU 0.8265
- 19 工具分布式 Agent（本地决策 / 远程执行），负向测试全通过
- 五模块统一工作台 + 20/20 导航点击测试 + 三维点云预览
- 112 项回归常绿

## 工程取舍
不确定即标 BLOCKED，不用降低口径换"通过"；模拟模型与真实 LLM 严格区分；
行动工具只到离线模拟；密钥只在本机 DPAPI。
