# 🧾 **Sales Order and Invoice Customizations**

The **Sales Order** and **Sales Invoice** Doctypes in ERPNext have been customized to incorporate new fields and sections related to utility billing, meter readings, and service requests. These customizations streamline the integration of utility information directly into the sales workflow, making it easier to track, manage, and bill utility services along with regular sales processes.

![Sales Order Overview](https://raw.githubusercontent.com/navariltd/utility-billing/refs/heads/develop/utility_billing/docs/images/sales-order.png)
![Sales Invoice Overview](https://raw.githubusercontent.com/navariltd/utility-billing/refs/heads/develop/utility_billing/docs/images/sales-invoice.png)

## Key Features

- **Meter Readings**: Capture and manage utility meter readings within both the sales order and invoice.
- **Utility Service Request Link**: Link both sales orders and invoices to specific utility service requests for better tracking and management.
- **Block Information**: Attach utility tariff block information to items in both sales orders and invoices, ensuring accurate billing.

---

## Custom Fields and Functionality

### 1. **Meter Readings Table**

The **Meter Readings** table allows utility meter readings to be captured for both sales orders and invoices. This ensures that all utility-related data is available for accurate billing.

It has one row for each line of the Meter Readings the order or invoice bills, including lines without a meter number. Two lines on the same meter give two rows. Rows added by hand are kept.

### 2. **Utility Service Request Link**

This field links the sales order and sales invoice to a **Utility Service Request**, making it easy to track the specific utility services associated with each order or invoice.

### 3. **Block Information for Items**

A **Link** field is added to both the sales order and sales invoice item sections, allowing each item to be associated with a **Utility Tariff Block** for accurate utility billing.

### 4. **Billing Source**

A read only **Billing Source** field on the Sales Order shows **Fixed Billing** on the orders created by fixed billing (**Start Billing** on a Bill Structure Assignment and its monthly Auto Repeat), and is blank on every other order. Any other value sent on a new order is cleared, a saved value cannot be changed, and Duplicate and Amend leave it blank.

A site with a Sales Order approval workflow can use it to let fixed orders skip approval:

1. On the transition that sends an order for approval, set the condition `doc.billing_source != "Fixed Billing"`.
2. Add a transition from the draft state to the approved (submitted) state, for example with the action **Submit Fixed Bill**, allowed for the role that prepares orders, with the condition `doc.billing_source == "Fixed Billing"`. That role needs **Submit** permission on Sales Order, since this transition submits the order.

Lines added to a draft fixed order are kept and skip approval with it.

The **Sales Invoice** has the same read only **Billing Source** field in its Utility Billing section. It shows **Fixed Billing** on:

- invoices created by fixed billing (**Start Billing** with Sales Invoice, and its monthly Auto Repeat);
- invoices made from Sales Orders when every Sales Order on the invoice is Fixed Billing.

It is set when the invoice is first saved and never changes afterwards. It is blank on every other invoice, including:

- an invoice made from a normal Sales Order, or from a mix of fixed and normal Sales Orders;
- an invoice created by hand, through the REST API or by Data Import, whatever value was sent;
- a duplicate, an amendment or a credit note.

Lines added to an invoice made from a fixed Sales Order do not change it.

A fixed Sales Order can only be invoiced on its own. Adding a fixed Sales Order to an invoice that already has a normal one is refused. Adding a normal Sales Order after a fixed one makes the invoice an ordinary, non fixed invoice.

A site with a Sales Invoice approval workflow can use the field in a transition condition the same way, for example `doc.billing_source == "Fixed Billing"`. No workflow ships with the app; each site sets up its own.

---

## 🚀 Quick Navigation

[![Home](https://img.shields.io/badge/Home-DEF4FF?style=for-the-badge&logo=github&logoColor=000)](https://github.com/navariltd/utility-billing)
[![Full Documentation](https://img.shields.io/badge/Full_Documentation-6366F1?style=for-the-badge&logo=readthedocs&logoColor=fff)](https://github.com/navariltd/utility-billing/wiki)
[![ERPNext Docs](https://img.shields.io/badge/ERPNext_Docs-FF6B6B?style=for-the-badge&logo=erpnext&logoColor=fff)](https://docs.erpnext.com)
[![Frappe Framework](https://img.shields.io/badge/Frappe_Framework-00C49A?style=for-the-badge&logo=frappe&logoColor=fff)](https://frappeframework.com/docs)
[![Community Forum](https://img.shields.io/badge/Community_Forum-F59E0B?style=for-the-badge&logo=discourse&logoColor=fff)](https://discuss.frappe.io)
[![Report Issue](https://img.shields.io/badge/Report_Issue-E63946?style=for-the-badge&logo=githubissues&logoColor=fff)](https://github.com/navariltd/utility-billing/issues)
[![Website](https://img.shields.io/badge/Website-1E293B?style=for-the-badge&logo=googlechrome&logoColor=fff)](https://navari.co.ke)
