# MillDesk — Rice Mill Management System
**Client:** Sindhu Agro Industries, Solipur, Ghanpur, Wanaparthy, Telangana
**Budget:** ₹0 — every component is free and open source, runs on one PC at the mill.

## 1. How the mill works (research summary)

| Flow | What happens | What the system records |
|---|---|---|
| **Private paddy purchase** | Farmer brings paddy → weighbridge (gross/tare) → moisture checked → deductions (moisture above 17%, gunny-bag weight, hamali) → rate per quintal agreed → farmer paid **after a buffer period** | Purchase slip (kata slip), deductions, net payable, due date, payments, WhatsApp reminder |
| **Govt CMR paddy** | Civil Supplies (TGCSCL) allots paddy to the miller against a bank guarantee → miller mills it → returns rice at **67% (raw) / 68% (boiled)** outturn to FCI/CSC → FCI inspects each lot → **accepted or rejected** → milling charges paid | Allotment, paddy received, rice due vs delivered, every lot sent for quality check with ACK no., result, rejection reason, re-delivery |
| **Milling** | Paddy → head rice + broken rice + bran + husk + rejection/kanki | Batch input vs outputs, outturn %, alert if below standard |
| **Sales** | Rice to traders (Bill of Supply, nil GST when loose; 5% if pre-packaged ≤25 kg), husk to boilers/brick kilns, bran to oil mills, exports | Invoice in the client's existing layout, e-Way Bill no., buyer payments, overdue receivables |
| **Stock holding** | When prices are expected to rise, part of the stock is held back | Hold entries (qty, expected price, review date) — "available" vs "held" stock |
| **Labour** | Hamali paid per bag for unloading/loading | Work entries, rates, balances, payments |
| **Expenses & maintenance** | Power, diesel, gunny bags, salaries, repairs | Categorised expenses, machine service schedule |
| **Documents** | GST, FSSAI, factory licence, pollution consent, CMR agreement, bank guarantee | Uploads with expiry reminders |

## 2. Three ways in
1. **Staff app** (`/`) — data entry, slips, invoices, reminders, reports. Roles: *Manager* (everything) and *Clerk* (entry only; cannot delete or see profit).
2. **Database** (`/database/`) — full searchable table view of every record, filters, CSV export. Manager only.
3. **Owner app** (`/owner/`) — phone-first, read-only, big numbers with Telugu labels: today, money to pay, money to collect, stock & held stock, CMR status, profit.

## 3. Reminders ("buffer messages")
Farmer payment due/overdue · buyer payment overdue · CMR lots awaiting result · CMR rice still due · machine service due · document expiring · stock-hold review date. Messages go by **WhatsApp click-to-send** (free, uses the staff phone/WhatsApp Web) in Telugu or English. Paid SMS gateways are deliberately not used.

## 4. Technology (all free)
Python + Django · SQLite database (single file, daily automatic backup) · Waitress server on the mill LAN · plain HTML/CSS, works with no internet. Optional free remote access for the owner via Cloudflare Tunnel or Tailscale.

## 5. Open questions for the client
- Buffer period (default 15 days) and whether hamali is cut from the farmer's amount.
- Moisture standard and gunny-bag weight they use (defaults 17% and 0.6 kg).
- Do they take CMR allotments this season? Which agency/depot?
- Current invoice number in Tally (so numbering continues).
- Who should get which login.
