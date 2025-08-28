import argparse
import logging
from decimal import Decimal

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, ContextTypes, CallbackQueryHandler
from web3 import Web3
from eth_account import Account

from .config import load_settings
from .dex import DexClient, TokenResolver, BASE_CHAIN_ID


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("swap-bot")


def _format_wei_as_eth(wei: int) -> str:
    return f"{Decimal(wei) / Decimal(10 ** 18):f}"


class SwapBot:
    def __init__(self):
        self.settings = load_settings()
        self.web3 = Web3(Web3.HTTPProvider(self.settings.base_rpc_url, request_kwargs={"timeout": 30}))
        self.signer = Account.from_key(self.settings.wallet_private_key)
        if not self.settings.wallet_address:
            self.settings.wallet_address = self.signer.address
        if self.web3.eth.chain_id != BASE_CHAIN_ID:
            logger.warning("Connected chainId %s != Base chainId %s", self.web3.eth.chain_id, BASE_CHAIN_ID)
        self.dex = DexClient(self.web3, self.signer, request_timeout_seconds=self.settings.request_timeout_seconds)
        self.resolver = TokenResolver(request_timeout_seconds=self.settings.request_timeout_seconds)

    def is_authorized(self, user_id: int) -> bool:
        return (not self.settings.allowed_user_ids) or (user_id in self.settings.allowed_user_ids)

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_user and not self.is_authorized(update.effective_user.id):
            return
        await update.message.reply_text(
            "Send /swap <amount_eth> <token_symbol_or_address> to perform a swap on Base.\n"
            "Example: /swap 0.01 USDC"
        )

    async def help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        return await self.start(update, context)

    async def swap(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if not user or not self.is_authorized(user.id):
            return
        if not context.args or len(context.args) < 2:
            await update.message.reply_text("Usage: /swap <amount_eth> <token>")
            return
        try:
            amount_eth = Decimal(context.args[0])
        except Exception:
            await update.message.reply_text("Invalid amount. Use a number like 0.01")
            return
        symbol_or_address = context.args[1]
        token = self.resolver.resolve(symbol_or_address)
        if not token:
            await update.message.reply_text("Unknown token. Try a symbol like USDC or an address.")
            return

        sell_amount_wei = int(amount_eth * Decimal(10 ** 18))
        buy_token = token["address"]
        sell_token = "ETH"

        try:
            quote = self.dex.get_quote(sell_token=sell_token, buy_token=buy_token, sell_amount_wei=sell_amount_wei, slippage_bps=self.settings.slippage_bps)
        except Exception as e:
            logger.exception("Quote error")
            await update.message.reply_text(f"Failed to fetch quote: {e}")
            return

        est_buy = quote.buy_amount / (10 ** token.get('decimals', 18))
        lines = [
            "Swap preview on Base:",
            f"Sell: {amount_eth} ETH",
            f"Buy: ~{est_buy:.6f} {token.get('symbol', '')}",
        ]
        if quote.estimated_price_impact is not None:
            lines.append(f"Price impact: {quote.estimated_price_impact:.4f}%")
        lines.append("\nConfirm to submit the transaction from the bot's wallet.")
        text = "\n".join(lines)

        keyboard = [
            [InlineKeyboardButton("Confirm", callback_data=f"confirm|{sell_amount_wei}|{buy_token}"), InlineKeyboardButton("Cancel", callback_data="cancel")]
        ]
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))

    async def on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = update.callback_query
        await query.answer()
        user = update.effective_user
        if not user or not self.is_authorized(user.id):
            await query.edit_message_text("Not authorized")
            return
        data = query.data or ""
        if data == "cancel":
            await query.edit_message_text("Cancelled")
            return
        if data.startswith("confirm|"):
            try:
                _, sell_amount_wei_str, buy_token = data.split("|", 2)
                sell_amount_wei = int(sell_amount_wei_str)
            except Exception:
                await query.edit_message_text("Invalid confirmation data")
                return
            try:
                quote = self.dex.get_quote(sell_token="ETH", buy_token=buy_token, sell_amount_wei=sell_amount_wei, slippage_bps=self.settings.slippage_bps)
                tx_hash = self.dex.submit_swap(quote)
                await query.edit_message_text(f"Submitted swap. Tx: {tx_hash}")
            except Exception as e:
                logger.exception("Swap submit error")
                await query.edit_message_text(f"Failed to submit swap: {e}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Only check configuration and exit")
    args = parser.parse_args()
    load_dotenv()
    bot = SwapBot()
    if args.check:
        logging.info("Config OK. Wallet: %s", bot.settings.wallet_address)
        return
    app = Application.builder().token(bot.settings.telegram_bot_token).build()
    app.add_handler(CommandHandler("start", bot.start))
    app.add_handler(CommandHandler("help", bot.help))
    app.add_handler(CommandHandler("swap", bot.swap))
    app.add_handler(CallbackQueryHandler(bot.on_callback))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()