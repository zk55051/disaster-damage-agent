"""Optional whole-device NVML and target-process-tree RSS, in MiB throughout."""

import threading
import time
from typing import Self


class ResourceSampler:
    def __init__(self, gpu_index: int, pid: int | None, *, interval_s: float = 0.1) -> None:
        if interval_s <= 0:
            raise ValueError("sampling interval must be positive")
        self.gpu_index, self.pid, self.interval_s = gpu_index, pid, interval_s
        self.samples: list[dict] = []
        self.errors: list[str] = []
        self.peak_vram_mb = self.vram_baseline_mb = self.peak_rss_mb = None
        self.gpu_total_mb = self.gpu_name = self.driver = None
        self._nvml = self._handle = self._psutil = self._process = None
        self._event = threading.Event()
        self._thread = None
        self._rss_failed = self._vram_failed = False

    def _initialize(self):
        try:
            import pynvml

            pynvml.nvmlInit()
            self._nvml = pynvml
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(self.gpu_index)
            self.gpu_total_mb = pynvml.nvmlDeviceGetMemoryInfo(self._handle).total / 1024**2
            self.gpu_name = pynvml.nvmlDeviceGetName(self._handle)
            self.driver = pynvml.nvmlSystemGetDriverVersion()
            if isinstance(self.gpu_name, bytes):
                self.gpu_name = self.gpu_name.decode("utf-8")
            if isinstance(self.driver, bytes):
                self.driver = self.driver.decode("utf-8")
        except Exception as exc:
            self._vram_failed = True
            self.errors.append(f"NVML unavailable: {type(exc).__name__}: {exc}")
        try:
            import psutil

            if self.pid is None:
                raise ValueError("target service PID unavailable")
            self._psutil = psutil
            self._process = psutil.Process(self.pid)
        except Exception as exc:
            self._rss_failed = True
            self.errors.append(f"RSS unavailable: {type(exc).__name__}: {exc}")

    def _read_vram(self):
        return self._nvml.nvmlDeviceGetMemoryInfo(self._handle).used / 1024**2

    def _read_rss(self):
        # Process identity/create_time prevents following a recycled PID.
        if not self._process.is_running():
            raise ProcessLookupError("target service exited")
        processes = [self._process, *self._process.children(recursive=True)]
        total = 0
        for process in processes:
            try:
                total += process.memory_info().rss
            except self._psutil.NoSuchProcess:
                if process is self._process:
                    raise
        return total / 1024**2

    def _sample(self):
        vram = rss = None
        if not self._vram_failed:
            try:
                vram = self._read_vram()
                if self.vram_baseline_mb is None:
                    self.vram_baseline_mb = vram
                self.peak_vram_mb = max(self.peak_vram_mb or 0, vram)
            except Exception as exc:
                self._vram_failed = True
                self.vram_baseline_mb = self.peak_vram_mb = None
                self.errors.append(f"NVML sampling failed: {type(exc).__name__}: {exc}")
        if not self._rss_failed:
            try:
                rss = self._read_rss()
                self.peak_rss_mb = max(self.peak_rss_mb or 0, rss)
            except Exception as exc:
                self._rss_failed = True
                self.peak_rss_mb = None
                self.errors.append(f"RSS sampling failed: {type(exc).__name__}: {exc}")
        self.samples.append({"elapsed_s": time.monotonic() - self._started,
                             "vram_mb": vram, "rss_mb": rss})

    def _loop(self):
        while not self._event.wait(self.interval_s):
            self._sample()

    def __enter__(self) -> Self:
        if self._thread is not None:
            raise RuntimeError("sampler contexts cannot be reused")
        self._started = time.monotonic()
        self._initialize()
        self._sample()
        self._thread = threading.Thread(target=self._loop, name="ddagent-resource-sampler", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._event.set()
        self._thread.join()
        self._sample()
        if self._nvml is not None:
            try:
                self._nvml.nvmlShutdown()
            except Exception as error:
                self.errors.append(f"NVML shutdown failed: {error}")

    @property
    def result(self) -> dict:
        return {"peak_vram_mb": self.peak_vram_mb, "vram_baseline_mb": self.vram_baseline_mb,
                "peak_rss_mb": self.peak_rss_mb, "samples": list(self.samples), "errors": list(self.errors),
                "gpu_total_mb": self.gpu_total_mb, "gpu_name": self.gpu_name, "driver": self.driver}
