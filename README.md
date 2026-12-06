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
  Remuneration, Category, Merchant, Notes, Balance, Classification, Transfer**. For a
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
`tracker/categories.py`. In the sidebar, **Your categories** lists
every category in the pick lists once: the standard ones, the ones your
statements bring in (like Shopping or Travel from a Chase file), the ones
picked on transactions and the ones you added. **Rename** changes a category
everywhere at once: in your rules and merchants, in the pick lists, and on
transactions where you picked it by hand (Undo puts it all back). Renaming to
a name that already exists merges the two. Categories that come from your
statements can't be renamed, because the statement's text stays the same. Any
category can be removed, but only when no rule sets it. The list says which
rule is using it. A removed standard category is saved in `rules.json` (so it stays
off GitHub), and typing its name in Add category brings it back.

`data/rules.json` also holds your merchants (they are rules too, see below),
and `data/companies.json` holds the companies you added in the sidebar.

The `data/` folder is in `.gitignore`, so your transactions, spending rules,
merchants and companies never get committed.

## Insights

The app has three pages, **Data**, **Insights** and **Rules & merchants**,
picked at the top. **Data** is the master sheet (Expenditure, Income, Credit
Card Payments and Master tabs).

**Insights** turns the master sheet into a dashboard. At the top, pick
**Spending** or **Paychecks**, and **All Time** or **By Year** (then the year).
It opens on **By Year** for the current year (or the latest year with data).

* **Spending** opens with a summary card: total spent, average per month, the
  change from the year before, paychecks in, money left over, savings rate,
  number of transactions, largest category, top merchant, biggest purchase
  and priciest month. Below it: spending by year or by month (with the
  average as a dashed line), *Where the money went* by category (click a
  category to see its monthly trend, top merchants and transactions), top
  merchants, paychecks vs spending by month, and a category table like an
  Excel pivot table.
* **Paychecks** shows take-home pay: total, latest (and the change from the
  one before), highest and average paycheck, each paycheck over time (or
  totals by month or year), paychecks vs spending, and a list of every
  paycheck.

Spending counts only money going out: the Outgoing column of the
Expenditure tab. Refunds, transfers and other money coming in never lower it,
so no month comes out negative. Credit card payments are left out so a
purchase isn't counted twice (once on the card, again when the bill is paid):
the Credit Card Payments tab, any row with Category Payment or Credit Card
Payment, and bank rows that read like a card payment (e.g. "CREDIT CRD
AUTOPAY"). A note under the filters says how many were left out. Money going out that isn't spending, like moving money into Fidelity
(**FID BKG SVC LLC**), is left out too. The list lives under **Not counted as
spending** on the Insights page (saved in `data/insights.json`): a row is left
out when its Description contains an entry, or its Merchant or Category is
one. It starts with FID BKG SVC LLC, and the note under the filters says what
was left out and how much. Turn on
**Exclude rent** to leave out every row with Category Rent. With it off, rent
counts at your share: half by default, since rent is split (change it under
**Rent split**; saved in `data/insights.json`). **Exclude
Carnegie Mellon** to leave out Carnegie Mellon purchases (school, reimbursed
later; matched on Description or Merchant). The note says how much each one
removed. To leave out a single transaction, tick **Ignore** next to it under
**Ignore transactions** (biggest first, with a search box) or in a category's
list; untick it to count it again. Ignored transactions are saved in
`data/insights.json` and the note gives their count and total. Paychecks are the
Income tab rows (Classification PAYCHECK or Category Paycheck).

## Rules & merchants

Only the page you're on is drawn, so clicks stay quick. After you save
something the page stays where you were scrolled, and the green message also
pops up in the corner so you see it without scrolling up.

**Rules & merchants** is one list for everything the app fills in by itself.
Each row says: when the Description contains this text, set the **Merchant**
and/or the **Category**. For example, Description contains `VZWRLSS` →
Merchant **VERIZON**, Category **Phone**. (It's called Merchant, not Company,
because the Company column already means the card or account a row came from.)
Rows are saved in `data/rules.json` and applied every time you open the app,
after every upload, and whenever you save.

* A row can set just a Merchant, just a Category, or both. Merchant and
  Category are worked out separately: a transaction's Merchant comes from the
  first row that matches it and sets a Merchant, and its Category from the
  first row that matches it and sets a Category (see *When two rows match the
  same transaction* below).
* The table shows **Merchant**, **Description contains**, **Category** and
  **Rows** (how many transactions it sets). Turn on **More options** for
  everything else below: rule name, match type, Classification, company,
  amounts, dates, status, prices and Auto-track.
* **Sort** is *Merchant A–Z* or *Priority* (the order rows are tried in).
  Sorting only changes what you see.
* **Add a rule with conditions** builds a row step by step: pick (or type)
  what the Description looks like, optionally limit the amount, company or
  Classification, then set the Merchant and/or Category. A preview lists the
  matching transactions before you click **Add rule**. For example,
  Description contains `DEPOSIT - ACH ACME` sets Merchant **ACME CORP** and
  Category **Paycheck** (so the rows move to the Income tab).

### Needs a merchant

At the top of the page, **Needs a merchant** (with a filter box) lists
descriptions that no row gives a merchant yet, grouped by how they start, with
a suggested name (for example `WDRL-POS AMZN Mktp US` → AMAZON).

* Pick **Save merchant** in the Action column, after fixing the name or
  shortening *Description contains* if you like, and optionally a Category.
  **Fill in all suggestions** picks an Action for every row at once. Nothing
  saves until you click **Save choices**, and **Undo** takes the whole batch back.
* Saving a merchant that already has a plain row (Description contains, no
  other conditions) adds the text to that row instead of making a second one.
* Moves between your own accounts (rows with Transfer filled on the master
  sheet) are never listed.
* Rows that aren't a store, like `Check #166` or a transfer, get a hint. Pick
  **Not a merchant** and they stop showing up. The **Not a merchant** list at
  the bottom of the page can be edited.
* Picking rows only redraws this box, not the whole page.

Merchant names are saved in capitals, so `Exxon` becomes `EXXON` and one
business is always spelled one way. A name that looks like a misspelling of
another (`EXON` next to `EXXON`) gets a warning and a **Merge** button. If
they really are two different businesses, click **Keep separate** and that
pair isn't flagged again. **Possible duplicates** has the same button. Both
are remembered in `rules.json` and listed under **Kept separate** at the
bottom of the page, where **Warn again** brings one back.

**Merchants by category** (read only): pick a category to see which
merchants' transactions land in it on the master sheet, with the number of
transactions and Outgoing and Incoming totals.

### Moving from the old Merchants tab

Before December 2026 merchants had their own tab and list. The first time you
open this version, each old merchant entry becomes a row (Description contains
its text → its Merchant and Default Category). A copy of your rules file from
before is saved as `data/rules.backup-<date>-<time>.json`, and the app checks
that every transaction keeps the same Merchant and Category and shows any that
didn't.

### Conditions (More options)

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
* **Your categories**: add your own Category choices in the sidebar. They are saved
  in `data/rules.json`, so they stay off GitHub, and they show up on the master
  sheet too.
* **Company** limits a rule to one company, or `Any`.
* **Start** and **End** limit a rule to transactions on or between those
  dates. Giving a rule an End date that has passed marks it **Retired**, and its
  older charges keep the rule's Category.
* **Status** is `Active`, `Price changed` or `Retired`, and you can change it yourself.
* **Price history**: pick a row under *One row up close* and add a
  row each time the price changes, for example 14.99 from 1/1/2024 and 17.99
  from 12/1/2025. The rule's status turns to `Price changed` and **Current
  price** shows the latest one. The same section lists every transaction the rule sets.
* Every change on the page (confirm, reject, save, add a category) has an
  **Undo** button until your next change.
* A Category you pick by hand on the master sheet always beats a rule. The
  master sheet's **Rule** column shows which rule set each Category.

Changes in the table save by themselves as soon as you leave a cell. To delete a row, tick the box at its left and press Delete.

### Finding a rule

Above the **Your rules & merchants** table, type in **Filter** to show only rows
whose merchant, text, name, classification or notes contain it, and pick
categories (or, with More options, statuses) to narrow it further. Edits, deletes and new rows in a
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
up at the top of the Rules & merchants page to **Confirm** or **Reject**. Rejected
ones (and found ones you delete) are remembered in `rules.json` and not
suggested again. They are listed under **Rejected suggestions**, where
**Restore** brings one back as a suggestion to check.

Found rules have **Auto-track** ticked, so new statements keep their price
history, End date and status up to date: a price increase is added, a stop
retires the rule, and charges that start again reopen it. Untick Auto-track
to keep a rule exactly as you set it.

Try it with `sample_data/amazon_sample.csv` and `sample_data/bank_account_sample.csv`.

### Possible duplicates

Above the table, **Possible duplicates** lists rows that could be one: they set
the same Merchant, or one's text covers the other's (`WDRL-ACH COMCAST` is
covered by `Comcast`), with the same amount limits and nothing they set
disagreeing. Usually one is a subscription the app found and one is a merchant
you saved. **Merge into one row** keeps every text (dropping ones a shorter
text covers), the Merchant and Category, and all price history. Company or
date limits that differ are dropped, so the merged row covers everything each
one did. Each group says whether merging changes any transaction, and **Merge
all** does the ones that change none. A narrower row that sets something the
wider one doesn't (`AMAZON PRIME` → Subscription inside `AMAZON`) is a
deliberate exception and isn't listed. Found subscriptions waiting for Confirm
or Reject aren't listed either.

### When two rows match the same transaction

Rows with an amount limit are tried first, then rows on the Description, then
rows on Classification alone. Within each group, the row higher in Priority
order wins. Merchant and Category are decided separately, so a row that only
sets a Merchant and another that only sets a Category both apply.

So that a choice is never made silently:

* **Add a rule** warns you when the new row would catch transactions that
  another row already catches, and says which one would win.
* **Rows that overlap**, under the table, lists every pair of rows that catch
  the same transactions and both set the Merchant (or both set the Category).
  Only real conflicts warn. A row with an amount limit winning over one without
  (Verizon at $14.99–$24.99 is Linda Wifi, other Verizon is Phone) is how
  exceptions are made, so it's listed as on purpose. For a conflict, click
  **Intended** to stop the warning, or **Merge as …** to make the two rows one
  with the Category you pick. Intended pairs are listed under **Kept separate**.

The table's **Only when** column shows each row's amount, company,
Classification and date limits in a few words, so exceptions are easy to
spot without turning on More options.

## Master sheet tabs and filters

The master sheet in the app works like a filtered table in Excel: type in the
box under any column heading to filter (for example `verizon` under
Description, or `19.99` under Outgoing), or open the menu in the heading for
more options like "greater than". The Date filter matches text: `2025` shows
every 2025 transaction, `2025-03` March 2025, and `3/14/2025` one day. Click a
heading to sort.
Row counts and Outgoing/Incoming totals under each table follow the filters.

* **Expenditure**: every row not in the tabs below.
* **Income**: Classification `PAYCHECK` or `DIRECT_DEPOSIT`, or Category `Paycheck`.
* **Credit Card Payments**: Classification starting with `CREDIT_CA`
  (such as `CREDIT_CARD_PAYMENT`).
* **Transfers**: the two sides of a move between your own accounts (see
  *Transfers between your accounts*).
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
| Bank with one Amount (add it with **➕ Add new…**) | Date, Description, Type, Amount, Current balance, Status |

For the one-Amount bank file: Date goes to Date, Description to Description,
a negative Amount to Outgoing and a positive one to Incoming, Current balance
to Balance, and Type (WITHDRAWAL, INTEREST_EARNED, DIRECT_DEPOSIT) to
Classification. A DIRECT_DEPOSIT goes on the Income tab like a PAYCHECK.

### Transfers between your accounts

Moving money from one account to another shows up twice: a withdrawal in one
file and a deposit in the other (for example CAMBRIDGE SAVINGS BANK −10,000 in
one, Deposit Transfer +10,000 in Bank Account). The app links the two: same
amount, one out and one in, different companies, dates at most 4 days apart,
and at least one of them reads like a transfer (TRANSFER, WITHDRAWAL, DEPOSIT
or BANK in its Classification or Description). Both rows stay on the master
sheet, the **Transfer** column says where the money went or came from, and
they move to the **Transfers** tab, so they count as neither spending nor
income on Insights. Paychecks, direct deposits, interest and credit card
payments are never linked. The rules live in `tracker/transfers.py`.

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
