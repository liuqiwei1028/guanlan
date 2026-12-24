"""Shared rolling archive for the Sina 7x24 feed. All timestamps are Beijing time."""
from contextlib import closing
from datetime import date, datetime, timedelta
import logging
import random
import re
import sqlite3
import time

import feeds


def period():
    today = datetime.now(feeds.CN).date()
    try:
        floor = today.replace(year=today.year-3)
    except ValueError:  # Feb 29
        floor = date(today.year-3, 3, 1)
    return str(floor), str(today)


def grams(text):
    # Single characters and overlapping pairs work for unsegmented Chinese text.
    for word in re.findall(r"[a-z0-9\u3400-\u9fff]+", text.lower()):
        yield from word
        for i in range(len(word)-1):
            yield word[i:i+2]


def connect(path):
    db = sqlite3.connect(path, timeout=8)
    db.row_factory = sqlite3.Row
    db.create_function("tokens", 1, lambda s: " ".join(set(grams(s))))
    return db


def initialize(path):
    with closing(connect(path)) as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS news(
          id INTEGER PRIMARY KEY, stamp TEXT NOT NULL, title TEXT NOT NULL, summary TEXT NOT NULL,
          category TEXT NOT NULL, important INTEGER NOT NULL, url TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS news_time ON news(stamp,id);
        CREATE TABLE IF NOT EXISTS gaps(cursor INTEGER PRIMARY KEY, stop INTEGER NOT NULL);
        """)
        if db.execute("SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0]:
            db.executescript("""
            CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(words,content='',detail=none,columnsize=0);
            CREATE TRIGGER IF NOT EXISTS news_add AFTER INSERT ON news BEGIN
              INSERT INTO terms(rowid,words) VALUES(new.id,tokens(new.title||' '||new.summary));
            END;
            CREATE TRIGGER IF NOT EXISTS news_drop AFTER DELETE ON news BEGIN
              INSERT INTO terms(terms,rowid,words) VALUES('delete',old.id,tokens(old.title||' '||old.summary));
            END;
            CREATE TRIGGER IF NOT EXISTS news_edit AFTER UPDATE OF title,summary ON news
            WHEN old.title<>new.title OR old.summary<>new.summary BEGIN
              INSERT INTO terms(terms,rowid,words) VALUES('delete',old.id,tokens(old.title||' '||old.summary));
              INSERT INTO terms(rowid,words) VALUES(new.id,tokens(new.title||' '||new.summary));
            END;
            """)


def store(db, items, gap=None):
    floor, today = period()
    rows = []
    for a in items:
        stamp = a["time"]
        if not floor <= stamp[:10] <= today:
            continue
        rows.append((int(a["id"].removeprefix("sina-")), stamp, a["title"], a["summary"],
                     a["category"], int(a["important"]), a["url"]))
    with db:
        if gap is None:
            db.execute("DELETE FROM news WHERE stamp < ?", (floor,))
            last = db.execute("SELECT max(id) FROM news").fetchone()[0] or 0
            # Also catch up after downtime longer than a full feed page.
            if rows and min(r[0] for r in rows) > last:
                db.execute("INSERT OR IGNORE INTO gaps VALUES(?,?)", (min(r[0] for r in rows), last))
        else:
            cursor, stop = gap
            older = [r[0] for r in rows if stop < r[0] < cursor]
            if items and not older and all(a["time"][:10] >= floor and
                                           int(a["id"][5:]) >= cursor for a in items):
                raise ValueError("Feed cursor did not advance")
            db.execute("DELETE FROM gaps WHERE cursor=?", (cursor,))
            if older and min(r[0] for r in rows) > stop and all(a["time"][:10] >= floor for a in items):
                db.execute("INSERT OR IGNORE INTO gaps VALUES(?,?)", (min(older), stop))
        db.executemany("""
            INSERT INTO news VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            stamp=excluded.stamp,title=excluded.title,summary=excluded.summary,
            category=excluded.category,important=excluded.important,url=excluded.url
            WHERE (stamp,title,summary,category,important,url) <>
                  (excluded.stamp,excluded.title,excluded.summary,excluded.category,excluded.important,excluded.url)
        """, rows)


def collect(path):
    """One writer, small resumable batches. Never fetch history in a user request."""
    initialize(path)
    live_due = history_due = 0
    backoff = 15
    with closing(connect(path)) as db:
        while True:
            if time.monotonic() >= live_due:
                try:
                    store(db, feeds._job("sina", 10, feeds._sina_news).result(timeout=10))
                except Exception:
                    logging.warning("News refresh failed", exc_info=True)
                    with db:
                        db.execute("DELETE FROM news WHERE stamp < ?", (period()[0],))
                live_due = time.monotonic()+40
            if time.monotonic() >= history_due:
                gap = db.execute("SELECT cursor,stop FROM gaps ORDER BY cursor DESC LIMIT 1").fetchone()
                if gap:
                    try:
                        items = feeds._sina_news(before=gap[0])
                        if not items:
                            raise ValueError("Empty archive page")
                        store(db, items, gap)
                        backoff = 15
                        history_due = time.monotonic()+random.uniform(4, 6)
                    except Exception:
                        logging.warning("News history delayed", exc_info=True)
                        history_due = time.monotonic()+backoff
                        backoff = min(backoff*2, 1800)
                else:
                    history_due = live_due
            time.sleep(max(1, min(history_due, live_due)-time.monotonic()))


def search(path, data):
    floor, today = period()
    start, end = data.get("start") or floor, data.get("end") or today
    if any(not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", day) for day in (start,end)):
        raise ValueError("日期格式无效")
    try:
        through = str(date.fromisoformat(end)+timedelta(days=1))
        date.fromisoformat(start)
    except (ValueError, OverflowError):
        raise ValueError("日期无效") from None
    if not floor <= start <= end <= today:
        raise ValueError("日期须在最近三年内，开始日期不能晚于结束日期")
    query = data.get("keyword", "")
    if not isinstance(query, str) or len(query) > 100 or len(query.split()) > 8:
        raise ValueError("最多输入 8 个关键词，共 100 个字符")
    category = data.get("category", "全部")
    if category not in ("全部", "国内", "国际"):
        raise ValueError("快讯类别无效")
    filters, params = ["stamp>=?", "stamp<?"], [start, through]
    if category != "全部":
        filters.append("category=?")
        params.append(category)
    if data.get("important"):
        filters.append("important=1")
    cursor = data.get("before")
    if cursor:
        if not isinstance(cursor, str) or not re.fullmatch(r"[0-9-]{10} [0-9:]{8}/[0-9]{1,16}", cursor):
            raise ValueError("翻页参数无效")
        filters.append("(stamp,id)<(?,?)")
        params.extend(cursor.split("/"))
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        source = "news"
        keys = set(grams(query))
        if keys and db.execute("SELECT 1 FROM sqlite_master WHERE name='terms'").fetchone():
            source = "terms CROSS JOIN news ON news.id=terms.rowid"
            filters.append("terms MATCH ?")
            params.append(" AND ".join('"'+g+'"' for g in sorted(keys, key=lambda g:(-len(g),g))[:12]))
        for word in query.lower().split():
            filters.append("(instr(lower(title),?) OR instr(lower(summary),?))")
            params.extend((word, word))
        rows = db.execute("SELECT news.* FROM "+source+" WHERE "+" AND ".join(filters)+
                          " ORDER BY stamp DESC,id DESC LIMIT 51", params).fetchall()
        first = db.execute("SELECT stamp FROM news WHERE stamp>=? ORDER BY stamp LIMIT 1", (floor,)).fetchone()
        pending = bool(db.execute("SELECT 1 FROM gaps LIMIT 1").fetchone())
    items = [dict(id="sina-"+str(r["id"]), title=r["title"], summary=r["summary"], time=r["stamp"],
                  source="新浪财经", category=r["category"], important=bool(r["important"]), url=r["url"])
             for r in rows[:50]]
    return dict(items=items, floor=floor, today=today, earliest=first[0] if first else None,
                pending=pending, before=f"{rows[49]['stamp']}/{rows[49]['id']}" if len(rows)>50 else None)
