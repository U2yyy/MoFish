import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call, patch

from rich.console import Console

import main


WORD = {"id": "57067be2a172044907c63018", "voc_id": 42, "spelling": "echo"}
NEXT = {"id": "57067be2a172044907c63019", "voc_id": 43, "spelling": "repeat"}


def local_client():
    client = Mock(spec=main.MaimemoWSClient)
    client.connect.return_value = True
    client.initialize.return_value = True
    client.get_word.return_value = WORD
    client.submit_response.return_value = True
    client.progress = {"finished": 252, "total": 252}
    client.is_alive = True
    client.last_next_word = None
    client.last_error = ""
    return client


class StatsAndInputTests(unittest.TestCase):
    def test_parse_iso_ts_keeps_offsets(self):
        stamp = "2026-05-22T10:23:45"
        for suffix, hours in [("Z", 0), ("z", 0), ("+08:00", 8), ("-05:00", -5), ("", 0)]:
            with self.subTest(suffix=suffix):
                result = main.parse_iso_ts(stamp + suffix)
                self.assertEqual(result.utcoffset(), timedelta(hours=hours))
                self.assertEqual(result.replace(tzinfo=None), datetime(2026, 5, 22, 10, 23, 45))
        self.assertIsNone(main.parse_iso_ts("bad date"))

    def test_stats_cross_year_and_stubborn_threshold(self):
        class JanFifth(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2027, 1, 5, 12).astimezone(tz)

        records = []
        for date, word, status in [
            ("2026-01-04", "once", "VAGUE"), ("2027-01-04", "once", "FAMILIAR"),
            ("2026-12-31", "twice", "FORGET"), ("2027-01-01", "twice", "VAGUE"),
        ]:
            records.append({"ts": datetime.fromisoformat(date + "T12:00:00").astimezone().isoformat(),
                            "spelling": word, "response": status})
        output = StringIO()
        with tempfile.TemporaryDirectory() as directory:
            for record in records:
                main.append_session_record(record, directory)
            with patch.object(main, "datetime", JanFifth), redirect_stdout(output):
                main.print_stats(directory, None)
        text = output.getvalue()
        self.assertIn("顽固词 Top 10", text)
        self.assertIn("twice", text)
        self.assertNotIn("once", text)
        self.assertNotIn("WELL_FAMILIAR", text)
        rows = re.findall(r"^(\d\d-\d\d) [─█]+ (\d+)$", text, re.MULTILINE)
        expected = ([f"12-{d}" for d in range(23, 32)] + [f"01-{d:02}" for d in range(1, 6)])
        self.assertEqual([date for date, count in rows], expected)
        self.assertEqual(dict(rows)["01-04"], "1")

    def test_answer_panel_optional_hyphenation(self):
        for fields in ({}, {"hyphenation": ""}, {"hyphenation": "ech-o"}):
            with self.subTest(fields=fields):
                output = StringIO()
                main.render_answer_panel(Console(file=output, width=100), {**WORD, **fields})
                if fields.get("hyphenation"):
                    self.assertIn('"hyphenation": "ech-o"', output.getvalue())
                else:
                    self.assertNotIn('"hyphenation"', output.getvalue())

    def test_recall_skins_and_boss_errors(self):
        errors = {"default": "django.db.utils", "backend": "DEADLINE_EXCEEDED",
                  "frontend": "error TS2322", "ml": "CUDA out of memory", "minimal": "django.db.utils"}
        with patch.object(main.random, "choice", side_effect=lambda options: options[0]):
            for theme, error in errors.items():
                with self.subTest(theme=theme):
                    out = StringIO()
                    console = Console(file=out, width=160)
                    main.render_recall_lines(console, "echo", theme)
                    lines = out.getvalue().splitlines()
                    if theme == "minimal":
                        self.assertEqual(lines, ["echo"])
                    else:
                        self.assertIn(len(lines), range(3, 6))
                        self.assertIn("echo", lines[-1])
                        if theme == "default":
                            self.assertIn('Loading package "config"', lines[0])
                            self.assertIn('Loading package "echo"', lines[-1])
                    main.trigger_boss(console, theme)
                    self.assertIn(error, out.getvalue())

    def test_readkey_normalization_and_ctrl_c(self):
        keys = ["\r", "\n", "a", "1", " ", "\x1b[A", "\x03"]
        with patch.object(main, "readchar") as reader:
            reader.readkey.side_effect = keys
            self.assertEqual([main.read_key() for _ in keys[:-1]],
                             ["\n", "\n", "a", "1", " ", "\x1b[A"])
            with self.assertRaises(KeyboardInterrupt):
                main.read_key()
            reader.readchar.assert_not_called()


class LearningTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = tmp.name
        self.output = StringIO()
        self.console = Console(file=self.output, width=120)
        self.client = local_client()

    async def learn(self, keys, **kwargs):
        with patch.object(main, "async_read_key", side_effect=keys):
            return await main.learning_loop(self.client, self.console, 0, 40, self.directory, **kwargs)

    async def test_records_string_id_progress_cap_and_next_from_submit(self):
        self.client.last_next_word = NEXT
        result = await self.learn([" ", "2", "q"], record_enabled=True)
        self.assertEqual(result["stats"], {"known": 0, "fuzzy": 1, "forgotten": 0, "mastered": 0})
        record = json.loads((Path(self.directory) / "sessions.jsonl").read_text())
        self.assertEqual(record["voc_id"], WORD["id"])
        self.assertRegex(record["voc_id"], r"^[0-9a-f]{24}$")
        self.assertEqual(record["progress_after"], {"finished": 252, "total": 252})
        self.assertEqual(self.output.getvalue().count("[====================] 252/252"), 2)
        self.assertIn(NEXT["spelling"], self.output.getvalue())
        self.client.get_word.assert_awaited_once_with()

    async def test_missing_field_22_does_not_use_startup_counts(self):
        self.client.progress = {}
        await self.learn(["q"])
        self.assertIn("[--------------------] --/--", self.output.getvalue())

    async def test_limit_counts_only_successful_submits_and_keeps_server_progress(self):
        self.client.last_next_word = NEXT
        self.client.submit_response.side_effect = [False, True, True]
        result = await self.learn([" ", "1", " ", "2", " ", "3"], limit=2)
        self.assertEqual([w["status"] for w in result["learned"]], ["VAGUE", "FORGET"])
        self.assertEqual(self.client.get_word.await_args_list, [call(), call()])  # 首次取词及失败后重取
        self.assertEqual(self.output.getvalue().count("252/252"), 3)
        self.assertIn("已完成本次目标（2 词）", self.output.getvalue())
        self.client.close.assert_awaited_once()

    async def test_other_keys_cancel_mastered_and_stay_on_answer(self):
        result = await self.learn([" ", "4", "q", "4", "b", "4", "1", "2"], record_enabled=True)
        self.client.submit_response.assert_awaited_once()
        self.assertEqual(result["stats"]["mastered"], 0)
        self.assertEqual(result["stats"]["fuzzy"], 1)
        record = json.loads((Path(self.directory) / "sessions.jsonl").read_text())
        self.assertEqual(record["response"], "VAGUE")

    async def test_previous_word_restarts_both_clocks_from_either_screen(self):
        for from_answer in (False, True):
            with self.subTest(from_answer=from_answer), patch.object(main, "time") as clock:
                self.client = local_client()
                self.client.get_word.side_effect = [WORD, NEXT]
                clock.monotonic.return_value = 0
                keys = iter(([(10, " ")] if from_answer else []) + [(20, "u"), (22, " "), (25, "1")])
                def press():
                    instant, key = next(keys)
                    clock.monotonic.return_value = instant
                    return key
                await self.learn(press)
                self.assertEqual(self.client.get_word.await_args_list, [call(), call(back=True)])
                self.client.submit_response.assert_awaited_once_with(
                    word_id=NEXT["id"], response="FAMILIAR", recall_duration=2000,
                    study_duration=3000, study_method="STUDY_EN_CN")

    async def test_missing_or_same_previous_word_keeps_current_screen(self):
        self.client.get_word.side_effect = [WORD, None, WORD, None, WORD]
        keys = iter(["u", "u", " ", "u", "u", "2"])
        def press():
            key = next(keys)
            if key == " ":
                self.assertNotIn('"interpretation"', self.output.getvalue())
            return key
        result = await self.learn(press)
        self.assertEqual(result["learned"], [{"spelling": "echo", "id": WORD["id"], "status": "VAGUE"}])
        self.assertEqual(self.output.getvalue().count("没有可回退的上一个单词"), 4)

    async def test_speech_on_both_screens_stops_on_replay_boss_and_exit(self):
        self.client.last_next_word = NEXT
        spoken, processes = [], []
        def launch(argv, **kwargs):
            if processes:
                processes[-1].terminate.assert_called_once_with()
            process = Mock()
            process.poll.return_value = None
            processes.append(process)
            spoken.append(argv[-1])
            return process

        keys = iter(["\x1b[A", "p", "p", "b", "resume", " ", "p", "b", "resume", "1", "q"])
        def press():
            key = next(keys)
            if key == "resume":
                processes[-1].terminate.assert_called_once_with()
            if key == " ":
                self.assertNotIn('"interpretation"', self.output.getvalue())
            return key
        self.client.close.side_effect = lambda: processes[-1].terminate.assert_called_once_with()
        with patch.object(main.shutil, "which", return_value="/usr/bin/say"), \
             patch.object(main.subprocess, "Popen", side_effect=launch):
            await self.learn(press, auto_speak=True)
        self.assertEqual(spoken, ["echo", "echo", "echo", "echo", "repeat"])

    async def test_missing_say_allows_normal_judgment(self):
        with patch.object(main.shutil, "which", return_value=None):
            result = await self.learn(["p", " ", "p", "1"])
        self.assertEqual(result["stats"]["known"], 1)
        self.assertEqual(self.output.getvalue().count("当前系统无法使用 say 发音"), 2)

    async def test_arrows_do_not_reveal_or_judge(self):
        for reveal_key in ("a", "9", " ", "\n"):
            with self.subTest(key=reveal_key):
                self.output.seek(0)
                self.output.truncate()
                keys = iter(["\x1b[A", reveal_key, "\x1b[B", "1"])
                async def press():
                    key = next(keys)
                    if key == reveal_key:
                        self.assertNotIn('"interpretation"', self.output.getvalue())
                    if key == "\x1b[B":
                        self.assertIn('"interpretation"', self.output.getvalue())
                    return key
                result = await self.learn(press)
                self.assertEqual(result["stats"]["known"], 1)
        self.assertFalse((Path(self.directory) / "sessions.jsonl").exists())

    async def test_submit_disconnect_restores_word_and_restarts_both_clocks(self):
        for restored in (WORD, NEXT):
            with self.subTest(restored=restored["spelling"]):
                self.client = local_client()
                self.client.get_word.side_effect = [WORD, restored]
                def submit(**kwargs):
                    if self.client.submit_response.await_count == 1:
                        self.client.is_alive = False
                        return False
                    return True
                def connect():
                    self.client.is_alive = True
                    return True
                self.client.submit_response.side_effect = submit
                self.client.connect.side_effect = connect
                with patch.object(main, "restore_learning_session", wraps=main.restore_learning_session) as restore, \
                     patch.object(main, "time") as clock:
                    clock.monotonic.side_effect = [10, 12, 12, 13, 40, 44, 44, 47]
                    result = await self.learn(["x", "1", "y", "3"])
                restore.assert_awaited_once_with(self.client, self.console, WORD)
                self.assertEqual(result["learned"], [
                    {"spelling": restored["spelling"], "id": restored["id"], "status": "FORGET"}])
                self.assertEqual(self.client.submit_response.await_args_list, [
                    call(word_id=WORD["id"], response="FAMILIAR", recall_duration=2000,
                         study_duration=1000, study_method="STUDY_EN_CN"),
                    call(word_id=restored["id"], response="FORGET", recall_duration=4000,
                         study_duration=3000, study_method="STUDY_EN_CN"),
                ])

    async def test_failed_restore_and_repeated_submit_disconnect_exit(self):
        for restore_ok in (False, True):
            with self.subTest(restore_ok=restore_ok):
                self.client = local_client()
                def submit(**kwargs):
                    self.client.is_alive = False
                    return False
                def restore(*args):
                    self.client.is_alive = restore_ok
                    return WORD if restore_ok else None
                self.client.submit_response.side_effect = submit
                with patch.object(main, "restore_learning_session", side_effect=restore) as recovery, \
                     patch.object(main.asyncio, "sleep"):
                    result = await self.learn(["x", "2"] * 2, record_enabled=True)
                self.assertFalse(result["learned"])
                recovery.assert_awaited_once()
                self.assertEqual(self.client.submit_response.await_count, 2 if restore_ok else 1)
                self.client.close.assert_awaited_once()
                self.assertFalse((Path(self.directory) / "sessions.jsonl").exists())
                self.assertIn("下次重新运行即可继续", self.output.getvalue())
                self.output.seek(0)
                self.output.truncate()

    async def test_lost_final_ack_and_completed_server_queue(self):
        self.client.get_word.side_effect = [WORD, {"id": "", "progress": {"finished": 40, "total": 40}}]
        def connect():
            self.client.is_alive = True
            return True
        def disconnect(**kwargs):
            self.client.is_alive = False
            return False
        self.client.connect.side_effect = connect
        self.client.submit_response.side_effect = disconnect
        result = await self.learn(["x", "1"], record_enabled=True)
        self.assertIn("学习完成", self.output.getvalue())
        self.client.submit_response.assert_awaited_once()
        self.assertFalse(result["learned"])
        self.assertFalse((Path(self.directory) / "sessions.jsonl").exists())


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "study.json"
        self.config.write_text(json.dumps({"ws_token": "local-test"}))
        self.client = local_client()
        self.client.fetch_progress.return_value = {"finished": 12, "total": 40, "study_time": 60000}
        self.ws = self.start_patch(main, "MaimemoWSClient", return_value=self.client)
        self.rest = self.start_patch(main, "MaimemoRESTClient", autospec=True)
        self.start_patch(main.time, "sleep")
        self.start_patch(main.asyncio, "sleep")
        self.output = StringIO()
        self.console = Console(file=self.output, width=120)
        self.start_patch(main, "Console", return_value=self.console)

    def start_patch(self, obj, name, **kwargs):
        patcher = patch.object(obj, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def run_cli(self, *args):
        main.main(["--config", str(self.config), *args])

    def test_version(self):
        for flag in ("-V", "--version"):
            with self.subTest(flag=flag), redirect_stdout(StringIO()) as out, self.assertRaises(SystemExit) as exc:
                main.main([flag])
            self.assertEqual(exc.exception.code, 0)
            self.assertEqual(out.getvalue().strip(), f"MoFish {main.__version__}")

    def test_default_portable_explicit_and_frozen_paths(self):
        portable = self.root / "config.json"
        with patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)), \
             patch.object(main, "__file__", str(self.root / "main.py")):
            self.assertEqual(Path(main.resolve_config_path()), self.root / ".mofish" / "config.json")
            portable.touch()
            self.assertEqual(Path(main.resolve_config_path()), portable)
            self.assertEqual(Path(main.resolve_config_path("~/study.json")), self.config)
            self.assertEqual(Path(main.resolve_data_dir(str(portable), "~/history")), self.root / "history")
            exe = self.root / "bin" / "mofish"
            with patch.object(main.sys, "frozen", True, create=True), patch.object(main.sys, "executable", str(exe)):
                self.assertEqual(Path(main.app_base_dir()).resolve(), exe.parent.resolve())

    def test_first_token_is_saved_and_used_for_menu(self):
        for existing in (False, True):
            config = self.root / ("portable" if existing else ".mofish") / "config.json"
            settings = {"ws_token": "在这里粘贴 ws_token", "theme": "minimal"} if existing else {}
            if existing:
                config.parent.mkdir()
                config.write_text(json.dumps(settings), encoding="utf-8")
            with self.subTest(existing=existing), patch.object(main.sys.stdin, "isatty", return_value=True), \
                 patch("builtins.input", return_value="  pasted-test-token  ") as paste, \
                 patch.object(main, "read_key", return_value="q") as menu:
                main.main(["--config", str(config)])
            self.assertEqual(json.loads(config.read_text(encoding="utf-8")), {**settings, "ws_token": "pasted-test-token"})
            self.ws.assert_called_with("pasted-test-token")
            paste.assert_called_once()
            menu.assert_called_once()

    def test_missing_token_exits_without_writing(self):
        config = self.root / "missing.json"
        cases = [(False, None), (True, " "), (True, "在这里粘贴 ws_token"), (True, EOFError), (True, KeyboardInterrupt)]
        for tty, value in cases:
            with self.subTest(tty=tty, value=value), patch.object(main.sys.stdin, "isatty", return_value=tty), \
                 patch("builtins.input", side_effect=[value]) as paste, self.assertRaises(SystemExit) as exc:
                main.main(["--config", str(config)])
            self.assertEqual(exc.exception.code, 1)
            self.assertEqual(paste.call_count, int(tty))
            self.assertFalse(config.exists())
        self.ws.assert_not_called()
        self.rest.assert_not_called()

    def test_unreadable_json_is_preserved_on_startup(self):
        broken = '{"theme": "minimal",'
        self.config.write_text(broken, encoding="utf-8")
        with patch.object(main.sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value="local-test") as paste, \
             redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
            self.run_cli()
        self.assertEqual(exc.exception.code, 1)
        paste.assert_not_called()
        self.run_cli("--stats")
        self.assertEqual(self.config.read_text(encoding="utf-8"), broken)

    def write_offline_history(self, **config):
        self.config.write_text(json.dumps({"data_dir": "history", "record_enabled": True, **config}))
        directory = self.root / "history"
        now = datetime.now().astimezone()
        for word, age, bad, total in [("old", 30, 4, 4), ("once", 0, 1, 1), ("lower", 2, 2, 4),
                                      ("repeat", 2, 2, 3), ("echo", 2, 2, 2)]:
            for i in range(total):
                main.append_session_record({
                    "spelling": word, "ts": (now - timedelta(days=age)).isoformat(),
                    "response": "FORGET" if i < bad else "FAMILIAR",
                    "phonetic_uk": "/test/", "interpretation": "第一行\t释义\r\n第二行",
                }, directory)
        return directory / "sessions.jsonl"

    def test_drill_requeues_in_order_and_mutes_on_boss_and_exit(self):
        history = self.write_offline_history(auto_speak=True)
        before = history.read_bytes()
        keys = ["\x1b[A", "b", "resume", "p", " ", "p", "b", "resume", "2", "\n", "1", "a", "1"]
        with patch.object(main, "read_key", side_effect=keys), patch.object(main, "speak") as speak, \
             patch.object(main, "stop") as stop:
            self.run_cli("--drill", "--days", "7", "--limit", "2", "--theme", "minimal")
        self.assertEqual(speak.call_args_list, [call("echo")] * 3 + [call("repeat"), call("echo")])
        self.assertEqual(stop.call_count, 3)
        self.assertEqual(re.findall(r'"word": "(\w+)"', self.output.getvalue()), ["echo", "echo", "repeat", "echo"])
        self.assertIn("通过 2 词，重刷 1 次", self.output.getvalue())
        self.assertEqual(history.read_bytes(), before)
        self.ws.assert_not_called()
        self.rest.assert_not_called()

    def test_export_formats_and_utf8_file(self):
        self.write_offline_history()
        for fmt in ("words", "md", "anki"):
            with self.subTest(fmt=fmt), redirect_stdout(StringIO()) as out:
                self.run_cli("--export", fmt, "--days", "7", "--limit", "2")
                content = out.getvalue()
                if fmt == "words":
                    self.assertEqual(content, "echo\nrepeat\n")
                elif fmt == "md":
                    self.assertIn("| repeat | /test/ | 66% |", content)
                    self.assertIn("<br>第二行", content)
                else:
                    self.assertEqual([line.split("\t") for line in content.splitlines()],
                                     [[w, "/test/ 第一行 释义<br>第二行"] for w in ("echo", "repeat")])
                path = self.root / fmt
                self.run_cli("--export", fmt, "--days", "7", "--limit", "2", "-o", str(path))
                self.assertEqual(path.read_bytes(), content.encode("utf-8"))
        self.ws.assert_not_called()
        self.rest.assert_not_called()

    def test_offline_empty_and_single_miss_fallback(self):
        self.config.write_text("{}")
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            for action in [("--export", "words"), ("--drill",)]:
                self.run_cli(*action)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(err.getvalue().count("开启学习记录"), 2)
        self.write_offline_history(theme="minimal", hide_judge_hint=True)
        with redirect_stderr(StringIO()) as err, redirect_stdout(StringIO()) as out, \
             patch.object(main, "read_key", side_effect=[" ", "q"]):
            self.run_cli("--export", "words", "--days", "1")
            self.run_cli("--drill", "--days", "1")
            self.assertEqual(out.getvalue(), "once\n")
            self.assertEqual(err.getvalue().count("标记过一次"), 2)
        self.assertTrue(self.output.getvalue().startswith("once\n"))
        self.assertNotIn("[1] 记住了", self.output.getvalue())
        self.assertIn("通过 0 词，重刷 0 次", self.output.getvalue())
        self.ws.assert_not_called()
        self.rest.assert_not_called()

    def test_theme_cycle_persists_each_key_and_cli_override_is_temporary(self):
        self.config.write_text(json.dumps({"ws_token": "local-test", "theme": "typo"}))
        def keys():
            yield "s"
            for expected in ("backend", "frontend", "ml", "minimal", "default"):
                yield "4"
                self.assertEqual(json.loads(self.config.read_text())["theme"], expected)
            yield "q"
            yield "y"
        with patch.object(main, "read_key", side_effect=keys()), patch.object(main, "async_read_key", return_value="q"):
            self.run_cli("--theme", "minimal")
        self.assertIn("[default]", self.output.getvalue().split("[backend]")[0])
        self.assertIn("\necho\n", self.output.getvalue())
        self.assertEqual(json.loads(self.config.read_text())["theme"], "default")

    def test_invalid_limits_and_conflicting_actions(self):
        for args in [("--limit", "0"), ("--limit", "-1"), ("--limit", "1.5"),
                     ("--add", "1", "--drill"), ("--stats", "--export", "words"), ("--drill", "--export", "md")]:
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                self.run_cli(*args)
            self.assertEqual(exc.exception.code, 2)
        self.ws.assert_not_called()
        self.rest.assert_not_called()

    def test_add_range_and_help_exit_before_loading_config(self):
        with patch.object(main, "load_config") as load:
            for value in ("0", "1001", "1.5"):
                with self.subTest(value=value), redirect_stderr(StringIO()) as out:
                    with self.assertRaises(SystemExit) as exc:
                        self.run_cli("--add", value)
                    self.assertEqual(exc.exception.code, 2)
                    self.assertIn("1–1000", out.getvalue())
            for flag in ("-h", "--help"):
                with redirect_stdout(StringIO()) as out, self.assertRaises(SystemExit) as exc:
                    self.run_cli(flag)
                self.assertEqual(exc.exception.code, 0)
                for option in ("--config", "--add", "--stats", "--days"):
                    self.assertIn(option, out.getvalue())
            load.assert_not_called()
        self.ws.assert_not_called()
        self.rest.assert_not_called()

    def test_direct_add_uses_config_and_adds_once_before_first_word(self):
        self.config.write_text(json.dumps({"ws_token": "custom"}))
        self.client.add_words.return_value = 48
        self.client.last_next_word = NEXT
        with patch.object(main, "async_read_key", side_effect=[" ", "1"]):
            self.run_cli("--add", "50", "--limit", "1")
        self.ws.assert_called_once_with("custom")
        self.assertEqual([c[0] for c in self.client.method_calls],
                         ["connect", "initialize", "add_words", "get_word", "submit_response", "close"])
        self.client.add_words.assert_awaited_once_with(50)
        self.assertIn("已完成本次目标（1 词）", self.output.getvalue())
        self.assertIn("Added 48 words", self.output.getvalue())
        self.rest.assert_not_called()

    def test_mastered_confirmation_summary_and_offline_stats(self):
        with patch.object(main, "read_key", side_effect=["s", "1", "3", "q", "y"]), \
             patch.object(main, "async_read_key", side_effect=[" ", "4", "4"]), patch.object(main, "speak") as speak:
            self.run_cli()
        speak.assert_called_once_with("echo")
        self.assertTrue(json.loads(self.config.read_text())["auto_speak"])
        self.client.submit_response.assert_awaited_once()
        self.assertEqual(self.client.submit_response.await_args.kwargs["response"], "WELL_FAMILIAR")
        record = json.loads((self.root / "data" / "sessions.jsonl").read_text())
        self.assertEqual(record["response"], "WELL_FAMILIAR")
        self.assertRegex(self.output.getvalue(), r"太简单[^\n]*\b1\b[^\n]*100%")
        self.run_cli("--stats")
        self.assertIn("太简单 (WELL_FAMILIAR): 1 (100%)", self.output.getvalue())

    def test_paths_and_offline_stats_from_another_cwd(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        original = os.getcwd()
        self.addCleanup(os.chdir, original)
        os.chdir(elsewhere)
        config = main.resolve_config_path("../study.json")
        self.assertEqual(Path(config).resolve(), self.config.resolve())
        for folder in ("history", str(self.root / "absolute")):
            with self.subTest(folder=folder):
                directory = self.root / folder
                self.assertEqual(Path(main.resolve_data_dir(config, folder)).resolve(), directory.resolve())
                self.config.write_text(json.dumps({"data_dir": folder}))
                main.append_session_record({"spelling": "echo", "response": "FAMILIAR"}, str(directory))
                main.main(["--stats", "--config", "../study.json"])
                self.assertIn("共 1 条记录", self.output.getvalue())
        self.ws.assert_not_called()
        self.rest.assert_not_called()

    def test_progress_routing(self):
        for token, rest_result, use_rest, use_ws in [
            (None, None, False, True), ("", None, False, True),
            ("从 open.maimemo.com 开放平台申请的 token", None, False, True),
            ("rest-test", {"finished": 12, "total": 40}, True, False),
            ("rest-test", {}, True, True), ("rest-test", TimeoutError("timeout"), True, True),
        ]:
            with self.subTest(token=token, rest_result=rest_result):
                config = {"ws_token": "local-test"}
                if token is not None:
                    config["rest_token"] = token
                self.config.write_text(json.dumps(config))
                self.rest.reset_mock()
                self.ws.reset_mock()
                rest = self.rest.return_value
                rest.get_study_progress.side_effect = [rest_result]
                with patch.object(main, "read_key", return_value="q"):
                    self.run_cli()
                self.assertEqual(self.rest.call_count, int(use_rest))
                self.assertEqual(rest.close.call_count, int(use_rest))
                self.assertEqual(self.client.fetch_progress.await_count, int(use_ws))
                self.assertIn("今日进度: 12/40", self.output.getvalue())

    def test_settings_return_redraws_each_menu_and_saves_custom_config(self):
        for finished, banner in [(12, "今日进度: 12/40"), (40, "今日任务已全部完成")]:
            with self.subTest(finished=finished):
                self.output.seek(0)
                self.output.truncate()
                self.config.write_text(json.dumps({"ws_token": "local-test"}))
                self.client.fetch_progress.return_value = {"finished": finished, "total": 40}
                keys = ["s", "1", "q", "q"] if finished == 12 else ["1", "q"]
                with patch.object(main, "read_key", side_effect=keys), patch("builtins.input", side_effect=["s", "q"]):
                    self.run_cli()
                self.assertEqual(self.output.getvalue().count(banner), 2)
                self.assertTrue(json.loads(self.config.read_text())["record_enabled"])
                self.client.get_word.assert_not_awaited()

    def test_unfinished_menu_add_cancel_and_retry(self):
        with patch.object(main, "read_key", side_effect=["a", "a", "a"]), \
             patch("builtins.input", side_effect=["", "q", "1001", "1000"]), \
             patch.object(main, "async_read_key", return_value="q"):
            self.run_cli()
        self.assertEqual(self.output.getvalue().count("今日进度: 12/40"), 3)
        self.client.add_words.assert_awaited_once_with(1000)
