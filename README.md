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
| Merchant | From a rule or the **Merchants** tab | same |
| Notes | Whatever you type in the app | same |
| Balance | Blank | Balance |
| Classification | Blank | Classification |

The standard categories (Gas, Paycheck, Subscription, Utilities) live in
`tracker/categories.py`. On the Spending Rules tab, **Your categories** lists
every category in the pick lists once: the standard ones, the ones your
statements bring in (like Shopping or Travel from a Chase file), the ones
picked on transactions and the ones you added. Any of them can be removed, but only when no rule
and no merchant's Default Category uses it. The list says which rule or merchant
is using it. A removed standard category is saved in `rules.json` (so it stays
off GitHub), and typing its name in Add category brings it back.

`data/rules.json` also holds your merchant names, and `data/companies.json`
holds the companies you added in the sidebar.

The `data/` folder is in `.gitignore`, so your transactions, spending rules,
merchants and companies never get committed.

## Spending rules

The quickest way to make a rule is the **Add a rule** box on the Spending
Rules tab: pick (or type) what the Description looks like, optionally limit
the amount or company, then choose the Category and, if you like, the
Merchant to set. A preview lists the matching transactions before you click
**Add rule**. For example, Description contains `DEPOSIT - ACH ACME` sets
Category **Paycheck** (so the rows move to the Income tab) and Merchant
**ACME Corp**.

The **Spending Rules** tab lets you set a Category automatically, for example
"Description contains HULU means Subscription" or "Description contains SHELL
means Gas". Rules are saved in `data/rules.json` and applied every time you
open the app, after every upload, and whenever you save a rule.

* **Match** is `contains`, `starts with` or `exact`. Upper and lower case don't matter.
* **Pattern** can hold several, separated by `|`, to match any of them:
  `verizon | vzwrlss`. In **Add a rule** you can also pick several
  descriptions from your transactions and they are filled in for you.
* **Classification has** checks the bank's Classification column, like
  `UTILITIES`, and can be used on its own: Classification UTILITIES →
  Utilities. Files without a Classification aren't affected, so the app's
  utility detection and Description rules still cover those. Rules on
  Classification alone are checked after Description rules.
* **Min amount** and **Max amount** limit a rule to amounts between them. Set
  both to 19.99 to match exactly $19.99. Rules with an amount are checked
  before rules without one, so "Verizon, 19.99 means Mom's Wifi" wins over
  "Verizon means Phone".
* **Your categories**: add your own Category choices on the tab. They are saved
  in `data/rules.json`, so they stay off GitHub, and they show up on the master
  sheet too.
* **Company** limits a rule to one company, or `Any`.
* **Start** and **End** limit a rule to transactions on or between those
  dates. Giving a rule an End date that has passed marks it **Retired**, and its
  older charges keep the rule's Category.
* **Status** is `Active`, `Price changed` or `Retired`, and you can change it yourself.
* **Price history**: pick a rule under *Price history and matches* and add a
  row each time the price changes, for example 14.99 from 1/1/2024 and 17.99
  from 12/1/2025. The rule's status turns to `Price changed` and **Current
  price** shows the latest one. The same section lists every transaction the rule sets.
* Otherwise rules are checked top to bottom and the first match wins.
* Every change on the tab (confirm, reject, save, add a category) has an
  **Undo** button until your next change.
* A Category you pick by hand on the master sheet always beats a rule. The
  master sheet's **Rule** column shows which rule set each Category.

Changes in the rules table save by themselves as soon as you leave a cell. To delete a rule, tick the box at the left of its row and press Delete.

### Finding a rule

Above the **Your rules** table, type in **Filter rules** to show only rules
whose name, text, merchant, classification or notes contain it, and pick
categories or statuses to narrow it further. Edits, deletes and new rows in a
filtered table save as usual, and hidden rules are left alone.

### Subscriptions the app finds for you

Each time you open the app or upload a statement, it looks for charges that
repeat with the same description and a similar amount:

* The start of the Description, up to the first word with a number in it, is
  the merchant. "HULU 877-8244858 CA" is "HULU".
* **Monthly**: 3 or more charges about 25 to 35 days apart. **Every 2 months**
  (55 to 66 days) and **Quarterly** (85 to 97 days) need 3 too. **Yearly**: 2 or
  more about 350 to 380 days apart.
* A bill that comes about once a month but changes in amount (like a gas or
  electric bill that goes up in winter) is suggested with Category
  **Utilities** and frequency "Monthly, amount varies". It needs 4 or more
  charges, about one a month, with the biggest no more than 5 times the
  smallest. Heating bills can swing much more than that (about $25 in summer,
  about $390 in winter), so there's no size limit when the bank's Classification
  is UTILITIES or there are 6 or more monthly charges. Credit card payments are
  never suggested.
* When one description carries charges of very different sizes (an insurer
  billing $116 a month and $19.54 every two months), the charges are split by
  amount and each group is checked on its own. Each one found becomes its own
  rule, limited to its amount range, named like "Commerce Insurance ($19.54)".
* Each charge can be up to 25% off the one before, so a price increase stays
  in the same subscription and goes in its price history.
* It counts as stopped (Retired, with an End date) when the newest charge is
  more than 45 days overdue (400 for yearly), compared with the newest
  transaction from that company.

Each one becomes a rule with Category **Subscription** right away, and shows
up at the top of the Spending Rules tab to **Confirm** or **Reject**. Rejected
ones (and found ones you delete) are remembered in `rules.json` and not
suggested again. They are listed under **Rejected suggestions**, where
**Restore** brings one back as a suggestion to check.

Found rules have **Auto-track** ticked, so new statements keep their price
history, End date and status up to date: a price increase is added, a stop
retires the rule, and charges that start again reopen it. Untick Auto-track
to keep a rule exactly as you set it.

Try it with `sample_data/amazon_sample.csv` and `sample_data/bank_account_sample.csv`.

## Merchants

The **Merchants** tab fills the Merchant column. (It's called Merchants, not
Companies, because the Company column already means the card or account a
row came from.)

* **Needs a merchant** (with a filter box) lists descriptions that no rule or merchant covers yet,
  with a suggested name (for example `WDRL-POS AMZN Mktp US` → Amazon). Pick
  **Save merchant** in the Action column to keep it, after fixing the name if
  you like. **Fill in all suggestions** picks an Action for every row at once, and
  you can change any you disagree with. Nothing saves until you click **Save
  choices**, and **Undo** takes the whole batch back.
* Rows that aren't a store, like `Check #166` or a transfer, get a hint. Pick
  **Not a merchant** and they stop showing up.
* **Your merchants** lists each merchant with the description text that
  points to it. Several patterns go in one cell, separated by `|`, like
  `AMAZON|AMZN` = Amazon, or `VENMO - PAYMENT` = Venmo.

* **Your merchants** shows every merchant name once, A to Z, with a filter
  box: the ones saved on this tab and the ones spending rules set with *Set
  Merchant to*. A name set in both places is one row (the **Set by** column
  says where it comes from), and saving a name that already exists adds to it. Renaming a rule's merchant
  here changes the rule; deleting that row clears the rule's merchant but
  keeps the rule. A rule's text only changes on the Spending Rules tab.
* Merchant names are saved in capitals, so `Exxon` becomes `EXXON` and one
  business is always spelled one way. A name that looks like a misspelling of
  another (`EXON` next to `EXXON`) gets a warning and a **Merge** button,
  which moves its patterns and rules over to the right name.

* **Default Category** (optional, in both tables) fills the Category of every
  transaction with that merchant, like `EXXON` → Gas. The order is: a Category
  you picked by hand, then a spending rule's, then the merchant's default, then
  the statement's own. So you can still change any transaction on the master
  sheet.

* **Merchants by category** (read only): pick a category to see which
  merchants' transactions land in it on the master sheet, with the number of
  transactions, Outgoing and Incoming totals, and whether it's the merchant's
  Default Category.

A spending rule with a Merchant set wins over the Merchants tab. When they
name different merchants for the same transactions, both tabs show a warning.

### When two rules match the same transaction

Only one rule is used per transaction. Rules with an amount limit are tried
first, then rules on the Description, then rules on Classification alone.
Within each group, the rule higher in the table wins. On the Merchants tab
the entry listed first wins.

So that this never happens silently:

* **Add a rule** warns you when the new rule would catch transactions that
  another rule already catches, and says which one would win.
* **Rules that overlap**, under the rules table, lists every pair of rules
  that catch the same transactions, how many, an example, and whether they
  set the same thing. There's a warning when they don't.
* The Merchants tab lists merchant entries that overlap in the same way.

## Master sheet tabs and filters

The master sheet in the app works like a filtered table in Excel: type in the
box under any column heading to filter (for example `verizon` under
Description, or `19.99` under Outgoing), or open the menu in the heading for
more options like "greater than". The Date filter matches text: `2025` shows
every 2025 transaction, `2025-03` March 2025, and `3/14/2025` one day. Click a
heading to sort.
Row counts and Outgoing/Incoming totals under each table follow the filters.

* **Expenditure**: every row not in the tabs below.
* **Income**: Classification `PAYCHECK`, or Category `Paycheck`.
* **Credit Card Payments**: Classification starting with `CREDIT_CA`
  (such as `CREDIT_CARD_PAYMENT`).
* **Master**: all rows.

Click a Category or Notes cell to change it. It saves by itself as soon as you leave the cell.
The saved `master_transactions.csv` still holds every row.

The table uses the `streamlit-aggrid` package. After updating, install it once:
`python -m pip install -r requirements.txt` (the app shows the exact command if it's missing).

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

### Adding a company

In the sidebar's **Company** list, pick **➕ Add new…**, type the name (like
`Chase Freedom`), and upload its CSV. The app works out the file layout from
its header: Debit and Credit columns mean a bank layout, Type and Amount mean
a card layout. You can pick the layout yourself instead. The company is saved
when its first file is added, and shows in the list from then on.

For a file with different columns, write a reader in `tracker/importers.py` and
add it to `LAYOUTS` in `tracker/companies.py`.

## Tests

```bash
python -m pytest
```
