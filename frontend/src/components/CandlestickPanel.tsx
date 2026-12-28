import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts';
import { BarChart3, Layers, Target } from 'lucide-react';
import type { CandleBar, SymbolChartPayload } from '../types/dashboard';
import { formatCompactVolume, formatInr } from '../utils/format';

interface CandlestickPanelProps {
  symbols: string[];
  selectedSymbol: string;
  onSelectSymbol: (sym: string) => void;
  chartData: SymbolChartPayload | null;
  loading: boolean;
  error: string | null;
  isStale?: boolean;
  activeSymbols: Set<string>;
  pendingSymbols: Set<string>;
}

const BASE_EPOCH_SEC = 1704067200; // Anchor epoch mapped back to SIM-Dxxx labels
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function indexToTimestamp(idx: number): UTCTimestamp {
  return (BASE_EPOCH_SEC + idx * 86400) as UTCTimestamp;
}

function barToChartTime(bar: CandleBar): Time {
  if (ISO_DATE_RE.test(bar.session)) {
    return bar.session;
  }
  return indexToTimestamp(bar.time_index);
}

function markerToChartTime(timeIndex: number, session: string): Time {
  if (ISO_DATE_RE.test(session)) {
    return session;
  }
  return indexToTimestamp(timeIndex);
}

export function CandlestickPanel({
  symbols,
  selectedSymbol,
  onSelectSymbol,
  chartData,
  loading,
  error,
  isStale = false,
  activeSymbols,
  pendingSymbols,
}: CandlestickPanelProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const timeToBarRef = useRef<Map<string, CandleBar>>(new Map());
  const hasFittedRef = useRef(false);

  const [showZones, setShowZones] = useState(true);
  const [showLevels, setShowLevels] = useState(true);
  const [showVolume, setShowVolume] = useState(true);
  const [hoveredBar, setHoveredBar] = useState<CandleBar | null>(null);

  const syncedChart = chartData?.symbol === selectedSymbol ? chartData : null;

  const timeToBar = useMemo(() => {
    const map = new Map<string, CandleBar>();
    if (syncedChart) {
      for (const bar of syncedChart.candles) {
        map.set(String(barToChartTime(bar)), bar);
      }
    }
    return map;
  }, [syncedChart]);

  timeToBarRef.current = timeToBar;

  const hasCandles = Boolean(syncedChart && syncedChart.candles.length > 0);
  const latestBar = syncedChart?.candles[syncedChart.candles.length - 1] ?? null;
  const displayBar = hoveredBar ?? latestBar;

  useEffect(() => {
    setHoveredBar(null);
    hasFittedRef.current = false;
  }, [selectedSymbol]);

  // Create chart instance once per symbol/overlay configuration; avoid tearing down on 5s polls.
  useEffect(() => {
    const container = containerRef.current;
    if (!container || !hasCandles) {
      return;
    }

    const chart = createChart(container, {
      width: container.clientWidth || 600,
      height: window.innerWidth >= 1280 ? 600 : 360,
      layout: {
        background: { type: ColorType.Solid, color: '#090e18' },
        textColor: '#94a3b8',
        fontFamily: 'JetBrains Mono, ui-monospace, monospace',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: '#141e30' },
        horzLines: { color: '#141e30' },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: '#38bdf8', width: 1, style: LineStyle.Dashed },
        horzLine: { color: '#38bdf8', width: 1, style: LineStyle.Dashed },
      },
      rightPriceScale: {
        borderColor: '#1e293b',
      },
      timeScale: {
        borderColor: '#1e293b',
        tickMarkFormatter: (time: Time) => {
          const bar = timeToBarRef.current.get(String(time));
          return bar ? bar.session : String(time);
        },
      },
      localization: {
        timeFormatter: (time: Time) => {
          const bar = timeToBarRef.current.get(String(time));
          return bar ? bar.session : String(time);
        },
      },
    });
    chartRef.current = chart;

    const candleSeries = chart.addCandlestickSeries({
      upColor: '#10b981',
      downColor: '#f43f5e',
      borderVisible: false,
      wickUpColor: '#34d399',
      wickDownColor: '#fb7185',
    });
    candleSeriesRef.current = candleSeries;

    if (showVolume) {
      const volumeSeries = chart.addHistogramSeries({
        priceFormat: { type: 'volume' },
        priceScaleId: '',
      });
      volumeSeries.priceScale().applyOptions({
        scaleMargins: { top: 0.82, bottom: 0 },
      });
      volumeSeriesRef.current = volumeSeries;
    } else {
      volumeSeriesRef.current = null;
    }

    chart.subscribeCrosshairMove((param) => {
      if (!param.time) {
        setHoveredBar(null);
        return;
      }
      const match = timeToBarRef.current.get(String(param.time));
      if (match) {
        setHoveredBar(match);
      }
    });

    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        if (entry.contentRect.width > 0) {
          chart.applyOptions({ width: entry.contentRect.width });
        }
      }
    });
    observer.observe(container);
    hasFittedRef.current = false;

    return () => {
      observer.disconnect();
      priceLinesRef.current = [];
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
      chart.remove();
      chartRef.current = null;
    };
  }, [selectedSymbol, showVolume, hasCandles]);

  // Apply chart data, price lines, and markers in-place on refreshes
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    if (!chart || !candleSeries || !syncedChart || syncedChart.candles.length === 0) {
      return;
    }

    candleSeries.setData(
      syncedChart.candles.map((b) => ({
        time: barToChartTime(b),
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      }))
    );

    if (volumeSeriesRef.current && showVolume) {
      volumeSeriesRef.current.setData(
        syncedChart.candles.map((b) => ({
          time: barToChartTime(b),
          value: b.volume,
          color:
            b.close >= b.open
              ? 'rgba(16, 185, 129, 0.28)'
              : 'rgba(244, 63, 94, 0.28)',
        }))
      );
    }

    // Clear previous dynamic price lines before applying latest snapshot levels
    for (const line of priceLinesRef.current) {
      candleSeries.removePriceLine?.(line);
    }
    const createdLines: IPriceLine[] = [];

    if (showZones) {
      const demandZones = syncedChart.zones.filter((z) => z.is_demand).slice(-3);
      const supplyZones = syncedChart.zones.filter((z) => !z.is_demand).slice(-2);
      for (const dz of demandZones) {
        createdLines.push(
          candleSeries.createPriceLine({
            price: dz.proximal_line,
            color: '#06b6d4',
            lineWidth: 1,
            lineStyle: LineStyle.Dotted,
            axisLabelVisible: true,
            title: 'DZ Proximal',
          })
        );
        createdLines.push(
          candleSeries.createPriceLine({
            price: dz.distal_line,
            color: '#0e7490',
            lineWidth: 1,
            lineStyle: LineStyle.Dotted,
            axisLabelVisible: false,
            title: 'DZ Distal',
          })
        );
      }
      for (const sz of supplyZones) {
        createdLines.push(
          candleSeries.createPriceLine({
            price: sz.proximal_line,
            color: '#f59e0b',
            lineWidth: 1,
            lineStyle: LineStyle.Dotted,
            axisLabelVisible: false,
            title: 'SZ Proximal',
          })
        );
      }
    }

    if (showLevels && syncedChart.active_levels) {
      const lv = syncedChart.active_levels;
      createdLines.push(
        candleSeries.createPriceLine({
          price: lv.entry_or_limit_price,
          color: '#38bdf8',
          lineWidth: 2,
          lineStyle: LineStyle.Solid,
          axisLabelVisible: true,
          title: lv.kind === 'ACTIVE_POSITION' ? 'ENTRY' : 'LIMIT',
        })
      );
      createdLines.push(
        candleSeries.createPriceLine({
          price: lv.stop_loss,
          color: '#ef4444',
          lineWidth: 2,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: 'STOP',
        })
      );
      createdLines.push(
        candleSeries.createPriceLine({
          price: lv.target_price,
          color: '#10b981',
          lineWidth: 2,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: 'TARGET',
        })
      );
    }
    priceLinesRef.current = createdLines;

    const markers: SeriesMarker<Time>[] = syncedChart.markers.map((m) => ({
      time: markerToChartTime(m.time_index, m.session),
      position: m.kind === 'ENTRY' ? 'belowBar' : 'aboveBar',
      color:
        m.kind === 'ENTRY'
          ? '#38bdf8'
          : m.kind === 'EXIT_WIN'
            ? '#10b981'
            : '#f43f5e',
      shape: m.kind === 'ENTRY' ? 'arrowUp' : 'arrowDown',
      text: m.label,
    }));
    candleSeries.setMarkers(markers);

    if (!hasFittedRef.current) {
      chart.timeScale().fitContent();
      hasFittedRef.current = true;
    }
  }, [syncedChart, showZones, showLevels, showVolume]);

  const isMock = syncedChart?.safety.is_mock ?? false;

  return (
    <section
      className="rounded-xl border border-slate-800 bg-[#0d131f] p-4"
      aria-label="Candlestick Chart"
    >
      <div className="flex flex-col gap-3 border-b border-slate-800 pb-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <BarChart3 className="h-4 w-4 text-cyan-400" />
          <h2 className="text-sm font-bold text-white">Candlestick &amp; Zone Chart</h2>
          <span
            className={`rounded px-2 py-0.5 font-mono text-[10px] font-semibold ${
              isMock
                ? 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40'
                : 'bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/30'
            }`}
          >
            {isMock
              ? 'MOCK OHLCV PREVIEW'
              : syncedChart?.safety.execution_mode === 'REAL_MARKET_PAPER'
                ? 'REAL NSE OHLCV'
                : syncedChart?.safety.execution_mode === 'RECORDED_MARKET_REPLAY'
                  ? 'RECORDED NSE OHLCV'
                : 'SYNTHETIC REPLAY OHLCV'}
          </span>
          {isStale && (
            <span
              className="rounded bg-rose-500/20 px-2 py-0.5 font-mono text-[10px] font-bold text-rose-300 ring-1 ring-rose-500/40"
              data-testid="chart-stale-badge"
            >
              STALE CHART
            </span>
          )}
        </div>

        {/* Chart overlay toggles */}
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => setShowZones((v) => !v)}
            className={`inline-flex items-center gap-1 rounded px-2 py-1 font-mono text-[11px] transition ${
              showZones
                ? 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/40'
                : 'bg-slate-800 text-slate-400'
            }`}
          >
            <Layers className="h-3 w-3" />
            Zones
          </button>
          <button
            type="button"
            onClick={() => setShowLevels((v) => !v)}
            className={`inline-flex items-center gap-1 rounded px-2 py-1 font-mono text-[11px] transition ${
              showLevels
                ? 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40'
                : 'bg-slate-800 text-slate-400'
            }`}
          >
            <Target className="h-3 w-3" />
            SL/Target
          </button>
          <button
            type="button"
            onClick={() => setShowVolume((v) => !v)}
            className={`rounded px-2 py-1 font-mono text-[11px] transition ${
              showVolume
                ? 'bg-sky-500/20 text-sky-300 ring-1 ring-sky-500/40'
                : 'bg-slate-800 text-slate-400'
            }`}
          >
            Vol
          </button>
        </div>
      </div>

      {/* Symbol selector strip */}
      <div className="mt-3 flex flex-wrap gap-1.5" role="tablist" aria-label="Chart symbol selector">
        {symbols.map((sym) => {
          const selected = sym === selectedSymbol;
          const hasPos = activeSymbols.has(sym);
          const hasOrd = pendingSymbols.has(sym);
          return (
            <button
              key={sym}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => onSelectSymbol(sym)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 font-mono text-xs font-medium transition ${
                selected
                  ? 'border-cyan-400/60 bg-cyan-500/15 text-white'
                  : 'border-slate-800 bg-[#090e18] text-slate-400 hover:border-slate-700 hover:text-slate-200'
              }`}
            >
              <span>{sym}</span>
              {hasPos && (
                <span className="rounded bg-emerald-500/20 px-1 text-[9px] font-bold text-emerald-300">
                  POS
                </span>
              )}
              {hasOrd && (
                <span className="rounded bg-amber-500/20 px-1 text-[9px] font-bold text-amber-300">
                  ORD
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* Accessible live OHLCV telemetry bar */}
      {displayBar && (
        <div
          className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-slate-800/80 bg-[#090e18] px-3 py-2 font-mono text-xs tabular-nums"
          data-testid="chart-ohlcv-readout"
        >
          <span className="font-bold text-white">
            {selectedSymbol} • {displayBar.session}
          </span>
          <span className="text-slate-400">
            O <strong className="text-slate-200">{displayBar.open.toFixed(2)}</strong>
          </span>
          <span className="text-slate-400">
            H <strong className="text-emerald-300">{displayBar.high.toFixed(2)}</strong>
          </span>
          <span className="text-slate-400">
            L <strong className="text-rose-300">{displayBar.low.toFixed(2)}</strong>
          </span>
          <span className="text-slate-400">
            C{' '}
            <strong
              className={
                displayBar.close >= displayBar.open ? 'text-emerald-400' : 'text-rose-400'
              }
            >
              {displayBar.close.toFixed(2)}
            </strong>
          </span>
          <span className="text-slate-400">
            Vol <strong className="text-sky-300">{formatCompactVolume(displayBar.volume)}</strong>
          </span>
          <span className="text-slate-400">
            ATR14 <strong className="text-slate-200">{displayBar.atr14.toFixed(2)}</strong>
          </span>
          {displayBar.lower_circuit !== null && displayBar.upper_circuit !== null && (
            <span className="text-slate-500">
              Bands: {formatInr(displayBar.lower_circuit)} – {formatInr(displayBar.upper_circuit)}
            </span>
          )}
        </div>
      )}

      {/* Warnings or Loading or Canvas */}
      {error && (
        <div className="mt-3 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3 font-mono text-xs text-rose-200">
          Chart sync error: {error}
        </div>
      )}

      {syncedChart && syncedChart.warnings.length > 0 && (
        <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-950/20 px-3 py-2 text-xs text-amber-200">
          {syncedChart.warnings[0]}
        </div>
      )}

      <div className="relative mt-3 min-h-[360px] w-full xl:min-h-[600px] overflow-hidden rounded-lg border border-slate-800 bg-[#090e18]">
        {loading && !syncedChart && (
          <div className="flex h-[360px] items-center justify-center font-mono text-xs text-slate-400">
            Loading candlestick bars...
          </div>
        )}
        {!loading && (!syncedChart || syncedChart.candles.length === 0) && (
          <div className="flex h-[360px] items-center justify-center px-4 text-center font-mono text-xs text-slate-400">
            No verified OHLCV bars available for {selectedSymbol || 'selected symbol'}.
            Connect a matching SQLite checkpoint or switch to Mock Preview.
          </div>
        )}
        <div ref={containerRef} className="w-full" />
      </div>

      {syncedChart?.active_levels && (
        <div className="mt-2 flex flex-wrap items-center gap-3 font-mono text-[11px] text-slate-300">
          <span className="rounded bg-sky-500/15 px-2 py-0.5 text-sky-300">
            {syncedChart.active_levels.label}: {formatInr(syncedChart.active_levels.entry_or_limit_price)}
          </span>
          <span className="rounded bg-rose-500/15 px-2 py-0.5 text-rose-300">
            Stop: {formatInr(syncedChart.active_levels.stop_loss)}
          </span>
          <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
            Target: {formatInr(syncedChart.active_levels.target_price)}
          </span>
        </div>
      )}
    </section>
  );
}
