const { DatabaseSync } = require('node:sqlite');
const path = require('path');

const db = new DatabaseSync(path.join(__dirname, 'trading.db'));

db.exec('PRAGMA journal_mode = WAL');
db.exec('PRAGMA foreign_keys = ON');

db.exec(`
  CREATE TABLE IF NOT EXISTS bots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    symbol TEXT NOT NULL,
    exchange TEXT NOT NULL DEFAULT 'binance',
    grid_type TEXT NOT NULL DEFAULT 'long',
    grid_step REAL NOT NULL DEFAULT 0.3,
    grid_levels INTEGER NOT NULL DEFAULT 30,
    investment REAL NOT NULL DEFAULT 10,
    take_profit REAL DEFAULT 100,
    stop_loss_enabled INTEGER DEFAULT 1,
    trailing_stop_enabled INTEGER DEFAULT 1,
    stop_trigger_enabled INTEGER DEFAULT 0,
    pump_protection_enabled INTEGER DEFAULT 0,
    start_condition TEXT DEFAULT 'immediate',
    strategy TEXT,
    status TEXT DEFAULT 'stopped',
    created_at TEXT DEFAULT (datetime('now')),
    started_at TEXT,
    stopped_at TEXT,
    total_pnl REAL DEFAULT 0,
    realized_pnl REAL DEFAULT 0,
    unrealized_pnl REAL DEFAULT 0
  );

  CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bot_id INTEGER NOT NULL,
    side TEXT NOT NULL,
    price REAL NOT NULL,
    quantity REAL NOT NULL,
    cost REAL NOT NULL,
    fee REAL DEFAULT 0,
    pnl REAL DEFAULT 0,
    order_id TEXT,
    status TEXT DEFAULT 'filled',
    created_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (bot_id) REFERENCES bots(id) ON DELETE CASCADE
  );

  CREATE TABLE IF NOT EXISTS grid_levels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bot_id INTEGER NOT NULL,
    price REAL NOT NULL,
    side TEXT NOT NULL,
    quantity REAL NOT NULL,
    status TEXT DEFAULT 'pending',
    order_id TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    filled_at TEXT,
    FOREIGN KEY (bot_id) REFERENCES bots(id) ON DELETE CASCADE
  );

  CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
  );
`);

function query(sql, params = []) {
  const stmt = db.prepare(sql);
  return stmt.all(...params);
}

function queryOne(sql, params = []) {
  const stmt = db.prepare(sql);
  return stmt.get(...params);
}

function run(sql, params = []) {
  const stmt = db.prepare(sql);
  return stmt.run(...params);
}

module.exports = { db, query, queryOne, run };
