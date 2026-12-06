# Budget and Spending Tracker

A small app you run on your own computer to combine credit card and bank
statements into one master file and see where the money goes.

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

Your browser opens the app. In the sidebar pick the company, choose the
statement CSV and click **Add to master file**. Uploading the same statement
twice (or two statements that overlap) won't double-count anything.

## The data files

Both live in the `data/` folder:

* `master_transactions.csv` is your master sheet, with the columns
  **Date, Date Character, Company, Description, Outgoing, Incoming,
  Remuneration, Category, Merchant, Notes, Balance, Classification**. For a
  card it lists purchases that count as spending (payments, and purchases
  cancelled by a matching payment or return, are left out). Every bank
  account row is listed.
* `raw_transactions.csv` keeps every row exactly as it came from each
  statement, plus your category and note edits.

The master file is rebuilt from the raw file after every upload or save, so
change categories and notes in the app's **Master sheet** table
rather than editing the CSV in Excel.

| Column | Amazon card | Bank Account |
|---|---|---|
| Date | Transaction Date | Post Date |
| Date Character | Year and month of the Date, like `2024 January` (saved in the file, hidden in the app) | same |
| Company | `Amazon` | `Bank Account` |
| Description | Description | Description |
| Outgoing | Amount, when negative (shown as a positive number) | Debit |
| Incoming | Amount, when positive | Credit |
| Remuneration | Blank for now | Blank for now |
| Category | The statement's Category, unless you pick another in the app | Blank unless you pick one |
| Merchant | Blank for now | Blank for now |
| Notes | Whatever you type in the app | same |
| Balance | Blank | Balance |
| Classification | Blank | Classification |

The extra categories you can choose live in `tracker/categories.py`.

The `data/` folder is in `.gitignore`, so your transactions never get committed.

Try it with `sample_data/amazon_sample.csv` and `sample_data/bank_account_sample.csv`.

## How spending is counted

* Only rows with Type **Sale** count as spending.
* A **Payment** or **Return** whose amount exactly matches an earlier Sale
  cancels that Sale, so neither is counted. Each Sale can only be cancelled
  once, and the credit pairs with the closest Sale on or before its date.
* A Payment that matches no Sale is treated as a bill payment and ignored.
* The **How each transaction was counted** section in the app shows the
  decision for every row.

## Supported files

| Company | CSV columns |
|---|---|
| Amazon card | Transaction Date, Post Date, Description, Category, Type, Amount, Memo |
| Bank Account | Account Number, Post Date, Check, Description, Debit, Credit, Status, Balance, Classification |

The spending chart still counts card purchases only; bank rows are on the
master sheet but not in the chart yet.

To add a card or bank, write a reader in `tracker/importers.py` that returns the master
columns, and add it to `IMPORTERS`.

## Tests

```bash
python -m pytest
```
