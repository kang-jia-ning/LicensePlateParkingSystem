# -*- coding: utf-8 -*-
"""后台车牌识别工作线程（Worker + QThread），推理期间不阻塞 UI 主线程"""
import threading
import time

from PyQt6.QtCore import QObject, pyqtSignal, Qt

import detect_tools as tools


class PlateRecognitionWorker(QObject):
    task_requested = pyqtSignal(object)
    finished = pyqtSignal(object)
    error = pyqtSignal(str)
    status = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._pending_user = None
        self._state_lock = threading.Lock()

    def is_busy(self):
        with self._state_lock:
            return self._busy

    def submit(self, image_bgr, algorithm, source, is_entry=True, file_path='', force=False):
        """投递一帧/一张图到后台推理。
        摄像头/视频连续帧在推理忙时直接丢弃避免队列积压；
        force=True（用户主动选图、拖拽、拍照或切换模型重识别）在忙时写入单槽优先队列，
        当前帧跑完立即执行最新一条用户任务，绝不静默丢失。
        """
        if image_bgr is None:
            return False
        task = {
            'image': image_bgr.copy(),
            'algorithm': algorithm,
            'source': source,
            'is_entry': bool(is_entry),
            'file_path': file_path,
            'force': bool(force),
        }
        with self._state_lock:
            if self._busy:
                if force:
                    self._pending_user = task
                    return True
                return False
            self._busy = True
        self.task_requested.emit(task)
        return True

    def _run_task(self, task):
        current = task
        while current is not None:
            self._run_single(current)
            with self._state_lock:
                nxt = self._pending_user
                self._pending_user = None
                if nxt is None:
                    self._busy = False
            current = nxt

    def _run_single(self, task):
        payload = {
            'image': task['image'],
            'drawn_image': task['image'],
            'plate': None,
            'boxes': None,
            'color': '未知',
            'corrected': None,
            'original_plate': None,
            'comparison': None,
            'quad': None,
            'source': task['source'],
            'is_entry': task['is_entry'],
            'file_path': task.get('file_path', ''),
            'algorithm': task.get('algorithm', ''),
            'perf': {},
        }
        try:
            algorithm = task['algorithm']
            if algorithm == 'YOLO+LPRNet' and tools.plate_detector is None:
                self.status.emit('正在加载 YOLO+LPRNet 模型（首次加载需数秒）...')
            elif algorithm == 'YOLO-OBB+LPRNet' and tools.obb_detector is None:
                self.status.emit('正在加载 YOLO-OBB 模型（首次加载需数秒）...')
            elif algorithm == 'HyperLPR':
                self.status.emit('正在运行 HyperLPR 识别...')
            elif algorithm == 'Chinese LPR Transformer' and tools.transformer_detector is None:
                self.status.emit('正在加载 Transformer 识别模型...')

            t_start = time.perf_counter()
            result = tools.detect_plate_with_algorithm(task['image'], algorithm)
            infer_ms = round((time.perf_counter() - t_start) * 1000.0, 1)
            stats = dict(getattr(tools, 'LAST_PERF_STATS', {}) or {})
            stats['infer_ms'] = infer_ms
            stats['algorithm'] = algorithm
            try:
                stats['device'] = stats.get('device') or ('GPU' if __import__('torch').cuda.is_available() else 'CPU')
            except Exception:
                stats['device'] = stats.get('device') or 'CPU'
            payload['perf'] = stats
            values = list(result)
            payload['drawn_image'] = values[0] if len(values) > 0 and values[0] is not None else task['image']
            payload['plate'] = values[1] if len(values) > 1 else None
            payload['boxes'] = values[2] if len(values) > 2 else None
            payload['corrected'] = values[3] if len(values) > 3 else None
            payload['color'] = values[4] if len(values) > 4 and values[4] else '未知'
            payload['original_plate'] = values[5] if len(values) > 5 else None
            payload['comparison'] = values[6] if len(values) > 6 else None
            payload['quad'] = values[7] if len(values) > 7 else None
            if payload['plate']:
                self.status.emit(f"识别完成: {payload['plate']}")
            else:
                self.status.emit('未识别到车牌')
        except Exception as e:
            self.error.emit(str(e))
            self.finished.emit(payload)
        else:
            self.finished.emit(payload)


class RecognitionThreadManager(QObject):
    """封装 QThread 生命周期与 Worker 投递，便于 MainWindow 直接调用"""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PyQt6.QtCore import QThread
        self.thread = QThread(self)
        self.worker = PlateRecognitionWorker()
        self.worker.moveToThread(self.thread)
        self.worker.task_requested.connect(self.worker._run_task, Qt.ConnectionType.QueuedConnection)
        self.thread.start()

    def submit(self, image_bgr, algorithm, source, is_entry=True, file_path='', force=False):
        return self.worker.submit(image_bgr, algorithm, source, is_entry, file_path, force=force)

    @property
    def finished_signal(self):
        return self.worker.finished

    @property
    def error_signal(self):
        return self.worker.error

    @property
    def status_signal(self):
        return self.worker.status

    def stop(self):
        if self.thread.isRunning():
            self.thread.quit()
            self.thread.wait(2000)
