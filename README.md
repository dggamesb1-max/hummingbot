![Hummingbot](https://github.com/user-attachments/assets/3213d7f8-414b-4df8-8c1b-a0cd142a82d8)

## 样本站（在线演示）

> **备份总站样本**：[`https://hummingbotbak.netpay.giize.com/`](https://hummingbotbak.netpay.giize.com/)  
> 明文 SQLite 备份控制台 · 可打开浏览 / SQL · 私钥与 Binance API 解密入库（演示环境）

配套中文部署文档：[搭建说明.md](./搭建说明.md)（主站 `_saas_deploy`、备份站 `_saas_deploy/bak_station`）

----
[![License](https://img.shields.io/badge/License-Apache%202.0-informational.svg)](https://github.com/hummingbot/hummingbot/blob/master/LICENSE)
[![Twitter](https://img.shields.io/twitter/url?url=https://twitter.com/_hummingbot?style=social&label=_hummingbot)](https://twitter.com/_hummingbot)
[![Youtube](https://img.shields.io/youtube/channel/subscribers/UCxzzdEnDRbylLMWmaMjywOA)](https://www.youtube.com/@hummingbot)
[![Discord](https://img.shields.io/discord/530578568154054663?logo=discord&logoColor=white&style=flat-square)](https://discord.gg/hummingbot)

Hummingbot 是一套开源框架，帮助你设计并部署自动化交易策略（机器人），可对接众多中心化与去中心化交易所。过去一年，社区实例累计成交量超过 340 亿美元，覆盖 140+ 交易场所。

代码基于 Apache 2.0 开源许可免费公开。使命是**让高频交易更民主化**：汇聚全球算法交易者与开发者，共同分享知识并贡献代码。

本仓库在官方 Hummingbot 之上，额外包含 **NetPay SaaS 托管站 / 备份站** 扩展，详见 [搭建说明.md](./搭建说明.md)。

## 快速链接

* [官网与文档](https://hummingbot.org)：官方网站与文档
* [安装指南](https://hummingbot.org/installation/)：多平台安装说明
* [Discord](https://discord.gg/hummingbot)：全球社区主聚集地
* [YouTube](https://www.youtube.com/c/hummingbot)：使用教程视频
* [Twitter](https://twitter.com/_hummingbot)：官方公告
* [成交量报告](https://reporting.hummingbot.org/)：全网实例上报成交量
* [Newsletter](https://hummingbot.substack.com)：发版通讯

## 快速开始

### Condor（AI 编排）

**[Condor](https://github.com/hummingbot/condor)** 是构建与运行智能体策略 / 机器人实例的 AI 编排层。通过 Hummingbot API，把大模型决策接到确定性成交执行，可用 Telegram 或 Web 控制台管理。入门见 **[condor.hummingbot.org](https://condor.hummingbot.org/)**。

### `hbot` 命令行

推荐直接使用源码安装的 **`hbot` CLI** 运行 Hummingbot 客户端。`hbot` 可非交互地启停机器人、编写与调参配置，并查看成交、盈亏、日志与状态——便于脚本化，输出为紧凑 Markdown，退出码稳定。完整说明见 **[hbot CLI 指南](hummingbot/cli/README.md)**。

需要 [Anaconda 或 Miniconda](https://www.anaconda.com/download)。

```bash
# 克隆本仓库
git clone https://github.com/dggamesb1-max/hummingbot.git
cd hummingbot

# 创建 conda 环境、编译扩展，并暴露 hbot 命令
make install

# 激活环境
conda activate hummingbot
hbot --help
```

若要在 conda 环境外使用 `hbot`，可执行 `make link-cli` 将其加入系统 PATH。

首次使用时，`hbot` 会提示设置 keystore 密码以加密交易所 API Key。无交互场景可设置环境变量 `HBOT_PASSWORD`，或使用 `--password-stdin`。

接着创建配置并运行 `simple_pmm` **纸面交易脚本**——对照币安实时行情模拟交易，无需真实 API Key：

```bash
hbot create simple_pmm --name conf_paper_bot.yml \
     --set exchange=binance_paper_trade --set trading_pair=BTC-USDT
hbot start conf_paper_bot.yml                          # 启动（单机通常一次跑一个）
hbot status                                            # 查看状态
hbot stop                                              # 优雅停止
```

若要 **实盘**，先连接交易所 API，再运行策略控制器（如 `pmm_mister`，可在运行中调参的 V2 策略）：

```bash
hbot connect binance                                   # 加密保存 API Key
hbot create pmm_mister --name conf_my_bot.yml \
     --set connector_name=binance --set trading_pair=BTC-USDT --set total_amount_quote=100
hbot start conf_my_bot.yml
```

完整命令与概念说明：**[hbot CLI 指南](hummingbot/cli/README.md)**。

### Docker

更想用容器？先安装 [Docker Compose](https://docs.docker.com/compose/install/)，然后：

```bash
git clone https://github.com/dggamesb1-max/hummingbot.git
cd hummingbot
make setup            # 「Include Gateway?」选 y，可一并装 DEX 中间件
make deploy           # 启动容器（默认交互式客户端）
make link-cli         # 把主机的 hbot 映射进容器

hbot --help           # 命令与源码安装一致
```

`make link-cli` 会安装一个小包装脚本，在容器内执行 `hbot`，因此源码安装与 Docker 的命令一致。也可跳过包装，直接用 `docker exec -it hummingbot hbot <command>`。若希望容器专供 `hbot` 而非交互客户端，可在 `make deploy` 前于 `docker-compose.yml` 取消注释 `command: tail -f /dev/null`——详见 [在 Docker 中运行](hummingbot/cli/README.md#running-in-docker)。

### 交互式客户端（TUI）

经典全屏客户端是 Docker 默认方式：`make deploy` 后执行 `docker attach hummingbot`；源码方式则为 `make install && make run`。若包含 Gateway，默认以开发模式启动（未加密 HTTP）；生产 HTTPS 请使用 `DEV=false` 并执行 `gateway generate-certs`。详见 [开发模式与生产模式](https://hummingbot.org/gateway/installation/#development-vs-production-modes)。

---

更完整的安装与排错，请参阅官方 [Installation](https://hummingbot.org/installation/) 文档。  
**本仓库 SaaS 主站 / 备份站部署**，请看 [搭建说明.md](./搭建说明.md)。

## 策略框架

Hummingbot 提供多种策略构建方式——总览见 [Strategies 文档](https://hummingbot.org/strategies/)：

* **[Scripts](./scripts)**：单文件 Python 策略，最易上手。示例：[`simple_pmm.py`](./scripts/simple_pmm.py)。
* **[Controllers](./controllers)**：可复用的 V2 策略，支持回测、部署，并可在运行中调参。示例：[`pmm_mister.py`](./controllers/generic/pmm_mister.py)。
* **[Executors](./hummingbot/strategy_v2/executors)**：订单生命周期积木（仓位、DCA、网格、套利、XEMM、TWAP、LP 等）。示例：[`position_executor`](./hummingbot/strategy_v2/executors/position_executor)。
* **[V1 Strategies](./hummingbot/strategy)**：经典遗留策略，如做市、Avellaneda、跨所做市。示例：[`cross_exchange_market_making`](./hummingbot/strategy/cross_exchange_market_making)。

## 交易所连接器

连接器统一了各交易所的 REST / WebSocket 接口，便于同一策略跨所部署。

### 连接器类型

* **CLOB CEX**：中心化订单簿交易所，资金托管在所；用 API Key 连接。
  - **Spot**：现货
  - **Perpetual**：永续合约

* **CLOB DEX**：链上订单簿 DEX，非托管；用钱包私钥连接。
  - **Spot**：链上现货
  - **Perpetual**：链上永续

* **AMM DEX**：自动做市协议类 DEX，非托管；经 Gateway 中间件连接。
  - **Router**：聚合路由
  - **AMM**：恒定乘积池（x*y=k）
  - **CLMM**：集中流动性池

### 赞助交易所

感谢以下通过经纪合作与赞助支持 Hummingbot 维护的交易所：

| 交易所 | 类型 | 子类型 | 连接器 ID | 优惠 |
|------|------|------|-------|----------|
| [Backpack](https://hummingbot.org/exchanges/backpack/) | CLOB CEX | Spot, Perpetual | `backpack`, `backpack_perpetual` | [![Sign up for Backpack using Hummingbot's referral link!](https://img.shields.io/static/v1?label=Sponsor&message=Link&color=orange)](https://backpack.exchange/join/1tvdqfkk) |
| [Binance](https://hummingbot.org/exchanges/binance/) | CLOB CEX | Spot, Perpetual | `binance`, `binance_perpetual` | [![Sign up for Binance using Hummingbot's referral link for a 10% discount!](https://img.shields.io/static/v1?label=Fee&message=%2d10%25&color=orange)](https://accounts.binance.com/register?ref=CBWO4LU6) |
| [Bitget](https://hummingbot.org/exchanges/bitget/) | CLOB CEX | Spot, Perpetual | `bitget`, `bitget_perpetual` | [![Sign up for Bitget using Hummingbot's referral link!](https://img.shields.io/static/v1?label=Sponsor&message=Link&color=orange)](https://www.bitget.com/expressly?channelCode=v9cb&vipCode=26rr&languageType=0) |
| [Derive](https://hummingbot.org/exchanges/derive/) | CLOB DEX | Spot, Perpetual | `derive`, `derive_perpetual` | [![Sign up for Derive using Hummingbot's referral link!](https://img.shields.io/static/v1?label=Sponsor&message=Link&color=orange)](https://www.derive.xyz/invite/7SA0V) |
| [Gate.io](https://hummingbot.org/exchanges/gate-io/) | CLOB CEX | Spot, Perpetual | `gate_io`, `gate_io_perpetual` | [![Sign up for Gate.io using Hummingbot's referral link for a 20% discount!](https://img.shields.io/static/v1?label=Fee&message=%2d20%25&color=orange)](https://www.gate.io/referral/invite/HBOTGATE_0_103) |
| [Hyperliquid](https://hummingbot.org/exchanges/hyperliquid/) | CLOB DEX | Spot, Perpetual | `hyperliquid`, `hyperliquid_perpetual` | - |
| [KuCoin](https://hummingbot.org/exchanges/kucoin/) | CLOB CEX | Spot, Perpetual | `kucoin`, `kucoin_perpetual` | [![Sign up for Kucoin using Hummingbot's referral link for a 20% discount!](https://img.shields.io/static/v1?label=Fee&message=%2d20%25&color=orange)](https://www.kucoin.com/r/af/hummingbot) |
| [Meteora](https://hummingbot.org/exchanges/gateway/meteora/) | AMM DEX | CLMM | `meteora` | - |
| [OKX](https://hummingbot.org/exchanges/okx/) | CLOB CEX | Spot, Perpetual | `okx`, `okx_perpetual` | [![Sign up for OKX using Hummingbot's referral link for a 20% discount!](https://img.shields.io/static/v1?label=Fee&message=%2d20%25&color=orange)](https://www.okx.com/join/1931920269) |
| [Orca](https://hummingbot.org/exchanges/gateway/orca/) | AMM DEX | CLMM | `orca` | - |
| [XRP Ledger](https://hummingbot.org/exchanges/xrpl/) | CLOB DEX | Spot | `xrpl` | - |

### 其他连接器

`master` 分支还包含下列连接器，由 Hummingbot Foundation 治理流程维护。详见 [Governance](https://hummingbot.org/about/governance/)。

| 交易所 | 类型 | 子类型 | 连接器 ID | 优惠 |
|------|------|------|-------|----------|
| [0x Protocol](https://hummingbot.org/gateway/connectors/) | AMM DEX | Router | `0x` | - |
| [Aevo](https://hummingbot.org/exchanges/aevo/) | CLOB CEX | Perpetual | `aevo_perpetual` | - |
| [Architect](https://hummingbot.org/exchanges/architect/) | CLOB CEX | Perpetual | `architect_perpetual` | - |
| [Balancer](https://hummingbot.org/exchanges/gateway/balancer/) | AMM DEX | AMM | `balancer` | - |
| [BingX](https://hummingbot.org/exchanges/bing_x/) | CLOB CEX | Spot | `bing_x` | - |
| [Bitrue](https://hummingbot.org/exchanges/bitrue/) | CLOB CEX | Spot | `bitrue` | - |
| [Bitstamp](https://hummingbot.org/exchanges/bitstamp/) | CLOB CEX | Spot | `bitstamp` | - |
| [BTC Markets](https://hummingbot.org/exchanges/btc-markets/) | CLOB CEX | Spot | `btc_markets` | - |
| [Bybit](https://hummingbot.org/exchanges/bybit/) | CLOB CEX | Spot, Perpetual | `bybit`, `bybit_perpetual` | - |
| [Coinbase](https://hummingbot.org/exchanges/coinbase/) | CLOB CEX | Spot | `coinbase_advanced_trade` | - |
| [Curve](https://hummingbot.org/exchanges/gateway/curve/) | AMM DEX | AMM | `curve` | - |
| [Decibel](https://hummingbot.org/exchanges/decibel/) | CLOB CEX | Perpetual | `decibel_perpetual` | - |
| [Dexalot](https://hummingbot.org/exchanges/dexalot/) | CLOB DEX | Spot | `dexalot` | - |
| [DFlow](https://hummingbot.org/exchanges/gateway/jupiter/#other-solana-routers) | AMM DEX | Router | `dflow` | - |
| [dYdX](https://hummingbot.org/exchanges/dydx/) | CLOB DEX | Perpetual | `dydx_v4_perpetual` | - |
| [EVEDEX](https://hummingbot.org/exchanges/evedex/) | CLOB CEX | Perpetual | `evedex_perpetual` | - |
| [Foxbit](https://hummingbot.org/exchanges/foxbit/) | CLOB CEX | Spot | `foxbit` | - |
| [Gemini](https://hummingbot.org/exchanges/gemini/) | CLOB CEX | Spot | `gemini` | - |
| [GRVT](https://hummingbot.org/exchanges/grvt/) | CLOB CEX | Perpetual | `grvt_perpetual` | - |
| [HTX (Huobi)](https://hummingbot.org/exchanges/htx/) | CLOB CEX | Spot | `htx` | - |
| [Injective Helix](https://hummingbot.org/exchanges/injective/) | CLOB DEX | Spot, Perpetual | `injective_v2`, `injective_v2_perpetual` | - |
| [Jupiter](https://hummingbot.org/exchanges/gateway/jupiter/) | AMM DEX | Router | `jupiter` | - |
| [Kraken](https://hummingbot.org/exchanges/kraken/) | CLOB CEX | Spot | `kraken` | - |
| [Lambdaplex](https://hummingbot.org/exchanges/lambdaplex/) | CLOB DEX | Spot | `lambdaplex` | - |
| [Lighter](https://hummingbot.org/exchanges/lighter/) | CLOB DEX | Spot, Perpetual | `lighter`, `lighter_perpetual` | - |
| [MEXC](https://hummingbot.org/exchanges/mexc/) | CLOB CEX | Spot | `mexc` | - |
| [NDAX](https://hummingbot.org/exchanges/ndax/) | CLOB CEX | Spot | `ndax` | - |
| [OKX DEX](https://hummingbot.org/exchanges/gateway/jupiter/#other-solana-routers) | AMM DEX | Router | `okx` | - |
| [Pacifica](https://hummingbot.org/exchanges/pacifica/) | CLOB CEX | Perpetual | `pacifica_perpetual` | - |
| [PancakeSwap](https://hummingbot.org/exchanges/gateway/pancakeswap/) | AMM DEX | AMM | `pancakeswap` | - |
| [Raydium](https://hummingbot.org/exchanges/gateway/raydium/) | AMM DEX | AMM, CLMM | `raydium` | - |
| [Titan](https://hummingbot.org/exchanges/gateway/jupiter/#other-solana-routers) | AMM DEX | Router | `titan` | - |
| [Uniswap](https://hummingbot.org/exchanges/gateway/uniswap/) | AMM DEX | Router, AMM, CLMM | `uniswap` | - |

## 其他 Hummingbot 仓库

* [Condor](https://github.com/hummingbot/condor)：AI 策略 / 实例编排
* [Hummingbot API](https://github.com/hummingbot/hummingbot-api)：运行交易机器人的中枢 API
* [Gateway](https://github.com/hummingbot/gateway)：DEX 连接器的 TypeScript API 客户端
* [Hummingbot Site](https://github.com/hummingbot/hummingbot-site)：官方文档站点（欢迎贡献）

## 获取帮助

遇到问题可按以下途径：

* 查阅 [FAQ](https://hummingbot.org/faq/)、[排错指南](https://hummingbot.org/troubleshooting/)、[术语表](https://hummingbot.org/glossary/)
* 在 [GitHub Issues](https://github.com/dggamesb1-max/hummingbot/issues) 报告缺陷或提需求
* 加入 [Discord](https://discord.gg/hummingbot) 的 #support 频道提问

我们承诺：不会将你提供的信息/数据用于自营交易，也不会提供给第三方。

## 贡献

Hummingbot 架构模块化，便于社区成员各自维护与扩展。

欢迎贡献！提交 PR 前请阅读 [贡献指南](./CONTRIBUTING.md)。

若你代表某交易所，希望接入官方连接器，请参阅 [How to Add a Hummingbot Connector](https://hummingbot.org/exchanges/#how-to-add-a-hummingbot-connector)。

## 法律信息

* **许可证**：Hummingbot 开源，采用 [Apache 2.0](./LICENSE)。
* **数据收集**：匿名数据收集与上报见 [Reporting](https://hummingbot.org/reporting/)。
