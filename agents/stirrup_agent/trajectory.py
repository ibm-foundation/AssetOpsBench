"""Convert Stirrup 0.2 message history to Harbor's ATIF models on the host."""

import json
from datetime import datetime, timezone
from uuid import uuid4

from harbor.models.trajectories import (
    Agent,
    FinalMetrics,
    Metrics,
    Observation,
    ObservationResult,
    Step,
    ToolCall,
    Trajectory,
)


def text(content):
    if isinstance(content, str):
        return content
    return "\n".join(part.get("text", json.dumps(part)) for part in content)


def tool_call(block):
    try:
        arguments = json.loads(block["arguments"])
    except ValueError:
        arguments = None
    valid = isinstance(arguments, dict)
    return ToolCall(
        tool_call_id=block["tool_call_id"],
        function_name=block["name"],
        arguments=arguments if valid else {},
        extra=None if valid else {"raw_arguments": block["arguments"]},
    )


def to_atif(history, model, version):
    steps, owners = [], {}
    for group_index, group in enumerate(history):
        for index, message in enumerate(group):
            if message["role"] == "tool":
                owner = owners[message["tool_call_id"]]
                if owner.observation is None:
                    owner.observation = Observation(results=[])
                owner.observation.results.append(
                    ObservationResult(
                        source_call_id=message["tool_call_id"],
                        content=text(message["content"]),
                        extra={
                            key: message[key]
                            for key in ("success", "args_was_valid")
                            if key in message
                        },
                    )
                )
                continue
            assistant = message["role"] == "assistant"
            blocks = message.get("blocks", [])
            step = Step(
                step_id=len(steps) + 1,
                source="agent" if assistant else message["role"],
                message="\n".join(b["text"] for b in blocks if b["kind"] == "text")
                if assistant
                else text(message["content"]),
            )
            # Compaction repeats the initial system/task context in later groups.
            if group_index and index < len(history[0]) and message == history[0][index]:
                step.is_copied_context = True
            if assistant:
                step.reasoning_content = (
                    "\n".join(
                        b["content"]
                        for b in blocks
                        if b["kind"] in ("reasoning", "signed_reasoning")
                    )
                    or None
                )
                calls = [tool_call(b) for b in blocks if b["kind"] == "tool_call"]
                step.tool_calls = calls or None
                for call in calls:
                    owners[call.tool_call_id] = step
                usage = message["token_usage"]
                step.metrics = Metrics(
                    prompt_tokens=usage["input"],
                    completion_tokens=usage["answer"] + usage["reasoning"],
                )
                if message.get("request_end_time") is not None:
                    step.timestamp = datetime.fromtimestamp(
                        message["request_end_time"], timezone.utc
                    ).isoformat()
            steps.append(step)
    return Trajectory(
        session_id=str(uuid4()),
        agent=Agent(name="stirrup", version=version, model_name=model),
        steps=steps,
        final_metrics=FinalMetrics(
            total_prompt_tokens=sum(
                step.metrics.prompt_tokens for step in steps if step.metrics
            ),
            total_completion_tokens=sum(
                step.metrics.completion_tokens for step in steps if step.metrics
            ),
            total_steps=len(steps),
        ),
    )
