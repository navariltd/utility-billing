# 🧾 Utility Bill Structure

The **Utility Bill Structure** doctype is a configurable template used within the [Utility Billing](https://github.com/navariltd/utility-billing) app for ERPNext. It allows users to predefine billable utility items and related charges, which can then be reused and auto-filled in **Utility Service Requests**.

This reduces repetitive data entry and ensures billing consistency across similar requests for utilities such as water, electricity, or gas.

![Utility Bill Structure Screenshot](https://raw.githubusercontent.com/navariltd/utility-billing/refs/heads/develop/utility_billing/docs/images/utility-bill-structure.png)

---

## 📋 Purpose

The Utility Bill Structure acts as a **template** for recurring utility billing formats. Customers are billed through it by a **Bill Structure Assignment**. On a **Utility Service Request** the **Utility Bill Structure** field is editable. Picking it no longer replaces the request's Items: only an empty Items table on a draft request is filled from it, and its cost center and project are copied only where the request's are blank. Setting it does not create a Bill Structure Assignment. A site can lock the field with **Customize Form** (**Read Only**).

---

## ✅ How to Use

1. Create a **Utility Bill Structure** with predefined utility items, amounts, and optional discounts. Type its name when you create it, for example **Commercial Fixed**: the name is its ID and must be unique. When a tariff changes, create a new structure with a new name. Structures made before this keep their UBS IDs and can be renamed from the form's menu.
2. Assign it to a customer with a **Bill Structure Assignment**.
3. Older **Utility Service Requests** that link a structure keep it read only, and their empty Items table is filled from it on save.

---

## Calculate monthly bills

For monthly customer billing, use **Calculations and Charges** and a submitted **Bill Structure Assignment**. The reading date selects the assignment that applies to the customer. New assignments receive readable references such as `UBSA-2026-00001`; existing assignment references are retained.

- **Calculation Only** rows work out intermediate amounts. Give each one a Description and an Abbreviation so later rows can use its result. These rows do not require an Item and do not become charges.
- **Billable Item** rows produce the actual charges. Choose an Item, then a fixed amount or an Amount Formula.

Rows calculate from top to bottom. For example, at 15 units:

| Description | Abbreviation | Condition | Amount Formula | Row Type |
|---|---|---|---|---|
| First 10 units | W1 | `consumption > 0` | `consumption * 10 if consumption <= 10 else 10 * 10` | Calculation Only |
| Next 10 units | W2 | `consumption > 10` | `(consumption - 10) * 8 if consumption <= 20 else 10 * 8` | Calculation Only |
| Above 20 units | W3 | `consumption > 20` | `(consumption - 20) * 6` | Calculation Only |
| Water | WATER | Leave blank | `W1 + W2 + W3` | Billable Item |

Read each formula as “use this amount if the condition is true; otherwise use the amount after else.” The Water charge is **140**. Intermediate values of 100, 40 and 0 appear under **Calculation Details** on Meter Reading, while **Rates** contains only the final billable Water line.

**Fixed** charges always use quantity 1 and the fixed amount, including stock items. Their stock accounting treatment is deferred.

For **Formula** charges, the system checks **Maintain Stock** on the billable Item:

- **Non-stock items:** one final charge with quantity 1. This avoids rounding a combined total into an average unit rate.
- **Stock items:** actual quantities are billed. For progressive pricing, write each tier Amount Formula as **units × a numeric rate**, then list its abbreviations in the final item's **Stock Quantity Sources**.

For the Water example, W2 has Condition `consumption > 10` and Amount Formula `(consumption - 10) * 8 if consumption <= 20 else 10 * 8`. At 15 units, the selected calculation is `(15 - 10) * 8`. The system reads 5 units and an amount of 40 from that expression. No separate quantity formula is needed.

Set the final Water row's Stock Quantity Sources to `W1, W2, W3`. At 15 units, a stock item produces Water lines of 10 at 10 and 5 at 8. For a non-stock item, the same structure produces one Water charge of 140.

Condition remains optional: it decides whether a row applies. Amount Formula determines the money and, for stock tiers, supplies the units through its multiplication. Write a full first tier as `10 * 10`, rather than the amount `100` alone: an amount alone does not identify the units. If the system cannot determine a stock quantity safely, it asks for an explicit units × numeric-rate expression. It also checks that the tier amounts match the final charge and the stock quantities match meter consumption.

Enable **Allow Item to Be Added Multiple Times in a Transaction** in Selling Settings for stock tier lines. Sales Orders do not move stock; submit a Delivery Note or a Sales Invoice with Update Stock to record the actual stock movement. Configure the quantity formulas in the units used for the billed stock item.

The sample structures use formulas instead of a separate Bands table. Older band-based structures remain supported for compatibility. **Total Fixed Charges** excludes calculation-only rows and does not predict formula charges before a reading is entered.

When copying a structure into a Utility Service Request, calculation-only rows are excluded. Consumption formulas are evaluated through Meter Reading.

See the [demo walkthrough](Billing-Demo-Walkthrough.md) for examples with meters, sewerage, fixed monthly charges and assignment history.

---

## Start recurring fixed billing

For a non-metered structure, open its submitted **Bill Structure Assignment** and click **Start Billing**. Choose the first billing date and either Sales Invoice or Sales Order. The first bill is created directly, without a Meter Reading, and a Monthly Auto Repeat generates subsequent bills as drafts.

Each bill this creates, Sales Order or Sales Invoice, is marked **Billing Source: Fixed Billing**, and so is a Sales Invoice made from fixed Sales Orders. Only these paths set it, and it cannot be changed, so a site approval workflow can let these bills skip approval (see [Sales Order and Invoice](Sales-Order-and-Invoice.md)). When the assignment has a **Utility Service Request**, a fixed Sales Order takes it too. A fixed Sales Invoice does not, so Require Contract applies to it as before.

Lines you add to a draft fixed bill are kept for that bill only. The structure lines are recalculated on every save and submit, and the next month's bill is built again from the structure alone, so a one off line is never carried over.

Use **View Billing Schedule** on the assignment to review or pause its Auto Repeat. Each new bill recalculates the structure for its billing date; it does not blindly copy the previous amounts. The scheduler must be running for automatic generation.

When creating a replacement assignment for the same customer, company and property, an earlier open-ended assignment is linked automatically. Saving the replacement as a draft leaves the old assignment active. Submitting it ends the old assignment the day before the new one starts, provided no existing bills would be excluded.

**Change Bill Structure** carries the assignment's **Utility Service Request** over to the replacement, so fixed Sales Orders from the new assignment keep the request link. If that request has since been cancelled or now belongs to another customer, the change is refused, because the current assignment can no longer be saved; correct or clear the request on the current assignment first.

When changing a recurring fixed assignment, use the first day of a month. The old schedule ends with the old assignment. A new fixed structure starts a replacement schedule; a metered structure uses Meter Readings instead. Billing checks prevent two active bills for the same customer, property and month, including when a legacy Meter Reading was used for a fixed bill.

---

## 🧱 Doctype Fields

| Field          | Type     | Description                                                     |
| -------------- | -------- | --------------------------------------------------------------- |
| `Fiscal Year`  | Link     | Required fiscal year                                            |
| `Start Date`   | Date     | Start date for billing                                          |
| `End Date`     | Date     | End date for billing                                            |
| `Cost Center`  | Link     | Optional cost center to track financials                        |
| `Project`      | Link     | Optional project association                                    |
| `Items`        | Table    | Billable items and intermediate calculation rows |
| `Total Amount` | Currency | Total fixed billable charges; excludes intermediate calculations                |

---

## 📦 Child Doctype: Utility Bill Structure Item

Each item in the bill structure is defined in this child table.

| Field      | Type     | Description                                            |
| ---------- | -------- | ------------------------------------------------------ |
| `Item`     | Link     | Reference to the billable item (e.g., Water, Sewerage) |
| `Amount`   | Currency | Amount to be charged                                   |
| `Discount` | Float    | Optional discount in percentage (%)                    |
| `Total`    | Currency | Net total after applying discount (auto-calculated)    |

---

## ⚙️ Automation Features

When a **Utility Service Request** links it, the Utility Bill Structure:

- Autofills billable utility items into the request's empty Items table on save
- Calculates totals and applies discounts
- Enables standardized billing and streamlined sales workflows

---

## 🚀 Quick Navigation

[![Home](https://img.shields.io/badge/Home-DEF4FF?style=for-the-badge&logo=github&logoColor=000)](https://github.com/navariltd/utility-billing)
[![Full Documentation](https://img.shields.io/badge/Full_Documentation-6366F1?style=for-the-badge&logo=readthedocs&logoColor=fff)](https://github.com/navariltd/utility-billing/wiki)
[![ERPNext Docs](https://img.shields.io/badge/ERPNext_Docs-FF6B6B?style=for-the-badge&logo=erpnext&logoColor=fff)](https://docs.erpnext.com)
[![Frappe Framework](https://img.shields.io/badge/Frappe_Framework-00C49A?style=for-the-badge&logo=frappe&logoColor=fff)](https://frappeframework.com/docs)
[![Community Forum](https://img.shields.io/badge/Community_Forum-F59E0B?style=for-the-badge&logo=discourse&logoColor=fff)](https://discuss.frappe.io)
[![Report Issue](https://img.shields.io/badge/Report_Issue-E63946?style=for-the-badge&logo=githubissues&logoColor=fff)](https://github.com/navariltd/utility-billing/issues)
[![Website](https://img.shields.io/badge/Website-1E293B?style=for-the-badge&logo=googlechrome&logoColor=fff)](https://navari.co.ke)
