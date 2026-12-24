"""Disposable Crew memory indexes. Access is always checked against the current ledger."""

# Capture corrections independently of the page of memories returned to a Bot.
# Use projection triggers so other writers using the same records table cannot
# silently leave a correction out. Replay and restore may insert a share first.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS crew_sources(
    scope TEXT NOT NULL, owner TEXT NOT NULL, mid TEXT NOT NULL,
    category INTEGER NOT NULL, recent INTEGER NOT NULL,
    PRIMARY KEY(scope,owner,mid));
CREATE INDEX IF NOT EXISTS crew_source_page ON crew_sources(scope,owner,category,recent,mid);
CREATE INDEX IF NOT EXISTS crew_source_memory ON crew_sources(mid);
CREATE TABLE IF NOT EXISTS crew_corrections(
    target TEXT NOT NULL, source TEXT NOT NULL, relation TEXT NOT NULL,
    PRIMARY KEY(target,source,relation));
CREATE INDEX IF NOT EXISTS crew_correction_source ON crew_corrections(source);
"""
_MEMORY = """
INSERT OR REPLACE INTO crew_sources
SELECT 'bot', subject_id, id,
       CASE WHEN json_type(payload,'$.lesson.kind')='text' THEN 0
            WHEN json_extract(payload,'$.source')='bot_development' THEN 2 ELSE 1 END,
       -COALESCE(created_seq,0)
FROM ({rows}) WHERE subject_id IS NOT NULL;
"""
_SHARE = """
INSERT OR REPLACE INTO crew_sources
SELECT 'organization', r.subject_id, json_extract(r.payload,'$.memory_id'),
       COALESCE(m.category,2), COALESCE(m.recent,0)
FROM ({rows}) r LEFT JOIN crew_sources m
  ON m.mid=json_extract(r.payload,'$.memory_id') AND m.scope='bot'
WHERE r.subject_id IS NOT NULL AND json_type(r.payload,'$.memory_id')='text';
"""
_EDGE = """
INSERT OR IGNORE INTO crew_corrections
SELECT j.value, r.id, '{relation}'
FROM ({rows}) r, json_each(r.payload,'$.lesson.{relation}') j WHERE j.type='text'
UNION ALL
SELECT json_extract(payload,'$.{relation}'), id, '{relation}'
FROM ({rows}) WHERE json_type(payload,'$.{relation}')='text';
"""


def _sql(table, trigger=False):
    prefix = 'NEW.' if trigger else ''
    source = '' if trigger else " FROM records WHERE collection='" + table + "'"
    rows = (f"SELECT {prefix}subject_id AS subject_id, {prefix}id AS id, {prefix}created_seq AS created_seq, "
            f"COALESCE(json_extract({prefix}body,'$.value'), {prefix}body) AS payload{source}")
    if table == 'organization_memories':
        return _SHARE.format(rows=rows)
    sql = _MEMORY.format(rows=rows)
    for relation in ('supersedes', 'contradicts'):
        sql += _EDGE.format(rows=rows, relation=relation)
    return sql


def schema(con):
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='crew_memory_v1'").fetchone():
        return
    con.executescript(f"""
    BEGIN IMMEDIATE;
    {_SCHEMA}
    {_sql('bot_memories')}
    {_sql('organization_memories')}
    CREATE TRIGGER IF NOT EXISTS crew_memory_v1 AFTER INSERT ON records WHEN NEW.collection='bot_memories'
    BEGIN
        DELETE FROM crew_corrections WHERE source=NEW.id;
        {_sql('bot_memories', True)}
        UPDATE crew_sources SET (category,recent)=(SELECT category,recent FROM crew_sources
            WHERE scope='bot' AND mid=NEW.id) WHERE scope='organization' AND mid=NEW.id AND NEW.subject_id IS NOT NULL;
    END;
    CREATE TRIGGER IF NOT EXISTS crew_share_v1 AFTER INSERT ON records WHEN NEW.collection='organization_memories'
    BEGIN
        {_sql('organization_memories', True)}
    END;
    CREATE TRIGGER IF NOT EXISTS crew_memory_delete_v1 AFTER DELETE ON records WHEN OLD.collection='bot_memories'
    BEGIN
        DELETE FROM crew_sources WHERE mid=OLD.id AND scope='bot';
        DELETE FROM crew_corrections WHERE source=OLD.id;
    END;
    CREATE TRIGGER IF NOT EXISTS crew_share_delete_v1 AFTER DELETE ON records WHEN OLD.collection='organization_memories'
    BEGIN
        DELETE FROM crew_sources WHERE scope='organization' AND owner=OLD.subject_id AND
            mid=COALESCE(json_extract(OLD.body,'$.value.memory_id'),json_extract(OLD.body,'$.memory_id'));
    END;
    COMMIT;
    """)


def page(con, bot, org, after, limit=1000):
    # Each indexed range has unique memory IDs. The union is bounded by 2*(limit+1)
    # rows regardless of project age. Deduplicate BEFORE the shared page limit.
    start = (-1, 0, '')
    if after:
        start = con.execute("SELECT category,recent,mid FROM crew_sources WHERE mid=? AND "
            "((scope='bot' AND owner=?) OR (scope='organization' AND owner=?)) LIMIT 1",
            (after, bot, org)).fetchone()
        if not start:
            from .model import Fault
            raise Fault('invalid_input', 'Restart recall with the current Bot cursor')
    query = ("SELECT category,recent,mid FROM crew_sources WHERE scope=? AND owner=? AND "
             "(category,recent,mid)>(?,?,?) ORDER BY category,recent,mid LIMIT ?")
    rows = con.execute(f"SELECT * FROM ({query}) UNION SELECT * FROM ({query}) "
        "ORDER BY category,recent,mid LIMIT ?", ('bot', bot, *start, limit+1,
        'organization', org, *start, limit+1, limit+1)).fetchall()
    return [r[2] for r in rows[:limit]], rows[limit-1][2] if len(rows) > limit else None
