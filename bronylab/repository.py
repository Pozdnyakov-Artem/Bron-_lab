"""SQLite repository. Every writer serializes checks using BEGIN IMMEDIATE."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import uuid
from .errors import LabError

SCHEMA = """
CREATE TABLE IF NOT EXISTS equipment (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, location TEXT NOT NULL,
 description TEXT NOT NULL, category TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('available','hidden'))
);
CREATE TABLE IF NOT EXISTS equipment_photos (
 equipment_id TEXT PRIMARY KEY NOT NULL REFERENCES equipment(id) ON DELETE CASCADE,
 version TEXT NOT NULL, content BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, name TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('student','teacher','admin')), password_hash TEXT,
 active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS bookings (
 id TEXT PRIMARY KEY, equipment_id TEXT NOT NULL REFERENCES equipment(id),
 user_id TEXT NOT NULL REFERENCES users(id), date TEXT NOT NULL,
 start_time TEXT NOT NULL, end_time TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status = 'confirmed'),
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 CHECK(start_time < end_time)
);
CREATE INDEX IF NOT EXISTS bookings_interval ON bookings(equipment_id,date,start_time,end_time);
CREATE TRIGGER IF NOT EXISTS bookings_no_overlap BEFORE INSERT ON bookings
WHEN EXISTS (SELECT 1 FROM bookings b WHERE b.equipment_id=NEW.equipment_id
 AND b.date=NEW.date AND b.start_time < NEW.end_time AND b.end_time > NEW.start_time)
BEGIN SELECT RAISE(ABORT,'BOOKING_CONFLICT'); END;
CREATE TRIGGER IF NOT EXISTS bookings_no_overlap_update BEFORE UPDATE ON bookings
WHEN EXISTS (SELECT 1 FROM bookings b WHERE b.id != NEW.id AND b.equipment_id=NEW.equipment_id
 AND b.date=NEW.date AND b.start_time < NEW.end_time AND b.end_time > NEW.start_time)
BEGIN SELECT RAISE(ABORT,'BOOKING_CONFLICT'); END;
"""

EQUIPMENT_VIEW = """SELECT e.*, p.version AS photo_version FROM equipment e
    LEFT JOIN equipment_photos p ON p.equipment_id=e.id"""
DEMO_ADMIN = "admin-demo"


def can_manage_equipment(actor, item):
    return actor["role"] == "admin" and (actor["id"] != DEMO_ADMIN or item["created_by"] == DEMO_ADMIN)


class Repository:
    def __init__(self, path, memory=None):
        self.path = str(path)
        self.memory = memory

    @contextmanager
    def connection(self):
        connection = None
        try:
            connection = self.memory or sqlite3.connect(self.path, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection
        except sqlite3.Error as exc:
            if connection is not None:
                connection.rollback()
            if "BOOKING_CONFLICT" in str(exc):
                raise LabError("BOOKING_CONFLICT", "Оборудование уже занято в это время", 409) from None
            raise LabError("DB_ERROR", "Ошибка SQLite; операция не сохранена", 503) from exc
        finally:
            if connection is not None and connection.in_transaction:
                connection.rollback()
            if connection is not None and self.memory is None:
                connection.close()

    def initialize(self, config):
        if self.memory is None:
            try:
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise LabError("DB_ERROR", "Невозможно создать каталог базы данных", 503) from exc
        with self.connection() as con:
            con.executescript(SCHEMA)
            con.execute("BEGIN IMMEDIATE")
            # Legacy rows came from YAML. Mark them once, preserve web-owned rows thereafter.
            for table in ("equipment", "users"):
                columns = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
                if "source" not in columns:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN source TEXT NOT NULL DEFAULT 'config'")
            if "email" not in {row[1] for row in con.execute("PRAGMA table_info(users)")}:
                con.execute("ALTER TABLE users ADD COLUMN email TEXT COLLATE NOCASE")
            equipment_columns = {row[1] for row in con.execute("PRAGMA table_info(equipment)")}
            if "managed" not in equipment_columns:
                con.execute("ALTER TABLE equipment ADD COLUMN managed INTEGER NOT NULL DEFAULT 0")
            if "created_by" not in equipment_columns:
                con.execute("ALTER TABLE equipment ADD COLUMN created_by TEXT")
            if "demo" not in equipment_columns:
                con.execute("ALTER TABLE equipment ADD COLUMN demo INTEGER NOT NULL DEFAULT 0")
            if "illustration" not in equipment_columns:
                con.execute("ALTER TABLE equipment ADD COLUMN illustration TEXT")
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users(email COLLATE NOCASE) WHERE email IS NOT NULL")
            con.execute("UPDATE equipment SET status='hidden' WHERE source='config' AND managed=0")
            for item in config["equipment"]:
                existing = con.execute("SELECT source FROM equipment WHERE id=?", (item["id"],)).fetchone()
                if existing and existing["source"] != "config":
                    raise LabError("CONFIG_INVALID", f"ID {item['id']} принадлежит карточке, созданной на сайте")
                con.execute("""INSERT INTO equipment(id,name,location,description,category,status,demo,illustration)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                name=excluded.name, location=excluded.location, description=excluded.description,
                category=excluded.category, status=excluded.status, demo=excluded.demo,
                illustration=excluded.illustration WHERE equipment.managed=0""",
                (*[item[k] for k in ("id", "name", "location", "description", "category", "status")],
                 item.get("demo", False), item.get("illustration")))
            con.execute("UPDATE users SET active=0 WHERE source='config'")
            for item in config["all_users"]:
                existing = con.execute("SELECT source FROM users WHERE id=?", (item["id"],)).fetchone()
                if existing and existing["source"] != "config":
                    raise LabError("CONFIG_INVALID", f"ID {item['id']} принадлежит зарегистрированному пользователю")
                # A password changed with set-password overrides the initial seed hash.
                con.execute("""INSERT INTO users(id,name,role,password_hash,active) VALUES(?,?,?,?,1)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name,role=excluded.role,active=1""",
                (item["id"], item["name"], item["role"], item.get("password_hash")))
            if con.execute("SELECT count(*) FROM equipment").fetchone()[0] > 30:
                raise LabError("CONFIG_INVALID", "С учётом карточек сайта каталог превышает лимит 30 предметов")
            con.commit()

    def snapshot(self, config):
        """Read-only source + in-memory clone: dry-run never touches source files."""
        clone = sqlite3.connect(":memory:")
        try:
            if Path(self.path).exists():
                uri = Path(self.path).resolve().as_uri() + "?mode=ro"
                source = sqlite3.connect(uri, uri=True, timeout=10)
                try:
                    source.backup(clone)
                finally:
                    source.close()
            repository = Repository(":memory:", clone)
            repository.initialize(config)
            return repository
        except (sqlite3.Error, LabError) as exc:
            clone.close()
            if isinstance(exc, LabError):
                raise
            raise LabError("DB_ERROR", "Невозможно прочитать базу для dry-run", 503) from exc

    def catalog(self, include_hidden=False):
        with self.connection() as con:
            return self.catalog_rows(con, include_hidden)

    @staticmethod
    def catalog_rows(con, include_hidden):
        return [dict(row) for row in con.execute(
            EQUIPMENT_VIEW + " WHERE e.status='available' OR ? ORDER BY e.name", (include_hidden,)
        )]

    def catalog_snapshot(self, date, include_hidden):
        with self.connection() as con:
            con.execute("BEGIN")
            equipment = self.catalog_rows(con, include_hidden)
            availability = {item["id"]: [] for item in equipment if item["status"] == "available"}
            rows = con.execute("""SELECT b.equipment_id,b.start_time,b.end_time FROM bookings b
                JOIN equipment e ON e.id=b.equipment_id WHERE b.date=? AND e.status='available'
                ORDER BY b.equipment_id,b.start_time""", (date,))
            for row in rows:
                availability[row["equipment_id"]].append(
                    {"start_time": row["start_time"], "end_time": row["end_time"]}
                )
            return equipment, availability

    def user(self, uid):
        with self.connection() as con:
            row = con.execute("SELECT * FROM users WHERE id=? AND active=1", (uid,)).fetchone()
            return dict(row) if row else None

    def login_user(self, identifier):
        with self.connection() as con:
            row = con.execute("SELECT * FROM users WHERE active=1 AND (id=? OR email=? COLLATE NOCASE)",
                              (identifier, identifier)).fetchone()
            return dict(row) if row else None

    def register_user(self, name, email, password_hash):
        uid = "u-" + uuid.uuid4().hex
        with self.connection() as con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT 1 FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone():
                raise LabError("EMAIL_EXISTS", "Эта почта уже зарегистрирована. Войдите в свой аккаунт", 409)
            con.execute("""INSERT INTO users(id,name,role,password_hash,active,source,email)
                VALUES(?,?,'student',?,1,'web',?)""", (uid, name, password_hash, email))
            result = dict(con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())
            con.commit()
            return result

    def add_equipment(self, actor_id, item, photo=None):
        uid = "e-" + uuid.uuid4().hex
        with self.connection() as con:
            con.execute("BEGIN IMMEDIATE")
            actor = con.execute("SELECT role FROM users WHERE id=? AND active=1", (actor_id,)).fetchone()
            if not actor or actor["role"] != "admin":
                raise LabError("PERMISSION_DENIED", "Добавлять предметы может только администратор", 403)
            if con.execute("SELECT count(*) FROM equipment").fetchone()[0] >= 30:
                raise LabError("EQUIPMENT_LIMIT", "Достигнут лимит пилота: 30 предметов, включая скрытые", 409)
            con.execute("""INSERT INTO equipment(id,name,location,description,category,status,source,created_by)
                VALUES(?,?,?,?,?,'available','web',?)""",
                (uid, item["name"], item["location"], item["description"], item["category"], actor_id))
            self.save_photo(con, uid, photo, False)
            result = dict(con.execute(EQUIPMENT_VIEW + " WHERE e.id=?", (uid,)).fetchone())
            con.commit()
            return result

    @staticmethod
    def save_photo(con, uid, photo, remove):
        if photo:
            con.execute("""INSERT INTO equipment_photos(equipment_id,version,content) VALUES(?,?,?)
                ON CONFLICT(equipment_id) DO UPDATE SET version=excluded.version, content=excluded.content""",
                (uid, *photo))
        elif remove:
            con.execute("DELETE FROM equipment_photos WHERE equipment_id=?", (uid,))

    def update_equipment(self, actor_id, uid, item, status, photo=None, remove=False):
        with self.connection() as con:
            con.execute("BEGIN IMMEDIATE")
            actor = con.execute("SELECT id,role FROM users WHERE id=? AND active=1", (actor_id,)).fetchone()
            existing = con.execute("SELECT status,created_by FROM equipment WHERE id=?", (uid,)).fetchone()
            if not existing:
                raise LabError("EQUIPMENT_NOT_FOUND", "Карточка оборудования не найдена", 404)
            if not actor or not can_manage_equipment(actor, existing):
                raise LabError("PERMISSION_DENIED", "У вас нет прав на изменение этой карточки", 403)
            con.execute("""UPDATE equipment SET name=?,location=?,description=?,category=?,status=?,managed=1
                WHERE id=?""", (item["name"], item["location"], item["description"], item["category"],
                                status or existing["status"], uid))
            self.save_photo(con, uid, photo, remove)
            result = dict(con.execute(EQUIPMENT_VIEW + " WHERE e.id=?", (uid,)).fetchone())
            con.commit()
            return result

    def equipment_photo(self, uid, user):
        with self.connection() as con:
            row = con.execute("""SELECT p.content,e.status,e.created_by FROM equipment_photos p
                JOIN equipment e ON e.id=p.equipment_id WHERE e.id=?""", (uid,)).fetchone()
            if not row or (row["status"] != "available" and not can_manage_equipment(user, row)):
                raise LabError("PHOTO_NOT_FOUND", "Фотография не найдена", 404)
            return row["content"]

    def occupancy(self, uid, date):
        with self.connection() as con:
            if not con.execute("SELECT 1 FROM equipment WHERE id=? AND status='available'", (uid,)).fetchone():
                raise LabError("EQUIPMENT_NOT_FOUND", f"Прибор {uid} не найден в каталоге", 404)
            return [dict(row) for row in con.execute(
                "SELECT start_time,end_time FROM bookings WHERE equipment_id=? AND date=? ORDER BY start_time", (uid, date))]

    def occupancy_range(self, uid, start, end):
        days = {}
        with self.connection() as con:
            rows = con.execute(
                """SELECT date,start_time,end_time FROM bookings
                   WHERE equipment_id=? AND date BETWEEN ? AND ? ORDER BY date,start_time""",
                (uid, start, end),
            )
            for row in rows:
                days.setdefault(row["date"], []).append(
                    {"start_time": row["start_time"], "end_time": row["end_time"]}
                )
        return days

    def mine(self, uid):
        with self.connection() as con:
            return [dict(row) for row in con.execute("""SELECT b.*, e.name, e.location, e.category
                FROM bookings b JOIN equipment e ON e.id=b.equipment_id
                WHERE user_id=? ORDER BY date DESC,start_time DESC LIMIT 500""", (uid,))]

    def set_password(self, uid, password_hash):
        with self.connection() as con:
            result = con.execute("UPDATE users SET password_hash=? WHERE id=? AND active=1", (password_hash, uid))
            if result.rowcount == 0:
                raise LabError("PERMISSION_DENIED", "Пользователь не внесён в конфигурацию", 403)
            con.commit()
