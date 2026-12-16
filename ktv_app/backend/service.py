"""Application service: project views, task preconditions and a serial queue.

Persistence lives in repository/storage, editing in editing, and long-running
work in tasks. HTTP routes call this facade; task handlers never call routes.
"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

from ..lyrics import candidate_evidence
from ..render_cues import render_cues
from ..ruby import collect_ruby
from ..singers import normalize_style_singers, split_singers
from ..text_normalization import clean_lyric_text
from ..timeline import Style
from ..workflow import AlignmentOptions, steps
from .editing import ProjectEditor
from .preferences import Preferences
from .repository import ProjectRepository
from .storage import read_json, write_json
from .tasks import execute

# Preserve the small public persistence API used by existing integrations.
__all__ = ["Projects", "read_json", "write_json"]

PROJECT_DETAILS = ("media", "candidates", "timeline")


class Projects:
    def __init__(self, settings, recover_interrupted=True):
        self.settings = settings
        self.repository = ProjectRepository(settings.projects, recover_interrupted)
        self.root = self.repository.root
        self.lock = self.repository.lock
        self.preferences = Preferences(self.root / "preferences.json")
        self.editor = ProjectEditor(self)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ktv")

    def folder(self, pid):
        return self.repository.folder(pid)

    def create(self, video, song, artist, language, source=None):
        return self.repository.create(video, song, artist, language, source)

    def list(self):
        return self.repository.list()

    def update(self, pid, **fields):
        return self.repository.update(pid, **fields)

    def event(self, pid, stage, message):
        return self.repository.event(pid, stage, message)

    def set_lyrics(self, pid, text=None, candidate=None):
        return self.editor.set_lyrics(pid, text, candidate)

    def save_timeline(self, pid, timeline, revision, remember=True):
        return self.editor.save_timeline(pid, timeline, revision, remember)

    def undo(self, pid):
        return self.editor.undo(pid)

    def persist_alignment(self, pid, timeline):
        return self.editor.persist_alignment(pid, timeline)

    def view_etag(self, pid):
        folder = self.folder(pid)
        files = []
        for name in ("project", *PROJECT_DETAILS, "lines"):
            try:
                stat = (folder / (name + ".json")).stat()
            except FileNotFoundError:
                files.append(None)
            else:
                files.append((stat.st_ino, stat.st_mtime_ns, stat.st_size))
        return f'W/"{sha256(repr((pid, files)).encode()).hexdigest()}"'

    def get(self, pid):
        with self.lock:
            folder = self.folder(pid)
            p = read_json(folder / "project.json")
            stored = dict(p.get("style") or {})
            if stored.pop("show_romaji", False) and not stored.get("ruby_mode"):
                stored["ruby_mode"] = "romaji"
            merged = {**Style().model_dump(), **stored}
            style = Style.model_validate(
                {k: v for k, v in merged.items() if k in Style.model_fields}
            )
            style = normalize_style_singers(style, p.get("artist", ""))
            p["style"] = style.model_dump()
            p["singers"] = split_singers(p.get("artist", ""))
            for name in PROJECT_DETAILS:
                path = folder / (name + ".json")
                if path.exists():
                    p[name] = read_json(path)
            if p.get("candidates"):
                for candidate in p["candidates"].get("candidates", []):
                    candidate["text"] = clean_lyric_text(candidate.get("text", ""))
                    candidate.pop("synced", None)
                    candidate.pop("lrc_last_time", None)
            if p.get("media") and p.get("candidates"):
                for candidate in p["candidates"].get("candidates", []):
                    candidate.update(
                        candidate_evidence(
                            p["song"],
                            p["artist"],
                            p["media"]["duration"],
                            {
                                "trackName": candidate["song"],
                                "artistName": candidate["artist"],
                                "duration": candidate.get("duration"),
                                "plainLyrics": candidate.get("text"),
                            },
                        )
                    )
            lyrics_path = folder / "lines.json"
            p["lyrics"] = read_json(lyrics_path) if lyrics_path.exists() else []
            for line in p["lyrics"] + (p.get("timeline") or {}).get("lines", []):
                line.pop("hint", None)
            if p.get("timeline"):
                p["render_cues"] = render_cues(p["timeline"], p["song"], p["artist"])
            ruby_mode = p["style"].get("ruby_mode", "none")
            p["ruby"] = (
                collect_ruby(p["timeline"]["lines"], self.settings, folder, ruby_mode)
                if p.get("timeline") and ruby_mode != "none"
                else {}
            )
            p["workflow"] = steps(p, bool(p["lyrics"]))
            return p

    def save_style(self, pid, style):
        """Persist subtitle style with singer presets aligned to the artist credit."""
        with self.lock:
            current = self.idle(pid)
            normalized = normalize_style_singers(style, current.get("artist", ""))
            self.update(
                pid,
                style=normalized.model_copy(
                    update={"lead": 0, "auto_complete": True}
                ).model_dump(),
            )
        return self.get(pid)

    def ruby(self, pid, mode="kana"):
        """Compute or read cached kana/romaji annotations for a project."""
        if mode not in ("kana", "romaji"):
            return {}
        with self.lock:
            folder = self.folder(pid)
            path = folder / "timeline.json"
            if path.exists():
                lines = read_json(path).get("lines", [])
            else:
                lines_path = folder / "lines.json"
                lines = read_json(lines_path) if lines_path.exists() else []
        return collect_ruby(lines, self.settings, folder, mode)

    def idle(self, pid):
        p = self.get(pid)
        if p["busy"]:
            raise ValueError("该项目正在处理，请完成后编辑")
        return p

    def submit(self, pid, action, payload=None):
        if action not in (
            "media",
            "search",
            "align",
            "segment",
            "complete",
            "export",
            "playback",
        ):
            raise ValueError("未知处理步骤")
        with self.lock:
            p = self.idle(pid)
            if action in (
                "search",
                "align",
                "segment",
                "complete",
                "export",
            ) and not p.get("media"):
                raise ValueError("请先完成第一步的素材准备")
            if action in ("align", "complete") and not p.get("lyrics"):
                raise ValueError("请先在第二步保存歌词")
            if action in ("export",) and not p.get("timeline"):
                raise ValueError("请先在第三步生成时间戳；未匹配不会阻止输出")
            if action in ("align", "complete"):
                parsed = AlignmentOptions.model_validate(payload or {})
                if any(
                    v is not None and v > p["media"]["duration"]
                    for v in (parsed.vocal_start, parsed.vocal_end)
                ):
                    raise ValueError("演唱区间必须在视频内")
                payload = parsed.model_dump()
            if (
                action in ("segment", "complete", "export")
                and not p["workflow"]["steps"][2]["complete"]
            ):
                raise ValueError("请先执行第三步完整对齐流程，再编辑或导出时间戳")
            if action == "search":
                if not p["song"].strip():
                    raise ValueError(
                        "未导入歌词时，请填写歌曲名后查询；也可直接导入 TXT/LRC"
                    )
            self.update(pid, busy=True, stage="queued", error=None, task=action)
            self.pool.submit(self._job, pid, action, payload or {})
        return self.get(pid)

    def _job(self, pid, action, payload):
        try:
            self._execute(pid, action, payload)
        except Exception as e:
            self.event(pid, "failed", str(e))
            self.update(pid, error=str(e))
        finally:
            self.update(pid, busy=False)

    def _execute(self, pid, action, payload):
        execute(self, pid, action, payload)
