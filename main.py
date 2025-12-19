import os
import json
import requests
from dataclasses import dataclass
from dotenv import load_dotenv
from web3 import Web3
from pathlib import Path

load_dotenv()

@dataclass
class CheckResult:
    ok: bool
    i: int | None
    in_amount: int | None
    reason: str
    debug: dict

RPC_URL = os.getenv("RPC_URL")
CONTRACT_ADDRESS = os.getenv("CONTRACT_ADDRESS")
PRIVATE_KEY = Path(__file__).parent / "privatekey"
SENDER = Web3.to_checksum_address(os.getenv("SENDER_ADDRESS"))
ABI_PATH = Path(__file__).parent / "abi.json"
AMM_ADDR = Web3.to_checksum_address(os.getenv("AMM_ADDR"))

w3 = Web3(Web3.HTTPProvider(RPC_URL))
assert w3.is_connected(), "Ethereum RPC not connected"

with open(ABI_PATH) as f:
    abi = json.load(f)

contract = w3.eth.contract(
    address=Web3.to_checksum_address(CONTRACT_ADDRESS),
    abi=abi
)

DECIMALS = 10**18

def d(x):
    return x / DECIMALS if isinstance(x, int) else x

def exchange_stable_to_collateral(
    in_amount,
    min_out,
    receiver=SENDER
):
    nonce = w3.eth.get_transaction_count(SENDER)

    tx = contract.functions.exchange(
        0,          # i: stablecoin
        1,          # j: collateral
        in_amount,
        min_out,
        receiver
    ).build_transaction({
        "from": SENDER,
        "nonce": nonce,
        "gas": 350_000,
        "maxFeePerGas": w3.to_wei("40", "gwei"),
        "maxPriorityFeePerGas": w3.to_wei("2", "gwei"),
        "chainId": 1,  # Ethereum mainnet
    })

    signed_tx = w3.eth.account.sign_transaction(tx, PRIVATE_KEY)
    tx_hash = w3.eth.send_raw_transaction(signed_tx.rawTransaction)

    print("TX sent:", tx_hash.hex())

    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    print("Status:", receipt.status)

    return tx_hash, receipt.status

def check_possibility(
    w3: Web3,
    amm_address: str,
    abi_path: str | Path,
    estimated_gas: int = 10**18,     # 1e18 = 1 "USD" in 18 decimals (crvUSD style)
    expected_profit: int = 10**18,   # 1e18 = 1 "USD"
) -> CheckResult:
    """
    Port of arbitrageFlex's decision logic (view-only).
    Returns whether an arb looks profitable and the direction (i) + amount (in_amount).
    """

    # Load ABI
    abi_path = Path(abi_path)
    abi = json.loads(abi_path.read_text())

    amm = w3.eth.contract(address=Web3.to_checksum_address(amm_address), abi=abi)

    # Read on-chain state
    collateral, debt, x0 = amm.functions.get_state().call()          # AMMState
    p_o, value = amm.functions.value_oracle().call()                # OraclizedValue
    fee = amm.functions.fee().call()                                # uint256 (1e18 = 100%)

    expected_delta = estimated_gas + expected_profit

    debug = {
        "collateral": collateral,
        "debt": debt,
        "x0": x0,
        "p_o": p_o,
        "value": value,
        "fee": fee,
        "estimated_gas": estimated_gas,
        "expected_profit": expected_profit,
        "expected_delta": expected_delta,
    }

    # Guard: x0 - debt must be non-negative in uint land
    if x0 < debt:
        return CheckResult(False, None, None, "Bad state: x0 < debt", debug)

    x_initial = x0 - debt

    # Case 1: debt > value => i = 0, in_amount = debt - value
    if debt > value:
        i = 0
        in_amount = debt - value

        # Vyper:
        # x = x_initial + in_amount
        # y = x_initial * collateral // x
        # y_out = (collateral - y) * (1e18 - fee) // 1e18
        x = x_initial + in_amount
        if x == 0:
            return CheckResult(False, i, in_amount, "Division by zero (x == 0)", debug)

        y = (x_initial * collateral) // x
        y_out = ((collateral - y) * (10**18 - fee)) // 10**18

        # assert (y_out * p_o // 1e18 > in_amount + expectedDelta)
        lhs = (y_out * p_o) // 10**18
        rhs = in_amount + expected_delta

        debug.update({"case": "debt>value", "x": x, "y": y, "y_out": y_out, "lhs": lhs, "rhs": rhs})

        if lhs > rhs:
            return CheckResult(True, i, in_amount, "OK", debug)
        return CheckResult(False, i, in_amount, "Not profitable (lhs <= rhs)", debug)

    # Case 2: debt <= value => i = 1
    else:
        i = 1

        # Vyper:
        # in_amount = v.value * 2 * 1e18 // v.p_o - collateral
        # NOTE: this can go negative in Python; in uint256 it would underflow/revert,
        # so we guard it explicitly.
        if p_o == 0:
            return CheckResult(False, i, None, "Bad oracle: p_o == 0", debug)

        in_amount_calc = (value * 2 * 10**18) // p_o
        in_amount = in_amount_calc - collateral

        if in_amount <= 0:
            debug.update({"case": "debt<=value", "in_amount_calc": in_amount_calc})
            return CheckResult(False, i, None, "in_amount <= 0 (would underflow/revert on-chain)", debug)

        # Vyper:
        # y = collateral + in_amount
        # x = x_initial * collateral // y
        # x_out = (x_initial - x) * (1e18 - fee) // 1e18
        y = collateral + in_amount
        if y == 0:
            return CheckResult(False, i, in_amount, "Division by zero (y == 0)", debug)

        x = (x_initial * collateral) // y
        x_out = ((x_initial - x) * (10**18 - fee)) // 10**18

        # assert(x_out > in_amount * p_o // 1e18 + expectedDelta)
        lhs = x_out
        rhs = ((in_amount * p_o) // 10**18) + expected_delta

        debug.update({"case": "debt<=value", "y": y, "x": x, "x_out": x_out, "lhs": lhs, "rhs": rhs})

        if lhs > rhs:
            return CheckResult(True, i, in_amount, "OK", debug)
        return CheckResult(False, i, in_amount, "Not profitable (lhs <= rhs)", debug)

def main():
    if (CONTRACT_ADDRESS == ""):
        print(f"contract address is null")

    # bitcon_price = (requests.get(
    #     "https://api.binance.com/api/v3/ticker/price",
    #     params={"symbol": "BTCUSDT"}
    # ).json())["price"]
    # print(f"bitcoin price: {bitcon_price}")

    res = check_possibility(w3, AMM_ADDR, "abi.json")
    print(f"res.ok: {res.ok}")
    print(f"res.i: {res.i}")
    print(f"res.in_amount: {res.in_amount}")
    print(f"res.reason: {res.reason}")

    debug_readable = {k: d(v) for k, v in res.debug.items()}

    print(f"debug_readable: {debug_readable}")

    # # dry run
    # out = contract.functions.exchange(
    #     0, 1, in_amount, min_out, SENDER
    # ).call({"from": SENDER})

    # print("Expected output:", out)

    # # write to the contract
    # tx_hash, success = exchange_stable_to_collateral()
    # print(f"tx_hash: {tx_hash}")
    # print(f"success: {success}")


if __name__ == "__main__":
    main()
