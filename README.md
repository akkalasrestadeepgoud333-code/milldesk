# MillDesk: rice mill management for Sindhu Agro Industries

MillDesk covers paddy inward, farmer payments, milling, government CMR quality checks, sales invoices, stock, labour, expenses, maintenance, documents and profit. Everything is free and runs on one PC at the mill. Other PCs and phones on the mill's Wi-Fi open it in a browser. It needs no internet and has no monthly fees.

---

## 1. Install (one time, about 10 minutes)

1. Install **Python** (free) from python.org. On the first installer screen, tick **"Add python.exe to PATH"**.
2. Copy the `milldesk` folder to the mill PC, for example `C:\MillDesk`.
3. Double-click **`setup.bat`**. When it asks, **type a password of your own** (at least 6 characters) for the `manager` login, and write it down.
4. Double-click the **MillDesk icon** setup put on the desktop (or `start.bat`). If Windows Firewall asks, click **Allow** for *Private networks*.
5. Open `http://localhost:8000` on that PC. On other PCs or phones, open `http://<this PC's IPv4 address>:8000` (start.bat shows the address).

**Starts by itself** when someone signs in to Windows. To stop that, press `Win + R`, type `shell:startup`, and delete MillDesk there. If the MillDesk folder is moved, run `python shortcuts.py` in it once.
**Owner on a phone:** open `http://<PC address>:8000/owner/`, then use *Add to Home Screen* so it opens like an app.

**Demo:** `demo.bat` opens a separate copy with two months of sample data (password `demo1234` for the `manager`, `clerk` and `owner` logins). It never touches the real books.

## Today's rate and market prices

The dashboards show today's rates with a light that blinks only when the price is really from today.

**Wanaparthy market prices work by themselves:** the free government key comes with the ZIP (`config/market_key.py`, never published on GitHub).
To use another key, enter it in **Settings → Market prices**.

MillDesk then checks the government's Agmarknet list every 30 minutes while a dashboard is open, and paddy rates follow it.
- **Your own rate:** type it in **Today's rates**. It wins for that day. Empty the box to follow the market again.
- **Pay above or below the market:** set *Add to market price* on the paddy variety.
- **Safety:** a price more than 3 days old, or a jump above 25%, never changes the mill's rate by itself.
- Rice, bran and husk selling rates are typed by staff: the paddy market list does not include them.

## Online demo for review (free, PythonAnywhere)

1. Sign up for a free **Beginner** account at pythonanywhere.com.
2. **Account → API token → Create a new API token** (this lets the setup create the website for you).
3. Open **Consoles → Bash** and paste:
   ```
   git clone https://github.com/akkalasrestadeepgoud333-code/milldesk.git && bash milldesk/deploy/pythonanywhere.sh
   ```
4. In about 5 minutes it prints your link: `https://<your-username>.pythonanywhere.com`

Free websites pause after a month. Log in and press **"Run until 1 month from today"** on the Web tab to keep it going. To update after changes: `cd ~/milldesk && git pull`, then Reload on the Web tab.

## 2. Who sees what

| Login | Sees | Can't |
|---|---|---|
| **Manager** | Everything: data entry, profit, the **Database** screen, settings, logins, delete | (nothing blocked) |
| **Clerk** | Data entry, slips, invoices, reminders, stock | See profit, delete, change settings, change a paid slip or invoice |
| **Owner** | The **Owner app** (`/owner/`): simple phone screens in English + Telugu with today, money, stock, govt CMR and profit | Change anything (read-only) |

## 3. Daily work

| When | Do this | Screen |
|---|---|---|
| Truck of paddy arrives | **Type** the farmer's name, phone, village or code and pick them (↑/↓ and Enter). Their usual variety and today's rate fill in. **New farmer?** Choose *Add as new farmer*, then enter phone and village; bank details can come later. If it comes from a trader, choose *Bought from trader* first. Enter the weighbridge readings, moisture and bags. **Save & Print Slip** prints two copies (farmer + office). | Paddy inward → New |
| Truck weighed loaded now, empty later | Enter the loaded weight, tick **Empty weight after unloading** and Save. The truck shows on the dashboard. After unloading, press **Enter Empty Weight**, then the slip prints. | Dashboard |
| Find anything | Type in the **search box** at the top of the menu (or press `/`): a farmer name or phone, slip number, invoice number, truck number, or FCI lot/ACK. | Every screen |
| Govt CMR paddy arrives | The same screen with Source = *Govt CMR paddy*. No payment is created. | Paddy inward → New |
| Paddy milled | Enter the paddy used and the rice, broken rice, bran, husk and kanki produced. The outturn % is checked against 67% (raw) or 68% (boiled). | Milling → New |
| Rice lot sent to FCI / CSC | **Send Lot for Quality Check**. When the depot replies, **Record Result**: Accepted (ACK no.), Accepted with cut, or Rejected (reason). Rejected rice returns to stock, and **Re-deliver** links the replacement lot. | Govt CMR → allotment |
| Selling rice, husk or bran | New Invoice. Type the buyer's name (or add a new buyer with just the city). It prints in the same layout as the old Tally *Bill of Supply*, and as a *Tax Invoice* when GST applies. It won't let you sell more than is in stock. | Invoices → New |
| Paying farmers | **Farmer payments** lists each farmer once, with the total of all their slips that are due. **Download for Bank** gives one transfer per farmer. Press **Paid** and enter the UTR. The payment is applied to the oldest slip first, and the farmer gets one WhatsApp message. A UTR used for another farmer is refused. | Farmer payments |
| Expecting prices to rise | **Hold Stock**: that quantity stays in stock but shows as *not available*, so nobody sells it by mistake. | Stock |
| Labour, expenses, machine service | Record them as they happen. Unloading hamali can be added automatically from the inward slip. | Labour / Expenses / Maintenance |

**Reminders** (the red number in the menu) collect everything due: farmer payments after the buffer, buyer dues, lots waiting for FCI results, rejected lots, the CMR deadline, bank-guarantee expiry, machine service, licence expiry, held-stock review dates and low stock. The **WhatsApp** buttons open WhatsApp with the message already written (Telugu or English) to send for free. Paid SMS isn't used.

**Daily report:** open **Day book** and press **Send Report**, then pick a saved number, type another one, or choose the person in WhatsApp. The day's paddy, milling, sales, money, stock and dues are already written; just press send. Save several numbers in **Settings → WhatsApp numbers for the daily report**, one per line. Profit is never included.

## 4. Before going live (fill in Settings)

- **GSTIN and bank details** (account number, bank, branch & IFSC). They print on every invoice and aren't stored in the code.
- **Next invoice number** (so numbering continues after the last Tally bill)
- Buffer days (default 15), moisture standard (17%), gunny-bag weight (0.6 kg), hamali rate, whether hamali is cut from the farmer
- Usual buying rate per paddy variety, usual selling rate per product (used to pre-fill forms and value stock)
- Opening stock: **Stock → Adjust Stock → Opening stock**, once for each paddy variety and product
- Logins for each staff member: **Settings → Add Login**

## 5. Backups

A backup is saved in `backups\` when `start.bat` runs, once a day while MillDesk is running, and with **Settings → Back Up Now**. The last 60 are kept.

**Second copy (set this up once):** in **Settings → Automatic second backup**, enter a folder and save. Every daily backup, and the files uploaded under Documents, are then copied to a `MillDesk Backups` folder inside it.
- **Google Drive (best):** install the free *Google Drive for desktop*, sign in with the mill's own account, and enter its folder, usually `G:\My Drive`. Copies go online whenever there is internet.
- **Pen drive:** enter its letter, for example `E:\`, and leave it plugged in.

If the copy has not worked for 3 days, a red reminder appears. The backup has farmers' bank details, so keep that folder private.

**To restore:** stop MillDesk and delete `data\milldesk.sqlite3-wal` and `data\milldesk.sqlite3-shm` if they are there. Copy the newest backup over `data\milldesk.sqlite3`, and copy the `uploads` folder into `data\`. Then run `start.bat`.

## 6. Updates

`start.bat` checks for a new version each time it opens and installs it by itself. It takes a backup first, never replaces the `data` folder, and goes back to the old version if the new one does not open. Without internet it simply starts as usual. The version is shown at the top of **Settings**.

**To publish a version (developer):** raise the number in `VERSION`, run the tests, commit, tag it `v<number>`, then push the tag first and `main` after it. Mill PCs run whatever is published, so keep two-step login on for the GitHub account.

## 7. Technical notes

- Python 3.12+, Django 6.1, SQLite (WAL mode), the Waitress server and WhiteNoise. All are free and open source.
- Stock is never stored as a number. It is always worked out from the inward, milling, sales, govt delivery and adjustment records, so it can't drift out of step with the books.
- Profit is on an accrual basis. The change in own-stock value is included, as an estimate: paddy at its average buying price, products at their usual selling rate. Govt CMR paddy and rice are excluded.
- Tests: `python manage.py test mill`.
- Optional free remote access for the owner from outside the mill: Tailscale (free personal plan) or a Cloudflare Tunnel.
- HSN codes are preset to the client's current invoices (10063010 rice) plus 10064000 broken, 23024000 bran and 12130000 husk. **Confirm them with the accountant.**

## Advances, cuts and accounts (26 Dec 2026)
- **Farmer's amount** = paddy value − cash cutting % − hamali − lorry rent (if cut from the farmer) − other cuts.
- **Lorry rent:** enter it only when the mill pays the lorry. Untick "Cut lorry rent from farmer" if the mill bears it. Do not enter the same rent again under Expenses.
- **Out-turn %** on the inward slip is a record of the sample test. It does not change the amount.
- **Advances** (given to farmers, taken from buyers) are cut from pending slips or invoices automatically, oldest due first, and any remainder from the next one. Editing or deleting a slip, invoice or advance works the balance out again. Never type an advance under "Other cuts". Staff can change "Advance to cut" on any slip or invoice (0 cuts nothing); the rest stays with that person for next time.
- Cash and "paid this month" totals count an advance once, on the day the money moved.
- **Bank accounts** (Settings → Bank accounts): each bank payment records which account it was paid from and which account it went to.
- **Broken rice** has two products: Normal (Milling) and Sortex.
- **Remembered words:** vehicle number, village, mandal, bank, town, transporter and similar boxes list what was saved before, and new text can always be typed. To remove a wrong one from the list, correct the record it was typed in.
- **Sales report** is in the menu for managers and clerks, with an Excel download.
