# -*- coding: utf-8 -*-
"""Vosk 离线语音识别（ASR）：模型懒加载 + 后台线程麦克风采集 + 静音自动停止 + 降级兜底

- 软件启动时不预加载模型，点击麦克风后才在后台线程加载（首次约 1.5 秒），不阻塞界面。
- 无麦克风、无 vosk/sounddevice 依赖、模型未下载或权限拒绝时，全部以温和提示回传 UI，绝不崩溃。
"""
import json
import math
import os
import struct
import threading

from PyQt6.QtCore import QObject, pyqtSignal

SAMPLE_RATE = 16000
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MODEL_DIR = os.path.join(ROOT_DIR, 'models', 'vosk-cn')


def find_model_dir(custom_path=None):
    """查找 Vosk 中文模型目录（目录下须含 am 与 conf 子目录），兼容多套目录层级"""
    candidates = []
    if custom_path:
        candidates.append(custom_path)
    candidates.extend([
        DEFAULT_MODEL_DIR,
        os.path.join(ROOT_DIR, 'models', 'vosk-model-small-cn-0.22'),
    ])
    for base in candidates:
        if not base or not os.path.isdir(base):
            continue
        if os.path.isdir(os.path.join(base, 'am')) and os.path.isdir(os.path.join(base, 'conf')):
            return os.path.abspath(base)
        # 自动下钻一层找包含 am/conf 的子目录
        for sub in sorted(os.listdir(base)):
            sub_dir = os.path.join(base, sub)
            if os.path.isdir(sub_dir) and os.path.isdir(os.path.join(sub_dir, 'am')) and os.path.isdir(os.path.join(sub_dir, 'conf')):
                return os.path.abspath(sub_dir)
    return None


def check_environment(custom_path=None):
    """毫秒级静态环境检查（不加载模型文件），返回 (ok: bool, reason: str)"""
    try:
        import vosk  # noqa: F401
    except Exception:
        return False, '未安装 vosk 语音包（可在项目环境执行 pip install vosk sounddevice）'
    try:
        import sounddevice  # noqa: F401
    except Exception:
        return False, '未安装 sounddevice 麦克风采集库'
    mdir = find_model_dir(custom_path)
    if not mdir:
        return False, '未找到中文语音模型 models/vosk-cn，您可以直接打字提问'
    return True, mdir


def rms_int16(pcm_bytes):
    n = len(pcm_bytes) // 2
    if n == 0:
        return 0.0
    samples = struct.unpack('<' + 'h' * n, pcm_bytes[:n * 2])
    s = sum(x * x for x in samples) / n
    return math.sqrt(s)


def resample_to_16k(pcm_int16_array, src_rate):
    import numpy as np
    if src_rate == SAMPLE_RATE:
        return pcm_int16_array.astype(np.int16)
    target_len = max(1, int(round(len(pcm_int16_array) * SAMPLE_RATE / float(src_rate))))
    resampled = np.interp(
        np.linspace(0, len(pcm_int16_array), target_len, endpoint=False),
        np.arange(len(pcm_int16_array)),
        pcm_int16_array.astype(np.float64),
    )
    return resampled.astype(np.int16)


class VoskEngineCore:
    """与 Qt/麦克风无关的核心识别器：可直接喂 16kHz PCM 字节做单测或离线文件识别"""

    def __init__(self, model_dir=None):
        self.model_dir = find_model_dir(model_dir)
        self.model = None
        self._lock = threading.Lock()

    def load(self):
        with self._lock:
            if self.model is None:
                from vosk import Model, SetLogLevel
                SetLogLevel(-1)
                if not self.model_dir or not os.path.isdir(self.model_dir):
                    raise FileNotFoundError('Vosk 中文模型目录不存在')
                self.model = Model(self.model_dir)
            return self.model

    def recognize_pcm(self, pcm_bytes, sample_rate=SAMPLE_RATE):
        import numpy as np
        if not pcm_bytes:
            return ''
        if sample_rate != SAMPLE_RATE:
            arr = np.frombuffer(pcm_bytes, dtype=np.int16)
            arr = resample_to_16k(arr, sample_rate)
            pcm_bytes = arr.tobytes()
        from vosk import KaldiRecognizer
        rec = KaldiRecognizer(self.load(), float(SAMPLE_RATE))
        step = SAMPLE_RATE * 2 // 5  # 每次 0.2s 音频
        for i in range(0, len(pcm_bytes), step):
            rec.AcceptWaveform(pcm_bytes[i:i + step])
        res = json.loads(rec.FinalResult())
        return str(res.get('text', '')).replace(' ', '').strip()


class AsrController(QObject):
    """面向聊天面板的实时录音识别控制器（内部用守护线程采集麦克风，信号安全回传 UI 线程）"""

    state_changed = pyqtSignal(str)     # 'idle' / 'loading_model' / 'listening' / 'recognizing'
    partial_text = pyqtSignal(str)
    final_text = pyqtSignal(str)
    error_occurred = pyqtSignal(str)

    def __init__(self, model_dir=None, parent=None):
        super().__init__(parent)
        self.model_dir = model_dir
        self._core = VoskEngineCore(model_dir)
        self._stop_event = threading.Event()
        self._thread = None
        self._is_running = False

    @property
    def is_recording(self):
        return self._is_running and self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.is_recording:
            return False
        ok, reason = check_environment(self.model_dir)
        if not ok:
            self.error_occurred.emit(f'语音输入不可用：{reason}。您可以直接打字提问。')
            return False
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._record_worker, name='vosk-asr-worker', daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop_event.set()

    def cleanup(self):
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._is_running = False

    def _record_worker(self):
        self._is_running = True
        stream = None
        try:
            # 首次点击时后台加载模型（约 1.5s），若已缓存则立即返回
            if self._core.model is None:
                self.state_changed.emit('loading_model')
            self._core.load()
            if self._stop_event.is_set():
                self.state_changed.emit('idle')
                return

            import sounddevice as sd
            from vosk import KaldiRecognizer
            rec = KaldiRecognizer(self._core.model, float(SAMPLE_RATE))

            actual_rate = SAMPLE_RATE
            try:
                stream = sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=2048, dtype='int16', channels=1)
                stream.start()
            except Exception:
                # 某些蓝牙/虚拟麦克风不支持 16kHz，降级用默认输入设备采样率再重采样
                dev_info = sd.query_devices(kind='input')
                actual_rate = int(dev_info['default_samplerate'] or 44100)
                stream = sd.RawInputStream(samplerate=actual_rate, blocksize=2048, dtype='int16', channels=1)
                stream.start()

            self.state_changed.emit('listening')
            chunks_16k = []
            voiced_ms = 0
            silent_ms = 0
            total_ms = 0
            has_spoken = False

            while not self._stop_event.is_set():
                raw, overflowed = stream.read(1024)
                data = bytes(raw)
                if actual_rate != SAMPLE_RATE:
                    import numpy as np
                    arr = np.frombuffer(data, dtype=np.int16)
                    arr = resample_to_16k(arr, actual_rate)
                    data = arr.tobytes()
                chunks_16k.append(data)
                dur_ms = len(data) / 2.0 / SAMPLE_RATE * 1000.0
                total_ms += dur_ms

                rms = rms_int16(data)
                if rms > 320:
                    voiced_ms += dur_ms
                    silent_ms = 0
                    if voiced_ms > 180:
                        has_spoken = True
                else:
                    silent_ms += dur_ms

                # 喂给在线识别器获取中间文本
                try:
                    if rec.AcceptWaveform(data):
                        part = json.loads(rec.Result()).get('text', '').replace(' ', '')
                        if part:
                            self.partial_text.emit(part)
                    else:
                        part = json.loads(rec.PartialResult()).get('partial', '').replace(' ', '')
                        if part:
                            self.partial_text.emit(part)
                except Exception:
                    pass

                # 静音 1.5 秒自动结束，或最长 10 秒自动结束
                if has_spoken and silent_ms >= 1500:
                    break
                if total_ms >= 10000:
                    break

            self.state_changed.emit('recognizing')
            final_text = self._core.recognize_pcm(b''.join(chunks_16k), SAMPLE_RATE) if total_ms > 250 else ''
            if final_text:
                self.final_text.emit(final_text)
            else:
                self.error_occurred.emit('没有听清您的声音，请靠近麦克风大声一点再试，或直接在下方打字提问。')
        except Exception as e:
            msg = str(e)
            if any(k in msg.lower() for k in ('portaudio', 'device', 'microphone', 'permission', 'oserror')):
                self.error_occurred.emit('语音输入不可用：未检测到可用麦克风或麦克风被占用，您可以直接打字提问。')
            else:
                self.error_occurred.emit(f'语音识别异常（{msg}），您可以直接打字提问。')
        finally:
            self._is_running = False
            self.state_changed.emit('idle')
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass
