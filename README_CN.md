# multi-rtsp-recorder

生产级多路RTSP视频流录制系统，基于Python和FFmpeg构建。单机可扩展50+路并发录制，支持自动故障恢复、存储管理和实时监控。

[English](README.md)

## 核心优势

- **多路并发录制** — 单机可扩展50+路摄像头
- **多进程架构** — 每路流独立进程，单路崩溃不影响其他
- **Copy模式零CPU录制** — 直接透传，跳过重新编码
- **指数退避自动重连** — 可配置延迟的自动重试机制
- **Heartbeat健康监控** — 每进程心跳文件 + 超时自动重启
- **独立Watchdog守护** — 外部脚本检查服务、进程、心跳、磁盘
- **自动存储管理** — 保留策略 + 磁盘告警 + 自动清理
- **Web实时监控面板** — 暗色主题HTML面板 + JSON API
- **灵活部署** — Systemd服务 或 Docker容器
- **日志密码脱敏** — RTSP凭据在所有日志输出中自动脱敏

## 快速开始

### 直接安装

```bash
# 克隆仓库
git clone https://github.com/yourname/multi-rtsp-recorder.git
cd multi-rtsp-recorder

# 安装依赖
pip3 install -r requirements.txt

# 从示例创建配置
cp config.yaml.example config.yaml

# 编辑配置文件 — 填入你的RTSP流地址
nano config.yaml

# 验证配置
python3 main.py --test-config

# 运行
python3 main.py
```

### Systemd服务

```bash
# 运行安装脚本（创建目录、安装服务）
./scripts/install.sh

# 编辑配置
nano config.yaml

# 启动
sudo systemctl start rtsp-recorder

# 查看状态
sudo systemctl status rtsp-recorder
```

### Docker

```bash
# 创建配置
cp config.yaml.example config.yaml
nano config.yaml

# 构建并运行
docker compose up -d

# 查看日志
docker compose logs -f
```

## 配置说明

所有配置项在 `config.yaml` 中。完整注释参考 [`config.yaml.example`](config.yaml.example)。

### 流配置

```yaml
streams:
  - name: "大厅"
    url: "rtsp://admin:pass@192.168.1.100:554/stream1"
    enabled: true
    copy_mode: true   # 可选：单流覆盖全局设置

  - name: "停车场"
    url: "rtsp://admin:pass@192.168.1.101:554/stream1"
    enabled: true
```

### Copy模式 vs 转码模式

| | Copy模式 | 转码模式 |
|---|---|---|
| **CPU占用** | 接近零 | 每路约1.3核 |
| **视频编码** | 透传（与源相同） | H.264 (libx264) |
| **文件大小** | 取决于源码率 | 通过CRF控制 |
| **画质** | 与源完全一致 | 可配置（CRF 0-51） |
| **适用场景** | 源编码/画质可接受时 | 需要统一编码或压缩时 |

全局启用：
```yaml
recording:
  copy_mode: true
```

单流覆盖（优先级高于全局）：
```yaml
streams:
  - name: "camera_1"
    url: "rtsp://..."
    copy_mode: true
```

### FFmpeg调优

```yaml
ffmpeg:
  rtsp_transport: "tcp"      # tcp比udp更可靠
  rtsp_timeout: 10000000     # 10秒超时（微秒）
  buffer_size: "8192k"       # 输入缓冲区
  loglevel: "warning"        # ffmpeg日志级别
```

## Web监控面板

启用内置状态面板：

```yaml
web_ui:
  enabled: true
  host: "0.0.0.0"
  port: 8080
  refresh_interval: 30
```

访问 `http://你的服务器:8080`。提供：
- 摄像头状态概览（运行/失败/停止数量）
- 磁盘用量可视化
- 每路摄像头详情：状态、心跳、重连次数、今日文件数、PID
- 最近错误日志
- JSON API接口 `/api/status`

## Watchdog守护

独立的Watchdog脚本提供外部监控：

```bash
# 手动运行
./scripts/watchdog.sh

# 安装为systemd定时器（每5分钟执行）
sudo cp systemd/rtsp-watchdog.service /etc/systemd/system/
sudo cp systemd/rtsp-watchdog.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rtsp-watchdog.timer
```

**检查项：**
- 服务运行状态
- FFmpeg进程数量 vs 预期数量
- 心跳文件新鲜度
- 磁盘用量阈值

**功能特性：**
- 自动重启（限频：最多3次/小时）
- 可选webhook告警（Slack、钉钉等）通过 `WATCHDOG_WEBHOOK_URL` 环境变量配置

## 目录结构

```
/data/
├── recordings/
│   ├── camera_1/
│   │   └── 20260217/
│   │       ├── camera_1_20260217_000000.mp4
│   │       ├── camera_1_20260217_001000.mp4
│   │       └── ...
│   └── camera_2/...
├── status/
│   ├── camera_1.json
│   └── ...
└── logs/
    └── rtsp-recorder.log
```

录像按 `摄像头名/YYYYMMDD/` 组织，每10分钟分割一个文件（可配置）。旧录像根据 `storage.retention_days` 自动清理。

## 故障排查

### 摄像头未录制

```bash
# 查看摄像头状态文件
cat /data/status/camera_1.json | python3 -m json.tool

# 查看该摄像头日志
grep camera_1 /data/logs/rtsp-recorder.log | tail -20

# 手动测试RTSP连接
ffmpeg -rtsp_transport tcp -i "rtsp://user:pass@host:554/stream" -t 10 test.mp4
```

### CPU占用过高

切换到copy模式消除编码开销：
```yaml
recording:
  copy_mode: true
```

或使用更快的编码预设：
```yaml
recording:
  preset: "ultrafast"
```

### 磁盘空间不足

```yaml
storage:
  retention_days: 3        # 减少保留天数
recording:
  crf: 28                  # 提高CRF减小文件
  copy_mode: true          # 或使用copy模式
```

### 服务反复重启

```bash
# 查看崩溃日志
journalctl -u rtsp-recorder --since "1 hour ago"

# 验证配置
python3 main.py --test-config
```

## 许可证

[MIT](LICENSE)
