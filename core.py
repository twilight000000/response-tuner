"""Local preferences and user-facing side notes for Response Tuner."""
from __future__ import annotations

import hashlib
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata

DEFAULTS = {"defense_reduction": 3, "detail_level": 3, "notes_destination": "独立文档"}
CHAT_KEYS = ("defense_reduction", "detail_level")
VERSION = "0.9.1"
PRESETS = {
    "快速看": {"defense_reduction": 3, "detail_level": 0},
    "讲明白": {"defense_reduction": 3, "detail_level": 2},
    "深入讲": {"defense_reduction": 3, "detail_level": 4},
}
REDUCTION = [
    ("保持原样", "不额外约束套话和非关键提醒，也不主动添加客套。"),
    ("不重复提醒", "删掉重复开场、复述问题和重复总结；同一提醒只说一次。"),
    ("提醒说短点", "省去无信息量的客套和收尾；合并叠加限定，保留真实不确定性；相关提醒简短说清，非关键长说明单独放。"),
    ("只留相关提醒", "直接回答；省去空泛开场、复述问题、重复总结和邀约式收尾。正文只留相关提醒，其他有用补充单独放。"),
    ("只留必要提醒", "直接给实质内容；省去客套、复述、重复总结、邀约收尾和反复自我说明。提醒只留影响判断或行动的条件；保持自然句子，解释展开只由详细程度决定。"),
]
DETAIL = [
    ("只给要点", "给出结论、必答要点、必要步骤和关键条件；不主动展开背景、例子或未要求的备选方案。"),
    ("简要解释", "给出结论，再简短说明主要原因或做法。"),
    ("讲清楚", "结论在前，再说明主要依据和做法；有帮助时举例。"),
    ("展开讲解", "展开原因、步骤、例子和取舍；复杂长回答先用一两句交代判断，后文补充而不重复。"),
    ("全面分析", "按问题需要讲全依据、方案、适用条件和例子；复杂长回答先给判断再展开。简单问题不凑长篇。"),
]
SETTING_SCHEMA = {
    "type": "object",
    "properties": {
        "defense_reduction": {
            "type": "integer", "title": "减少套话", "minimum": 0, "maximum": 4, "multipleOf": 1,
            "description": "数字越大，重复开场、客套、复述、重复总结和无用提醒越少；不削减实质解释。\n" + "\n".join(f"{level} · {name}：{description}" for level, (name, description) in enumerate(REDUCTION)) + "\n单独放：按“补充说明放哪里”保存到独立文档或回答末尾。",
        },
        "detail_level": {
            "type": "integer", "title": "详细程度", "minimum": 0, "maximum": 4, "multipleOf": 1,
            "description": "数字越大，解释和展开越充分；与“减少套话”分别设置。\n" + "\n".join(f"{level} · {name}：{description}" for level, (name, description) in enumerate(DETAIL)),
        },
        "notes_destination": {
            "type": "string", "title": "补充说明放哪里", "enum": ["独立文档", "文末附注"],
            "description": "独立文档：单独保存到“补充说明.md”；文末附注：放在回答末尾。没有补充说明时不生成文件。",
        },
    },
    "required": list(DEFAULTS),
}


def validate_patch(patch: dict) -> dict:
    if not isinstance(patch, dict) or not patch:
        raise ValueError("请提供至少一个设置项。")
    if set(patch) - DEFAULTS.keys():
        raise ValueError("包含不支持的设置项。")
    for key, value in patch.items():
        if key in ("defense_reduction", "detail_level"):
            if type(value) is not int or not 0 <= value <= 4:
                raise ValueError(f"{SETTING_SCHEMA['properties'][key]['title']}必须是 0 到 4 的整数。")
        elif value not in SETTING_SCHEMA["properties"][key]["enum"]:
            raise ValueError("补充说明的位置必须选择独立文档或文末附注。")
    return patch


COMPATIBILITY = (
    "若 Ponytail 已启用，按其要求精简实现、完成验证，解释仍按详细程度。"
    "工程结尾合并实际未核验项与风险，正文已说过的免重复。普通问答省去无关声明。"
)


def level_rules(values: dict) -> list[str]:
    lines = []
    for key, levels in (("defense_reduction", REDUCTION), ("detail_level", DETAIL)):
        if key in values:
            level = values[key]
            name, description = levels[level]
            title = SETTING_SCHEMA["properties"][key]["title"]
            lines.append(f"{title} {level}/4（{name}）：{description}")
    return lines


def turn_policy(values: dict) -> str:
    route = (
        "正文按详细程度讲清楚，附注只放有用的非关键延伸。save_note 成功且 changed=true 后，文末合并一行提示主题及实际文件链接；未变不提示，失败不冒充保存。"
        if values["notes_destination"] == "独立文档" else
        "非关键补充按需放文末；附注不收录空泛套话，无补充则不加附注。"
    )
    return "\n".join([
        *level_rules(values),
        route,
        COMPATIBILITY,
    ])


def policy(values: dict) -> str:
    return "\n".join([
        turn_policy(values),
        "两项独立：减少套话只减冗余，不减解释、核实或任务完成度；详细程度只调展开，不恢复套话。不用固定字数或断句压缩。",
        "会影响结论、选择或行动的具体条件、未知事项与操作影响，始终在正文相关位置说明一次，工程结尾也算正文。",
        "保留需要原样交付的代码、命令、报错、路径、数值及单位；真实不确定性不是套话，不机械禁用“可能”等词。",
        "规则只调聊天表达；邮件、帖子、报告等成品遵循用户要求，不随聊天档位缩短或改变语气。用户要求的完整内容留在交付正文。",
        "短回答不套摘要标题；长回答按需分层，不强制标题或三行格式。附注只放有用的非关键延伸，不编造、不记录隐藏推理；失败时必要信息留正文。",
        "发送前检查必答项、关键条件、原样内容及两项独立性。用户本次格式和篇幅优先；不改变模型、思考强度、权限或任务约束。",
    ])


def default_data_dir() -> Path:
    configured = os.environ.get("RESPONSE_TUNER_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    config = installation_config_path()
    if config.exists():
        settings = json.loads(config.read_text(encoding="utf-8-sig"))
        if not isinstance(settings, dict):
            raise ValueError("response-tuner.json must contain an object.")
        value = settings.get("data_directory")
        if not isinstance(value, str) or not value.strip() or not Path(value).expanduser().is_absolute():
            raise ValueError("response-tuner.json needs an absolute data_directory.")
        return Path(value).expanduser().resolve()
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    return (Path(base) / "ResponseTuner" if base else Path.home() / ".local/share/ResponseTuner").resolve()


def installation_config_path() -> Path:
    configured = os.environ.get("CODEX_HOME")
    codex_root = Path(configured).expanduser() if configured else Path.home() / ".codex"
    return codex_root.resolve() / "response-tuner.json"


def _lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


@contextmanager
def _note_lock(root: Path, target: Path, *, write: bool):
    """Coordinate the Markdown file and its SQLite index across plugin processes."""
    if os.name != "nt":
        import fcntl

        fd = os.open(root, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            yield
        finally:
            os.close(fd)
        return

    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    key = hashlib.sha256(os.fsencode(os.path.normcase(target))).hexdigest()
    handle = kernel.CreateMutexW(None, False, "Local\\ResponseTunerNotes-" + key)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        wait = kernel.WaitForSingleObject(handle, 10_000)
        if wait == 258:  # WAIT_TIMEOUT
            raise TimeoutError("另一进程正在访问这份附注，请稍后重试。")
        if wait not in (0, 0x80):  # acquired, including recovery from an abandoned owner
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


class Store:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.db = self.root / "state.sqlite3"

    def _contained(self, path: Path) -> Path:
        if not path.resolve().is_relative_to(self.root):
            raise ValueError("存储目标超出了插件数据目录。")
        return path

    def _connect(self) -> sqlite3.Connection:
        self.root.mkdir(parents=True, exist_ok=True)
        self._contained(self.db)
        db = sqlite3.connect(self.db, timeout=10, isolation_level=None)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        db.execute("CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS disabled_chats (chat_id TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS chat_preferences (chat_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(chat_id, key))")
        db.execute("""CREATE TABLE IF NOT EXISTS notes (
            task_id TEXT NOT NULL, note_key TEXT NOT NULL, title TEXT NOT NULL,
            content TEXT NOT NULL, digest TEXT NOT NULL,
            PRIMARY KEY(task_id, note_key))""")
        return db

    def get_preferences(self) -> dict:
        values = DEFAULTS.copy()
        if not self.db.exists():
            return values
        self._contained(self.db)
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
            # A concurrent first launch can see the new file before its first table is committed.
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
                return values
            values.update({k: json.loads(v) for k, v in db.execute("SELECT key,value FROM preferences")})
        validate_patch(values)
        return values

    def update_preferences(self, patch: dict) -> dict:
        validate_patch(patch)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            for key, value in patch.items():
                db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)", (key, json.dumps(value)))
            values = DEFAULTS | {k: json.loads(v) for k, v in db.execute("SELECT key,value FROM preferences")}
            db.commit()
            return values
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def chat_enabled(self, chat_id: str) -> bool:
        self._identifier(chat_id)
        if not self.db.exists():
            return True
        self._contained(self.db)
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
            # Existing installations may not have the per-chat table yet.
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='disabled_chats'").fetchone():
                return True
            return db.execute("SELECT 1 FROM disabled_chats WHERE chat_id=?", (chat_id,)).fetchone() is None

    def set_chat_enabled(self, chat_id: str, enabled: bool) -> dict:
        self._identifier(chat_id)
        if type(enabled) is not bool:
            raise ValueError("本对话开关必须是 true 或 false。")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if enabled:
                db.execute("DELETE FROM disabled_chats WHERE chat_id=?", (chat_id,))
            else:
                db.execute("INSERT OR IGNORE INTO disabled_chats VALUES (?)", (chat_id,))
                if self._has_active_table(db):
                    db.execute("DELETE FROM active_keywords WHERE chat_id=?", (chat_id,))
        return {"chat_id": chat_id, "enabled": enabled, "scope": "current_chat"}

    def get_chat_preferences(self, chat_id: str) -> dict:
        self._identifier(chat_id)
        if not self.db.exists():
            return {}
        self._contained(self.db)
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
            # Read older installations without creating tables or rewriting data.
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_preferences'").fetchone():
                return {}
            values = {k: json.loads(v) for k, v in db.execute("SELECT key,value FROM chat_preferences WHERE chat_id=?", (chat_id,))}
        if values:
            self._validate_chat_patch(values)
        return values

    def keywords(self) -> dict:
        if not self.db.exists():
            return {}
        self._contained(self.db)
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='keywords'").fetchone():
                return {}
            return {key: {"name": name, **json.loads(options)} for key, name, options in
                    db.execute("SELECT key,name,options FROM keywords ORDER BY key")}

    @staticmethod
    def keyword_key(name: str) -> str:
        if not isinstance(name, str) or not name.strip() or len(name) > 48 or not name.isprintable():
            raise ValueError("关键词名称需为 1 到 48 个可打印字符。")
        return unicodedata.normalize("NFKC", name.strip()).casefold()

    @classmethod
    def _last_mention_order(cls, names: list[str]) -> list[str]:
        ordered = {}
        for name in names:
            key = cls.keyword_key(name)
            ordered.pop(key, None)
            ordered[key] = None
        return list(ordered)

    def delete_keyword(self, name: str) -> dict:
        key = self.keyword_key(name)
        if key not in self.keywords():
            return {"removed": False}
        with closing(self._connect()) as db:
            return {"removed": bool(db.execute("DELETE FROM keywords WHERE key=?", (key,)).rowcount)}

    def save_keyword(self, name: str, *, levels: dict | None = None, meaning: str | None = None,
                     strength: int | None = None, scope: str | None = None) -> dict:
        key = self.keyword_key(name)
        if levels is None and strength is None and meaning is None and scope is None:
            raise ValueError("请提供档位或表达偏好强度。")
        if scope is not None and scope not in ("turn", "chat"):
            raise ValueError("作用范围可选仅本次或本对话直到关闭。")
        if levels is not None:
            if not isinstance(levels, dict) or not levels or levels.keys() - set(CHAT_KEYS):
                raise ValueError("关键词档位可指定减少套话、详细程度或两项。")
            for field, value in levels.items():
                if value is not None:
                    validate_patch({field: value})
        if strength is not None and (type(strength) is not int or not 0 <= strength <= 4):
            raise ValueError("表达偏好强度必须是 0 到 4 的整数。")
        if meaning is not None and (not isinstance(meaning, str) or not meaning.strip()
                                    or len(meaning) > 240 or not meaning.isprintable()):
            raise ValueError("关键词含义需为 1 到 240 个可打印字符。")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS keywords (key TEXT PRIMARY KEY, name TEXT NOT NULL, options TEXT NOT NULL)")
            row = db.execute("SELECT options FROM keywords WHERE key=?", (key,)).fetchone()
            options = json.loads(row[0]) if row else {}
            if levels is not None:
                bindings = options.get("levels", {}) | levels
                bindings = {field: value for field, value in bindings.items() if value is not None}
                if bindings:
                    options["levels"] = bindings
                else:
                    options.pop("levels", None)
            if strength is not None:
                options["strength"] = strength
            if meaning is not None:
                if "strength" not in options:
                    raise ValueError("请指定这个表达偏好的强度（0 到 4）。")
                options["meaning"] = meaning.strip()
            if not options.get("levels") and "strength" not in options:
                raise ValueError("关键词需保留至少一个档位或表达偏好强度。要删除整个词，请明确使用删除关键词。")
            if scope is not None:
                options["scope"] = scope
            db.execute("INSERT INTO keywords VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET name=excluded.name, options=excluded.options",
                       (key, name.strip(), json.dumps(options, ensure_ascii=False)))
        return {"name": name.strip(), **options}

    @staticmethod
    def _has_active_table(db):
        return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='active_keywords'").fetchone() is not None

    def active_keywords(self, chat_id: str) -> list[dict]:
        if not self.db.exists():
            return []
        self._contained(self.db)
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
            if not self._has_active_table(db):
                return []
            rows = db.execute("SELECT k.name,k.options FROM active_keywords a JOIN keywords k ON k.key=a.key "
                              "WHERE a.chat_id=? ORDER BY a.rowid", (chat_id,))
            return [{"name": name, **json.loads(options)} for name, options in rows]

    def use_keywords(self, chat_id: str, keywords: list[str], scope: str | None = None,
                     stop: bool = False, overrides: dict | None = None) -> dict:
        self._identifier(chat_id)
        if not isinstance(keywords, list) or not keywords:
            raise ValueError("请提供至少一个关键词。")
        if scope not in (None, "turn", "chat") or type(stop) is not bool or (stop and (scope or overrides)):
            raise ValueError("请指定仅本次、本对话，或单独停用关键词。")
        if overrides is not None:
            validate_patch(overrides)
        keys = self._last_mention_order(keywords)
        if not self.db.exists():
            raise ValueError("该关键词尚未定义。")
        temporary = []
        self._contained(self.db)
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=rw", uri=True, timeout=10)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            if not stop and not self.chat_enabled(chat_id):
                raise ValueError("本对话已关闭回答调节器。")
            definitions = self.keywords()
            if any(key not in definitions for key in keys):
                raise ValueError("该关键词尚未定义。")
            has_active = self._has_active_table(db)
            persistent = []
            for key in keys:
                entry = definitions[key]
                duration = scope or entry.get("scope", "turn")
                if not stop and duration == "chat":
                    persistent.append(key)
                else:
                    if has_active:
                        db.execute("DELETE FROM active_keywords WHERE chat_id=? AND key=?", (chat_id, key))
                    if not stop:
                        temporary.append(entry["name"])
            if persistent:
                if not has_active:
                    db.execute("CREATE TABLE active_keywords (chat_id TEXT NOT NULL, key TEXT NOT NULL "
                               "REFERENCES keywords(key) ON DELETE CASCADE, PRIMARY KEY(chat_id,key))")
                current = [row[0] for row in db.execute(
                    "SELECT key FROM active_keywords WHERE chat_id=? ORDER BY rowid", (chat_id,))]
                if current[-len(persistent):] != persistent:
                    db.executemany("INSERT OR REPLACE INTO active_keywords VALUES (?,?)",
                                   [(chat_id, key) for key in persistent])
        return self.get_policy(chat_id=chat_id, keywords=temporary, overrides=overrides)

    @staticmethod
    def _validate_chat_patch(patch: dict) -> dict:
        validate_patch(patch)
        if set(patch) - set(CHAT_KEYS):
            raise ValueError("本对话只能单独设置减少套话和详细程度。")
        return patch

    def update_chat_preferences(self, chat_id: str, patch: dict | None = None, *, preset: str | None = None) -> dict:
        self._identifier(chat_id)
        if preset is not None and (not isinstance(preset, str) or preset not in PRESETS):
            raise ValueError("请选择快速看、讲明白或深入讲。")
        changes = PRESETS[preset].copy() if preset is not None else {}
        if patch is not None:
            changes.update(self._validate_chat_patch(patch))
        if not changes:
            raise ValueError("请提供快捷模式或至少一个档位。")
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                for key, value in changes.items():
                    db.execute("INSERT OR REPLACE INTO chat_preferences VALUES (?,?,?)", (chat_id, key, json.dumps(value)))
                db.commit()
            except Exception:
                db.rollback()
                raise
        return self.get_policy(chat_id=chat_id)

    def reset_chat_preferences(self, chat_id: str, key: str | None = None) -> dict:
        self._identifier(chat_id)
        if key is not None and key not in CHAT_KEYS:
            raise ValueError("可恢复的设置为减少套话或详细程度。")
        if self.get_chat_preferences(chat_id):
            with closing(self._connect()) as db:
                if key is None:
                    db.execute("DELETE FROM chat_preferences WHERE chat_id=?", (chat_id,))
                else:
                    db.execute("DELETE FROM chat_preferences WHERE chat_id=? AND key=?", (chat_id, key))
        return self.get_policy(chat_id=chat_id)

    def get_policy(self, overrides: dict | None = None, chat_id: str | None = None, *, include_card: bool = False,
                   keywords: list[str] | None = None, skip_keywords: list[str] | None = None) -> dict:
        enabled = self.chat_enabled(chat_id) if chat_id is not None else True
        global_values = self.get_preferences()
        chat_values = self.get_chat_preferences(chat_id) if chat_id is not None else {}
        values = global_values | chat_values
        sources = {key: "chat" if key in chat_values else "global" for key in values}
        skipped = {self.keyword_key(name) for name in (skip_keywords or [])}
        active = self.active_keywords(chat_id) if enabled and chat_id else []
        skipped_active = any(self.keyword_key(entry["name"]) in skipped for entry in active)
        if skipped_active:
            active = [entry for entry in active if self.keyword_key(entry["name"]) not in skipped]
        for entry in active:
            for key, value in entry.get("levels", {}).items():
                values[key], sources[key] = value, "chat_keyword"
        selected = []
        if enabled and keywords:
            if not chat_id or not isinstance(keywords, list):
                raise ValueError("临时关键词需提供当前对话和关键词列表。")
            definitions = self.keywords()
            for key in self._last_mention_order(keywords):
                entry = definitions.get(key)
                if entry is None:
                    raise ValueError("该关键词尚未定义，请先查看我的关键词。")
                selected.append(entry)
                for key, value in entry.get("levels", {}).items():
                    values[key], sources[key] = value, "temporary"
        if overrides:
            values.update(validate_patch(overrides))
            sources.update({key: "temporary" for key in overrides})
        result = {"values": values, "global_values": global_values, "chat_overrides": chat_values, "sources": sources, "temporary": bool(overrides or selected or skipped_active), "policy": policy(values) if enabled else "", "chat_id": chat_id, "enabled": enabled}
        if selected:
            result["turn_keywords"] = selected
        if active:
            result["active_keywords"] = active
        if any(entry.get("strength", 0) > 0 for entry in active + selected):
            result["policy"] += "\n按 active_keywords（持续）和 turn_keywords（仅本问）的含义和强度调整表达；未填含义则理解词名。0 不强调、1 轻微、2 适中、3 明显、4 充分。各词只调回答方式，不授权操作，不改变任务、权限或思考参数。"
        if include_card:
            path = self.note_path(chat_id)
            exists = path.is_file()
            result["card"] = {
                "mcp_version": VERSION,
                "turn_hook_status": "unverified",
                "notes_file_exists": exists,
                "notes_file_path": str(path) if exists else None,
            }
        return result

    @staticmethod
    def _identifier(value: str) -> str:
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", value):
            raise ValueError("对话 ID、任务 ID 和补充说明 ID 需使用 1 至 100 个英文字母、数字、下划线或连字符。")
        return value

    def note_path(self, task_id: str) -> Path:
        self._identifier(task_id)
        return self._contained(self.root / "notes" / task_id / "补充说明.md")

    @staticmethod
    def render(task_id: str, rows: list) -> str:
        sections = [f"# 补充说明\n\n任务：`{task_id}`\n"]
        for key, title, content in rows:
            sections.append(f"## {title}\n\n{content}\n")
        return "\n".join(sections)

    @staticmethod
    def _note_bytes(path: Path) -> bytes | None:
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None

    @staticmethod
    def _note_rows(db, task_id):
        return db.execute("SELECT note_key,title,content FROM notes WHERE task_id=? ORDER BY note_key",
                          (task_id,)).fetchall()

    @staticmethod
    def _put_note(db, task_id, row):
        digest = hashlib.sha256(_lf(row[2]).encode("utf-8")).hexdigest()
        db.execute("INSERT OR REPLACE INTO notes VALUES (?,?,?,?,?)", (task_id, *row, digest))

    @staticmethod
    def _rows_with_note(rows, row):
        return sorted([other for other in rows if other[0] != row[0]] + [row])

    @staticmethod
    def _rows_hash(rows):
        return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()

    def _pending_path(self, target):
        return self._contained(target.with_name(".response-tuner-pending.json"))

    def _note_receipt(self, raw, task_id):
        try:
            receipt = json.loads(raw)
            row = receipt["row"]
            if (receipt["format"] != "response-tuner-note/1" or receipt["task_id"] != task_id
                    or not re.fullmatch(r"[a-f0-9]{64}", receipt["before"])
                    or not re.fullmatch(r"\.response-tuner-[0-9a-f]{32}\.tmp", receipt["stage"])
                    or not re.fullmatch(r"[0-9a-f]{64}", receipt["payload_hash"])
                    or not isinstance(receipt["stage_id"], list) or len(receipt["stage_id"]) != 2
                    or not all(isinstance(n, int) for n in receipt["stage_id"])
                    or not isinstance(row, list) or len(row) != 3 or not all(isinstance(v, str) for v in row)):
                return None
            self._identifier(row[0])
        except (KeyError, TypeError, ValueError):
            return None
        return receipt

    def _published_note(self, receipt, task_id, rows, disk_text):
        """Recognize only this plugin's recorded transition and the entire published document."""
        if receipt is None or receipt["before"] != self._rows_hash(rows):
            return None
        row = receipt["row"]
        projected = self._rows_with_note(rows, tuple(row))
        if _lf(self.render(task_id, projected)) == disk_text:
            return tuple(row), projected
        return None

    def _write_note_file(self, path: Path, data: bytes, expected: bytes | None, receipt=None):
        temp_path = self._contained(path.with_name(self._stage_name()))
        owned = None
        try:
            with temp_path.open("xb") as tmp:
                owned = os.fstat(tmp.fileno())
                if receipt is not None:
                    receipt.update(stage=temp_path.name, stage_id=[owned.st_dev, owned.st_ino],
                                   payload_hash=hashlib.sha256(data).hexdigest())
                    self._write_note_file(self._pending_path(path), json.dumps(receipt, ensure_ascii=False).encode("utf-8"), None)
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            if self._note_bytes(path) != expected:
                raise ValueError("附注保存期间检测到外部修改，已保留文件，请核对后再保存。")
            os.replace(temp_path, path)
        finally:
            if owned is not None:
                try:
                    identity = temp_path.stat(follow_symlinks=False)
                except FileNotFoundError:
                    identity = None
                if identity and os.path.samestat(owned, identity) and data.startswith(temp_path.read_bytes()):
                    temp_path.unlink()

    @staticmethod
    def _stage_name():
        return ".response-tuner-" + os.urandom(16).hex() + ".tmp"

    def _finish_pending_note(self, db, target, task_id, pending):
        # A crashed writer may have published the Markdown one instruction before SQLite committed.
        # Commit recovery on its own, before replacing the receipt with a different note's intent.
        with db:
            db.execute("BEGIN EXCLUSIVE")
            raw_receipt = pending.read_bytes()
            receipt = self._note_receipt(raw_receipt, task_id)
            if not receipt:
                raise ValueError("附注保存凭据无法识别，已保留原文件，请先核对 " + str(pending))
            rows = self._note_rows(db, task_id)
            # A receipt can only own the random slot it names and the bytes this writer staged.
            stage = self._contained(target.with_name(receipt["stage"]))
            staged = self._note_bytes(stage)
            identity = stage.stat(follow_symlinks=False) if staged is not None else None
            if identity and identity.st_ino and receipt["stage_id"] == [identity.st_dev, identity.st_ino]:
                planned = self.render(task_id, self._rows_with_note(rows, tuple(receipt["row"])))
                for encoding in ("utf-8", "utf-8-sig"):
                    payload = planned.encode(encoding)
                    if hashlib.sha256(payload).hexdigest() == receipt["payload_hash"] and payload.startswith(staged):
                        stage.unlink()
                        break
            raw = self._note_bytes(target)
            if raw is not None:
                text = _lf(raw.decode("utf-8-sig"))
                if text != _lf(self.render(task_id, rows)):
                    published = self._published_note(receipt, task_id, rows, text)
                    if not published:
                        raise ValueError("补充说明.md 已被外部修改，原文件已保留；请先核对差异。")
                    self._put_note(db, task_id, published[0])
        if self._note_bytes(pending) != raw_receipt:
            raise ValueError("核对期间附注保存凭据已被外部修改，已保留原文件。")
        pending.unlink()

    def save_note(self, task_id: str, note_key: str, title: str, content: str) -> dict:
        self._identifier(task_id)
        self._identifier(note_key)
        if not isinstance(title, str) or not title.strip() or len(title) > 120 or "\n" in title or "\r" in title:
            raise ValueError("补充说明标题必须是 1 至 120 字的单行文本。")
        if not isinstance(content, str) or not content.strip():
            return {"status": "empty", "written": False}
        if len(content.encode("utf-8")) > 100_000:
            raise ValueError("单条补充说明超过 100 KB，请精简后再保存。")
        target = self.note_path(task_id)
        self.root.mkdir(parents=True, exist_ok=True)
        with _note_lock(self.root, target, write=True):
            return self._save_note_locked(target, task_id, note_key, title.strip(), content)

    def _save_note_locked(self, target: Path, task_id: str, note_key: str, title: str, content: str) -> dict:
        canonical = _lf(content)
        pending = self._pending_path(target)
        db = self._connect()
        receipt = None
        try:
            if pending.exists():
                self._finish_pending_note(db, target, task_id, pending)
            # A long-lived SQLite reader must block here, before anything is published.
            db.execute("BEGIN EXCLUSIVE")
            old_rows = self._note_rows(db, task_id)
            original = self._note_bytes(target)
            old_text = None if original is None else _lf(original.decode("utf-8-sig"))
            mismatched = old_text is not None and old_text != _lf(self.render(task_id, old_rows))
            existing = next((row for row in old_rows if row[0] == note_key), None)
            # Older digests used raw line endings. Compare the stored text directly.
            duplicate = next((row for row in old_rows if _lf(row[2]) == canonical), None)
            same_body = existing is not None and _lf(existing[2]) == canonical
            skip = (same_body and existing[1] == title) or (existing is None and duplicate is not None)
            status = "unchanged" if skip else "saved"
            rows = old_rows
            if not skip:
                row = (note_key, title, existing[2] if same_body else content)
                self._put_note(db, task_id, row)
                rows = self._rows_with_note(old_rows, row)
            text = self.render(task_id, rows)
            if mismatched:
                # Before operation receipts existed, a failed commit could leave a complete new
                # document. Only an explicit retry for an existing key can repair its index.
                # Do not infer missing identifiers or merge ambiguous same-title/body topics.
                ambiguous = any(key != note_key and name == title and _lf(body) == canonical
                                for key, name, body in old_rows)
                if not existing or skip or ambiguous or old_text != _lf(text):
                    raise ValueError("补充说明.md 已被外部修改，原文件已保留；请先核对差异，插件不会覆盖它。")
            encoding = "utf-8-sig" if original is not None and original.startswith(b"\xef\xbb\xbf") else "utf-8"
            payload = text.encode(encoding)
            if len(payload) > 2_000_000:
                raise ValueError("本任务补充说明文档超过 2 MB，请分成独立任务。")
            existed = original is not None
            if old_text != _lf(text):
                target.parent.mkdir(parents=True, exist_ok=True)
                self._contained(target)
                if not skip:
                    receipt = {"format": "response-tuner-note/1", "task_id": task_id,
                               "before": self._rows_hash(old_rows), "row": row}
                self._write_note_file(target, payload, original, receipt)
                status = "saved"
            if mismatched and self._note_bytes(target) != original:
                raise ValueError("核对附注目录期间检测到外部修改，原文件已保留。")
            db.commit()
            if receipt is not None:
                # A committed receipt is harmless; another save can clear it if the OS is busy.
                try:
                    if self._note_bytes(pending) == json.dumps(receipt, ensure_ascii=False).encode("utf-8"):
                        pending.unlink()
                except OSError:
                    pass
            actual_key = duplicate[0] if duplicate and existing is None and skip else note_key
            actual = next(row for row in rows if row[0] == actual_key)
            change = ("unchanged" if status == "unchanged" else
                      "restored" if skip else "updated" if existing else "added")
            result = {"status": status, "written": True, "changed": status == "saved", "change": change,
                      "first_created": not existed, "path": str(target), "note_count": len(rows),
                      "note_key": actual[0], "title": actual[1]}
            if mismatched:
                result.update(change="index_repaired", message="已按本次明确提交的内容核对整份文件并修复目录，附注文件已保留原样。")
            if existing and not same_body and duplicate:
                result["duplicate_topics"] = [{"number": i, "note_key": key, "title": name}
                                              for i, (key, name, body) in enumerate(rows, 1)
                                              if key != note_key and _lf(body) == canonical]
                result["message"] = "更新后的正文与列出的已有主题相同，所有主题编号均已保留。"
            return result
        except Exception:
            if db.in_transaction:
                db.rollback()
            if (receipt is not None and self._note_rows(db, task_id) == old_rows
                    and self._note_bytes(pending) == json.dumps(receipt, ensure_ascii=False).encode("utf-8")):
                if self._note_bytes(target) == payload:
                    if original is None:
                        target.unlink()
                    else:
                        self._write_note_file(target, original, payload)
                pending.unlink(missing_ok=True)
            raise
        finally:
            db.close()

    def _read_note_snapshot(self, task_id: str, *, indexed: bool) -> tuple[Path, str | None, list]:
        target = self.note_path(task_id)
        rows = []
        if not self.root.exists():
            return target, None, rows
        with _note_lock(self.root, target, write=False):
            if indexed and self.db.exists():
                self._contained(self.db)
                with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notes'").fetchone():
                        rows = self._note_rows(db, task_id)
            try:
                text = target.read_text(encoding="utf-8-sig")
            except FileNotFoundError:
                text = None
            if indexed and text is not None:
                raw = self._note_bytes(self._pending_path(target))
                if raw is not None:
                    published = self._published_note(self._note_receipt(raw, task_id), task_id, rows, text)
                    if published:
                        rows = published[1]
        return target, text, rows

    def _note_index(self, task_id: str) -> tuple[dict, list]:
        target, text, rows = self._read_note_snapshot(task_id, indexed=True)
        exists = text is not None
        result = {"task_id": task_id, "exists": exists, "path": str(target), "note_count": len(rows)}
        if not exists:
            result.update(status="missing" if rows else "empty", message=(
                "有附注记录，但文件不存在；未自动重建。" if rows else "本对话还没有附注。"))
        elif text != _lf(self.render(task_id, rows)):
            result.update(status="modified", message="文件与目录记录不一致，可能已被手动修改。原文件已保留；无法可靠地按主题读取，可用 read_notes 读取实际全文。")
        else:
            result["status"] = "ready"
        return result, rows

    def list_notes(self, task_id: str, offset: int = 0, limit: int = 30) -> dict:
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("目录起点必须为非负整数，每页条数必须为 1 至 100 的整数。")
        result, rows = self._note_index(task_id)
        result["topics"] = []
        result["next_offset"] = None
        if result["status"] == "ready":
            result["topics"] = [{"number": i + 1, "note_key": key, "title": title}
                                for i, (key, title, _) in enumerate(rows[offset:offset + limit], offset)]
            if offset + limit < len(rows):
                result["next_offset"] = offset + limit
        return result

    def read_notes(self, task_id: str, note_key: str | None = None, title: str | None = None) -> dict:
        # A title lookup always checks current duplicates, never a cached title-to-key guess.
        if note_key is not None and title is not None:
            raise ValueError("请按主题标识或标题选择一种方式，不要同时传两项。")
        if title is not None and (not isinstance(title, str) or not title.strip() or len(title) > 120 or "\n" in title or "\r" in title):
            raise ValueError("查询标题必须是 1 至 120 字的单行文本。")
        if note_key is not None or title is not None:
            if note_key is not None:
                self._identifier(note_key)
            result, rows = self._note_index(task_id)
            if result["status"] == "ready":
                matches = [(i, row) for i, row in enumerate(rows) if
                           (row[0] == note_key if note_key is not None else row[1] == title.strip())]
                if not matches:
                    result.update(status="not_found", message="本对话没有这个主题，请查看目录后选择。")
                elif len(matches) > 1:
                    result.update(status="ambiguous", message="有多个同名主题，请先选择编号或主题标识；未读取任何主题正文。",
                                  topics=[{"number": i + 1, "note_key": row[0], "title": row[1]} for i, row in matches])
                else:
                    row = matches[0][1]
                    result.update(note_key=row[0], title=row[1], content=row[2])
            return result
        # Omitting selectors retains the original full-file API, including hand edits.
        target, text, _ = self._read_note_snapshot(task_id, indexed=False)
        if text is None:
            return {"exists": False, "task_id": task_id}
        return {"exists": True, "task_id": task_id, "path": str(target), "content": text}
