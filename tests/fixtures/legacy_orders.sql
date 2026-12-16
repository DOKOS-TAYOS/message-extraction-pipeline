CREATE TABLE jobs (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt REAL NOT NULL DEFAULT 0,
    base_order INTEGER,
    base_version INTEGER,
    proposed TEXT,
    issues TEXT,
    result TEXT,
    created REAL NOT NULL,
    finished REAL
);
CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    customer TEXT NOT NULL,
    text TEXT NOT NULL,
    ts INTEGER NOT NULL,
    received REAL NOT NULL,
    job_id INTEGER REFERENCES jobs(id)
);
CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE audit (
    id INTEGER PRIMARY KEY,
    job_id INTEGER,
    order_id INTEGER,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE TABLE usage (
    id INTEGER PRIMARY KEY,
    job_id INTEGER,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    ts REAL NOT NULL
);
