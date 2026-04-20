import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from pynput import mouse

from PySide6.QtCore import QSettings, QTimer, Qt, QThread, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


DEFAULT_FFMPEG_PATH = r"D:\ffmpeg\bin\ffmpeg.exe"


class RecorderWorker(QThread):
    finished = Signal(int, str)  # 退出码, 错误日志
    log_signal = Signal(str)

    def __init__(self, command: list[str]) -> None:
        super().__init__()
        self.command = command
        self.process: subprocess.Popen | None = None
        self._is_running = True
        self.click_events = []  # 记录格式: (timestamp, x, y)
        self.start_time = 0
        self.mouse_listener = None

    def _on_click(self, x, y, button, pressed):
        if pressed and self._is_running:
            ts = time.time() - self.start_time
            self.click_events.append((ts, x, y))

    def run(self) -> None:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

        self.start_time = time.time()
        # 启动鼠标监听
        self.mouse_listener = mouse.Listener(on_click=self._on_click)
        self.mouse_listener.start()

        try:
            self.process = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,
                startupinfo=startupinfo,
            )

            # 实时读取 stderr 避免阻塞
            stderr_content = []
            if self.process.stderr:
                for line in self.process.stderr:
                    line = line.strip()
                    if line:
                        stderr_content.append(line)
                        # 只保留最后 100 行日志，避免内存占用过大
                        if len(stderr_content) > 100:
                            stderr_content.pop(0)

            exit_code = self.process.wait()
            if self.mouse_listener:
                self.mouse_listener.stop()
            self.finished.emit(exit_code, "\n".join(stderr_content))

        except Exception as e:
            self.finished.emit(-1, f"启动或运行异常: {e}")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            try:
                if self.process.stdin:
                    self.process.stdin.write("q\n")
                    self.process.stdin.flush()
            except OSError:
                self.process.terminate()


class RecorderWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Python 录屏工具")
        self.resize(760, 520)

        self.settings = QSettings("TraeAI", "PythonScreenRecorder")
        self.worker: RecorderWorker | None = None

        self.ffmpeg_path_edit = QLineEdit()
        self.output_dir_edit = QLineEdit()
        self.filename_prefix_edit = QLineEdit("recording")
        self.fps_spin = QSpinBox()
        self.codec_combo = QComboBox()
        self.mouse_checkbox = QCheckBox("录制鼠标指针")
        self.open_dir_checkbox = QCheckBox("录制结束后打开输出目录")
        self.start_button = QPushButton("开始录制")
        self.stop_button = QPushButton("停止录制")
        self.log_edit = QPlainTextEdit()
        self.status_label = QLabel("就绪")

        self._build_ui()
        self._load_settings()
        self._connect_signals()

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setSpacing(12)

        settings_group = QGroupBox("录制设置")
        settings_layout = QFormLayout(settings_group)
        settings_layout.setLabelAlignment(Qt.AlignRight)

        ffmpeg_layout = QHBoxLayout()
        ffmpeg_layout.addWidget(self.ffmpeg_path_edit)
        ffmpeg_browse = QPushButton("选择 FFmpeg")
        ffmpeg_layout.addWidget(ffmpeg_browse)

        output_layout = QHBoxLayout()
        output_layout.addWidget(self.output_dir_edit)
        output_browse = QPushButton("选择目录")
        output_layout.addWidget(output_browse)

        self.fps_spin.setRange(1, 120)
        self.fps_spin.setValue(30)

        self.codec_combo.addItem("无损模式（libx264rgb / CRF 0）", "lossless")
        self.codec_combo.addItem("高质量模式（H.264 / CRF 18）", "high_quality")

        options_layout = QGridLayout()
        options_layout.addWidget(self.mouse_checkbox, 0, 0)
        options_layout.addWidget(self.open_dir_checkbox, 0, 1)

        # 音频设置
        self.audio_checkbox = QCheckBox("录制声音")
        options_layout.addWidget(self.audio_checkbox, 1, 0)
        
        self.audio_device_combo = QComboBox()
        self.audio_device_combo.setEnabled(False)
        options_layout.addWidget(self.audio_device_combo, 1, 1)

        self.mouse_zoom_checkbox = QCheckBox("点击时自动放大 (放大镜效果)")
        options_layout.addWidget(self.mouse_zoom_checkbox, 2, 0)
        
        # 初始化音频设备列表
        audio_devices = self._get_audio_devices()
        if audio_devices:
            self.audio_device_combo.addItems(audio_devices)
        else:
            self.audio_device_combo.addItem("未检测到音频设备")
            self.audio_checkbox.setEnabled(False)

        tips = QLabel(
            "当前版本支持全屏录制与系统音频采集。无损模式体积会非常大，建议输出到 SSD。"
        )
        tips.setWordWrap(True)
        tips.setStyleSheet("color: #666;")

        settings_layout.addRow("FFmpeg 路径：", ffmpeg_layout)
        settings_layout.addRow("输出目录：", output_layout)
        settings_layout.addRow("文件名前缀：", self.filename_prefix_edit)
        settings_layout.addRow("帧率：", self.fps_spin)
        settings_layout.addRow("编码模式：", self.codec_combo)
        settings_layout.addRow("附加选项：", options_layout)
        settings_layout.addRow("", tips)

        action_layout = QHBoxLayout()
        action_layout.addWidget(self.start_button)
        action_layout.addWidget(self.stop_button)
        action_layout.addStretch(1)
        action_layout.addWidget(self.status_label)

        self.stop_button.setEnabled(False)
        self.log_edit.setReadOnly(True)
        self.log_edit.setPlaceholderText("这里会显示 FFmpeg 启动命令、状态与错误信息。")

        root.addWidget(settings_group)
        root.addLayout(action_layout)
        root.addWidget(self.log_edit, 1)

        self.setCentralWidget(central)

        ffmpeg_browse.clicked.connect(self._browse_ffmpeg)
        output_browse.clicked.connect(self._browse_output_dir)

    def _connect_signals(self) -> None:
        self.start_button.clicked.connect(self.start_recording)
        self.stop_button.clicked.connect(self.stop_recording)
        self.audio_checkbox.toggled.connect(self.audio_device_combo.setEnabled)

    def _get_audio_devices(self, ffmpeg_path: str = None) -> list[str]:
        """获取系统音频设备列表"""
        if not ffmpeg_path:
            ffmpeg_path = self.ffmpeg_path_edit.text().strip() or DEFAULT_FFMPEG_PATH
        
        if not ffmpeg_path or not Path(ffmpeg_path).exists():
            return []

        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            result = subprocess.run(
                [ffmpeg_path, "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,
                startupinfo=startupinfo,
            )
            # ffmpeg 把设备列表输出到 stderr
            output = result.stderr
            devices = []
            lines = output.splitlines()
            for i, line in enumerate(lines):
                if '(audio)' in line:
                    # 提取引号内的设备名
                    match = re.search(r'"([^"]+)"', line)
                    if match:
                        devices.append(match.group(1))
            return devices
        except Exception as e:
            print(f"获取音频设备失败: {e}")
            return []

    def _load_settings(self) -> None:
        self.ffmpeg_path_edit.setText(
            self.settings.value("ffmpeg_path", DEFAULT_FFMPEG_PATH, type=str)
        )
        default_output = str(Path.home() / "Videos" / "PythonScreenRecorder")
        self.output_dir_edit.setText(
            self.settings.value("output_dir", default_output, type=str)
        )
        self.filename_prefix_edit.setText(
            self.settings.value("filename_prefix", "recording", type=str)
        )
        self.fps_spin.setValue(self.settings.value("fps", 30, type=int))
        self.codec_combo.setCurrentIndex(
            self.settings.value("codec_index", 0, type=int)
        )
        self.mouse_checkbox.setChecked(
            self.settings.value("capture_mouse", True, type=bool)
        )
        self.open_dir_checkbox.setChecked(
            self.settings.value("open_output_dir", False, type=bool)
        )
        self.audio_checkbox.setChecked(
            self.settings.value("enable_audio", False, type=bool)
        )
        self.mouse_zoom_checkbox.setChecked(
            self.settings.value("enable_mouse_zoom", False, type=bool)
        )
        audio_device = self.settings.value("audio_device", "", type=str)
        if audio_device:
            index = self.audio_device_combo.findText(audio_device)
            if index >= 0:
                self.audio_device_combo.setCurrentIndex(index)

    def _save_settings(self) -> None:
        self.settings.setValue("ffmpeg_path", self.ffmpeg_path_edit.text())
        self.settings.setValue("output_dir", self.output_dir_edit.text())
        self.settings.setValue("filename_prefix", self.filename_prefix_edit.text())
        self.settings.setValue("fps", self.fps_spin.value())
        self.settings.setValue("codec_index", self.codec_combo.currentIndex())
        self.settings.setValue("capture_mouse", self.mouse_checkbox.isChecked())
        self.settings.setValue("open_output_dir", self.open_dir_checkbox.isChecked())
        self.settings.setValue("enable_audio", self.audio_checkbox.isChecked())
        self.settings.setValue("audio_device", self.audio_device_combo.currentText())
        self.settings.setValue("enable_mouse_zoom", self.mouse_zoom_checkbox.isChecked())

    def _browse_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 FFmpeg 可执行文件",
            self.ffmpeg_path_edit.text().strip() or DEFAULT_FFMPEG_PATH,
            "Executable (*.exe)",
        )
        if path:
            self.ffmpeg_path_edit.setText(path)
            # 刷新音频设备
            devices = self._get_audio_devices(path)
            self.audio_device_combo.clear()
            if devices:
                self.audio_device_combo.addItems(devices)
                self.audio_checkbox.setEnabled(True)
            else:
                self.audio_device_combo.addItem("未检测到音频设备")
                self.audio_checkbox.setChecked(False)
                self.audio_checkbox.setEnabled(False)

    def _browse_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self,
            "选择录制输出目录",
            self.output_dir_edit.text().strip() or str(Path.home()),
        )
        if path:
            self.output_dir_edit.setText(path)

    def _append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_edit.appendPlainText(f"[{timestamp}] {message}")
        cursor = self.log_edit.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.log_edit.setTextCursor(cursor)

    def _validate_inputs(self) -> tuple[bool, str]:
        ffmpeg_path = Path(self.ffmpeg_path_edit.text().strip())
        if not ffmpeg_path.is_file():
            return False, "FFmpeg 路径无效，请重新选择。"

        output_dir = Path(self.output_dir_edit.text().strip())
        if not str(output_dir):
            return False, "请填写输出目录。"

        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return False, f"输出目录无法创建：{exc}"

        prefix = self.filename_prefix_edit.text().strip()
        if not prefix:
            return False, "文件名前缀不能为空。"

        return True, ""

    def _build_output_path(self) -> Path:
        output_dir = Path(self.output_dir_edit.text().strip())
        prefix = self.filename_prefix_edit.text().strip()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        mode = self.codec_combo.currentData()
        suffix = ".mkv" if mode == "lossless" else ".mp4"
        return output_dir / f"{prefix}_{timestamp}{suffix}"

    def _build_ffmpeg_command(self, output_path: Path) -> list[str]:
        ffmpeg_path = self.ffmpeg_path_edit.text().strip()
        draw_mouse = "1" if self.mouse_checkbox.isChecked() else "0"
        fps = str(self.fps_spin.value())
        mode = self.codec_combo.currentData()

        command = [
            ffmpeg_path,
            "-y",
            "-f",
            "gdigrab",
            "-draw_mouse",
            draw_mouse,
            "-framerate",
            fps,
            "-i",
            "desktop",
        ]

        # 添加音频输入
        if self.audio_checkbox.isChecked():
            audio_device = self.audio_device_combo.currentText()
            if audio_device and audio_device != "未检测到音频设备":
                command.extend(["-f", "dshow", "-i", f"audio={audio_device}"])

        if mode == "lossless":
            command.extend(
                [
                    "-c:v",
                    "libx264rgb",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "0",
                    "-pix_fmt",
                    "bgr0",
                ]
            )
        else:
            command.extend(
                [
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                ]
            )

        # 如果录制音频，添加音频编码参数
        if self.audio_checkbox.isChecked():
            command.extend(["-c:a", "aac", "-b:a", "192k"])

        command.extend([str(output_path)])
        return command

    def _set_recording_state(self, is_recording: bool) -> None:
        self.start_button.setEnabled(not is_recording)
        self.stop_button.setEnabled(is_recording)
        self.ffmpeg_path_edit.setEnabled(not is_recording)
        self.output_dir_edit.setEnabled(not is_recording)
        self.filename_prefix_edit.setEnabled(not is_recording)
        self.fps_spin.setEnabled(not is_recording)
        self.codec_combo.setEnabled(not is_recording)
        self.mouse_checkbox.setEnabled(not is_recording)
        self.open_dir_checkbox.setEnabled(not is_recording)
        self.audio_checkbox.setEnabled(not is_recording)
        self.audio_device_combo.setEnabled(not is_recording and self.audio_checkbox.isChecked())
        self.mouse_zoom_checkbox.setEnabled(not is_recording)
        self.status_label.setText("录制中..." if is_recording else "就绪")

    def start_recording(self) -> None:
        is_valid, error = self._validate_inputs()
        if not is_valid:
            QMessageBox.warning(self, "参数错误", error)
            return

        output_path = self._build_output_path()
        command = self._build_ffmpeg_command(output_path)
        self._save_settings()

        self._append_log(f"开始录制，输出文件：{output_path}")
        self._append_log("启动命令：")
        self._append_log(" ".join(f'"{part}"' if " " in part else part for part in command))

        self.current_output_path = output_path
        self._set_recording_state(True)

        self.worker = RecorderWorker(command)
        self.worker.finished.connect(self._on_recording_finished)
        self.worker.start()

    def stop_recording(self) -> None:
        if not self.worker:
            return

        self._append_log("正在请求停止录制...")
        self.worker.stop()

    def _on_recording_finished(self, exit_code: int, stderr_text: str) -> None:
        self._set_recording_state(False)
        finished_path = getattr(self, "current_output_path", None)
        click_events = self.worker.click_events if self.worker else []
        self.worker = None

        if exit_code == 0:
            self._append_log("录制已正常结束。")
            
            # 处理鼠标放大特效
            if self.mouse_zoom_checkbox.isChecked() and click_events:
                self._apply_mouse_zoom(finished_path, click_events)
            else:
                self._finish_and_open(finished_path)
        else:
            self._append_log(f"FFmpeg 异常退出，退出码：{exit_code}")
            if stderr_text:
                self._append_log("错误详情：")
                self._append_log(stderr_text)
            QMessageBox.critical(
                self,
                "录制失败",
                "FFmpeg 异常退出，请查看日志确认原因。",
            )

    def _finish_and_open(self, file_path: Path | None) -> None:
        if file_path:
            self._append_log(f"文件已保存：{file_path}")
            if self.open_dir_checkbox.isChecked():
                os.startfile(str(Path(file_path).parent))

    def _apply_mouse_zoom(self, video_path: Path, clicks: list[tuple[float, int, int]]) -> None:
        """应用鼠标放大镜后处理特效"""
        if not video_path or not video_path.exists():
            return

        self._append_log(f"检测到 {len(clicks)} 次点击，正在生成放大镜特效视频...")
        self.status_label.setText("后期处理中...")
        
        # 禁用 UI 避免冲突
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(False)

        # 构建输出路径 (例如 recording_zoom.mp4)
        output_path = video_path.parent / f"{video_path.stem}_zoom{video_path.suffix}"
        
        # 获取屏幕分辨率 (gdigrab 默认全屏)
        screen = QApplication.primaryScreen().size()
        sw, sh = screen.width(), screen.height()

        # 构建复杂的滤镜字符串
        # 我们使用 overlay 叠加一个放大后的图层。
        # 放大镜半径 150，放大倍数 2
        # 每次点击持续 0.5 秒
        zoom_duration = 0.5
        zoom_scale = 2.0
        radius = 150
        
        filter_parts = []
        # [0:v] 是原始视频
        # 我们先创建一个放大 2 倍的视频流
        filter_parts.append(f"[0:v]scale={int(sw*zoom_scale)}:{int(sh*zoom_scale)}[large];")
        
        # 然后针对每一次点击，切出一块圆形的区域叠加回去
        last_label = "[0:v]"
        for i, (ts, x, y) in enumerate(clicks):
            new_label = f"[v{i}]"
            # 计算在大图中的对应坐标
            lx = int(x * zoom_scale - radius)
            ly = int(y * zoom_scale - radius)
            # 限制边界
            lx = max(0, min(lx, int(sw*zoom_scale - 2*radius)))
            ly = max(0, min(ly, int(sh*zoom_scale - 2*radius)))
            
            # 滤镜逻辑：在指定时间内，将 large 流中的一小块 crop 出来，覆盖到 last_label 上
            # 使用 alpha 蒙版做成圆形 (这里简化为方形先验证逻辑)
            filter_parts.append(
                f"[large]crop={2*radius}:{2*radius}:{lx}:{ly}[click{i}];"
                f"{last_label}[click{i}]overlay={x-radius}:{y-radius}:enable='between(t,{ts:.3f},{ts+zoom_duration:.3f})'{new_label};"
            )
            last_label = new_label

        # 最终输出流重命名为 [outv]
        filter_parts[-1] = filter_parts[-1].replace(last_label + ";", "[outv];")
        if filter_parts[-1].endswith(last_label):
             filter_parts[-1] = filter_parts[-1][:-len(last_label)] + "[outv]"

        filter_script = "".join(filter_parts)
        
        ffmpeg_path = self.ffmpeg_path_edit.text().strip()
        cmd = [
            ffmpeg_path, "-y",
            "-i", str(video_path),
            "-filter_complex", filter_script,
            "-map", "[outv]",
            "-map", "0:a?", # 保留音频（如果有）
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-c:a", "copy",
            str(output_path)
        ]

        # 启动处理线程
        self._append_log("正在运行后处理 FFmpeg 命令...")
        self.post_worker = RecorderWorker(cmd)
        self.post_worker.finished.connect(lambda code, err: self._on_post_finished(code, err, video_path, output_path))
        self.post_worker.start()

    def _on_post_finished(self, code: int, err: str, orig_path: Path, zoom_path: Path) -> None:
        self.start_button.setEnabled(True)
        self.status_label.setText("就绪")
        
        if code == 0:
            self._append_log("放大镜特效生成成功！")
            self._append_log(f"新文件：{zoom_path}")
            if self.open_dir_checkbox.isChecked():
                os.startfile(str(zoom_path.parent))
        else:
            self._append_log(f"特效生成失败 (退出码 {code})")
            if err: self._append_log(f"错误：{err}")
            self._finish_and_open(orig_path)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker and self.worker.isRunning():
            reply = QMessageBox.question(
                self,
                "确认退出",
                "当前正在录制，退出会中断录制。确定要退出吗？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                event.ignore()
                return

            self.worker.terminate()
            self.worker.wait()

        self._save_settings()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    window = RecorderWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
