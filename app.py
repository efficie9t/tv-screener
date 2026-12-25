import streamlit as st
import pandas as pd
import math
import time
import json
import random
import string
import re
from websocket import create_connection
from streamlit_lightweight_charts import renderLightweightCharts

# ============================================================================
# PAGE CONFIG & MOBILE/IPAD FULL-SCREEN STYLING
# ============================================================================
st.set_page_config(page_title="Pro Multi-Chart App", layout="wide", initial_sidebar_state="collapsed")

st.markdown("""
<style>
    .block-container {
        padding-top: 0.75rem;
        padding-bottom: 0.5rem;
        padding-left: 0.75rem;
        padding-right: 0.75rem;
    }
    header { visibility: hidden; }
</style>
""", unsafe_allow_html=True)

TF_MAP = {
    "1m":  "1",
    "5m":  "5",
    "15m": "15",
    "1H":  "60",
    "4H":  "240",
    "1D":  "1D",
    "1W":  "1W",
    "1M":  "1M",
}

# ============================================================================
# DIRECT TRADINGVIEW WEBSOCKET DATA FETCHER
# ============================================================================
def _gen_session(prefix):
    return f"{prefix}_" + "".join(random.choices(string.ascii_lowercase, k=12))

def _format_ws_msg(func, args):
    payload = json.dumps({"m": func, "p": args}, separators=(",", ":"))
    return f"~m~{len(payload)}~m~{payload}"

@st.cache_data(ttl=10)
def fetch_candles(full_sym, tf_str, ema_period=9, bars=200):
    ws = None
    try:
        res = TF_MAP[tf_str]
        chart_session = _gen_session("cs")
        quote_session = _gen_session("qs")

        ws = create_connection(
            "wss://https://tradingview.com",
            headers={"Origin": "https://tradingview.com"},
            timeout=10
        )

        ws.send(_format_ws_msg("set_auth_token", ["unauthorized_user_token"]))
        ws.send(_format_ws_msg("chart_create_session", [chart_session, ""]))
        ws.send(_format_ws_msg("quote_create_session", [quote_session]))
        ws.send(_format_ws_msg("quote_add_symbols", [quote_session, full_sym]))
        ws.send(_format_ws_msg("resolve_symbol", [
            chart_session,
            "sds_sym_1",
            f'={{"symbol":"{full_sym}","adjustment":"splits"}}'
        ]))
        ws.send(_format_ws_msg("create_series", [chart_session, "sds_1", "s1", "sds_sym_1", res, bars, ""]))

        raw_chunks = ""
        start_time = time.time()
        while time.time() - start_time < 8:
            msg = ws.recv()
            if not msg:
                continue
            if msg.startswith("~m~") and "~h~" in msg:
                ws.send(msg)
                continue
            raw_chunks += msg
            if "series_completed" in msg or "symbol_error" in msg:
                break

        ws.close()

        rows = []
        for frame in re.split(r"~m~\d+~m~", raw_chunks):
            if '"sds_1"' in frame and '"s":[' in frame:
                data = json.loads(frame)
                series_list = data.get("p", [None, {}])[1].get("sds_1", {}).get("s", [])
                for item in series_list:
                    v = item.get("v", [])
                    if len(v) >= 5:
                        rows.append({
                            "time": int(v[0]),
                            "open": float(v[1]),
                            "high": float(v[2]),
                            "low": float(v[3]),
                            "close": float(v[4]),
                        })

        if not rows:
            return None

        df = pd.DataFrame(rows).drop_duplicates(subset=["time"]).sort_values("time").reset_index(drop=True)
        df["ema_high"] = df["high"].ewm(span=ema_period, adjust=False).mean()
        df["ema_low"] = df["low"].ewm(span=ema_period, adjust=False).mean()
        return df
    except Exception:
        if ws:
            try:
                ws.close()
            except Exception:
                pass
        return None

def get_round_step(spread):
    safe = max(spread, 1e-6)
    mag = math.pow(10, math.floor(math.log10(safe)))
    norm = safe / mag
    snapped = 1.0 if norm <= 1.4 else 2.0 if norm <= 2.2 else 2.5 if norm <= 3.5 else 5.0 if norm <= 7.0 else 10.0
    return snapped * mag

# ============================================================================
# SIDEBAR: LAYOUT & INDICATOR SETTINGS (COLLAPSED BY DEFAULT ON MOBILE)
# ============================================================================
st.sidebar.header("Layout & Grid")
layout_choice = st.sidebar.selectbox("Charts on Screen", ["1 Chart (Full Screen)", "2 Charts", "4 Charts", "8 Charts"], index=0)
grid_mode = st.sidebar.radio("Multi-Chart Mode", ["Different Symbols", "Same Symbol (Multi-Timeframe)"])

num_charts = 1 if "1" in layout_choice else 2 if "2" in layout_choice else 4 if "4" in layout_choice else 8
chart_height = 600 if num_charts == 1 else 400 if num_charts == 2 else 320

st.sidebar.header("Indicator Settings")
ema_len = st.sidebar.number_input("EMA Length", min_value=1, max_value=200, value=9)
show_mtf_emas = st.sidebar.checkbox("Show Higher TF EMA Channels", value=True)
show_hlines = st.sidebar.checkbox("Show Round-Number Horizontal Lines", value=True)
spread_mult = st.sidebar.number_input("Horizontal Spread Multiplier", min_value=0.1, max_value=50.0, value=1.0, step=0.5)

if st.sidebar.button("Refresh Charts Now", use_container_width=True):
    st.cache_data.clear()

# ============================================================================
# RENDER SINGLE CHART HELPER
# ============================================================================
def draw_chart(sym, tf_str, height, chart_key):
    df = fetch_candles(sym, tf_str, ema_period=ema_len, bars=200)
    if df is None or len(df) < 5:
        st.warning(f"No data for {sym} ({tf_str}). Check EXCHANGE:SYMBOL format or tap Refresh.")
        return

    candles = [
        {
            "time": int(r["time"]),
            "open": float(r["open"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "close": float(r["close"])
        }
        for _, r in df.iterrows()
    ]
    ema_h = [{"time": int(r["time"]), "value": float(r["ema_high"])} for _, r in df.iterrows()]
    ema_l = [{"time": int(r["time"]), "value": float(r["ema_low"])} for _, r in df.iterrows()]

    series = [
        {
            "type": "Candlestick",
            "data": candles,
            "options": {
                "upColor": "#26a69a",
                "downColor": "#ef5350",
                "borderVisible": False,
                "wickUpColor": "#26a69a",
                "wickDownColor": "#ef5350"
            }
        },
        {"type": "Line", "data": ema_h, "options": {"color": "#000000", "lineWidth": 1}},
        {"type": "Line", "data": ema_l, "options": {"color": "#000000", "lineWidth": 1}},
    ]

    if show_mtf_emas:
        htf_map = {
            "1m": ["5m", "15m"],
            "5m": ["15m", "1H"],
            "15m": ["1H", "4H"],
            "1H": ["4H", "1D"],
            "4H": ["1D", "1W"],
            "1D": ["1W", "1M"]
        }
        htfs = htf_map.get(tf_str, [])
        colors = ["#1976D2", "#7B1FA2"]
        for i, htf in enumerate(htfs):
            df_h = fetch_candles(sym, htf, ema_period=ema_len, bars=100)
            if df_h is not None and not df_h.empty:
                merged = pd.merge_asof(
                    df[["time"]],
                    df_h[["time", "ema_high", "ema_low"]],
                    on="time",
                    direction="backward"
                ).dropna()
                h_pts = [{"time": int(r["time"]), "value": float(r["ema_high"])} for _, r in merged.iterrows()]
                l_pts = [{"time": int(r["time"]), "value": float(r["ema_low"])} for _, r in merged.iterrows()]
                c = colors[i % len(colors)]
                series.append({"type": "Line", "data": h_pts, "options": {"color": c, "lineWidth": 2}})
                series.append({"type": "Line", "data": l_pts, "options": {"color": c, "lineWidth": 2}})

    if show_hlines:
        last_spread = (df["ema_high"].iloc[-1] - df["ema_low"].iloc[-1]) * spread_mult
        step = get_round_step(last_spread)
        nearest = round(df["close"].iloc[-1] / step) * step
        start_t = int(df["time"].iloc[0])
        end_t = int(df["time"].iloc[-1])
        for s in range(-4, 5):
            lvl = nearest + (s * step)
            if lvl > 0:
                series.append({
                    "type": "Line",
                    "data": [
                        {"time": start_t, "value": float(lvl)},
                        {"time": end_t, "value": float(lvl)}
                    ],
                    "options": {"color": "rgba(0,0,0,0.35)", "lineWidth": 1, "lineStyle": 2}
                })

    opts = {
        "height": height,
        "layout": {"background": {"type": "solid", "color": "#FFFFFF"}, "textColor": "#191919"},
        "grid": {
            "vertLines": {"color": "rgba(197,203,206,0.4)"},
            "horzLines": {"color": "rgba(197,203,206,0.4)"}
        },
        "timeScale": {"timeVisible": True, "secondsVisible": False},
    }
    renderLightweightCharts([{"chart": opts, "series": series}], key=chart_key)

# ============================================================================
# TOP BAR & MULTI-CHART GRID (1, 2, 4, OR 8 CHARTS)
# ============================================================================
top_c1, top_c2 = st.columns([4, 1])
with top_c1:
    st.markdown("**Pro Multi-Chart** *(Tap top-left `>` for 2/4/8 chart grid & EMA settings)*")
with top_c2:
    if st.button("Refresh", use_container_width=True):
        st.cache_data.clear()

default_syms = [
    "OANDA:XAUUSD",
    "BINANCE:BTCUSDT",
    "FOREXCOM:EURUSD",
    "NSE:NIFTY",
    "BINANCE:ETHUSDT",
    "FOREXCOM:GBPUSD",
    "NSE:BANKNIFTY",
    "FOREXCOM:USDJPY"
]

all_tfs = list(TF_MAP.keys())

if grid_mode == "Same Symbol (Multi-Timeframe)":
    master_sym = st.text_input("Symbol (EXCHANGE:SYMBOL)", value="OANDA:XAUUSD").strip().upper()
    cols = st.columns(1 if num_charts == 1 else 2)
    for i in range(num_charts):
        with cols[i % len(cols)]:
            tf_sel = st.selectbox(f"Chart {i + 1} Timeframe", all_tfs, index=min(i, len(all_tfs) - 1), key=f"mtf_{i}")
            draw_chart(master_sym, tf_sel, chart_height, f"c_mtf_{i}_{master_sym}_{tf_sel}")
else:
    cols = st.columns(1 if num_charts == 1 else 2)
    for i in range(num_charts):
        with cols[i % len(cols)]:
            c1, c2 = st.columns([2, 1])
            with c1:
                sym_sel = st.text_input(f"Symbol {i + 1}", value=default_syms[i], key=f"sym_{i}").strip().upper()
            with c2:
                tf_sel = st.selectbox(f"TF {i + 1}", all_tfs, index=2, key=f"tf_{i}")
            draw_chart(sym_sel, tf_sel, chart_height, f"c_sym_{i}_{sym_sel}_{tf_sel}")
