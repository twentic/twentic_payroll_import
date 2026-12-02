=====================
Spain Payroll Import
=====================

Import the payroll bureau's monthly Excel into an accounting entry, with a
configurable mapping of columns, accounts, grouping and taxes, and pay the net
salaries (one payment per employee, as a SEPA batch or payment order).

This module is specific to Spain: it depends on ``l10n_es`` and covers IRPF
(model 111), the Spanish chart of accounts and the file layouts of Spanish
payroll bureaus.

Features
========

* Reads the monthly payroll summary in Excel (``.xls``, ``.xlsx``) or CSV.
* Two layouts: one employee per row, or one employee per column with the
  concepts in rows (the "Resum" of A3Nom / Sage Nóminas).
* Per-company configuration: journal, employee matching and, for every column,
  account, debit/credit, grouping (total, department or employee), department
  analytic account and tax.
* IRPF withholdings tagged with the model 111 boxes; optional "tax base only"
  rows that report the 111 bases without changing the entry.
* Preview with a balance check before the entry is created.
* "Pay payroll" button: one payment per employee for the net amount (465),
  grouped into a SEPA batch (Enterprise) or a SEPA payment order (OCA companion
  module), or plain payments if neither is installed.

Configuration and usage are documented in ``doc/index.rst``.

Credits
=======

Author: twenTIC (https://www.twentic.com).

This module is an independent implementation inspired by the OCA module
``account_payroll_sheet_import`` (OCA/account-financial-tools). No code is
reused; the models, structure and Spanish-specific features are our own.

License: LGPL-3.
