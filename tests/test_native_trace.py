import io
import json
import os
from pathlib import Path
import tempfile
from types import ModuleType
from types import SimpleNamespace
import unittest
from unittest import mock

from swcli.hosts.native_trace import native_call, trace_native_request
from swcli.hosts.windows import _com_value
from swcli.hosts import windows_documents


class NativeTraceTests(unittest.TestCase):
    def setUp(self):
        self.stream = io.StringIO()
        self.output = mock.patch('swcli.hosts.native_trace.sys.stderr', self.stream)
        self.output.start()
        self.addCleanup(self.output.stop)
        self.environment = mock.patch.dict(os.environ, {'SWCLI_TRACE_NATIVE_CALLS': '1'})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def records(self):
        return [json.loads(line) for line in self.stream.getvalue().splitlines()]

    def test_toggle_is_explicit_and_off_by_default(self):
        for toggle in (None, '', '0', 'true'):
            with self.subTest(toggle=toggle):
                os.environ.pop('SWCLI_TRACE_NATIVE_CALLS', None)
                if toggle is not None:
                    os.environ['SWCLI_TRACE_NATIVE_CALLS'] = toggle
                function = mock.Mock(return_value=object())
                with trace_native_request('req-1', 'sketch.rectangle'):
                    result = native_call('create', 'CreateCenterRectangle', function)
                self.assertIs(result, function.return_value)
                function.assert_called_once_with()
                self.assertEqual(self.records(), [])

    def test_calls_outside_request_including_idle_probes_are_silent(self):
        self.assertEqual(_com_value(SimpleNamespace(RevisionNumber='33.5.0'), 'RevisionNumber'), '33.5.0')
        self.assertEqual(self.records(), [])

    def test_document_open_traces_dispatch_and_description_without_private_paths(self):
        pythoncom = ModuleType("pythoncom")
        pythoncom.VT_BYREF, pythoncom.VT_I4 = 1, 2
        client = ModuleType("win32com.client")
        client.VARIANT = lambda kind, value: SimpleNamespace(value=value)
        win32com = ModuleType("win32com")
        win32com.client = client
        document = object()
        description = {"title": "private title"}
        def opened(*args):
            self.assertEqual(self.records()[-1]["call"], "SldWorks.OpenDoc6")
            self.assertEqual(self.records()[-1]["phase"], "begin")
            self.assertEqual(args[1:4], (2, 3, "private config"))
            args[5].value = 8
            return document
        def described(value):
            self.assertIs(value, document)
            self.assertEqual(self.records()[-1]["call"], "describeDocument")
            self.assertEqual(self.records()[-1]["phase"], "begin")
            return description
        app = mock.Mock()
        app.OpenDoc6.side_effect = opened
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "private assembly.sldasm"
            description.update(path=str(path.resolve()), type=2)
            path.write_bytes(b"fixture")
            with mock.patch.object(windows_documents.sys, "platform", "win32"), \
                    mock.patch.dict("sys.modules", {"pythoncom": pythoncom, "win32com": win32com,
                                                    "win32com.client": client}), \
                    mock.patch.object(windows_documents, "_describe_document", side_effect=described), \
                    trace_native_request("req-open", "document.open"):
                result, handle = windows_documents.open_windows_document_with_handle(
                    str(path), read_only=True, configuration="private config", app=app)
        self.assertTrue(result["ok"])
        self.assertIs(handle, document)
        self.assertIs(result["document"], description)
        self.assertEqual(result["api_warnings"], 8)
        app.OpenDoc6.assert_called_once()
        events = self.records()
        self.assertEqual([(e["call"], e["phase"]) for e in events[1:-1]],
            [("SldWorks.OpenDoc6", "begin"), ("SldWorks.OpenDoc6", "end"),
             ("describeDocument", "begin"), ("describeDocument", "end")])
        self.assertNotIn("private", self.stream.getvalue())

    def test_document_open_error_is_traced_without_retry_or_description(self):
        pythoncom = ModuleType("pythoncom")
        pythoncom.VT_BYREF, pythoncom.VT_I4 = 1, 2
        client = ModuleType("win32com.client")
        client.VARIANT = lambda kind, value: SimpleNamespace(value=value)
        win32com = ModuleType("win32com")
        win32com.client = client
        app = mock.Mock()
        app.OpenDoc6.side_effect = RuntimeError("private failure")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "private.sldasm"
            path.write_bytes(b"fixture")
            with mock.patch.object(windows_documents.sys, "platform", "win32"), \
                    mock.patch.dict("sys.modules", {"pythoncom": pythoncom, "win32com": win32com,
                                                    "win32com.client": client}), \
                    mock.patch.object(windows_documents, "_describe_document") as describe, \
                    trace_native_request("req-open", "document.open"):
                result, handle = windows_documents.open_windows_document_with_handle(str(path), app=app)
        self.assertFalse(result["ok"])
        self.assertIsNone(handle)
        app.OpenDoc6.assert_called_once()
        describe.assert_not_called()
        events = self.records()
        self.assertEqual(events[-2]["phase"], "error")
        self.assertEqual(events[-2]["exception_type"], "RuntimeError")
        self.assertNotIn("private", self.stream.getvalue())

    def test_begin_is_flushed_before_native_invocation_and_end_after_return(self):
        stream = mock.Mock(spec=io.StringIO, wraps=self.stream)
        exact_result = object()

        def function():
            last = self.records()[-1]
            self.assertEqual(last['phase'], 'begin')
            self.assertEqual(last['call'], 'CreateCenterRectangle')
            self.assertEqual(stream.flush.call_count, 2)
            return exact_result

        with mock.patch('swcli.hosts.native_trace.sys.stderr', stream):
            with trace_native_request('req-1', 'sketch.rectangle'):
                self.assertIs(native_call('create', 'CreateCenterRectangle', function), exact_result)
        events = self.records()
        self.assertEqual([e['phase'] for e in events], ['begin', 'begin', 'end', 'end'])
        self.assertEqual([e['sequence'] for e in events], [0, 1, 1, 0])
        self.assertTrue(all(e['request_id'] == 'req-1' for e in events))
        self.assertTrue(all(e['operation'] == 'sketch.rectangle' for e in events))
        self.assertGreaterEqual(events[2]['duration_ms'], 0)
        self.assertEqual(stream.flush.call_count, 4)

    def test_native_exception_identity_is_retained_without_argument_or_result_leaks(self):
        failure = RuntimeError('private native failure text')
        function = mock.Mock(side_effect=failure)
        with self.assertRaises(RuntimeError) as caught:
            with trace_native_request('req-fail', 'sketch.rectangle'):
                native_call('sketch-enter', 'InsertSketch', function)
        self.assertIs(caught.exception, failure)
        self.assertEqual([e['phase'] for e in self.records()], ['begin', 'begin', 'error', 'error'])
        self.assertEqual(self.records()[2]['exception_type'], 'RuntimeError')
        self.assertNotIn('private native failure text', self.stream.getvalue())
        native_call('after', 'outside', lambda: None)
        self.assertEqual(len(self.records()), 4)

    def test_baseexception_is_not_swallowed_and_context_resets(self):
        with self.assertRaises(KeyboardInterrupt):
            with trace_native_request('req-fail', 'sketch.rectangle'):
                native_call('create', 'CreateCenterRectangle', mock.Mock(side_effect=KeyboardInterrupt))
        self.assertEqual(self.records()[-1]['phase'], 'error')
        native_call('after', 'outside', lambda: None)
        self.assertEqual(len(self.records()), 4)

    def test_get3_shape_is_from_the_single_original_return_and_contains_no_values(self):
        for value in ((0.123,), [0.123], 0.123, None):
            with self.subTest(container=type(value).__name__):
                self.stream.seek(0); self.stream.truncate()
                call = mock.Mock(return_value=value)
                with trace_native_request("req-shape", "dimension.inspect"):
                    self.assertIs(native_call("dimension-observation", "IDimension.GetSystemValue3", call), value)
                call.assert_called_once_with()
                records = [r for r in self.records() if r["event"] == "swcli.native-return-shape"]
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["return_type"], type(value).__name__)
                self.assertEqual(records[0]["container_length"], 1 if isinstance(value, (tuple,list)) else None)
                self.assertNotIn("0.123", self.stream.getvalue())

    def test_nested_calls_have_distinct_matching_sequence_numbers(self):
        with trace_native_request('req-1', 'sketch.rectangle'):
            native_call('verify', 'geometry', lambda: _com_value(SimpleNamespace(X=1), 'X'))
        events = self.records()
        self.assertEqual([e['sequence'] for e in events], [0, 1, 2, 2, 1, 0])
        self.assertEqual(events[2]['call'], 'X')

    def test_nested_request_and_error_restore_parent_context(self):
        with trace_native_request('outer', 'sketch.rectangle'):
            try:
                with trace_native_request('inner', 'sketch.circle'):
                    raise ValueError('test')
            except ValueError:
                pass
            native_call('create', 'rectangle', lambda: None)
        events = self.records()
        self.assertEqual(events[-3]['request_id'], 'outer')
        self.assertEqual(events[-3]['sequence'], 1)

    def test_broken_diagnostic_stream_does_not_change_native_return_or_exception(self):
        for member in ('write', 'flush'):
            with self.subTest(member=member):
                stream = mock.Mock(spec=io.StringIO)
                getattr(stream, member).side_effect = OSError('log unavailable')
                with mock.patch('swcli.hosts.native_trace.sys.stderr', stream):
                    with trace_native_request('req-1', 'sketch.rectangle'):
                        self.assertEqual(native_call('create', 'rectangle', lambda: 7), 7)
                    failure = ValueError('native failure')
                    with self.assertRaises(ValueError) as caught:
                        with trace_native_request('req-2', 'sketch.rectangle'):
                            native_call('create', 'rectangle', mock.Mock(side_effect=failure))
                    self.assertIs(caught.exception, failure)

    def test_com_property_method_and_dispatch_objects_keep_existing_binding_semantics(self):
        class Dispatch:
            _oleobj_ = object()

            def __call__(self):
                raise AssertionError('must not invoke an IDispatch property')

        dispatch = Dispatch()
        obj = SimpleNamespace(property=8, method=lambda: 9, dispatch=dispatch)
        with trace_native_request('req-1', 'sketch.rectangle'):
            self.assertEqual(_com_value(obj, 'property'), 8)
            self.assertEqual(_com_value(obj, 'method'), 9)
            self.assertIs(_com_value(obj, 'dispatch'), dispatch)
        self.assertEqual([e['call'] for e in self.records() if e['stage'] == 'read' and e['phase'] == 'begin'],
                         ['property', 'method', 'dispatch'])

    def traced_close(self, side_effect):
        title = 'private-document-title'
        document = SimpleNamespace(GetTitle=title, GetSaveFlag=False)
        app = SimpleNamespace(CloseDoc=mock.Mock(side_effect=side_effect), ActiveDoc=None,
                              GetDocuments=mock.Mock(spec=[], side_effect=[(document,), ()]),
                              GetDocumentCount=mock.Mock(spec=[], side_effect=[1, 0]))
        com_client = SimpleNamespace()
        with mock.patch.object(windows_documents.sys, 'platform', 'win32'), \
                mock.patch.dict('sys.modules', {
                    'pythoncom': SimpleNamespace(),
                    'win32com': SimpleNamespace(client=com_client),
                    'win32com.client': com_client,
                }), \
                mock.patch.object(windows_documents, '_describe_document',
                                  return_value={'modified': False, 'title': title}):
            with trace_native_request('req-close', 'document.close'):
                result = windows_documents.close_active_windows_document(
                    discard=True, app=app, document=document)
        app.CloseDoc.assert_called_once_with(title)
        self.assertNotIn(title, self.stream.getvalue())
        return result

    def test_close_boundary_precedes_native_call_and_records_its_return(self):
        def close(title):
            self.assertEqual(self.records()[-1]['phase'], 'begin')
            self.assertEqual(self.records()[-1]['call'], 'SldWorks.CloseDoc')

        result = self.traced_close(close)
        self.assertTrue(result['ok'])
        self.assertTrue(result['closed'])
        records = [e for e in self.records() if e['stage'] == 'document-close']
        self.assertEqual([e['phase'] for e in records], ['begin', 'end'])
        self.assertEqual(records[0]['sequence'], records[1]['sequence'])

    def test_close_native_error_remains_a_failure_without_diagnostic_message_leak(self):
        error = RuntimeError('private native failure message')
        result = self.traced_close(error)
        self.assertFalse(result['ok'])
        self.assertFalse(result['closed'])
        self.assertEqual(result['error']['type'], 'RuntimeError')
        self.assertEqual(result['error']['message'], str(error))
        records = [e for e in self.records() if e['stage'] == 'document-close']
        self.assertEqual([e['phase'] for e in records], ['begin', 'error'])
        self.assertEqual(records[-1]['exception_type'], 'RuntimeError')
        self.assertNotIn(str(error), self.stream.getvalue())


if __name__ == '__main__':
    unittest.main()
