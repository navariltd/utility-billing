## ⚙️ Utility Service Request Overview

The **Utility Service Request (USR)** Doctype is the core intake and workflow document for managing both property leasing and utility connections. It handles everything from customer onboarding to contract creation and utility billing setup.

## ![Details Tab](./images/service_request_details_tab.png)

---

## 🌟 Key Use Cases

### 🏘 Property Management

- Tenant lead intake
- Property/Unit selection
- Lease creation and management
- Booking & deposit payments
- Automated rent billing and escalation

### 💧 Utility Billing

- Request for water/electricity/sewerage connection
- Meter assignment and tracking
- Utility structure mapping
- Automated recurring utility billing
- Billing status monitoring

---

## 🧩 Features & Fields Explained

### 🔑 Core Information

- **Request Type** (`request_type`): Define the type of utility request (e.g. new connection, disconnection, upgrade).
- **Service Request From**: Specify source, a Customer or a Lead.
- **Party Name**: The chosen customer or lead. **Customer Name** shows the customer's name on a Customer request, and **Lead Name** shows the lead's name on a Lead request.
- **Territory** and **NRC/Passport No.**: Copied from the customer or lead, and read only when it has them. When a lead lacks them, enter them on the request: converting the lead to a customer uses them. A lead becomes a customer only through its Utility Service Request.

---

### 🧾 Items Table

Each Utility Service Request can include multiple items tied to the contract, enabling automatic population of sales documents and dynamic utility billing. These items could represent:

- One-time fees (e.g., connection fee, inspection)
- Recurring services (e.g., monthly rent, water charge, electricity base fee)

> 📌 This table ensures **Sales Orders** and **Invoices** are pre-filled based on service definitions in the Utility Service Request.

---

### 🧩 Utility Bill Structure Link

The **Utility Bill Structure** provides a reusable billing configuration template that includes default items and rules for generating bills.

> The **Utility Bill Structure** field is editable, also on a submitted request. Picking a structure no longer replaces the **Items** table: on a draft request an empty **Items** table is filled with the structure's items, and a table that already has items, such as property rent rows or items added by hand, is left as it is. On a submitted request picking a structure never changes **Items**. The structure's **Cost Center** and **Project** are copied only where the request's are blank, and clearing the field changes nothing. The field does not bill the customer by itself: customers are billed through a **Bill Structure Assignment**, which is not created or changed by this field.
>
> A site that wants the field locked can make it read only again in **Customize Form**: open **Utility Service Request**, find **Utility Bill Structure** and tick **Read Only**.

## [![👉 Explore Utility Bill Structure](https://img.shields.io/badge/👉_Explore_Utility_Bill_Structure-6f42c1?style=for-the-badge&logo=readthedocs&logoColor=fff)](./Bill-Structure.md)

### 🧾 Contract & Billing

- **Contract Dates (start_date, end_date)**: Define service period.
- **Price List / Currency**: For dynamic pricing.

## [![👉 Explore Contract](https://img.shields.io/badge/👉_Explore_Contract-6f42c1?style=for-the-badge&logo=readthedocs&logoColor=fff)](./Contract.md)

---

### 🧮 Financials & Project Dimensions

- **Cost Center & Project**: For accounting and project tracking.
- **Sales Order & Invoice Generation**: Generate deposit or booking orders and recurring invoices directly from the request.

---

### 🧰 Location/Network Info (Utility-Specific)

- **Connection Size**: Define pipe or cable size.
- **Pipe Distance / Type**: Record distance to water/sewer network.
- **Water Network / Location**: Specify connection point.

![Coordinates Tab](./images/service_request_coord_tab.png)
service_request_coord_tab.png

---

### 🏠 Requested Properties

This section allows you to assign and manage multiple utility or rental properties within a single service request. Each property item supports advanced billing and automation features designed to streamline lease and invoice generation processes.
![Lease Tab](./images/service_request_lease_tab.png)

![Property Item](./images/service_request_property.png)

- #### 🏘️ **Utility Property**

  A required field that links to the specific property associated with this contract item.

- #### ✅ **Is Active?**

  Indicates whether the property is currently active for billing. Uncheck to temporarily disable invoicing or adjustments for the item.

- #### 📅 **Start Date / End Date**

  Defines the contract duration for the property. Billing and adjustments are only applied within this date range.

- #### 📐 **Contract Length (Months)**

  Automatically calculated or manually defined, this represents the total duration of the contract in months. Useful for internal reporting or rule application.

- #### 🛡️ **Insurance**

  Links to an Insurance document that provides coverage details for the property during the rental period.

- #### ⚙️ **Adjustment Rule**

  Links to a `Billing Adjustment Rule`, which determines how rates change over time (e.g., percentage-based rent increments or conditional adjustments).

A property cannot be leased twice for the same dates: a request is refused when an active property row of another submitted request covers any of its days. A request whose Contracts are all cancelled no longer holds its properties, so a new request for them is allowed. A request with no Contract yet, or with a draft or submitted Contract, still holds them.

---

### 📬 Address & Contact

- Embedded address and contact display tabs for easy CRM integration.

---

## 🔄 Flow: Property Rental + Utility Connection

```mermaid
graph TD
    A["Customer / Lead"] --> B["Create Utility Service Request"]
    B --> C["Create Customer"]
    C --> D["Site Survey"]
    D --> H["Create BOM"]
    H --> Q["Quotation"]
    Q --> F["Sales Order"]
    F --> G["Sales Invoice"]

```

---

## 🚀 Process Breakdown

### 1️⃣ Create Utility Service Request

- Initiated from CRM (Lead/Customer)
- Captures all necessary details (tenant, property, utility needs)

### 2️⃣ Site Survey & BOM

- On approval, site survey & BOM document created
- Captures technical and engineering details of connection

### 3️⃣ Contract & Meter Linkage

- **Create → Contract** and **Create → Sales Invoice** show only when
  **Allow Create Contract and Sales Invoice on Request** is ticked in Utility
  Billing Settings. Contract is offered while the request has no submitted
  Contract; Sales Invoice follows **Require Contract Before Sales Invoice
  Creation**. Contracts already linked to a request stay as they are
- Assigns **Meter Numbers** for utilities (auto-generated or manually linked)
- Creates **Customer → Meter linkage**

### 4️⃣ Generate Sales Order

![Sales Order Modal](./images/service_request_salesorder_modal.png)

- Deposit or booking amount auto-fetched from USR
- Sales Order submitted for payment processing
- Auto repeat can be optionally configured for recurring orders

When **Rent Billing Approach** is **Item Price**, **Create → Sales Order**
skips the modal and opens the standard **new Sales Order form**
instead, pre-filled with the customer, the service request, the company, the
dates and the price list. The document is completed and saved on its own form.

#### Quotations

**Create → Quotation** makes a draft **Quotation** from the request, before or
after it is submitted, and opens it. The quotation goes to the request's
customer, or to its lead when the lead is not a customer yet. It takes the
request's items, quantities, rates, price list, currency, company, Territory
and Utility Property. Edit the rates, validity and terms on the quotation and
submit it yourself. A request may have several quotations; they are listed in
its **Connections** tab.

- When the request's **Issue Type** is ticked **Quotation after BOM** (for
  example New Connection), the button appears only once the request's BOM is
  complete. Other request types offer it as soon as the request is saved.
- When the request converts its lead, the lead's quotations move to the new
  customer.
- A quotation made from a request keeps its party and request link. Its own
  **Create → Sales Order**, and **Get Items From → Quotation** on a Sales Order
  or Sales Invoice, are refused with "Create the Sales Order from Utility
  Service Request …". Items, quantities, rates, validity, terms, **Set as
  Lost** and **Cancel** work as usual.

When the request has quotations, **Create → Sales Order** first lists them with
their status, total and validity, and asks what to create the order from:

- an **Open** or **Partially Ordered** quotation: **Continue** opens the
  request's item dialog with the quotation's lines still to order. A stock
  line without a warehouse takes the item's default warehouse for the company
  (else its Item Group's or Brand's, else the company's Default Warehouse);
  set any that are still blank, one row at a time. You may lower a quantity,
  change the warehouse, delivery date or unit of a line, or delete a line, but
  not change its item or add one, and the rate stays the quotation's when
  **Selling Settings → Maintain Same Rate** is on. The quotation's items total
  is shown beside the grid. **Create** makes a draft Sales Order linked to the
  quotation and the request, with a delivery date a week out and the request's
  Territory and Utility Property where blank. The dialog's **Property** is the
  order's; lines keep their own unit. The quotation's payment terms are not
  carried. Auto Repeat can be set up as in the usual dialog. Lines you leave
  out stay on the quotation, which becomes **Partially Ordered**;
- **the request**: always offered, and the usual route above. It is the
  default when no quotation is **Open**.

A draft quotation is listed with "Submit the quotation first". A **Lost**,
**Expired** (past its Valid Till) or **Cancelled** quotation is listed with a
warning and is never used: create the order from the request, and the
quotation keeps its status. A request with no quotation goes straight to the
usual route. Cancelling or amending a quotation that already has a submitted
Sales Order is handled by ERPNext.

### 5️⃣ Sales Invoice & Payment

The request has no **Create → Sales Invoice**. Invoices are made from the
Sales Order, with ERPNext's **Create → Sales Invoice** on the Sales Order, and
carry the request from it.

The request's **Connections** tab still lists its Contracts, Sales Invoices and
Meter Readings, without a **+** to make one from the request.

### 5️⃣ Property Items Are Added Automatically

Adding a row to **Requested Properties** brings in that property's rent item
for you — there is no need to add it by hand:

- Every requested property's **service item** (named after the property) is
  fetched and appended to the **Items** table.
- Removing a property removes its item row, so the two tables stay in step.
- Re-adding a property does not create a duplicate row.
- Items you add by hand are left untouched; only property rows are managed.
- The **Items** table is optional: a request can be saved without any items and
  they can be added later, on the request or on the Sales Order / Sales Invoice
  built from it. On a request with a **Utility Bill Structure**, its items
  populate an empty table when the request is saved.
- The item carries its name, UOM, rate and description. The rate comes from
  the document's **Price List** when one is set, otherwise the item's standard
  rate.
- Changing the **Price List** re-resolves the property item rates.

The **Price List** defaults from the customer (or the customer group) when the
document does not already have one, so rates resolve without extra steps.

### 6️⃣ Define Item Prices (Item Price Billing)

When **Utility Billing Settings → Rent Billing Approach** is set to **Item
Price**, use **Define → Item Prices** on the service request to generate the
rent rates for the whole lease instead of an Auto Repeat.

- Select the property and enter the **Base Rate** per property.
- Pick the lease period and a **Billing Adjustment Rule** (for example 5% per
  year) to auto-calculate the rates for every period.
- Add **Manual Rates** to override a generated rate from a specific date.
- **Preview** expands the periods, and **Create Item Prices** writes one
  **Item Price** per property, period and customer using the property's
  service item.
- Re-running the action skips periods that are already priced, so it never
  duplicates rates.

The generated schedule is stored on the read-only **Item Price Schedule**
table of the request. See
[Rent Billing by Item Price](./Rent-Billing-by-Item-Price.md) for details.

## 🚀 Quick Navigation

[![Home](https://img.shields.io/badge/Home-DEF4FF?style=for-the-badge&logo=github&logoColor=000)](https://github.com/navariltd/utility-billing)
[![Full Documentation](https://img.shields.io/badge/Full_Documentation-6366F1?style=for-the-badge&logo=readthedocs&logoColor=fff)](https://github.com/navariltd/utility-billing/wiki)
[![ERPNext Docs](https://img.shields.io/badge/ERPNext_Docs-FF6B6B?style=for-the-badge&logo=erpnext&logoColor=fff)](https://docs.erpnext.com)
[![Frappe Framework](https://img.shields.io/badge/Frappe_Framework-00C49A?style=for-the-badge&logo=frappe&logoColor=fff)](https://frappeframework.com/docs)
[![Community Forum](https://img.shields.io/badge/Community_Forum-F59E0B?style=for-the-badge&logo=discourse&logoColor=fff)](https://discuss.frappe.io)
[![Report Issue](https://img.shields.io/badge/Report_Issue-E63946?style=for-the-badge&logo=githubissues&logoColor=fff)](https://github.com/navariltd/utility-billing/issues)
[![Website](https://img.shields.io/badge/Website-1E293B?style=for-the-badge&logo=googlechrome&logoColor=fff)](https://navari.co.ke)
