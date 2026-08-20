const ccxt = require('ccxt');
const { query, queryOne, run } = require('./db');

class GridEngine {
  constructor() {
    this.activeBots = new Map();
    this.exchanges = {};
  }

  getExchange(name, apiKey, apiSecret) {
    const key = `${name}:${apiKey ? apiKey.slice(0, 8) : ''}`;
    if (!this.exchanges[key]) {
      const config = {
        apiKey: apiKey || '',
        secret: apiSecret || '',
        enableRateLimit: true,
        options: { defaultType: 'future' }
      };
      switch (name) {
        case 'binance':
          this.exchanges[key] = new ccxt.binance(config);
          break;
        default:
          this.exchanges[key] = new ccxt.binance(config);
      }
    }
    return this.exchanges[key];
  }

  calculateGridLevels(currentPrice, step, levels, gridType) {
    const result = [];
    const half = Math.floor(levels / 2);

    if (gridType === 'long' || gridType === 'neutral') {
      for (let i = 1; i <= half; i++) {
        const buyPrice = currentPrice * (1 - (step / 100) * i);
        result.push({ price: parseFloat(buyPrice.toFixed(4)), side: 'buy' });
      }
    }

    if (gridType === 'short' || gridType === 'neutral') {
      for (let i = 1; i <= half; i++) {
        const sellPrice = currentPrice * (1 + (step / 100) * i);
        result.push({ price: parseFloat(sellPrice.toFixed(4)), side: 'sell' });
      }
    }

    result.sort((a, b) => a.price - b.price);
    return result;
  }

  async startBot(botId) {
    const bot = queryOne('SELECT * FROM bots WHERE id = ?', [botId]);
    if (!bot) throw new Error('Bot not found');
    if (bot.status === 'running') throw new Error('Bot already running');

    const exchange = this.getExchange(bot.exchange);
    let currentPrice;
    try {
      const ticker = await exchange.fetchTicker(bot.symbol);
      currentPrice = ticker.last;
    } catch {
      currentPrice = 0;
    }

    if (!currentPrice || currentPrice <= 0) {
      throw new Error('Could not fetch current price');
    }

    const gridLevels = this.calculateGridLevels(
      currentPrice, bot.grid_step, bot.grid_levels, bot.grid_type
    );

    run('DELETE FROM grid_levels WHERE bot_id = ?', [botId]);

    for (const lvl of gridLevels) {
      const qty = parseFloat((bot.investment / lvl.price).toFixed(6));
      run(
        'INSERT INTO grid_levels (bot_id, price, side, quantity) VALUES (?, ?, ?, ?)',
        [botId, lvl.price, lvl.side, qty]
      );
    }

    run(
      "UPDATE bots SET status = 'running', started_at = datetime('now') WHERE id = ?",
      [botId]
    );

    this.activeBots.set(botId, {
      bot, currentPrice, gridLevels,
      interval: setInterval(() => this.tick(botId), 3000)
    });

    return { botId, status: 'running', levels: gridLevels.length, currentPrice };
  }

  tick(botId) {
    const state = this.activeBots.get(botId);
    if (!state) return;

    const bot = queryOne('SELECT * FROM bots WHERE id = ?', [botId]);
    if (!bot || bot.status !== 'running') {
      this.stopBot(botId);
      return;
    }

    const exchange = this.getExchange(bot.exchange);
    exchange.fetchTicker(bot.symbol).then(ticker => {
      const price = ticker.last;
      state.currentPrice = price;

      const levels = query(
        'SELECT * FROM grid_levels WHERE bot_id = ? AND status = ?',
        [botId, 'pending']
      );

      for (const lvl of levels) {
        let triggered = false;

        if (lvl.side === 'buy' && price <= lvl.price) {
          triggered = true;
        } else if (lvl.side === 'sell' && price >= lvl.price) {
          triggered = true;
        }

        if (triggered) {
          run(
            'INSERT INTO trades (bot_id, side, price, quantity, cost) VALUES (?, ?, ?, ?, ?)',
            [botId, lvl.side, lvl.price, lvl.quantity, lvl.cost]
          );
          run(
            "UPDATE grid_levels SET status = 'filled', order_id = ?, filled_at = datetime('now') WHERE id = ?",
            [`sim_${Date.now()}`, lvl.id]
          );

          let pnl = 0;
          if (lvl.side === 'sell') {
            const prevBuys = queryOne(
              `SELECT AVG(price) as avg_price FROM trades
               WHERE bot_id = ? AND side = 'buy'
               AND id < (SELECT MAX(id) FROM trades WHERE bot_id = ? AND side = 'sell')`,
              [botId, botId]
            );

            if (prevBuys && prevBuys.avg_price) {
              pnl = (lvl.price - prevBuys.avg_price) * lvl.quantity;
              pnl = parseFloat(pnl.toFixed(4));
            }
          }

          if (pnl !== 0) {
            run(
              'UPDATE bots SET realized_pnl = realized_pnl + ?, total_pnl = total_pnl + ? WHERE id = ?',
              [pnl, pnl, botId]
            );
          }
        }
      }

      if (bot.stop_loss_enabled) {
        const avgEntry = queryOne(
          "SELECT AVG(price) as avg FROM trades WHERE bot_id = ? AND side = 'buy'",
          [botId]
        );
        if (avgEntry && avgEntry.avg && price < avgEntry.avg * 0.95) {
          this.stopBot(botId);
        }
      }
    }).catch(() => {});
  }

  stopBot(botId) {
    const state = this.activeBots.get(botId);
    if (state && state.interval) {
      clearInterval(state.interval);
    }
    this.activeBots.delete(botId);

    run(
      "UPDATE bots SET status = 'stopped', stopped_at = datetime('now') WHERE id = ?",
      [botId]
    );
  }

  getBotStatus(botId) {
    const state = this.activeBots.get(botId);
    const bot = queryOne('SELECT * FROM bots WHERE id = ?', [botId]);
    const trades = query(
      'SELECT * FROM trades WHERE bot_id = ? ORDER BY id DESC LIMIT 20',
      [botId]
    );
    const levels = query(
      'SELECT * FROM grid_levels WHERE bot_id = ? ORDER BY price',
      [botId]
    );

    return {
      bot,
      trades,
      gridLevels: levels,
      currentPrice: state ? state.currentPrice : null,
      isActive: this.activeBots.has(botId)
    };
  }

  stopAll() {
    for (const [botId] of this.activeBots) {
      this.stopBot(botId);
    }
  }
}

module.exports = new GridEngine();
