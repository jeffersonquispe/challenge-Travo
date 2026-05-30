import os
import json
from .models import TokenUsage


class LLMClient:
    def __init__(self):
        self.mock_mode = os.getenv("LLM_MOCK", "true").lower() == "true"
        self.provider = os.getenv("LLM_PROVIDER", "anthropic")

        if not self.mock_mode:
            if self.provider == "anthropic":
                from anthropic import Anthropic
                self.client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
            elif self.provider == "openai":
                from openai import OpenAI
                self.client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

    def complete(self, prompt: str) -> tuple[str, TokenUsage]:
        """
        Call LLM and return (text, TokenUsage).
        In mock mode, returns deterministic responses.
        """
        if self.mock_mode:
            return self._mock_complete(prompt)

        if self.provider == "anthropic":
            return self._anthropic_complete(prompt)
        elif self.provider == "openai":
            return self._openai_complete(prompt)
        else:
            raise ValueError(f"Unknown provider: {self.provider}")

    def _mock_complete(self, prompt: str) -> tuple[str, TokenUsage]:
        """Return deterministic mock responses based on prompt context."""
        # Mock responses for different node types
        if "task" in prompt.lower() and "break" in prompt.lower():
            # planner response
            response = json.dumps({
                "tasks": [
                    {"id": "task1", "description": "Setup environment", "priority": "high"},
                    {"id": "task2", "description": "Create API routes", "priority": "high"}
                ],
                "stack": "Python FastAPI",
                "conventions": "PEP 8, type hints, docstrings"
            })
        elif "code" in prompt.lower() and "generate" in prompt.lower():
            # codegen response
            response = """def hello_world():
    '''A simple hello world function.'''
    return "Hello, World!"
"""
        elif "review" in prompt.lower() or "check" in prompt.lower():
            # reviewer response
            response = json.dumps({
                "approved": True,
                "issues": [],
                "suggestions": ["Add type hints to function parameters"]
            })
        elif "validate" in prompt.lower() or "syntax" in prompt.lower():
            # validator response
            response = json.dumps({
                "passed": True,
                "errors": [],
                "warnings": []
            })
        else:
            response = "Task completed successfully."

        tokens = TokenUsage(
            input=len(prompt.split()),
            output=len(response.split()),
            model="mock-gpt-4"
        )
        return response, tokens

    def _anthropic_complete(self, prompt: str) -> tuple[str, TokenUsage]:
        """Call Anthropic API."""
        message = self.client.messages.create(
            model="claude-3-5-sonnet-20241022",
            max_tokens=2048,
            messages=[{"role": "user", "content": prompt}]
        )
        text = message.content[0].text
        tokens = TokenUsage(
            input=message.usage.input_tokens,
            output=message.usage.output_tokens,
            model="claude-3-5-sonnet-20241022"
        )
        return text, tokens

    def _openai_complete(self, prompt: str) -> tuple[str, TokenUsage]:
        """Call OpenAI API."""
        response = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=2048
        )
        text = response.choices[0].message.content
        tokens = TokenUsage(
            input=response.usage.prompt_tokens,
            output=response.usage.completion_tokens,
            model="gpt-4o-mini"
        )
        return text, tokens
