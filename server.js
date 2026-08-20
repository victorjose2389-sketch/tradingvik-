require('dotenv').config();
const express = require('express');
const http = require('http');
const { WebSocketServer } = require('ws');
const path = require('path');
const { query, queryOne, run } = require('./db');
const gridEngine = require('./grid-engine');
const backtestEngine = require('./backtest-engine');
const { SimulationEngine, STRATEGIES } = require('./simulation-engine');
const ccxt = require('ccxt');

const FOREX_PAIRS = [
  'EURUSD', 'GBPUSD', 'USDJPY', 'USDCAD', 'USDCHF', 'AUDUSD', 'NZDUSD',
  'EURGBP', 'EURJPY', 'GBPJPY', 'EURAUD', 'EURCHF', 'GBPCHF', 'AUDJPY'
];

const botConfigs = [];
let marketFilter = 'all';
let customPairs = [];

const logBuffer = [];
const MAX_LOG = 500;
function addLog(level, message) {
  const entry = { level, message, time: Date.now() };
  logBuffer.push(entry);
  if (logBuffer.length > MAX_LOG) logBuffer.shift();
  for (const client of sseLogClients) {
    try { client.write(`event: log\ndata: ${JSON.stringify(entry)}\n\n`); } catch(e) {}
  }
}

const sseLogClients = new Set();
const sseStatusClients = new Set();

function buildStatus() {
  const results = Object.values(sim.results || {});
  const strategies = sim.getSummary ? sim.getSummary() : [];
  const totalTrades = results.reduce((s, r) => s + r.trades, 0);
  const totalWins = results.reduce((s, r) => s + r.wins, 0);
  const totalLosses = results.reduce((s, r) => s + r.losses, 0);
  const hasResults = results.length > 0 && totalTrades > 0;
  const openPositions = results.filter(r => r.position !== 0).map(r => ({
    symbol: r.symbol, strategy: r.strategyName, pnl: r.pnl,
    pnl_pct: r.equity > 0 ? ((r.equity - (sim.INITIAL_CAPITAL / Math.max(Object.keys(sim.results).length, 1))) / (sim.INITIAL_CAPITAL / Math.max(Object.keys(sim.results).length, 1))) * 100 : 0
  }));
  const bestStrat = strategies.length ? strategies.reduce((a, b) => a.totalPnl > b.totalPnl ? a : b) : null;
  const maxDD = strategies.length ? strategies.reduce((a, b) => a.maxDD > b.maxDD ? a : b).maxDD : 0;
  return {
    state: sim.running ? 'Encendido' : 'Apagado',
    tick: sim.tickCount || 0,
    total_equity: hasResults ? sim.totalEquity : sim.INITIAL_CAPITAL,
    total_pnl: hasResults ? sim.totalPnl : 0,
    capital_available: hasResults ? sim.totalEquity : sim.INITIAL_CAPITAL,
    win_rate: totalTrades > 0 ? parseFloat((totalWins / totalTrades * 100).toFixed(1)) : 0,
    max_drawdown: maxDD,
    total_trades: totalTrades,
    wins: totalWins,
    losses: totalLosses,
    best_strategy: bestStrat ? bestStrat.name : '--',
    strategies: strategies,
    trades: results.filter(r => r.trades > 0).slice(-20).map(r => ({
      symbol: r.symbol, strategy: r.strategyName, side: r.position > 0 ? 'long' : r.position < 0 ? 'short' : '--',
      entry_price: r.entryPrice || 0, exit_price: 0, pnl: r.pnl, balance: r.equity,
      time: Date.now() / 1000
    })),
    bot_configs: botConfigs,
    equity_history: sim.equityHistory || [sim.INITIAL_CAPITAL],
    open_positions: openPositions
  };
}

const sim = new SimulationEngine();

const app = express();
const server = http.createServer(app);
const wss = new WebSocketServer({ server });

const PORT = process.env.PORT || 8080;

app.use(express.json());
app.use(express.static(__dirname));

// ═══════════════════════════════════════════════════════════════
// BOTS CRUD
// ═══════════════════════════════════════════════════════════════

app.get('/api/bots', (req, res) => {
  const bots = query('SELECT * FROM bots ORDER BY id DESC');
  res.json(bots);
});

app.get('/api/bots/:id', (req, res) => {
  const status = gridEngine.getBotStatus(parseInt(req.params.id));
  if (!status.bot) return res.status(404).json({ error: 'Bot not found' });
  res.json(status);
});

app.post('/api/bots', (req, res) => {
  const {
    name, symbol, exchange = 'binance', grid_type = 'long',
    grid_step = 0.3, grid_levels = 30, investment = 10,
    take_profit = 100, stop_loss_enabled = 1, trailing_stop_enabled = 1,
    stop_trigger_enabled = 0, pump_protection_enabled = 0,
    start_condition = 'immediate', strategy = null
  } = req.body;

  if (!symbol) return res.status(400).json({ error: 'Symbol is required' });

  const botName = name || `${symbol} Grid`;
  const result = run(`
    INSERT INTO bots (name, symbol, exchange, grid_type, grid_step, grid_levels,
      investment, take_profit, stop_loss_enabled, trailing_stop_enabled,
      stop_trigger_enabled, pump_protection_enabled, start_condition, strategy)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
  `, [botName, symbol.toUpperCase(), exchange, grid_type, grid_step,
    grid_levels, investment, take_profit, stop_loss_enabled,
    trailing_stop_enabled, stop_trigger_enabled, pump_protection_enabled,
    start_condition, strategy]);

  const bot = queryOne('SELECT * FROM bots WHERE id = ?', [result.lastInsertRowid]);
  broadcast({ type: 'bot_created', bot });
  res.status(201).json(bot);
});

app.put('/api/bots/:id', (req, res) => {
  const bot = queryOne('SELECT * FROM bots WHERE id = ?', [parseInt(req.params.id)]);
  if (!bot) return res.status(404).json({ error: 'Bot not found' });

  const fields = ['name', 'symbol', 'grid_type', 'grid_step', 'grid_levels',
    'investment', 'take_profit', 'stop_loss_enabled', 'trailing_stop_enabled',
    'stop_trigger_enabled', 'pump_protection_enabled', 'start_condition', 'strategy'];
  const updates = [];
  const values = [];

  for (const f of fields) {
    if (req.body[f] !== undefined) {
      updates.push(`${f} = ?`);
      values.push(req.body[f]);
    }
  }
  if (updates.length === 0) return res.status(400).json({ error: 'No fields to update' });

  values.push(parseInt(req.params.id));
  run(`UPDATE bots SET ${updates.join(', ')} WHERE id = ?`, values);

  const updated = queryOne('SELECT * FROM bots WHERE id = ?', [parseInt(req.params.id)]);
  broadcast({ type: 'bot_updated', bot: updated });
  res.json(updated);
});

app.delete('/api/bots/:id', (req, res) => {
  const id = parseInt(req.params.id);
  const bot = queryOne('SELECT * FROM bots WHERE id = ?', [id]);
  if (!bot) return res.status(404).json({ error: 'Bot not found' });

  gridEngine.stopBot(id);
  run('DELETE FROM bots WHERE id = ?', [id]);
  broadcast({ type: 'bot_deleted', botId: id });
  res.json({ success: true });
});

// ═══════════════════════════════════════════════════════════════
// BOT ACTIONS
// ═══════════════════════════════════════════════════════════════

app.post('/api/bots/:id/start', async (req, res) => {
  try {
    const result = await gridEngine.startBot(parseInt(req.params.id));
    const bot = queryOne('SELECT * FROM bots WHERE id = ?', [parseInt(req.params.id)]);
    broadcast({ type: 'bot_started', bot, result });
    res.json(result);
  } catch (err) {
    res.status(400).json({ error: err.message });
  }
});

app.post('/api/bots/:id/stop', (req, res) => {
  gridEngine.stopBot(parseInt(req.params.id));
  const bot = queryOne('SELECT * FROM bots WHERE id = ?', [parseInt(req.params.id)]);
  broadcast({ type: 'bot_stopped', bot });
  res.json({ success: true });
});

// ═══════════════════════════════════════════════════════════════
// TRADES
// ═══════════════════════════════════════════════════════════════

app.get('/api/bots/:id/trades', (req, res) => {
  const trades = query(
    'SELECT * FROM trades WHERE bot_id = ? ORDER BY id DESC LIMIT 100',
    [parseInt(req.params.id)]
  );
  res.json(trades);
});

app.get('/api/trades', (req, res) => {
  const trades = query(
    `SELECT t.*, b.name as bot_name FROM trades t
     JOIN bots b ON t.bot_id = b.id ORDER BY t.id DESC LIMIT 100`
  );
  res.json(trades);
});

// ═══════════════════════════════════════════════════════════════
// WEBHOOK (TradingView)
// ═══════════════════════════════════════════════════════════════

app.post('/api/webhook', (req, res) => {
  const secret = process.env.WEBHOOK_SECRET;
  if (secret && req.headers['x-webhook-secret'] !== secret) {
    return res.status(403).json({ error: 'Invalid webhook secret' });
  }

  const { symbol, action, price, strategy: strat } = req.body;

  if (!symbol || !action) {
    return res.status(400).json({ error: 'symbol and action required' });
  }

  const cleanSymbol = symbol.toUpperCase().replace(/[^A-Z0-9]/g, '');
  const validAction = action.toLowerCase();

  if (!['buy', 'sell', 'start', 'stop'].includes(validAction)) {
    return res.status(400).json({ error: 'Invalid action' });
  }

  const matchingBots = query(
    "SELECT * FROM bots WHERE symbol = ? AND status = 'running'",
    [cleanSymbol]
  );

  const results = [];

  for (const bot of matchingBots) {
    if (validAction === 'stop') {
      gridEngine.stopBot(bot.id);
      results.push({ botId: bot.id, action: 'stopped' });
    } else if (validAction === 'start' && bot.status === 'stopped') {
      gridEngine.startBot(bot.id).catch(() => {});
      results.push({ botId: bot.id, action: 'started' });
    }
  }

  if ((validAction === 'buy' || validAction === 'sell') && matchingBots.length > 0) {
    run(
      `INSERT INTO trades (bot_id, side, price, quantity, cost, order_id, status)
       VALUES (?, ?, ?, ?, ?, ?, 'webhook')`,
      [
        matchingBots[0].id,
        validAction,
        price || 0,
        0,
        0,
        `wh_${Date.now()}`
      ]
    );
  }

  broadcast({ type: 'webhook', symbol: cleanSymbol, action: validAction, price, results });

  console.log(`[WEBHOOK] ${cleanSymbol} ${validAction} @ ${price || 'market'} | ${matchingBots.length} bots matched`);
  res.json({ success: true, matched: matchingBots.length, results });
});

// ═══════════════════════════════════════════════════════════════
// BACKTEST
// ═══════════════════════════════════════════════════════════════

app.post('/api/backtest', async (req, res) => {
  try {
    const { symbol, interval = '1h', grid_step = 0.3, grid_levels = 30,
      grid_type = 'long', investment = 10, take_profit = 100,
      stop_loss = 5, strategy = null } = req.body;

    if (!symbol) return res.status(400).json({ error: 'Symbol required' });

    const klines = await backtestEngine.fetchHistoricalKlines(symbol, interval, 500);
    const result = backtestEngine.run(klines, {
      gridStep: grid_step, gridLevels: grid_levels, gridType: grid_type,
      investment, takeProfit: take_profit, stopLoss: stop_loss, strategy
    });

    res.json(result);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

app.post('/api/optimize', async (req, res) => {
  try {
    const { symbol, interval = '1h', steps, levels, strategies,
      investment = 10, takeProfit = 100, stopLoss = 5 } = req.body;

    if (!symbol) return res.status(400).json({ error: 'Symbol required' });

    const results = await backtestEngine.optimize(symbol, interval, {
      steps, levels, strategies, investment, takeProfit, stopLoss
    });

    res.json(results);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// ═══════════════════════════════════════════════════════════════
// SETTINGS
// ═══════════════════════════════════════════════════════════════

app.get('/api/settings', (req, res) => {
  const rows = query('SELECT * FROM settings');
  const obj = {};
  rows.forEach(s => obj[s.key] = s.value);
  res.json(obj);
});

app.put('/api/settings', (req, res) => {
  for (const [k, v] of Object.entries(req.body)) {
    run('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)', [k, String(v)]);
  }
  res.json({ success: true });
});

// ═══════════════════════════════════════════════════════════════
// DASHBOARD DATA
// ═══════════════════════════════════════════════════════════════

app.get('/api/dashboard', (req, res) => {
  const bots = query('SELECT * FROM bots ORDER BY id DESC');
  const running = bots.filter(b => b.status === 'running').length;
  const totalPnl = bots.reduce((s, b) => s + b.total_pnl, 0);
  const recentTrades = query(
    `SELECT t.*, b.name as bot_name FROM trades t
     JOIN bots b ON t.bot_id = b.id ORDER BY t.id DESC LIMIT 10`
  );

  res.json({
    totalBots: bots.length,
    runningBots: running,
    totalPnl: parseFloat(totalPnl.toFixed(2)),
    bots,
    recentTrades
  });
});

// ═══════════════════════════════════════════════════════════════
// WEBSOCKET
// ═══════════════════════════════════════════════════════════════

function broadcast(data) {
  const msg = JSON.stringify(data);
  wss.clients.forEach(client => {
    if (client.readyState === 1) client.send(msg);
  });
}

wss.on('connection', (ws) => {
  console.log('[WS] Client connected');
  ws.send(JSON.stringify({ type: 'connected', time: Date.now() }));
  ws.on('close', () => console.log('[WS] Client disconnected'));
});

// ═══════════════════════════════════════════════════════════════
// PAIRS (from Binance, served from backend)
// ═══════════════════════════════════════════════════════════════

app.get('/api/pairs', async (req, res) => {
  try {
    const exchange = new ccxt.binance({ enableRateLimit: true, options: { defaultType: 'future' } });
    const markets = await exchange.loadMarkets();
    const pairs = Object.keys(markets)
      .filter(s => markets[s].active && markets[s].future)
      .sort();
    res.json(pairs);
  } catch (err) {
    const fallback = [
      'BTCUSDT','ETHUSDT','BNBUSDT','SOLUSDT','XRPUSDT','ADAUSDT','AVAXUSDT','DOGEUSDT',
      'DOTUSDT','LINKUSDT','MATICUSDT','UNIUSDT','SHIBUSDT','LTCUSDT','ATOMUSDT','ETCUSDT',
      'NEARUSDT','APTUSDT','ARBUSDT','OPUSDT','INJUSDT','SUIUSDT','SEIUSDT','TIAUSDT'
    ];
    res.json(fallback);
  }
});

// ═══════════════════════════════════════════════════════════════
// STRATEGIES LIST
// ═══════════════════════════════════════════════════════════════

app.get('/api/strategies', (req, res) => {
  const list = Object.entries(STRATEGIES).map(([key, s]) => ({
    id: key, name: s.name, desc: s.desc, tf: s.tf
  }));
  res.json(list);
});

// ═══════════════════════════════════════════════════════════════
// SIMULATION ENGINE
// ═══════════════════════════════════════════════════════════════

app.post('/api/simulation/start', async (req, res) => {
  const { strategies, symbols } = req.body;
  sim.onStart((event, data) => {
    broadcast({ type: `sim_${event}`, ...data });
  });
  await sim.start(strategies || null, symbols || null);
  res.json({ running: true, strategies: sim.activeStrategies, symbols: sim.symbols });
});

app.post('/api/simulation/stop', (req, res) => {
  sim.stop();
  res.json({ running: false });
});

app.get('/api/simulation/status', (req, res) => {
  res.json({ running: sim.running, tickCount: sim.tickCount });
});

app.get('/api/simulation/results', (req, res) => {
  res.json(sim.getResults());
});

app.get('/api/simulation/summary', (req, res) => {
  res.json(sim.getSummary());
});

app.post('/api/simulation/signal/:key/confirm', (req, res) => {
  const { key } = req.params;
  const { accepted = true } = req.body;
  const result = sim.confirmSignal(key, accepted);
  res.json({ success: result, key, accepted });
});

app.post('/api/simulation/confirm-all', (req, res) => {
  const { accepted = true } = req.body;
  sim.confirmAll(accepted);
  res.json({ success: true, accepted, remaining: sim.pendingSignals.length });
});

app.post('/api/simulation/auto-confirm', (req, res) => {
  const { enabled = true } = req.body;
  sim.setAutoConfirm(enabled);
  res.json({ success: true, autoConfirm: sim.autoConfirm });
});

app.get('/api/simulation/pending', (req, res) => {
  res.json({ pending: sim.pendingSignals, count: sim.pendingSignals.length });
});

// ═══════════════════════════════════════════════════════════════
// FRONTEND API (compatibilidad con frontend/index.html)
// ═══════════════════════════════════════════════════════════════

app.get('/api/mercados/pares', async (req, res) => {
  try {
    const exchange = new ccxt.binance({ enableRateLimit: true });
    const markets = await exchange.loadMarkets();
    const cryptoSymbols = Object.keys(markets)
      .filter(s => markets[s].active && !markets[s].option)
      .sort();
    const crypto = cryptoSymbols.map(s => ({ symbol: s, exchange: 'Binance', tipo: 'crypto' }));
    const forex = FOREX_PAIRS.map(s => ({ symbol: s, exchange: 'Forex', tipo: 'forex' }));
    res.json({ crypto, forex, total: crypto.length + forex.length });
  } catch (err) {
    const fallback = ['BTCUSDT','ETHUSDT','SOLUSDT','BNBUSDT','XRPUSDT','ADAUSDT','DOGEUSDT'];
    const crypto = fallback.map(s => ({ symbol: s, exchange: 'Binance', tipo: 'crypto' }));
    const forex = FOREX_PAIRS.map(s => ({ symbol: s, exchange: 'Forex', tipo: 'forex' }));
    res.json({ crypto, forex, total: crypto.length + forex.length });
  }
});

app.post('/api/bot/start', async (req, res) => {
  try {
    if (sim.allPairs.length === 0) await sim.loadAllPairs();
    const usePairs = req.body.symbols || sim.allPairs.slice(0, 25);
    sim.onStart((event, data) => {
      broadcast({ type: `sim_${event}`, ...data });
    });
    await sim.start(null, usePairs);
    res.json({ status: 'ok', state: 'Encendido' });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

app.post('/api/bot/stop', (req, res) => {
  sim.stop();
  res.json({ status: 'ok', state: 'Apagado' });
});

app.post('/api/bot/reset', (req, res) => {
  sim.reset();
  addLog('INFO', 'Cuenta reiniciada a $10');
  res.json({ status: 'ok', state: 'Apagado' });
});

app.get('/api/bot/status', (req, res) => {
  res.json(buildStatus());
});

app.get('/api/bot/stream', (req, res) => {
  res.writeHead(200, {
    'Content-Type': 'text/event-stream',
    'Cache-Control': 'no-cache',
    'Connection': 'keep-alive',
    'X-Accel-Buffering': 'no'
  });
  res.write(`event: status\ndata: ${JSON.stringify(buildStatus())}\n\n`);
  sseStatusClients.add(res);
  const interval = setInterval(() => {
    try { res.write(`event: status\ndata: ${JSON.stringify(buildStatus())}\n\n`); } catch(e) { clearInterval(interval); }
  }, 2000);
  req.on('close', () => {
    clearInterval(interval);
    sseStatusClients.delete(res);
  });
});

app.get('/api/bot/logs', (req, res) => {
  res.writeHead(200, {
    'Content-Type': 'text/event-stream',
    'Cache-Control': 'no-cache',
    'Connection': 'keep-alive',
    'X-Accel-Buffering': 'no'
  });
  for (const entry of logBuffer) {
    res.write(`event: log\ndata: ${JSON.stringify(entry)}\n\n`);
  }
  sseLogClients.add(res);
  const keepalive = setInterval(() => {
    try { res.write(`event: keepalive\ndata: \n\n`); } catch(e) { clearInterval(keepalive); }
  }, 15000);
  req.on('close', () => {
    clearInterval(keepalive);
    sseLogClients.delete(res);
  });
});

app.post('/api/bot/create', (req, res) => {
  const { pair, grid_type = 'long', take_profit = 30, stop_loss = 50 } = req.body;
  if (!pair) return res.status(400).json({ error: 'Pair required' });
  const config = {
    pair: pair.toUpperCase(), grid_type, tp: take_profit, sl: stop_loss,
    exchange: 'Binance', investment: 10, created_at: Date.now() / 1000
  };
  botConfigs.push(config);
  addLog('INFO', `Bot config creado: ${pair} (${grid_type})`);
  res.json({ status: 'ok', ...config });
});

app.post('/api/market/filter', (req, res) => {
  const { filter = 'all', pairs = [] } = req.body;
  const valid = ['all', 'binance', 'forex', 'custom'];
  if (!valid.includes(filter)) return res.status(400).json({ error: 'Invalid filter' });
  marketFilter = filter;
  customPairs = pairs.map(p => p.toUpperCase());
  res.json({ status: 'ok', market_filter: marketFilter, pairs_count: customPairs.length });
});

app.get('/api/market/filter', (req, res) => {
  res.json({ market_filter: marketFilter, custom_pairs: customPairs });
});

app.get('/api/strategies/ranking', (req, res) => {
  const summary = sim.getSummary ? sim.getSummary() : [];
  res.json({ ranking: summary.sort((a, b) => b.totalPnl - a.totalPnl) });
});

// ═══════════════════════════════════════════════════════════════
// SERVE FRONTEND
// ═══════════════════════════════════════════════════════════════

app.get('/', (req, res) => {
  res.sendFile(path.join(__dirname, 'frontend', 'index.html'));
});

// ═══════════════════════════════════════════════════════════════
// SHUTDOWN
// ═══════════════════════════════════════════════════════════════

process.on('SIGINT', () => {
  console.log('\n[SERVER] Shutting down...');
  gridEngine.stopAll();
  process.exit(0);
});

process.on('SIGTERM', () => {
  gridEngine.stopAll();
  process.exit(0);
});

// ═══════════════════════════════════════════════════════════════
// START
// ═══════════════════════════════════════════════════════════════

server.listen(PORT, () => {
  console.log(`[SERVER] Trading Grid Bot running on http://localhost:${PORT}`);
  console.log(`[SERVER] API: http://localhost:${PORT}/api/bots`);
  console.log(`[SERVER] WebSocket: ws://localhost:${PORT}`);
});
