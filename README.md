# Budget and Spending Tracker

A small app you run on your own computer to combine credit card statements into
one master file and see where the money goes.

## Setup (once)

You need Python 3.10 or newer.

```bash
python -m venv .venv
# Windows:   .venv\Scripts\activate
# Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

## Run it

```bash
streamlit run app.py
```

Your browser opens the app. In the sidebar pick the card, choose the statement
CSV and click **Add to master file**. Every transaction is saved to
`data/master_transactions.csv`. Uploading the same statement twice (or two
statements that overlap) won't double-count anything.

The `data/` folder is in `.gitignore`, so your transactions never get committed.

Try it with `sample_data/amazon_sample.csv`.

## How spending is counted

* Only rows with Type **Sale** count as spending.
* A **Payment** or **Return** whose amount exactly matches an earlier Sale
  cancels that Sale, so neither is counted. Each Sale can only be cancelled
  once, and the credit pairs with the closest Sale on or before its date.
* A Payment that matches no Sale is treated as a bill payment and ignored.
* The **How each transaction was counted** section in the app shows the
  decision for every row.

## Supported cards

| Card | CSV columns |
|---|---|
| Amazon card | Transaction Date, Post Date, Description, Category, Type, Amount, Memo |

To add a card, write a reader in `tracker/importers.py` that returns the master
columns, and add it to `IMPORTERS`.

## Tests

```bash
python -m pytest
```
