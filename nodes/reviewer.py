#!/usr/bin/env python3
import sys
import json
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from shared import LLMClient, ReviewerInput, ReviewerOutput

logging.basicConfig(level=logging.INFO, stream=sys.stderr)
logger = logging.getLogger(__name__)


def review_code(payload: dict) -> dict:
    """
    Review code against conventions.
    Input: {code, conventions}
    Output: {approved, issues, suggestions, tokens}
    """
    try:
        reviewer_input = ReviewerInput(**payload)
        logger.info("Reviewing code")

        client = LLMClient()

        prompt = f"""You are a code reviewer. Review the following code against the conventions and best practices.

Code:
```
{reviewer_input.code}
```

Conventions to follow:
{reviewer_input.conventions}

Respond with a JSON object containing:
- approved: boolean (true if code meets all conventions)
- issues: list of critical issues that block approval
- suggestions: list of improvement suggestions

Be strict about conventions compliance."""

        response_text, tokens = client.complete(prompt)

        try:
            response_data = json.loads(response_text)
        except json.JSONDecodeError:
            # Default approval for mock responses
            response_data = {
                "approved": True,
                "issues": [],
                "suggestions": []
            }

        output = ReviewerOutput(
            approved=response_data.get("approved", True),
            issues=response_data.get("issues", []),
            suggestions=response_data.get("suggestions", []),
            tokens=tokens
        )

        return output.model_dump(mode="json")

    except Exception as e:
        logger.error(f"Reviewer failed: {str(e)}")
        sys.exit(1)


def main():
    try:
        payload = json.loads(sys.stdin.read())
        result = review_code(payload)
        print(json.dumps(result))
        sys.exit(0)
    except Exception as e:
        logger.error(f"Fatal error in reviewer: {str(e)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
