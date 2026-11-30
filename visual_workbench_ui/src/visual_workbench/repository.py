from __future__ import annotations

import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, Iterator, Optional

from .database import OPEN_TASK_ORDER, connect
from .models import PRIORITY_ORDER, FileRecord, MonthlyEvaluation, Task, Todo


def _escape_like(text: str) -> str:
    """转义 SQLite LIKE 模式中的反斜杠、百分号和下划线，确保路径前缀做字面量匹配。"""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _task_sort_key(task: Task) -> tuple:
    """进行中在前：按优先级、截止日期（空值排后）、创建时间倒序；已完成按完成时间倒序。"""
    if task.is_completed:
        return (1, -(task.completed_at or task.created_at).toordinal(), -(task.id or 0))
    due = task.due_date.toordinal() if task.due_date else 999999
    return (0, PRIORITY_ORDER.get(task.priority, 1), due, -task.created_at.toordinal(), -(task.id or 0))


class Repository:
    def __init__(self, database: Path):
        self.database = Path(database)
        self._local = threading.local()
        # 记录所有线程打开过的连接（id(conn) -> conn）。线程本地连接能省掉
        # WAL 每次关连接触发的 checkpoint 开销，但退出时只关当前线程的那一个
        # 会让 QThreadPool 里存活的线程继续占着 sqlite 文件（Windows 下文件
        # 删不掉 / 备份失败），所以 close() 要把它们全部关掉。
        self._connections: dict[int, sqlite3.Connection] = {}
        self._connections_lock = threading.Lock()
        self._generation = 0
        # 首次连接即建表/迁移（之后 connect() 会跳过，见 database.py）
        with self._connection():
            pass

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """取连接：每个线程复用同一个，用完不关（只提交/回滚事务）。"""
        gen = self._generation
        db = getattr(self._local, "db", None)
        if db is None or getattr(self._local, "gen", -1) != gen:
            db = connect(self.database)
            self._local.db = db
            self._local.gen = gen
            with self._connections_lock:
                self._connections[id(db)] = db
        try:
            with db:  # 事务：正常退出 commit，抛异常则 rollback
                yield db
        except sqlite3.Error:
            # 连接本身坏了（磁盘拔了、库文件被换掉）就丢掉，下次重新建
            self._discard()
            raise

    def _discard(self) -> None:
        """丢弃当前线程的连接（出错恢复用）。"""
        db = getattr(self._local, "db", None)
        if db is not None:
            try:
                db.close()
            except sqlite3.Error:
                pass
            self._local.db = None
            self._local.gen = -1
            with self._connections_lock:
                self._connections.pop(id(db), None)

    def close(self) -> None:
        """退出收尾：关闭所有线程的连接，释放数据库文件句柄。"""
        with self._connections_lock:
            self._generation += 1
            connections = list(self._connections.values())
            self._connections.clear()
        self._local.db = None
        self._local.gen = -1
        for db in connections:
            try:
                db.close()
            except sqlite3.Error:
                pass

    def set_root_directory(self, path: Path | str) -> None:
        resolved = str(Path(path).expanduser().resolve())
        with self._connection() as db:
            db.execute(
                "INSERT INTO settings(key, value) VALUES('root_directory', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (resolved,),
            )
            prefix = resolved if resolved.endswith(("\\", "/")) else resolved + os.sep
            escaped = _escape_like(prefix)
            # Files from a previously selected library stay in the database
            # for cache/history purposes, but no longer belong to the active
            # library and must not leak into counts or lists.
            db.execute(
                "UPDATE files SET is_available=0 "
                "WHERE absolute_path != ? AND absolute_path NOT LIKE ? ESCAPE '\\'",
                (resolved, escaped + "%"),
            )

    def get_root_directory(self) -> Optional[str]:
        with self._connection() as db:
            row = db.execute("SELECT value FROM settings WHERE key='root_directory'").fetchone()
        return row["value"] if row else None

    def set_archive_dest(self, path: Optional[str]) -> None:
        """归档目标位置（设置页可改）。传 None 或空串表示恢复默认。"""
        self.set_setting("archive_dest", "" if path is None else str(path).strip())

    def get_archive_dest(self) -> Optional[str]:
        value = self.get_setting("archive_dest", "").strip()
        return value or None

    def set_window_backdrop(self, enabled: bool) -> None:
        """窗口磨砂背景开关（设置页可改）。"""
        self.set_setting("window_backdrop", "1" if enabled else "0")

    def get_window_backdrop(self) -> bool:
        return self.get_setting("window_backdrop", "0") == "1"

    def set_setting(self, key: str, value: str) -> None:
        """通用设置写入（产品库来源、视图密度这类界面偏好用）。"""
        with self._connection() as db:
            db.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connection() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        value = (row["value"] if row else "") or ""
        return value or default

    def migrate_library_root(self, root: Path | str) -> bool:
        """一次性迁移：仅当本机确实存在默认设计盘（或已有旧库需要切到有效 root）时自动设置。"""
        with self._connection() as db:
            row = db.execute(
                "SELECT value FROM settings WHERE key='library_root_migrated'"
            ).fetchone()
            if row and row["value"] == "1":
                return False
            db.execute(
                "INSERT INTO settings(key, value) VALUES('library_root_migrated', '1') "
                "ON CONFLICT(key) DO UPDATE SET value = '1'",
            )
            target = Path(root)
            try:
                resolved_path = target.resolve()
                is_drive_root = resolved_path.parent == resolved_path
                has_author_marker = (resolved_path / "劲牌产品PNG").exists()
                if not resolved_path.exists() or (is_drive_root and not has_author_marker):
                    return False
                resolved = str(resolved_path)
            except OSError:
                return False
            db.execute(
                "INSERT INTO settings(key, value) VALUES('root_directory', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (resolved,),
            )
            sep_prefix = resolved if resolved.endswith(("\\", "/")) else resolved + os.sep
            escaped_prefix = _escape_like(sep_prefix)
            db.execute(
                "UPDATE files SET is_available=0 WHERE absolute_path NOT LIKE ? ESCAPE '\\'",
                (escaped_prefix + "%",),
            )
        return True

    def upsert_file(self, file: FileRecord) -> int:
        """单个文件入库。"""
        ids = self.upsert_files([file])
        return ids[0] if ids else 0

    def get_file_snapshot(self) -> dict[str, tuple[int | None, int, float, bool, str | None, str]]:
        """全量快照，含 relative_path 以识别素材根目录变化。"""
        with self._connection() as db:
            rows = db.execute(
                "SELECT absolute_path, id, size_bytes, modified_at, is_available, content_hash, relative_path "
                "FROM files"
            ).fetchall()
        return {
            row["absolute_path"]: (
                row["id"], row["size_bytes"], row["modified_at"],
                bool(row["is_available"]), row["content_hash"], row["relative_path"],
            )
            for row in rows
        }

    def update_hashes(self, pairs: list[tuple[int, str]]) -> None:
        """回填内容签名（老库升级后，未变化的文件也要补算一次）。"""
        if not pairs:
            return
        with self._connection() as db:
            db.executemany("UPDATE files SET content_hash=? WHERE id=?", [(h, i) for i, h in pairs])

    def find_duplicate_files(self, limit: int | None = None) -> list[FileRecord]:
        """返回「内容签名相同」的素材，按签名聚在一起（同组内按文件名排序）。"""
        query = """
            SELECT * FROM files
            WHERE is_available = 1 AND content_hash IS NOT NULL AND content_hash IN (
                SELECT content_hash FROM files
                WHERE is_available = 1 AND content_hash IS NOT NULL
                GROUP BY content_hash HAVING COUNT(*) > 1
            )
            ORDER BY content_hash, file_name COLLATE NOCASE
        """
        params: list[object] = []
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        with self._connection() as db:
            rows = db.execute(query, params).fetchall()
        return [self._file_from_row(row) for row in rows]

    def count_duplicate_groups(self) -> tuple[int, int]:
        """返回（重复组数, 多余副本数）。"""
        with self._connection() as db:
            row = db.execute(
                """SELECT COUNT(*) AS groups, COALESCE(SUM(n), 0) AS total FROM (
                       SELECT COUNT(*) AS n FROM files
                       WHERE is_available = 1 AND content_hash IS NOT NULL
                       GROUP BY content_hash HAVING COUNT(*) > 1
                   )"""
            ).fetchone()
        groups = int(row["groups"] or 0)
        return groups, max(0, int(row["total"] or 0) - groups)

    def upsert_files(self, files: Iterable[FileRecord]) -> list[int]:
        """批量 upsert（新增/修改的文件）：单条原子 SQL + RETURNING id，避免 3N 往返。"""
        items = list(files)
        if not items:
            return []
        ids: list[int] = []
        sql = """INSERT INTO files(
                absolute_path, relative_path, file_name, extension, category,
                size_bytes, modified_at, preview_path, preview_status,
                last_scanned_at, is_available, content_hash
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(absolute_path) DO UPDATE SET
                relative_path=excluded.relative_path,
                file_name=excluded.file_name,
                extension=excluded.extension,
                category=excluded.category,
                size_bytes=excluded.size_bytes,
                modified_at=excluded.modified_at,
                preview_path=CASE
                    WHEN excluded.preview_path IS NOT NULL THEN excluded.preview_path
                    WHEN files.size_bytes != excluded.size_bytes OR files.modified_at != excluded.modified_at THEN NULL
                    ELSE files.preview_path
                END,
                preview_status=CASE
                    WHEN excluded.preview_path IS NOT NULL THEN excluded.preview_status
                    WHEN files.size_bytes != excluded.size_bytes OR files.modified_at != excluded.modified_at THEN 'pending'
                    ELSE files.preview_status
                END,
                last_scanned_at=excluded.last_scanned_at,
                is_available=excluded.is_available,
                content_hash=excluded.content_hash
            RETURNING id"""
        with self._connection() as db:
            for file in items:
                row = db.execute(
                    sql,
                    (
                        file.absolute_path,
                        file.relative_path,
                        file.file_name,
                        file.extension,
                        file.category,
                        file.size_bytes,
                        file.modified_at,
                        file.preview_path,
                        file.preview_status,
                        file.last_scanned_at,
                        int(file.is_available),
                        file.content_hash,
                    ),
                ).fetchone()
                ids.append(int(row["id"]))
        return ids

    def touch_seen_paths(self, paths: list[str], scan_time: float) -> None:
        """本次扫描中「未变化、被跳过」的文件：只刷新 last_scanned_at。"""
        if not paths:
            return
        with self._connection() as db:
            for index in range(0, len(paths), 500):
                batch = paths[index : index + 500]
                placeholders = ",".join("?" * len(batch))
                db.execute(
                    f"UPDATE files SET last_scanned_at=? WHERE absolute_path IN ({placeholders})",
                    [scan_time, *batch],
                )

    def update_preview(self, file_id: int, preview_path: Optional[str], status: str) -> None:
        with self._connection() as db:
            db.execute(
                "UPDATE files SET preview_path=?, preview_status=? WHERE id=?",
                (preview_path, status, file_id),
            )

    @staticmethod
    def _file_from_row(row: sqlite3.Row) -> FileRecord:
        return FileRecord(
            id=row["id"],
            absolute_path=row["absolute_path"],
            relative_path=row["relative_path"],
            file_name=row["file_name"],
            extension=row["extension"],
            category=row["category"],
            size_bytes=row["size_bytes"],
            modified_at=row["modified_at"],
            preview_path=row["preview_path"],
            preview_status=row["preview_status"],
            last_scanned_at=row["last_scanned_at"],
            is_available=bool(row["is_available"]),
            content_hash=row["content_hash"] if "content_hash" in row.keys() else None,
        )

    def get_file(self, file_id: int) -> Optional[FileRecord]:
        with self._connection() as db:
            row = db.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        return self._file_from_row(row) if row else None

    def list_files(self, category: Optional[str] = None, limit: Optional[int] = None) -> list[FileRecord]:
        query = "SELECT * FROM files WHERE is_available=1"
        params: list[object] = []
        if category and category != "all":
            if category == "recent":
                query += " AND modified_at >= ?"
                params.append(time.time() - 30 * 86400)
            elif category == "unclassified":
                query += " AND category='other'"
            else:
                query += " AND category=?"
                params.append(category)
        query += " ORDER BY modified_at DESC, file_name COLLATE NOCASE"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        with self._connection() as db:
            rows = db.execute(query, params).fetchall()
        return [self._file_from_row(row) for row in rows]

    def search_files(
        self, text: str, category: Optional[str] = None, limit: Optional[int] = None
    ) -> list[FileRecord]:
        text = text.strip()
        if not text:
            return self.list_files(category, limit=limit)
        escaped = _escape_like(text)
        query = """SELECT * FROM files WHERE is_available=1 AND
            (file_name LIKE ? ESCAPE '\\' OR relative_path LIKE ? ESCAPE '\\' OR extension LIKE ? ESCAPE '\\')"""
        like = f"%{escaped}%"
        params: list[object] = [like, like, like]
        if category and category != "all":
            if category == "recent":
                query += " AND modified_at >= ?"
                params.append(time.time() - 30 * 86400)
            else:
                query += " AND category=?"
                params.append("other" if category == "unclassified" else category)
        query += " ORDER BY modified_at DESC, file_name COLLATE NOCASE"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        with self._connection() as db:
            rows = db.execute(query, params).fetchall()
        return [self._file_from_row(row) for row in rows]

    def mark_unavailable_not_seen(self, root: Path, scan_time: float) -> None:
        resolved = str(Path(root).resolve())
        prefix = resolved if resolved.endswith(("\\", "/")) else resolved + os.sep
        escaped_prefix = _escape_like(prefix)
        with self._connection() as db:
            db.execute(
                "UPDATE files SET is_available=0 WHERE absolute_path LIKE ? ESCAPE '\\' AND last_scanned_at < ?",
                (escaped_prefix + "%", scan_time),
            )

    def clear_screenshot_entries(self) -> None:
        """把文件名含'屏幕截图/screenshot/截图'的记录标记为不可用，不再显示在文件库。"""
        with self._connection() as db:
            db.execute(
                "UPDATE files SET is_available=0 WHERE file_name LIKE '%屏幕截图%' "
                "OR file_name LIKE '%screenshot%' OR file_name LIKE '%截图%'"
            )

    def create_task(
        self,
        text: str,
        created_at: Optional[date] = None,
        priority: str = "medium",
        due_date: Optional[date] = None,
    ) -> int:
        created_at = created_at or date.today()
        if priority not in ("high", "medium", "low"):
            priority = "medium"
        with self._connection() as db:
            task_id = db.execute(
                "UPDATE settings SET value=MAX(CAST(value AS INTEGER), "
                "(SELECT COALESCE(MAX(id), 0) FROM tasks)) + 1 "
                "WHERE key='last_task_id' RETURNING CAST(value AS INTEGER)"
            ).fetchone()[0]
            db.execute(
                "INSERT INTO tasks(id, text, created_at, priority, due_date) VALUES(?, ?, ?, ?, ?)",
                (task_id, text.strip(), created_at.isoformat(), priority, due_date.isoformat() if due_date else None),
            )
        return task_id

    def get_task(self, task_id: int) -> Task | None:
        with self._connection() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return self._task_from_row(row) if row is not None else None

    def delete_task(self, task_id: int) -> None:
        with self._connection() as db:
            db.execute("DELETE FROM task_files WHERE task_id=?", (task_id,))
            db.execute("DELETE FROM tasks WHERE id=?", (task_id,))

    def update_task_text(self, task_id: int, text: str) -> None:
        text = text.strip()
        if not text:
            return
        with self._connection() as db:
            db.execute("UPDATE tasks SET text=? WHERE id=?", (text, task_id))

    def update_task_priority(self, task_id: int, priority: str) -> None:
        if priority not in ("high", "medium", "low"):
            return
        with self._connection() as db:
            db.execute("UPDATE tasks SET priority=? WHERE id=?", (priority, task_id))

    def apply_task_change(
        self, expected: Task | None, target: Task | None, file_ids: tuple[int, ...] = (),
    ) -> tuple[int, ...] | None:
        """Apply one task edit atomically. None signals a conflicting edit.

        A deletion returns its file links so the inverse operation can restore them.
        Updates compare only the affected fields, preserving edits made elsewhere.
        """
        task = expected if expected is not None else target
        if task is None or task.id is None or (target is not None and target.id != task.id):
            raise ValueError("工单变更需要同一条记录的 ID")
        task_id = task.id
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            current = self._task_from_row(row) if row is not None else None
            if target is None:
                if current != expected:
                    return None
                links = db.execute("SELECT file_id FROM task_files WHERE task_id=?", (task_id,))
                file_ids = tuple(link[0] for link in links)
                db.execute("DELETE FROM task_files WHERE task_id=?", (task_id,))
                db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
                return file_ids

            values = {
                "text": target.text, "created_at": target.created_at.isoformat(),
                "completed_at": target.completed_at.isoformat() if target.completed_at else None,
                "is_completed": int(target.is_completed), "priority": target.priority,
                "due_date": target.due_date.isoformat() if target.due_date else None,
            }
            if expected is None:
                if current is not None:
                    return None
                db.execute(
                    "INSERT INTO tasks(id, text, created_at, completed_at, is_completed, priority, due_date) "
                    "VALUES(:id, :text, :created_at, :completed_at, :is_completed, :priority, :due_date)",
                    dict(values, id=task_id),
                )
                db.executemany(
                    "INSERT INTO task_files(task_id, file_id) SELECT ?, id FROM files WHERE id=?",
                    ((task_id, file_id) for file_id in file_ids),
                )
            else:
                changed = [name for name in values if getattr(expected, name) != getattr(target, name)]
                if current is None or any(getattr(current, name) != getattr(expected, name) for name in changed):
                    return None
                if changed:
                    fields = ", ".join(f"{name}=:{name}" for name in changed)
                    db.execute(f"UPDATE tasks SET {fields} WHERE id=:id", dict(values, id=task_id))
        return file_ids

    @staticmethod
    def _task_from_row(row: sqlite3.Row) -> Task:
        keys = row.keys()
        return Task(
            id=row["id"],
            text=row["text"],
            created_at=date.fromisoformat(row["created_at"]),
            completed_at=date.fromisoformat(row["completed_at"]) if row["completed_at"] else None,
            is_completed=bool(row["is_completed"]),
            priority=row["priority"] if "priority" in keys else "medium",
            due_date=date.fromisoformat(row["due_date"]) if "due_date" in keys and row["due_date"] else None,
        )

    def list_tasks(self, include_completed: bool = True) -> list[Task]:
        query = "SELECT * FROM tasks"
        if not include_completed:
            query += " WHERE is_completed=0"
        with self._connection() as db:
            rows = db.execute(query).fetchall()
        tasks = [self._task_from_row(row) for row in rows]
        return sorted(tasks, key=_task_sort_key)

    def home_task_summary(self) -> tuple[int, list[Task]]:
        """Read the badge total and eight visible rows in the same SQLite snapshot."""
        with self._connection() as db:
            rows = db.execute(
                "SELECT tasks.*, (SELECT COUNT(*) FROM tasks WHERE is_completed=0) AS total "
                f"FROM tasks WHERE is_completed=0 ORDER BY {OPEN_TASK_ORDER} LIMIT 8"
            ).fetchall()
        return (rows[0]["total"] if rows else 0), [self._task_from_row(row) for row in rows]

    def navigation_counts(self, day: date) -> tuple[int, int]:
        """Return badge totals without loading or sorting task and schedule rows."""
        with self._connection() as db:
            row = db.execute(
                "SELECT (SELECT COUNT(*) FROM tasks WHERE is_completed=0), "
                "(SELECT COUNT(*) FROM todos WHERE todo_date=? AND is_done=0)",
                (day.isoformat(),),
            ).fetchone()
        return row[0], row[1]

    def count_tasks_created_between(self, start: date, end: date) -> int:
        with self._connection() as db:
            row = db.execute(
                "SELECT COUNT(*) AS n FROM tasks WHERE created_at BETWEEN ? AND ?",
                (start.isoformat(), end.isoformat()),
            ).fetchone()
        return int(row["n"])

    def completed_counts_by_week(self, anchor: date, weeks: int = 12) -> list[tuple[date, int]]:
        """最近 weeks 周（含 anchor 所在那周，周一起算）每周完成任务数，时间从早到晚。"""
        anchor_start = anchor - timedelta(days=anchor.weekday())
        starts = [anchor_start - timedelta(days=7 * offset)
                  for offset in range(weeks - 1, -1, -1)]
        counts = {start: 0 for start in starts}
        with self._connection() as db:
            rows = db.execute(
                "SELECT completed_at FROM tasks WHERE is_completed = 1 "
                "AND completed_at IS NOT NULL AND completed_at >= ? AND completed_at <= ?",
                (starts[0].isoformat(), (starts[-1] + timedelta(days=6)).isoformat()),
            ).fetchall()
        for row in rows:
            try:
                day = date.fromisoformat(row["completed_at"])
            except (TypeError, ValueError):
                continue
            week_start = day - timedelta(days=day.weekday())
            if week_start in counts:
                counts[week_start] += 1
        return [(start, counts[start]) for start in starts]

    def get_dashboard_stats(self, now=None) -> dict[str, int]:
        """首页概览统计：利用分类、更新时间索引统计素材总量与本月产出。"""
        from datetime import datetime as _dt
        now = now or _dt.now()
        month_start = _dt(now.year, now.month, 1).timestamp()
        today_iso = now.date().isoformat()
        with self._connection() as db:
            row = db.execute(
                """SELECT
                    (SELECT COUNT(*) FROM files WHERE is_available=1) AS total,
                    (SELECT COUNT(*) FROM files WHERE is_available=1 AND category='psd') AS psd,
                    (SELECT COUNT(*) FROM files WHERE is_available=1 AND category='image') AS image,
                    (SELECT COUNT(*) FROM files WHERE is_available=1 AND category='image'
                     AND modified_at >= ?) AS month_images,
                    (SELECT COUNT(*) FROM files WHERE is_available=1 AND modified_at >= ?) AS month_all""",
                (month_start, month_start),
            ).fetchone()
            done_today = db.execute(
                "SELECT COUNT(*) AS n FROM tasks WHERE is_completed=1 AND completed_at=?",
                (today_iso,),
            ).fetchone()["n"]
        return {
            "total": int(row["total"] or 0),
            "psd": int(row["psd"] or 0),
            "image": int(row["image"] or 0),
            "month_images": int(row["month_images"] or 0),
            "month_all": int(row["month_all"] or 0),
            "done_today": int(done_today or 0),
        }

    def count_files_by_category(self) -> dict[str, int]:
        with self._connection() as db:
            rows = db.execute(
                "SELECT category, COUNT(*) AS n FROM files WHERE is_available=1 GROUP BY category"
            ).fetchall()
        return {row["category"]: int(row["n"]) for row in rows}

    def complete_task(self, task_id: int, completed_at: Optional[date] = None) -> None:
        completed_at = completed_at or date.today()
        with self._connection() as db:
            db.execute(
                "UPDATE tasks SET is_completed=1, completed_at=? WHERE id=?",
                (completed_at.isoformat(), task_id),
            )

    def reopen_task(self, task_id: int) -> None:
        with self._connection() as db:
            db.execute("UPDATE tasks SET is_completed=0, completed_at=NULL WHERE id=?", (task_id,))

    def get_completed_tasks(self, start: date, end: date) -> list[Task]:
        with self._connection() as db:
            rows = db.execute(
                "SELECT * FROM tasks WHERE is_completed=1 AND completed_at BETWEEN ? AND "
                "? ORDER BY completed_at, id",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
        return [self._task_from_row(row) for row in rows]

    def save_monthly_evaluation(self, item: MonthlyEvaluation) -> None:
        with self._connection() as db:
            db.execute(
                """INSERT INTO monthly_evaluations(month, summary_text, evaluation, score, weight)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(month) DO UPDATE SET
                    summary_text=excluded.summary_text,
                    evaluation=CASE WHEN excluded.evaluation != '' THEN excluded.evaluation ELSE monthly_evaluations.evaluation END,
                    score=COALESCE(excluded.score, monthly_evaluations.score),
                    weight=COALESCE(excluded.weight, monthly_evaluations.weight)""",
                (item.month, item.summary_text, item.evaluation, item.score, item.weight),
            )

    def get_monthly_evaluation(self, month: str) -> MonthlyEvaluation:
        with self._connection() as db:
            row = db.execute("SELECT * FROM monthly_evaluations WHERE month=?", (month,)).fetchone()
        if not row:
            return MonthlyEvaluation(month=month)
        return MonthlyEvaluation(
            id=row["id"], month=row["month"], summary_text=row["summary_text"],
            evaluation=row["evaluation"], score=row["score"], weight=row["weight"],
        )

    def save_weekly_report(self, week_start: date, content: str) -> None:
        """保存某周（以周一起始）的周清文本，重复保存覆盖。"""
        with self._connection() as db:
            db.execute(
                """INSERT INTO weekly_reports(week_start, content, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(week_start) DO UPDATE SET
                    content=excluded.content,
                    updated_at=excluded.updated_at""",
                (week_start.isoformat(), content, date.today().isoformat()),
            )

    def get_weekly_report(self, week_start: date) -> Optional[str]:
        """读取某周已保存的周清文本，未保存返回 None。"""
        with self._connection() as db:
            row = db.execute(
                "SELECT content FROM weekly_reports WHERE week_start=?", (week_start.isoformat(),)
            ).fetchone()
        return row["content"] if row else None

    def attach_file(self, task_id: int, file_id: int) -> None:
        with self._connection() as db:
            db.execute("INSERT OR IGNORE INTO task_files(task_id, file_id) VALUES(?, ?)", (task_id, file_id))

    # ---------- 待办 / 日程 ----------

    @staticmethod
    def _todo_from_row(row: sqlite3.Row) -> Todo:
        return Todo(
            id=row["id"],
            title=row["title"],
            todo_date=date.fromisoformat(row["todo_date"]),
            remind_time=row["remind_time"],
            group_id=row["group_id"],
            is_done=bool(row["is_done"]),
            reminded=bool(row["reminded"]),
        )

    def create_todos(
        self,
        title: str,
        start_date: date,
        days: int = 1,
        remind_time: Optional[str] = None,
    ) -> int:
        """批量创建待办：从 start_date 起连续 days 天，每天一条；返回 group_id 便于整组删除。"""
        title = title.strip()
        if not title:
            return 0
        days = max(1, min(days, 90))
        with self._connection() as db:
            cursor = db.execute(
                "INSERT INTO todos(title, todo_date, remind_time) VALUES(?, ?, ?)",
                (title, start_date.isoformat(), remind_time),
            )
            group_id = int(cursor.lastrowid)
            db.execute("UPDATE todos SET group_id=? WHERE id=?", (group_id, group_id))
            if days > 1:
                db.executemany(
                    "INSERT INTO todos(title, todo_date, remind_time, group_id) VALUES(?, ?, ?, ?)",
                    [
                        (title, (start_date + timedelta(days=offset)).isoformat(), remind_time, group_id)
                        for offset in range(1, days)
                    ],
                )
        return group_id

    def list_todos(self, todo_date: date) -> list[Todo]:
        """某一天的待办，未完成在前、按提醒时间排序。"""
        with self._connection() as db:
            rows = db.execute(
                "SELECT * FROM todos WHERE todo_date=? ORDER BY is_done ASC, remind_time IS NULL, remind_time, id",
                (todo_date.isoformat(),),
            ).fetchall()
        return [self._todo_from_row(row) for row in rows]

    @staticmethod
    def _month_range(year: int, month: int) -> tuple[str, str]:
        start = f"{year:04d}-{month:02d}-01"
        end = f"{year + 1:04d}-01-01" if month == 12 else f"{year:04d}-{month + 1:02d}-01"
        return start, end

    def list_todo_dates_in_month(self, year: int, month: int) -> set[str]:
        """当月有待办的日期集合（供日历标记圆点，走 idx_todos_date 索引范围查询）。"""
        start, end = self._month_range(year, month)
        with self._connection() as db:
            rows = db.execute(
                "SELECT DISTINCT todo_date FROM todos WHERE todo_date >= ? AND todo_date < ?",
                (start, end),
            ).fetchall()
        return {row["todo_date"] for row in rows}

    def count_todos_in_month(self, year: int, month: int) -> int:
        start, end = self._month_range(year, month)
        with self._connection() as db:
            row = db.execute(
                "SELECT COUNT(*) AS n FROM todos WHERE todo_date >= ? AND todo_date < ?",
                (start, end),
            ).fetchone()
        return int(row["n"])

    def set_todo_done(self, todo_id: int, done: bool) -> None:
        with self._connection() as db:
            db.execute("UPDATE todos SET is_done=?, reminded=0 WHERE id=?", (int(done), todo_id))

    def delete_todo(self, todo_id: int) -> None:
        with self._connection() as db:
            db.execute("DELETE FROM todos WHERE id=?", (todo_id,))

    def delete_todo_group(self, group_id: int) -> None:
        with self._connection() as db:
            db.execute("DELETE FROM todos WHERE group_id=?", (group_id,))

    def todo_group_size(self, group_id: int) -> int:
        with self._connection() as db:
            row = db.execute("SELECT COUNT(*) AS n FROM todos WHERE group_id=?", (group_id,)).fetchone()
        return int(row["n"])

    def get_due_todos(self, todo_date: date, now_time: str) -> list[Todo]:
        """当天到期且未提醒、有提醒时间且时间已到的待办（供提醒器调用）。"""
        with self._connection() as db:
            rows = db.execute(
                "SELECT * FROM todos WHERE todo_date=? AND is_done=0 AND reminded=0 "
                "AND remind_time IS NOT NULL AND remind_time <= ? ORDER BY remind_time",
                (todo_date.isoformat(), now_time),
            ).fetchall()
        return [self._todo_from_row(row) for row in rows]

    def mark_todo_reminded(self, todo_id: int) -> None:
        with self._connection() as db:
            db.execute("UPDATE todos SET reminded=1 WHERE id=?", (todo_id,))

    # ---------- 产品库 ----------

    def set_product_folder(self, folder_ref: Optional[str]) -> None:
        """手动指定产品库文件夹：传入根目录下的子文件夹名、绝对路径，或 None 恢复自动识别。"""
        self.set_setting("product_folder", folder_ref or "")

    def get_product_folder_setting(self) -> Optional[str]:
        """读取手动指定的产品库文件夹（空值/未设置返回 None = 自动识别）。"""
        return self.get_setting("product_folder", "") or None

    def find_product_folder(self, root: Path | str) -> Optional[str]:
        """返回产品库文件夹引用：手动指定的优先（根目录下子文件夹名或绝对路径）；
        未指定则自动识别根目录第一层名字含「产品」的文件夹。找不到返回 None。"""
        manual = self.get_product_folder_setting()
        if manual:
            return manual
        root = Path(root)
        if not root.exists() or not root.is_dir():
            return None
        try:
            candidates = sorted(d.name for d in root.iterdir() if d.is_dir() and "产品" in d.name)
        except OSError:
            return None
        if not candidates:
            return None
        for keyword in ("产品png", "产品图", "产品库", "产品素材"):
            lowered = keyword.lower()
            for name in candidates:
                if lowered in name.lower():
                    return name
        return candidates[0]

    def list_files_in_folder(self, folder_ref: str, keyword: str = "") -> list[FileRecord]:
        """列出产品库文件夹下的全部可用文件，可选关键词过滤。"""
        if os.path.isabs(folder_ref):
            column = "absolute_path"
            normalized = os.path.normpath(folder_ref)
            prefix = normalized if normalized.endswith(os.sep) else normalized + os.sep
        else:
            column = "relative_path"
            normalized = os.path.normpath(folder_ref).strip(os.sep)
            prefix = normalized + os.sep
        escaped_prefix = _escape_like(prefix)
        with self._connection() as db:
            if keyword:
                escaped_kw = _escape_like(keyword)
                rows = db.execute(
                    f"SELECT * FROM files WHERE is_available=1 AND {column} LIKE ? ESCAPE '\\' "
                    "AND (file_name LIKE ? ESCAPE '\\' OR relative_path LIKE ? ESCAPE '\\') "
                    "ORDER BY modified_at DESC, id",
                    (escaped_prefix + "%", f"%{escaped_kw}%", f"%{escaped_kw}%"),
                ).fetchall()
            else:
                rows = db.execute(
                    f"SELECT * FROM files WHERE is_available=1 AND {column} LIKE ? ESCAPE '\\' "
                    "ORDER BY modified_at DESC, id",
                    (escaped_prefix + "%",),
                ).fetchall()
        return [self._file_from_row(row) for row in rows]
