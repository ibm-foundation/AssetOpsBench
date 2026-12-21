"""ATIF conversion edge cases without model calls."""

import unittest

from agents.stirrup_agent.trajectory import to_atif


class TrajectoryTests(unittest.TestCase):
    def test_parallel_tool_results_malformed_arguments_and_compacted_context(self):
        context = [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Task"},
        ]
        history = [
            [
                *context,
                {
                    "role": "assistant",
                    "blocks": [
                        {"kind": "text", "text": "Running tools"},
                        {
                            "kind": "reasoning",
                            "content": "A model-supplied explanation",
                        },
                        {
                            "kind": "tool_call",
                            "name": "code_exec",
                            "tool_call_id": "a",
                            "arguments": '{"cmd":"printf ok"}',
                        },
                        {
                            "kind": "tool_call",
                            "name": "code_exec",
                            "tool_call_id": "b",
                            "arguments": "{broken",
                        },
                    ],
                    "token_usage": {"input": 10, "answer": 2, "reasoning": 3},
                    "request_end_time": 1_700_000_000,
                },
                {
                    "role": "tool",
                    "tool_call_id": "b",
                    "content": "Invalid arguments",
                    "success": False,
                    "args_was_valid": False,
                },
                {"role": "tool", "tool_call_id": "a", "content": "ok", "success": True},
            ],
            [
                *context,
                {"role": "user", "kind": "summary", "content": "Compacted history"},
                {
                    "role": "assistant",
                    "blocks": [{"kind": "text", "text": "Done"}],
                    "token_usage": {"input": 20, "answer": 4, "reasoning": 0},
                },
            ],
        ]
        trajectory = to_atif(history, "openai/test", "0.2.1")
        self.assertEqual([s.step_id for s in trajectory.steps], list(range(1, 8)))
        step = trajectory.steps[2]
        self.assertEqual(step.message, "Running tools")
        self.assertEqual(step.reasoning_content, "A model-supplied explanation")
        self.assertEqual(step.metrics.completion_tokens, 5)
        self.assertEqual(step.timestamp, "2023-11-14T22:13:20+00:00")
        self.assertEqual(step.tool_calls[0].arguments, {"cmd": "printf ok"})
        self.assertEqual(step.tool_calls[1].extra, {"raw_arguments": "{broken"})
        self.assertEqual(
            [r.source_call_id for r in step.observation.results], ["b", "a"]
        )
        self.assertFalse(step.observation.results[0].extra["success"])
        self.assertTrue(trajectory.steps[3].is_copied_context)
        self.assertTrue(trajectory.steps[4].is_copied_context)
        self.assertEqual(trajectory.steps[5].message, "Compacted history")
        self.assertEqual(trajectory.final_metrics.total_prompt_tokens, 30)
        self.assertEqual(trajectory.final_metrics.total_completion_tokens, 9)


if __name__ == "__main__":
    unittest.main()
