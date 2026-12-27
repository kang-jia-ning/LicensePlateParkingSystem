# -*- coding: utf-8 -*-
"""语音播报队列：单一守护线程内完成引擎创建与播报，避免 COM 跨套间调用与并发重入"""
import logging
import queue
import threading

logger = logging.getLogger(__name__)


class VoiceAnnouncer:
    def __init__(self, max_queue=5):
        self._queue = queue.Queue(maxsize=max_queue)
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, name='voice-announcer', daemon=True)
        self._thread.start()

    def speak(self, text, repeat_times=1):
        if not text:
            return
        item = (text, max(1, int(repeat_times)))
        if self._queue.full():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            pass

    def _init_sapi(self):
        import pythoncom
        pythoncom.CoInitialize()
        import win32com.client
        voice = win32com.client.Dispatch('SAPI.SpVoice')
        try:
            voices = voice.GetVoices()
            for i in range(voices.Count):
                v = voices.Item(i)
                desc = v.GetDescription()
                if 'chinese' in desc.lower() or 'zh' in desc.lower():
                    voice.Voice = v
                    break
        except Exception:
            pass
        voice.Rate = -2
        voice.Volume = 90
        return voice, pythoncom

    def _run(self):
        sapi_voice = None
        pythoncom_mod = None
        try:
            sapi_voice, pythoncom_mod = self._init_sapi()
            mode = 'sapi'
            logger.info('语音引擎已初始化: Windows SAPI')
        except Exception as e:
            logger.warning(f'SAPI 初始化失败，尝试回退 pyttsx3: {e}')
            mode = 'pyttsx3'
            try:
                import pyttsx3  # noqa: F401
            except Exception as ie:
                logger.error(f'语音功能不可用: {ie}')
                mode = None

        import time
        while not self._stop_event.is_set():
            try:
                item = self._queue.get(timeout=0.3)
            except queue.Empty:
                continue
            if item is None:
                break
            text, repeat = item
            if mode is None:
                continue
            for i in range(repeat):
                current_text = text if i == 0 else f'再次提醒，{text}'
                try:
                    if mode == 'sapi':
                        sapi_voice.Speak(current_text)
                    else:
                        import pyttsx3
                        engine = pyttsx3.init()
                        engine.setProperty('rate', 110)
                        engine.setProperty('volume', 0.95)
                        for v in engine.getProperty('voices'):
                            if 'chinese' in v.name.lower() or 'zh' in v.id.lower():
                                engine.setProperty('voice', v.id)
                                break
                        engine.say(current_text)
                        engine.runAndWait()
                        engine.stop()
                    if i < repeat - 1:
                        time.sleep(1.0)
                except Exception as e:
                    logger.warning(f'语音播报失败: {e}')
                    break

        # 必须先释放 COM 对象引用，再调用 CoUninitialize，否则退出时 IUnknown 释放会触发异常
        sapi_voice = None
        if pythoncom_mod is not None:
            try:
                pythoncom_mod.CoUninitialize()
            except Exception:
                pass

    def clear_queue(self):
        """清空尚未开始播报的排队项（用于小助手新回答时打断旧的长篇播报）"""
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is None:
                try:
                    self._queue.put_nowait(None)
                except queue.Full:
                    pass
                break

    def stop(self):
        self._stop_event.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        self._thread.join(timeout=2.0)
