"""Boundary-only progress and cancellation with schema-checked batch replies."""
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from swcli.sdk import BatchCallbackError, BatchCancelled, BatchProgress, BatchStep, Client, parse_batch_plan
import test_batch_profile as profiles
from test_batch_reopen import REOPEN, host, reply
from test_sdk import document, envelope
from test_sdk_batch import CONTEXT


def save(operation, parameters, **kwargs):
    return envelope(dict(ok=True, action=operation, document=document(10), document_after=document(11),
                         api_saved=True, save_errors=0, save_warnings=0, save_error_names=[], save_warning_names=[]),
                    request_id=kwargs["request_id"])


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.client = Client(session_id="batch-test")
        self.steps = [BatchStep("document.save")] * 3

    @patch("swcli.sdk.client.call_daemon")
    def test_preflight_and_precancel(self, send):
        with self.assertRaises(ValueError):
            self.client.execute_batch(self.steps + [BatchStep("document.open")], cancelled=lambda: True, **CONTEXT)
        async def async_callback(event):
            pass

        for bad in (1, async_callback):
            with self.assertRaises(TypeError):
                self.client.execute_batch(self.steps, progress=bad, **CONTEXT)
        for hook, kind in [(lambda: True, BatchCancelled), (lambda: 1, BatchCallbackError),
                           (Mock(side_effect=OSError), BatchCallbackError)]:
            progress = Mock()
            result = self.client.execute_batch(self.steps, cancelled=hook, progress=progress, **CONTEXT)
            self.assertEqual([r.status for r in result], ["not_executed"] * 3)
            self.assertIsInstance(result[0].error, kind)
            self.assertIsNone(result[1].error)
            progress.assert_not_called()
        send.assert_not_called()

    @patch("swcli.sdk.client.call_daemon")
    def test_cancellation_during_save_keeps_receipt_and_stops_next_request(self, send):
        stop = Event()
        events = []

        def during(*args, **kwargs):
            stop.set()
            self.assertFalse(events)
            return save(*args, **kwargs)

        send.side_effect = during
        result = self.client.execute_batch(self.steps, cancelled=stop.is_set, progress=events.append, **CONTEXT)
        self.assertEqual([r.status for r in result], ["succeeded", "not_executed", "not_executed"])
        self.assertIsInstance(result[1].error, BatchCancelled)
        self.assertTrue(result[0].response.require_result()["api_saved"])
        expected = BatchProgress(1, 3, "document.save", result[0].request_id, "succeeded", None, True)
        self.assertEqual(events, [expected])
        self.assertEqual(json.loads(json.dumps(expected.to_dict())), vars(expected))
        send.assert_called_once()

    @patch("swcli.sdk.client.call_daemon")
    def test_observer_failure_cannot_mask_business_failure_or_unknown_outcome(self, send):
        def conflict(*args, **kwargs):
            return envelope(success=False, request_id=kwargs["request_id"],
                            error={"code": "DocumentUpdateConflict", "message": "changed"})
        for send.side_effect, status in [(conflict, "failed"), (TimeoutError, "outcome_unknown"), (save, "succeeded")]:
            send.reset_mock()
            observer = Mock(side_effect=OSError("sink"))
            poll = Mock(return_value=False)
            a, b, c = self.client.execute_batch(self.steps, progress=observer, cancelled=poll, **CONTEXT)
            self.assertEqual((a.status, b.status, c.status), (status, "not_executed", "not_executed"))
            self.assertIsInstance(a.progress_error.__cause__, OSError)
            event, = observer.call_args.args
            self.assertEqual(event.status, status)
            if status == "failed":
                self.assertEqual(a.response.error.message, "changed")
            elif status == "outcome_unknown":
                self.assertTrue(event.may_have_changed)
                self.assertIsNone(event.api_saved)
                self.assertIsNotNone(a.error)
            else:
                self.assertIs(b.error, a.progress_error)
            send.assert_called_once()
            poll.assert_called_once()

    @patch("swcli.sdk.client.call_daemon")
    def test_poll_cannot_redirect_writer(self, send):
        def redirect():
            self.client.endpoint = "127.0.0.1:1234"
            return False

        result = self.client.execute_batch(self.steps, cancelled=redirect, **CONTEXT)
        self.assertEqual(result[0].status, "not_executed")
        self.assertIn("endpoint", str(result[0].error))
        send.assert_not_called()

    def test_reference_cancellation_before_extrude(self):
        fx = profiles.ProfileBatch()
        fx.setUp()
        events = []
        with patch("swcli.sdk.client.call_daemon", side_effect=fx.send):
            a, b = Client(session_id=profiles.OWNER).execute_batch(parse_batch_plan(profiles.plan()),
                progress=events.append, cancelled=lambda: bool(events), **profiles.CTX)
        self.assertEqual([r.status for r in (a, b)], ["succeeded", "not_executed"])
        self.assertEqual(len(fx.calls), 1)
        self.assertEqual(events[0].operation, "sketch.inspect")
        self.assertIsInstance(b.error, BatchCancelled)

    def test_save_to_independent_reader_boundary(self):
        for mode in ("cancel", "observer", "reader_failure", "complete"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "part.SLDPRT"
                path.write_bytes(b"model")
                fx = profiles.EditBatch()
                fx.setUp()
                steps = parse_batch_plan(fx.saved_plan() + [dict(operation=REOPEN)])
                replies = [fx.first, fx.edit, fx.fresh, fx.boss, fx.save]
                for row in replies:
                    row["document"]["path"] = str(path)
                after = fx.save["document_after"]
                after["path"] = str(path)
                writer = Client(session_id=profiles.OWNER)
                writer.document.list = Mock(side_effect=[reply(documents=[fx.first["document"]]), reply(documents=[after])])
                events = []

                def observe(event):
                    events.append(event)
                    if (mode == "observer" and event.step == 5) or (mode == "reader_failure" and event.step == 6):
                        raise OSError("sink")

                def read(reader, path, pid, sketch, boss, report):
                    if mode == "reader_failure":
                        raise ValueError("reader failed")
                    report["reader_closed"] = True

                def send(operation, parameters, **kwargs):
                    return envelope(replies.pop(0), request_id=kwargs["request_id"])

                with patch("swcli.sdk.client.call_daemon", side_effect=send), \
                        patch("swcli.sdk._batch_reopen._compatible", return_value=(1, 2)), \
                        patch("swcli.sdk._batch_reopen._read", side_effect=read) as opened:
                    result = writer.execute_batch(steps, reader=host(2), progress=observe,
                        cancelled=lambda: mode == "cancel" and len(events) == 5,
                        **dict(profiles.CTX, expected_update_stamp=10))
                self.assertEqual([r.status for r in result[:5]], ["succeeded"] * 5)
                self.assertEqual([(e.step, e.total) for e in events], [(i+1, 6) for i in range(len(events))])
                self.assertTrue(events[4].api_saved)
                self.assertTrue(result[4].response.require_result()["api_saved"])
                last = result[5]
                if mode in ("cancel", "observer"):
                    opened.assert_not_called()
                    self.assertEqual(len(events), 5)
                    self.assertEqual(last.status, "not_executed")
                    self.assertIsInstance(last.error, BatchCancelled if mode == "cancel" else BatchCallbackError)
                else:
                    opened.assert_called_once()
                    self.assertEqual(len(events), 6)
                    self.assertEqual(last.status, "failed" if mode == "reader_failure" else "succeeded")
                    if mode == "reader_failure":
                        self.assertEqual(str(last.error), "reader failed")
                        self.assertIsInstance(last.progress_error, BatchCallbackError)
