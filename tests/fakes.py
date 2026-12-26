"""Ersatz für die Google-, Drive-, OpenAI- und Anthropic-Dienste. Nichts hier ruft das Netzwerk auf.

Die Implementierungen liegen nach Anbieter getrennt in fake_gemini.py, fake_drive.py, fake_openai.py und fake_claude.py;
dieses Modul sammelt und re-exportiert alle öffentlichen Symbole, damit bestehende Importe stabil bleiben.
"""
from fake_claude import (
    REAL_ANTHROPIC,
    ClaudeError,
    FakeClaude,
    batch_json,
    bytes_response,
    claude_errored,
    file_json,
    install_claude,
    json_response,
    jsonl_response,
    make_claude_message,
    real_claude_client,
)
from fake_drive import FakeDrive, install_drive
from fake_gemini import (
    ApiError,
    ConnectTimeout,
    FakeGemini,
    InteractionsError,
    ReadTimeout,
    install,
    make_interaction,
    make_name_response,
)
from fake_openai import (
    FakeOpenAI,
    OpenAIError,
    citation,
    code_call,
    install_openai,
    make_openai_body,
    make_response,
    openai_json_response,
    real_openai_client,
)

__all__ = [
    "ApiError",
    "ClaudeError",
    "ConnectTimeout",
    "FakeClaude",
    "FakeDrive",
    "FakeGemini",
    "FakeOpenAI",
    "InteractionsError",
    "OpenAIError",
    "REAL_ANTHROPIC",
    "ReadTimeout",
    "batch_json",
    "bytes_response",
    "citation",
    "claude_errored",
    "code_call",
    "file_json",
    "install",
    "install_claude",
    "install_drive",
    "install_openai",
    "json_response",
    "jsonl_response",
    "make_claude_message",
    "make_interaction",
    "make_name_response",
    "make_openai_body",
    "make_response",
    "openai_json_response",
    "real_claude_client",
    "real_openai_client",
]
