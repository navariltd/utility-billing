# 🧾 Bulk Bill Structure Assignment

**Bulk Bill Structure Assignment** assigns one **Utility Bill Structure** to many customers at once. For each ticked customer it creates and submits a **Bill Structure Assignment**, exactly as if it had been made by hand, so every check on the assignment still runs.

Open it from **Bulk Bill Structure Assignment** in the sidebar, below **Bill Structure Assignment**, or with **Bulk Assign** on the Bill Structure Assignment list. Utility Managers and System Managers can use it.

## ✅ How to Use

1. Choose the **Bill Structure**. Only submitted structures are offered, and **Company** is taken from it.
2. Set the **Start Date**, and an **End Date** if the assignments should end. The Start Date must fall within the Bill Structure's own Start Date and End Date.
3. Narrow the list with the filters.
4. Tick the customers and click **Assign Structure**. Confirm the number of customers.

Every assignment is customer level: its **Property** is left blank. To assign a structure to one property of a customer, create that assignment by hand.

## 🔎 Filters

* **Quick Filters:** Territory, Customer Group and Customer Type.
* **Advanced Filters:** any condition on the Customer fields, such as a status field your site adds.

Disabled customers are never listed. The table shows at most 500 customers, with **Showing X of Y** above it; narrow the filters to reach the rest.

The **Current Assignment** column shows the customer's submitted, customer level assignment for the company that covers the Start Date, with its Bill Structure. A later assignment is shown too, marked **Later**. An assignment that ended before the Start Date is not shown, and the customer can be assigned.

## ⏭️ When a Customer Is Skipped

The tool never replaces an assignment and never creates two that overlap. A customer is skipped when:

* an earlier assignment is still open, with no End Date. Saving a new one by hand would end that assignment and replace it. Use **Change Bill Structure** on that assignment instead.
* any other submitted assignment overlaps the new period, for example a later one. The reason given is the assignment's own message.

## 📅 How Billing Still Chooses the Structure

Nothing changes in billing. A **Meter Reading**, and each fixed monthly bill, uses the one submitted assignment whose dates cover its date, for the same customer, company and property. Because the tool never creates an overlap, there is still exactly one assignment for any date.

## 📨 The Result Message

When the run finishes, a message lists:

* **Created:** the customers and their new assignments.
* **Skipped:** the customers left as they were, with the reason.
* **Failed:** the customers whose assignment could not be created, with the error. Each failure is also written to the **Error Log**.

The title is **Success** when every customer was assigned, **Partial Success** when some were, and **Failure** when none were. Up to 30 customers are assigned while you wait. More than 30 are assigned in the background, with a progress bar, and the message appears when the run ends.
