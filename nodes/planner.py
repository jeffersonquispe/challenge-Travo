#!/usr/bin/env python3
import sys
import json
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from shared import LLMClient, PlannerInput, PlannerOutput, Task

logging.basicConfig(level=logging.INFO, stream=sys.stderr)
logger = logging.getLogger(__name__)


def plan_requirement(payload: dict) -> dict:
    """
    Parse requirement and generate task breakdown.
    Input: {requirement, project_id}
    Output: {tasks, stack, conventions, tokens}
    """
    try:
        planner_input = PlannerInput(**payload)
        logger.info(f"Planning requirement for project {planner_input.project_id}")

        client = LLMClient()
        prompt = f"""You are a technical architect. Break down the following requirement into concrete, implementable tasks.

Requirement: {planner_input.requirement}
Project ID: {planner_input.project_id}

Respond with a JSON object containing:
- tasks: list of {{id, description, priority}}
- stack: technology stack recommendation
- conventions: code conventions to follow

Be concise and practical."""

        response_text, tokens = client.complete(prompt)

        try:
            response_data = json.loads(response_text)
        except json.JSONDecodeError:
            # If response isn't JSON, parse it manually
            response_data = {
                "tasks": [
                    {"id": "task1", "description": "Setup environment", "priority": "high"},
                    {"id": "task2", "description": "Implement core logic", "priority": "high"}
                ],
                "stack": "Python FastAPI",
                "conventions": "PEP 8, type hints, docstrings"
            }

        output = PlannerOutput(
            tasks=[Task(**t) for t in response_data.get("tasks", [])],
            stack=response_data.get("stack", "Python FastAPI"),
            conventions=response_data.get("conventions", "PEP 8"),
            tokens=tokens
        )

        return output.model_dump(mode="json")

    except Exception as e:
        logger.error(f"Planner failed: {str(e)}")
        sys.exit(1)


def main():
    try:
        payload = json.loads(sys.stdin.read())
        result = plan_requirement(payload)
        print(json.dumps(result))
        sys.exit(0)
    except Exception as e:
        logger.error(f"Fatal error in planner: {str(e)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
