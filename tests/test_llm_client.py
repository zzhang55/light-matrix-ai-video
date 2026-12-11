import socket
import json
import urllib.error
import unittest
from unittest.mock import patch

from services import text_model_client as llm_client


class TextModelClientTests(unittest.TestCase):
    def setUp(self):
        self.environ = {
            "TEXT_LLM_API_KEY": "test-key",
            "TEXT_LLM_TIMEOUT_SECONDS": "12",
            "TEXT_LLM_MAX_ATTEMPTS": "1",
        }
        self.env_patch = patch.dict("os.environ", self.environ, clear=False)
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()

    def test_timeout_is_classified_and_has_a_trace_id(self):
        with patch(
            "services.text_model_client.urllib.request.urlopen",
            side_effect=socket.timeout(),
        ):
            with self.assertRaises(llm_client.LLMCallError) as raised:
                llm_client.chat_json([{"role": "user", "content": "{}"}], max_attempts=1)

        self.assertEqual(raised.exception.category, "timeout")
        self.assertTrue(raised.exception.retryable)
        metadata = llm_client.last_call()
        self.assertEqual(metadata["error_category"], "timeout")
        self.assertTrue(metadata["request_id"])
        self.assertEqual(metadata["attempt_count"], 1)

    def test_missing_key_never_attempts_a_network_call(self):
        with patch.dict("os.environ", {"TEXT_LLM_API_KEY": ""}, clear=False):
            with patch(
                "services.text_model_client.urllib.request.urlopen"
            ) as urlopen:
                with self.assertRaises(llm_client.LLMCallError) as raised:
                    llm_client.chat_json([{"role": "user", "content": "{}"}])

        self.assertEqual(raised.exception.category, "missing_api_key")
        urlopen.assert_not_called()

    def test_fast_network_error_retries_but_timeout_does_not(self):
        class Response:
            status = 200
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"choices":[{"message":{"content":"{\\"ok\\":true}"}}]}'

        with patch(
            "services.text_model_client.urllib.request.urlopen",
            side_effect=[urllib.error.URLError("offline"), Response()],
        ) as urlopen, patch("services.text_model_client.time.sleep"):
            content, _ = llm_client.chat_json(
                [{"role": "user", "content": "{}"}],
                max_attempts=2,
                retry_categories={"network_error", "rate_limited", "provider_unavailable"},
                total_timeout_seconds=18,
            )
        self.assertIn('"ok"', content)
        self.assertEqual(urlopen.call_count, 2)

        with patch(
            "services.text_model_client.urllib.request.urlopen",
            side_effect=socket.timeout(),
        ) as urlopen:
            with self.assertRaises(llm_client.LLMCallError) as raised:
                llm_client.chat_json(
                    [{"role": "user", "content": "{}"}],
                    max_attempts=2,
                    retry_categories={"network_error", "rate_limited", "provider_unavailable"},
                    total_timeout_seconds=18,
                )
        self.assertEqual(raised.exception.category, "timeout")
        self.assertEqual(urlopen.call_count, 1)

    def test_creative_call_can_enable_thinking_without_global_env_change(self):
        captured = {}

        class Response:
            status = 200
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return (
                    b'{"choices":[{"message":{"content":'
                    b'"{\\"ok\\":true}"}}]}'
                )

        def open_request(request, timeout):
            captured["payload"] = json.loads(
                request.data.decode("utf-8")
            )
            captured["timeout"] = timeout
            return Response()

        with patch(
            "services.text_model_client.urllib.request.urlopen",
            side_effect=open_request,
        ):
            llm_client.chat_json(
                [{"role": "user", "content": "{}"}],
                thinking_type="enabled",
                max_attempts=1,
            )

        self.assertEqual(
            captured["payload"]["thinking"],
            {"type": "enabled"},
        )

    def test_explicit_timeout_retry_keeps_a_full_second_request_budget(self):
        clock = [0.0]
        request_timeouts = []

        class Response:
            status = 200
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return (
                    b'{"choices":[{"message":{"content":'
                    b'"{\\"ok\\":true}"}}]}'
                )

        def monotonic():
            return clock[0]

        def sleep(seconds):
            clock[0] += seconds

        def open_request(_request, timeout):
            request_timeouts.append(timeout)
            if len(request_timeouts) == 1:
                clock[0] += 90
                raise socket.timeout()
            return Response()

        with (
            patch(
                "services.text_model_client.urllib.request.urlopen",
                side_effect=open_request,
            ),
            patch(
                "services.text_model_client.time.monotonic",
                side_effect=monotonic,
            ),
            patch(
                "services.text_model_client.time.sleep",
                side_effect=sleep,
            ),
            patch(
                "services.text_model_client.random.uniform",
                return_value=0,
            ),
        ):
            content, _ = llm_client.chat_json(
                [{"role": "user", "content": "{}"}],
                timeout_seconds=90,
                max_attempts=2,
                retry_categories={"timeout"},
                total_timeout_seconds=240,
                queue_timeout_seconds=45,
            )

        self.assertIn('"ok"', content)
        self.assertEqual(request_timeouts, [90, 90])


if __name__ == "__main__":
    unittest.main()
