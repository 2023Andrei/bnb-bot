import os
import json
import time
import requests
from web3 import Web3
from dotenv import load_dotenv

load_dotenv()
with open('config.json') as f:
    config = json.load(f)

w3 = Web3(Web3.HTTPProvider(config['rpc_url']))
assert w3.is_connected(), "Не удалось подключиться к BSC"

def load_abi(path):
    with open(path) as f:
        return json.load(f)

router = w3.eth.contract(address=config['router_address'], abi=load_abi('abi/router.json'))
usdt_contract = w3.eth.contract(address=config['token_in'], abi=load_abi('abi/usdt.json'))
wbnb_contract = w3.eth.contract(address=config['token_out'], abi=load_abi('abi/wbnb.json'))

private_key = os.getenv('PRIVATE_KEY')
wallet_address = os.getenv('WALLET_ADDRESS')

def get_balance(token_address):
    if token_address == config['token_out']:
        return w3.fromWei(w3.eth.get_balance(wallet_address), 'ether')
    else:
        contract = w3.eth.contract(address=token_address, abi=load_abi('abi/usdt.json'))
        return w3.fromWei(contract.functions.balanceOf(wallet_address).call(), 'mwei')

def get_price():
    try:
        amount_out = router.functions.getAmountsOut(
            w3.toWei(1, 'mwei'),
            [config['token_in'], config['token_out']]
        ).call()
        bnb_per_usdt = w3.fromWei(amount_out[1], 'ether')
        return 1 / bnb_per_usdt
    except Exception as e:
        print(f"🔴 Ошибка цены: {e}")
        return None

def get_rsi():
    url = "https://api.binance.com/api/v3/klines"
    params = {'symbol': 'BNBUSDT', 'interval': '1h', 'limit': 100}
    try:
        data = requests.get(url, params=params).json()
        closes = [float(c[4]) for c in data]

        deltas = [closes[i] - closes[i-1] for i in range(1, len(closes))]
        gains = [d if d > 0 else 0 for d in deltas]
        losses = [-d if d < 0 else 0 for d in deltas]

        avg_gain = sum(gains[:14]) / 14
        avg_loss = sum(losses[:14]) / 14

        if avg_loss == 0:
            avg_loss = 0.001

        for i in range(14, len(deltas)):
            avg_gain = (avg_gain * 13 + gains[i]) / 14
            avg_loss = (avg_loss * 13 + losses[i]) / 14

        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))
        return rsi
    except Exception as e:
        print(f"🔴 Ошибка RSI: {e}")
        return 70

def swap_usdt_to_bnb(amount_usdt):
    amount = int(amount_usdt * 1_000_000)
    nonce = w3.eth.get_transaction_count(wallet_address)
    try:
        approve_tx = usdt_contract.functions.approve(
            config['router_address'],
            amount
        ).build_transaction({
            'chainId': config['chain_id'],
            'gas': 100000,
            'gasPrice': w3.toWei('5', 'gwei'),
            'nonce': nonce,
        })
        signed = w3.eth.account.sign_transaction(approve_tx, private_key)
        hash = w3.eth.send_raw_transaction(signed.rawTransaction)
        w3.eth.wait_for_transaction_receipt(hash)
        print("✅ Одобрение USDT")
    except Exception as e:
        print(f"🔴 Approve ошибка: {e}")
        return None

    deadline = int(time.time()) + 1000
    path = [config['token_in'], config['token_out']]
    try:
        swap_tx = router.functions.swapExactTokensForTokens(
            amount,
            1,
            path,
            wallet_address,
            deadline
        ).build_transaction({
            'chainId': config['chain_id'],
            'gas': 250000,
            'gasPrice': w3.toWei('5', 'gwei'),
            'nonce': w3.eth.get_transaction_count(wallet_address),
        })
        signed = w3.eth.account.sign_transaction(swap_tx, private_key)
        hash = w3.eth.send_raw_transaction(signed.rawTransaction)
        print(f"🚀 Покупка BNB: {hash.hex()}")
        return hash
    except Exception as e:
        print(f"🔴 Ошибка свопа: {e}")
        return None

def swap_bnb_to_usdt(amount_bnb):
    amount = w3.toWei(amount_bnb, 'ether')
    nonce = w3.eth.get_transaction_count(wallet_address)
    try:
        approve_tx = wbnb_contract.functions.approve(
            config['router_address'],
            amount
        ).build_transaction({
            'chainId': config['chain_id'],
            'gas': 100000,
            'gasPrice': w3.toWei('5', 'gwei'),
            'nonce': nonce,
        })
        signed = w3.eth.account.sign_transaction(approve_tx, private_key)
        hash = w3.eth.send_raw_transaction(signed.rawTransaction)
        w3.eth.wait_for_transaction_receipt(hash)
        print("✅ Одобрение WBNB")
    except Exception as e:
        print(f"🔴 Approve BNB ошибка: {e}")
        return None

    deadline = int(time.time()) + 1000
    path = [config['token_out'], config['token_in']]
    try:
        swap_tx = router.functions.swapExactTokensForTokens(
            amount,
            1,
            path,
            wallet_address,
            deadline
        ).build_transaction({
            'chainId': config['chain_id'],
            'gas': 250000,
            'gasPrice': w3.toWei('5', 'gwei'),
            'nonce': w3.eth.get_transaction_count(wallet_address),
        })
        signed = w3.eth.account.sign_transaction(swap_tx, private_key)
        hash = w3.eth.send_raw_transaction(signed.rawTransaction)
        print(f"🔻 Продажа BNB: {hash.hex()}")
        return hash
    except Exception as e:
        print(f"🔴 Ошибка продажи: {e}")
        return None

def main():
    last_buy_price = None
    in_position = False
    print("🤖 Бот запущен. Ожидание сигналов...")

    while True:
        try:
            price = get_price()
            if not price:
                time.sleep(10)
                continue

            rsi = get_rsi()
            usdt = get_balance(config['token_in'])
            bnb = get_balance(config['token_out'])

            print(f"📊 Цена: ${price:.2f}, RSI: {rsi:.2f}, BNB: {bnb:.4f}, USDT: {usdt:.2f}")

            if rsi < config['rsi_oversold'] and not in_position and usdt >= config['amount_usdt']:
                print("✅ Перепроданность → покупаем")
                swap_usdt_to_bnb(config['amount_usdt'])
                last_buy_price = price
                in_position = True

            elif rsi > config['rsi_overbought'] and in_position and bnb > 0.001:
                print("🎯 Перекупленность → продаём")
                swap_bnb_to_usdt(bnb * 0.95)
                in_position = False

            elif in_position and last_buy_price and price < last_buy_price * (1 - config['stop_loss_pct']/100):
                print(f"🚨 Стоп-лосс ({config['stop_loss_pct']}%)")
                swap_bnb_to_usdt(bnb * 0.95)
                in_position = False

            time.sleep(config['check_interval'])

        except Exception as e:
            print(f"🔴 Ошибка: {e}")
            time.sleep(60)

if __name__ == "__main__":
    main()
