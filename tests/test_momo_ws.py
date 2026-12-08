import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

import momo_ws as ws


WORD_ID = "57067be2a172044907c63018"
# 固定 wire 样本，独立于生产编码器。field 22 = (12, 40)，field 23 = 60000。
WORD = (b"\x0a\x18" + WORD_ID.encode() + b"\x10\x2a\x1a\x04echo"
        b"\x22\x02us\x2a\x02uk\x32\x05ech-o\x38\x03")
PROGRESS = bytes.fromhex("b2 01 04 08 0c 10 28 b8 01 e0 d4 03")
GET_WORD = (b"\x0a" + bytes([len(WORD)]) + WORD
            + b"\x12\x06\x1a\x04noun\x12\x06\x1a\x04verb" + PROGRESS)


class ProtocolTests(unittest.TestCase):
    def test_empty_envelope_round_trip(self):
        frame = ws.encode_envelope("req-1", ws.EV_WEBSTUDY_INIT_STUDY, b"")
        self.assertEqual(frame, b"\x0a\x05req-1\x18\xe9\x07\x22\x00\x28\x01")
        self.assertEqual(ws.parse_envelope(frame), {
            "id": "req-1", "reply_id": "", "event": 1001, "data": b"",
            "success": True, "errors": [],
        })

    def test_default_study_method_omitted(self):
        fields = b"\x0a\x18" + WORD_ID.encode() + b"\x10\x02"
        durations = bytes.fromhex("20 ee 0f 28 ff 05")  # 2030, 767
        for method, field3 in [("STUDY_EN_CN", b""), ("STUDY_CN_EN", b"\x18\x01")]:
            with self.subTest(method=method):
                self.assertEqual(ws.encode_submit_request(WORD_ID, "VAGUE", method, 2030, 767),
                                 fields + field3 + durations)

    def test_add_words_nested_fields(self):
        self.assertEqual(ws.encode_add_words_request(248, 2),
                         bytes.fromhex("12 05 08 f8 01 10 02"))

    def test_well_familiar_submit_encoding(self):
        self.assertEqual(ws.encode_submit_request(WORD_ID, "WELL_FAMILIAR", "STUDY_EN_CN", 2030, 767),
                         b"\x0a\x18" + WORD_ID.encode() + bytes.fromhex("10 04 20 ee 0f 28 ff 05"))

    def test_parse_complete_word(self):
        self.assertEqual(ws.parse_get_word_response(GET_WORD), {
            "id": WORD_ID, "voc_id": 42, "spelling": "echo",
            "phonetic_us": "us", "phonetic_uk": "uk", "hyphenation": "ech-o",
            "difficulty": 3, "interpretation": "noun\nverb",
            "interpretations": ["noun", "verb"], "study_time_ms": 60000,
            "progress": {"finished": 12, "total": 40},
        })


class ClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = ws.MaimemoWSClient("local-test")

    async def test_get_previous_word(self):
        self.assertEqual(ws.encode_get_word_request(True), b"\x08\x01")
        with patch.object(self.client, "_request", return_value={"success": True, "data": GET_WORD}) as request:
            word = await self.client.get_word(back=True)
        request.assert_awaited_once_with(1002, b"\x08\x01", timeout=10)
        self.assertEqual(word["id"], WORD_ID)

    async def test_pong_matches_all_46_bytes(self):
        ping_id = "00000000-1111-2222-3333-444444444444"
        self.client.ws = Mock(send=AsyncMock())
        await self.client._reply_ping(ping_id)
        frame = b"\x0a\x00\x12\x24" + ping_id.encode() + b"\x18\x02\x22\x00\x28\x01"
        self.assertEqual(len(frame), 46)
        self.client.ws.send.assert_awaited_once_with(frame)

    async def test_session_uses_ready_passive_ping_and_embedded_next(self):
        incoming = asyncio.Queue()
        ping_id = "00000000-1111-2222-3333-444444444444"
        incoming.put_nowait(ws.encode_envelope(ping_id, 2))
        incoming.put_nowait(ws.encode_envelope("ready", 1))
        replies = {
            1001: b"", 1002: GET_WORD,
            1003: b"\x0a" + bytes([len(PROGRESS)]) + PROGRESS,
        }
        async def reply(frame):
            env = ws.parse_envelope(frame)
            if env["event"] == 2:
                self.assertEqual(env["reply_id"], ping_id)
                return
            data = replies[env["event"]]
            incoming.put_nowait(ws._enc_string(2, env["id"]) + ws.encode_envelope("", env["event"], data))

        socket = Mock(recv=incoming.get, send=AsyncMock(side_effect=reply), close=AsyncMock())
        with patch.object(ws.websockets, "connect", new=AsyncMock(return_value=socket)), \
             patch.object(ws, "time") as clock:
            clock.monotonic.side_effect = [10, 14]
            try:
                self.assertTrue(await self.client.connect())
                self.assertTrue(await self.client.initialize())
                word = await self.client.get_word()
                self.assertEqual(word["id"], WORD_ID)
                self.assertTrue(await self.client.submit_response(word["id"], "VAGUE", 2000, 1000))
                self.assertEqual(self.client.last_next_word["id"], "")
                self.assertEqual(self.client.progress, {"finished": 12, "total": 40})
            finally:
                await self.client.close()
        self.assertEqual([ws.parse_envelope(args.args[0])["event"] for args in socket.send.await_args_list],
                         [2, 1001, 1002, 1003])
        socket.close.assert_awaited_once_with()
        self.assertFalse(self.client.is_alive)

    async def test_submit_uses_one_elapsed_budget_for_both_phases(self):
        cases = [
            # elapsed 秒、原始两段毫秒、线上两段毫秒、实等秒数
            (2, (10, 40), (300, 300), 0),
            (2, (3000, 1000), (1425, 475), 0),
            (0.25, (10, 2000), (300, 300), 0.45),
            (0, (1, 1), (300, 300), 0.7),
            (32, (16000, 15000), (16000, 15000), 0),
        ]
        for elapsed, measured, expected, waited in cases:
            with self.subTest(elapsed=elapsed, measured=measured):
                self.client._last_word_received_at = 0
                request = AsyncMock(return_value={"success": True, "data": b""})
                with patch.object(ws, "time") as clock, patch.object(ws.asyncio, "sleep") as sleep, \
                     patch.object(self.client, "_request", request):
                    clock.monotonic.return_value = elapsed
                    ok = await self.client.submit_response(WORD_ID, "VAGUE", *measured)
                self.assertTrue(ok)
                event, body = request.await_args.args
                self.assertEqual(event, ws.EV_WEBSTUDY_SUBMIT_RESPONSE)
                fields = ws._decode_message(body)
                self.assertNotIn(3, fields)
                encoded = fields[4][0], fields[5][0]
                self.assertEqual(encoded, expected)
                if waited:
                    sleep.assert_awaited_once_with(waited)
                else:
                    sleep.assert_not_awaited()
                self.assertLessEqual(sum(encoded), elapsed * 1000 - 100 + waited * 1000)

    async def test_fetch_progress_with_and_without_a_pending_word(self):
        for body in (GET_WORD, PROGRESS):
            with self.subTest(pending_word=body == GET_WORD):
                with patch.object(self.client, "connect", return_value=True) as connect, \
                     patch.object(self.client, "_request", side_effect=[
                         {"success": True}, {"success": True, "data": body},
                     ]) as request, \
                     patch.object(self.client, "close", wraps=self.client.close) as close:
                    self.assertEqual(await self.client.fetch_progress(),
                                     {"finished": 12, "total": 40, "study_time": 60000})
                connect.assert_awaited_once_with()
                self.assertEqual(request.await_args_list, [call(1001, b"", timeout=15),
                                                          call(1002, b"", timeout=10)])
                close.assert_awaited_once_with()
                self.assertIsNone(self.client._last_word_received_at)

    async def test_fetch_progress_closes_on_failure_at_each_step(self):
        for stage in ("connect", "initialize", "get_word"):
            with self.subTest(stage=stage):
                with patch.object(self.client, "connect", return_value=True), \
                     patch.object(self.client, "initialize", return_value=True), \
                     patch.object(self.client, stage, return_value=None) as fail, \
                     patch.object(self.client, "close") as close:
                    self.assertEqual(await self.client.fetch_progress(), {})
                    close.assert_awaited_once_with()
                    close.reset_mock()
                    fail.side_effect = OSError("offline")
                    with self.assertRaises(OSError):
                        await self.client.fetch_progress()
                    close.assert_awaited_once_with()
