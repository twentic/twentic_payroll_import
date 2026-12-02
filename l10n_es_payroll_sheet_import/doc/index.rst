=====================
Spain Payroll Import
=====================

Configuration
=============

Go to **Accounting ▸ Configuration ▸ Payroll import** and create one
configuration per company.

General
-------

* **Journal**: the miscellaneous journal where the entry is posted.
* **Employee matching**: how each worker on the sheet is matched to an
  ``hr.employee`` — by payroll code (the bureau's code on the employee form),
  by name or by VAT.
* **Layout**:

  * *One employee per row*: set the column with the employee code/name.
  * *One employee per column*: set the first employee column, the row with the
    code and the rows with the name, plus the sheet and period cells.

Column mapping
--------------

For every concept of the Excel add a line with:

* **Column**: the header (row layout) or the concept label (column layout).
* **Account**: the account to post.
* **Side**: debit or credit.
* **Sign**: *absolute value* (the amount always goes to the chosen side, even if
  the bureau writes it negative) or *negatives go to the opposite side*.
* **Grouping**: total, by department or by employee.
* **Department analytics**: add the department's analytic account to the line.
* **Tax** and **tax role**: *base*, *tax* (the 111 withholding) or
  *tax base only* (an informative row that only reports the 111 base).

Taxes and model 111
-------------------------

IRPF uses the taxes and tags from ``l10n_es``. Map the withholding column with
tax role *tax* so its amount carries the model 111 box, and the taxable base
with *base* or *tax base only*.

Usage
=====

#. Open **Accounting ▸ Accounting ▸ Import payroll**.
#. Pick the configuration, upload the Excel and, optionally, the entry date.
#. Check the preview: the entry must balance (debit = credit).
#. Create the draft entry, review it and post it.
#. Press **Pay payroll** to pay the net salaries. With
   ``account_batch_payment`` (Enterprise) the payments are grouped into a SEPA
   batch; with the companion module and ``account_payment_order`` (OCA) a SEPA
   payment order is created; otherwise plain payments are made.

Demo data
=========

The module ships two example configurations (one per layout) and a sample
Excel with invented data, ready to copy and adapt.

Credits
=======

Independent implementation inspired by the OCA module
``account_payroll_sheet_import`` (OCA/account-financial-tools). No code is
reused.
