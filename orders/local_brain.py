"""Process-owned offline model. Only the planner thread performs model I/O."""

import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
from http.client import HTTPConnection

SERVER = "local/models/llama.cpp/b13030-vulkan-x64/llama-server.exe"
MODEL = "local/models/Qwen3.5-4B-GGUF/Qwen3.5-4B-Q4_K_M.gguf"
MODES = ("存钱", "升级", "慢搜", "抢救")
SYSTEM = """你是云顶之弈的整局运营主控。只在给定候选中选策略，输出约束JSON。
now管当前，next管下一回合。阵容已明确优先保留，未确认版本的排名只作参考。
存钱=买核心不D，升级=允许本地按经验和金钱判断升级，慢搜=留级有限刷新，抢救=低血立刻搜牌保命。
早期高血优先经济和关键人口，考虑利息和强化的存钱要求。没有到搜牌等级且高血时偏向存钱或升级。
已到追牌等级且主力未达标应留级慢搜。低血濒死且有目标优先抢救，不贪利息。
core是最优先弈子，floor是至少保留金币，route是建议路线，选择沿用表示不转阵。
下一回合按当前强度、资源和目标预判，装备、星级、解锁和同行也要考虑。"""


def schema(brief):
    choices = dict(
        now=brief["可执行"],
        next=MODES,
        core=brief["候选主力"] or ["沿用"],
        floor=brief["留金选项"],
        route=["沿用", *brief["可选路线"]],
    )
    return dict(
        type="object",
        additionalProperties=False,
        required=list(choices),
        properties={k: dict(type="string", enum=list(v)) for k, v in choices.items()},
    )


def checked(brief, reply):
    spec = schema(brief)
    if (
        not isinstance(reply, dict)
        or set(reply) != set(spec["required"])
        or any(reply[k] not in prop["enum"] for k, prop in spec["properties"].items())
    ):
        raise ValueError("策略不在本次候选范围")
    return reply


class LocalModel:
    def __init__(self):
        self.server = Path(os.getenv("TFT_LLAMA_SERVER", SERVER))
        self.model = Path(os.getenv("TFT_GGUF", MODEL))
        self.lock = threading.Lock()
        self.process = None
        self.closed = threading.Event()
        self.key = secrets.token_hex(20)

    def _http(self, path, body=None, timeout=1):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            data = (
                json.dumps(body, ensure_ascii=False).encode("utf-8") if body else None
            )
            conn.request(
                "POST" if body else "GET",
                path,
                body=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + self.key,
                },
            )
            res = conn.getresponse()
            raw = res.read(65536)
            if res.status != 200:
                raise RuntimeError(f"模型响应 {res.status}")
            return json.loads(raw.decode("utf-8"))
        finally:
            conn.close()

    def start(self):
        if os.environ.get("TFT_EXPLICIT_LOCAL_BENCHMARK") != "1":
            raise RuntimeError("本机推理已停用，历史对照从已保存的结果读取")
        if not self.server.is_file() or not self.model.is_file():
            raise FileNotFoundError("本地推理程序或模型缺失")
        with self.lock:
            if self.closed.is_set():
                raise RuntimeError("模型已关闭")
            if self.process and self.process.poll() is None:
                return
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                self.port = sock.getsockname()[1]
            self.process = subprocess.Popen(
                [
                    str(self.server),
                    "-m",
                    str(self.model),
                    "--offline",
                    "--no-webui",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(self.port),
                    "--api-key",
                    self.key,
                    "--reasoning",
                    "off",
                    "-np",
                    "1",
                    "-c",
                    "4096",
                    "-t",
                    "3",
                    "-ngl",
                    "99",
                    "--cache-ram",
                    "0",
                    "--log-disable",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        until = time.monotonic() + 30
        while not self.closed.is_set() and time.monotonic() < until:
            if self.process.poll() is not None:
                raise RuntimeError("本地模型进程退出")
            try:
                if self._http("/health").get("status") == "ok":
                    return
            except (OSError, RuntimeError):
                pass
            self.closed.wait(0.1)
        self.stop()
        raise TimeoutError("本地模型启动超时")

    def __call__(self, brief):
        self.start()
        payload = dict(
            messages=[
                dict(role="system", content=SYSTEM),
                dict(
                    role="user",
                    content=json.dumps(
                        brief, ensure_ascii=False, separators=(",", ":")
                    ),
                ),
            ],
            temperature=0,
            max_tokens=128,
            stream=False,
            response_format=dict(type="json_object", schema=schema(brief)),
        )
        try:
            result = self._http("/v1/chat/completions", payload, timeout=38)
            return checked(
                brief, json.loads(result["choices"][0]["message"]["content"])
            )
        except (OSError, TimeoutError):
            self.stop()
            raise

    def stop(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.terminate()
                self.process.wait(timeout=3)

    def close(self):
        self.closed.set()
        self.stop()
