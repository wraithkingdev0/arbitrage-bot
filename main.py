import os
import json
import requests
from dotenv import load_dotenv
from web3 import Web3
from pathlib import Path

load_dotenv()

RPC_URL = os.getenv("RPC_URL")
CONTRACT_ADDRESS = os.getenv("CONTRACT_ADDRESS")

ABI_PATH = Path(__file__).parent / "abi.json"

w3 = Web3(Web3.HTTPProvider(RPC_URL))
assert w3.is_connected(), "Ethereum RPC not connected"

with open(ABI_PATH) as f:
    abi = json.load(f)

contract = w3.eth.contract(
    address=Web3.to_checksum_address(CONTRACT_ADDRESS),
    abi=abi
)

def main():
    if (CONTRACT_ADDRESS == ""):
        print(f"contract address is null")

    state = contract.functions.get_state().call()
    collateral, debt, x0 = state

    bitcon_price = (requests.get(
        "https://api.binance.com/api/v3/ticker/price",
        params={"symbol": "BTCUSDT"}
    ).json())["price"]
    print(f"bitcoin price: {bitcon_price}")


    print("Collateral:", collateral)
    print("Debt:", debt)
    print("x0:", x0)

if __name__ == "__main__":
    main()
