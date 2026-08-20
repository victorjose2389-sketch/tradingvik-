const db = require('./db');

class BacktestEngine {
  async fetchHistoricalKlines(symbol, interval, limit = 500) {
    const ccxt = require('ccxt');
    const exchange = new ccxt.binance({ enableRateLimit: true, options: { defaultType: 'future' } });

    const ohlcv = await exchange.fetchOHLCV(symbol, interval, undefined, limit);
    return ohlcv.map(k => ({
      time: k[0], open: k[1], high: k[2], low: k[3], close: k[4], volume: k[5]
    }));
  }

  run(klines, params) {
    const {
      gridStep = 0.3,
      gridLevels = 30,
      gridType = 'long',
      investment = 10,
      takeProfit = 100,
      stopLoss = 5,
      strategy = null
    } = params;

    const trades = [];
    const gridOrders = [];
    let position = 0;
    let entryPrice = 0;
    let realizedPnl = 0;
    let maxDrawdown = 0;
    let peakEquity = investment;
    let equity = investment;

    if (klines.length < 2) return { error: 'Not enough data' };

    let basePrice = klines[0].close;
    const halfLevels = Math.floor(gridLevels / 2);

    let buyGrid = [];
    let sellGrid = [];

    if (gridType === 'long' || gridType === 'neutral') {
      for (let i = 1; i <= halfLevels; i++) {
        buyGrid.push({
          price: basePrice * (1 - (gridStep / 100) * i),
          filled: false
        });
      }
    }
    if (gridType === 'short' || gridType === 'neutral') {
      for (let i = 1; i <= halfLevels; i++) {
        sellGrid.push({
          price: basePrice * (1 + (gridStep / 100) * i),
          filled: false
        });
      }
    }
    buyGrid.sort((a, b) => b.price - a.price);
    sellGrid.sort((a, b) => a.price - b.price);

    const signals = strategy ? this.calcStrategySignals(klines, strategy) : null;

    for (let i = 0; i < klines.length; i++) {
      const k = klines[i];

      for (const order of buyGrid) {
        if (!order.filled && k.low <= order.price) {
          order.filled = true;
          const qty = parseFloat((investment / gridLevels / order.price).toFixed(6));
          position += qty;
          entryPrice = order.price;
          trades.push({ time: k.time, side: 'buy', price: order.price, qty });
          gridOrders.push({ time: k.time, side: 'buy', price: order.price });
        }
      }

      for (const order of sellGrid) {
        if (!order.filled && k.high >= order.price && position > 0) {
          order.filled = true;
          const qty = parseFloat((investment / gridLevels / order.price).toFixed(6));
          const pnl = (order.price - entryPrice) * qty;
          realizedPnl += pnl;
          position = Math.max(0, position - qty);
          equity += pnl;
          trades.push({ time: k.time, side: 'sell', price: order.price, qty, pnl });
          gridOrders.push({ time: k.time, side: 'sell', price: order.price, pnl });
        }
      }

      if (takeProfit > 0 && entryPrice > 0) {
        const tpPrice = entryPrice * (1 + takeProfit / 100);
        if (k.high >= tpPrice && position > 0) {
          const pnl = (tpPrice - entryPrice) * position;
          realizedPnl += pnl;
          equity += pnl;
          trades.push({ time: k.time, side: 'sell', price: tpPrice, qty: position, pnl, type: 'TP' });
          position = 0;
          entryPrice = 0;
          buyGrid.forEach(o => o.filled = false);
        }
      }

      if (stopLoss > 0 && entryPrice > 0) {
        const slPrice = entryPrice * (1 - stopLoss / 100);
        if (k.low <= slPrice && position > 0) {
          const pnl = (slPrice - entryPrice) * position;
          realizedPnl += pnl;
          equity += pnl;
          trades.push({ time: k.time, side: 'sell', price: slPrice, qty: position, pnl, type: 'SL' });
          position = 0;
          entryPrice = 0;
          buyGrid.forEach(o => o.filled = false);
        }
      }

      if (equity > peakEquity) peakEquity = equity;
      const dd = ((peakEquity - equity) / peakEquity) * 100;
      if (dd > maxDrawdown) maxDrawdown = dd;
    }

    const finalPrice = klines[klines.length - 1].close;
    const unrealizedPnl = position > 0 ? (finalPrice - entryPrice) * position : 0;
    const totalPnl = realizedPnl + unrealizedPnl;
    const winTrades = trades.filter(t => t.pnl && t.pnl > 0).length;
    const totalTrades = trades.filter(t => t.pnl !== undefined).length;

    return {
      totalPnl: parseFloat(totalPnl.toFixed(2)),
      realizedPnl: parseFloat(realizedPnl.toFixed(2)),
      unrealizedPnl: parseFloat(unrealizedPnl.toFixed(2)),
      maxDrawdown: parseFloat(maxDrawdown.toFixed(2)),
      totalTrades,
      winRate: totalTrades > 0 ? parseFloat(((winTrades / totalTrades) * 100).toFixed(1)) : 0,
      trades,
      gridOrders,
      finalPosition: position,
      startPrice: klines[0].close,
      endPrice: finalPrice
    };
  }

  calcStrategySignals(klines, strategy) {
    const signals = [];
    const len = klines.length;

    if (len < 30) return signals;

    const closes = klines.map(k => k.close);
    const rsi = this.calcRSI(closes, 14);
    const ema9 = this.calcEMA(closes, 9);
    const ema21 = this.calcEMA(closes, 21);

    for (let i = 25; i < len; i++) {
      const k = klines[i];
      const prevK = klines[i - 1];

      switch (strategy) {
        case 'momentum':
          if (rsi[i] > 50 && k.close > ema9[i] && k.volume > this.avgVol(klines, i) * 1.5) {
            signals.push({ i, type: 'buy' });
          }
          if (rsi[i] < 50 && k.close < ema9[i] && k.volume > this.avgVol(klines, i) * 1.5) {
            signals.push({ i, type: 'sell' });
          }
          break;
        case 'rsi_reversal':
          if (rsi[i] < 30 && this.isBullPinbar(k)) {
            signals.push({ i, type: 'buy' });
          }
          if (rsi[i] > 70 && this.isBearPinbar(k)) {
            signals.push({ i, type: 'sell' });
          }
          break;
        case 'vwap_bounce':
          const vwap = this.calcVWAP(klines, i);
          if (vwap > 0 && Math.abs(k.close - vwap) / vwap < 0.003 && k.close > k.open) {
            signals.push({ i, type: 'buy' });
          }
          break;
        case 'breakout':
          if (i >= 10) {
            const h10 = Math.max(...klines.slice(i - 10, i).map(c => c.high));
            const l10 = Math.min(...klines.slice(i - 10, i).map(c => c.low));
            if (k.high > h10 && k.close < h10 && k.close < k.open) {
              signals.push({ i, type: 'sell' });
            }
            if (k.low < l10 && k.close > l10 && k.close > k.open) {
              signals.push({ i, type: 'buy' });
            }
          }
          break;
      }
    }
    return signals;
  }

  calcRSI(closes, period) {
    const rsi = new Array(closes.length).fill(50);
    let gains = 0, losses = 0;
    for (let i = 1; i <= period; i++) {
      const d = closes[i] - closes[i - 1];
      gains += Math.max(d, 0);
      losses += Math.max(-d, 0);
    }
    let avgG = gains / period, avgL = losses / period;
    rsi[period] = avgL === 0 ? 100 : 100 - 100 / (1 + avgG / avgL);
    for (let i = period + 1; i < closes.length; i++) {
      const d = closes[i] - closes[i - 1];
      avgG = (avgG * (period - 1) + Math.max(d, 0)) / period;
      avgL = (avgL * (period - 1) + Math.max(-d, 0)) / period;
      rsi[i] = avgL === 0 ? 100 : 100 - 100 / (1 + avgG / avgL);
    }
    return rsi;
  }

  calcEMA(closes, period) {
    const ema = new Array(closes.length).fill(0);
    const k = 2 / (period + 1);
    let e = closes.slice(0, period).reduce((s, c) => s + c, 0) / period;
    ema[period - 1] = e;
    for (let i = period; i < closes.length; i++) {
      e = (closes[i] - e) * k + e;
      ema[i] = e;
    }
    return ema;
  }

  calcVWAP(klines, idx) {
    let pv = 0, cv = 0;
    for (let i = 0; i <= idx; i++) {
      const tp = (klines[i].high + klines[i].low + klines[i].close) / 3;
      pv += tp * klines[i].volume;
      cv += klines[i].volume;
    }
    return cv > 0 ? pv / cv : 0;
  }

  avgVol(klines, idx) {
    let sum = 0;
    for (let i = Math.max(0, idx - 19); i <= idx; i++) sum += klines[i].volume;
    return sum / 20;
  }

  isBullPinbar(k) {
    const body = Math.abs(k.close - k.open);
    const lower = Math.min(k.close, k.open) - k.low;
    const range = k.high - k.low;
    return range > 0 && body < range * 0.3 && lower >= range * 0.55;
  }

  isBearPinbar(k) {
    const body = Math.abs(k.close - k.open);
    const upper = k.high - Math.max(k.close, k.open);
    const range = k.high - k.low;
    return range > 0 && body < range * 0.3 && upper >= range * 0.55;
  }

  async optimize(symbol, interval, params = {}) {
    const klines = await this.fetchHistoricalKlines(symbol, interval, 500);
    const results = [];

    const steps = params.steps || [0.1, 0.2, 0.3, 0.5, 0.7, 1.0];
    const levelCounts = params.levels || [10, 20, 30, 50];
    const strategies = params.strategies || [null, 'momentum', 'rsi_reversal', 'vwap_bounce', 'breakout'];

    for (const step of steps) {
      for (const levels of levelCounts) {
        for (const strat of strategies) {
          const result = this.run(klines, {
            gridStep: step,
            gridLevels: levels,
            gridType: 'long',
            investment: params.investment || 10,
            takeProfit: params.takeProfit || 100,
            stopLoss: params.stopLoss || 5,
            strategy: strat
          });
          results.push({
            gridStep: step,
            gridLevels: levels,
            strategy: strat,
            totalPnl: result.totalPnl,
            maxDrawdown: result.maxDrawdown,
            winRate: result.winRate,
            totalTrades: result.totalTrades
          });
        }
      }
    }

    results.sort((a, b) => b.totalPnl - a.totalPnl);
    return results.slice(0, 20);
  }
}

module.exports = new BacktestEngine();
