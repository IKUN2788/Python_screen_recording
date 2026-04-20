# Python 录屏工具

一个基于 `PySide6 + FFmpeg` 的 Windows 桌面录屏最小版本，当前先支持：

- 全屏录制
- 开始 / 停止录制
- 自定义 FFmpeg 路径
- 自定义输出目录和文件名前缀
- 帧率设置
- 无损模式与高质量模式切换
- 录制鼠标指针

## 环境要求

- Windows
- Python 3.13+
- FFmpeg 可执行文件

本项目默认会尝试使用：

```text
D:\ffmpeg\bin\ffmpeg.exe
```

如果你的 FFmpeg 在别的位置，可以在界面里重新选择。

## 安装依赖

```bash
python -m pip install -r requirements.txt
```

## 启动

```bash
python main.py
```

## 编码模式说明

### 无损模式

- 编码器：`libx264rgb`
- 参数：`-crf 0 -preset ultrafast`
- 容器：`mkv`
- 适合：教程原画采集、后期素材保真
- 注意：文件会很大

### 高质量模式

- 编码器：`libx264`
- 参数：`-crf 18 -preset veryfast`
- 容器：`mp4`
- 适合：日常录屏、文件体积和清晰度平衡

## 当前限制

- 当前只做了全屏录制
- 还没有区域选择
- 还没有系统音频和麦克风录制
- 还没有暂停继续功能

## 后续建议

下一步可以继续加：

- 区域选择录制
- 系统音频 + 麦克风
- 录制时长计时器
- 录制配置预设
- 一键打开最近文件
