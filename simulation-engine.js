const ccxt = require('ccxt');

const STRATEGIES = {
  momentum_scalp: {
    name: 'Momentum Scalp', desc: 'RSI + EMA 9/21 + Volume', tf: '5m',
    calc(k) {
      if (k.length < 30) return null;
      const c = k[k.length-1], p = k[k.length-2];
      const closes = k.map(x=>x.close);
      const rsi = calcRSI(closes,14), e9 = calcEMA(closes,9);
      const r = rsi[rsi.length-1];
      const avgV = k.slice(-20).reduce((s,x)=>s+x.volume,0)/20;
      if (r>45 && c.close>e9[e9.length-1] && c.volume>avgV*1.2 && p.close<e9[e9.length-2]) return 'buy';
      if (r<55 && c.close<e9[e9.length-1] && c.volume>avgV*1.2 && p.close>e9[e9.length-2]) return 'sell';
      return null;
    }
  },
  rsi_reversal: {
    name: 'RSI Reversal', desc: 'RSI extremes + candle pattern', tf: '5m',
    calc(k) {
      if (k.length<20) return null;
      const c=k[k.length-1], p=k[k.length-2];
      const rsi=calcRSI(k.map(x=>x.close),14), r=rsi[rsi.length-1];
      if (r<35 && (isBullPinbar(c)||bullEngulf(c,p))) return 'buy';
      if (r>65 && (isBearPinbar(c)||bearEngulf(c,p))) return 'sell';
      return null;
    }
  },
  vwap_bounce: {
    name: 'VWAP Bounce', desc: 'VWAP rejection', tf: '5m',
    calc(k) {
      if (k.length<15) return null;
      const c=k[k.length-1], p=k[k.length-2];
      const vw=calcVWAP(k); if(!vw) return null;
      const d=Math.abs(c.close-vw)/vw;
      if (d<0.005 && c.close>c.open && p.close<=p.open) return 'buy';
      if (d<0.005 && c.close<c.open && p.close>=p.open) return 'sell';
      return null;
    }
  },
  breakout_trap: {
    name: 'Breakout Trap', desc: 'Fake breakout reversal', tf: '5m',
    calc(k) {
      if (k.length<15) return null;
      const c=k[k.length-1];
      const h8=Math.max(...k.slice(-9,-1).map(x=>x.high));
      const l8=Math.min(...k.slice(-9,-1).map(x=>x.low));
      if (c.high>h8 && c.close<h8 && c.close<c.open) return 'sell';
      if (c.low<l8 && c.close>l8 && c.close>c.open) return 'buy';
      return null;
    }
  },
  ema_crossover: {
    name: 'EMA Cross 9/21', desc: 'EMA 9/21 cross + volume', tf: '5m',
    calc(k) {
      if (k.length<30) return null;
      const c=k[k.length-1], closes=k.map(x=>x.close);
      const e9=calcEMA(closes,9), e21=calcEMA(closes,21);
      const avgV=k.slice(-20).reduce((s,x)=>s+x.volume,0)/20;
      const c9=e9[e9.length-1],p9=e9[e9.length-2],c21=e21[e21.length-1],p21=e21[e21.length-2];
      if (p9<=p21 && c9>c21 && c.volume>avgV*1.1) return 'buy';
      if (p9>=p21 && c9<c21 && c.volume>avgV*1.1) return 'sell';
      return null;
    }
  },
  macd_cross: {
    name: 'MACD Cross', desc: 'MACD signal cross', tf: '5m',
    calc(k) {
      if (k.length<35) return null;
      const closes=k.map(x=>x.close);
      const e12=calcEMA(closes,12),e26=calcEMA(closes,26);
      const ml=e12.map((v,i)=>e26[i]?v-e26[i]:0).filter(v=>v!==0);
      const sig=calcEMA(ml,9);
      if(ml.length<3||sig.length<3) return null;
      const m=ml[ml.length-1],mp=ml[ml.length-2],s=sig[sig.length-1],sp=sig[sig.length-2];
      if(mp<=sp&&m>s) return 'buy';
      if(mp>=sp&&m<s) return 'sell';
      return null;
    }
  },
  bollinger_squeeze: {
    name: 'BB Squeeze', desc: 'BB expansion breakout', tf: '5m',
    calc(k) {
      if(k.length<25) return null;
      const closes=k.map(x=>x.close), c=k[k.length-1];
      const sma=calcSMA(closes,20), std=calcStd(closes,20);
      if(c.close>sma[sma.length-1]+1.5*std && c.close>c.open) return 'buy';
      if(c.close<sma[sma.length-1]-1.5*std && c.close<c.open) return 'sell';
      return null;
    }
  },
  order_block: {
    name: 'Order Block', desc: 'Engulfing at EMA50', tf: '5m',
    calc(k) {
      if(k.length<20) return null;
      const c=k[k.length-1],p=k[k.length-2];
      const closes=k.map(x=>x.close);
      const ema50=calcEMA(closes,Math.min(50,closes.length));
      const emaV=ema50[ema50.length-1]||closes[closes.length-1];
      if(bullEngulf(c,p)&&c.close>emaV) return 'buy';
      if(bearEngulf(c,p)&&c.close<emaV) return 'sell';
      return null;
    }
  },
  fair_value_gap: {
    name: 'Fair Value Gap', desc: 'Imbalance fill', tf: '5m',
    calc(k) {
      if(k.length<10) return null;
      const c=k[k.length-1];
      for(let j=3;j<Math.min(8,k.length);j++){
        const kA=k[k.length-j-2],kB=k[k.length-j];
        if(kA&&kB){
          if(kA.high<kB.low&&c.close>=kA.high&&c.close<=kB.low&&c.close>c.open) return 'buy';
          if(kA.low>kB.high&&c.close<=kA.low&&c.close>=kB.high&&c.close<c.open) return 'sell';
        }
      }
      return null;
    }
  },
  session_breakout: {
    name: 'Session Breakout', desc: '30-bar range breakout', tf: '5m',
    calc(k) {
      if(k.length<30) return null;
      const c=k[k.length-1];
      const r=k.slice(-30,-1);
      const rH=Math.max(...r.map(x=>x.high)),rL=Math.min(...r.map(x=>x.low));
      if(c.close>rH&&c.close>c.open) return 'buy';
      if(c.close<rL&&c.close<c.open) return 'sell';
      return null;
    }
  },
  liquidity_sweep: {
    name: 'Liquidity Sweep', desc: 'Wick rejection', tf: '5m',
    calc(k) {
      if(k.length<15) return null;
      const c=k[k.length-1];
      const h10=Math.max(...k.slice(-11,-1).map(x=>x.high));
      const l10=Math.min(...k.slice(-11,-1).map(x=>x.low));
      if(c.high>h10&&c.close<c.open&&(c.high-c.close)>(c.close-c.low)*1.5) return 'sell';
      if(c.low<l10&&c.close>c.open&&(c.close-c.low)>(c.high-c.close)*1.5) return 'buy';
      return null;
    }
  },
  smc_bos: {
    name: 'SMC BOS', desc: 'Structure break', tf: '5m',
    calc(k) {
      if(k.length<20) return null;
      const c=k[k.length-1];
      const sw=findSwings(k,3);
      if(sw.length<4) return null;
      const l=sw.slice(-4);
      if(l[0].type==='low'&&l[2].type==='low'&&l[0].price<l[2].price&&c.close>l[1].price&&c.close>c.open) return 'buy';
      if(l[0].type==='high'&&l[2].type==='high'&&l[0].price>l[2].price&&c.close<l[1].price&&c.close<c.open) return 'sell';
      return null;
    }
  },
  mean_reversion: {
    name: 'Mean Reversion', desc: 'RSI + BB extreme', tf: '5m',
    calc(k) {
      if(k.length<25) return null;
      const c=k[k.length-1], closes=k.map(x=>x.close);
      const rsi=calcRSI(closes,14), r=rsi[rsi.length-1];
      const sma=calcSMA(closes,20), std=calcStd(closes,20);
      if(r<30 && c.close<sma[sma.length-1]-2*std) return 'buy';
      if(r>70 && c.close>sma[sma.length-1]+2*std) return 'sell';
      return null;
    }
  },
  ema_rsi_combo: {
    name: 'EMA+RSI Combo', desc: 'EMA trend + RSI confirmation', tf: '5m',
    calc(k) {
      if(k.length<30) return null;
      const c=k[k.length-1], closes=k.map(x=>x.close);
      const e9=calcEMA(closes,9),e21=calcEMA(closes,21),e50=calcEMA(closes,Math.min(50,closes.length));
      const rsi=calcRSI(closes,14), r=rsi[rsi.length-1];
      if(e9[e9.length-1]>e21[e21.length-1]&&e21[e21.length-1]>e50[e50.length-1]&&r>40&&r<60) return 'buy';
      if(e9[e9.length-1]<e21[e21.length-1]&&e21[e21.length-1]<e50[e50.length-1]&&r>40&&r<60) return 'sell';
      return null;
    }
  },
  donchian_break: {
    name: 'Donchian Break', desc: '20-bar channel breakout', tf: '5m',
    calc(k) {
      if(k.length<25) return null;
      const c=k[k.length-1], p=k[k.length-2];
      const h20=Math.max(...k.slice(-21,-1).map(x=>x.high));
      const l20=Math.min(...k.slice(-21,-1).map(x=>x.low));
      if(c.close>h20&&p.close<=h20) return 'buy';
      if(c.close<l20&&p.close>=l20) return 'sell';
      return null;
    }
  },
  stoch_rsi: {
    name: 'Stoch RSI', desc: 'Stochastic RSI crossover', tf: '5m',
    calc(k) {
      if(k.length<30) return null;
      const rsi=calcRSI(k.map(x=>x.close),14);
      const stochK=calcSMA(rsi.slice(-14).map((v,i)=>(v-Math.min(...rsi.slice(-14)))/(Math.max(...rsi.slice(-14))-Math.min(...rsi.slice(-14))||1)*100),3);
      const stochD=calcSMA(stochK,3);
      if(stochK.length<2||stochD.length<2) return null;
      const sk=stochK[stochK.length-1],skp=stochK[stochK.length-2];
      const sd=stochD[stochD.length-1],sdp=stochD[stochD.length-2];
      if(skp<=sdp&&sk>sd&&sk<30) return 'buy';
      if(skp>=sdp&&sk<sd&&sk>70) return 'sell';
      return null;
    }
  }
};

function calcRSI(closes,p){
  const rsi=new Array(closes.length).fill(50);
  if(closes.length<=p)return rsi;
  let g=0,l=0;
  for(let i=1;i<=p;i++){const d=closes[i]-closes[i-1];g+=Math.max(d,0);l+=Math.max(-d,0);}
  let aG=g/p,aL=l/p;rsi[p]=aL===0?100:100-100/(1+aG/aL);
  for(let i=p+1;i<closes.length;i++){const d=closes[i]-closes[i-1];aG=(aG*(p-1)+Math.max(d,0))/p;aL=(aL*(p-1)+Math.max(-d,0))/p;rsi[i]=aL===0?100:100-100/(1+aG/aL);}
  return rsi;
}
function calcEMA(d,p){
  if(d.length<p)return d.slice();
  const e=[],k=2/(p+1);let v=d.slice(0,p).reduce((s,c)=>s+c,0)/p;
  for(let i=0;i<p-1;i++)e.push(0);e.push(v);
  for(let i=p;i<d.length;i++){v=(d[i]-v)*k+v;e.push(v);}return e;
}
function calcSMA(d,p){
  const s=[];
  for(let i=0;i<d.length;i++){if(i<p-1){s.push(0);continue;}s.push(d.slice(i-p+1,i+1).reduce((a,v)=>a+v,0)/p);}return s;
}
function calcStd(d,p){if(d.length<p)return 0;const s=d.slice(-p),m=s.reduce((a,v)=>a+v,0)/p;return Math.sqrt(s.reduce((a,v)=>a+(v-m)**2,0)/p);}
function calcVWAP(k){let pv=0,cv=0;for(const c of k){const t=(c.high+c.low+c.close)/3;pv+=t*c.volume;cv+=c.volume;}return cv>0?pv/cv:0;}
function isBullPinbar(k){const b=Math.abs(k.close-k.open),lo=Math.min(k.close,k.open)-k.low,r=k.high-k.low;return r>0&&b<r*0.35&&lo>=r*0.5;}
function isBearPinbar(k){const b=Math.abs(k.close-k.open),up=k.high-Math.max(k.close,k.open),r=k.high-k.low;return r>0&&b<r*0.35&&up>=r*0.5;}
function bullEngulf(c,p){return p&&p.close<p.open&&c.close>c.open&&c.close>=p.open&&c.open<=p.close;}
function bearEngulf(c,p){return p&&p.close>p.open&&c.close<c.open&&c.close<=p.open&&c.open>=p.close;}
function findSwings(k,len){const s=[];for(let i=len;i<k.length-len;i++){if(k[i].high>=Math.max(...k.slice(i-len,i+len+1).map(x=>x.high)))s.push({t:'high',p:k[i].high,i});if(k[i].low<=Math.min(...k.slice(i-len,i+len+1).map(x=>x.low)))s.push({t:'low',p:k[i].low,i});}return s;}
function calcATR(k){if(k.length<2)return k[0]?(k[0].high-k[0].low):1;let s=0;for(let i=1;i<k.length;i++){s+=Math.max(k[i].high-k[i].low,Math.abs(k[i].high-k[i-1].close),Math.abs(k[i].low-k[i-1].close));}return s/(k.length-1)||1;}

class SimulationEngine {
  constructor() {
    this.running = false;
    this.interval = null;
    this.allPairs = [];
    this.activeStrategies = Object.keys(STRATEGIES);
    this.results = {};
    this.tickCount = 0;
    this.exchange = new ccxt.binance({ enableRateLimit: true, options: { defaultType: 'future' } });
    this.listeners = new Set();
    this.INITIAL_CAPITAL = 10;
    this.TOTAL_CAPITAL = 10;
    this.totalEquity = 10;
    this.totalPnl = 0;
    this.stopReason = null;
    this.equityHistory = [];
    this.pendingSignals = [];
    this.autoConfirm = false;
    this.confirmTimeout = null;
  }

  onStart(cb) { this.listeners.add(cb); }
  emit(event, data) { this.listeners.forEach(cb => cb(event, data)); }

  async loadAllPairs() {
    try {
      const markets = await this.exchange.loadMarkets();
      this.allPairs = Object.keys(markets)
        .filter(s => markets[s].active && s.endsWith('USDT'))
        .sort();
      if (this.allPairs.length === 0) throw new Error('No USDT pairs found');
      console.log(`[SIM] Loaded ${this.allPairs.length} USDT pairs`);
    } catch(e) {
      console.log('[SIM] Failed to load pairs, using defaults');
      this.allPairs = ['BTCUSDT','ETHUSDT','SOLUSDT','DOGEUSDT','BNBUSDT','XRPUSDT','ADAUSDT','AVAXUSDT','LINKUSDT','NEARUSDT','DOTUSDT','MATICUSDT','LTCUSDT','ATOMUSDT','UNIUSDT','FILUSDT','APTUSDT','ARBUSDT','OPUSDT','INJUSDT','SUIUSDT','SEIUSDT','TIAUSDT','PEPEUSDT','WIFUSDT'];
    }
    return this.allPairs;
  }

  async start(strategies = null, pairs = null) {
    if (this.running) this.stop();
    this.running = true;
    this.stopReason = null;
    this.activeStrategies = strategies || Object.keys(STRATEGIES);
    this.tickCount = 0;
    this.totalEquity = this.INITIAL_CAPITAL;
    this.totalPnl = 0;
    this.equityHistory = [this.INITIAL_CAPITAL];
    this.results = {};

    const usePairs = pairs || this.allPairs;
    const capitalPerPair = this.INITIAL_CAPITAL / usePairs.length;
    const capitalPerCombo = capitalPerPair / this.activeStrategies.length;

    for (const strat of this.activeStrategies) {
      for (const sym of usePairs) {
        const key = `${sym}_${strat}`;
        this.results[key] = {
          symbol: sym, strategy: strat, strategyName: STRATEGIES[strat].name,
          trades: 0, wins: 0, losses: 0, pnl: 0, pnlPct: 0,
          maxDrawdown: 0, peak: capitalPerCombo, equity: capitalPerCombo,
          lastSignal: null, entryPrice: 0, position: 0, sl: 0, tp: 0
        };
      }
    }

    this.emit('start', { strategies: this.activeStrategies, pairs: usePairs.length });
    await this.backtestPhase();
    if (this.running && !this.stopReason) {
      this.interval = setInterval(() => this.tick(), 15000);
    }
  }

  checkStop() {
    if (this.totalEquity <= this.INITIAL_CAPITAL * 0.5) {
      this.stopReason = `STOP: -50% drawdown ($${this.totalEquity.toFixed(2)})`;
      this.stop(); return true;
    }
    if (this.totalEquity >= this.INITIAL_CAPITAL * 10) {
      this.stopReason = `TARGET: +900% reached ($${this.totalEquity.toFixed(2)})`;
      this.stop(); return true;
    }
    return false;
  }

  async backtestPhase() {
    const batch = this.allPairs.slice(0, 25);
    const allData = await Promise.all(batch.map(async sym => {
      try {
        const k = (await this.exchange.fetchOHLCV(sym, '5m', undefined, 500))
          .map(k => ({ time: k[0], open: k[1], high: k[2], low: k[3], close: k[4], volume: k[5] }));
        return { sym, klines: k };
      } catch { return { sym, klines: null }; }
    }));

    for (const { sym, klines } of allData) {
      if (!klines || klines.length < 30) continue;
      for (const strat of this.activeStrategies) {
        const key = `${sym}_${strat}`;
        const st = this.results[key]; if (!st) continue;
        for (let i = 29; i < klines.length; i++) {
          if (st.equity <= 0.001) break;
          const window = klines.slice(0, i+1);
          const price = klines[i].close, high = klines[i].high, low = klines[i].low;
          if (st.position !== 0) {
            const hitSL = st.position===1 ? low<=st.sl : high>=st.sl;
            const hitTP = st.position===1 ? high>=st.tp : low<=st.tp;
            if (hitSL || hitTP) {
              const ep = hitSL ? st.sl : st.tp;
              const pnl = st.position===1 ? (ep-st.entryPrice)/st.entryPrice*st.equity : (st.entryPrice-ep)/st.entryPrice*st.equity;
              this.closeTrade(st, pnl, hitSL?'SL':'TP');
            }
          }
          if (st.position !== 0) {
            const signal = STRATEGIES[strat].calc(window);
            if (signal && ((st.position===1&&signal==='sell')||(st.position===-1&&signal==='buy'))) {
              const pnl = st.position===1 ? (price-st.entryPrice)/st.entryPrice*st.equity : (st.entryPrice-price)/st.entryPrice*st.equity;
              this.closeTrade(st, pnl, 'Signal');
            }
          }
          if (st.position === 0) {
            const signal = STRATEGIES[strat].calc(window);
            if (signal && st.equity > 0.001) {
              const atr = calcATR(k.slice(Math.max(0,i-14),i+1));
              st.position = signal==='buy'?1:-1;
              st.entryPrice = price;
              st.sl = signal==='buy' ? price*0.50 : price*1.50;
              st.tp = signal==='buy' ? price*1.30 : price*0.70;
              st.trades++;
            }
          }
        }
      }
    }

    this.recalcTotal();
    this.tickCount = 1;
    this.emit('tick', { tickCount: this.tickCount, phase: 'backtest_complete', totalEquity: this.totalEquity, totalPnl: this.totalPnl, results: this.results, summary: this.getSummary(), equityHistory: this.equityHistory });
  }

  closeTrade(st, pnl, reason) {
    st.pnl += pnl; st.equity += pnl;
    st.pnlPct = st.equity > 0 ? ((st.equity - this.INITIAL_CAPITAL / 25 / Object.keys(STRATEGIES).length) / (this.INITIAL_CAPITAL / 25 / Object.keys(STRATEGIES).length)) * 100 : 0;
    if (pnl > 0) st.wins++; else st.losses++;
    if (st.equity > st.peak) st.peak = st.equity;
    const dd = ((st.peak - st.equity) / st.peak) * 100;
    if (dd > st.maxDrawdown) st.maxDrawdown = dd;
    st.position = 0; st.entryPrice = 0; st.sl = 0; st.tp = 0;
  }

  recalcTotal() {
    this.totalEquity = Object.values(this.results).reduce((s, r) => s + r.equity, 0);
    this.totalPnl = this.totalEquity - this.INITIAL_CAPITAL;
    this.equityHistory.push(parseFloat(this.totalEquity.toFixed(4)));
    if (this.equityHistory.length > 500) this.equityHistory.shift();
  }

  async enterTrade(sigData) {
    const st = this.results[sigData.key];
    if (!st || st.position !== 0) return;
    st.position = sigData.side==='buy'?1:-1;
    st.entryPrice = sigData.price;
    st.sl = sigData.sl;
    st.tp = sigData.tp;
    st.trades++;
    this.emit('trade_entered', { ...sigData, equity: st.equity });
  }

  confirmSignal(key, accepted) {
    const idx = this.pendingSignals.findIndex(p => p.key === key);
    if (idx === -1) return false;
    const sig = this.pendingSignals.splice(idx, 1)[0];
    if (accepted) {
      this.enterTrade(sig);
    }
    this.emit('pending_signal_updated', { key, accepted, remainingCount: this.pendingSignals.length });
    return true;
  }

  confirmAll(accepted) {
    const signals = [...this.pendingSignals];
    this.pendingSignals = [];
    if (accepted) {
      for (const sig of signals) {
        this.enterTrade(sig);
      }
    }
    this.emit('pending_signal_updated', { key: 'all', accepted, remainingCount: 0 });
  }

  setAutoConfirm(enabled) {
    this.autoConfirm = enabled;
    if (enabled && this.pendingSignals.length > 0) {
      this.confirmAll(true);
    }
  }

  reset() {
    this.stop();
    this.allPairs = [];
    this.tickCount = 0;
    this.totalEquity = this.INITIAL_CAPITAL;
    this.totalPnl = 0;
    this.equityHistory = [this.INITIAL_CAPITAL];
    this.results = {};
    this.pendingSignals = [];
    this.stopReason = null;
    this.emit('reset', { totalEquity: this.totalEquity });
  }

  stop() {
    this.running = false;
    this.pendingSignals = [];
    if (this.interval) { clearInterval(this.interval); this.interval = null; }
    if (this.confirmTimeout) { clearTimeout(this.confirmTimeout); this.confirmTimeout = null; }
    this.emit('stop', { results: this.results, totalEquity: this.totalEquity, reason: this.stopReason });
  }

  getResults() { return Object.values(this.results).sort((a, b) => b.pnl - a.pnl); }

  getSummary() {
    const byStrategy = {};
    for (const res of Object.values(this.results)) {
      if (!byStrategy[res.strategy]) byStrategy[res.strategy] = { name: res.strategyName, totalPnl: 0, totalTrades: 0, totalWins: 0, totalLosses: 0, pairs: 0, avgEquity: 0, maxDD: 0 };
      const s = byStrategy[res.strategy];
      s.totalPnl += res.pnl; s.totalTrades += res.trades; s.totalWins += res.wins; s.totalLosses += res.losses; s.pairs++;
      if (res.maxDrawdown > s.maxDD) s.maxDD = res.maxDrawdown;
    }
    return Object.values(byStrategy).map(s => ({
      ...s, totalPnl: parseFloat(s.totalPnl.toFixed(4)),
      winRate: s.totalTrades > 0 ? parseFloat(((s.totalWins / s.totalTrades) * 100).toFixed(1)) : 0,
      maxDD: parseFloat(s.maxDD.toFixed(1))
    })).sort((a, b) => b.totalPnl - a.totalPnl);
  }

  async tick() {
    if (!this.running) return;
    this.tickCount++;
    const batch = this.allPairs.slice(0, 25);

    const allData = await Promise.all(batch.map(async sym => {
      try {
        const k = (await this.exchange.fetchOHLCV(sym, '5m', undefined, 100))
          .map(k => ({ time: k[0], open: k[1], high: k[2], low: k[3], close: k[4], volume: k[5] }));
        return { sym, klines: k };
      } catch { return { sym, klines: null }; }
    }));

    for (const { sym, klines } of allData) {
      if (!klines || klines.length < 30) continue;
      const price = klines[klines.length-1].close, high = klines[klines.length-1].high, low = klines[klines.length-1].low;

      for (const strat of this.activeStrategies) {
        const key = `${sym}_${strat}`;
        const st = this.results[key]; if (!st || st.equity <= 0.001) continue;

        if (st.position !== 0) {
          const hitSL = st.position===1 ? low<=st.sl : high>=st.sl;
          const hitTP = st.position===1 ? high>=st.tp : low<=st.tp;
          if (hitSL || hitTP) {
            const ep = hitSL ? st.sl : st.tp;
            const pnl = st.position===1 ? (ep-st.entryPrice)/st.entryPrice*st.equity : (st.entryPrice-ep)/st.entryPrice*st.equity;
            this.closeTrade(st, pnl, hitSL?'SL':'TP');
          }
        }

        const signal = STRATEGIES[strat].calc(klines);

        if (st.position !== 0 && signal) {
          if ((st.position===1&&signal==='sell')||(st.position===-1&&signal==='buy')) {
            const pnl = st.position===1 ? (price-st.entryPrice)/st.entryPrice*st.equity : (st.entryPrice-price)/st.entryPrice*st.equity;
            this.closeTrade(st, pnl, 'Signal');
          }
        }

        if (st.position === 0 && signal && st.equity > 0.001) {
          const alreadyPending = this.pendingSignals.some(p => p.key === key);
          if (!alreadyPending) {
            const sigData = {
              key, symbol: sym, strategy: strat, strategyName: STRATEGIES[strat].name,
              side: signal, price, equity: st.equity,
              sl: signal==='buy' ? price*0.50 : price*1.50,
              tp: signal==='buy' ? price*1.30 : price*0.70,
              time: Date.now()
            };
            this.pendingSignals.push(sigData);
            st.lastSignal = { side: signal, price, time: Date.now() };
            this.emit('pending_signal', { signal: sigData, pendingCount: this.pendingSignals.length });
          }
        }
      }
    }

    this.recalcTotal();

    if (this.checkStop()) return;

    this.emit('tick', { tickCount: this.tickCount, totalEquity: this.totalEquity, totalPnl: this.totalPnl, results: this.results, summary: this.getSummary(), equityHistory: this.equityHistory });
  }
}

module.exports = { SimulationEngine, STRATEGIES };
