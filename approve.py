import os
import json
from pathlib import Path
from dotenv import load_dotenv
from web3 import Web3

load_dotenv()

RPC_URL = os.getenv("RPC_URL")
CONTRACT_ADDRESS = os.getenv("CONTRACT_ADDRESS")
STABLECOIN_CONTRACT_ADDRESS = os.getenv("STABLECOIN_CONTRACT_ADDRESS")
COLLATERAL_CONTRACT_ADDRESS = os.getenv("COLLATERAL_CONTRACT_ADDRESS")
SENDER = Web3.to_checksum_address(os.getenv("SENDER_ADDRESS"))

PRIVATE_KEY_PATH = Path(__file__).parent / "privatekey"
ABI_PATH = Path(__file__).parent / "erc20_abi.json"

MAX_UINT256 = (1 << 256) - 1

w3 = Web3(Web3.HTTPProvider(RPC_URL))
assert w3.is_connected(), "Ethereum RPC not connected"

# Load private key from file (strip whitespace/newlines)
PRIVATE_KEY = PRIVATE_KEY_PATH.read_text().strip()
assert PRIVATE_KEY.startswith("0x"), "Private key must start with 0x"

# Load ERC20 ABI
with open(ABI_PATH) as f:
    erc20_abi = json.load(f)

stablecoin = w3.eth.contract(
    address=Web3.to_checksum_address(STABLECOIN_CONTRACT_ADDRESS),
    abi=erc20_abi
)
collateral = w3.eth.contract(
    address=Web3.to_checksum_address(COLLATERAL_CONTRACT_ADDRESS),
    abi=erc20_abi
)

SPENDER = Web3.to_checksum_address(CONTRACT_ADDRESS)

def send_approve_if_needed(token_contract, token_name: str):
    current = token_contract.functions.allowance(SENDER, SPENDER).call()

    if current >= MAX_UINT256 // 2:
        print(f"{token_name}: allowance already high, skip approve")
        return None

    nonce = w3.eth.get_transaction_count(SENDER)
    base_fee = w3.eth.get_block("latest").baseFeePerGas

    tx = token_contract.functions.approve(SPENDER, MAX_UINT256).build_transaction({
        "from": SENDER,
        "nonce": nonce,
        "chainId": 1,  # Ethereum mainnet
        "gas": 80_000,
        "maxPriorityFeePerGas": w3.to_wei(2, "gwei"),
        "maxFeePerGas": base_fee * 2 + w3.to_wei(2, "gwei"),
    })

    signed = w3.eth.account.sign_transaction(tx, PRIVATE_KEY)
    tx_hash = w3.eth.send_raw_transaction(signed.rawTransaction)

    print(f"{token_name}: approve sent -> {tx_hash.hex()}")
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    print(f"{token_name}: status={receipt.status}")
    return tx_hash

def main():
    # basic config validation
    for k, v in {
        "RPC_URL": RPC_URL,
        "CONTRACT_ADDRESS": CONTRACT_ADDRESS,
        "STABLECOIN_CONTRACT_ADDRESS": STABLECOIN_CONTRACT_ADDRESS,
        "COLLATERAL_CONTRACT_ADDRESS": COLLATERAL_CONTRACT_ADDRESS,
    }.items():
        if not v:
            raise ValueError(f"{k} is empty")

    # 1) approve stablecoin
    send_approve_if_needed(stablecoin, "Stablecoin")

    # 2) approve collateral
    # nonce must be refreshed because previous tx used it
    send_approve_if_needed(collateral, "Collateral")

if __name__ == "__main__":
    main()
