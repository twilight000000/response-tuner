import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import DEFAULTS, Store
from hook import build_context


class KeywordTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))

    def test_compact_turn_keeps_live_settings_and_restores_instructions_on_start(self):
        startup = build_context(self.store, "a")
        self.store.update_chat_preferences("a", {"detail_level": 4})
        self.store.update_preferences({"notes_destination": "文末附注"})
        turn = build_context(self.store, "a", "UserPromptSubmit", "普通提问")
        self.assertIn("read_notes", startup)
        self.assertNotIn("read_notes", turn)
        self.assertLess(len(turn), len(startup) // 2)
        self.assertIn("详细程度 4/4", turn)
        self.assertIn("文末", turn)
        self.assertNotIn("save_note", turn)
        self.assertIn("Ponytail", turn)
        self.assertIn("Ponytail", self.store.get_policy(chat_id="a")["policy"])

    def test_mode_name_is_only_a_candidate_and_never_activates_by_matching(self):
        self.store.save_keyword("lite", levels={"detail_level": 0}, scope="chat")
        context = build_context(self.store, "a", "UserPromptSubmit", "/ponytail lite")
        self.assertIn("同名词不触发", context)
        self.assertIn("use_keywords", context)
        self.assertFalse(self.store.active_keywords("a"))

    def test_inline_levels_are_conditional_and_only_for_stateless_keywords(self):
        self.store.save_keyword("短答", levels={"detail_level": 0})
        def prompt(text):
            return build_context(self.store, "a", "UserPromptSubmit", text)

        context = prompt("短答，为什么？")
        self.assertIn("详细程度 0/4", context)
        self.assertIn("仅在有意使用", context)
        self.assertNotIn("详细程度 0/4", prompt("下一问"))
        self.store.save_keyword("举例", strength=3)
        self.assertIn("use_keywords", prompt("举例"))
        self.assertIn("use_keywords", prompt("短答，举例"))
        self.store.use_keywords("a", ["短答"], scope="chat")
        self.assertIn("use_keywords", prompt("短答"))

    def test_empty_and_legacy_read_only(self):
        self.assertEqual(self.store.keywords(), {})
        self.assertFalse(self.store.delete_keyword("换角度")["removed"])
        self.assertFalse(self.store.db.exists())
        self.store.update_chat_preferences("a", {"detail_level": 1})
        before = self.store.db.read_bytes()
        build_context(self.store, "a", "UserPromptSubmit", "换角度")
        self.assertEqual(self.store.keywords(), {})
        self.assertEqual(before, self.store.db.read_bytes())

    def test_three_kinds_and_scope(self):
        self.store.save_keyword("快读", levels={"detail_level": 0})
        self.store.save_keyword("换角度", strength=3)
        self.store.save_keyword("推敲", meaning="举反例", strength=4, levels={"defense_reduction": 4})
        self.store.update_chat_preferences("a", {"defense_reduction": 1})
        self.store.save_note("a", "old", "原有附注", "原文")
        before = self.store.db.read_bytes()
        temporary = self.store.get_policy(chat_id="a", keywords=["快读", "换角度", "推敲"])
        self.assertEqual(temporary["values"], DEFAULTS | {"defense_reduction": 4, "detail_level": 0})
        self.assertEqual(temporary["turn_keywords"][1], {"name": "换角度", "strength": 3})
        self.assertEqual(temporary["turn_keywords"][2]["meaning"], "举反例")
        for chat, reduction in (("a", 1), ("b", 3)):
            normal = self.store.get_policy(chat_id=chat)
            self.assertFalse(normal["temporary"])
            self.assertNotIn("turn_keywords", normal)
            self.assertEqual(normal["values"], DEFAULTS | {"defense_reduction": reduction})
        self.assertEqual(self.store.db.read_bytes(), before)
        self.assertEqual(self.store.read_notes("a", "old")["content"], "原文")

    def test_keyword_order_explicit_value_and_disabled(self):
        self.store.save_keyword("简", levels={"detail_level": 0})
        self.store.save_keyword("详", levels={"detail_level": 4})
        self.assertEqual(self.store.get_policy(chat_id="a", keywords=["简", "详"])["values"]["detail_level"], 4)
        result = self.store.get_policy(chat_id="a", keywords=["简", "详"], overrides={"detail_level": 1})
        self.assertEqual(result["values"]["detail_level"], 1)
        self.store.set_chat_enabled("a", False)
        disabled = self.store.get_policy(chat_id="a", keywords=["详"])
        self.assertFalse(disabled["temporary"])
        self.assertEqual(disabled["policy"], "")
        self.assertNotIn("本轮出现的自定义词名", build_context(self.store, "a", "UserPromptSubmit", "详"))

    def test_update_delete_validation_and_normalization(self):
        self.store.save_keyword("ＦＯＣＵＳ", strength=2)
        self.store.save_keyword("focus", levels={"detail_level": 2})
        self.store.save_keyword("Focus", meaning="先谈成本", strength=0)
        self.assertEqual(self.store.keywords()["focus"], {"name":"Focus", "meaning":"先谈成本", "strength":0, "levels":{"detail_level":2}})
        before = self.store.db.read_bytes()
        for args in ({"strength": True}, {"strength": 5}, {"levels":{"notes_destination":"文末附注"}}, {}):
            with self.assertRaises(ValueError):
                self.store.save_keyword("focus", **args)
        self.assertEqual(self.store.db.read_bytes(), before)
        self.assertTrue(self.store.delete_keyword("Ｆocus")["removed"])
        with self.assertRaises(ValueError):
            self.store.get_policy(chat_id="a", keywords=["Focus"])

    def test_concurrent_partial_edits(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            edits = [pool.submit(self.store.save_keyword, "快读", **fields) for fields in
                     ({"levels":{"detail_level":1}}, {"strength":3})]
            for edit in edits:
                edit.result()
        self.assertEqual(self.store.keywords()["快读"], {"name":"快读", "strength":3, "levels":{"detail_level":1}})

    def test_unbind_in_place_preserves_chat_activation_and_fallback(self):
        self.store.save_keyword("直接", levels={"defense_reduction": 0}, scope="chat")
        self.store.save_keyword("晨读", levels={"defense_reduction": 4, "detail_level": 1}, scope="chat")
        self.store.update_chat_preferences("a", {"defense_reduction": 2})
        self.store.use_keywords("a", ["晨读"])
        self.store.use_keywords("b", ["直接", "晨读"])
        edited = self.store.save_keyword("晨读", levels={"defense_reduction": None})
        self.assertEqual(edited, {"name": "晨读", "levels": {"detail_level": 1}, "scope": "chat"})
        cached = Store(self.store.root)
        for chat, names, level, source in (("a", ["晨读"], 2, "chat"), ("b", ["直接", "晨读"], 0, "chat_keyword")):
            policy = cached.get_policy(chat_id=chat)
            self.assertEqual([v["name"] for v in policy["active_keywords"]], names)
            self.assertEqual(policy["values"]["defense_reduction"], level)
            self.assertEqual(policy["sources"]["defense_reduction"], source)
            self.assertEqual(policy["values"]["detail_level"], 1)
        before = self.store.db.read_bytes()
        with self.assertRaisesRegex(ValueError, "至少一个档位或表达偏好强度"):
            self.store.save_keyword("晨读", levels={"detail_level": None}, scope="turn")
        self.assertEqual(self.store.db.read_bytes(), before)
        unbound = self.store.save_keyword("晨读", levels={"detail_level": None}, strength=0)
        self.assertEqual(unbound, {"name": "晨读", "scope": "chat", "strength": 0})
        self.assertEqual(cached.get_policy(chat_id="a")["values"]["detail_level"], DEFAULTS["detail_level"])

    def test_last_mention_order_normalizes_names_and_keeps_single_turn_readonly(self):
        self.store.save_keyword("FOCUS", levels={"detail_level": 0}, strength=2)
        self.store.save_keyword("细读", levels={"detail_level": 4})
        names = ["ＦＯＣＵＳ", "细读", "focus"]
        before = self.store.db.read_bytes()
        for result in (self.store.use_keywords("a", names), self.store.get_policy(chat_id="a", keywords=names)):
            self.assertEqual([v["name"] for v in result["turn_keywords"]], ["细读", "FOCUS"])
            self.assertEqual(result["values"]["detail_level"], 0)
        self.assertEqual(self.store.db.read_bytes(), before)

    def test_default_scope_and_existing_keyword_remain_read_only(self):
        self.store.save_keyword("略读", levels={"detail_level":0})
        before = self.store.db.read_bytes()
        self.assertEqual(self.store.use_keywords("a", ["略读"])["values"]["detail_level"], 0)
        self.assertEqual(self.store.get_policy(chat_id="a")["values"], DEFAULTS)
        self.assertEqual(before, self.store.db.read_bytes())
        self.store.save_keyword("略读", scope="chat")
        self.assertEqual(self.store.active_keywords("a"), [])
        self.store.use_keywords("a", ["略读"], scope="turn")
        self.assertFalse(self.store.active_keywords("a"))

    def test_reinvoking_after_scope_edit_uses_new_default_only_in_this_chat(self):
        self.store.save_keyword("略读", levels={"detail_level": 0}, scope="chat")
        for chat in ("a", "b"):
            self.store.use_keywords(chat, ["略读"])
        self.store.save_keyword("略读", scope="turn")
        for chat in ("a", "b"):
            self.assertEqual(self.store.get_policy(chat_id=chat)["sources"]["detail_level"], "chat_keyword")
        once = self.store.use_keywords("a", ["略读"])
        self.assertEqual(once["values"]["detail_level"], 0)
        self.assertEqual(once["sources"]["detail_level"], "temporary")
        self.assertNotIn("active_keywords", once)
        self.assertEqual(self.store.get_policy(chat_id="a")["values"], DEFAULTS)
        self.assertEqual(self.store.get_policy(chat_id="b")["sources"]["detail_level"], "chat_keyword")

    def test_chat_scope_survives_resume_without_changing_originals(self):
        self.store.save_keyword("推敲", meaning="举反例", strength=3, levels={"detail_level":4}, scope="chat")
        self.store.update_chat_preferences("a", {"detail_level":1})
        self.store.use_keywords("a", ["推敲"])
        resumed = Store(self.store.root)
        ctx = build_context(resumed, "a", "SessionStart")
        self.assertIn("举反例", ctx)
        self.assertIn("详细程度：本对话持续关键词", ctx)
        self.assertEqual(resumed.get_policy(chat_id="a")["sources"]["detail_level"], "chat_keyword")
        self.assertNotIn("举反例", build_context(resumed, "b", "UserPromptSubmit", "新问题"))
        self.assertEqual(resumed.get_policy(chat_id="a", skip_keywords=["推敲"])["values"]["detail_level"], 1)
        self.assertEqual(resumed.get_policy(chat_id="a")["values"]["detail_level"], 4)
        resumed.use_keywords("a", ["推敲"], stop=True)
        self.assertEqual(resumed.get_policy(chat_id="a")["values"]["detail_level"], 1)
        self.assertEqual(resumed.get_chat_preferences("a"), {"detail_level":1})
        self.assertEqual(resumed.keywords()["推敲"]["scope"], "chat")

    def test_override_scope_edit_delete_and_isolated_shutdown(self):
        self.store.save_keyword("快读", levels={"detail_level":0})
        for chat in ("a", "b"):
            self.store.use_keywords(chat, ["快读"], scope="chat")
        self.store.save_keyword("快读", levels={"detail_level":2})
        self.assertEqual(self.store.get_policy(chat_id="a")["values"]["detail_level"], 2)
        self.assertEqual(self.store.use_keywords("a", ["快读"], scope="turn")["values"]["detail_level"], 2)
        self.assertFalse(self.store.active_keywords("a"))
        self.assertTrue(self.store.active_keywords("b"))
        self.store.set_chat_enabled("a", False)
        with self.assertRaises(ValueError):
            self.store.use_keywords("a", ["快读"], scope="chat")
        self.store.set_chat_enabled("b", False)
        self.store.set_chat_enabled("b", True)
        self.assertFalse(self.store.active_keywords("b"))
        self.store.use_keywords("b", ["快读"], scope="chat")
        self.store.delete_keyword("快读")
        self.store.save_keyword("快读", strength=4)
        self.assertFalse(self.store.active_keywords("b"))

    def test_mixed_scopes_and_invalid_batch_are_atomic(self):
        self.store.save_keyword("持续", levels={"detail_level":4}, scope="chat")
        self.store.save_keyword("临时", levels={"detail_level":0})
        for names, args in ((["持续", "不存在"], {}), (["持续"], {"overrides":{"detail_level":9}})):
            with self.assertRaises(ValueError):
                self.store.use_keywords("a", names, **args)
            self.assertFalse(self.store.active_keywords("a"))
        now = self.store.use_keywords("a", ["持续", "临时"], overrides={"defense_reduction":1})
        self.assertEqual(now["values"], DEFAULTS | {"defense_reduction":1,"detail_level":0})
        self.assertEqual(self.store.get_policy(chat_id="a")["values"], DEFAULTS | {"detail_level":4})

    def test_last_requested_persistent_keyword_wins_only_in_its_chat(self):
        self.store.update_chat_preferences("a", {"detail_level": 2})
        for name, level in (("简答", 0), ("详答", 4)):
            self.store.save_keyword(name, levels={"detail_level": level}, scope="chat")
        self.store.save_keyword("直接", levels={"defense_reduction": 1}, scope="chat")
        self.store.use_keywords("b", ["详答"])
        self.store.use_keywords("a", ["直接"])
        levels = [self.store.use_keywords("a", [name])["values"]["detail_level"]
                  for name in ("简答", "详答", "简答")]
        self.assertEqual(levels, [0, 4, 0])
        before = self.store.db.read_bytes()
        self.store.use_keywords("a", ["详答", "简答"])
        self.assertEqual(self.store.db.read_bytes(), before)
        reloaded = Store(self.store.root)
        self.assertEqual(reloaded.get_policy(chat_id="a")["values"]["defense_reduction"], 1)
        self.assertEqual(reloaded.get_policy(chat_id="b")["values"]["detail_level"], 4)
        self.assertEqual(reloaded.use_keywords("a", ["详答", "简答", "详答"])["values"]["detail_level"], 4)
        self.assertEqual(reloaded.use_keywords("a", ["详答"], stop=True)["values"]["detail_level"], 0)
        self.assertEqual(reloaded.use_keywords("a", ["简答"], stop=True)["values"]["detail_level"], 2)

    def test_only_current_prompt_candidates_and_never_forward_prompt_text(self):
        self.store.save_keyword("三面镜", meaning="从不同角度看", strength=3)
        self.store.save_keyword("另一词", strength=4)
        quoted = "翻译这一段：这里在讨论三面镜，后面是私人正文。"
        context = build_context(self.store, "a", "UserPromptSubmit", quoted)
        self.assertIn("三面镜", context)
        self.assertIn("引用、否定、翻译", context)
        for absent in ("私人正文", "另一词", "从不同角度看"):
            self.assertNotIn(absent, context)
        for event, prompt in (("SessionStart", quoted), ("UserPromptSubmit", "下一问")):
            self.assertNotIn("三面镜", build_context(self.store, "a", event, prompt))
