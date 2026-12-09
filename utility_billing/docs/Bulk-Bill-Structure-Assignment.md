# 🧾 Bulk Bill Structure Assignment

**Bulk Bill Structure Assignment** assigns one **Utility Bill Structure** to many customers at once. For each ticked customer it creates and submits a **Bill Structure Assignment**, exactly as if it had been made by hand, so every check on the assignment still runs.

Open it from **Bulk Bill Structure Assignment** in the sidebar, below **Bill Structure Assignment**, or with **Bulk Assign** on the Bill Structure Assignment list. Utility Managers and System Managers can use it.

## ✅ How to Use

1. Choose the **Assignment Mode**: **Create new assignments** or **Replace current assignments**.
2. Choose the **Bill Structure**. Only submitted structures are offered, and **Company** is taken from it. A Bill Structure with no Company cannot be assigned, and the screen says so instead of listing customers.
3. Set the **Start Date**, and an **End Date** if the assignments should end. The Start Date must fall within the Bill Structure's own Start Date and End Date.
4. Narrow the list with the filters.
5. Tick the customers and click **Assign Structure**. The confirmation names the mode, the Bill Structure, the Start Date and the number of customers, and when replacing, the date the current assignments will end.

Every assignment is customer level: its **Property** is left blank. To assign a structure to one property of a customer, create that assignment by hand.

## 🔀 The Two Modes

**Create new assignments** lists the customers with no assignment during the new period. A customer whose assignment ended before the Start Date is listed, and **Current Assignment** shows that last assignment and the date it ended.

**Replace current assignments** lists the customers whose current assignment started before the Start Date and has no End Date. **Current Assignment** shows it, its Bill Structure and the date it will end: the day before the Start Date. Assigning ends it on that date and creates the new one, as saving a replacement on the Bill Structure Assignment form does. If the old assignment bills through a monthly schedule, the old schedule ends and, for a fixed structure, a new one starts. The Start Date must then be the first day of a month; a customer for whom it is not is reported with that message.

A customer with any other assignment during the new period, such as a later one or one that ends after the Start Date, is listed in neither mode, because the Bill Structure Assignment form refuses those dates too. The line under the table counts these customers.

## 🔎 Filters

* **Quick Filters:** Customer, Territory, Customer Group and Customer Type.
* **Advanced Filters:** any condition on the Customer fields, such as a status field your site adds.

All filters are applied on the server, before the list is cut to size. Disabled customers are never listed. The table shows at most 500 customers, with **Showing X of Y** above it; narrow the filters to reach the rest.

## 📅 How Billing Still Chooses the Structure

Nothing changes in billing. A **Meter Reading**, and each fixed monthly bill, uses the one submitted assignment whose dates cover its date, for the same customer, company and property. Because the tool never creates an overlap, and a replaced assignment ends the day before its replacement starts, there is still exactly one assignment for any date.

## 📨 The Result Message

When the run finishes, a message lists:

* **Created:** the customers and their new assignments.
* **Replaced:** the customers, their new assignments and the assignments they replaced.
* **Skipped:** the customers left as they were, with the reason the assignment gave.
* **Failed:** the customers whose assignment could not be created, with the error. Each failure is also written to the **Error Log**.

Only the customer that was skipped or failed is left unchanged; the others are still assigned. The title is **Success** when every customer was assigned, **Partial Success** when some were, and **Failure** when none were. Up to 30 customers are assigned while you wait. More than 30 are assigned in the background, with a progress bar, and the message appears when the run ends.
