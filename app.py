import streamlit as st
import pandas as pd
import numpy as np
import math
import time
import json
import random
import string
import re
from websocket import create_connection
from streamlit_lightweight_charts import renderLightweightCharts

# ============================================================================
# PAGE CONFIG & STYLING
# ============================================================================
st.set_page_config(page_title="EMA 9 Channel Screener & Chart", layout="wide")

st.markdown("""
<style>
    .block-container { padding-top: 1rem; padding-bottom: 1rem; }
    div[data-testid="stDataFrame"] { width: 100%; }
</style>
""", unsafe_allow_html=True)

# ============================================================================
# TIMEFRAME MAPPING (TradingView WebSocket Resolution Strings)
# ============================================================================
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
# BUILT-IN DIRECT TRADINGVIEW WEBSOCKET DATA FETCHER (ZERO TVDATAFEED NEEDED)
# ============================================================================
def _gen_session(prefix):
    rand_str = "".join(random.choices(string.ascii_lowercase, k=12))
    return f"{prefix}_{rand_str}"

def _format_ws_msg(func, args):
    payload = json.dumps({"m": func, "p": args}, separators=(",", ":"))
    return f"~m~{len(payload)}~m~{payload}"

@st.cache_data(ttl=15)
def fetch_candles(full_sym, tf_str, ema_period=9, bars=150):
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

        # Extract candle arrays from WebSocket frames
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

# ============================================================================
# SIDEBAR: WATCHLIST & SCREENER CONDITIONS
# ============================================================================
st.sidebar.header("1. Watchlist (Unlimited Symbols)")
default_watchlist = """FOREXCOM:EURUSD
FOREXCOM:GBPUSD
FOREXCOM:USDJPY
OANDA:XAUUSD
BINANCE:BTCUSDT
BINANCE:ETHUSDT
BINANCE:SOLUSDT
NSE:NIFTY
NSE:BANKNIFTY
NSE:RELIANCE"""

watchlist_raw = st.sidebar.text_area("Enter EXCHANGE:SYMBOL (one per line)", value=default_watchlist, height=180)
symbols = [s.strip().upper() for s in watchlist_raw.splitlines() if ":" in s]

st.sidebar.header("2. Screener Conditions")
ema_len = st.sidebar.number_input("EMA Length", min_value=1, max_value=200, value=9)
data_mode = st.sidebar.selectbox("Candle Data Display", ["Both (Live & Closed)", "Live Only", "Closed Only"])
only_matches = st.sidebar.checkbox("Show Only Matching Symbols", value=False)

st.sidebar.subheader("Timeframe 1")
tf1 = st.sidebar.selectbox("TF 1", list(TF_MAP.keys()), index=4)
tf1_cond = st.sidebar.selectbox("TF 1 Price Condition", ["Any", "Outside Channel", "Inside Channel", "Above Channel", "Below Channel"], index=1)

st.sidebar.subheader("Timeframe 2")
tf2 = st.sidebar.selectbox("TF 2", list(TF_MAP.keys()), index=2)
tf2_cond = st.sidebar.selectbox("TF 2 Price Condition", ["Any", "Outside Channel", "Inside Channel", "Above Channel", "Below Channel"], index=2)

st.sidebar.subheader("Timeframe 3 (Optional Comparison)")
tf3 = st.sidebar.selectbox("TF 3", list(TF_MAP.keys()), index=1)
tf3_cond = st.sidebar.selectbox("TF 3 Price Condition", ["Any", "Outside Channel", "Inside Channel", "Above Channel", "Below Channel"], index=0)

chan_rel = st.sidebar.selectbox(
    "Channel Relation (TF 3 vs TF 2)",
    [
        "Any (Ignore)",
        "TF 3 Low < TF 2 Low",
        "TF 3 Low > TF 2 Low",
        "TF 3 High > TF 2 High",
        "TF 3 High < TF 2 High",
        "TF 3 Completely Inside TF 2",
        "TF 3 Completely Below TF 2",
        "TF 3 Completely Above TF 2",
        "TF 3 Half-In / Half-Out (Either Side)",
        "TF 3 Half-In / Half-Out (High In, Low Below)",
        "TF 3 Half-In / Half-Out (Low In, High Above)"
    ],
    index=0
)

st.sidebar.header("3. Chart Overlay Settings")
chart_tf = st.sidebar.selectbox("Active Chart Timeframe", list(TF_MAP.keys()), index=2)
show_mtf_emas = st.sidebar.checkbox("Show Higher TF EMA 9 Channels on Chart", value=True)
show_hlines = st.sidebar.checkbox("Show Round-Number Horizontal Lines", value=True)
spread_mult = st.sidebar.number_input("Horizontal Spread Multiplier", min_value=0.1, max_value=50.0, value=1.0, step=0.5)

# ============================================================================
# HELPER FUNCTIONS (MATCHING YOUR PINE SCRIPT LOGIC)
# ============================================================================
def eval_price(c, h, l, cond):
    if cond == "Any":
        return True
    if cond == "Outside Channel":
        return (c > h) or (c < l)
    if cond == "Inside Channel":
        return (c <= h) and (c >= l)
    if cond == "Above Channel":
        return c > h
    if cond == "Below Channel":
        return c < l
    return True

def eval_chan_rel(h2, l2, h3, l3, rel):
    if rel == "Any (Ignore)":
        return True
    h3_in = (h3 <= h2) and (h3 >= l2)
    l3_in = (l3 <= h2) and (l3 >= l2)
    half_low_below = h3_in and (l3 < l2)
    half_high_above = l3_in and (h3 > h2)

    if rel == "TF 3 Low < TF 2 Low":
        return l3 < l2
    if rel == "TF 3 Low > TF 2 Low":
        return l3 > l2
    if rel == "TF 3 High > TF 2 High":
        return h3 > h2
    if rel == "TF 3 High < TF 2 High":
        return h3 < h2
    if rel == "TF 3 Completely Inside TF 2":
        return (h3 <= h2) and (l3 >= l2)
    if rel == "TF 3 Completely Below TF 2":
        return h3 < l2
    if rel == "TF 3 Completely Above TF 2":
        return l3 > h2
    if rel == "TF 3 Half-In / Half-Out (Either Side)":
        return half_low_below or half_high_above
    if rel == "TF 3 Half-In / Half-Out (High In, Low Below)":
        return half_low_below
    if rel == "TF 3 Half-In / Half-Out (Low In, High Above)":
        return half_high_above
    return True

def get_round_step(spread):
    safe = max(spread, 1e-6)
    mag = math.pow(10, math.floor(math.log10(safe)))
    norm = safe / mag
    snapped = 1.0 if norm <= 1.4 else 2.0 if norm <= 2.2 else 2.5 if norm <= 3.5 else 5.0 if norm <= 7.0 else 10.0
    return snapped * mag

# ============================================================================
# INITIALIZE SESSION STATE
# ============================================================================
if "selected_symbol" not in st.session_state:
    st.session_state.selected_symbol = symbols[0] if symbols else "BINANCE:BTCUSDT"

col_hdr1, col_hdr2 = st.columns([3, 1])
with col_hdr1:
    st.subheader(f"Active Chart: {st.session_state.selected_symbol} ({chart_tf})")
with col_hdr2:
    if st.button("Refresh Live Data", use_container_width=True):
        st.cache_data.clear()

# ============================================================================
# PANE 1: INTERACTIVE CANDLESTICK CHART + EMA CHANNELS + HORIZONTAL LINES
# ============================================================================
df_chart = fetch_candles(st.session_state.selected_symbol, chart_tf, ema_period=ema_len, bars=200)

if df_chart is not None and len(df_chart) > 10:
    candles_data = [
        {
            "time": int(r["time"]),
            "open": float(r["open"]),
            "high": float(r["high"]),
            "low": float(r["low"]),
            "close": float(r["close"])
        }
        for _, r in df_chart.iterrows()
    ]

    ema_h_data = [{"time": int(r["time"]), "value": float(r["ema_high"])} for _, r in df_chart.iterrows()]
    ema_l_data = [{"time": int(r["time"]), "value": float(r["ema_low"])} for _, r in df_chart.iterrows()]

    series = [
        {
            "type": "Candlestick",
            "data": candles_data,
            "options": {
                "upColor": "#26a69a",
                "downColor": "#ef5350",
                "borderVisible": False,
                "wickUpColor": "#26a69a",
                "wickDownColor": "#ef5350"
            }
        },
        {
            "type": "Line",
            "data": ema_h_data,
            "options": {"color": "#000000", "lineWidth": 1, "title": f"{chart_tf} EMA H"}
        },
        {
            "type": "Line",
            "data": ema_l_data,
            "options": {"color": "#000000", "lineWidth": 1, "title": f"{chart_tf} EMA L"}
        },
    ]

    # Add Higher Timeframe EMA Channels
    if show_mtf_emas:
        htf_list = []
        if chart_tf == "1m":
            htf_list = ["5m", "15m"]
        elif chart_tf == "5m":
            htf_list = ["15m", "1H"]
        elif chart_tf == "15m":
            htf_list = ["1H", "4H"]
        elif chart_tf == "1H":
            htf_list = ["4H", "1D"]
        elif chart_tf == "4H":
            htf_list = ["1D", "1W"]
        elif chart_tf == "1D":
            htf_list = ["1W", "1M"]

        colors = ["#1976D2", "#7B1FA2"]
        for idx, htf in enumerate(htf_list):
            df_htf = fetch_candles(st.session_state.selected_symbol, htf, ema_period=ema_len, bars=100)
            if df_htf is not None and not df_htf.empty:
                merged = pd.merge_asof(
                    df_chart[["time"]],
                    df_htf[["time", "ema_high", "ema_low"]],
                    on="time",
                    direction="backward"
                ).dropna()
                h_pts = [{"time": int(r["time"]), "value": float(r["ema_high"])} for _, r in merged.iterrows()]
                l_pts = [{"time": int(r["time"]), "value": float(r["ema_low"])} for _, r in merged.iterrows()]
                col = colors[idx % len(colors)]
                series.append({
                    "type": "Line",
                    "data": h_pts,
                    "options": {"color": col, "lineWidth": 2, "title": f"{htf} EMA H"}
                })
                series.append({
                    "type": "Line",
                    "data": l_pts,
                    "options": {"color": col, "lineWidth": 2, "title": f"{htf} EMA L"}
                })

    # Add Round-Number Horizontal Lines
    if show_hlines:
        last_spread = (df_chart["ema_high"].iloc[-1] - df_chart["ema_low"].iloc[-1]) * spread_mult
        step = get_round_step(last_spread)
        last_close = df_chart["close"].iloc[-1]
        nearest = round(last_close / step) * step
        start_t = int(df_chart["time"].iloc[0])
        end_t = int(df_chart["time"].iloc[-1])
        for s in range(-4, 5):
            lvl = nearest + (s * step)
            if lvl > 0:
                h_pts = [
                    {"time": start_t, "value": float(lvl)},
                    {"time": end_t, "value": float(lvl)}
                ]
                series.append({
                    "type": "Line",
                    "data": h_pts,
                    "options": {"color": "rgba(0,0,0,0.35)", "lineWidth": 1, "lineStyle": 2}
                })

    chart_options = {
        "height": 440,
        "layout": {"background": {"type": "solid", "color": "#FFFFFF"}, "textColor": "#191919"},
        "grid": {
            "vertLines": {"color": "rgba(197, 203, 206, 0.4)"},
            "horzLines": {"color": "rgba(197, 203, 206, 0.4)"}
        },
        "timeScale": {"timeVisible": True, "secondsVisible": False},
    }

    renderLightweightCharts(
        [{"chart": chart_options, "series": series}],
        key=f"chart_{st.session_state.selected_symbol}_{chart_tf}"
    )
else:
    st.warning(f"Waiting for data on {st.session_state.selected_symbol}. Click 'Refresh Live Data' if symbol just loaded.")

st.divider()

# ============================================================================
# PANE 2: SEPARATE SCREENER TABLE PANE (CLICKABLE ROWS)
# ============================================================================
st.subheader("Watchlist Screener (Click Any Row to Open Chart)")

results = []
need_tf3 = (tf3_cond != "Any") or (chan_rel != "Any (Ignore)")

with st.spinner("Scanning watchlist..."):
    for sym in symbols:
        d1 = fetch_candles(sym, tf1, ema_period=ema_len, bars=30)
        d2 = fetch_candles(sym, tf2, ema_period=ema_len, bars=30)
        d3 = fetch_candles(sym, tf3, ema_period=ema_len, bars=30) if need_tf3 else d2

        if d1 is None or d2 is None or d3 is None or len(d1) < 2 or len(d2) < 2 or len(d3) < 2:
            continue

        # Live (-1) & Closed (-2) Values
        live_p1 = eval_price(d1["close"].iloc[-1], d1["ema_high"].iloc[-1], d1["ema_low"].iloc[-1], tf1_cond)
        live_p2 = eval_price(d2["close"].iloc[-1], d2["ema_high"].iloc[-1], d2["ema_low"].iloc[-1], tf2_cond)
        live_p3 = eval_price(d3["close"].iloc[-1], d3["ema_high"].iloc[-1], d3["ema_low"].iloc[-1], tf3_cond)
        live_rel = eval_chan_rel(
            d2["ema_high"].iloc[-1], d2["ema_low"].iloc[-1],
            d3["ema_high"].iloc[-1], d3["ema_low"].iloc[-1],
            chan_rel
        )
        live_match = live_p1 and live_p2 and live_p3 and live_rel

        closed_p1 = eval_price(d1["close"].iloc[-2], d1["ema_high"].iloc[-2], d1["ema_low"].iloc[-2], tf1_cond)
        closed_p2 = eval_price(d2["close"].iloc[-2], d2["ema_high"].iloc[-2], d2["ema_low"].iloc[-2], tf2_cond)
        closed_p3 = eval_price(d3["close"].iloc[-2], d3["ema_high"].iloc[-2], d3["ema_low"].iloc[-2], tf3_cond)
        closed_rel = eval_chan_rel(
            d2["ema_high"].iloc[-2], d2["ema_low"].iloc[-2],
            d3["ema_high"].iloc[-2], d3["ema_low"].iloc[-2],
            chan_rel
        )
        closed_match = closed_p1 and closed_p2 and closed_p3 and closed_rel

        active_match = (
            live_match if data_mode == "Live Only"
            else closed_match if data_mode == "Closed Only"
            else (live_match or closed_match)
        )

        if not only_matches or active_match:
            row_dict = {
                "Symbol": sym,
                "Price": round(float(d2["close"].iloc[-1]), 5),
            }
            if data_mode in ["Both (Live & Closed)", "Live Only"]:
                row_dict["Live"] = "MATCH" if live_match else "—"
            if data_mode in ["Both (Live & Closed)", "Closed Only"]:
                row_dict["Closed"] = "MATCH" if closed_match else "—"
            results.append(row_dict)

        time.sleep(0.05)

if results:
    df_res = pd.DataFrame(results)
    event = st.dataframe(
        df_res,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        height=320
    )
    if event and event.selection and len(event.selection.rows) > 0:
        clicked_idx = event.selection.rows[0]
        clicked_sym = df_res.iloc[clicked_idx]["Symbol"]
        if clicked_sym != st.session_state.selected_symbol:
            st.session_state.selected_symbol = clicked_sym
            st.rerun()
else:
    st.info("No symbols matched the current filter criteria.")
