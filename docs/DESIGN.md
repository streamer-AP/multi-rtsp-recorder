# RTSP视频流录制系统设计文档

## 服务器配置信息
- **CPU**: Intel Xeon Platinum 8175M @ 2.50GHz (32核心)
- **内存**: 123GB
- **存储**: 2TB (nvme0n1p1)
- **操作系统**: Amazon Linux 2023
- **Python版本**: 3.9.25

---

## 1. 项目概述

### 1.1 项目目标
设计并实现一个高质量、高可靠的RTSP视频流录制系统，用于同时录制19路高分辨率摄像头视频流，每10分钟自动分割保存文件。

### 1.2 核心需求
- **多路并发录制**：同时处理19路RTSP视频流
- **高分辨率支持**：支持高清视频录制
- **定时分割**：每10分钟自动分割并保存视频文件
- **高可靠性**：断线重连、故障恢复、进程守护
- **高性能**：低延迟、高吞吐量、资源优化

### 1.3 设计原则
- **简洁高效**：专注核心录制功能，不实现Web监控
- **文件驱动**：使用文件系统存储，不使用数据库
- **软件编码**：使用CPU软件编码，不依赖GPU
- **易于运维**：通过日志和文件系统监控状态

---

## 2. 系统架构

### 2.1 整体架构
```
┌─────────────────────────────────────────────────────────────┐
│                      应用层 (Application)                    │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐      │
│  │ 配置管理器    │  │ 日志管理器    │  │ 存储管理器    │      │
│  └──────────────┘  └──────────────┘  └──────────────┘      │
└─────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────┐
│                    核心业务层 (Core Services)                │
│                   ┌──────────────┐                          │
│                   │ 流管理器      │                          │
│                   └──────────────┘                          │
└─────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────┐
│                   录制引擎层 (Recording Engine)               │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ... ┌──────────┐  │
│  │ Recorder1│ │ Recorder2│ │ Recorder3│     │Recorder19│  │
│  │ (进程)    │ │ (进程)    │ │ (进程)    │     │ (进程)    │  │
│  └──────────┘ └──────────┘ └──────────┘     └──────────┘  │
└─────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────┐
│                      基础设施层 (Infrastructure)              │
│         ┌──────────────┐       ┌──────────────┐            │
│         │ RTSP客户端    │       │ 文件系统      │            │
│         │ (FFmpeg)     │       │ (2TB存储)     │            │
│         └──────────────┘       └──────────────┘            │
└─────────────────────────────────────────────────────────────┘
```

### 2.2 进程模型
采用**多进程架构**，每个摄像头独立一个录制进程：
- **主进程**：流管理、调度、监控进程健康
- **录制进程** (x19)：独立录制单路视频流
- **优势**：隔离故障、独立重启、充分利用32核CPU

### 2.3 数据流
```
RTSP流 → FFmpeg接收 → CPU软件编码 → 定时分割(10分钟) → MP4文件写入 → 磁盘存储
                                                              ↓
                                                        状态文件记录
```

---

## 3. 技术选型

### 3.1 核心技术栈

| 组件 | 技术选择 | 理由 |
|------|---------|------|
| RTSP处理 | FFmpeg | 工业级标准，性能优异，成熟稳定 |
| 进程管理 | multiprocessing | Python原生支持，稳定可靠 |
| 配置管理 | PyYAML | 易读易写，支持复杂结构 |
| 日志系统 | loguru | 功能强大，自动轮转，性能好 |
| 系统监控 | psutil | 轻量级系统资源监控 |

### 3.2 视频编码选择

**使用：H.264 (libx264)**
- **优势**：兼容性好，编码速度快，CPU占用适中
- **配置**：preset=medium, crf=23（平衡质量和性能）
- **理由**：不使用GPU加速，H.264比H.265编码快约3-5倍

### 3.3 文件格式选择

**使用：MP4**
- **优势**：通用性强，支持快速seek，元数据完整
- **segment模式**：FFmpeg原生支持精确时间分割

---

## 4. 核心功能模块

### 4.1 配置管理器 (ConfigManager)

**职责**：
- 加载和解析config.yaml
- 配置验证和默认值处理
- 提供配置访问接口

**关键功能**：
```python
- load_config()           # 加载配置文件
- validate_config()       # 验证配置有效性
- get_stream_config(name) # 获取指定流配置
- get_all_streams()       # 获取所有启用的流
```

### 4.2 流管理器 (StreamManager)

**职责**：
- 管理所有录制进程的生命周期
- 监控进程健康状态（心跳检测）
- 处理进程崩溃和自动重启

**关键功能**：
```python
- start_all_streams()     # 启动所有流
- stop_all_streams()      # 停止所有流（优雅关闭）
- restart_stream(name)    # 重启指定流
- health_check_loop()     # 心跳检测循环
- handle_sigterm()        # 处理系统信号
```

**进程通信**：
- 使用multiprocessing.Queue传递控制命令
- 使用multiprocessing.Event通知关闭事件
- 每个进程定期写入心跳文件（5秒间隔）

### 4.3 录制进程 (RecorderProcess)

**职责**：
- 连接RTSP流并持续录制
- 每10分钟自动分割文件
- 处理断线重连
- 写入状态文件

**关键功能**：
```python
- run()                   # 进程主循环
- start_recording()       # 启动FFmpeg录制
- monitor_ffmpeg()        # 监控FFmpeg进程
- handle_disconnect()     # 处理断线重连
- update_status_file()    # 更新状态文件
- cleanup()               # 清理资源
```

**FFmpeg命令行**（针对32核CPU优化）：
```bash
ffmpeg -rtsp_transport tcp \
       -i rtsp://username:password@192.168.1.100:554/cam/realmonitor?channel=1&subtype=0 \
       -c:v libx264 \
       -preset medium \
       -crf 23 \
       -threads 1 \
       -c:a aac \
       -f segment \
       -segment_time 600 \
       -segment_format mp4 \
       -segment_atclocktime 1 \
       -strftime 1 \
       -reset_timestamps 1 \
       /data/recordings/camera_1/%Y%m%d/camera_1_%Y%m%d_%H%M%S.mp4
```

**关键参数说明**：
- `-threads 1`：每个进程1个编码线程（19个进程共19线程，留余量给系统）
- `-preset medium`：平衡速度和质量
- `-crf 23`：恒定质量模式（18-28，23是推荐值）
- `-segment_atclocktime 1`：在整点时间分割（更规律）

### 4.4 存储管理器 (StorageManager)

**职责**：
- 监控磁盘空间
- 自动清理过期文件
- 生成存储报告

**关键功能**：
```python
- check_disk_space()      # 检查磁盘空间
- cleanup_old_files(days) # 清理N天前的文件
- get_storage_stats()     # 获取存储统计
- create_directory()      # 创建日期目录
```

**保留策略**：
- 保留最近7天的所有视频
- 磁盘使用超过85%时自动清理7天前的文件
- 磁盘使用超过95%时发出严重告警并停止录制

### 4.5 日志管理器 (LogManager)

**职责**：
- 统一日志格式
- 日志分级和过滤
- 自动轮转和归档

**日志级别**：
- **DEBUG**：调试信息（FFmpeg命令、参数）
- **INFO**：正常操作（录制开始、文件分割、重连成功）
- **WARNING**：警告信息（重连尝试、磁盘空间告警）
- **ERROR**：错误信息（连接失败、写入失败）
- **CRITICAL**：严重错误（进程崩溃、磁盘满）

**日志格式**：
```
2026-02-16 14:30:15.123 | INFO     | camera_1 | Recording started: camera_1_20260216_143000.mp4
2026-02-16 14:40:00.456 | INFO     | camera_1 | File split: camera_1_20260216_144000.mp4 (1.2GB)
2026-02-16 14:40:18.789 | WARNING  | camera_3 | RTSP connection lost, reconnecting (attempt 1/5)
2026-02-16 14:40:23.012 | INFO     | camera_3 | Reconnected successfully
```

**日志轮转**：
- 单文件最大10MB
- 保留最近7天的日志
- 压缩归档旧日志

---

## 5. 高可用性设计

### 5.1 故障隔离
- **进程隔离**：单个摄像头故障不影响其他摄像头
- **资源隔离**：每个进程独立内存空间
- **文件隔离**：每个摄像头独立目录

### 5.2 断线重连机制

**重连策略**（指数退避）：
```
1. 检测到连接断开（FFmpeg进程异常退出）
2. 等待5秒（retry_delay配置）
3. 尝试重新连接
4. 失败则指数退避：5s → 10s → 20s → 40s → 60s（最大）
5. 最多尝试5次（max_attempts配置）
6. 超过次数则标记为FAILED，记录日志，等待手动重启
```

**断线检测**：
- FFmpeg进程异常退出（返回码非0）
- 进程意外终止
- 30秒内无新文件生成（可选检测）

### 5.3 数据完整性保证

**文件完整性**：
- 使用FFmpeg的segment模式（原子写入）
- 文件完成后检查文件大小（>0）
- 状态文件记录最后成功文件信息

**状态文件**（JSON格式）：
```json
{
  "camera_name": "camera_1",
  "status": "RUNNING",
  "current_file": "/data/recordings/camera_1/20260216/camera_1_20260216_143000.mp4",
  "last_file": "/data/recordings/camera_1/20260216/camera_1_20260216_142000.mp4",
  "last_file_size": 1258291200,
  "start_time": "2026-02-16T14:30:00",
  "last_heartbeat": "2026-02-16T14:35:15",
  "reconnect_count": 0,
  "total_files_today": 72,
  "pid": 12345
}
```

### 5.4 进程守护

**主进程守护**：
- 使用systemd管理主进程
- 主进程崩溃自动重启（RestartSec=10）
- 开机自启动

**子进程守护**（主进程负责）：
- 定期检查心跳文件（每10秒）
- 心跳超时（30秒）自动重启子进程
- 子进程崩溃立即重启

**心跳机制**：
```python
# 子进程每5秒更新心跳文件
/tmp/rtsp-recorder/camera_1.heartbeat
内容：时间戳

# 主进程检查：
if current_time - heartbeat_time > 30:
    restart_process(camera_name)
```

### 5.5 优雅关闭

**关闭流程**：
```
1. 接收SIGTERM/SIGINT信号
2. 设置shutdown事件标志
3. 向所有子进程发送SIGTERM
4. 等待子进程正常退出（最多30秒）
5. 超时则发送SIGKILL强制终止
6. 清理临时文件（心跳文件、状态文件）
7. 主进程退出
```

**FFmpeg优雅关闭**：
- 发送SIGTERM给FFmpeg
- FFmpeg完成当前段的写入并正常关闭
- 确保MP4文件头完整

---

## 6. 性能优化

### 6.1 网络优化

**RTSP参数优化**：
```bash
-rtsp_transport tcp       # 使用TCP传输（更可靠）
-timeout 10000000         # 10秒超时
-reconnect 1              # 启用自动重连
-reconnect_streamed 1     # 流式重连
-reconnect_delay_max 5    # 最大重连延迟5秒
```

**网络缓冲**：
```bash
-buffer_size 8192K        # 8MB接收缓冲区
```

### 6.2 存储优化

**目录结构**（按日期分目录）：
```
/data/recordings/
├── camera_1/
│   ├── 20260216/
│   │   ├── camera_1_20260216_000000.mp4
│   │   ├── camera_1_20260216_001000.mp4
│   │   ├── camera_1_20260216_002000.mp4
│   │   └── ...
│   └── 20260217/
├── camera_2/
│   └── 20260216/
└── ...

/data/status/
├── camera_1.json
├── camera_2.json
└── ...

/tmp/rtsp-recorder/
├── camera_1.heartbeat
├── camera_2.heartbeat
└── ...
```

**优势**：
- 按日期分目录（便于按天清理和归档）
- 每个摄像头独立目录（并行写入无冲突）
- 文件名包含完整时间戳（易于检索和排序）
- 状态文件独立目录（便于监控）

**IO优化**：
- 使用segment模式直接写入（无二次转码）
- 异步IO（FFmpeg内置）
- 文件系统：xfs或ext4（推荐xfs用于大文件）

### 6.3 编码参数优化（基于32核CPU）

**H.264编码配置**：
```bash
-c:v libx264
-preset medium           # 平衡速度和质量
-crf 23                  # 恒定质量（推荐值）
-threads 1               # 每进程1线程
-profile:v high
-level 4.1
```

**为什么选择medium preset**：
- fast：CPU占用低，但质量较差，文件更大
- medium：平衡点，19路同时录制无压力（32核够用）
- slow/slower：质量提升有限，CPU占用过高

### 6.4 资源控制（基于服务器配置）

**CPU分配**（32核心）：
- 每个录制进程：1个编码线程
- 19个录制进程：约19个线程
- FFmpeg解码开销：约0.3核/进程
- 总CPU需求：约25核
- **剩余7核**：留给系统、主进程、磁盘IO

**内存分配**（123GB）：
- 每个录制进程：约500MB（FFmpeg缓冲+Python）
- 19个进程：约9.5GB
- 主进程：约200MB
- 系统缓存：预留10GB（文件系统缓存）
- **总需求：约20GB**，剩余103GB充裕

**磁盘IO**：
- 19路并行写入
- 预期带宽：19路 * 2Mbps = 38Mbps = 约5MB/s
- NVMe SSD轻松支持（>500MB/s）

---

## 7. 错误处理和恢复

### 7.1 错误分类

| 错误类型 | 处理策略 | 示例 |
|---------|---------|------|
| 网络错误 | 自动重连（指数退避） | RTSP超时、连接断开 |
| 编码错误 | 重启进程 | FFmpeg崩溃、编码失败 |
| 存储错误 | 告警+停止录制 | 磁盘满、写入失败、权限错误 |
| 配置错误 | 拒绝启动 | 无效的RTSP URL、目录不存在 |
| 系统错误 | 告警+继续运行 | 内存告警、CPU过载 |

### 7.2 错误恢复流程

**自动恢复**（无需人工介入）：
```
1. 检测错误（进程退出码、心跳超时）
2. 记录详细日志（ERROR级别）
3. 执行恢复策略（重连/重启）
4. 验证恢复成功（检查进程状态）
5. 更新状态文件
```

**手动介入**（需要人工处理）：
```
1. 检测严重错误（超过重试次数）
2. 发送告警（日志CRITICAL级别）
3. 标记为FAILED状态
4. 等待管理员处理
```

### 7.3 降级策略

**磁盘空间不足（>85%）**：
```
1. 记录WARNING日志
2. 自动清理7天前的文件
3. 继续录制
```

**磁盘空间严重不足（>95%）**：
```
1. 记录CRITICAL日志
2. 立即停止所有录制
3. 清理所有过期文件
4. 等待手动介入
```

**单路流长时间失败（重连5次失败）**：
```
1. 标记为FAILED状态
2. 停止该流的重连尝试
3. 不影响其他流继续运行
4. 记录详细错误到日志
5. 管理员可通过重启服务恢复
```

---

## 8. 监控和运维

### 8.1 监控方式

**基于日志的监控**：
- 所有关键事件记录到日志文件
- 使用tail/grep/journalctl查看日志
- 可集成第三方日志分析工具

**基于文件的监控**：
- 检查状态文件（/data/status/*.json）
- 检查心跳文件（/tmp/rtsp-recorder/*.heartbeat）
- 检查录制文件生成速率

**基于系统工具的监控**：
- `systemctl status rtsp-recorder` 查看服务状态
- `ps aux | grep ffmpeg` 查看FFmpeg进程
- `df -h` 查看磁盘使用
- `top` 查看CPU/内存使用

### 8.2 告警策略

**告警级别**（通过日志）：

| 级别 | 触发条件 | 日志级别 |
|------|---------|---------|
| CRITICAL | 磁盘使用>95% | CRITICAL |
| CRITICAL | 主进程崩溃 | CRITICAL |
| ERROR | 单路流连续失败5次 | ERROR |
| ERROR | 磁盘写入失败 | ERROR |
| WARNING | 单路流重连 | WARNING |
| WARNING | 磁盘使用>85% | WARNING |
| INFO | 文件分割完成 | INFO |

**告警实现**：
- 日志记录到文件
- 可选：集成syslog转发到监控系统
- 可选：配置logwatch等工具发送邮件告警

### 8.3 运维脚本

**状态检查脚本**（简单实用）：
```bash
#!/bin/bash
# check_status.sh - 检查录制系统状态

echo "=== RTSP Recorder Status ==="
echo ""

# 1. 服务状态
echo "1. Service Status:"
systemctl status rtsp-recorder --no-pager | head -5

# 2. 进程统计
echo -e "\n2. Process Count:"
echo "FFmpeg processes: $(pgrep -f ffmpeg | wc -l)"
echo "Expected: 19"

# 3. 磁盘空间
echo -e "\n3. Disk Usage:"
df -h /data/recordings | tail -1

# 4. 今日文件数
echo -e "\n4. Today's Files:"
today=$(date +%Y%m%d)
for i in {1..19}; do
  count=$(find /data/recordings/camera_$i/$today -name "*.mp4" 2>/dev/null | wc -l)
  echo "camera_$i: $count files"
done

# 5. 最近错误
echo -e "\n5. Recent Errors (last 10):"
tail -100 /data/logs/rtsp-recorder.log | grep ERROR | tail -10
```

---

## 9. 部署和运维

### 9.1 系统依赖

**必需软件**：
```bash
# FFmpeg（需要从外部源安装，Amazon Linux官方源可能没有）
sudo dnf install -y https://download1.rpmfusion.org/free/el/rpmfusion-free-release-9.noarch.rpm
sudo dnf install -y ffmpeg

# Python3（已安装3.9.25）
# 无需额外安装

# Python依赖
pip3 install pyyaml loguru psutil
```

### 9.2 目录结构

```
/opt/multi-rtsp-recorder/
├── config.yaml              # 配置文件（简化后的）
├── main.py                  # 主程序入口
├── src/
│   ├── __init__.py
│   ├── config_manager.py    # 配置管理
│   ├── stream_manager.py    # 流管理
│   ├── recorder.py          # 录制进程
│   ├── storage_manager.py   # 存储管理
│   └── logger.py            # 日志配置
├── scripts/
│   ├── install.sh           # 安装脚本
│   ├── start.sh             # 启动脚本
│   ├── stop.sh              # 停止脚本
│   └── check_status.sh      # 状态检查脚本
├── systemd/
│   └── rtsp-recorder.service # systemd服务文件
└── README.md                # 使用说明

/data/
├── recordings/              # 录制文件
│   ├── camera_1/
│   │   └── 20260216/
│   ├── camera_2/
│   └── ...
├── status/                  # 状态文件（JSON）
│   ├── camera_1.json
│   └── ...
└── logs/                    # 日志文件
    └── rtsp-recorder.log

/tmp/rtsp-recorder/          # 临时文件（心跳）
├── camera_1.heartbeat
├── camera_2.heartbeat
└── ...
```

### 9.3 systemd服务配置

```ini
[Unit]
Description=RTSP Video Stream Recorder
After=network.target

[Service]
Type=simple
User=ec2-user
Group=ec2-user
WorkingDirectory=/opt/multi-rtsp-recorder
ExecStart=/usr/bin/python3 /opt/multi-rtsp-recorder/main.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

# 资源限制
LimitNOFILE=65536
LimitNPROC=128

[Install]
WantedBy=multi-user.target
```

### 9.4 配置文件（简化版）

```yaml
# 简化的config.yaml - 只保留录制核心配置

streams:
  - name: "camera_1"
    url: "rtsp://username:password@192.168.1.100:554/cam/realmonitor?channel=1&subtype=0"
    enabled: true
  - name: "camera_2"
    url: "rtsp://username:password@192.168.1.100:554/cam/realmonitor?channel=2&subtype=0"
    enabled: true
  # ... camera_3 to camera_19

recording:
  output_dir: "/data/recordings"
  codec: "h264"                # libx264
  preset: "medium"             # fast/medium/slow
  crf: 23                      # 质量参数（18-28）
  segment_duration: 600        # 10分钟（秒）
  threads_per_stream: 1        # 每个流1个编码线程

reconnect:
  max_attempts: 5              # 最大重连次数
  initial_delay: 5             # 初始延迟（秒）
  max_delay: 60                # 最大延迟（秒）

storage:
  retention_days: 7            # 保留天数
  alert_threshold: 85          # 告警阈值（%）
  critical_threshold: 95       # 严重告警阈值（%）

monitoring:
  heartbeat_interval: 5        # 心跳间隔（秒）
  heartbeat_timeout: 30        # 心跳超时（秒）
  status_update_interval: 10   # 状态文件更新间隔（秒）

logging:
  level: "INFO"                # DEBUG/INFO/WARNING/ERROR/CRITICAL
  file: "/data/logs/rtsp-recorder.log"
  max_size: "10 MB"            # 单文件最大大小
  retention: "7 days"          # 日志保留时间
  console: true                # 同时输出到控制台
```

### 9.5 启动流程

```bash
# 1. 创建必需目录
sudo mkdir -p /data/recordings
sudo mkdir -p /data/status
sudo mkdir -p /data/logs
sudo mkdir -p /tmp/rtsp-recorder
sudo chown -R ec2-user:ec2-user /data/emsd

# 2. 安装依赖
cd /opt/multi-rtsp-recorder
./scripts/install.sh

# 3. 测试配置
python3 main.py --test-config

# 4. 配置systemd服务
sudo cp systemd/rtsp-recorder.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable rtsp-recorder

# 5. 启动服务
sudo systemctl start rtsp-recorder

# 6. 查看状态
sudo systemctl status rtsp-recorder
journalctl -u rtsp-recorder -f
```

### 9.6 运维命令

```bash
# 查看服务状态
systemctl status rtsp-recorder

# 查看实时日志
tail -f /data/logs/rtsp-recorder.log

# 查看最近错误
grep ERROR /data/logs/rtsp-recorder.log | tail -20

# 重启服务
systemctl restart rtsp-recorder

# 停止服务（优雅关闭）
systemctl stop rtsp-recorder

# 磁盘使用情况
df -h /data/recordings

# 今日录制文件数
find /data/recordings -name "$(date +%Y%m%d)" -type d -exec sh -c 'echo "$1: $(find "$1" -name "*.mp4" | wc -l) files"' _ {} \;

# 查看所有FFmpeg进程
ps aux | grep ffmpeg

# 查看某个摄像头状态
cat /data/status/camera_1.json | python3 -m json.tool

# 检查心跳
for i in {1..19}; do
  if [ -f "/tmp/rtsp-recorder/camera_$i.heartbeat" ]; then
    echo "camera_$i: $(cat /tmp/rtsp-recorder/camera_$i.heartbeat)"
  fi
done

# 手动清理7天前的文件
find /data/recordings -name "*.mp4" -mtime +7 -delete

# 统计存储使用
du -sh /data/recordings/camera_*
```

### 9.7 日常维护

**每日检查**：
- [ ] 查看服务状态：`systemctl status rtsp-recorder`
- [ ] 检查磁盘空间：`df -h /data/emsd`（应>20%可用）
- [ ] 查看错误日志：`grep ERROR /data/logs/rtsp-recorder.log`
- [ ] 验证文件生成：每个摄像头应有144个文件/天（24小时 * 6个/小时）

**每周检查**：
- [ ] 检查进程数量：`pgrep -f ffmpeg | wc -l`（应为19）
- [ ] 验证录制文件可播放性（抽样）
- [ ] 查看存储增长趋势

**每月检查**：
- [ ] 归档或删除旧视频（>30天）
- [ ] 分析日志中的异常模式
- [ ] 系统更新：`sudo dnf update`

---

## 10. 性能估算

### 10.1 存储空间估算

**假设**：
- 19路摄像头
- 分辨率：1920x1080
- 帧率：20fps
- 编码：H.264
- 码率：2Mbps（medium preset，crf 23）

**计算**：
```
单路每小时 = 2Mbps * 3600s / 8 = 900MB
单路每天 = 900MB * 24h = 21.6GB
19路每天 = 21.6GB * 19 = 410GB
7天存储 = 410GB * 7 = 2.87TB
```

**结论**：2TB硬盘可存储约4.8天的视频，建议保留7天需要3TB，或设置5天保留期。

### 10.2 网络带宽需求

```
19路 * 2Mbps = 38Mbps（约5MB/s下行带宽）
```

**结论**：需要至少50Mbps的稳定网络带宽。

### 10.3 CPU需求评估

**实际配置：32核心**

**单路CPU占用**（medium preset）：
- 编码线程：1个（约100% 1核心）
- 解码开销：约30%核心
- 总计：约1.3核/路

**19路总需求**：
```
19路 * 1.3核 = 24.7核
剩余：32 - 24.7 = 7.3核（留给系统、IO、主进程）
```

**结论**：32核心CPU完全满足需求，有7核余量。

### 10.4 内存需求评估

**实际配置：123GB**

**单路内存占用**：
- FFmpeg缓冲：约300MB
- Python进程：约100MB
- 系统开销：约100MB
- 总计：约500MB/路

**19路总需求**：
```
19路 * 500MB = 9.5GB
主进程：200MB
系统预留：10GB（文件缓存）
总计：约20GB
剩余：123GB - 20GB = 103GB
```

**结论**：内存绰绰有余，可考虑增加FFmpeg缓冲区或增加路数。

### 10.5 磁盘IO需求

**写入带宽**：
```
19路 * 2Mbps = 38Mbps = 约5MB/s
```

**NVMe SSD性能**：
- 顺序写入：>500MB/s
- 随机写入：>200MB/s

**结论**：磁盘IO无压力，仅占用1-2%带宽。

---

## 11. 安全性设计

### 11.1 认证信息保护

- RTSP密码不硬编码在代码中
- 配置文件权限设置为600（仅ec2-user可读写）
  ```bash
  chmod 600 /opt/multi-rtsp-recorder/config.yaml
  ```
- 日志中不记录完整RTSP URL（隐藏密码）

### 11.2 文件权限

```bash
# 录制目录权限
chmod 755 /data/recordings
chmod 755 /data/recordings/camera_*

# 状态文件权限
chmod 644 /data/status/*.json

# 日志文件权限
chmod 644 /data/logs/*.log

# 配置文件权限
chmod 600 /opt/multi-rtsp-recorder/config.yaml
```

### 11.3 进程隔离

- 所有进程以ec2-user用户运行（非root）
- 使用systemd的用户模式隔离
- 每个录制进程独立内存空间

---

## 12. 故障排查

### 12.1 常见问题

**问题1：某个摄像头无法录制**
```bash
# 1. 查看该摄像头日志
grep camera_X /data/logs/rtsp-recorder.log | tail -50

# 2. 检查状态文件
cat /data/status/camera_X.json

# 3. 手动测试RTSP连接
ffmpeg -rtsp_transport tcp -i "rtsp://..." -t 10 test.mp4

# 4. 检查进程
ps aux | grep camera_X
```

**问题2：磁盘空间不足**
```bash
# 1. 查看磁盘使用
df -h /data/emsd

# 2. 查看各摄像头占用
du -sh /data/recordings/camera_*

# 3. 手动清理旧文件
find /data/recordings -name "*.mp4" -mtime +7 -delete

# 4. 检查是否有孤儿文件
find /data/recordings -name "*.mp4" -size 0 -delete
```

**问题3：进程数量不对**
```bash
# 1. 查看当前进程数
pgrep -f ffmpeg | wc -l

# 2. 查看主进程状态
systemctl status rtsp-recorder

# 3. 重启服务
systemctl restart rtsp-recorder
```

**问题4：CPU或内存过高**
```bash
# 1. 查看资源占用
top -u ec2-user

# 2. 查看每个FFmpeg进程
ps aux | grep ffmpeg | awk '{print $2, $3, $4, $11}'

# 3. 如果某个进程异常，重启服务
systemctl restart rtsp-recorder
```

### 12.2 日志分析

```bash
# 统计各日志级别数量
grep -o "INFO\|WARNING\|ERROR\|CRITICAL" /data/logs/rtsp-recorder.log | sort | uniq -c

# 查看重连频率
grep "reconnecting" /data/logs/rtsp-recorder.log | wc -l

# 查看今天的文件分割数
grep "File split" /data/logs/rtsp-recorder.log | grep $(date +%Y-%m-%d) | wc -l
# 应该是：19路 * 144次/天 = 2736次

# 查看失败的摄像头
grep "FAILED" /data/logs/rtsp-recorder.log | tail -20
```

---

## 13. 性能调优建议

### 13.1 如果CPU不足

当前配置已经针对32核心优化，但如果未来增加摄像头数量导致CPU不足：

```yaml
# 降低编码质量（提高速度）
recording:
  preset: "fast"      # medium → fast（速度提升约40%）
  crf: 26             # 23 → 26（质量略降，文件略大）
```

### 13.2 如果存储空间不足

```yaml
# 减少保留天数
storage:
  retention_days: 5   # 7 → 5

# 或降低码率（降低质量）
recording:
  crf: 26             # 23 → 26（文件减小约20%）
```

### 13.3 如果网络不稳定

```yaml
# 增加重连参数
reconnect:
  max_attempts: 10    # 5 → 10
  max_delay: 120      # 60 → 120秒
```

---

## 14. 总结

本设计文档描述了一个**简洁、高效、可靠**的RTSP视频流录制系统，专门针对当前服务器配置优化：

### 核心特点

1. **简洁设计**：
   - 无GPU依赖，纯CPU软件编码
   - 无数据库，使用文件系统存储状态
   - 无Web界面，基于日志和文件监控

2. **高可靠性**：
   - 多进程隔离架构，故障不传播
   - 自动断线重连（指数退避）
   - 进程守护和心跳检测
   - 优雅关闭机制

3. **性能优化**：
   - 针对32核CPU优化（每进程1线程）
   - 内存使用约20GB（123GB绰绰有余）
   - 磁盘IO仅5MB/s（NVMe轻松支持）
   - H.264 medium preset平衡质量和速度

4. **易于运维**：
   - systemd服务管理
   - 详细的日志记录
   - 简单的运维脚本
   - 清晰的状态文件

### 系统容量

- **当前配置**：19路摄像头，每10分钟分割
- **存储需求**：约410GB/天，7天需3TB
- **CPU余量**：7核（可扩展到约25路）
- **内存余量**：103GB（可扩展到约50路）
- **网络需求**：38Mbps下行带宽

该系统设计简洁实用，专注核心录制功能，适合长期稳定运行。
