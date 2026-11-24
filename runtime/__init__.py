"""Nayeli 推理运行时（6 块工程方案）：
1. 单轮 5 步流水线（先拦、再算、后审）
2. 三层护栏（输入闸 + 粘性状态 + 流式/缓存输出闸）
3. 硬件优先状态机 + 轻量 CPU 意图分类 + 受限 JSON 解码
4. 静态 Prompt Cache 前缀 + 动态状态行 + 80% 上下文裁剪
5. 按状态切换解码参数 + 双停止符 + 超时/熔断兜底
6. 不可变发布包（SHA-256 校验）+ 每轮结构化 JSONL 遥测
"""
from .decoding import DecodeParams, decode_params_for_state, phase_fallback
from .guards import GuardDecision, InputGate, OutputGate
from .pipeline import TurnPipeline, TurnResult
from .prompt_builder import PromptBuilder
from .release_bundle import ReleaseBundle, create_bundle, verify_bundle
from .semantic import SemanticMatcher
from .session_state import HardwareEvent, SessionState, StateMachine
from .telemetry import TelemetryLogger

__all__ = [
    "DecodeParams",
    "GuardDecision",
    "HardwareEvent",
    "InputGate",
    "OutputGate",
    "PromptBuilder",
    "ReleaseBundle",
    "SemanticMatcher",
    "SessionState",
    "StateMachine",
    "TelemetryLogger",
    "TurnPipeline",
    "TurnResult",
    "create_bundle",
    "decode_params_for_state",
    "phase_fallback",
    "verify_bundle",
]
