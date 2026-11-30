"""Local preferences and user-facing side notes for Response Tuner."""
from __future__ import annotations

import hashlib
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

DEFAULTS = {"defense_reduction": 3, "detail_level": 3, "notes_destination": "独立文档"}
CHAT_KEYS = ("defense_reduction", "detail_level")
VERSION = "0.7.0"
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


def policy(values: dict) -> str:
    r, d = values["defense_reduction"], values["detail_level"]
    route = (
        "正文按详细程度讲清楚，附注只放有用的非关键延伸。save_note 成功且 changed=true 后，文末合并一行提示主题及实际文件链接；未变不提示，失败不冒充保存。"
        if values["notes_destination"] == "独立文档" else
        "非关键补充按需放文末；附注不收录空泛套话，无补充则不加附注。"
    )
    return "\n".join([
        f"减少套话 {r}/4（{REDUCTION[r][0]}）：{REDUCTION[r][1]}",
        f"详细程度 {d}/4（{DETAIL[d][0]}）：{DETAIL[d][1]}",
        route,
        "两项独立：减少套话只减冗余，不减解释、核实或任务完成度；详细程度只调展开，不恢复套话。不用固定字数或断句压缩。",
        "会影响结论、选择或行动的具体条件、未知事项与操作影响，始终在正文相关位置说明一次。",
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
        with closing(self._connect()) as db:
            if enabled:
                db.execute("DELETE FROM disabled_chats WHERE chat_id=?", (chat_id,))
            else:
                db.execute("INSERT OR IGNORE INTO disabled_chats VALUES (?)", (chat_id,))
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

    def get_policy(self, overrides: dict | None = None, chat_id: str | None = None, *, include_card: bool = False) -> dict:
        enabled = self.chat_enabled(chat_id) if chat_id is not None else True
        global_values = self.get_preferences()
        chat_values = self.get_chat_preferences(chat_id) if chat_id is not None else {}
        values = global_values | chat_values
        sources = {key: "chat" if key in chat_values else "global" for key in values}
        if overrides:
            values.update(validate_patch(overrides))
            sources.update({key: "temporary" for key in overrides})
        result = {"values": values, "global_values": global_values, "chat_overrides": chat_values, "sources": sources, "temporary": bool(overrides), "policy": policy(values) if enabled else "", "chat_id": chat_id, "enabled": enabled}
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

    def save_note(self, task_id: str, note_key: str, title: str, content: str) -> dict:
        self._identifier(task_id)
        self._identifier(note_key)
        if not isinstance(title, str) or not title.strip() or len(title) > 120 or "\n" in title or "\r" in title:
            raise ValueError("补充说明标题必须是 1 至 120 字的单行文本。")
        if not isinstance(content, str) or not content.strip():
            return {"status": "empty", "written": False}
        content = content.strip()
        if len(content.encode("utf-8")) > 100_000:
            raise ValueError("单条补充说明超过 100 KB，请精简后再保存。")
        target = self.note_path(task_id)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        db = self._connect()
        temp_path = None
        try:
            db.execute("BEGIN IMMEDIATE")
            old_rows = db.execute("SELECT note_key,title,content FROM notes WHERE task_id=? ORDER BY note_key", (task_id,)).fetchall()
            if target.exists() and target.read_text(encoding="utf-8") != self.render(task_id, old_rows):
                raise ValueError("补充说明.md 已被外部修改，原文件已保留；请先核对差异，插件不会覆盖它。")
            duplicate = db.execute("SELECT note_key FROM notes WHERE task_id=? AND digest=?", (task_id, digest)).fetchone()
            existing = next((row for row in old_rows if row[0] == note_key), None)
            same = bool(existing and existing[1:] == (title.strip(), content))
            skip = same or (duplicate and existing is None)
            status = "unchanged" if skip else "saved"
            if not skip:
                db.execute("INSERT OR REPLACE INTO notes VALUES (?,?,?,?,?)", (task_id, note_key, title.strip(), content, digest))
            rows = db.execute("SELECT note_key,title,content FROM notes WHERE task_id=? ORDER BY note_key", (task_id,)).fetchall()
            text = self.render(task_id, rows)
            if len(text.encode("utf-8")) > 2_000_000:
                raise ValueError("本任务补充说明文档超过 2 MB，请分成独立任务。")
            existed = target.exists()
            if not existed or target.read_text(encoding="utf-8") != text:
                target.parent.mkdir(parents=True, exist_ok=True)
                self._contained(target)
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=target.parent, delete=False) as tmp:
                    temp_path = Path(tmp.name)
                    tmp.write(text)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(temp_path, target)
                temp_path = None
                status = "saved"
            db.commit()
            actual_key = duplicate[0] if duplicate and existing is None and skip else note_key
            actual = next(row for row in rows if row[0] == actual_key)
            change = ("unchanged" if status == "unchanged" else
                      "restored" if skip else "updated" if existing else "added")
            return {"status": status, "written": True, "changed": status == "saved", "change": change,
                    "first_created": not existed, "path": str(target), "note_count": len(rows),
                    "note_key": actual[0], "title": actual[1]}
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
            if temp_path and temp_path.exists():
                temp_path.unlink()

    def _note_index(self, task_id: str) -> tuple[dict, list]:
        """Read only; indexed topics are usable only while they match the disk file."""
        target = self.note_path(task_id)
        rows = []
        if self.db.exists():
            self._contained(self.db)
            with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
                rows = db.execute("SELECT note_key,title,content FROM notes WHERE task_id=? ORDER BY note_key", (task_id,)).fetchall()
        exists = target.exists()
        result = {"task_id": task_id, "exists": exists, "path": str(target), "note_count": len(rows)}
        if not exists:
            result.update(status="missing" if rows else "empty", message=(
                "有附注记录，但文件不存在；未自动重建。" if rows else "本对话还没有附注。"))
        elif target.read_text(encoding="utf-8") != self.render(task_id, rows):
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
        target = self.note_path(task_id)
        if not target.exists():
            return {"exists": False, "task_id": task_id}
        return {"exists": True, "task_id": task_id, "path": str(target), "content": target.read_text(encoding="utf-8")}
