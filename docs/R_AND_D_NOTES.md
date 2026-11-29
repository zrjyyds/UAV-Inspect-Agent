# 累计研发笔记（P0–P7）

## P0 环境与安全边界
隔离容器、独立 ROS master 11345、平台服务只读、原始数据只读、GPU 0/1 禁用。

## P1 仿真与飞控
PX4 SITL + Gazebo 11 + MAVROS + XTDrone；C++ setpoint streamer 50 Hz；
OFFBOARD 需要 COM_RCL_EXCEPT=4；双时钟（/clock 仿真 + 单调墙钟）。

## P2 建图与数据
A-LOAM 离线累计地图 13,898 点；bag_manager/map_manager；TsFile 两阶段转换（py3.8→py3.10）；
20 列 schema + 外部 data.bin；411 帧全量转换与逐帧 SHA256。

## P3 感知
ResPointNet++ 真实输入合同（color+height、单位球归一化、r=0.1、N=15000）；
height-only 几何版本；inspection 模型 55 场景 holdout OA 0.9549/mIoU 0.8265；
语义地图查询模块；质量门 DOMAIN_UNVERIFIED_PREDICTION / CLASS_MAPPING_UNVERIFIED。

## P4 数据平台与工作台
资产索引（106 bag / 100 tsfile / 625 pcd / 19.08 GB）；组合查询+分页；
Bag/TsFile 时间查询；外部载荷多布局解析与 SHA256；三维点云预览；
五模块工作台 + 公共导航组件 + 可拖拽分栏。

## P5 Agent
Agent Harness（多轮、tool_call_id 协议、预算、取消、Trace）；
19 工具；证据汇总与报告门禁；任务结论六态；重复失败熔断；参数恢复提示。

## P6 分布式架构
本地 Agent（Windows，纯标准库）+ 远程工具服务（loopback + 令牌 + 白名单）；
SSH 正向隧道；统一入口 18765；一键启停；断线显式报错。

## P7 验收体系
分层门禁（PASS/PARTIAL/FAILED/BLOCKED/NOT_EXECUTED）；
真实 LLM 与模拟模型严格区分；不达标项如实登记，不以降低口径换取通过。

## P8 最终闭环（UAV-019）
- A-LOAM 启动根因：起飞前启动会抢占 CPU 导致无离地推力；改为状态门禁（armed+OFFBOARD+z>0.25+v<0.15 持续3s）后 3/3 通过
- run6 越界 0.639 m > MAX_RADIUS 0.5 m 属真实越界，安全门禁正确生效，未剔除
- GT↔SLAM 二维标定：单 bag 内 clock/GT/SLAM/lidar 同源，配对 40,249 对，时间残差 median 17 ms，
  变换 yaw 2.72°、残差 mean 4.0 cm；z 不可观测（短垂直轨迹），明确不估计
- 标注对照实验推翻"标定是 UNKNOWN 主因"假设：91.39% → 91.11%，主因是扫描覆盖不足
- LEVEL 2 通过（真实 DeepSeek 7 步贯通 6 阶段）；LEVEL 3 因缺少"航点执行器接口化 + 在线建图闭环"而 BLOCKED

## P8 最终闭环（UAV-019）
- A-LOAM 启动根因：起飞前启动抢占 CPU 导致无离地推力；改为状态门禁后 3/3 通过
- run6 越界 0.639 m > MAX_RADIUS 0.5 m 属真实越界，安全门禁正确生效，未剔除
- GT-SLAM 二维标定：同源 bag，配对 40,249 对，时间残差 median 17 ms，yaw 2.72 度，残差 mean 4.0 cm；z 不可观测
- 标注对照实验：91.39% -> 91.11%，主因是扫描覆盖不足而非标定
- LEVEL 2 通过（真实 DeepSeek 7 步贯通 6 阶段）；LEVEL 3 因缺少航点执行器接口化与在线建图闭环而 BLOCKED

## P9 事故与整改（INCIDENT-002）
- 事故：按进程名匹配的 kill 命令误杀平台共享 roscore/rosmaster (11311)
- 根因：清理逻辑以"进程名"判定归属，未限制端口/归属，也未做 PID 身份校验
- 整改：tools/proc_guard.py（PID+starttime+cmdline 哈希登记与校验清理）、
        scripts/proj_cleanup.sh（默认 dry-run 的唯一清理入口）、
        tests/p3/test_proc_guard.py（6 项安全回归，含 PID 复用与同名进程保护）
- 教训：共享主机上"终止"必须基于启动登记的身份校验，不能用 ps|grep 结果当所有权凭证
