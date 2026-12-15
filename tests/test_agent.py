"""Tests for the interactive engineering Q&A."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import agent
from google.genai.errors import ServerError


class InteractiveQATests(unittest.TestCase):
    def test_answers_question_with_run_context_and_exits(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            input_path = root / "test_run.json"
            report_path = root / "report.md"
            input_path.write_text(
                json.dumps({"run_id": "RUN-TEST", "telemetry": []}),
                encoding="utf-8",
            )
            report_path.with_suffix(".json").write_text(
                json.dumps({"run_id": "RUN-TEST", "analysis": {}}),
                encoding="utf-8",
            )
            client = SimpleNamespace(
                models=SimpleNamespace(
                    generate_content=Mock(
                        return_value=SimpleNamespace(text="The run contains one test record.")
                    )
                )
            )

            with (
                patch.object(agent.genai, "Client", return_value=client),
                patch("builtins.input", side_effect=["Summarize this run.", "exit"]),
                patch("builtins.print") as print_mock,
            ):
                agent.run_interactive_qa(input_path, report_path)

            call = client.models.generate_content.call_args
            request = json.loads(call.kwargs["contents"])
            self.assertEqual(request["context"]["test_run"]["run_id"], "RUN-TEST")
            self.assertEqual(request["question"], "Summarize this run.")
            self.assertIn("professional technical English", call.kwargs["config"].system_instruction)
            self.assertEqual(client.models.generate_content.call_count, 1)
            self.assertTrue(
                any(
                    "The run contains one test record." in str(args)
                    for args, _ in print_mock.call_args_list
                )
            )


class GeminiFallbackTests(unittest.TestCase):
    def test_retries_with_fallback_model_on_primary_503(self) -> None:
        response = object()
        generate_content = Mock(
            side_effect=[ServerError(503, {}), response]
        )
        client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))

        result = agent._generate_content_with_fallback(
            client,
            model=agent.MODEL_NAME,
            contents="test request",
        )

        self.assertIs(result, response)
        self.assertEqual(generate_content.call_count, 2)
        self.assertEqual(generate_content.call_args_list[0].kwargs["model"], agent.MODEL_NAME)
        self.assertEqual(
            generate_content.call_args_list[1].kwargs["model"],
            agent.FALLBACK_MODEL_NAME,
        )
        self.assertEqual(
            generate_content.call_args_list[1].kwargs["contents"],
            "test request",
        )

    def test_does_not_retry_for_non_503_server_errors(self) -> None:
        error = ServerError(500, {})
        generate_content = Mock(side_effect=error)
        client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))

        with self.assertRaises(ServerError):
            agent._generate_content_with_fallback(
                client,
                model=agent.MODEL_NAME,
                contents="test request",
            )

        generate_content.assert_called_once()


if __name__ == "__main__":
    unittest.main()
