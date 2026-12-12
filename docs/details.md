# Receipts: layout and decisions

## Layout

- `receipts/`: the server. `tokens.py` finds addresses in a message, `market.py` and `coingecko.py` get prices, `formulas.py` does the counting, `pipeline.py` turns a tip into a receipt, `seal.py` seals it on Solana, `views.py` builds what the mini app shows, `bot.py` and `texts.py` are the chats, `api.py` and `app.py` the web side.
- `webapp/`: the mini app, plain HTML, CSS and JavaScript. `js/sample-data.js` is what it shows outside Telegram; `js/demo.js` opens any screen on that data (`index.html?demo=receipt-lost&theme=dark`).
- `tests/`: tests on captured API answers. `tests/test_formulas.py` checks every number against the sample data the mini app was designed with; `tests/test_price_then.py` pins down the price at the moment of a tip.
- `deploy/`: running it on a server behind a Cloudflare quick tunnel.

## Decisions

- The price at a tip is the close of the last full minute before the minute of the post. The candle of the post's own minute can include trades made after the tip, so it never counts, even though that costs up to a minute of precision. A pool that was quiet then gives its last earlier trade, and the receipt says how long before the post that was. Receipts filed before this rule keep the price they were filed with and say it came from the minute of the post.
- A token nobody had traded before the tip counts from the open of its first traded minute within 1000 minutes after the tip (the most one call returns), and the receipt says how much later that came.
- A tip younger than ten minutes starts at today's price and reads "Tracking starts now"; a receipt is "new" for its first hour.
- With a receipt the bot shows the source's other tips you saved once there are two or more with an outcome: how many, how many are in profit, and what $100 on each is worth on average. Tips still tracking from today's price are left out of it.
- While receipts are not sealed, the receipt page leaves out its Proof block. Seals that failed three times in a row keep "Sealing on Solana…" and the reason goes to the log; seals wait while the payer has no SOL. Seals on devnet always go to the public devnet node; `SOLANA_RPC_URL` is for reading tokens, which live on mainnet.
- Outside Telegram the mini app runs on sample data and says so at the top of every screen. Wallet results and seals, which aren't live, appear there only on the demo screens made for them.
- A source with one tip reads "$100 on this tip would be" (the design had "on each of this tip"). A long source name takes one line with an ellipsis in lists and is shown in full on the source's page.
- In a group, a token gets one answer a day: naming it again keeps it with whoever named it first. The bot answers at most once every 20 seconds per group, and files the other tips silently. Bots' messages are ignored.
- A guest answer waits for the receipt four seconds at most, since it can be sent only once; after that it links to the receipt, which is finished in the background. Before the mini app has its address there is no link, and the answer asks to be asked again in a minute.
- A token's picture is shown when Coingecko has one. Its letters are shown instead when there is none, when it fails to load, for tokens marked NSFW, and on sample data, so the plain page asks the network for nothing.
