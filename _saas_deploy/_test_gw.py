import asyncio
from app import gateway_api, venues


async def main():
    print("ping", await gateway_api.ping())
    v = venues.get_venue("bsc_pancake")
    q = await gateway_api.quote_router_swap(
        chain_network=v.chain_network,
        connector=v.connector,
        base_token="WBNB",
        quote_token="USDT",
        amount="0.001",
        side="SELL",
    )
    print("quote", q.get("amountOut"), q.get("price"))


asyncio.run(main())
