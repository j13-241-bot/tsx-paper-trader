"""
TSX Paper Trading Simulator - Streamlit (Cloud-ready, multi-ticker, CSV export, auto-refresh, password gate)

Features added:
- Multi-ticker portfolio support
- CSV export for orders & portfolio
- Auto-refresh using `streamlit-autorefresh` (configurable; defaults to 10 seconds)
- Simple login/password gate (credentials can be set in Streamlit Cloud secrets)

Files to deploy:
- paper_trader_tsx.py  (this file)
- requirements.txt     (see below)

Default demo credentials (change in Streamlit Cloud Secrets after deploy):
- USERNAME: demo
- PASSWORD: demo1234

Auto-refresh interval: 10 seconds (default)

How to run (Streamlit Cloud):
1. Create a GitHub repo and add `paper_trader_tsx.py` and `requirements.txt`.
2. On share.streamlit.io, create a new app from that repo and deploy.
3. To change credentials, go to your app's Settings > Secrets and set:
   USERNAME="yourname"
   PASSWORD="yourpass"

Notes:
- Uses yfinance for TSX prices (use ".TO" suffix, e.g., "RY.TO").
- This is a paper simulator (no real trades executed).
"""

import streamlit as st
from streamlit_autorefresh import st_autorefresh
import yfinance as yf
import pandas as pd
import numpy as np
import datetime
from dataclasses import dataclass
from typing import Dict, List, Optional
import io

# ---------------------- Config ----------------------
DEFAULT_USERNAME = 'demo'
DEFAULT_PASSWORD = 'demo1234'
AUTO_REFRESH_SECONDS = 10  # user requested 10 seconds

# ---------------------- Data classes ----------------------
@dataclass
class Position:
    ticker: str
    quantity: int
    avg_price: float
    realized_pl: float = 0.0


@dataclass
class Order:
    id: int
    timestamp: datetime.datetime
    ticker: str
    side: str  # 'BUY' or 'SELL'
    quantity: int
    price: Optional[float]  # None for market
    status: str  # 'OPEN', 'FILLED', 'CANCELLED'
    filled_price: Optional[float] = None


# ---------------------- Helper functions ----------------------
@st.cache_data(ttl=60)
def fetch_data(ticker: str, period: str = '1y', interval: str = '1d') -> pd.DataFrame:
    df = yf.download(ticker, period=period, interval=interval, progress=False)
    if df.empty:
        return pd.DataFrame()
    df = df[['Open', 'High', 'Low', 'Close', 'Volume']].copy()
    df.index = pd.to_datetime(df.index)
    return df


def get_last_price(ticker: str) -> Optional[float]:
    df = fetch_data(ticker, period='5d')
    if df.empty:
        return None
    return float(df['Close'].iloc[-1])


# ---------------------- Trading engine (session-based) ----------------------
if 'trader' not in st.session_state:
    st.session_state['trader'] = {
        'cash': 100000.0,
        'positions': {},  # ticker -> Position
        'history': [],    # list of Order
        'next_order_id': 1,
    }

trader = st.session_state['trader']


def place_market_order(ticker: str, side: str, quantity: int, executed_price: Optional[float] = None) -> Order:
    o = Order(id=trader['next_order_id'], timestamp=datetime.datetime.now(), ticker=ticker, side=side,
              quantity=quantity, price=None, status='OPEN')
    trader['next_order_id'] += 1

    if executed_price is None:
        executed_price = get_last_price(ticker)
        if executed_price is None:
            o.status = 'CANCELLED'
            trader['history'].append(o)
            raise ValueError(f'No market price available for {ticker}')

    total = executed_price * quantity
    if side == 'BUY':
        if total > trader['cash'] + 1e-8:
            o.status = 'CANCELLED'
            trader['history'].append(o)
            raise ValueError('Insufficient cash')
        trader['cash'] -= total
        pos = trader['positions'].get(ticker)
        if pos:
            new_qty = pos['quantity'] + quantity
            pos['avg_price'] = (pos['avg_price'] * pos['quantity'] + executed_price * quantity) / new_qty
            pos['quantity'] = new_qty
        else:
            trader['positions'][ticker] = Position(ticker=ticker, quantity=quantity, avg_price=executed_price)
        o.status = 'FILLED'
        o.filled_price = executed_price
    else:  # SELL
        pos = trader['positions'].get(ticker)
        if not pos or pos.quantity < quantity:
            o.status = 'CANCELLED'
            trader['history'].append(o)
            raise ValueError('Not enough shares to sell')
        revenue = executed_price * quantity
        trader['cash'] += revenue
        cost_basis = pos.avg_price * quantity
        realized = revenue - cost_basis
        pos.realized_pl += realized
        pos.quantity -= quantity
        if pos.quantity == 0:
            del trader['positions'][ticker]
        o.status = 'FILLED'
        o.filled_price = executed_price

    trader['history'].append(o)
    return o


# ---------------------- UI ----------------------
st.set_page_config(page_title='TSX Paper Trading Simulator', layout='wide')

# Auto-refresh widget (frontend ping to trigger rerun)
count = st_autorefresh(interval=AUTO_REFRESH_SECONDS * 1000, limit=None, key='autorefresh')

# --- SIMPLE LOGIN / PASSWORD GATE ---
st.sidebar.title('Login')
username_input = st.sidebar.text_input('Username')
password_input = st.sidebar.text_input('Password', type='password')

# read secrets if set in Streamlit Cloud
secrets_username = st.secrets.get('USERNAME') if hasattr(st, 'secrets') else None
secrets_password = st.secrets.get('PASSWORD') if hasattr(st, 'secrets') else None

REAL_USER = secrets_username if secrets_username else DEFAULT_USERNAME
REAL_PASS = secrets_password if secrets_password else DEFAULT_PASSWORD

if 'auth' not in st.session_state:
    st.session_state['auth'] = False

if not st.session_state['auth']:
    if st.sidebar.button('Login'):
        if username_input == REAL_USER and password_input == REAL_PASS:
            st.session_state['auth'] = True
            st.experimental_rerun()
        else:
            st.sidebar.error('Invalid credentials')
    st.sidebar.info('Default demo credentials: demo / demo1234 (change in app secrets)')
    st.stop()

# --- Main App ---
st.title('TSX Paper Trading Simulator (Cloud-ready)')

# Sidebar settings
with st.sidebar:
    st.header('Settings')
    initial_cash = st.number_input('Initial cash (CAD)', value=float(trader['cash']), step=1000.0)
    mode = st.selectbox('Mode', options=['Live-like paper trading', 'Backtest'])
    add_cash = st.number_input('Add cash (press Add to apply)', value=0.0)
    if st.button('Add'):
        trader['cash'] += float(add_cash)
        st.success(f'Added ${add_cash:.2f} to cash')

# Apply changed initial cash only on first run
if initial_cash != trader['cash'] and st.session_state.get('first_set', True):
    trader['cash'] = initial_cash
    st.session_state['first_set'] = False

# Columns: chart & snapshot
col1, col2 = st.columns([2, 1])

with col1:
    st.subheader('Market Chart (select ticker below)')
    ticker_input = st.text_input('TSX Ticker (use .TO suffix)', value='RY.TO')
    ticker = ticker_input.strip().upper()

    df = fetch_data(ticker, period='6mo')
    if df.empty:
        st.error(f'No market data found for {ticker}. Make sure to use .TO suffix (e.g., RY.TO).')
    else:
        st.line_chart(df['Close'])
        last_price = float(df['Close'].iloc[-1])
        st.metric('Last Close Price (CAD)', f"{last_price:.2f}")

with col2:
    st.subheader('Portfolio Snapshot')
    st.write(f"Cash: ${trader['cash']:,.2f}")
    if trader['positions']:
        pos_rows = []
        for t, p in trader['positions'].items():
            market = get_last_price(t)
            market = market if market is not None else np.nan
            mv = p.quantity * market
            unreal = p.quantity * (market - p.avg_price) if not np.isnan(market) else np.nan
            pos_rows.append({'ticker': t, 'quantity': p.quantity, 'avg_price': p.avg_price,
                             'market_price': market, 'market_value': mv, 'unrealized_pl': unreal, 'realized_pl': p.realized_pl})
        pos_df = pd.DataFrame(pos_rows)
        st.dataframe(pos_df)

        # Download portfolio CSV
        buf = io.StringIO()
        pos_df.to_csv(buf, index=False)
        st.download_button('Download Portfolio CSV', buf.getvalue(), file_name='portfolio.csv')
    else:
        st.write('No open positions')

# --- Place Order ---
st.markdown('---')
st.header('Place Order')
col_a, col_b, col_c = st.columns(3)
with col_a:
    side = st.selectbox('Side', ['BUY', 'SELL'])
    qty = st.number_input('Quantity (shares)', min_value=1, value=1, step=1)
with col_b:
    order_type = st.selectbox('Order Type', ['Market', 'Limit'])
    price = None
    if order_type == 'Limit':
        price = st.number_input('Limit price (CAD)', value=(last_price if 'last_price' in locals() else 0.0))
with col_c:
    if st.button('Submit Order'):
        try:
            if mode == 'Live-like paper trading':
                if order_type == 'Market':
                    o = place_market_order(ticker=ticker, side=side, quantity=int(qty))
                    st.success(f"Order filled at ${o.filled_price:.2f} — {o.quantity} {o.ticker} {o.side}")
                else:
                    # execute immediately if limit is reachable, otherwise add OPEN order to history
                    last = get_last_price(ticker)
                    if last is None:
                        st.error('No price available for ticker')
                    else:
                        reachable = (side == 'BUY' and price >= last) or (side == 'SELL' and price <= last)
                        if reachable:
                            o = place_market_order(ticker=ticker, side=side, quantity=int(qty), executed_price=price)
                            st.success(f"Limit order executed at ${o.filled_price:.2f}")
                        else:
                            o = Order(id=trader['next_order_id'], timestamp=datetime.datetime.now(), ticker=ticker, side=side,
                                      quantity=int(qty), price=price, status='OPEN')
                            trader['next_order_id'] += 1
                            trader['history'].append(o)
                            st.info('Limit order placed as OPEN in simulator history (no active matching).')
            else:
                st.warning('Use the Backtest panel to create dated orders and run the simulation.')
        except Exception as e:
            st.error(str(e))

# --- Order History ---
st.markdown('---')
st.header('Order History')
if trader['history']:
    hist_df = pd.DataFrame([{
        'id': h.id,
        'time': h.timestamp,
        'ticker': h.ticker,
        'side': h.side,
        'qty': h.quantity,
        'price': h.price if h.price is not None else 'MKT',
        'status': h.status,
        'filled_price': h.filled_price
    } for h in trader['history']])
    st.dataframe(hist_df.sort_values('time', ascending=False))

    # Download orders CSV
    out = io.StringIO()
    hist_df.to_csv(out, index=False)
    st.download_button('Download Orders CSV', out.getvalue(), file_name='orders.csv')
else:
    st.write('No orders yet')

# --- Backtest Panel ---
st.markdown('---')
st.header('Backtest Simulator')
with st.expander('Backtest: create dated orders and run'):
    bt_ticker = st.text_input('Backtest ticker (TSX .TO)', value=ticker, key='bt_ticker')
    start_date = st.date_input('Start date', value=datetime.date.today() - datetime.timedelta(days=365), key='start')
    end_date = st.date_input('End date', value=datetime.date.today(), key='end')

    if 'bt_orders' not in st.session_state:
        st.session_state['bt_orders'] = []

    bt_col1, bt_col2, bt_col3 = st.columns([2,2,1])
    with bt_col1:
        bt_side = st.selectbox('Side (BT)', ['BUY', 'SELL'], key='bt_side')
        bt_qty = st.number_input('Qty (BT)', min_value=1, value=1, step=1, key='bt_qty')
    with bt_col2:
        bt_type = st.selectbox('Type (BT)', ['Market', 'Limit'], key='bt_type')
        bt_price = None
        if bt_type == 'Limit':
            bt_price = st.number_input('Limit price (BT)', value=(last_price if 'last_price' in locals() else 0.0), key='bt_price')
    with bt_col3:
        bt_date = st.date_input('Execute on (BT)', value=datetime.date.today() - datetime.timedelta(days=30), key='bt_date')
        if st.button('Add BT Order'):
            o = Order(id=st.session_state.get('bt_next_id', 1), timestamp=datetime.datetime.combine(bt_date, datetime.time(12,0)),
                      ticker=bt_ticker, side=bt_side, quantity=int(bt_qty), price=(None if bt_type=='Market' else float(bt_price)), status='OPEN')
            st.session_state['bt_orders'].append(o)
            st.session_state['bt_next_id'] = o.id + 1

    if st.session_state['bt_orders']:
        st.write('Backtest Orders')
        bt_df = pd.DataFrame([{'id': o.id, 'date': o.timestamp.date(), 'ticker': o.ticker, 'side': o.side, 'qty': o.quantity, 'price': (o.price if o.price is not None else 'MKT'), 'status': o.status} for o in st.session_state['bt_orders']])
        st.dataframe(bt_df)
        if st.button('Run Backtest'):
            try:
                # simplified backtest: run per-ticker using only that ticker's prices and the provided orders
                bt_results = {}
                for o_ticker in set([o.ticker for o in st.session_state['bt_orders']]):
                    orders_for_t = [o for o in st.session_state['bt_orders'] if o.ticker == o_ticker]
                    df_hist = fetch_data(o_ticker, period='max')
                    df_hist = df_hist[(df_hist.index >= pd.to_datetime(start_date)) & (df_hist.index <= pd.to_datetime(end_date))]
                    if df_hist.empty:
                        st.error(f'No historical data for {o_ticker} in range')
                        continue
                    cash = 100000.0
                    positions = {}
                    ledger = []
                    order_queue = sorted(orders_for_t, key=lambda x: x.timestamp)
                    order_idx = 0
                    for date, row in df_hist.iterrows():
                        while order_idx < len(order_queue) and order_queue[order_idx].timestamp.date() <= date.date():
                            oo = order_queue[order_idx]
                            executed_price = None
                            if oo.price is None:
                                executed_price = float(row['Close'])
                            else:
                                if oo.side == 'BUY' and row['Low'] <= oo.price:
                                    executed_price = oo.price
                                elif oo.side == 'SELL' and row['High'] >= oo.price:
                                    executed_price = oo.price
                            if executed_price is not None and oo.status == 'OPEN':
                                if oo.side == 'BUY':
                                    total = executed_price * oo.quantity
                                    if total <= cash + 1e-8:
                                        cash -= total
                                        pos = positions.get(oo.ticker)
                                        if pos:
                                            new_qty = pos['quantity'] + oo.quantity
                                            pos['avg_price'] = (pos['avg_price'] * pos['quantity'] + executed_price * oo.quantity) / new_qty
                                            pos['quantity'] = new_qty
                                        else:
                                            positions[oo.ticker] = {'quantity': oo.quantity, 'avg_price': executed_price, 'realized_pl': 0.0}
                                        oo.status = 'FILLED'
                                        oo.filled_price = executed_price
                                    else:
                                        oo.status = 'CANCELLED'
                                else:
                                    pos = positions.get(oo.ticker)
                                    if pos and pos['quantity'] >= oo.quantity:
                                        revenue = executed_price * oo.quantity
                                        cash += revenue
                                        cost_basis = pos['avg_price'] * oo.quantity
                                        pos['realized_pl'] += (revenue - cost_basis)
                                        pos['quantity'] -= oo.quantity
                                        if pos['quantity'] == 0:
                                            del positions[oo.ticker]
                                        oo.status = 'FILLED'
                                        oo.filled_price = executed_price
                                    else:
                                        oo.status = 'CANCELLED'
                            order_idx += 1
                        pv = 0.0
                        for t, p in positions.items():
                            pv += p['quantity'] * float(row['Close'])
                        total_equity = cash + pv
                        ledger.append({'date': date, 'cash': cash, 'positions_value': pv, 'total_equity': total_equity})
                    bt_results[o_ticker] = pd.DataFrame(ledger).set_index('date')

                # show results for each ticker
                for tck, ldf in bt_results.items():
                    st.subheader(f'Backtest results - {tck}')
                    st.line_chart(ldf['total_equity'])
                    st.dataframe(ldf.tail(20))
            except Exception as e:
                st.error(str(e))
    else:
        st.write('No backtest orders created yet.')

st.markdown('---')
st.write('Tip: Use TSX tickers with ".TO" suffix (e.g., BNS.TO, RY.TO).')

# End of file
